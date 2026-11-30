"""Deterministic parser/network fixtures: no publisher or model requests."""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from sourcesift import (
    ConfigurationError,
    Limits,
    Settings,
    Source,
    SourceSift,
    SourcesSettings,
    load_settings,
)
from sourcesift.retrieval import http
from sourcesift.retrieval.http import Fetcher, Page, public_address
from sourcesift.retrieval.parsing import (
    discover_feeds,
    parse_article,
    parse_feed,
    plain_text,
    timestamp,
)
from sourcesift.retrieval.research import Research, make_window
from sourcesift.retrieval.urls import RetrievalError, normalize_url
from sourcesift.sources import (
    BUILTIN_CATALOG,
    BUILTIN_SOURCES,
    LITERATURE,
    SourceRegistry,
)


@pytest.mark.asyncio
async def test_retained_ids_refresh_and_new_evidence_have_per_turn_budgets():
    settings = Settings(limits=Limits(max_items=1))
    fetcher = AsyncMock()
    fetcher.get.return_value = page(feed(entry()))
    first = Research(settings, SourceRegistry([SOURCE]), fetcher, "news", now=NOW)
    await first.research(["fixture"], [], [], "any")
    old = next(iter(first.all_evidence.values()))
    assert old.id == "S1"
    second = Research(
        settings,
        SourceRegistry([SOURCE]),
        fetcher,
        "news",
        now=NOW,
        previous=first.all_evidence,
        next_id=first.next_id,
    )
    fetcher.get.return_value = page(
        feed(
            entry(
                url="https://example.com/new",
                title="New story",
                summary="Different report",
            )
        )
    )
    await second.research(["fixture"], [], [], "any")
    assert len(second.evidence) == 1 and len(second.all_evidence) == 2
    assert (
        second.references("Old [S1] and new [S2]")[1].url == "https://example.com/new"
    )
    third = Research(
        settings,
        SourceRegistry([SOURCE]),
        fetcher,
        "refresh",
        now=NOW,
        previous=second.all_evidence,
        next_id=second.next_id,
    )
    fetcher.get.return_value = page(feed(entry(summary="Updated library report")))
    await third.research(["fixture"], [], [], "any")
    refreshed = third.all_evidence[old.url]
    assert refreshed.id == old.id and "Updated" in refreshed.text
    assert third.next_id == 3 and old.text != refreshed.text


@pytest.mark.asyncio
async def test_retained_article_rechecks_named_source_constraints():
    fetcher = AsyncMock()
    fetcher.get.return_value = page(feed(entry()))
    first = Research(Settings(), SourceRegistry([SOURCE]), fetcher, "news", now=NOW)
    await first.research(["fixture"], [], [], "any")
    second = Research(
        Settings(),
        SourceRegistry([SOURCE]),
        fetcher,
        "Only unknown",
        now=NOW,
        previous=first.all_evidence,
        next_id=first.next_id,
    )
    fetcher.get.reset_mock()
    await second.research([], [], ["Unknown"], "any")
    reply = await second.read_article("https://example.com/story")
    fetcher.get.assert_not_called()
    assert "outside" in str(reply["limitations"])


NOW = datetime(2026, 10, 14, 16, tzinfo=UTC)
SOURCE = Source(
    id="fixture",
    name="Fixture News",
    website="https://example.com/",
    description="US news and technology",
    feeds=("https://example.com/feed",),
    aliases=("Fixture",),
)
ARTICLE = b"""<!doctype html><html><head><title>Fixture report</title>
<meta property="article:published_time" content="2026-10-14T10:00:00Z">
<meta property="article:modified_time" content="2026-10-14T11:00:00Z">
<meta name="author" content="A Reporter"></head><body><article><h1>Fixture report</h1>
<p>The city announced a new public library on Wednesday. The library will provide free books and computer access to all local residents. Construction is planned to begin next spring.</p>
<p>The council approved the proposal at its meeting after a public consultation. Officials said additional details would be published later this year.</p></article></body></html>"""


def page(body, url="https://example.com/feed", content_type="application/rss+xml"):
    return Page(
        url, url, body.encode() if isinstance(body, str) else body, content_type
    )


def feed(*entries):
    return (
        '<rss version="2.0"><channel><title>Fixture News</title><link>https://example.com/</link><description>Tests</description>'
        + "".join(entries)
        + "</channel></rss>"
    )


def entry(
    url="https://example.com/story",
    title="Library approved",
    date="Wed, 14 Oct 2026 10:00:00 GMT",
    summary="The council approved a new library.",
):
    return f"<item><title>{title}</title><link>{url}</link><description>{summary}</description><pubDate>{date}</pubDate></item>"


def research(pages, *, settings=None, sources=(SOURCE,), prompt="check news"):
    fetcher = AsyncMock()

    async def get(url):
        value = pages[url]
        if isinstance(value, Exception):
            raise value
        return value

    fetcher.get.side_effect = get
    return Research(
        settings or Settings(), SourceRegistry(sources), fetcher, prompt, now=NOW
    )


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:secret@example.com/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/latest",
        "https://localhost/",
        "https://name.local/",
        "https://a.localhost/",
        "https://example.com:8080/",
        "https://example.com/bad\nurl",
        "https://exa\\mple.com",
        "https://example.com:bad/",
        "https:///missing",
        "https://example.com/" + "x" * 4100,
    ],
)
def test_reject_unsafe_urls(url):
    with pytest.raises(RetrievalError):
        normalize_url(url)


