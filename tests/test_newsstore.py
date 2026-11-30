"""Kept news: manual refresh, a longer period, bulk text, and what text shows."""

import asyncio
import os
import stat
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from starlette.testclient import TestClient
from test_news import FEEDS, OUTLETS, headline, rss

from sourcesift import AgentSettings, InputError, Settings, SourceSift
from sourcesift import news as news_module
from sourcesift.news import NewsDesk, mark_copies
from sourcesift.newsstore import NewsStore, StoredReport, default_news_path
from sourcesift.retrieval.http import Page
from sourcesift.retrieval.urls import RetrievalError
from sourcesift.sources import SourceRegistry
from sourcesift.web.server import create_app

NOW = datetime.now(UTC)
WIRE = "The agency said the crater was wider than expected after the impact. " * 12


def article(text, extra=""):
    body = f"<html><head><title>T</title></head><body><article><p>{text}</p>{extra}</article></body></html>"
    return body


@pytest.fixture
def feeds(desk_pages):
    """The news desk's fetcher, serving FEEDS."""
    desk_pages[2].update(FEEDS)
    return desk_pages


def test_the_store_keeps_reports_once_and_their_text_privately(tmp_path):
    path = tmp_path / "data" / "news.db"
    store = NewsStore(path)
    assert store.refreshed_at is None
    report = StoredReport(
        "https://one.example/a", "one", "One", "A", "S", NOW, "f", None, (), ""
    )
    assert store.add([report, report], NOW) == 1
    assert store.add([report], NOW + timedelta(minutes=1)) == 0
    assert store.refreshed_at == NOW + timedelta(minutes=1)
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    (kept,) = store.reports(NOW - timedelta(days=1), NOW)
    assert kept == report
    assert store.reports(NOW - timedelta(days=3), NOW - timedelta(days=2)) == []
    store.keep_problem(report.url, "HTTP 403; content unavailable.", NOW)
    assert store.reports(NOW - timedelta(days=1), NOW)[0].problem.startswith("HTTP 403")
    store.keep_text(report.url, "Full text.", ["10.1/x"], NOW)
    (kept,) = store.reports(NOW - timedelta(days=1), NOW)
    assert (kept.text, kept.studies, kept.problem) == ("Full text.", ("10.1/x",), "")
    store.close()
    # What was kept is there at the next launch.
    assert NewsStore(path).reports(NOW - timedelta(days=1), NOW)[0].text == "Full text."
    assert default_news_path().name == "news.db"
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(InputError, match="news store"):
        NewsStore(blocker / "news.db")


def test_reports_with_one_text_are_marked_as_copies():
    first = headline("npr", "Crater seen", hours=3)
    second = headline("pbs", "Crater seen in images", hours=2)
    other = headline("bbc", "Crater pictured", hours=1)
    unread = headline("verge", "Crater", hours=1)
    own = headline("npr", "Crater seen again", hours=1)
    texts = {
        first.url: WIRE,
        second.url: "By a wire reporter. " + WIRE,
        other.url: "Our correspondent writes about the crater in different words. "
        * 12,
        own.url: WIRE,
    }
    marked = mark_copies([other, second, first, unread, own], texts)
    # The earliest keeps its place; an outlet is never a copy of itself.
    assert [item.same_text_as for item in marked] == ["", "NPR", "", "", ""]


@pytest.mark.asyncio
async def test_feeds_are_read_only_on_refresh_and_reports_outlast_them(feeds):
    calls, _, served = feeds
    store = NewsStore()
    desk = NewsDesk(Settings(), SourceRegistry(OUTLETS), store)
    empty = await desk.news()
    assert calls == [] and empty.kept and empty.refreshed_at is None
    assert empty.stories == () and empty.outlets == ("one", "two")
    # A question about the news fills an empty store once.
    filled = await desk.news(fill=True)
    assert len(calls) == 3 and filled.refreshed_at is not None
    assert (filled.reports, filled.with_text) == (3, 0)
    assert [story.outlets for story in filled.stories] == [2, 1]
    await desk.news(fill=True)
    await desk.news()
    assert len(calls) == 3

    # A report its feed has dropped stays listed; a failing feed is reported.
    served["https://one.example/health"] = rss(
        ("Sleep and memory linked", "https://one.example/sleep", datetime.now(UTC))
    )
    served["https://two.example/feed"] = RetrievalError("HTTP 503.")
    again = await desk.news(refresh=True)
    assert len(calls) == 6 and again.problems == ("Two: HTTP 503.",)
    urls = {item.url for story in again.stories for item in story.headlines}
    assert {"https://one.example/k", "https://one.example/sleep"} <= urls
    assert again.reports == 4

    # The period is chosen when reading the store, within its limits.
    old = StoredReport(
        "https://one.example/old",
        "one",
        "One",
        "Older story",
        "",
        datetime.now(UTC) - timedelta(days=20),
        "f",
        None,
        (),
        "",
    )
    gone = StoredReport(
        "https://gone.example/x",
        "gone",
        "Gone",
        "x",
        "",
        datetime.now(UTC),
        "f",
        None,
        (),
        "",
    )
    store.add([old, gone], datetime.now(UTC))
    assert (await desk.news()).reports == 4
    assert (await desk.news(days=30)).reports == 5
    assert (await desk.news(days=5000)).days == 90 and len(calls) == 6


