"""The news desk: science feeds read per outlet and grouped into stories."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from sourcesift import AgentSettings, Limits, Settings, Source, SourceSift
from sourcesift import news as news_module
from sourcesift.builtin import BUILTIN_CATALOG
from sourcesift.news import Headline, NewsDesk, group_stories
from sourcesift.retrieval.http import Page
from sourcesift.retrieval.urls import RetrievalError
from sourcesift.sources import SourceRegistry
from sourcesift.web.server import create_app

NOW = datetime.now(UTC)


def headline(source, title, summary="", hours=1, url=None):
    return Headline(
        source_id=source,
        source=source.upper(),
        title=title,
        url=url or f"https://{source}.example/{abs(hash(title))}",
        summary=summary,
        published_at=NOW - timedelta(hours=hours),
    )


def test_headlines_about_one_story_are_grouped_across_outlets():
    stories = group_stories(
        [
            headline("a", "FCC says SpaceX can deploy 1 million satellites", hours=5),
            headline(
                "b", "The FCC has authorized SpaceX to deploy 1 million satellites"
            ),
            headline(
                "c",
                "Astronomers disheartened by decision",
                "The FCC decision allows SpaceX to deploy a million satellites.",
                hours=3,
            ),
            # The same outlet's second report joins through the other outlets.
            headline("a", "SpaceX satellites: what the FCC authorized", hours=2),
            headline("a", "Homo erectus lived in the rainforest", hours=4),
            headline("b", "Homo Erectus Lived in Rainforests, Upending Ideas", hours=9),
            headline("c", "Voyager 1 will soon be a light-day from Earth", hours=1),
            # Two reports from one outlet alone are never one story.
            headline("d", "Quantum error correction milestone reached", hours=6),
            headline("d", "Quantum error correction milestone reached again", hours=7),
        ]
    )
    # Stories carried by the most outlets come first, then the newest.
    assert [(story.outlets, len(story.headlines)) for story in stories] == [
        (3, 4),
        (2, 2),
        (1, 1),
        (1, 1),
        (1, 1),
    ]
    spacex, erectus, voyager = stories[:3]
    assert {item.source_id for item in spacex.headlines} == {"a", "b", "c"}
    assert spacex.title == spacex.headlines[0].title and "SpaceX" in spacex.title
    assert spacex.published_at == NOW - timedelta(hours=1)
    assert erectus.title.startswith("Homo") and voyager.title.startswith("Voyager")
    assert len({story.id for story in stories}) == 5 and len(spacex.id) == 12
    assert group_stories([]) == []


def rss(*entries):
    items = "".join(
        f"<item><title>{title}</title><link>{link}</link>"
        f"<description>{title} in more words.</description>"
        + (f"<pubDate>{format_datetime(when)}</pubDate>" if when else "")
        + "</item>"
        for title, link, when in entries
    )
    return f'<rss version="2.0"><channel><title>t</title>{items}</channel></rss>'


OUTLETS = (
    Source(
        id="one",
        name="One",
        website="https://one.example/",
        description="General outlet.",
        feeds=("https://one.example/all",),
        science_feeds=("https://one.example/science", "https://one.example/health"),
    ),
    Source(
        id="two",
        name="Two",
        website="https://two.example/",
        description="Science outlet that allows only its feed.",
        science_feeds=("https://two.example/feed",),
        capabilities=("feed",),
    ),
    Source(
        id="general",
        name="General",
        website="https://general.example/",
        description="No science feeds, so the desk does not read it.",
        feeds=("https://general.example/all",),
    ),
)
FEEDS = {
    "https://one.example/science": rss(
        ("Asteroid crater seen in new images", "https://one.example/a", NOW),
        ("Black Friday deals on telescopes", "https://one.example/deals", NOW),
        ("An old story", "https://one.example/old", NOW - timedelta(days=30)),
        ("An undated story", "https://one.example/undated", None),
    ),
    "https://one.example/health": rss(
        ("Asteroid crater seen in new images", "https://one.example/a", NOW),
        ("Vitamin K refusal rises", "https://one.example/k", NOW - timedelta(hours=2)),
    ),
    "https://two.example/feed": rss(
        (
            "New images show asteroid crater",
            "https://two.example/a",
            NOW - timedelta(hours=1),
        ),
    ),
}


@pytest.fixture
def feeds(monkeypatch):
    """Serve FEEDS to every desk fetcher; record requests and the budgets used."""
    calls, budgets, served = [], [], dict(FEEDS)

    class Fake:
        def __init__(self, limits):
            budgets.append(limits.max_http_requests)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            calls.append(url)
            body = served[url]
            if isinstance(body, RetrievalError):
                raise body
            return Page(url, url, body.encode(), "application/rss+xml")

    monkeypatch.setattr(news_module, "Fetcher", Fake)
    return calls, budgets, served


@pytest.mark.asyncio
async def test_the_desk_reads_science_feeds_and_keeps_the_result(feeds):
    calls, budgets, served = feeds
    desk = NewsDesk(Settings(), SourceRegistry(OUTLETS))
    assert [source.id for source in desk.outlets()] == ["one", "two"]
    news = await desk.news()
    assert sorted(calls) == sorted(FEEDS) and news.outlets == ("one", "two")
    # A budget of its own, sized to the outlet's feeds, not a conversation's.
    assert sorted(budgets) == [6, 9]
    assert news.days == 7 and news.problems == ()
    # Deals, old stories, and undated stories are left out; a link in two feeds
    # of one outlet appears once.
    assert [(s.outlets, [h.url for h in s.headlines]) for s in news.stories] == [
        (2, ["https://one.example/a", "https://two.example/a"]),
        (1, ["https://one.example/k"]),
    ]
    first, second = news.stories[0].headlines
    assert first.source == "One" and first.readable and not second.readable
    assert first.summary == "Asteroid crater seen in new images in more words."

    # Kept until it is old; a refresh reads again, and a failing feed is reported.
    assert await desk.news() is news and len(calls) == 3
    served["https://two.example/feed"] = RetrievalError("HTTP 503.")
    again = await desk.news(refresh=True)
    assert len(calls) == 6 and again.problems == ("Two: HTTP 503.",)
    assert [story.outlets for story in again.stories] == [1, 1]
    stale = NewsDesk(
        Settings(limits=Limits(feed_cache_seconds=0)), SourceRegistry(OUTLETS)
    )
    await stale.news()
    await stale.news()
    assert len(calls) == 12


def test_the_app_and_the_api_serve_the_news(feeds):
    core = SourceSift(
        Settings(agent=AgentSettings(model="example/test", api_key="test-key"))
    )
    for source in OUTLETS:
        core.register_source(source)
    core.registry = SourceRegistry(OUTLETS)
    auth = {"Authorization": "Bearer t"}
    with TestClient(create_app(core, token="t", hosts=("testserver",))) as client:
        assert client.get("/api/news").status_code == 403
        news = client.get("/api/news", headers=auth).json()
        assert [story["outlets"] for story in news["stories"]] == [2, 1]
        assert news["stories"][0]["headlines"][0]["source"] == "One"
        assert news["outlets"] == ["one", "two"]
        calls = feeds[0]
        client.get("/api/news", headers=auth)
        assert len(calls) == 3
        client.get("/api/news?refresh=1", headers=auth)
        assert len(calls) == 6


def test_science_feeds_are_validated_and_built_in_outlets_declare_them():
    with pytest.raises(ValidationError):
        Source(
            id="x",
            name="X",
            website="https://x.example/",
            description="d",
            science_feeds=("not a url",),
        )
    desks = {s.id for s in BUILTIN_CATALOG if s.science_feeds}
    assert len(desks) == 21 and {"npr", "bbc-news", "stat-news", "phys-org"} <= desks
    # The model chooses sources by description; feed addresses are not sent to it.
    assert all(s.feeds for s in BUILTIN_CATALOG if s.science_feeds)