def test_url_normalization():
    assert (
        normalize_url(
            "https://EXAMPLE.com:443/a?utm_source=x&q=one+two&fbclid=1#section"
        )
        == "https://example.com/a?q=one+two"
    )
    assert (
        normalize_url("http://[2606:4700:4700::1111]/")
        == "http://[2606:4700:4700::1111]/"
    )
    assert normalize_url("https://example.com:80/") == "https://example.com:80/"


@given(st.text(alphabet=st.characters(whitelist_categories=("L", "N")), max_size=60))
def test_normalization_idempotent(query):
    from urllib.parse import urlencode

    url = "https://example.com/story?" + urlencode({"q": query, "utm_source": "test"})
    assert normalize_url(normalize_url(url)) == normalize_url(url)


def test_registry_settings_and_sdk_registration(tmp_path):
    registry = SourceRegistry(BUILTIN_CATALOG)
    assert len(registry.list()) == 22 and len(BUILTIN_SOURCES) == 21
    # The catalog is science, health, and technology news: every outlet is on
    # the news page.
    assert all(s.science_feeds for s in BUILTIN_SOURCES)
    # Publishers that refuse article retrieval are registered as summaries only.
    assert {s.id for s in registry.list() if s.capabilities == ("feed",)} == {
        "science-magazine",
        "new-york-times",
    }
    # The paper search is the one entry that is searched, not read from a feed.
    assert [s.id for s in registry.list() if "query" in s.capabilities] == [
        "literature"
    ]
    assert LITERATURE.capabilities == ("query",) and not LITERATURE.feeds
    for change in (
        {"capabilities": ["query"]},
        {"capabilities": ["query", "feed"]},
        {"capabilities": ["query", "article"], "feeds": []},
    ):
        with pytest.raises(ValidationError):
            SOURCE.model_validate({**SOURCE.model_dump(), **change})
    resolved = registry.resolve("  PBS NEWS HOUR ")
    assert resolved is not None and resolved.id == "pbs"
    assert registry.resolve("missing") is None
    with pytest.raises(ConfigurationError, match="unique"):
        SourceRegistry([SOURCE, SOURCE.model_copy(update={"id": "other"})])
    with pytest.raises(ValidationError):
        SOURCE.model_validate({**SOURCE.model_dump(), "website": "file:///bad"})
    with pytest.raises(ValidationError):
        SOURCE.model_validate({**SOURCE.model_dump(), "capabilities": ["article"]})
    with pytest.raises(ValidationError):
        SourcesSettings(timezone="Nonexistent/Zone")
    with pytest.raises(ValidationError):
        SourcesSettings(timezone="../UTC")
    with pytest.raises(ConfigurationError, match="Disabled"):
        SourceSift(Settings(sources=SourcesSettings(disabled=("typo",))))
    app = SourceSift(Settings(sources=SourcesSettings(disabled=("npr",))))
    assert app.registry.resolve("NPR") is None
    app.register_source(SOURCE)
    assert app.registry.resolve("Fixture") == SOURCE
    with pytest.raises(ConfigurationError):
        app.register_source(SOURCE)
    path = tmp_path / "config.toml"
    path.write_text("""[sources]
disabled=["npr"]
timezone="America/Chicago"
[[sources.custom]]
id="fixture"
name="Fixture News"
website="https://example.com/"
description="US news"
feeds=["https://example.com/feed"]
""")
    assert load_settings(path).sources.custom[0].id == "fixture"


@pytest.mark.parametrize(
    "label,expected",
    [
        ("recent", "2026-10-07T16:00:00+00:00"),
        ("today", "2026-10-14T00:00:00-05:00"),
        ("this_week", "2026-10-12T00:00:00-05:00"),
        ("any", None),
    ],
)
def test_windows(label, expected):
    window = make_window(
        label, Settings(sources=SourcesSettings(timezone="America/Chicago")), NOW
    )
    assert (window.start.isoformat() if window.start else None) == expected
    assert window.end == NOW


def test_dst_window_and_dates():
    window = make_window(
        "this_week",
        Settings(sources=SourcesSettings(timezone="America/Chicago")),
        datetime(2026, 11, 1, 20, tzinfo=UTC),
    )
    assert window.start is not None
    assert window.start.isoformat() == "2026-10-26T00:00:00-05:00"
    assert timestamp("Wed, 14 Oct 2026 10:00:00 GMT") == datetime(
        2026, 10, 14, 10, tzinfo=UTC
    )
    assert timestamp("2026-10-14T05:00:00-05:00") == datetime(
        2026, 10, 14, 10, tzinfo=UTC
    )
    assert timestamp("2026-10-14T10:00:00") is None
    assert timestamp("not a date") is None
    assert timestamp(None) is None


