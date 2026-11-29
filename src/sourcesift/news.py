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
from datetime import UTC, datetime, timedelta

from pydantic import Field

from sourcesift.contract import Contract
from sourcesift.core.config import Settings
from sourcesift.retrieval.http import Fetcher
from sourcesift.retrieval.parsing import parse_feed
from sourcesift.retrieval.urls import RetrievalError
from sourcesift.sources import Source, SourceRegistry

MAX_STORIES = 80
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
    """Reads every outlet's science feeds and keeps the grouped result for a while.

    One desk serves an application: the list is fetched at most once per
    ``[limits].feed_cache_seconds`` unless a refresh is asked for. Its requests
    use the bounded fetcher, with robots rules, size limits, and timeouts, and a
    request budget of its own rather than a conversation's.
    """

    def __init__(self, settings: Settings, registry: SourceRegistry) -> None:
        self.settings = settings
        self.registry = registry
        self._news: News | None = None
        self._lock = asyncio.Lock()

    def outlets(self) -> tuple[Source, ...]:
        return tuple(s for s in self.registry.list() if s.science_feeds)

    async def news(self, *, refresh: bool = False) -> News:
        """The current stories, read again when the kept list is old or on request."""
        async with self._lock:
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

    async def _read(self) -> News:
        now = datetime.now(UTC)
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
        return News(
            stories=tuple(group_stories(headlines)[:MAX_STORIES]),
            fetched_at=now,
            days=days,
            outlets=tuple(source.id for source in outlets),
            problems=tuple(problem for _, problems in results for problem in problems),
        )