@pytest.mark.asyncio
async def test_bulk_fetch_reads_planned_reports_once_and_marks_what_text_shows(
    feeds,
    monkeypatch,
):
    calls, _, served = feeds
    monkeypatch.setattr(news_module, "_PAUSE", 0)
    extra = OUTLETS[0].model_copy(
        update={
            "id": "three",
            "name": "Three",
            "science_feeds": ("https://three.example/feed",),
        }
    )
    served["https://three.example/feed"] = rss(
        ("Asteroid crater in new images", "https://three.example/a", datetime.now(UTC)),
        ("Asteroid crater images, again", "https://three.example/b", datetime.now(UTC)),
    )
    served["https://one.example/a"] = article(
        WIRE, '<a href="https://doi.org/10.1038/s41586-026-1">study</a>'
    )
    served["https://three.example/a"] = article("From a news agency. " + WIRE)
    served["https://three.example/b"] = RetrievalError("HTTP 403; content unavailable.")
    served["https://one.example/k"] = article("Vitamin K refusal is rising. " * 20)

    original = news_module.Fetcher.get

    async def get(self, url):
        page = await original(self, url)
        kind = "text/html" if page.body.startswith(b"<html") else page.content_type
        return Page(url, url, page.body, kind)

    monkeypatch.setattr(news_module.Fetcher, "get", get)
    desk = NewsDesk(Settings(), SourceRegistry((*OUTLETS, extra)), NewsStore())
    with pytest.raises(InputError, match="not being kept"):
        NewsDesk(Settings(), SourceRegistry(OUTLETS)).plan("all")
    await desk.news(refresh=True)
    before = len(calls)

    # Only readable reports of stories in several outlets; outlet Two is feed-only.
    several = desk.plan("several")
    assert sorted(item.url for item in several) == [
        "https://one.example/a",
        "https://three.example/a",
        "https://three.example/b",
    ]
    assert len(desk.plan("all")) == 4 and len(calls) == before

    job = desk.start_fetch("several")
    with pytest.raises(InputError, match="already running"):
        desk.start_fetch("all")
    assert job.view() | {"done": 0, "failed": 0} == {
        "total": 3,
        "outlets": 2,
        "done": 0,
        "failed": 0,
        "running": True,
        "stopped": False,
        "problems": [],
    }
    assert desk._task is not None
    await desk._task
    assert (job.done, job.failed, job.running) == (3, 1, False)
    assert job.problems == ["Three: HTTP 403; content unavailable."]
    assert len(calls) == before + 3

    news = await desk.news()
    assert news.with_text == 2
    story = news.stories[0]
    by_url = {item.url: item for item in story.headlines}
    assert by_url["https://one.example/a"].studies == ("10.1038/s41586-026-1",)
    assert by_url["https://one.example/a"].stored
    # Whichever was published first keeps its place; the other is its copy.
    copies = {
        item.source: item.same_text_as for item in story.headlines if item.same_text_as
    }
    assert list(copies.items()) in ([("Three", "One")], [("One", "Three")])
    # A report that was read, or could not be, is not planned again.
    assert desk.plan("several") == []
    assert [item.url for item in desk.plan("all")] == ["https://one.example/k"]

    # Stopping ends a running fetch and leaves the desk usable.
    served["https://one.example/k"] = article("Vitamin K refusal is rising. " * 20)
    monkeypatch.setattr(news_module, "_PAUSE", 5)
    served["https://three.example/feed"] = rss(
        *(
            (
                f"Story number {n} about comets",
                f"https://three.example/c{n}",
                datetime.now(UTC),
            )
            for n in range(3)
        )
    )
    for n in range(3):
        served[f"https://three.example/c{n}"] = article("Comets. " * 30)
    await desk.news(refresh=True)
    slow = desk.start_fetch("all")
    await asyncio.sleep(0.05)
    desk.stop_fetch()
    with pytest.raises(asyncio.CancelledError):
        assert desk._task is not None
        await desk._task
    assert slow.running is False and slow.stopped and slow.done < slow.total


