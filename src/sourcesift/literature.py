"""Research papers from Europe PMC, arXiv, and OpenAlex.

Europe PMC indexes journal articles and preprints, strongest in the life
sciences; arXiv holds preprints in physics, mathematics, computing, and related
fields; OpenAlex indexes papers in every field. All are public and need no key;
OpenAlex allows more requests a day with a free one. Only what an index returns
is read: a paper's details and abstract, never its full text.
"""

import asyncio
import json
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote, unquote, urlencode

import feedparser
from pydantic import Field

from sourcesift.contract import Contract
from sourcesift.retrieval.http import Page
from sourcesift.retrieval.parsing import plain_text
from sourcesift.retrieval.urls import RetrievalError

_EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search?"
_ARXIV = "https://export.arxiv.org/api/query?"
_OPENALEX = "https://api.openalex.org/works"
_OPENALEX_FIELDS = (
    "id,doi,display_name,publication_year,publication_date,type,authorships,"
    "primary_location,cited_by_count,abstract_inverted_index,is_retracted"
)
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.IGNORECASE)
_LINKED_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>?#&,;]+", re.IGNORECASE)
_ARXIV_ID = re.compile(
    r"arxiv(?:\.org/(?:abs|pdf|html)/|:\s?|\.)(\d{4}\.\d{4,5})", re.IGNORECASE
)
# Identifiers that name a news article or a placeholder, not a study: outlets
# that register DOIs for their own reports print them on every page.
_NOT_A_STUDY = (
    "10.5555/",
    "10.1000/",
    "10.1038/scientificamerican",
    "10.1038/d41586",
    "10.1126/science.z",
    "10.64628/",
)
_ABSTRACT_CHARS = 1800
# How long the candidate pool waits for any one index.
_POOL_SECONDS = 8.0
# Papers per search: a few read closely serve better than a long list.
_PER_SEARCH = 6
_ABSTRACT_ONLY = "Only the abstract was read, not the full paper."
_NO_ABSTRACT = "The index holds no abstract for this paper; only its details were read."
_PREPRINT = "Preprint: not peer reviewed."
_RETRACTED = "This paper has been retracted."
_REVIEWS = (
    '(PUB_TYPE:"Review" OR PUB_TYPE:"Systematic Review" OR PUB_TYPE:"Meta-Analysis")'
)
_SORT = {"most_cited": "CITED desc", "newest": "P_PDATE_D desc"}
# Publication types that say how an article was funded or filed, not what it is.
_PLAIN_TYPES = {"journal article", "research-article", "english abstract", "abstract"}
_LABELS = {"review-article": "Review", "case-report": "Case Reports"}
# Words too common to narrow an arXiv search, which requires every word.
_COMMON = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "were",
        "what",
        "which",
        "with",
    }
)


@dataclass(frozen=True)
class Paper:
    """One paper as an index describes it, with the page it was read from.

    ``text`` is what the model reads: the paper's details and its abstract.
    ``limitations`` are shown with every citation of the paper.
    """

    title: str
    url: str
    text: str
    page: Page
    author: str | None = None
    published_at: datetime | None = None
    publisher: str | None = None
    limitations: tuple[str, ...] = ()
    # A review, systematic review, or meta-analysis, as the index labels it.
    review: bool = False


def json_object(page: Page) -> dict[str, object]:
    try:
        data = json.loads(page.body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RetrievalError("The data service returned an unexpected response.")
    return data


def one_line(value: object, limit: int = 300) -> str:
    """One bounded line from an untrusted field; absent values become empty."""
    return " ".join(str(value).split())[:limit] if value is not None else ""


def number(value: object) -> float | None:
    """A finite number from an untrusted field, or None."""
    try:
        result = float(str(value).replace(",", ""))
    except ValueError:
        return None
    return result if math.isfinite(result) else None


class LiteratureParams(Contract):
    """Which papers to look for."""

    query: str = Field(
        min_length=3,
        max_length=200,
        description="Topic words as a researcher would write them (for example "
        "'glyphosate non-Hodgkin lymphoma'), or the title or DOI of one paper to "
        "look it up.",
    )
    kind: Literal["any", "reviews"] = Field(
        default="any",
        description="'reviews' keeps only reviews, systematic reviews, and "
        "meta-analyses, which summarize a field better than one study.",
    )
    order: Literal["relevance", "most_cited", "newest"] = Field(
        default="relevance",
        description="'most_cited' finds established work, best with kind "
        "'reviews'; 'newest' finds the latest papers.",
    )
    since_year: int | None = Field(
        default=None,
        ge=1900,
        le=2100,
        description="Leave out papers published before this year.",
    )


def _words(query: str) -> list[str]:
    """The query as plain words; search syntax in it is not passed on."""
    return re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", query)


def _distinctive(query: str) -> list[str]:
    """Words worth requiring in a paper: not common ones, and not a year.

    A year describes when a paper appeared, which its abstract seldom states;
    ``since_year`` is the way to ask for recent work.
    """
    words = [
        word
        for word in _words(query)
        if word.casefold() not in _COMMON and not re.fullmatch(r"(19|20)\d\d", word)
    ]
    return (words or _words(query))[:8]


def _day(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)[:10]).replace(tzinfo=UTC)
    except ValueError:
        return None


