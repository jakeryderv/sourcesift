"""The local web server: access rules, streamed turns, sources, and artifacts."""

import io
import json
import sys
import zipfile
from contextlib import asynccontextmanager

import pytest
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from starlette.testclient import TestClient

from sourcesift import AgentSettings, ArtifactsSettings, Settings, SourceSift, cli
from sourcesift import export as export_module
from sourcesift.agents import runtime
from sourcesift.core.config import SessionsSettings
from sourcesift.errors import InputError
from sourcesift.export import export_artifact, export_formats
from sourcesift.retrieval.http import Fetcher, Page
from sourcesift.web.server import create_app, render_markdown

TOKEN = "launch-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PAPERS = {
    "resultList": {
        "result": [
            {
                "id": str(number),
                "source": "MED",
                "doi": f"10.1/{number}",
                "title": title,
                "journalInfo": {"journal": {"title": "A Journal"}},
                "pubYear": "2026",
                "abstractText": "An abstract.",
            }
            for number, title in ((1, "First"), (2, "Second"))
        ]
    }
}
NO_PREPRINTS = b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'


@pytest.fixture
def served(monkeypatch, tmp_path):
    """A client for one launch, a scripted model, and a counter of data requests."""
    fetched = []

    async def respond(messages, info):
        calls = sum(isinstance(m, ModelResponse) for m in messages)
        if calls == 0:
            args = json.dumps({"query": "front page"})
            yield {
                0: DeltaToolCall(
                    name="search_papers", json_args=args, tool_call_id="c1"
                )
            }
        else:
            yield "**First** leads. [S1]\n\n"
            yield "<script>x</script> ![i](http://t/p.png)"

    @asynccontextmanager
    async def model(settings):
        yield FunctionModel(stream_function=respond)

    async def get(self, url, **options):
        fetched.append(url)
        self.requests += 1
        if "arxiv.org" in url:
            return Page(url, url, NO_PREPRINTS, "application/atom+xml")
        return Page(url, url, json.dumps(PAPERS).encode(), "application/json")

    monkeypatch.setattr(runtime, "_openrouter_model", model)
    monkeypatch.setattr(Fetcher, "get", get)
    core = SourceSift(
        Settings(
            agent=AgentSettings(model="example/test", api_key="test-key"),
            artifacts=ArtifactsSettings(directory=str(tmp_path / "artifacts")),
            sessions=SessionsSettings(directory=str(tmp_path / "sessions")),
        )
    )

    def launch(**options):
        app = create_app(core, token=TOKEN, hosts=("testserver",), **options)
        return TestClient(app)

    with launch() as client:
        client.launch, client.root = launch, tmp_path
        yield client, fetched


def ask(client, session, prompt="front page"):
    path = f"/api/sessions/{session['id']}/turns"
    return events(client.post(path, json={"prompt": prompt}, headers=AUTH))


def events(response):
    return [json.loads(line) for line in response.text.splitlines() if line]


def test_only_this_launchs_page_can_use_the_api(served):
    client, _ = served
    page = client.get("/")
    assert page.status_code == 200 and "<title>SourceSift</title>" in page.text
    assert 'id="news"' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"
    for path in ("/app.js", "/dom.js", "/app.css"):
        assert client.get(path).status_code == 200
    # Another site's name resolving to this machine is refused, even for the page.
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/api/sessions", json={}).status_code == 403
    wrong = {"Authorization": "Bearer nope"}
    assert client.post("/api/sessions", json={}, headers=wrong).status_code == 403
    cross = AUTH | {"Origin": "https://evil.example"}
    assert client.post("/api/sessions", json={}, headers=cross).status_code == 403
    same = AUTH | {"Origin": "http://testserver"}
    assert client.post("/api/sessions", json={}, headers=same).status_code == 200
    big = client.post("/api/sessions", content=b"x" * 1_100_000, headers=AUTH)
    assert big.status_code == 403
    assert client.post("/api/sessions", content=b"[1]", headers=AUTH).status_code == 400
    assert client.get("/api/sessions/unknown", headers=AUTH).status_code == 400