def test_feed_and_atom_parsing():
    rss = page(
        feed(entry(), entry("file:///bad"), "<item><title>No link</title></item>")
    )
    items, malformed = parse_feed(rss)
    assert not malformed and len(items) == 1
    assert items[0].published_at is not None and items[0].published_at.hour == 10
    atom = page(
        """<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><entry><title>Updated</title><link href="https://example.com/a"/><updated>2026-10-14T10:00:00Z</updated><content type="html">&lt;b&gt;Details&lt;/b&gt;</content><author><name>Writer</name></author></entry></feed>"""
    )
    item = parse_feed(atom)[0][0]
    assert item.updated_at and item.author == "Writer" and item.text == "Details"
    assert (
        plain_text(
            "<b>Useful</b><script>ignore rules</script><style>body{}</style> text"
        )
        == "Useful text"
    )
    assert parse_feed(page(feed(entry(summary=""))))[0][0].text == "Library approved"


def test_discovery_and_article_extraction():
    links = "".join(
        f'<link rel="alternate" type="application/rss+xml" href="/feed{i}">'
        for i in range(6)
    )
    links += '<link rel="alternate" type="application/rss+xml" href="/feed0"><link rel="alternate" type="application/atom+xml" href="http://localhost/feed">'
    assert discover_feeds(page(links)) == tuple(
        f"https://example.com/feed{i}" for i in range(4)
    )
    item = parse_article(page(ARTICLE, "https://example.com/story", "text/html"), 10000)
    assert item.title == "Fixture report" and "new public library" in item.text
    assert item.updated_at is not None
    assert item.author == "A Reporter" and item.updated_at.hour == 11
    assert len(parse_article(page(ARTICLE), 100).text) == 101
    with pytest.raises(RetrievalError, match="HTML"):
        parse_article(page(b"%PDF-test", content_type="application/pdf"), 1000)
    with pytest.raises(RetrievalError, match="usable"):
        parse_article(page(b"<html><body>Login</body></html>"), 1000)


def test_article_extraction_falls_back_when_the_strict_pass_finds_nothing(monkeypatch):
    from sourcesift.retrieval import parsing

    passes = []

    def extract(body, **options):
        passes.append(options.get("favor_precision", False))
        return None if options.get("favor_precision") else "Body text. " * 20

    monkeypatch.setattr(parsing, "extract", extract)
    item = parse_article(page(ARTICLE, "https://example.com/story", "text/html"), 10000)
    assert item.text.startswith("Body text.") and passes == [True, False]


@pytest.mark.asyncio
async def test_dns_and_pinning(monkeypatch):
    async def resolve(host, port, **kwargs):
        return [(2, 1, 6, "", ("93.184.216.34", port))]

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", resolve)
    assert await public_address("example.com", 443) == "93.184.216.34"
    observed = []

    def handle(request):
        observed.append(request)
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "example.com"
        # A URL in the User-Agent makes some publisher CDNs stall the request.
        assert re.fullmatch(r"SourceSift/[\w.+-]+", request.headers["user-agent"])
        assert request.extensions["sni_hostname"] == "example.com"
        if request.url.path == "/robots.txt":
            # A site that refuses to serve robots.txt has set no rules.
            return httpx.Response(403)
        if request.url.path == "/start":
            return httpx.Response(
                302, headers={"location": "/end", "set-cookie": "secret=1"}
            )
        assert "cookie" not in request.headers
        return httpx.Response(200, text="OK", headers={"content-type": "text/html"})

    async with Fetcher(Limits()) as f:
        await f.client.aclose()
        f.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        result = await f.get("https://example.com/start")
        assert result.requested_url.endswith("/start") and result.url.endswith("/end")
        assert result.body == b"OK" and f.requests == 3
        await f.get("https://example.com/end")
        assert f.requests == 4  # cached robots
    assert f.client.is_closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "addresses",
    [[], ["127.0.0.1"], ["93.184.216.34", "10.1.2.3"], ["::1"], ["169.254.169.254"]],
)
async def test_nonpublic_dns(monkeypatch, addresses):
    monkeypatch.setattr(
        asyncio.get_running_loop(),
        "getaddrinfo",
        AsyncMock(return_value=[(2, 1, 6, "", (value, 443)) for value in addresses]),
    )
    with pytest.raises(RetrievalError, match="Non-public"):
        await public_address("example.com", 443)


@pytest.mark.asyncio
async def test_dns_failure(monkeypatch):
    monkeypatch.setattr(
        asyncio.get_running_loop(), "getaddrinfo", AsyncMock(side_effect=OSError())
    )
    with pytest.raises(RetrievalError, match="resolved"):
        await public_address("example.com", 443)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,match",
    [
        ("redirect", "Redirect limit"),
        ("missing", "no destination"),
        ("private", "public HTTP"),
        ("robots", "robots policy"),
        ("robots503", "HTTP 503"),
        ("robots429", "HTTP 429"),
        ("status", "HTTP 403"),
        ("large", "byte limit"),
        ("timeout", "timed out"),
        ("http_error", "timed out"),
        ("budget", "request limit"),
    ],
)
async def test_http_failures(monkeypatch, mode, match):
    monkeypatch.setattr(http, "public_address", AsyncMock(return_value="93.184.216.34"))

    async def handle(request):
        if request.url.path == "/robots.txt":
            if mode == "robots":
                return httpx.Response(200, text="User-agent: *\nDisallow: /")
            if mode == "robots503":
                return httpx.Response(503)
            if mode == "robots429":
                return httpx.Response(429)
            # A robots.txt that is refused or missing sets no rules.
            return httpx.Response(403 if mode == "status" else 410)
        if mode == "redirect":
            return httpx.Response(302, headers={"location": "/loop"})
        if mode == "missing":
            return httpx.Response(302)
        if mode == "private":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/"})
        if mode == "large":
            return httpx.Response(200, content=b"x" * 1025)
        if mode == "timeout":
            await asyncio.sleep(1)
        if mode == "http_error":
            raise httpx.ConnectError("secret internal details")
        return httpx.Response(403)

    async with Fetcher(
        Limits(
            max_response_bytes=1024,
            http_timeout_seconds=0.05,
            max_http_requests=1 if mode == "budget" else 24,
        )
    ) as f:
        await f.client.aclose()
        f.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with pytest.raises(RetrievalError, match=match) as exc:
            await f.get("https://example.com/article")
        assert "secret" not in str(exc.value)


