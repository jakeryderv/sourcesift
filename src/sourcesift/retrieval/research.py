"""Per-run retrieval state: source constraints, evidence, freshness, and budgets."""

import asyncio
import hashlib
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from sourcesift.artifacts import (
    CITATION,
    MAX_ARTIFACTS,
    artifact_problem,
    citations_in,
    separate_citations,
)
from sourcesift.core.config import Settings
from sourcesift.literature import (
    LiteratureParams,
    Paper,
    candidates,
    identifiers,
    lookup,
    search_papers,
)
from sourcesift.matching import MAX_UNCHECKED, Matcher, MatchError, choose
from sourcesift.models import Artifact, Evidence, Reference, ResearchWindow
from sourcesift.news import News, story_words
from sourcesift.newsstore import NewsStore
from sourcesift.retrieval.http import Fetcher, Page, PageCache
from sourcesift.retrieval.parsing import (
    ParsedItem,
    discover_feeds,
    parse_article,
    parse_feed,
)
from sourcesift.retrieval.urls import RetrievalError, hostname, normalize_url
from sourcesift.sources import Source, SourceRegistry

WindowName = Literal["recent", "today", "this_week", "any"]
MAX_NEWS_STORIES = 8
_REPORTS_PER_STORY = 4


def make_window(label: WindowName, settings: Settings, now: datetime) -> ResearchWindow:
    """Today/week use local midnight (Monday for week); recent is a rolling window."""
    local = now.astimezone(ZoneInfo(settings.sources.timezone))
    start = None
    if label == "recent":
        start = now - timedelta(days=settings.sources.recent_days)
    elif label in {"today", "this_week"}:
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        if label == "this_week":
            start -= timedelta(days=local.weekday())
    return ResearchWindow(
        label=label, timezone=settings.sources.timezone, start=start, end=now
    )


def _problems(exc: ValidationError) -> str:
    """Field names and messages only; never the rejected input."""
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc']) or 'value'}: {error['msg']}"
        for error in exc.errors(include_input=False, include_url=False)[:5]
    )


def _trim_url(value: str) -> str:
    """Drop sentence punctuation after a link, keeping a bracket the link opened."""
    pairs = {")": "(", "]": "[", "}": "{"}
    while value and value[-1] in ".,;:!?)]}":
        last = value[-1]
        if last in pairs and value.count(pairs[last]) >= value.count(last):
            break
        value = value[:-1]
    return value


# How many of the closest papers, and of the closest reviews beyond them, are
# put to the decision model.
JUDGED = 20
JUDGED_REVIEWS = 4


