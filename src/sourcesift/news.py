"""Recent science, health, and technology news, grouped into stories across outlets.

Each outlet's ``science_feeds`` are read and their headlines grouped when
several outlets report the same story. Grouping compares the words of titles
and summaries; no model is involved, so the list is quick to build and costs
nothing. Feeds give what is recent, not what matters most, so the one signal of
importance is how many outlets carry a story.
"""

import asyncio
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import Field

from sourcesift.contract import Contract
from sourcesift.core.config import Settings
from sourcesift.errors import InputError
from sourcesift.literature import identifiers
from sourcesift.newsstore import NewsStore, StoredReport
from sourcesift.retrieval.http import Fetcher
from sourcesift.retrieval.parsing import parse_article, parse_feed
from sourcesift.retrieval.urls import RetrievalError
from sourcesift.sources import Source, SourceRegistry

MAX_STORIES = 80
# The longest period the news page can show, and the most reports one bulk
# fetch reads.
MAX_DAYS = 90
MAX_FETCH = 300
# Seconds between two requests to one outlet during a bulk fetch.
_PAUSE = 1.0
# Two reports carry the same text when this share of their phrases match.
_SAME_TEXT = 0.5
# Kept text shorter than this is a video page or a stub, not a report to compare.
_THIN = 600
# A report that could not be read is tried again by a bulk fetch after this long.
_RETRY = timedelta(hours=6)
_PER_FEED = 25
_PARALLEL = 6
# Two headlines are one story when their wording is at least this similar (0 to 1).
_SAME_STORY = 0.3
# Regular features that are not news reports.
_NOT_NEWS = re.compile(
    r"\b(deals?|black friday|cyber monday|prime day|podcast|newsletter|crossword"
    r"|quiz|book club|gift guide|cartoon)\b|[–-] (video|podcast|in pictures)$"
    r"|^review:",
    re.IGNORECASE,
)
_COMMON = frozenset(
    {
        "a",
        "about",
        "after",
        "again",
        "all",
        "also",
        "amid",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "back",
        "be",
        "been",
        "before",
        "being",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "day",
        "days",
        "do",
        "does",
        "during",
        "each",
        "first",
        "for",
        "from",
        "had",
        "has",
        "have",
        "he",
        "her",
        "here",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "last",
        "latest",
        "like",
        "make",
        "many",
        "may",
        "more",
        "most",
        "much",
        "new",
        "not",
        "now",
        "of",
        "off",
        "on",
        "one",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "report",
        "reports",
        "research",
        "researchers",
        "said",
        "say",
        "says",
        "scientists",
        "she",
        "should",
        "so",
        "some",
        "studies",
        "study",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "today",
        "up",
        "was",
        "we",
        "week",
        "were",
        "what",
        "when",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "year",
        "years",
        "you",
        "your",
    }
)


class Headline(Contract):
    """One outlet's report of a story, as its feed gives it."""

    source_id: str
    source: str
    title: str
    url: str
    summary: str = ""
    published_at: datetime
    # False when the outlet allows only its feed to be read, not its articles.
    readable: bool = True
    # The feed this headline was read from.
    feed: str = ""
    # From the news store: whether the report's text is kept, the DOIs and
    # arXiv numbers its page links, and the outlet whose text it repeats.
    stored: bool = False
    thin: bool = False
    studies: tuple[str, ...] = ()
    same_text_as: str = ""


class Story(Contract):
    """Reports of one story, the most representative first.

    ``outlets`` counts the different outlets reporting it.
    """

    id: str
    title: str
    outlets: int = Field(ge=1)
    published_at: datetime
    headlines: tuple[Headline, ...]


class News(Contract):
    """Recent stories, those carried by the most outlets first, then the newest."""

    stories: tuple[Story, ...]
    fetched_at: datetime
    days: int
    outlets: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()
    # With a news store: when the feeds were last read into it (None if never),
    # and how many reports of the period it holds, with and without their text.
    kept: bool = False
    refreshed_at: datetime | None = None
    reports: int = 0
    with_text: int = 0


@dataclass
class FetchJob:
    """The progress of one bulk fetch of report text."""

    total: int
    outlets: int
    done: int = 0
    failed: int = 0
    running: bool = True
    stopped: bool = False
    problems: list[str] = field(default_factory=list)

    def view(self) -> dict[str, object]:
        return {
            "total": self.total,
            "outlets": self.outlets,
            "done": self.done,
            "failed": self.failed,
            "running": self.running,
            "stopped": self.stopped,
            "problems": self.problems[:5],
        }