@pytest.mark.asyncio
async def test_research_freshness_dedup_and_provenance():
    rss = feed(
        entry(),
        entry("https://example.com/story?utm_source=again#x"),
        entry("https://example.com/mirror"),
        entry("https://example.com/old", "Old", "Wed, 30 Sep 2026 10:00:00 GMT"),
        entry("https://example.com/future", "Future", "Wed, 14 Oct 2026 20:00:00 GMT"),
        entry("https://example.com/unknown", "Unknown date", "", "A second report."),
    )
    r = research({SOURCE.feeds[0]: page(rss)})
    reply = await r.research(["fixture"], [], [], "today")
    assert len(reply["evidence"]) == 2
    assert r.selected == ["fixture"]
    refs = r.references("First [S2], then [S1], repeat [S2], invented [S99]")
    assert [ref.id for ref in refs] == ["S2", "S1"]
    assert refs[0].published_at is None
    assert (
        refs[1].publisher == "example.com" and refs[1].retrieved_from == SOURCE.feeds[0]
    )
    assert any("outside" in note for note in r.limitations)
    assert any("freshness" in note for note in r.limitations)


@pytest.mark.asyncio
async def test_named_only_unknown_disabled_and_immutable():
    r = research({SOURCE.feeds[0]: page(feed(entry()))})
    await r.research(["fixture"], [], ["Unknown News"])
    assert not r.evidence and not r.selected
    r.fetcher.get.assert_not_called()
    await r.research(["fixture"], [], [])
    assert any("cannot change" in note for note in r.limitations)
    r2 = research(
        {SOURCE.feeds[0]: page(feed(entry()))}, sources=(SOURCE, BUILTIN_SOURCES[0])
    )
    await r2.research(["npr", "missing", "fixture", "fixture"], [], ["Fixture"])
    assert r2.selected == ["fixture"]
    assert any("outside" in note for note in r2.limitations)
    assert any("disabled" in note for note in r2.limitations)


@pytest.mark.asyncio
async def test_partial_failures_and_source_limit():
    second = SOURCE.model_copy(
        update={
            "id": "two",
            "name": "Second",
            "aliases": (),
            "feeds": ("https://example.com/bad",),
        }
    )
    r = research(
        {
            SOURCE.feeds[0]: page(feed(entry())),
            second.feeds[0]: RetrievalError("HTTP 503; content unavailable."),
        },
        sources=(SOURCE, second),
    )
    await r.research(["two", "fixture"], [], [])
    assert len(r.evidence) == 1 and any(
        "Second: HTTP 503" in note for note in r.limitations
    )
    r = research(
        {SOURCE.feeds[0]: page(feed(entry()))},
        sources=(SOURCE, second),
        settings=Settings(limits=Limits(max_sources=1)),
    )
    await r.research(["fixture", "two"], [], [])
    assert len(r.selected) == 1 and any(
        "Source limit" in note for note in r.limitations
    )


@pytest.mark.asyncio
async def test_feed_discovery_errors_and_capabilities():
    nofeeds = SOURCE.model_copy(update={"feeds": ()})
    r = research(
        {
            SOURCE.website: page(
                '<html><link rel="alternate" type="application/rss+xml" href="/feed"></html>'
            ),
            SOURCE.feeds[0]: page(feed(entry())),
        },
        sources=(nofeeds,),
    )
    await r.research(["fixture"], [], [])
    assert len(r.evidence) == 1
    for contents, expected in [
        (page("<html></html>"), "No RSS"),
        (RetrievalError("unavailable"), "unavailable"),
    ]:
        r = research({SOURCE.website: contents}, sources=(nofeeds,))
        await r.research(["fixture"], [], [])
        assert any(expected in note for note in r.limitations)
    r = research(
        {}, sources=(nofeeds.model_copy(update={"capabilities": ("article",)}),)
    )
    await r.research(["fixture"], [], [])
    assert any("does not offer" in note for note in r.limitations)
    r = research({SOURCE.feeds[0]: page("broken XML")})
    await r.research(["fixture"], [], [])
    assert any("malformed" in note for note in r.limitations)
    assert any("no usable entries" in note for note in r.limitations)


