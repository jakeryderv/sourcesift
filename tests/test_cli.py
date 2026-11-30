"""The ``ssift`` command: one command, clear failures, no tracebacks."""

import subprocess
import sys

import pytest

from sourcesift import cli


def run(*args):
    return subprocess.run(
        [sys.executable, "-m", "sourcesift", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_help_and_version():
    for args, expected in [(["--help"], "--no-browser"), (["--version"], "0.")]:
        result = run(*args)
        assert result.returncode == 0 and expected in result.stdout
        assert result.stderr == ""
    # The one-off request command was removed with the scripting interface.
    assert "ask" not in run("--help").stdout.split("Parameters")[0]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--unknown"], "ssift:"),
        (["ask", "What is in the news?"], "ssift:"),
        (["--config", "missing.toml", "--no-browser"], "does not exist"),
    ],
)
def test_invalid_invocations_exit_2_without_a_traceback(args, message, tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "sourcesift", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
        cwd=tmp_path,
    )
    assert result.returncode == 2 and result.stdout == ""
    assert message in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("command", [[], ["web"]])
def test_bare_command_and_web_start_the_same_server(
    monkeypatch, capsys, tmp_path, command
):
    import uvicorn

    from sourcesift import Settings

    started = []
    settings = Settings(sessions={"directory": tmp_path / "data" / "sessions"})
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    monkeypatch.setattr(
        uvicorn.Server, "run", lambda self, sockets: started.append(sockets)
    )
    monkeypatch.setattr(sys, "argv", ["ssift", *command, "--no-browser"])
    cli.main()
    assert len(started) == 1
    started[0][0].close()
    assert "SourceSift is running at http://127.0.0.1:" in capsys.readouterr().out
    # News reports are kept beside the conversations, and nowhere with --no-save.
    kept = tmp_path / "data" / "news.db"
    assert kept.is_file()
    kept.unlink()
    monkeypatch.setattr(sys, "argv", ["ssift", "--no-browser", "--no-save"])
    cli.main()
    started[1][0].close()
    assert not kept.exists()


def test_keyboard_interrupt_exits_130(monkeypatch, capsys):
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "load_settings", interrupt)
    monkeypatch.setattr(sys, "argv", ["ssift", "--no-browser"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 130
    assert "Traceback" not in capsys.readouterr().err