def test_turn_streams_progress_then_a_result(served):
    client, fetched = served
    session = client.post("/api/sessions", json={}, headers=AUTH).json()
    assert session["model"] == "example/test" and session["turns"] == []
    assert len(session["sources"]) == 22
    assert {"id", "name", "kind", "description", "enabled"} <= set(
        session["sources"][0]
    )
    base = f"/api/sessions/{session['id']}"

    assert client.post(f"{base}/artifacts", json={}, headers=AUTH).status_code == 400
    assert (
        client.post(f"{base}/turns", json={"prompt": 3}, headers=AUTH).status_code
        == 400
    )
    stream = events(
        client.post(f"{base}/turns", json={"prompt": "front page"}, headers=AUTH)
    )
    kinds = [event["event"] for event in stream]
    assert kinds[0] == "status" and kinds[-1] == "result" and "draft" in kinds
    # Each tool call is reported when it starts and when it finishes.
    steps = [event["step"] for event in stream if event["event"] == "step"]
    assert [(s["tool"], s["state"]) for s in steps] == [
        ("search_papers", "running"),
        ("search_papers", "done"),
    ]
    assert steps[0]["title"] == "Searching research papers"
    assert steps[0]["lines"] == ["query: front page"]
    assert steps[1]["summary"] == "2 new items" and "[S1] First" in steps[1]["lines"]
    # Drafts arrive already rendered, growing as the model writes.
    drafts = [event["html"] for event in stream if event["event"] == "draft"]
    assert "<strong>First</strong>" in drafts[0] and len(drafts[-1]) > len(drafts[0])
    turn = stream[-1]["turn"]
    assert turn["prompt"] == "front page"
    assert turn["result"]["references"][0]["kind"] == "paper"
    # A cited paper's preview opens with its abstract, as plain text.
    assert turn["excerpts"] == {"S1": "An abstract."}
    assert turn["result"]["selected_sources"] == ["literature"]
    # Markdown is rendered; raw HTML is escaped and no image is drawn.
    html = turn["answer_html"]
    assert "<strong>First</strong>" in html and "<script>" not in html
    assert "&lt;script&gt;" in html and "<img" not in html
    assert (
        "http://t/p.png" not in html and '<span class="missing-figure">i</span>' in html
    )
    # One request to each index.
    assert len(fetched) == 2

    # The conversation survives a page reload, and an answer can be kept.
    again = client.get(base, headers=AUTH).json()
    assert again["id"] == session["id"] and len(again["turns"]) == 1
    assert [s["state"] for s in turn["result"]["steps"]] == ["done"]
    assert (
        client.post(f"{base}/artifacts", json={"turn": 5}, headers=AUTH).status_code
        == 400
    )
    kept = client.post(f"{base}/artifacts", json={"turn": 0}, headers=AUTH).json()
    assert kept["id"] == "A1"
    (artifact,) = kept["artifacts"]
    assert artifact["title"] == "front page" and "<strong>First" in artifact["html"]
    assert artifact["earlier"] == []
    assert client.get(base, headers=AUTH).json()["artifacts"] == kept["artifacts"]
    large = client.post(f"{base}/turns", content=b"x" * 1_100_000, headers=AUTH)
    assert large.status_code == 403


def test_sources_can_be_limited_for_one_conversation(served):
    client, _ = served
    session = client.post("/api/sessions", json={}, headers=AUTH).json()
    base = f"/api/sessions/{session['id']}/sources"
    changed = client.put(base, json={"enabled": ["npr"]}, headers=AUTH).json()
    assert [s["id"] for s in changed["sources"] if s["enabled"]] == ["npr"]
    assert client.get(base, headers=AUTH).json() == changed
    assert (
        client.put(base, json={"enabled": ["missing"]}, headers=AUTH).status_code == 400
    )
    assert client.put(base, json={"enabled": "npr"}, headers=AUTH).status_code == 400
    # With the paper search switched off, the model's search finds nothing.
    stream = events(
        client.post(
            f"/api/sessions/{session['id']}/turns", json={"prompt": "hn"}, headers=AUTH
        )
    )
    # The scripted answer cites a paper that was never found, so it is refused.
    assert stream[-1]["event"] == "error"
    other = client.post("/api/sessions", json={}, headers=AUTH).json()
    assert all(source["enabled"] for source in other["sources"])


def test_the_page_loads_nothing_from_other_hosts(served):
    client, _ = served
    policy = client.get("/").headers["content-security-policy"]
    assert "script-src 'self';" in policy and "connect-src 'self';" in policy
    assert "img-src 'self' data: blob:;" in policy and "https://" not in policy
    assert client.get("/api/radar", headers=AUTH).status_code == 404
    assert client.get("/vendor/plotly.min.js").status_code == 404