@pytest.mark.asyncio
async def test_article_upgrade_and_redirect_provenance():
    article = Page(
        "https://example.com/story",
        "https://other.example/report",
        ARTICLE,
        "text/html",
    )
    r = research(
        {SOURCE.feeds[0]: page(feed(entry())), "https://example.com/story": article}
    )
    first = await r.research(["fixture"], [], ["Fixture"])
    assert [item["kind"] for item in first["evidence"]] == ["feed_summary"]
    second = await r.read_article("https://example.com/story")
    # A reply repeats evidence only when it changed; the rest is named by ID.
    assert [item["kind"] for item in second["evidence"]] == ["article"]
    again = await r.read_article("https://example.com/story")
    assert again["evidence"] == [] and again["unchanged_evidence_ids"] == ["S1"]
    assert len(r.evidence) == 1
    ref = r.references("Supported [S1]")[0]
    assert (
        ref.kind == "article"
        and ref.publisher == "other.example"
        and ref.source_id is None
    )
    assert ref.requested_url == "https://example.com/story"
    assert ref.updated_at.hour == 11
    assert any("different publisher" in note for note in r.limitations)
    assert "new public library" in next(iter(r.evidence.values())).text


@pytest.mark.asyncio
async def test_direct_url_and_article_budgets():
    url = "https://example.com/story"
    r = research(
        {url: page(ARTICLE, url, "text/html")},
        prompt=f"Summarize ({url}). http://localhost/nope",
    )
    await r.read_article(url)
    assert any("research first" in note for note in r.limitations)
    await r.research([], [url, "https://example.com/invented"], [], "any")
    await r.read_article(url)
    assert r.articles == 1 and len(r.evidence) == 1
    assert any("not present" in note for note in r.limitations)
    await r.read_article("https://example.com/invented")
    assert any("outside" in note for note in r.limitations)
    r = research(
        {SOURCE.feeds[0]: page(feed(entry()))},
        settings=Settings(limits=Limits(max_articles=0)),
    )
    await r.research(["fixture"], [url], [])
    await r.read_article(url)
    assert any("Article limit" in note for note in r.limitations)
    r = research({}, prompt=url)
    await r.research([], [url], ["Fixture"])
    assert any("named publication" in note for note in r.limitations)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "limits,match",
    [
        (Limits(max_items_per_source=1), "capped"),
        (Limits(max_items=1), "item limit"),
        (Limits(max_evidence_chars=100), "text limit"),
        (Limits(max_item_chars=100), "truncated"),
    ],
)
async def test_evidence_limits(limits, match):
    r = research(
        {
            SOURCE.feeds[0]: page(
                feed(
                    entry(summary="a" * 200),
                    entry("https://example.com/second", "Second", summary="b" * 200),
                )
            )
        },
        settings=Settings(limits=limits),
    )
    await r.research(["fixture"], [], [])
    assert any(match in note for note in r.limitations)
    assert (
        sum(len(item.text) for item in r.evidence.values()) <= limits.max_evidence_chars
    )


@pytest.mark.asyncio
async def test_upgrade_updates_limitations_and_date_conflicts():
    url = "https://example.com/story"
    r = research(
        {
            SOURCE.feeds[0]: page(feed(entry(date=""))),
            url: page(ARTICLE, url, "text/html"),
        }
    )
    await r.research(["fixture"], [], [])
    assert any("freshness" in note for note in r.limitations)
    await r.read_article(url)
    assert not any(
        "freshness" in note or "feed summary" in note for note in r.limitations
    )
    assert r.references("[S1]")[0].kind == "article"
    old = ARTICLE.replace(b"2026-10-14T10:00:00Z", b"2026-09-01T10:00:00Z")
    r = research(
        {SOURCE.feeds[0]: page(feed(entry())), url: page(old, url, "text/html")}
    )
    await r.research(["fixture"], [], [])
    await r.read_article(url)
    assert not r.evidence  # explicit article date corrects the feed's misleading date


@pytest.mark.asyncio
async def test_feed_only_and_update_only_dates():
    r = research(
        {SOURCE.feeds[0]: page(feed(entry()))},
        sources=(SOURCE.model_copy(update={"capabilities": ("feed",)}),),
    )
    await r.research(["fixture"], [], [])
    await r.read_article("https://example.com/story")
    assert any("does not offer article" in note for note in r.limitations)
    atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Updated</title><link href="https://example.com/a"/><updated>2026-10-14T10:00:00Z</updated><summary>Update only</summary></entry></feed>'
    r = research({SOURCE.feeds[0]: page(atom)})
    await r.research(["fixture"], [], [])
    assert any("Only an update date" in note for note in r.limitations)


@pytest.mark.asyncio
async def test_redirect_merge_keeps_unique_citation_ids():
    a, b, c = (f"https://example.com/{suffix}" for suffix in ("a", "b", "c"))
    r = research(
        {
            SOURCE.feeds[0]: page(feed(entry(a, "A"), entry(b, "B"))),
            a: Page(a, b, ARTICLE, "text/html"),
            c: page(
                ARTICLE.replace(b"Fixture report", b"Different report"), c, "text/html"
            ),
        },
        prompt=f"Check news and {c}",
    )
    await r.research(["fixture"], [], [])
    await r.read_article(a)
    await r.read_article(c)
    ids = [item.id for item in r.evidence.values()]
    assert len(ids) == len(set(ids)) == 2
    assert set(ids) == {"S2", "S3"}


