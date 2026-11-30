"""Finding the research behind a report: links, a wide pool, ranking, decisions."""

import json
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from sourcesift import AgentSettings, ConfigurationError, Settings, load_settings
from sourcesift.agents.steps import describe_call, describe_result
from sourcesift.literature import candidates, identifiers, lookup
from sourcesift.matching import Decision, Matcher, MatchError, choose
from sourcesift.retrieval.http import Page
from sourcesift.retrieval.research import Research
from sourcesift.retrieval.urls import RetrievalError
from sourcesift.sources import LITERATURE, SourceRegistry

REPORT_URL = "https://example.com/report"
REPORT = f"""<html><head><title>Bees alone live longer</title></head><body><article>
<p>{"Bumblebee workers housed alone lived three times longer than nestmates. " * 4}</p>
<p>More information: <a href="https://doi.org/10.1098/rsbl.2026.0123">Biology
Letters</a> and a <a href="https://arxiv.org/abs/2510.20765v2">preprint</a>.</p>
</article></body></html>"""


def work(number, title, kind="article", **changes):
    return {
        "id": f"https://openalex.org/W{number}",
        "doi": f"https://doi.org/10.5/{number}",
        "display_name": title,
        "publication_year": 2025,
        "publication_date": "2025-03-04",
        "type": kind,
        "authorships": [{"author": {"display_name": "Ana Writer"}}, {"author": None}],
        "primary_location": {"source": {"display_name": "A Journal"}},
        "cited_by_count": 1234,
        "abstract_inverted_index": {"Bees": [0], "longer": [2], "live": [1, 3]},
        "is_retracted": False,
    } | changes


def europe_pmc(*titles, review=False):
    return {
        "resultList": {
            "result": [
                {
                    "id": str(position),
                    "source": "MED",
                    "doi": "10.7/" + "".join(filter(str.isalnum, title)).lower(),
                    "title": title,
                    "pubYear": "2024",
                    "pubTypeList": {"pubType": ["Review"] if review else []},
                    "abstractText": "An abstract.",
                }
                for position, title in enumerate(titles)
            ]
        }
    }


