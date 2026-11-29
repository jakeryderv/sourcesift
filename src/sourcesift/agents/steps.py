"""Plain-language descriptions of what the agent did, for interfaces to show.

The same functions describe a tool call while it runs and afterwards from the
message history, so a live activity list and a finished result agree.
"""

import json
from collections.abc import Iterable
from typing import Any

from pydantic_ai.messages import ModelMessage, ToolCallPart, ToolReturnPart

from sourcesift.models import Step
from sourcesift.retrieval.urls import RetrievalError, hostname
from sourcesift.sources import SourceRegistry


def _short(value: object, limit: int = 160) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _names(registry: SourceRegistry, ids: Iterable[object]) -> list[str]:
    names = []
    for value in ids:
        source = registry.resolve(str(value))
        names.append(source.name if source else _short(value, 40))
    return names


def _listing(names: list[str], limit: int = 3) -> str:
    shown = ", ".join(names[:limit])
    return shown + (f" and {len(names) - limit} more" if len(names) > limit else "")


def call_arguments(part: ToolCallPart) -> dict[str, Any]:
    try:
        arguments = part.args_as_dict()
    except (ValueError, TypeError):
        return {}
    return arguments if isinstance(arguments, dict) else {}


def describe_call(
    tool: str, arguments: dict[str, Any], registry: SourceRegistry
) -> tuple[str, tuple[str, ...]]:
    """A short title and detail lines for a tool call that is starting."""
    lines: list[str] = []
    if tool == "research":
        sources = arguments.get("source_ids") or []
        links = arguments.get("direct_urls") or []
        names = _names(registry, sources if isinstance(sources, list) else [])
        count = len(links) if isinstance(links, list) else 0
        if names:
            title = f"Checking {_listing(names)}"
        elif count:
            title = f"Reading {count} link{'s' if count != 1 else ''}"
        else:
            title = "Looking for sources"
        lines += [f"Source: {name}" for name in names]
        lines += [f"Link: {_short(link)}" for link in (links if count else [])]
        only = arguments.get("only_sources")
        if isinstance(only, list) and only:
            lines.append("Limited to: " + ", ".join(_short(o, 60) for o in only))
        lines.append(f"Date window: {_short(arguments.get('window', 'recent'), 20)}")
    elif tool == "query_source":
        name = _listing(_names(registry, [arguments.get("source_id", "a source")]))
        title = f"Getting data from {name}"
        if arguments.get("source_id") == "literature":
            title = "Searching research papers"
        params = arguments.get("params")
        if isinstance(params, dict):
            lines += [f"{_short(k, 40)}: {_short(v, 80)}" for k, v in params.items()]
    elif tool == "science_news":
        title = "Scanning science news"
        if arguments.get("topic"):
            lines.append(f"Topic: {_short(arguments['topic'], 80)}")
    elif tool == "read_article":
        url = str(arguments.get("url", ""))
        try:
            title = f"Reading an article on {hostname(url).removeprefix('www.')}"
        except RetrievalError:
            title = "Reading an article"
        lines.append(_short(url))
    elif tool == "make_figure":
        kind = _short(arguments.get("kind", ""), 20).replace("_", " ")
        title = f"Drawing a {kind} chart".replace("  ", " ")
        for key in ("x", "y", "series", "table", "period", "since", "top"):
            if arguments.get(key):
                lines.append(f"{key}: {_short(arguments[key], 80)}")
    elif tool == "read_table":
        title = "Reading rows of a table"
        for key in ("table", "columns", "period", "combine", "since", "top"):
            if arguments.get(key) and (key != "combine" or arguments.get("period")):
                lines.append(f"{key}: {_short(arguments[key], 80)}")
    elif tool == "write_artifact":
        revising = bool(str(arguments.get("artifact_id", "")).strip())
        title = "Revising an artifact" if revising else "Writing an artifact"
        if arguments.get("title"):
            lines.append(_short(arguments["title"], 120))
    else:
        title = f"Running {_short(tool, 40)}"
    return title, tuple(lines)


def describe_result(
    tool: str, content: object, seen: set[str]
) -> tuple[str, str, tuple[str, ...]]:
    """State, a one-line summary, and detail lines for a finished tool call.

    ``seen`` holds evidence IDs and notes already reported in this run, because
    each tool reply repeats everything gathered so far.
    """
    if not isinstance(content, dict):
        return "failed", "No result", (_short(content),)
    if content.get("error"):
        return "failed", _short(content["error"]), ()
    if tool == "read_table":
        count = content.get("total_rows")
        return "done", f"{count} row{'' if count == 1 else 's'}", ()
    if tool in {"make_figure", "write_artifact"}:
        return "done", _short(content.get("title", "")), ()
    lines = []
    fresh = 0
    upgraded = 0
    evidence = content.get("evidence")
    for item in evidence if isinstance(evidence, list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("id"))
        line = f"[{item.get('id')}] {_short(item.get('title', ''), 120)}"
        # The same ID with the full text replaces an earlier feed summary.
        full = f"{key}:article"
        if key in seen:
            if item.get("kind") == "article" and full not in seen:
                seen.add(full)
                upgraded += 1
                lines.append(f"{line} (full article)")
            continue
        seen.add(key)
        if item.get("kind") == "article":
            seen.add(full)
        fresh += 1
        lines.append(line)
    notes = content.get("limitations")
    for note in notes if isinstance(notes, list) else []:
        if str(note) not in seen:
            seen.add(str(note))
            lines.append(f"Note: {_short(note, 240)}")
    if fresh:
        summary = f"{fresh} new item{'s' if fresh != 1 else ''}"
    elif upgraded:
        summary = (
            "Read the full article" if upgraded == 1 else f"Read {upgraded} articles"
        )
    else:
        summary = "Nothing new"
    return ("done" if fresh or upgraded else "failed"), summary, tuple(lines[:40])


def steps_from_messages(
    messages: Iterable[ModelMessage], registry: SourceRegistry
) -> tuple[Step, ...]:
    """The steps of one run, rebuilt from its messages."""
    steps: dict[str, Step] = {}
    seen: set[str] = set()
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                title, lines = describe_call(
                    part.tool_name, call_arguments(part), registry
                )
                steps[part.tool_call_id] = Step(
                    id=part.tool_call_id,
                    tool=part.tool_name,
                    state="running",
                    title=title,
                    lines=lines,
                )
            elif isinstance(part, ToolReturnPart) and part.tool_call_id in steps:
                step = steps[part.tool_call_id]
                content = part.content
                if isinstance(content, str):
                    try:
                        content = json.loads(content)
                    except ValueError:
                        pass
                state, summary, lines = describe_result(step.tool, content, seen)
                steps[step.id] = step.model_copy(
                    update={
                        "state": state,
                        "summary": summary,
                        "lines": (*step.lines, *lines),
                    }
                )
    return tuple(
        step if step.state != "running" else step.model_copy(update={"state": "failed"})
        for step in steps.values()
    )