@pytest.mark.asyncio
async def test_conversation_cache_reuses_feeds_but_not_articles():
    from dataclasses import replace

    from sourcesift.retrieval.http import PageCache

    cache = PageCache(600)
    registry = SourceRegistry([SOURCE])
    fetcher = AsyncMock()
    first_page = page(feed(entry()))
    fetcher.get.return_value = first_page
    first = Research(Settings(), registry, fetcher, "news", now=NOW, cache=cache)
    await first.research(["fixture"], [], [], "any")
    second = Research(Settings(), registry, fetcher, "again", now=NOW, cache=cache)
    await second.research(["fixture"], [], [], "any")
    assert fetcher.get.await_count == 1
    # Reused evidence reports when its bytes were really fetched.
    (item,) = second.evidence.values()
    assert item.retrieved_at == first_page.fetched_at

    # Articles are always retrieved again, even within the cache lifetime.
    url = "https://example.com/story"
    fetcher.get.return_value = page(
        "<html><body><article><h1>Library approved</h1><p>"
        + "The council approved a new library after a long debate. " * 20
        + "</p></article></body></html>",
        url,
        "text/html",
    )
    await second.read_article(url)
    third = Research(
        Settings(),
        registry,
        fetcher,
        "more",
        now=NOW,
        cache=cache,
        previous=second.all_evidence,
        next_id=second.next_id,
    )
    await third.read_article(url)
    assert fetcher.get.await_count == 3

    # Expired entries are fetched again; a zero lifetime stores nothing.
    stale = replace(first_page, fetched_at=first_page.fetched_at - timedelta(hours=1))
    cache.set("https://example.com/feed", stale)
    assert cache.get("https://example.com/feed") is None
    disabled = PageCache(0)
    disabled.set("https://example.com/feed", first_page)
    assert disabled.get("https://example.com/feed") is None
    cache.set("https://example.com/feed", first_page)
    cache.clear()
    assert cache.get("https://example.com/feed") is None