def _same(title: str) -> str:
    return "".join(character for character in title.casefold() if character.isalnum())


def _europe_pmc_url(
    params: LiteratureParams, limit: int, *, strict: bool = True
) -> str:
    """A search of Europe PMC; ``strict=False`` drops the every-word requirement."""
    found = _DOI.search(params.query)
    if found:
        query = f'DOI:"{found[0].rstrip(".,;)")}"'
    else:
        if params.order in _SORT and strict:
            # Sorted by date or citations, a loose match brings unrelated papers
            # to the top, so every distinctive word must be in the title or
            # abstract.
            query = " AND ".join(
                f"TITLE_ABS:{word}" for word in _distinctive(params.query)
            )
        else:
            query = " ".join(_words(params.query))
        if params.kind == "reviews":
            query = f"({query}) AND {_REVIEWS}"
        if params.since_year:
            query = f"({query}) AND PUB_YEAR:[{params.since_year} TO 3000]"
    options = {
        "query": query,
        "format": "json",
        "resultType": "core",
        "pageSize": limit,
    }
    if not found and params.order in _SORT and strict:
        options["sort"] = _SORT[params.order]
    return _EUROPE_PMC + urlencode(options)


def _europe_pmc_records(page: Page, limit: int) -> list[Paper]:
    listed = json_object(page).get("resultList")
    results = listed.get("result") if isinstance(listed, dict) else None
    records: list[Paper] = []
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        title = plain_text(one_line(item.get("title"), 400)).rstrip(".")
        doi = one_line(item.get("doi"), 200)
        origin, key = one_line(item.get("source"), 12), one_line(item.get("id"), 40)
        if not title or not (doi or (origin.isalnum() and key)):
            continue
        listing = item.get("pubTypeList")
        named = listing.get("pubType") if isinstance(listing, dict) else None
        types = [
            _LABELS.get(str(kind), str(kind))
            for kind in (named if isinstance(named, list) else [])
            if str(kind).casefold() not in _PLAIN_TYPES
            and not str(kind).startswith("Research Support")
        ]
        preprint = origin == "PPR" or "Preprint" in types
        info = item.get("journalInfo")
        journal_info = info.get("journal") if isinstance(info, dict) else None
        journal = (
            one_line(journal_info.get("title"), 200)
            if isinstance(journal_info, dict)
            else ""
        )
        if preprint and not journal:
            book = item.get("bookOrReportDetails")
            journal = (
                one_line(book.get("publisher"), 120) if isinstance(book, dict) else ""
            )
        year = one_line(item.get("pubYear"), 4)
        names = one_line(item.get("authorString"), 4000).rstrip(".").split(", ")
        authors = ", ".join(names[:8]) + (" et al" if len(names) > 8 else "")
        cited = number(item.get("citedByCount"))
        abstract = plain_text(str(item.get("abstractText") or ""))[:_ABSTRACT_CHARS]
        described = ", ".join(dict.fromkeys(types)) or "Journal article"
        details = [
            f"{described}"
            + (f" in {journal}" if journal else "")
            + (f" ({year})" if year else "")
            + ". "
            + (
                "Preprint, not peer reviewed."
                if preprint
                else "Published in a journal."
            )
        ]
        if authors:
            details.append(f"Authors: {authors}.")
        if cited is not None:
            details.append(f"Cited by {int(cited):,} papers indexed by Europe PMC.")
        details.append(f"Abstract: {abstract}" if abstract else "No abstract indexed.")
        notes = [_ABSTRACT_ONLY if abstract else _NO_ABSTRACT]
        if preprint:
            notes.append(_PREPRINT)
        if any("retract" in kind.casefold() for kind in types):
            notes.append(_RETRACTED)
        records.append(
            Paper(
                title,
                f"https://doi.org/{doi}"
                if doi
                else f"https://europepmc.org/article/{origin}/{key}",
                "\n".join(details),
                page,
                authors or None,
                _day(item.get("firstPublicationDate")),
                publisher=journal or "Europe PMC",
                limitations=tuple(notes),
                review=any(
                    word in kind.casefold()
                    for kind in types
                    for word in ("review", "meta-analysis")
                ),
            )
        )
    return records[:limit]