def test_the_api_plans_starts_and_reports_a_fetch(feeds, monkeypatch, tmp_path):
    calls, _, served = feeds
    monkeypatch.setattr(news_module, "_PAUSE", 0)
    served["https://one.example/a"] = RetrievalError("HTTP 403; content unavailable.")
    served["https://one.example/k"] = RetrievalError("HTTP 403; content unavailable.")
    core = SourceSift(
        Settings(agent=AgentSettings(model="example/test", api_key="test-key"))
    )
    core.registry = SourceRegistry(OUTLETS)
    auth = {"Authorization": "Bearer t"}
    with TestClient(create_app(core, token="t", hosts=("testserver",))) as client:
        # Without a store there is nothing to fetch into.
        assert client.get("/api/news/text", headers=auth).status_code == 400
    core.keep_news(tmp_path / "news.db")
    with TestClient(create_app(core, token="t", hosts=("testserver",))) as client:
        assert client.get("/api/news/text").status_code == 403
        news = client.get("/api/news", headers=auth).json()
        assert news["kept"] and news["refreshed_at"] is None and calls == []
        news = client.get("/api/news?refresh=1&days=3", headers=auth).json()
        assert news["days"] == 3 and news["reports"] == 3
        for bad in ("?days=0", "?days=x", "?days=91", "?scope=some"):
            path = "/api/news/text" if "scope" in bad else "/api/news"
            assert client.get(path + bad, headers=auth).status_code == 400
        planned = client.get("/api/news/text?scope=all", headers=auth).json()
        assert planned == {"plan": {"reports": 2, "outlets": 1}, "job": None}
        assert client.get("/api/news/text", headers=auth).json()["plan"]["reports"] == 1
        bad = client.post("/api/news/text", json={"days": "7"}, headers=auth)
        assert bad.status_code == 400
        started = client.post(
            "/api/news/text", json={"scope": "all", "days": 3}, headers=auth
        ).json()
        assert started["job"]["total"] == 2
        for _ in range(50):
            job = client.get("/api/news/text?scope=all", headers=auth).json()
            if not job["job"]["running"]:
                break
        assert job["job"] | {"problems": []} == {
            "total": 2,
            "outlets": 1,
            "done": 2,
            "failed": 2,
            "running": False,
            "stopped": False,
            "problems": [],
        }
        assert job["plan"]["reports"] == 0
        assert client.delete("/api/news/text", headers=auth).status_code == 200
    assert (tmp_path / "news.db").is_file()


@pytest.mark.asyncio
async def test_a_run_reads_kept_text_without_a_request_and_keeps_what_it_reads():
    from unittest.mock import AsyncMock

    from sourcesift.retrieval.research import Research

    store = NewsStore()
    read_at = NOW - timedelta(hours=5)
    kept = "https://one.example/kept"
    fresh = "https://one.example/fresh"
    store.add(
        [
            StoredReport(
                url,
                "one",
                "One",
                title,
                "",
                NOW - timedelta(hours=9),
                "f",
                None,
                (),
                "",
            )
            for url, title in ((kept, "Kept report"), (fresh, "Fresh report"))
        ],
        NOW,
    )
    store.keep_text(
        kept, "The kept text of the report. " * 20, ["10.1038/s41586-026-1"], read_at
    )
    fetcher = AsyncMock()
    fetcher.get.return_value = Page(
        fresh, fresh, article("A report read just now. " * 20).encode(), "text/html"
    )
    prompt = f"Read {kept} and {fresh}"
    research = Research(
        Settings(), SourceRegistry(OUTLETS), fetcher, prompt, kept=store
    )
    reply = await research.research([], [kept, fresh], [])
    found: Any = reply["evidence"]
    by_url = {item["url"]: item for item in found}
    # The kept report cost no request, and says when it was actually read.
    assert [call.args[0] for call in fetcher.get.call_args_list] == [fresh]
    assert by_url[kept]["text"].startswith("The kept text")
    assert by_url[kept]["retrieved_at"].startswith(read_at.isoformat()[:19])
    assert by_url[kept]["source_id"] == "one" and by_url[kept]["limitations"] == []
    assert research.linked[kept] == ["10.1038/s41586-026-1"]
    # The other was requested, takes its date from the feed, and is now kept.
    assert by_url[fresh]["limitations"] == []
    again = store.report(fresh)
    assert again is not None and again.text and again.text.startswith("A report read")
    assert store.report("https://one.example/unknown") is None


@pytest.mark.asyncio
async def test_a_video_page_or_stub_is_marked_thin_and_failures_are_retried_later():
    store = NewsStore()
    desk = NewsDesk(Settings(), SourceRegistry(OUTLETS), store)
    now = datetime.now(UTC)
    urls = [f"https://one.example/{name}" for name in ("video", "full", "failed")]
    store.add(
        [
            StoredReport(url, "one", "One", f"Report {n}", "", now, "f", None, (), "")
            for n, url in enumerate(urls)
        ],
        now,
    )
    store.keep_text(urls[0], "Watch: the crater.", [], now)
    store.keep_text(urls[1], "A full report. " * 60, [], now)
    store.keep_problem(urls[2], "HTTP 403; content unavailable.", now)
    news = await desk.news()
    thin = {item.url: item.thin for story in news.stories for item in story.headlines}
    assert thin == {urls[0]: True, urls[1]: False, urls[2]: False}
    # A failed read is left alone for a while, then planned again.
    assert desk.plan("all") == []
    store.keep_problem(
        urls[2], "HTTP 403; content unavailable.", now - timedelta(hours=7)
    )
    assert [item.url for item in desk.plan("all")] == [urls[2]]