ARXIV = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2510.20765v2</id><title>A preprint on bees</title>
<published>2025-10-23T00:00:00Z</published><summary>Bees.</summary>
<author><name>Bo Reader</name></author></entry></feed>"""


def indexes(**answers):
    """A stand-in for the three indexes; an answer may be an error to raise."""
    calls = []

    async def get(url, **options):
        calls.append(url)
        if "arxiv.org" in url:
            body = answers.get("arxiv", ARXIV)
        elif "openalex.org" in url:
            reviews = "type%3Areview" in url
            single = "/works/https://doi.org/" in url
            body = answers.get(
                "openalex_one" if single else "openalex",
                {
                    "results": [
                        work(1, "Field review", "review")
                        if reviews
                        else work(2, "Bees alone")
                    ]
                },
            )
        else:
            reviews = "PUB_TYPE" in url
            lookup_ = "DOI%3A" in url
            body = answers.get(
                "europe_pmc_one" if lookup_ else "europe_pmc",
                europe_pmc("A review of bees", review=True)
                if reviews
                else europe_pmc("Bees alone", "Ants together"),
            )
        if isinstance(body, Exception):
            raise body
        text = body if isinstance(body, str) else json.dumps(body)
        return Page(url, url, text.encode(), "application/json")

    return get, calls


def test_identifiers_are_read_from_links_and_text():
    html = (
        '<a href="https://doi.org/10.1038/s41586-026-01234-5">paper</a> '
        '<a href="https://www.science.org/doi/10.1126/science.abc1234?cookie=1">x</a> '
        '<a href="https://x.org/doi%2F10.1038%2FS41586-026-01234-5.pdf">again</a> '
        "DOI: 10.1016/j.cell.2026.01.001. See arXiv:2510.20765 and "
        "https://doi.org/10.48550/arXiv.2510.20765 and 10.5555/placeholder"
    )
    assert identifiers(html.encode()) == [
        "10.1038/s41586-026-01234-5",
        "10.1126/science.abc1234",
        "10.1016/j.cell.2026.01.001",
        "arXiv:2510.20765",
    ]
    assert identifiers("No study is linked, only 10 percent.") == []
    # Outlets that register DOIs for their own reports print them on every page.
    own = (
        "10.1038/scientificamerican122026-7yCBja7L 10.1038/d41586-026-00001-1 "
        "10.1126/science.zabc123 10.64628/AAI.a3yyj7sqq 10.1126/science.adk1234"
    )
    assert identifiers(own) == ["10.1126/science.adk1234"]
    assert len(identifiers(" ".join(f"10.1000{n}/a{n}" for n in range(9)))) == 4


@pytest.mark.asyncio
async def test_lookup_reads_the_paper_an_identifier_names():
    get, calls = indexes(europe_pmc_one=europe_pmc("The study"))
    paper = await lookup("10.1098/rsbl.2026.0123", get)
    assert paper is not None and paper.title == "The study"
    assert len(calls) == 1 and "DOI%3A%2210.1098" in calls[0]
    # A study Europe PMC does not hold, or cannot be asked for, is asked of OpenAlex.
    for missing in (europe_pmc(), RetrievalError("HTTP 500")):
        get, calls = indexes(
            europe_pmc_one=missing, openalex_one=work(7, "The study, elsewhere")
        )
        paper = await lookup("10.1098/rsbl.2026.0123", get, "secret-key")
        assert paper is not None and paper.title == "The study, elsewhere"
        assert "works/https://doi.org/10.1098/rsbl.2026.0123" in calls[-1]
        # The key is sent, and is in nothing that is kept or shown.
        assert "api_key=secret-key" in calls[-1]
        assert "secret-key" not in paper.page.url + paper.page.requested_url
    get, calls = indexes()
    preprint = await lookup("arXiv:2510.20765", get)
    assert preprint is not None and preprint.url == "https://arxiv.org/abs/2510.20765"
    assert "id_list=2510.20765" in calls[0]
    assert await lookup("not an identifier", get) is None and len(calls) == 1


@pytest.mark.asyncio
async def test_openalex_papers_carry_their_details_and_limits():
    get, _ = indexes(
        europe_pmc=europe_pmc(),
        arxiv=RetrievalError("HTTP 429; content unavailable."),
        openalex={
            "results": [
                work(1, "A review.", "review"),
                work(2, "A preprint", "preprint", is_retracted=True, doi=None),
                work(3, "", "article"),
                work(4, "No abstract", abstract_inverted_index=None),
                "not a record",
            ]
        },
    )
    pool, problems = await candidates(["bees alone"], get)
    assert problems == ["arXiv: HTTP 429; content unavailable."]
    review, preprint, bare = pool
    assert review.title == "A review" and review.review is True
    assert review.url == "https://doi.org/10.5/1" and review.publisher == "A Journal"
    assert review.text.startswith("Review in A Journal (2025). Published in a journal.")
    assert "Authors: Ana Writer." in review.text
    assert "Cited by 1,234 works indexed by OpenAlex." in review.text
    assert "Abstract: Bees live longer live" in review.text
    assert review.published_at is not None and review.published_at.year == 2025
    assert preprint.url == "https://openalex.org/W2" and not preprint.review
    assert preprint.limitations == (
        "Only the abstract was read, not the full paper.",
        "Preprint: not peer reviewed.",
        "This paper has been retracted.",
    )
    assert "No abstract indexed." in bare.text


@pytest.mark.asyncio
async def test_the_pool_asks_every_index_once_per_search_and_drops_repeats(
    monkeypatch,
):
    get, calls = indexes()
    pool, problems = await candidates(["bees alone", "social insects ageing"], get)
    assert problems == []
    # Two searches of two indexes, and for the first: arXiv and both for reviews.
    assert len(calls) == 7 and sum("arxiv.org" in url for url in calls) == 1
    assert sum("type%3Areview" in url for url in calls) == 1
    # "Bees alone" is in Europe PMC and OpenAlex; it is kept once.
    titles = [paper.title for paper in pool]
    assert sorted(titles) == sorted(
        [
            "Bees alone",
            "Ants together",
            "A preprint on bees",
            "A review of bees",
            "Field review",
        ]
    )
    assert [paper.review for paper in pool if "review" in paper.title.lower()] == [
        True,
        True,
    ]

    # An index that does not answer in time is left out, and reported.
    import asyncio

    from sourcesift import literature

    async def slow(url, **options):
        if "arxiv.org" in url:
            await asyncio.sleep(5)
        return await get(url)

    monkeypatch.setattr(literature, "_POOL_SECONDS", 0.05)
    pool, problems = await candidates(["bees alone"], slow)
    assert problems == ["arXiv: did not answer in time."] and len(pool) == 4

    async def broken(url, **options):
        raise ValueError("a programming error is not hidden")

    with pytest.raises(ValueError):
        await candidates(["bees alone"], broken)


def matcher(handler, **literature):
    settings = Settings(
        agent=AgentSettings(model="example/test", api_key="private-key"),
        literature=literature,
    )
    made = Matcher(settings)
    made.client = httpx.AsyncClient(
        base_url="https://openrouter.ai/api",
        headers=made.client.headers,
        transport=httpx.MockTransport(handler),
    )
    return made


@pytest.mark.asyncio
async def test_similarity_ranks_by_embedding_and_fails_cleanly():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((request.url.path, request.headers["authorization"], body))
        vectors = [[1.0, 0.0], [0.0, 1.0], [2.0, 0.0], [0.0, 0.0]]
        rows = [{"index": n, "embedding": v} for n, v in enumerate(vectors)]
        return httpx.Response(200, json={"data": rows[::-1], "usage": {"cost": 0.001}})

    async with matcher(handler) as made:
        scores = await made.similarity("report " * 1000, ["far", "near", "empty"])
        assert scores == [0.0, 1.0, 0.0] and made.cost == 0.001
    path, key, body = seen[0]
    assert path == "/api/v1/embeddings" and key == "Bearer private-key"
    assert body["model"] == "openai/text-embedding-3-small"
    assert len(body["input"]) == 4 and len(body["input"][0]) == 2500

    answers = [
        httpx.Response(500, text="private-key echoed"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}),
        httpx.Response(
            200,
            json={
                "data": [
                    {"index": 0, "embedding": [1.0]},
                    {"index": 1, "embedding": [1.0, 2.0]},
                ]
            },
        ),
    ]
    for answer in answers:
        async with matcher(lambda request, answer=answer: answer) as made:
            with pytest.raises(MatchError) as failed:
                await made.similarity("report", ["paper"])
            assert "private-key" not in str(failed.value)

    def unreachable(request):
        raise httpx.ConnectError("no route")

    async with matcher(unreachable) as made:
        with pytest.raises(MatchError):
            await made.similarity("report", ["paper"])
    async with matcher(unreachable, embedding_model="", decision_model="") as made:
        with pytest.raises(MatchError, match="embedding model"):
            await made.similarity("report", ["paper"])
        with pytest.raises(MatchError, match="decision model"):
            await made.decide("report", ["paper"])
        assert made.requests == 0


@pytest.mark.asyncio
async def test_decisions_are_numbers_and_a_failed_one_is_left_out():
    asked = []

    def handler(request):
        body = json.loads(request.content)
        asked.append(body)
        paper = body["state"]["paper"]
        if paper == "fails":
            return httpx.Response(503)
        if paper == "odd":
            return httpx.Response(200, json={"answers": {"the_study": "yes"}})
        if paper == "flaky" and sum(b["state"]["paper"] == "flaky" for b in asked) < 2:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={
                "answers": {
                    "the_study": {"type": "noul", "noul": 0.9},
                    "relevant": {"type": "noul", "noul": 1.7},
                    "background": {"type": "noul", "noul": -1},
                },
                "usage": {"cost": 0.00002},
            },
        )

    async with matcher(handler) as made:
        decisions = await made.decide("report", ["good", "fails", "odd", "flaky"])
    assert decisions == [Decision(0.9, 1.0, 0.0), None, None, Decision(0.9, 1.0, 0.0)]
    assert asked[0]["model"] == "typesafe/jev-1.14"
    assert set(asked[0]["questions"]) == {"the_study", "relevant", "background"}
    assert asked[0]["state"]["news_report"] == "report"


def test_choose_keeps_one_study_related_work_and_a_little_background():
    decisions = [
        Decision(0.7, 0.9, 0.1),  # a study, found by search
        Decision(0.6, 0.9, 0.1),  # the linked study: preferred though less certain
        Decision(0.1, 0.9, 0.0),
        Decision(0.1, 0.8, 0.0),
        Decision(0.1, 0.7, 0.0),
        Decision(0.1, 0.6, 0.0),
        Decision(0.1, 0.55, 0.0),  # one related paper too many
        Decision(0.0, 0.2, 0.9),  # a review on the subject, not on the claim
        Decision(0.0, 0.6, 0.2),  # a paper the index calls a review, and relevant
        Decision(0.0, 0.1, 0.6),  # a third review: left out
        Decision(0.0, 0.1, 0.1),  # off the subject
        None,  # no decision came back
    ]
    reviews = [False] * 8 + [True, True, False, False]
    linked = [False, True] + [False] * 10
    assert choose(decisions, reviews, linked) == {
        1: "study",
        7: "review",
        8: "review",
        0: "related",
        2: "related",
        3: "related",
        4: "related",
    }
    assert choose([None, Decision(0.2, 0.2, 0.2)], [False, True], [True, False]) == {}


class FakeMatcher:
    """Scores papers by words in their text, as the two services would."""

    def __init__(self, *, rank=True, judge=True):
        self.rank, self.judge = rank, judge
        self.ranked: list[str] = []
        self.judged: list[str] = []

    async def similarity(self, report, papers):
        if not self.rank:
            raise MatchError("down")
        self.ranked = papers
        return [float("bees" in paper.casefold()) for paper in papers]

    async def decide(self, report, papers):
        if not self.judge:
            raise MatchError("down")
        self.judged = papers
        return [
            Decision(
                float(paper.startswith("The study")),
                float("alone" in paper.casefold()),
                float("review" in paper.split("\n")[0].casefold()),
            )
            for paper in papers
        ]


async def research(get, made, prompt=f"Check {REPORT_URL}", registry=None):
    fetcher = AsyncMock()

    async def fetch(url, **options):
        if url == REPORT_URL:
            return Page(url, url, REPORT.encode(), "text/html")
        return await get(url, **options)

    fetcher.get.side_effect = fetch
    run = Research(
        Settings(),
        registry or SourceRegistry([LITERATURE]),
        fetcher,
        prompt,
        matcher=made,
    )
    await run.research([], [REPORT_URL], [], "any")
    return run


@pytest.mark.asyncio
async def test_find_research_returns_checked_papers_with_roles():
    get, calls = indexes(europe_pmc_one=europe_pmc("The study"))
    made = FakeMatcher()
    run = await research(get, made)
    assert run.linked[REPORT_URL] == ["10.1098/rsbl.2026.0123", "arXiv:2510.20765"]
    reply: Any = await run.find_research(
        ["bumblebee isolation longevity", "social insect ageing"], "[S1]"
    )
    assert run.searched == ["literature"]
    # Both linked identifiers are looked up, then the pool is gathered.
    assert "DOI%3A%2210.1098" in calls[0] and "id_list=2510.20765" in calls[1]
    assert len(calls) == 9
    # The report itself is what papers are compared with.
    roles = {entry["title"]: entry["role"] for entry in reply["papers"]}
    assert roles == {
        "The study": "study",
        "Bees alone": "related",
        "A review of bees": "review",
        "Field review": "review",
    }
    assert reply["study_found"] is True and reply["candidates_considered"] == 6
    # Only the kept papers become evidence, the study first.
    papers = [item for item in reply["evidence"] if item["kind"] == "paper"]
    assert papers[0]["title"] == "The study" and len(papers) == 4
    assert reply["papers"][0]["evidence_id"] == papers[0]["id"] == "S2"
    # The linked preprint is not in the pool twice.
    assert sum("A preprint on bees" in text for text in made.judged) == 1
    assert len(made.ranked) == 4 and len(made.judged) == 6
    assert not any("relevance was not checked" in n for n in reply["limitations"])


@pytest.mark.asyncio
async def test_find_research_says_when_the_linked_study_is_not_found():
    # No index holds either identifier.
    get, _ = indexes(
        europe_pmc_one=europe_pmc(),
        openalex_one=RetrievalError("HTTP 404; content unavailable."),
        arxiv='<feed xmlns="http://www.w3.org/2005/Atom"></feed>',
    )
    run = await research(get, FakeMatcher())
    reply: Any = await run.find_research(["bumblebee isolation"], "S1")
    assert reply["study_found"] is False
    assert any("which no index searched holds" in n for n in reply["limitations"])
    assert {entry["role"] for entry in reply["papers"]} == {"related", "review"}

    # An identifier leads to a paper the decision does not confirm.
    get, _ = indexes(europe_pmc_one=europe_pmc("Something else"))
    run = await research(get, FakeMatcher())
    reply = await run.find_research(["bumblebee isolation"], "S1")
    assert reply["study_found"] is False
    assert any("was not confirmed as the study" in n for n in reply["limitations"])

    # Nothing is relevant at all.
    get, _ = indexes(
        europe_pmc_one=europe_pmc(),
        openalex_one=RetrievalError("HTTP 404; content unavailable."),
        europe_pmc=europe_pmc("Ants"),
        openalex={"results": []},
        arxiv='<feed xmlns="http://www.w3.org/2005/Atom"></feed>',
    )
    run = await research(get, FakeMatcher())
    reply = await run.find_research(["bumblebee isolation"], "S1")
    assert reply["papers"] == []
    assert any("no paper was judged relevant" in n for n in reply["limitations"])


@pytest.mark.asyncio
async def test_find_research_falls_back_when_ranking_or_decisions_fail():
    for made in (FakeMatcher(judge=False), FakeMatcher(rank=False, judge=False), None):
        get, _ = indexes(europe_pmc_one=europe_pmc("The study"))
        run = await research(get, made)
        reply: Any = await run.find_research(["bumblebee isolation"], "S1")
        assert [entry["role"] for entry in reply["papers"]] == ["unchecked"] * 5
        assert reply["papers"][0]["title"] == "The study"
        assert reply["study_found"] is False
        notes = " ".join(reply["limitations"])
        assert "relevance was not checked" in notes
        assert ("could not be ranked" in notes) is (made is not None and not made.rank)

    # Every decision request failing is the same as the service being down.
    class Silent(FakeMatcher):
        async def decide(self, report, papers):
            return [None] * len(papers)

    get, _ = indexes()
    run = await research(get, Silent())
    reply = await run.find_research(["bumblebee isolation"], "S1")
    assert {entry["role"] for entry in reply["papers"]} == {"unchecked"}


@pytest.mark.asyncio
async def test_find_research_checks_what_it_is_given():
    get, calls = indexes()
    run = await research(get, FakeMatcher())
    before = len(calls)
    for arguments in (
        (["bees"], "S9"),
        ([], "S1"),
        (["x", 3], "S1"),
        (["bees"], "", "short"),
    ):
        reply: Any = await run.find_research(*arguments)
        assert "error" in reply
    assert len(calls) == before

    # A claim can stand in for a report; there is then no study to look up.
    made: Any = FakeMatcher()
    reply = await run.find_research(
        ["bees alone"], claim="Bumblebees kept alone live longer than nestmates."
    )
    assert reply["study_found"] is False and reply["papers"]
    assert not any("The report links" in note for note in reply["limitations"])

    # A feed summary is too thin to match papers against.
    from test_retrieval import SOURCE, entry, feed, page

    fetcher = AsyncMock()
    fetcher.get.return_value = page(feed(entry()))
    registry = SourceRegistry([SOURCE, LITERATURE])
    run = Research(Settings(), registry, fetcher, "news", matcher=made)
    await run.research(["fixture"], [], [], "any")
    thin: Any = await run.find_research(["bees alone"], "S1")
    assert "only a feed summary" in thin["error"]

    # Switched off for the conversation, nothing is requested.
    get, calls = indexes()
    run = await research(get, made, registry=SourceRegistry([SOURCE]))
    reply = await run.find_research(["bees alone"], "S1")
    assert "papers" not in reply and calls == []
    assert any("switched off" in note for note in reply["limitations"])


def test_the_openalex_key_comes_from_the_environment_only(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENALEX_API_KEY", "alex-key")
    config = tmp_path / "config.toml"
    config.write_text('[literature]\ndecision_model = ""\n', encoding="utf-8")
    settings = load_settings(config)
    secret = settings.literature.openalex_api_key
    assert secret is not None and secret.get_secret_value() == "alex-key"
    assert settings.literature.decision_model == ""
    assert settings.literature.embedding_model == "openai/text-embedding-3-small"
    assert "alex-key" not in settings.model_dump_json() + repr(settings)
    config.write_text('[literature]\nopenalex_api_key = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigurationError, match="OPENALEX_API_KEY"):
        load_settings(config)
    monkeypatch.delenv("OPENALEX_API_KEY")
    config.write_text("", encoding="utf-8")
    assert load_settings(config).literature.openalex_api_key is None


def test_the_step_shows_the_searches_and_each_papers_role():
    title, lines = describe_call(
        "find_research",
        {"queries": ["bees alone", "ageing"], "report_id": "S1"},
        SourceRegistry([LITERATURE]),
    )
    assert title == "Finding the research behind a report"
    assert lines == ("query: bees alone", "query: ageing")
    state, summary, shown = describe_result(
        "find_research",
        {
            "evidence": [{"id": "S2", "title": "The study", "kind": "paper"}],
            "papers": [{"evidence_id": "S2", "role": "study", "title": "The study"}],
            "candidates_considered": 143,
            "limitations": [],
        },
        set(),
    )
    assert (state, summary) == ("done", "1 new item")
    assert "study: [S2] The study" in shown and "Candidates considered: 143" in shown


@pytest.mark.asyncio
async def test_the_pool_says_how_much_of_an_index_failed():
    get, _ = indexes()
    asked = 0

    async def flaky(url, **options):
        nonlocal asked
        if "ebi.ac.uk" in url:
            asked += 1
            if asked == 1:
                raise RetrievalError("HTTP 503; content unavailable.")
        return await get(url)

    pool, problems = await candidates(["bees alone", "ageing insects"], flaky)
    assert problems == [
        "Europe PMC: 1 of 3 searches failed (HTTP 503; content unavailable)."
    ]
    assert pool


def test_grouped_citations_are_separated():
    from sourcesift.artifacts import separate_citations

    text = "A [S1, S3]. B [S2; S4 and S5]. C [S1–S3] D [S2-S4] E [S1] F [S9-S2] G [S1-S40]."
    assert separate_citations(text) == (
        "A [S1][S3]. B [S2][S4][S5]. C [S1][S2][S3] D [S2][S3][S4] E [S1] "
        "F [S9-S2] G [S1-S40]."
    )
    assert separate_citations("[Smith, 2020] and [S1]") == "[Smith, 2020] and [S1]"