def _phrases(text: str) -> set[str]:
    """Four-word runs from the opening of a text, for comparing two reports."""
    words = re.findall(r"[a-z0-9]+", text[:6000].casefold())
    return {" ".join(words[n : n + 4]) for n in range(len(words) - 3)}


def mark_copies(reports: list[Headline], texts: dict[str, str]) -> list[Headline]:
    """Mark reports of one story whose text another outlet already carries.

    Outlets often publish one agency's report. The earliest keeps its place and
    each later one that shares most of its phrases is marked with that outlet's
    name, so two copies are not read as two independent accounts.
    """
    known = [item for item in reports if item.url in texts]
    known.sort(key=lambda item: item.published_at)
    phrases = {item.url: _phrases(texts[item.url]) for item in known}
    copies: dict[str, str] = {}
    for position, item in enumerate(known):
        for earlier in known[:position]:
            if earlier.source_id == item.source_id or earlier.url in copies:
                continue
            first, second = phrases[earlier.url], phrases[item.url]
            shared = len(first & second)
            if shared and shared / min(len(first), len(second)) >= _SAME_TEXT:
                copies[item.url] = earlier.source
                break
    return [
        item.model_copy(update={"same_text_as": copies[item.url]})
        if item.url in copies
        else item
        for item in reports
    ]


def story_words(text: str) -> list[str]:
    """Distinctive words, with common endings removed so plurals and tenses match."""
    found = []
    for word in re.findall(r"[a-z0-9][a-z0-9'’-]+", text.casefold()):
        word = re.sub(r"['’]s$", "", word).strip("'’-")
        if len(word) < 3 or word in _COMMON:
            continue
        for ending in ("ies", "ing", "ed", "es", "s"):
            if word.endswith(ending) and len(word) - len(ending) >= 4:
                word = word[: -len(ending)]
                break
        found.append(word)
    return found


def group_stories(headlines: list[Headline]) -> list[Story]:
    """Group headlines that report the same story, without a model.

    Each headline becomes a weighted bag of words (a title counts twice, and
    words used by many headlines count for little). Two headlines from different
    outlets join one story when their bags are similar enough; an outlet's own
    headlines are joined only through another outlet's.
    """
    bags = [
        Counter(story_words(item.title) * 2 + story_words(item.summary[:300]))
        for item in headlines
    ]
    used = Counter(word for bag in bags for word in bag)
    total = len(bags)
    vectors: list[dict[str, float]] = []
    for bag in bags:
        weights = {
            word: (1 + math.log(count)) * math.log(1 + total / used[word])
            for word, count in bag.items()
            # A word in a fifth of all headlines says nothing about a story.
            if used[word] <= max(total * 0.2, 5)
        }
        length = math.sqrt(sum(value * value for value in weights.values())) or 1.0
        vectors.append({word: value / length for word, value in weights.items()})

    def similarity(first: int, second: int) -> float:
        small, large = sorted((vectors[first], vectors[second]), key=len)
        return sum(value * large.get(word, 0.0) for word, value in small.items())

    group = list(range(total))

    def root(position: int) -> int:
        while group[position] != position:
            group[position] = group[group[position]]
            position = group[position]
        return position

    closeness = [0.0] * total
    for first in range(total):
        for second in range(first + 1, total):
            if headlines[first].source_id == headlines[second].source_id:
                continue
            score = similarity(first, second)
            if score >= _SAME_STORY:
                group[root(first)] = root(second)
                closeness[first] += score
                closeness[second] += score
    members: dict[int, list[int]] = {}
    for position in range(total):
        members.setdefault(root(position), []).append(position)
    stories = []
    for positions in members.values():
        # The headline most like the others leads; the rest follow, newest first.
        positions.sort(
            key=lambda p: (-closeness[p], -headlines[p].published_at.timestamp())
        )
        reports = tuple(headlines[p] for p in positions)
        stories.append(
            Story(
                id=hashlib.sha256(reports[0].url.encode()).hexdigest()[:12],
                title=reports[0].title,
                outlets=len({item.source_id for item in reports}),
                published_at=max(item.published_at for item in reports),
                headlines=reports,
            )
        )
    stories.sort(key=lambda story: (-story.outlets, -story.published_at.timestamp()))
    return stories


