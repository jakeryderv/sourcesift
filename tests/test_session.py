"""Multi-turn evidence, rollback, budgets, and streaming through the real agent."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from email.utils import format_datetime

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from sourcesift import (
    AgentSettings,
    InputError,
    Limits,
    ModelError,
    Settings,
    SourceSift,
)
from sourcesift.agents import runtime
from sourcesift.retrieval.http import Fetcher, Page


@pytest.fixture
def settings():
    return Settings(agent=AgentSettings(model="example/test", api_key="private-key"))


@pytest.fixture
def install(monkeypatch):
    def install_model(respond=None, stream=None):
        @asynccontextmanager
        async def model(settings):
            if stream is not None:
                yield FunctionModel(stream_function=stream)
            else:
                assert respond is not None
                yield FunctionModel(respond)

        monkeypatch.setattr(runtime, "_openrouter_model", model)

    return install_model


def task_payload(messages):
    return next(
        json.loads(part.content)
        for message in reversed(messages)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    )


@pytest.mark.asyncio
async def test_followups_retain_evidence_and_upgrade_second_article(
    settings, install, monkeypatch
):
    calls = 0
    # Capture publication before the run clock, including across second boundaries.
    date = format_datetime(datetime.now(UTC))

    async def get(self, url):
        self.requests += 1
        if "feeds.npr" in url:
            body = f'<rss version="2.0"><channel><title>NPR</title><item><title>First story</title><link>https://www.npr.org/first</link><description>First summary.</description><pubDate>{date}</pubDate></item><item><title>Second story</title><link>https://www.npr.org/second</link><description>Second summary.</description><pubDate>{date}</pubDate></item></channel></rss>'
        else:
            assert url == "https://www.npr.org/second"
            body = (
                "<html><head><title>Second story</title></head><body><article><h1>Second story</h1><p>"
                + "The second story explains the public library funding proposal in detail. "
                * 30
                + "</p></article></body></html>"
            )
        return Page(
            url,
            url,
            body.encode(),
            "application/rss+xml" if "feeds.npr" in url else "text/html",
        )

    monkeypatch.setattr(Fetcher, "get", get)

    async def respond(messages, info):
        nonlocal calls
        calls += 1
        payload = task_payload(messages)
        if calls == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "research",
                        {
                            "source_ids": ["npr"],
                            "direct_urls": [],
                            "only_sources": [],
                            "window": "recent",
                        },
                    )
                ]
            )
        if calls == 2:
            return ModelResponse(
                parts=[TextPart("1. First story [S1]\n2. Second story [S2]")]
            )
        assert payload["retained_evidence"][1]["id"] == "S2"
        if calls == 3:
            assert "Second story [S2]" in str(messages)
            return ModelResponse(
                parts=[
                    ToolCallPart("read_article", {"url": "https://www.npr.org/second"})
                ]
            )
        return ModelResponse(
            parts=[TextPart("The second story describes library funding. [S2]")]
        )

    install(respond)
    session = SourceSift(settings).session()
    first = await session.run("Check news")
    second = await session.run("Read the second one")
    third = await session.run("Summarize that again")
    assert [ref.id for ref in first.references] == ["S1", "S2"]
    assert second.references[0].kind == "article"
    assert second.references[0].id == third.references[0].id == "S2"
    assert first.references[1].kind == "feed_summary"
    assert second.http_requests == 1 and third.http_requests == 0
    assert any("retained" in note for note in third.limitations)
    assert len(session.turns) == 3
    # Retained evidence is listed by citation ID without its text.
    assert [(item.id, item.kind) for item in session.evidence] == [
        ("S1", "feed_summary"),
        ("S2", "article"),
    ]
    assert not hasattr(session.evidence[0], "text")
    # A second request for the same feed in this conversation reuses the cached page.
    calls = 0
    fourth = await session.run("Check news")
    assert fourth.http_requests == 0
    session.reset()
    assert session.evidence == ()
    calls = 0
    fifth = await session.run("Check news")
    assert fifth.http_requests == 3


@pytest.mark.asyncio
async def test_reset_and_isolated_sessions(settings, install):
    app = SourceSift(settings)
    session = app.session()

    def respond(messages, info):
        assert "private-key" not in str(messages)
        return ModelResponse(parts=[TextPart("Library summary")])

    install(respond)
    await session.run("What is in the news?")
    await session.run("Shorter please")
    other = app.session()
    assert other.turns == () and len(session.turns) == 2
    session.reset()
    assert len(session.turns) == 0
    with pytest.raises(InputError, match="max_input_bytes"):
        await session.run("x" * 200_000)


@pytest.mark.asyncio
async def test_failure_cancel_concurrency_and_recovery(settings, install):
    session = SourceSift(settings).session()
    install(lambda messages, info: ModelResponse(parts=[TextPart("Completed")]))
    await session.run("First")
    started = asyncio.Event()

    async def block(messages, info):
        started.set()
        await asyncio.Event().wait()

    install(block)
    task = asyncio.create_task(session.run("Cancelled prompt"))
    await started.wait()
    with pytest.raises(InputError, match="already running"):
        await session.run("Concurrent")
    with pytest.raises(InputError, match="Cancel"):
        session.reset()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not session.busy and len(session.turns) == 1

    def fail(messages, info):
        raise ModelHTTPError(503, "example/test", {"secret": "private-key"})

    install(fail)
    with pytest.raises(ModelError):
        await session.run("Failed prompt")

    def recover(messages, info):
        assert "Cancelled prompt" not in str(messages) and "Failed prompt" not in str(
            messages
        )
        assert "Completed" in str(messages)
        return ModelResponse(parts=[TextPart("Recovered")])

    install(recover)
    await session.run("Continue")
    assert len(session.turns) == 2
    with pytest.raises(InputError, match="nonempty"):
        await session.run(" ")
    assert not session.busy


@pytest.mark.asyncio
async def test_turn_and_byte_limits(settings, install):
    install(lambda messages, info: ModelResponse(parts=[TextPart("Answer")]))
    session = SourceSift(
        settings.model_copy(update={"limits": Limits(max_session_turns=1)})
    ).session()
    await session.run("first")
    with pytest.raises(InputError, match="turn limit"):
        await session.run("second")
    session.reset()
    await session.run("fresh")
    small = SourceSift(
        settings.model_copy(update={"limits": Limits(max_session_bytes=1024)})
    ).session()
    with pytest.raises(InputError, match="context limit"):
        await small.run("too large")
    assert not small.turns
    # Oversized response rolls back even when the input fit.
    install(lambda messages, info: ModelResponse(parts=[TextPart("x" * 20000)]))
    bounded = SourceSift(
        settings.model_copy(update={"limits": Limits(max_session_bytes=12000)})
    ).session()
    with pytest.raises(InputError, match="context limit"):
        await bounded.run("small")
    assert not bounded.turns


@pytest.mark.asyncio
async def test_streamed_drafts_repaired_and_tool_progress(settings, install):
    calls = 0

    async def stream(messages, info):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {
                0: DeltaToolCall(
                    name="research",
                    json_args=json.dumps(
                        {
                            "source_ids": [],
                            "direct_urls": [],
                            "only_sources": ["Unknown publication"],
                        }
                    ),
                    tool_call_id="call-1",
                )
            }
        elif calls == 2:
            yield "Unsupported [S999]"
        else:
            yield "No evidence "
            yield "available."

    install(stream=stream)
    events = []
    session = SourceSift(settings).session()
    result = await session.run("Check unknown publication", on_event=events.append)
    assert any(e.kind == "draft" and "S999" in e.text for e in events)
    assert sum(e.kind == "reset" for e in events) >= 3
    steps = [e.step for e in events if e.kind == "step" and e.step is not None]
    assert [s.state for s in steps] == ["running", "failed"]
    assert steps[0].title == "Looking for sources" and steps[0].tool == "research"
    assert steps[1].summary == "Nothing new" and steps[1].id == steps[0].id
    assert any(
        line.startswith("Limited to: Unknown publication") for line in steps[1].lines
    )
    assert result.steps == (steps[1],)
    assert any(e.kind == "step" and e.text == "Thinking…" for e in events)
    assert "could not retrieve" in result.answer
    assert "S999" not in session.turns[0][1].answer


@pytest.mark.asyncio
async def test_excerpts_open_each_evidence_item_for_a_preview(settings):
    from datetime import UTC, datetime

    from sourcesift.models import Evidence

    session = SourceSift(settings).session()

    def item(key, kind, text):
        return Evidence(
            id=key,
            title="T",
            url=f"https://example.com/{key}",
            requested_url="https://example.com/",
            retrieved_from="https://example.com/",
            publisher="example.com",
            retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
            kind=kind,
            text=text,
        )

    session._state.evidence = {
        "a": item(
            "S1", "paper", "Review (2025).\nAuthors: A.\nAbstract: Bees  live\nlong."
        ),
        "b": item("S2", "article", "word " * 200),
        "c": item("S3", "paper", "Journal article (2024).\nNo abstract indexed."),
    }
    excerpts = session.excerpts(limit=40)
    assert excerpts["S1"] == "Bees live long."
    assert excerpts["S2"].endswith("…") and len(excerpts["S2"]) <= 41
    assert excerpts["S3"].startswith("Journal article (2024).")