def _arxiv_url(params: LiteratureParams, limit: int) -> str | None:
    """A search of arXiv, or ``None`` when arXiv cannot serve the request.

    arXiv has no citation counts or review filter, and it matches every word,
    so common words are dropped.
    """
    if params.kind != "any" or params.order == "most_cited":
        return None
    if _DOI.search(params.query):
        return None
    words = _distinctive(params.query)
    if not words:
        return None
    return _ARXIV + urlencode(
        {
            "search_query": " AND ".join(f"all:{word}" for word in words),
            "max_results": limit,
            "sortBy": "submittedDate" if params.order == "newest" else "relevance",
            "sortOrder": "descending",
        }
    )


def _arxiv_records(page: Page, since_year: int | None, limit: int) -> list[Paper]:
    records: list[Paper] = []
    for entry in feedparser.parse(page.body).entries:
        match = re.fullmatch(
            r"https?://arxiv\.org/abs/([\w.\-/]+?)(v\d+)?", str(entry.get("id", ""))
        )
        title = one_line(entry.get("title"), 400)
        published = _day(entry.get("published"))
        if not match or not title:
            continue
        if since_year and published and published.year < since_year:
            continue
        names = [one_line(a.get("name"), 80) for a in entry.get("authors", [])]
        authors = ", ".join(n for n in names[:8] if n) + (
            " et al" if len(names) > 8 else ""
        )
        category = entry.get("arxiv_primary_category")
        field = one_line(category.get("term"), 40) if category else ""
        journal = one_line(entry.get("arxiv_journal_ref"), 200)
        abstract = plain_text(str(entry.get("summary") or ""))[:_ABSTRACT_CHARS]
        details = [
            "arXiv preprint"
            + (f" in {field}" if field else "")
            + (f" ({published.year})" if published else "")
            + ". "
            + (
                f"Its authors report it was published as: {journal}."
                if journal
                else "Preprint, not peer reviewed."
            )
        ]
        if authors:
            details.append(f"Authors: {authors}.")
        details.append(f"Abstract: {abstract}" if abstract else "No abstract indexed.")
        notes = [_ABSTRACT_ONLY if abstract else _NO_ABSTRACT]
        if not journal:
            notes.append(_PREPRINT)
        records.append(
            Paper(
                title,
                f"https://arxiv.org/abs/{match[1]}",
                "\n".join(details),
                page,
                authors or None,
                published,
                publisher="arXiv",
                limitations=tuple(notes),
            )
        )
    return records[:limit]


async def search_papers(
    params: LiteratureParams, get: Callable[[str], Awaitable[Page]], limit: int
) -> tuple[list[Paper], list[str]]:
    """Papers matching a query from both indexes, interleaved, and what went wrong.

    ``get`` fetches one of this module's own index addresses. Raises
    ``RetrievalError`` when neither index could be searched.
    """
    limit = min(limit, _PER_SEARCH)
    found: list[list[Paper]] = []
    problems: list[str] = []

    async def europe_pmc() -> list[Paper]:
        # The service sometimes times out and answers at once when asked again.
        async def ask(url: str) -> list[Paper]:
            try:
                return _europe_pmc_records(await get(url), limit)
            except RetrievalError:
                return _europe_pmc_records(await get(url), limit)

        records = await ask(_europe_pmc_url(params, limit))
        loose = _europe_pmc_url(params, limit, strict=False)
        if not records and loose != _europe_pmc_url(params, limit):
            records = await ask(loose)
            if records:
                problems.append(
                    "No paper has every search word in its title or abstract; "
                    "these are the closest matches by relevance instead of "
                    f"{params.order.replace('_', ' ')}."
                )
        return records

    async def arxiv() -> list[Paper]:
        url = _arxiv_url(params, limit)
        if url is None:
            return []
        return _arxiv_records(await get(url), params.since_year, limit)

    answered = 0
    for name, search in (("Europe PMC", europe_pmc), ("arXiv", arxiv)):
        try:
            found.append(await search())
            answered += 1
        except RetrievalError as exc:
            problems.append(f"{name}: {exc}")
    if not answered:
        raise RetrievalError(" ".join(problems) or "No index could be searched.")
    # A paper both indexes hold is taken from the first, which has the journal's
    # details; then the indexes alternate so neither crowds out the other.
    seen: set[str] = set()
    for position, records in enumerate(found):
        found[position] = [r for r in records if _same(r.title) not in seen]
        seen.update(_same(r.title) for r in found[position])
    merged = [
        records[position]
        for position in range(limit)
        for records in found
        if position < len(records)
    ]
    return merged[:limit], problems