class NewsDesk:
    """Reads every outlet's science feeds and groups what they report.

    One desk serves an application. Without a store the list is read at most
    once per ``[limits].feed_cache_seconds`` and kept in memory. With a store,
    feeds are read only when a refresh is asked for: each refresh adds the
    reports it finds, and the list is built from what the store holds for the
    period asked about. Requests use the bounded fetcher, with robots rules,
    size limits, and timeouts, and a request budget of their own rather than a
    conversation's.
    """

    def __init__(
        self,
        settings: Settings,
        registry: SourceRegistry,
        store: NewsStore | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry
        self.store = store
        self.job: FetchJob | None = None
        self._task: asyncio.Task[None] | None = None
        self._news: News | None = None
        self._problems: tuple[str, ...] = ()
        self._lock = asyncio.Lock()

    def outlets(self) -> tuple[Source, ...]:
        return tuple(s for s in self.registry.list() if s.science_feeds)

    def _days(self, days: int | None) -> int:
        return min(max(days or self.settings.sources.recent_days, 1), MAX_DAYS)

    async def news(
        self, *, refresh: bool = False, days: int | None = None, fill: bool = False
    ) -> News:
        """The stories of a period.

        Without a store, read again when the kept list is old or on request.
        With one, read only on ``refresh``, or with ``fill`` when the store has
        never been filled, so that a question about the news has an answer.
        """
        async with self._lock:
            if self.store is not None:
                if refresh or (fill and self.store.refreshed_at is None):
                    await self._refresh_store()
                return self._stored_news(self._days(days))
            kept = self._news
            age = self.settings.limits.feed_cache_seconds
            if (
                kept is not None
                and not refresh
                and datetime.now(UTC) - kept.fetched_at < timedelta(seconds=age)
            ):
                return kept
            self._news = await self._read()
            return self._news

    async def _refresh_store(self) -> None:
        assert self.store is not None
        now = datetime.now(UTC)
        headlines, problems = await self._headlines(now)
        self._problems = tuple(problems)
        self.store.add(
            [
                StoredReport(
                    item.url,
                    item.source_id,
                    item.source,
                    item.title,
                    item.summary,
                    item.published_at,
                    item.feed,
                    None,
                    (),
                    "",
                )
                for item in headlines
            ],
            now,
        )

    def _stored_headlines(self, days: int) -> tuple[list[Headline], dict[str, str]]:
        """The store's reports of a period from enabled outlets, and their texts."""
        assert self.store is not None
        now = datetime.now(UTC)
        enabled = {source.id: source for source in self.outlets()}
        headlines = []
        texts = {}
        for item in self.store.reports(now - timedelta(days=days), now):
            source = enabled.get(item.source_id)
            if source is None:
                continue
            headlines.append(
                Headline(
                    source_id=item.source_id,
                    source=source.name,
                    title=item.title,
                    url=item.url,
                    summary=item.summary,
                    published_at=item.published_at,
                    readable="article" in source.capabilities,
                    feed=item.feed,
                    stored=item.text is not None,
                    thin=item.text is not None and len(item.text) < _THIN,
                    studies=item.studies,
                )
            )
            if item.text is not None:
                texts[item.url] = item.text
        return headlines, texts

    def _stored_news(self, days: int) -> News:
        assert self.store is not None
        headlines, texts = self._stored_headlines(days)
        stories = [
            story.model_copy(
                update={"headlines": tuple(mark_copies(list(story.headlines), texts))}
            )
            if story.outlets > 1
            else story
            for story in group_stories(headlines)[: MAX_STORIES * 2]
        ]
        refreshed = self.store.refreshed_at
        return News(
            stories=tuple(stories),
            fetched_at=refreshed or datetime.now(UTC),
            days=days,
            outlets=tuple(source.id for source in self.outlets()),
            problems=self._problems,
            kept=True,
            refreshed_at=refreshed,
            reports=len(headlines),
            with_text=len(texts),
        )

    def plan(
        self, scope: Literal["several", "all"], days: int | None = None
    ) -> list[Headline]:
        """The reports a bulk fetch would read: readable, and not yet tried.

        ``several`` keeps to stories carried by more than one outlet, where the
        text is needed to compare coverage; ``all`` takes every report.
        """
        if self.store is None:
            raise InputError("Reports are not being kept in this launch.")
        tried = {
            item.url
            for item in self.store.reports(
                datetime.now(UTC) - timedelta(days=self._days(days)),
                datetime.now(UTC),
            )
            if item.text is not None
            or (
                item.problem
                and item.fetched_at is not None
                and datetime.now(UTC) - item.fetched_at < _RETRY
            )
        }
        headlines, _ = self._stored_headlines(self._days(days))
        wanted = [
            item
            for story in group_stories(headlines)
            if scope == "all" or story.outlets > 1
            for item in story.headlines
            if item.readable and item.url not in tried
        ]
        return wanted[:MAX_FETCH]

    def start_fetch(
        self, scope: Literal["several", "all"], days: int | None = None
    ) -> FetchJob:
        """Begin reading the planned reports in the background of this launch."""
        if self.job is not None and self.job.running:
            raise InputError("A fetch is already running.")
        wanted = self.plan(scope, days)
        job = FetchJob(len(wanted), len({item.source_id for item in wanted}))
        self.job = job
        self._task = asyncio.create_task(self._fetch(job, wanted))
        return job

    def stop_fetch(self) -> None:
        if self._task is not None and self.job is not None and self.job.running:
            self.job.stopped = True
            self._task.cancel()

    async def _fetch(self, job: FetchJob, wanted: list[Headline]) -> None:
        assert self.store is not None
        store = self.store
        by_outlet: dict[str, list[Headline]] = {}
        for item in wanted:
            by_outlet.setdefault(item.source_id, []).append(item)
        gate = asyncio.Semaphore(_PARALLEL)
        chars = self.settings.limits.max_item_chars

        async def outlet(reports: list[Headline]) -> None:
            # An article costs a request, more if it redirects, and the
            # outlet's robots file costs one.
            limits = self.settings.limits.model_copy(
                update={"max_http_requests": min(3 * len(reports) + 3, 100)}
            )
            async with gate, Fetcher(limits) as fetcher:
                for position, item in enumerate(reports):
                    if position:
                        await asyncio.sleep(_PAUSE)
                    now = datetime.now(UTC)
                    try:
                        page = await fetcher.get(item.url)
                        text = parse_article(page, chars).text[:chars]
                        store.keep_text(item.url, text, identifiers(page.body), now)
                    except RetrievalError as exc:
                        store.keep_problem(item.url, str(exc), now)
                        job.failed += 1
                        problem = f"{item.source}: {exc}"
                        if problem not in job.problems:
                            job.problems.append(problem)
                    job.done += 1

        try:
            await asyncio.gather(*(outlet(reports) for reports in by_outlet.values()))
        finally:
            job.running = False

    async def _read(self) -> News:
        now = datetime.now(UTC)
        headlines, problems = await self._headlines(now)
        return News(
            stories=tuple(group_stories(headlines)[:MAX_STORIES]),
            fetched_at=now,
            days=self.settings.sources.recent_days,
            outlets=tuple(source.id for source in self.outlets()),
            problems=tuple(problems),
        )

    async def _headlines(self, now: datetime) -> tuple[list[Headline], list[str]]:
        """What every outlet's science feeds list now, and which could not be read."""
        days = self.settings.sources.recent_days
        gate = asyncio.Semaphore(_PARALLEL)
        outlets = self.outlets()

        async def one(source: Source) -> tuple[list[Headline], list[str]]:
            found: dict[str, Headline] = {}
            problems = []
            # A feed costs a request, more if it redirects, and each host's
            # robots file costs one.
            limits = self.settings.limits.model_copy(
                update={"max_http_requests": 3 * len(source.science_feeds) + 3}
            )
            async with gate, Fetcher(limits) as fetcher:
                for url in source.science_feeds:
                    try:
                        items, _ = parse_feed(await fetcher.get(url))
                    except RetrievalError as exc:
                        problems.append(f"{source.name}: {exc}")
                        continue
                    dated = [
                        item
                        for item in items
                        if item.published_at is not None
                        and timedelta(0)
                        <= now - item.published_at
                        <= timedelta(days=days)
                        and not _NOT_NEWS.search(item.title)
                    ]
                    dated.sort(key=lambda item: item.published_at or now, reverse=True)
                    for item in dated[:_PER_FEED]:
                        found.setdefault(
                            item.url,
                            Headline(
                                source_id=source.id,
                                source=source.name,
                                title=item.title[:300],
                                url=item.url,
                                summary=""
                                if item.text == item.title
                                else item.text[:400],
                                published_at=item.published_at or now,
                                readable="article" in source.capabilities,
                                feed=url,
                            ),
                        )
            return list(found.values()), problems

        results = await asyncio.gather(*(one(source) for source in outlets))
        headlines = [item for found, _ in results for item in found]
        return headlines, [problem for _, problems in results for problem in problems]