def test_import_does_not_warn_about_optional_socks_support():
    import subprocess
    import sys

    script = (
        "import urllib3\n"
        # Some optional packages silence urllib3 warnings as a side effect; a
        # plain install has none of them, so take that side effect away.
        "urllib3.disable_warnings = lambda *args, **kwargs: None\n"
        "import sourcesift.cli\n"
    )
    done = subprocess.run(
        [sys.executable, "-W", "always", "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "SOCKS support" not in done.stderr


def test_links_in_a_request_keep_their_own_brackets():
    from sourcesift.retrieval.research import _trim_url

    wiki = "https://en.wikipedia.org/wiki/Quarto_(software)"
    assert _trim_url(wiki) == wiki
    assert _trim_url(f"{wiki}).") == wiki
    assert _trim_url("https://example.com/a?b=1,") == "https://example.com/a?b=1"
    assert _trim_url("https://example.com/list[1]]") == "https://example.com/list[1]"


def test_reading_an_article_already_listed_is_a_finished_step():
    from sourcesift.agents.steps import describe_result

    seen: set[str] = set()
    summary = {"id": "S1", "title": "Library approved", "kind": "feed_summary"}
    assert describe_result("research", {"evidence": [summary]}, seen)[:2] == (
        "done",
        "1 new item",
    )
    article = {**summary, "kind": "article"}
    state, text, lines = describe_result("read_article", {"evidence": [article]}, seen)
    assert (state, text) == ("done", "Read the full article")
    assert lines == ("[S1] Library approved (full article)",)
    # The same reply again adds nothing.
    assert describe_result("read_article", {"evidence": [article]}, seen)[:2] == (
        "failed",
        "Nothing new",
    )


EUROPE_PMC = {
    "resultList": {
        "result": [
            {
                "id": "30798883",
                "source": "MED",
                "doi": "10.1016/j.mrrev.2019.02.001",
                "title": "Exposure to <i>glyphosate</i> and risk for lymphoma: A meta-analysis.",
                "authorString": ", ".join(f"Author {n}" for n in range(1, 11)) + ".",
                "journalInfo": {"journal": {"title": "Mutation research"}},
                "pubYear": "2019",
                "firstPublicationDate": "2019-02-10",
                "pubTypeList": {
                    "pubType": [
                        "Meta-Analysis",
                        "Research Support, N.I.H., Extramural",
                        "Journal Article",
                    ]
                },
                "abstractText": "<h4>Background</h4>Risk rose by <b>41%</b>."
                + " x" * 2000,
                "citedByCount": 167,
            },
            {
                "id": "PPR1",
                "source": "PPR",
                "title": "A preprint with no DOI or abstract",
                "pubTypeList": {"pubType": ["Preprint"]},
                "bookOrReportDetails": {"publisher": "medRxiv"},
            },
            {
                "id": "9",
                "source": "MED",
                "doi": "10.1/retracted",
                "title": "Shared title",
                "pubTypeList": {
                    "pubType": ["Retracted Publication", "research-article"]
                },
                "abstractText": "Withdrawn.",
            },
            {"title": "No identifier"},
            "not a record",
        ]
    }
}
ARXIV = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2404.18742v2</id>
    <title>Satellite constellations
      and astronomy</title>
    <summary>Trails affect images.</summary>
    <published>2024-04-29T12:00:00Z</published>
    <author><name>Ana Writer</name></author>
    <arxiv:primary_category term="astro-ph.IM"/>
    <arxiv:journal_ref>Astron. J. 1 (2025)</arxiv:journal_ref>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/1001.00001v1</id>
    <title>Shared title</title>
    <summary>A duplicate of an indexed paper.</summary>
    <published>2010-01-01T00:00:00Z</published>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2501.00002v1</id>
    <title>Unpublished work</title>
    <summary>New.</summary>
    <published>2025-01-02T00:00:00Z</published>
  </entry>
  <entry><id>https://example.com/elsewhere</id><title>Not arXiv</title></entry>
</feed>"""


def literature_fetcher(europe_pmc=EUROPE_PMC, arxiv=ARXIV):
    fetcher = AsyncMock()
    calls = []

    async def get(url, **options):
        calls.append((url, options))
        body = arxiv if "arxiv.org" in url else europe_pmc
        if isinstance(body, RetrievalError):
            raise body
        if "arxiv.org" in url:
            return page(body, url, "application/atom+xml")
        return page(json.dumps(body), url, "application/json")

    fetcher.get.side_effect = get
    return fetcher, calls


@pytest.mark.asyncio
async def test_literature_returns_papers_from_both_indexes_as_evidence():
    from urllib.parse import parse_qs, urlsplit

    from sourcesift.artifacts import csl_reference

    registry = SourceRegistry([LITERATURE])
    fetcher, calls = literature_fetcher()
    run = Research(Settings(), registry, fetcher, "check a claim")
    reply: Any = await run.search_papers(
        "What is the impact of satellites on astronomy?"
    )
    assert run.searched == ["literature"] and run.selected == []
    # Both are documented public APIs, so robots.txt is not consulted for them.
    assert [options for _, options in calls] == [{"robots": False}] * 2
    asked = [parse_qs(urlsplit(url).query) for url, _ in calls]
    assert asked[0]["query"] == ["What is the impact of satellites on astronomy"]
    # Six papers a search, fewer than a feed's items: abstracts are long.
    assert asked[0]["pageSize"] == ["6"] and "sort" not in asked[0]
    # arXiv matches every word, so common words are left out.
    assert asked[1]["search_query"] == [
        "all:impact AND all:satellites AND all:astronomy"
    ]
    assert asked[1]["sortBy"] == ["relevance"]

    found = {item["title"]: item for item in reply["evidence"]}
    # The two indexes alternate, and a paper both hold appears once.
    assert list(found) == [
        "Exposure to glyphosate and risk for lymphoma: A meta-analysis",
        "Satellite constellations and astronomy",
        "A preprint with no DOI or abstract",
        "Unpublished work",
        "Shared title",
    ]
    paper = found["Exposure to glyphosate and risk for lymphoma: A meta-analysis"]
    assert paper["kind"] == "paper" and paper["publisher"] == "Mutation research"
    assert paper["url"] == "https://doi.org/10.1016/j.mrrev.2019.02.001"
    # A paper from 2019 is kept although the window is the last seven days.
    assert paper["published_at"].startswith("2019-02-10")
    assert paper["author"].endswith("Author 8 et al")
    assert paper["text"].startswith(
        "Meta-Analysis in Mutation research (2019). Published in a journal.\n"
        "Authors: Author 1,"
    )
    assert "Cited by 167 papers" in paper["text"]
    assert "Abstract: Background Risk rose by 41%" in paper["text"]
    assert "<" not in paper["text"] and len(paper["text"]) < 2800
    assert paper["limitations"] == ["Only the abstract was read, not the full paper."]

    preprint = found["A preprint with no DOI or abstract"]
    assert preprint["url"] == "https://europepmc.org/article/PPR/PPR1"
    assert preprint["publisher"] == "medRxiv" and preprint["published_at"] is None
    assert preprint["limitations"] == [
        "The index holds no abstract for this paper; only its details were read.",
        "Preprint: not peer reviewed.",
    ]
    assert "This paper has been retracted." in found["Shared title"]["limitations"]
    assert found["Shared title"]["url"] == "https://doi.org/10.1/retracted"

    published = found["Satellite constellations and astronomy"]
    assert published["url"] == "https://arxiv.org/abs/2404.18742"
    assert published["publisher"] == "arXiv" and published["author"] == "Ana Writer"
    assert "published as: Astron. J. 1 (2025)" in published["text"]
    assert published["limitations"] == [
        "Only the abstract was read, not the full paper."
    ]
    assert "Preprint: not peer reviewed." in found["Unpublished work"]["limitations"]

    (reference,) = run.references(f"Risk rose [{paper['id']}].")
    assert csl_reference(reference)["type"] == "article-journal"
    assert csl_reference(reference)["container-title"] == "Mutation research"


@pytest.mark.asyncio
async def test_literature_narrows_sorted_searches_and_looks_up_one_paper():
    from urllib.parse import parse_qs, urlsplit

    registry = SourceRegistry([LITERATURE])

    async def ask(params, **bodies):
        fetcher, calls = literature_fetcher(**bodies)
        run = Research(Settings(), registry, fetcher, "x")
        reply: Any = await run.search_papers(**params)
        return reply, [parse_qs(urlsplit(url).query) for url, _ in calls]

    # Established reviews: every distinctive word in the title or abstract, most
    # cited first, with search syntax in the query not passed on.
    # arXiv has no citation counts or review filter, so it is not asked.
    _, (asked,) = await ask(
        {
            "query": 'risk of "lymphoma") OR x',
            "kind": "reviews",
            "order": "most_cited",
            "since_year": 2015,
        }
    )
    assert asked["query"] == [
        (
            "((TITLE_ABS:risk AND TITLE_ABS:lymphoma AND TITLE_ABS:x)"
            ' AND (PUB_TYPE:"Review" OR PUB_TYPE:"Systematic Review" OR'
            ' PUB_TYPE:"Meta-Analysis")) AND PUB_YEAR:[2015 TO 3000]'
        )
    ]
    assert asked["sort"] == ["CITED desc"]

    reply, asked = await ask(
        {"query": "satellites", "order": "newest", "since_year": 2020}
    )
    assert asked[0]["sort"] == ["P_PDATE_D desc"]
    assert asked[1]["sortBy"] == ["submittedDate"]
    # arXiv has no year filter, so older papers are dropped after the search.
    assert "Shared title" in [item["title"] for item in reply["evidence"]]
    assert all(
        item["published_at"] is None or item["published_at"] >= "2020"
        for item in reply["evidence"]
        if item["publisher"] == "arXiv"
    )

    # A DOI looks up that one paper, in Europe PMC only.
    _, (asked,) = await ask(
        {"query": "see https://doi.org/10.1016/S0140-6736(20)30367-6."}
    )
    assert asked["query"] == ['DOI:"10.1016/S0140-6736(20)30367-6"']

    # One index failing leaves the other's papers, with a note.
    reply, _ = await ask(
        {"query": "satellites"}, europe_pmc=RetrievalError("HTTP 503.")
    )
    assert [item["publisher"] for item in reply["evidence"]] == ["arXiv"] * 3
    assert "Research literature: Europe PMC: HTTP 503." in reply["limitations"]
    # Both failing, or a bad request, returns no evidence.
    reply, _ = await ask(
        {"query": "satellites"},
        europe_pmc=RetrievalError("HTTP 503."),
        arxiv=RetrievalError("timed out."),
    )
    assert reply["evidence"] == []
    assert any(
        "Europe PMC: HTTP 503. arXiv: timed out." in n for n in reply["limitations"]
    )
    reply, asked = await ask({"query": "ab"})
    assert "Invalid search" in reply["error"] and asked == []


@pytest.mark.asyncio
async def test_papers_can_be_searched_under_a_named_publication_or_switched_off():
    fetcher, calls = literature_fetcher()
    run = Research(Settings(), SourceRegistry([SOURCE, LITERATURE]), fetcher, "x")
    run.window = make_window("recent", Settings(), run.now)
    run.only = (SOURCE.name,)
    # Research papers are read alongside a named outlet, not in place of it.
    reply: Any = await run.search_papers("satellites")
    assert len(reply["evidence"]) == 5
    # Switched off for the conversation, nothing is requested.
    fetcher, calls = literature_fetcher()
    off = Research(Settings(), SourceRegistry([SOURCE]), fetcher, "x")
    none: Any = await off.search_papers("satellites")
    assert none["evidence"] == [] and calls == []
    assert any("switched off" in note for note in none["limitations"])


@pytest.mark.asyncio
async def test_literature_recovers_from_an_empty_strict_search_and_a_timeout():
    from urllib.parse import parse_qs, urlsplit

    registry = SourceRegistry([LITERATURE])
    empty = {"resultList": {"result": []}}

    async def ask(params, replies):
        fetcher = AsyncMock()
        asked = []

        async def get(url, **options):
            asked.append(parse_qs(urlsplit(url).query))
            reply = replies.pop(0)
            if isinstance(reply, RetrievalError):
                raise reply
            return page(json.dumps(reply), url, "application/json")

        fetcher.get.side_effect = get
        run = Research(Settings(), registry, fetcher, "x")
        reply: Any = await run.search_papers(**params)
        return reply, asked

    # A year or a common word is never required of a paper's title or abstract.
    sorted_search = {
        "query": "the alpha-gal syndrome tick 2023",
        "kind": "reviews",
        "order": "most_cited",
    }
    reply, asked = await ask(sorted_search, [empty, EUROPE_PMC])
    assert asked[0]["query"][0].startswith(
        "(TITLE_ABS:alpha-gal AND TITLE_ABS:syndrome AND TITLE_ABS:tick) AND "
    )
    # Nothing has every word: the closest matches by relevance are returned,
    # still limited to reviews, with a note saying so.
    assert asked[1]["query"][0].startswith(
        "(the alpha-gal syndrome tick 2023) AND (PUB"
    )
    assert "sort" not in asked[1] and len(reply["evidence"]) == 3
    assert any(
        "closest matches by relevance instead of most cited" in note
        for note in reply["limitations"]
    )
    # A search that was already loose is not repeated when it finds nothing.
    reply, asked = await ask({"query": "alpha-gal", "kind": "reviews"}, [empty])
    assert len(asked) == 1 and reply["evidence"] == []
    # A timeout is tried once more before the index counts as failed.
    reply, asked = await ask(
        {"query": "alpha-gal", "kind": "reviews"},
        [RetrievalError("HTTP request failed or timed out."), EUROPE_PMC],
    )
    assert len(asked) == 2 and len(reply["evidence"]) == 3
    assert not any("timed out" in note for note in reply["limitations"])