def identifiers(text: str | bytes, limit: int = 4) -> list[str]:
    """DOIs and arXiv numbers a report names or links, in the order they appear.

    A DOI is returned bare (``10.1038/...``) and an arXiv paper as
    ``arXiv:2510.20765``. Whether one of them is the study the report describes
    is decided afterwards, from the paper it leads to.
    """
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    text = unquote(text)
    found: dict[str, str] = {}
    for match in re.finditer(
        f"{_ARXIV_ID.pattern}|{_LINKED_DOI.pattern}", text, re.IGNORECASE
    ):
        if match[1]:
            name = f"arXiv:{match[1]}"
        else:
            name = match[0].rstrip(".)]}'")
            for ending in (".pdf", "/full", "/abstract", "/pdf", "/epdf"):
                name = name.removesuffix(ending)
            preprint = re.fullmatch(
                r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", name, re.IGNORECASE
            )
            if preprint:
                name = f"arXiv:{preprint[1]}"
            elif name.casefold().startswith(_NOT_A_STUDY) or len(name) > 120:
                continue
        found.setdefault(name.casefold(), name)
        if len(found) >= limit:
            break
    return list(found.values())


def _openalex_address(path: str, options: dict[str, object], key: str | None) -> str:
    return (
        _OPENALEX + path + "?" + urlencode(options | ({"api_key": key} if key else {}))
    )


def _openalex_records(page: Page, limit: int) -> list[Paper]:
    data = json_object(page)
    results = data.get("results") if "results" in data else [data]
    records: list[Paper] = []
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        title = plain_text(one_line(item.get("display_name"), 400)).rstrip(".")
        link = one_line(item.get("doi") or item.get("id"), 300)
        if not title or not link.startswith("https://"):
            continue
        kind = one_line(item.get("type"), 40).casefold()
        preprint = kind == "preprint"
        location = item.get("primary_location")
        venue = location.get("source") if isinstance(location, dict) else None
        journal = (
            one_line(venue.get("display_name"), 200) if isinstance(venue, dict) else ""
        )
        year = one_line(item.get("publication_year"), 4)
        people = item.get("authorships")
        names = [
            one_line(person["author"].get("display_name"), 80)
            for person in (people if isinstance(people, list) else [])
            if isinstance(person, dict) and isinstance(person.get("author"), dict)
        ]
        authors = ", ".join(n for n in names[:8] if n) + (
            " et al" if len(names) > 8 else ""
        )
        index = item.get("abstract_inverted_index")
        placed = sorted(
            (position, str(word))
            for word, positions in (index.items() if isinstance(index, dict) else [])
            for position in (positions if isinstance(positions, list) else [])
            if isinstance(position, int)
        )
        abstract = plain_text(" ".join(word for _, word in placed))[:_ABSTRACT_CHARS]
        cited = number(item.get("cited_by_count"))
        described = {"review": "Review", "preprint": "Preprint"}.get(
            kind, "Journal article"
        )
        details = [
            described
            + (f" in {journal}" if journal else "")
            + (f" ({year})" if year else "")
            + ". "
            + (
                "Preprint, not peer reviewed."
                if preprint
                else "Published in a journal."
            )
        ]
        if authors:
            details.append(f"Authors: {authors}.")
        if cited is not None:
            details.append(f"Cited by {int(cited):,} works indexed by OpenAlex.")
        details.append(f"Abstract: {abstract}" if abstract else "No abstract indexed.")
        notes = [_ABSTRACT_ONLY if abstract else _NO_ABSTRACT]
        if preprint:
            notes.append(_PREPRINT)
        if item.get("is_retracted") is True:
            notes.append(_RETRACTED)
        records.append(
            Paper(
                title,
                link,
                "\n".join(details),
                page,
                authors or None,
                _day(item.get("publication_date")),
                publisher=journal or "OpenAlex",
                limitations=tuple(notes),
                review=kind == "review",
            )
        )
    return records[:limit]


Get = Callable[[str], Awaitable[Page]]