class Research:
    """Bounded shared tool implementation, independent of the model framework."""

    def __init__(
        self,
        settings: Settings,
        registry: SourceRegistry,
        fetcher: Fetcher,
        prompt: str,
        *,
        now: datetime | None = None,
        previous: dict[str, Evidence] | None = None,
        next_id: int = 1,
        cache: PageCache | None = None,
        artifacts: dict[str, Artifact] | None = None,
        news: Callable[[], Awaitable[News]] | None = None,
        matcher: Matcher | None = None,
        kept: NewsStore | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry
        # News reports kept on this computer: a report whose text is already
        # there is not requested again, and one read here is kept.
        self.kept = kept
        # Reads the application's grouped science news; None when there is none.
        self.news = news
        # Ranks and judges papers against a report; None leaves only the search.
        self.matcher = matcher
        # Article URL -> DOIs and arXiv numbers its page links, read this run.
        self.linked: dict[str, list[str]] = {}
        # Artifact ID -> artifact, including earlier turns'; ``written`` is this run's.
        self.artifacts = dict(artifacts or {})
        self.written: list[str] = []
        self.fetcher = fetcher
        self.cache = cache
        self.now = now or datetime.now(UTC)
        self.window: ResearchWindow | None = None
        self.selected: list[str] = []
        # Outlets whose reports science_news listed. They are reported with the
        # selected sources but do not count against the source limit, because
        # the application's news desk read them, not this request.
        self.scanned: list[str] = []
        # Likewise the paper search, once it has been used.
        self.searched: list[str] = []
        self._notes: list[str] = []
        self.evidence: dict[str, Evidence] = {}
        self.previous = dict(previous or {})
        self.allowed: set[str] = set()
        self.direct: set[str] = set()
        for value in re.findall(r"https?://[^\s<>\"']+", prompt):
            try:
                self.direct.add(normalize_url(_trim_url(value)))
            except RetrievalError:
                pass
        self.allowed.update(self.direct)
        self.allowed.update(self.previous)
        self.only: tuple[str, ...] | None = None
        self.attempted = False
        self.articles = 0
        self._read: set[str] = set()
        self._next_id = next_id
        # What tool replies have already shown the model, by evidence key.
        self._sent: dict[str, Evidence] = {}
        self._fingerprints: dict[str, bytes] = {}

    @property
    def all_evidence(self) -> dict[str, Evidence]:
        """Current evidence supersedes earlier snapshots with the same identity."""
        return self.previous | self.evidence

    @property
    def next_id(self) -> int:
        """Next unused citation number, including IDs removed by date validation."""
        return self._next_id

    def note(self, text: str) -> None:
        if text not in self._notes:
            self._notes.append(text)

    def limitations_for(self, references: tuple[Reference, ...]) -> list[str]:
        """Combine run-wide gaps with limitations of the evidence actually cited."""
        notes = list(self._notes)
        if self.attempted and not self.evidence:
            notes.append(
                "No usable evidence was retrieved for this window; current reporting could not be verified."
            )
        notes.extend(warning for ref in references for warning in ref.limitations)
        return list(dict.fromkeys(notes))

    @property
    def limitations(self) -> list[str]:
        """Current coverage and evidence limitations, refreshed after upgrades."""
        return self.limitations_for(tuple(self.evidence.values()))

    def _reply(self) -> dict[str, object]:
        """What a tool call found: evidence that is new or changed since the last reply.

        Evidence the model has already been sent is named by ID only, so a run
        that reads several articles does not pay for the same text each time.
        """
        fresh = [
            item for key, item in self.evidence.items() if self._sent.get(key) != item
        ]
        earlier = [
            item.id
            for key, item in self.evidence.items()
            if self._sent.get(key) == item
        ]
        self._sent = dict(self.evidence)
        reply: dict[str, object] = {
            "window": self.window.model_dump(mode="json") if self.window else None,
            "evidence": [item.model_dump(mode="json") for item in fresh],
            "limitations": self.limitations,
        }
        if earlier:
            reply["unchanged_evidence_ids"] = earlier
        return reply

    async def research(
        self,
        source_ids: list[str],
        direct_urls: list[str],
        only_sources: list[str],
        window: WindowName = "recent",
    ) -> dict[str, object]:
        """Read selected feeds or user-supplied URLs; call before read_article.

        Select IDs semantically from the catalog. For a request limited to named
        publications, pass their exact names in only_sources (even if unknown).
        An unknown/disabled publication never falls back to another source.
        Pass direct_urls only for links present in the task. window is recent
        (configured rolling days), today, this_week (Monday), or any for an article
        summary with no freshness requirement. Constraints cannot change mid-run.
        Feed summaries are evidence, not proof that a full article was fetched.
        """
        self.attempted = True
        if self.window is None:
            self.window = make_window(window, self.settings, self.now)
            self.only = tuple(only_sources)
        elif window != self.window.label or tuple(only_sources) != self.only:
            self.note(
                "Source constraints and time window cannot change during a request."
            )
            return self._reply()
        resolved_only = [self.registry.resolve(name) for name in self.only or ()]
        if any(source is None for source in resolved_only):
            self.note(
                "A requested publication is unknown or disabled; no substitute sources were retrieved."
            )
            return self._reply()
        allowed_ids = {source.id for source in resolved_only if source is not None}
        for name in source_ids:
            source = self.registry.resolve(name)
            if source is None:
                self.note("A selected source is unknown or disabled.")
                continue
            if self.only and source.id not in allowed_ids:
                self.note("A source outside the requested publications was skipped.")
                continue
            if source.id in self.selected:
                continue
            if len(self.selected) >= self.settings.limits.max_sources:
                self.note("Source limit reached; coverage is partial.")
                break
            self.selected.append(source.id)
            try:
                await self._source(source)
            except RetrievalError as exc:
                self.note(f"{source.name}: {exc}")
        for url in direct_urls[: self.settings.limits.max_articles]:
            try:
                normalized = normalize_url(url)
                if normalized not in self.direct:
                    raise RetrievalError("Direct URL was not present in the task.")
                # Named-only is a semantic evidence constraint, not a domain sandbox.
                if self.only:
                    raise RetrievalError(
                        "Use the named publication's registered feed for a named-only request."
                    )
                await self._article(normalized)
            except RetrievalError as exc:
                self.note(str(exc))
        if len(direct_urls) > self.settings.limits.max_articles:
            self.note("Article limit reached; coverage is partial.")
        return self._reply()

    async def search_papers(
        self,
        query: str,
        kind: Literal["any", "reviews"] = "any",
        order: Literal["relevance", "most_cited", "newest"] = "relevance",
        since_year: int | None = None,
    ) -> dict[str, object]:
        """Search research papers in Europe PMC and arXiv.

        query is a few subject words as a researcher would write them, or the
        title or DOI of one paper to look it up. kind "reviews" keeps reviews,
        systematic reviews, and meta-analyses. order "most_cited" finds
        established work and "newest" the latest. since_year leaves out older
        papers. Each paper found is evidence to cite, read by its abstract
        only. Papers are kept whatever the request's date window, and a request
        limited to named publications may still search them.
        """
        self.attempted = True
        if self.window is None:
            self.window = make_window("recent", self.settings, self.now)
            self.only = ()
        source = self.registry.resolve("literature")
        if source is None:
            self.note("The research literature is switched off for this conversation.")
            return self._reply()
        try:
            params = LiteratureParams(
                query=query, kind=kind, order=order, since_year=since_year
            )
        except ValidationError as exc:
            # Returned to the model to correct, not recorded as a coverage gap.
            return self._reply() | {"error": f"Invalid search: {_problems(exc)}"}
        if source.id not in self.searched:
            self.searched.append(source.id)

        async def get(url: str) -> Page:
            # The indexes document these addresses for programs to call, while
            # their robots rules, written for crawlers, disallow them.
            return await self.fetcher.get(url, robots=False)

        try:
            papers, problems = await search_papers(
                params, get, self.settings.limits.max_items_per_source
            )
        except RetrievalError as exc:
            self.note(f"{source.name}: {exc}")
            return self._reply()
        if not papers:
            self.note(f"{source.name}: the search returned no papers.")
        for problem in problems:
            self.note(f"{source.name}: {problem}")
        for paper in papers:
            item = ParsedItem(
                paper.title, paper.url, paper.text, paper.author, paper.published_at
            )
            self._add(
                item,
                paper.page,
                source.id,
                "paper",
                publisher=paper.publisher,
                limitations=paper.limitations,
            )
        return self._reply()

    async def find_research(
        self, queries: list[str], report_id: str = "", claim: str = ""
    ) -> dict[str, object]:
        """Find the research behind a news report, already checked for relevance.

        Use this once to set a report beside the research. report_id is the
        evidence ID of the report, read in full with read_article or research
        first; for several outlets' reports of one story give the fullest.
        queries are two or three searches in a researcher's terms: one for the
        report's specific finding, one for its broader subject. With no report,
        give the claim in a sentence instead. The application looks up any
        study the report links, gathers many candidate papers, and keeps only
        those a separate check judged relevant. The reply's "papers" gives each
        kept paper's role: "study" is the study the report describes, "related"
        bears on its claims, "review" gives the field's background, and
        "unchecked" was ranked by similarity but not checked. "study_found"
        false means the study was not in any index searched: say so. Papers
        are read by abstract only.
        """
        self.attempted = True
        if self.window is None:
            self.window = make_window("recent", self.settings, self.now)
            self.only = ()
        source = self.registry.resolve("literature")
        if source is None:
            self.note("The research literature is switched off for this conversation.")
            return self._reply()
        key = report_id.strip().strip("[]")
        report = next((e for e in self.all_evidence.values() if e.id == key), None)
        if key and report is None:
            return self._reply() | {"error": f"There is no evidence {key}."}
        if report is not None and report.kind == "feed_summary":
            return self._reply() | {
                "error": f"{key} is only a feed summary; read the report first."
            }
        wanted = [
            " ".join(query.split())[:200]
            for query in queries
            if isinstance(query, str) and len(query.strip()) >= 3
        ][:4]
        about = (
            f"{report.title}\n\n{report.text}" if report else " ".join(claim.split())
        )
        if not wanted or len(about) < 20:
            return self._reply() | {
                "error": "Give one to four queries, and a report_id or a claim."
            }
        if source.id not in self.searched:
            self.searched.append(source.id)
        secret = self.settings.literature.openalex_api_key
        openalex_key = secret.get_secret_value() if secret else None

        async def get(url: str) -> Page:
            return await self.fetcher.get(url, robots=False)

        named = (
            list(
                dict.fromkeys(
                    [*self.linked.get(report.url, []), *identifiers(report.text)]
                )
            )[:4]
            if report
            else []
        )

        async def look_up(name: str) -> Paper | None:
            try:
                return await lookup(name, get, openalex_key)
            except RetrievalError:
                return None

        # The linked studies and the pool are independent, so asked together.
        gathering = asyncio.create_task(candidates(wanted, get, openalex_key))
        looked_up = await asyncio.gather(*(look_up(name) for name in named))
        pool, problems = await gathering
        linked = [paper for paper in looked_up if paper is not None]
        for problem in problems:
            self.note(f"{source.name}: {problem}")
        marks = {paper.url.casefold() for paper in linked}
        pool = [paper for paper in pool if paper.url.casefold() not in marks]
        roles = await self._match(about, linked, pool)
        listed = []
        for paper, role in roles:
            item = ParsedItem(
                paper.title, paper.url, paper.text, paper.author, paper.published_at
            )
            if self._add(
                item,
                paper.page,
                source.id,
                "paper",
                publisher=paper.publisher,
                limitations=paper.limitations,
            ):
                listed.append(
                    {
                        "evidence_id": self.evidence[paper.url].id,
                        "role": role,
                        "title": paper.title,
                    }
                )
        found = any(entry["role"] == "study" for entry in listed)
        if named and not found:
            self.note(
                f"The report links {', '.join(named)}, which "
                + (
                    "was not confirmed as the study it describes."
                    if linked
                    else "no index searched holds."
                )
            )
        if not listed:
            self.note(f"{source.name}: no paper was judged relevant to the report.")
        return self._reply() | {
            "papers": listed,
            "study_found": found,
            "candidates_considered": len(pool) + len(linked),
        }

    async def _match(
        self, about: str, linked: list[Paper], pool: list[Paper]
    ) -> list[tuple[Paper, str]]:
        """The papers to keep and each one's role, by ranking then deciding."""
        ranked = pool
        if self.matcher is not None and pool:
            try:
                scores = await self.matcher.similarity(
                    about, [f"{paper.title}\n{paper.text}" for paper in pool]
                )
                order = sorted(range(len(pool)), key=lambda n: scores[n], reverse=True)
                ranked = [pool[n] for n in order]
            except MatchError:
                self.note(
                    "Papers could not be ranked by similarity; search order was used."
                )
        # The closest papers, and the closest reviews even when studies crowd
        # them out, since background is judged by a looser question.
        short = ranked[:JUDGED]
        short += [paper for paper in ranked[JUDGED:] if paper.review][:JUDGED_REVIEWS]
        considered = [*linked, *short]
        if self.matcher is not None and considered:
            try:
                decisions = await self.matcher.decide(
                    about, [f"{paper.title}\n{paper.text}" for paper in considered]
                )
            except MatchError:
                decisions = []
            if any(decision is not None for decision in decisions):
                kept = choose(
                    decisions,
                    [paper.review for paper in considered],
                    [n < len(linked) for n in range(len(considered))],
                )
                order = {"study": 0, "related": 1, "review": 2}
                return sorted(
                    ((considered[n], role) for n, role in kept.items()),
                    key=lambda pair: order[pair[1]],
                )
        self.note(
            "The papers' relevance was not checked; they are the closest matches only."
        )
        return [(paper, "unchecked") for paper in considered[:MAX_UNCHECKED]]

    async def science_news(self, topic: str = "") -> dict[str, object]:
        """List recent science, health, and technology stories across outlets.

        The reply's "stories" groups the outlets reporting each story, those
        carried by the most outlets first; each report is a feed summary added
        to the evidence. Pass a few topic words to keep only matching stories,
        or nothing for the top stories. Use read_article on the reports that
        matter. The list covers the catalog's science outlets for the recent
        window only; it is not a search of the web or of older news.
        """
        self.attempted = True
        if self.news is None:
            self.note("The science news list is not available in this run.")
            return self._reply()
        if self.window is None:
            self.window = make_window("recent", self.settings, self.now)
            self.only = ()
        try:
            news = await self.news()
        except RetrievalError as exc:
            self.note(f"Science news: {exc}")
            return self._reply()
        named = {
            source.id
            for source in (self.registry.resolve(name) for name in self.only or ())
            if source is not None
        }
        wanted = set(story_words(topic))
        ranked = []
        for story in news.stories:
            # One report per outlet, from outlets enabled for this request.
            reports = {}
            for item in story.headlines:
                if self.registry.resolve(item.source_id) is None:
                    continue
                if self.only and item.source_id not in named:
                    continue
                reports.setdefault(item.source_id, item)
            if not reports:
                continue
            words = {
                word
                for item in story.headlines
                for word in story_words(f"{item.title} {item.summary}")
            }
            if wanted and not wanted & words:
                continue
            ranked.append((len(wanted & words), story, list(reports.values())))
        if wanted:
            ranked.sort(key=lambda entry: -entry[0])
        stories = []
        for _, story, reports in ranked[:MAX_NEWS_STORIES]:
            listed = []
            for item in reports[:_REPORTS_PER_STORY]:
                # Provenance: the feed the desk read it from, and when.
                origin = item.feed or item.url
                page = Page(origin, origin, b"", "", fetched_at=news.fetched_at)
                parsed = ParsedItem(
                    item.title,
                    item.url,
                    item.summary or item.title,
                    None,
                    item.published_at,
                )
                self._add(parsed, page, item.source_id, "feed_summary")
                if item.url in self.evidence:
                    if item.source_id not in self.scanned:
                        self.scanned.append(item.source_id)
                    listed.append(
                        {
                            "outlet": item.source,
                            "evidence_id": self.evidence[item.url].id,
                        }
                    )
            if listed:
                stories.append(
                    {
                        # Titled by a report that is listed, not one left out.
                        "story": reports[0].title,
                        "outlets": len(listed),
                        "reports": listed,
                    }
                )
        if not stories:
            self.note(
                "No recent science story matched the topic."
                if wanted
                else "The science news list has no stories from the enabled outlets."
            )
        for problem in news.problems[:5]:
            self.note(f"Science news: {problem}")
        return self._reply() | {"stories": stories}

    async def write_artifact(
        self, title: str, markdown: str, artifact_id: str = ""
    ) -> dict[str, object]:
        """Write or revise an artifact: a document the user keeps and can export.

        markdown is the whole document: headings and prose in plain Markdown,
        [S1] citations for every external claim. Do not write a title heading,
        a YAML header, a reference list, code that runs, HTML, or images; the
        application adds the title, date, and references. To revise, pass the
        artifact_id of an existing artifact and the full new text.
        """
        markdown = separate_citations(markdown)
        key = artifact_id.strip().strip("[]")
        existing = self.artifacts.get(key) if key else None
        if key and existing is None:
            known = ", ".join(self.artifacts) or "none"
            return {"error": f"There is no artifact {key}. Artifacts: {known}."}
        problem = artifact_problem(
            title,
            markdown,
            evidence_ids=(item.id for item in self.all_evidence.values()),
            max_chars=self.settings.limits.max_artifact_chars,
        )
        if problem:
            return {"error": problem}
        if existing is None and len(self.artifacts) >= MAX_ARTIFACTS:
            return {"error": "This conversation has reached its limit on artifacts."}
        number = 1 + max((int(name[1:]) for name in self.artifacts), default=0)
        artifact = Artifact(
            id=existing.id if existing else f"A{number}",
            title=" ".join(title.split())[:120],
            markdown=markdown.strip(),
            version=existing.version + 1 if existing else 1,
            updated_at=self.now,
        )
        self.artifacts[artifact.id] = artifact
        if artifact.id not in self.written:
            self.written.append(artifact.id)
        return {
            "artifact": artifact.id,
            "title": artifact.title,
            "version": artifact.version,
        }

    def written_text(self) -> str:
        """The text of every artifact written or revised in this run."""
        return "\n".join(self.artifacts[key].markdown for key in self.written)

    def cited(self, answer: str) -> set[str]:
        """Evidence the answer or this run's artifacts cite."""
        return citations_in(answer + "\n" + self.written_text())

    async def read_article(self, url: str) -> dict[str, object]:
        """Read a returned article link for detail, within the original constraints.

        Only user-provided URLs or links in retrieved evidence are eligible.
        Links may redirect or cite other publishers: use the actual publisher and
        provenance, and never attribute linked reporting to the original source.
        """
        self.attempted = True
        try:
            if self.window is None:
                if normalize_url(url) not in self.previous:
                    raise RetrievalError(
                        "Call research first to establish a window and source constraints."
                    )
                self.window = make_window("any", self.settings, self.now)
                self.only = ()
            normalized = normalize_url(url)
            if normalized not in self.allowed or (
                self.only and normalized not in self.evidence
            ):
                raise RetrievalError(
                    "Article URL is outside the retrieved evidence or original task."
                )
            await self._article(normalized)
        except RetrievalError as exc:
            self.note(str(exc))
        return self._reply()

    async def _feed_page(self, url: str) -> Page:
        """Fetch a feed or its discovery page, reusing this conversation's recent copy.

        A cached page costs no request; it passed the robots check when fetched.
        Articles are never cached, so reading one always retrieves it again.
        """
        key = normalize_url(url)
        cached = self.cache.get(key) if self.cache is not None else None
        if cached is not None:
            return cached
        page = await self.fetcher.get(url)
        if self.cache is not None:
            self.cache.set(key, page)
        return page

    async def _source(self, source: Source) -> None:
        if "query" in source.capabilities:
            raise RetrievalError("This source is searched with search_papers.")
        if "feed" not in source.capabilities:
            raise RetrievalError("This source does not offer feed access.")
        feeds = source.feeds
        if not feeds:
            feeds = discover_feeds(await self._feed_page(source.website))
            if not feeds:
                raise RetrievalError("No RSS/Atom feed was declared by the website.")
        count = 0
        for url in feeds:
            try:
                page = await self._feed_page(url)
                items, malformed = parse_feed(page)
                if malformed:
                    self.note(
                        f"{source.name}: feed is malformed; only usable entries were considered."
                    )
                if not items:
                    self.note(f"{source.name}: feed contained no usable entries.")
                # Prefer recent dated items, retaining unknown dates with a warning.
                items.sort(
                    key=lambda item: (
                        item.published_at
                        or item.updated_at
                        or datetime.min.replace(tzinfo=UTC)
                    ),
                    reverse=True,
                )
                for item in items:
                    if self._add(item, page, source.id, "feed_summary"):
                        count += 1
                    if count >= self.settings.limits.max_items_per_source:
                        self.note(
                            f"{source.name}: feed selection is capped at {count} items; coverage is partial."
                        )
                        return
            except RetrievalError as exc:
                self.note(f"{source.name}: {exc}")

    async def _article(self, url: str) -> None:
        if url in self._read:
            return
        if self.articles >= self.settings.limits.max_articles:
            raise RetrievalError("Article limit reached.")
        previous = self.all_evidence.get(url)
        source = (
            self.registry.resolve(previous.source_id)
            if previous and previous.source_id
            else None
        )
        if source and "article" not in source.capabilities:
            raise RetrievalError("This source does not offer article access.")
        self.articles += 1
        self._read.add(url)
        stored = self.kept.report(url) if self.kept else None
        if stored and stored.text and stored.fetched_at:
            # Already read by a bulk fetch or an earlier conversation; the
            # evidence carries the time it was read then.
            page = Page(url, url, b"", "text/html", stored.fetched_at)
            item = ParsedItem(stored.title, url, stored.text, None, stored.published_at)
            self.linked[url] = list(stored.studies)
        else:
            page = await self.fetcher.get(url)
            item = parse_article(page, self.settings.limits.max_item_chars)
            self.linked[item.url] = identifiers(page.body)
            if stored:
                if item.published_at is None:
                    item = replace(item, published_at=stored.published_at)
                if self.kept and item.url == url:
                    self.kept.keep_text(
                        url, item.text, self.linked[item.url], page.fetched_at
                    )
        previous = self.all_evidence.get(url)
        if previous:
            # Explicit article dates take precedence; feed dates fill missing fields.
            item = ParsedItem(
                item.title,
                item.url,
                item.text,
                item.author or previous.author,
                item.published_at or previous.published_at,
                item.updated_at or previous.updated_at,
            )
        source_id = (
            previous.source_id
            if previous
            else stored.source_id
            if stored and self.registry.resolve(stored.source_id)
            else None
        )
        if hostname(page.url).removeprefix("www.") != hostname(url).removeprefix(
            "www."
        ):
            source_id = None
            self.note(
                "An article redirected to a different publisher; see its final URL and publisher."
            )
        self._add(item, page, source_id, "article", replacing=url if previous else None)

    def _add(
        self,
        item: ParsedItem,
        page: Page,
        source_id: str | None,
        kind: Literal["feed_summary", "article", "api_record", "paper"],
        *,
        replacing: str | None = None,
        publisher: str | None = None,
        limitations: tuple[str, ...] = (),
    ) -> bool:
        assert self.window is not None
        date = item.published_at or item.updated_at
        # The date window is about news; a paper is evidence whenever it appeared.
        if (
            kind != "paper"
            and date is not None
            and (
                date > self.window.end
                or (self.window.start is not None and date < self.window.start)
            )
        ):
            self.note(
                "Entries outside the requested date window were excluded; feeds do not provide archive search."
            )
            if replacing:
                self.evidence.pop(replacing, None)
                self.previous.pop(replacing, None)
                self._fingerprints.pop(replacing, None)
            return False
        existing = self.all_evidence.get(item.url) or self.all_evidence.get(
            replacing or item.url
        )
        if item.url in self.evidence and kind == "feed_summary":
            return False
        digest = hashlib.sha256(
            " ".join((item.title + " " + item.text).casefold().split()).encode()
        ).digest()
        if any(
            value == digest
            for url, value in self._fingerprints.items()
            if url not in {item.url, replacing}
        ):
            return False
        if replacing and replacing != item.url:
            self.evidence.pop(replacing, None)
            self.previous.pop(replacing, None)
            self._fingerprints.pop(replacing, None)
        limits = self.settings.limits
        if item.url not in self.evidence and len(self.evidence) >= limits.max_items:
            self.note("Evidence item limit reached; coverage is partial.")
            return False
        remaining = limits.max_evidence_chars - sum(
            len(e.text) for e in self.evidence.values() if e is not existing
        )
        if remaining <= 0:
            self.note("Evidence text limit reached; coverage is partial.")
            return False
        text = item.text[: min(limits.max_item_chars, remaining)]
        warnings = []
        if date is None and kind in {"api_record", "paper"}:
            # A data record or paper states its own period or year in its text.
            pass
        elif date is None:
            warnings.append(
                "Publication/update date is unknown; freshness is unverified."
            )
        elif item.published_at is None:
            warnings.append(
                "Only an update date is available; original publication date is unknown."
            )
        if len(text) < len(item.text):
            warnings.append("Evidence text was truncated to the configured limit.")
        if kind == "feed_summary":
            warnings.append(
                "Only the feed summary was retrieved, not the full article."
            )
        warnings += [" ".join(note.split())[:300] for note in limitations[:4]]
        reference = Evidence(
            id=existing.id if existing else f"S{self._next_id}",
            title=item.title,
            url=item.url,
            requested_url=page.requested_url,
            retrieved_from=page.url,
            publisher=" ".join((publisher or "").split())[:200] or hostname(item.url),
            source_id=source_id,
            author=item.author,
            published_at=item.published_at,
            updated_at=item.updated_at,
            retrieved_at=page.fetched_at,
            kind=kind,
            limitations=tuple(warnings),
            text=text,
        )
        if replacing:
            self.evidence.pop(replacing, None)
        if existing is None:
            self._next_id += 1
        self._fingerprints[item.url] = digest
        self.evidence[item.url] = reference
        self.allowed.add(item.url)
        return True

    def references(self, answer: str) -> tuple[Reference, ...]:
        """Return cited references in first-citation order, never fabricated URLs."""
        by_id = {item.id: item for item in self.all_evidence.values()}
        ids = dict.fromkeys("S" + value for value in CITATION.findall(answer))
        return tuple(
            Reference.model_validate(by_id[key].model_dump(exclude={"text"}))
            for key in ids
            if key in by_id
        )