def test_markdown_tables_render_and_links_keep_safe_schemes():
    html = render_markdown(
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n[x](javascript:alert(1)) [y](https://e.com)"
    )
    assert "<table>" in html and 'href="https://e.com"' in html
    assert "javascript:" not in html.replace("[x](javascript:alert(1))", "")


def test_web_command_reports_a_busy_port(monkeypatch, capsys):
    import socket

    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        with pytest.raises(SystemExit) as stopped:
            port = str(taken.getsockname()[1])
            monkeypatch.setattr(
                sys, "argv", ["ssift", "web", "--port", port, "--no-browser"]
            )
            cli.main()
    assert stopped.value.code != 0
    assert "is not available" in capsys.readouterr().err


def test_an_artifact_downloads_as_its_file_or_a_zip_with_what_it_needs(served):
    client, _ = served
    session = client.post("/api/sessions", json={}, headers=AUTH).json()
    ask(client, session)
    base = f"/api/sessions/{session['id']}/artifacts"
    client.post(base, json={"turn": 0}, headers=AUTH)
    source = client.get(f"{base}/A1/download?format=qmd", headers=AUTH)
    assert 'filename="A1-front-page.qmd"' in source.headers["content-disposition"]
    assert "**First** leads. [@S1]" in source.text
    assert "![" not in source.text
    packed = client.get(f"{base}/A1/download", headers=AUTH)
    assert 'filename="A1-front-page.zip"' in packed.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(packed.content)) as bundle:
        assert set(bundle.namelist()) == {
            "A1-front-page.qmd",
            "references.json",
            "references.csl",
        }
    for path in (f"{base}/A9/download", f"{base}/A1/download?format=exe"):
        assert client.get(path, headers=AUTH).status_code == 400
    assert client.get(f"{base}/A1/download").status_code == 403


def test_saved_conversations_are_listed_reopened_renamed_and_deleted(served):
    first, _ = served
    assert first.get("/api/info", headers=AUTH).json()["saving"] is False
    assert first.get("/api/conversations", headers=AUTH).json()["conversations"] == []
    with first.launch(save=True) as client:
        assert client.get("/api/info", headers=AUTH).json()["saving"] is True
        session = client.post("/api/sessions", json={}, headers=AUTH).json()
        assert session["saved"] is False
        result = ask(client, session)[-1]
        assert result["saved"] is True and result["title"] == "front page"
        base = f"/api/sessions/{session['id']}"
        client.post(f"{base}/artifacts", json={"turn": 0}, headers=AUTH)
        (listed,) = client.get("/api/conversations", headers=AUTH).json()[
            "conversations"
        ]
        assert listed["id"] == session["id"] and listed["artifacts"] == 1
        folder = first.root / "sessions" / session["id"]
        assert (folder / "artifacts" / "A1-front-page.qmd").is_file()

    # A later launch reads it from disk: by ID, or as the latest with --continue.
    with first.launch(save=True, resume=True) as client:
        body = {"conversation": session["id"]}
        opened = client.post("/api/sessions", json=body, headers=AUTH).json()
        assert opened["id"] == session["id"] and len(opened["turns"]) == 1
        assert opened["artifacts"][0]["id"] == "A1"
        renamed = client.patch(base, json={"title": " Hacker  News "}, headers=AUTH)
        assert renamed.json()["title"] == "Hacker News"
        assert client.patch(base, json={"title": 3}, headers=AUTH).status_code == 400
        listed = client.get("/api/conversations", headers=AUTH).json()["conversations"]
        assert listed[0]["title"] == "Hacker News"
        fresh = client.post("/api/sessions", json={}, headers=AUTH).json()
        assert fresh["id"] != session["id"] and fresh["turns"] == []
        assert client.delete(base, headers=AUTH).json() == {"deleted": session["id"]}
        assert not folder.exists()
        assert client.get(base, headers=AUTH).status_code == 400
        missing = {"conversation": "../../etc"}
        assert (
            client.post("/api/sessions", json=missing, headers=AUTH).status_code == 400
        )
        # An unsaved conversation can be dropped too.
        gone = client.delete(f"/api/sessions/{fresh['id']}", headers=AUTH)
        assert gone.status_code == 200

    with first.launch(save=True, resume=True) as client:
        ask(client, client.post("/api/sessions", json={}, headers=AUTH).json())
    with first.launch(save=True, resume=True) as client:
        latest = client.post("/api/sessions", json={"resume": True}, headers=AUTH)
        assert len(latest.json()["turns"]) == 1