async def _openalex(
    get: Get, path: str, options: dict[str, object], key: str | None, limit: int
) -> list[Paper]:
    """Ask OpenAlex; the key is in the address requested and in nothing kept."""
    page = await get(_openalex_address(path, options, key))
    shown = _openalex_address(path, options, None)
    return _openalex_records(replace(page, requested_url=shown, url=shown), limit)


async def lookup(identifier: str, get: Get, key: str | None = None) -> Paper | None:
    """The paper a DOI or arXiv number names, or None when no index holds it."""
    arxiv = re.fullmatch(r"arXiv:(\d{4}\.\d{4,5})", identifier, re.IGNORECASE)
    if arxiv:
        address = _ARXIV + urlencode({"id_list": arxiv[1], "max_results": 1})
        return next(iter(_arxiv_records(await get(address), None, 1)), None)
    if not _DOI.fullmatch(identifier):
        return None
    try:
        address = _europe_pmc_url(LiteratureParams(query=identifier), 1)
        found = _europe_pmc_records(await get(address), 1)
    except RetrievalError:
        found = []
    if not found:
        path = "/https://doi.org/" + quote(identifier, safe="/")
        found = await _openalex(get, path, {"select": _OPENALEX_FIELDS}, key, 1)
    return next(iter(found), None)


async def candidates(
    queries: list[str], get: Get, key: str | None = None, *, each: int = 25
) -> tuple[list[Paper], list[str]]:
    """A wide pool of papers for several searches, and which indexes failed.

    Every search asks Europe PMC and OpenAlex; the first also asks arXiv, and
    asks both of the others for reviews, so the pool holds background as well
    as single studies. The requests run together, since Europe PMC takes
    seconds to answer each. The pool is for ranking, not for reading: it is in
    no order that means anything beyond each index's own.
    """
    searches: list[tuple[str, Callable[[], Awaitable[list[Paper]]]]] = []

    def europe_pmc(params: LiteratureParams, limit: int):
        async def ask() -> list[Paper]:
            address = _europe_pmc_url(params, limit)
            return _europe_pmc_records(await get(address), limit)

        return ask

    def arxiv(params: LiteratureParams, limit: int):
        async def ask() -> list[Paper]:
            address = _arxiv_url(params, limit)
            if address is None:
                return []
            return _arxiv_records(await get(address), None, limit)

        return ask

    def openalex(words: str, limit: int, *, reviews: bool = False):
        async def ask() -> list[Paper]:
            options: dict[str, object] = {
                "search": words,
                "per-page": limit,
                "select": _OPENALEX_FIELDS,
            }
            if reviews:
                options["filter"] = "type:review"
            return await _openalex(get, "", options, key, limit)

        return ask

    for position, query in enumerate(queries):
        params = LiteratureParams(query=query)
        words = " ".join(_words(query))
        searches.append(("Europe PMC", europe_pmc(params, each)))
        searches.append(("OpenAlex", openalex(words, each)))
        if position == 0:
            searches.append(("arXiv", arxiv(params, 15)))
            reviews = params.model_copy(update={"kind": "reviews"})
            searches.append(("Europe PMC", europe_pmc(reviews, 10)))
            searches.append(("OpenAlex", openalex(words, 10, reviews=True)))
    found: list[list[Paper]] = []
    failed: dict[str, list[str]] = {}

    async def within(ask: Callable[[], Awaitable[list[Paper]]]) -> list[Paper]:
        # One slow index must not hold up the others' answers.
        try:
            async with asyncio.timeout(_POOL_SECONDS):
                return await ask()
        except TimeoutError:
            raise RetrievalError("did not answer in time.") from None

    answers = await asyncio.gather(
        *(within(ask) for _, ask in searches), return_exceptions=True
    )
    for (name, _), answer in zip(searches, answers, strict=True):
        if isinstance(answer, RetrievalError):
            failed.setdefault(name, []).append(str(answer))
        elif isinstance(answer, BaseException):
            raise answer
        else:
            found.append(answer)
    pool: list[Paper] = []
    seen: set[str] = set()
    for position in range(max((len(records) for records in found), default=0)):
        for records in found:
            if position < len(records):
                paper = records[position]
                marks = {_same(paper.title), paper.url.casefold()}
                if not marks & seen:
                    pool.append(paper)
                seen |= marks
    asked = [name for name, _ in searches]
    problems = [
        f"{name}: {reasons[0]}"
        if len(reasons) == asked.count(name)
        else f"{name}: {len(reasons)} of {asked.count(name)} searches failed "
        f"({reasons[0].rstrip('.')})."
        for name, reasons in failed.items()
    ]
    return pool, problems
