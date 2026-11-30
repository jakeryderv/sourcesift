"""The ``ssift`` command: start the local web app."""

import os
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, CycloptsError, Parameter

from sourcesift import (
    ConfigurationError,
    InputError,
    SourceSift,
    SourceSiftError,
    load_settings,
)

app = App(
    name="ssift",
    help="Read science news and set it beside the research literature.",
    version=lambda: version("sourcesift"),
    exit_on_error=False,
    print_error=False,
    result_action="return_value",
)


def main() -> None:
    """Run the CLI with documented exit codes and stderr diagnostics."""
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    try:
        app(sys.argv[1:])
    except CycloptsError as exc:
        print(f"ssift: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except (ConfigurationError, InputError) as exc:
        print(f"ssift: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    except SourceSiftError as exc:
        print(f"ssift: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("ssift: interrupted", file=sys.stderr)
        raise SystemExit(130) from None


@app.default
@app.command
def web(
    *,
    config: Path | None = None,
    model: str | None = None,
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"]
    | None = None,
    save: bool = True,
    continue_: Annotated[bool, Parameter(name=("--continue", "-c"))] = False,
    port: int = 0,
    browser: bool = True,
) -> None:
    """Open the science news and research chat as a local web page.

    ``ssift`` and ``ssift web`` are the same command.

    The server listens on this computer only and stops with Ctrl+C. Conversations
    and their artifacts are saved in the sessions directory unless --no-save is given.

    Parameters:
        save: Save each conversation after each completed turn; --no-save keeps
            them in memory only.
        continue_: Open the most recently saved conversation first.
        config: TOML file; overrides SOURCESIFT_CONFIG and the user default.
        model: OpenRouter provider/model ID.
        reasoning_effort: Optional reasoning effort supported by the selected model.
        port: Port to listen on; by default a free one is chosen.
        browser: Open the page in the default browser.
    """
    import secrets
    import socket
    import webbrowser

    import uvicorn

    from sourcesift.core.store import default_sessions_path
    from sourcesift.web.server import create_app

    overrides = {}
    if model is not None:
        overrides["model"] = model
    if reasoning_effort is not None:
        overrides["reasoning_effort"] = reasoning_effort
    settings = load_settings(config, overrides={"agent": overrides})
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(("127.0.0.1", port))
    except OSError:
        listener.close()
        raise InputError(f"Port {port} is not available; choose another.") from None
    port = listener.getsockname()[1]
    token = secrets.token_urlsafe(24)
    core = SourceSift(settings)
    # News reports are kept beside the conversations, or in memory with --no-save.
    core.keep_news(
        (settings.sessions.directory or default_sessions_path()).parent / "news.db"
        if save
        else None
    )
    application = create_app(
        core,
        token=token,
        hosts=(f"127.0.0.1:{port}", f"localhost:{port}"),
        save=save,
        resume=continue_,
    )
    url = f"http://127.0.0.1:{port}/#{token}"
    # The link is the key to this launch: anyone who has it can use the session.
    print(f"SourceSift is running at {url}\nPress Ctrl+C to stop.", flush=True)
    if browser:
        webbrowser.open(url)
    uvicorn.Server(uvicorn.Config(application, log_level="warning")).run(
        sockets=[listener]
    )