def test_export_needs_quarto_and_reports_its_failures(served, monkeypatch, tmp_path):
    client, _ = served
    monkeypatch.setattr(export_module, "quarto_path", lambda: None)
    assert export_formats() == ()
    assert client.get("/api/info", headers=AUTH).json()["export_formats"] == []
    session = client.post("/api/sessions", json={}, headers=AUTH).json()
    ask(client, session)
    base = f"/api/sessions/{session['id']}/artifacts"
    client.post(base, json={"turn": 0}, headers=AUTH)
    refused = client.get(f"{base}/A1/download?format=pdf", headers=AUTH)
    assert refused.status_code == 400 and "Quarto" in refused.json()["error"]

    # A stand-in program: it writes the file it is asked for, or fails.
    program = tmp_path / "quarto"
    program.write_text(
        "#!/bin/sh\n"
        'if [ "$4" = docx ]; then echo "bad input" >&2; exit 1; fi\n'
        'echo rendered > "$6"\n'
    )
    program.chmod(0o755)
    monkeypatch.setattr(export_module, "quarto_path", lambda: str(program))
    formats = client.get("/api/info", headers=AUTH).json()["export_formats"]
    assert {"id": "pdf", "label": "PDF"} in formats and len(formats) == 4
    made = client.get(f"{base}/A1/download?format=slides", headers=AUTH)
    assert 'filename="A1-front-page-slides.html"' in made.headers["content-disposition"]
    assert made.text == "rendered\n"
    failed = client.get(f"{base}/A1/download?format=docx", headers=AUTH)
    assert failed.status_code == 400 and "bad input" in failed.json()["error"]

    source = tmp_path / "A1.qmd"
    source.write_text("text")
    assert export_artifact(source, "pdf").name == "A1.pdf"
    for path, kind in ((source, "exe"), (tmp_path / "none.qmd", "pdf")):
        with pytest.raises(InputError):
            export_artifact(path, kind)
    monkeypatch.setattr(export_module, "quarto_path", lambda: str(tmp_path / "gone"))
    with pytest.raises(InputError, match="could not be started"):
        export_artifact(source, "pdf")


def test_the_model_and_effort_can_be_chosen_for_a_conversation(served, monkeypatch):
    import httpx

    from sourcesift.web import catalog

    client, _ = served
    asked = []
    listed = {
        "data": [
            {
                "id": "b/talker",
                "name": "Talker",
                "supported_parameters": ["temperature"],
            },
            {
                "id": "z/thinker",
                "name": "Zed Thinker",
                "context_length": 200000,
                "pricing": {"prompt": "0.000002", "completion": "0.00001"},
                "supported_parameters": ["tools", "reasoning"],
            },
            {
                "id": "a/plain",
                "name": "A Plain",
                "pricing": {"prompt": "0", "completion": "x"},
                "supported_parameters": ["tools"],
            },
            {"name": "No id", "supported_parameters": ["tools"]},
        ]
    }

    class Client:
        def __init__(self, **options):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, headers=None):
            asked.append((url, bool(headers)))
            if url.endswith("/user") and len(asked) == 1:
                return httpx.Response(404, request=httpx.Request("GET", url))
            if listed is None:
                raise httpx.ConnectError("down")
            return httpx.Response(200, json=listed, request=httpx.Request("GET", url))

    monkeypatch.setattr(catalog.httpx, "AsyncClient", Client)
    models = client.get("/api/models", headers=AUTH).json()["models"]
    # Only models that can call tools, by name; the account's list first.
    assert models == [
        {
            "id": "a/plain",
            "name": "A Plain",
            "context": None,
            "input": 0.0,
            "output": None,
            "effort": False,
        },
        {
            "id": "z/thinker",
            "name": "Zed Thinker",
            "context": 200000,
            "input": 2.0,
            "output": 10.0,
            "effort": True,
        },
    ]
    assert [url.rsplit("/", 1)[-1] for url, _ in asked] == ["user", "models"]
    client.get("/api/models", headers=AUTH)
    assert len(asked) == 2

    session = client.post("/api/sessions", json={}, headers=AUTH).json()
    assert (session["model"], session["reasoning_effort"]) == ("example/test", None)
    path = f"/api/sessions/{session['id']}/model"
    chosen = {"model": "z/thinker", "reasoning_effort": "high"}
    assert client.put(path, json=chosen, headers=AUTH).json() == chosen
    again = client.get(f"/api/sessions/{session['id']}", headers=AUTH).json()
    assert (again["model"], again["reasoning_effort"]) == ("z/thinker", "high")
    # A new conversation of this launch starts with the same choice.
    other = client.post("/api/sessions", json={}, headers=AUTH).json()
    assert (other["model"], other["reasoning_effort"]) == ("z/thinker", "high")
    for bad in (
        {"model": "no-slash", "reasoning_effort": None},
        {"model": "z/thinker", "reasoning_effort": "extreme"},
        {"model": 3},
        {"model": "z/thinker", "reasoning_effort": 2},
    ):
        assert client.put(path, json=bad, headers=AUTH).status_code == 400
    assert client.put(path, json=chosen).status_code == 403


def test_a_model_list_that_cannot_be_read_is_reported(served, monkeypatch):
    import httpx

    from sourcesift.web import catalog

    class Client:
        def __init__(self, **options):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, headers=None):
            raise httpx.ConnectError("down")

    monkeypatch.setattr(catalog.httpx, "AsyncClient", Client)
    client, _ = served
    failed = client.get("/api/models", headers=AUTH)
    assert failed.status_code == 400
    assert failed.json() == {
        "error": "The model list could not be read from OpenRouter."
    }
