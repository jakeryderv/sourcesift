"""Opt-in live evaluation: does a report get compared with the study it describes?

Each case is a news report and the identifiers (DOIs or arXiv numbers) of the
study it links. The agent gets the question the web app sends for a story and
the run records whether that study reached the evidence and the answer, and
what the run cost. Reading the answers is still a human's job.
"""

import argparse
import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from sourcesift import SourceSift, SourceSiftError, load_settings
from sourcesift.agents import runtime
from sourcesift.retrieval.research import Research


def _holds(text: str, study: list[str]) -> bool:
    lowered = text.casefold()
    return any(identifier.casefold() in lowered for identifier in study)


async def evaluate(case: dict, output: Path) -> dict:
    """Run one report through the real model and the real sources."""
    captured: list[Research] = []

    class CaptureResearch(Research):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            captured.append(self)

    settings = load_settings()
    prompt = (
        f"Read this report from {case['outlet']} and set its claims beside the "
        f"research literature.\n- {case['outlet']}: {case['url']}"
    )
    started = time.monotonic()
    record: dict = {
        "case": case,
        "started_at": datetime.now(UTC).isoformat(),
        "model": settings.agent.model,
        "reasoning_effort": settings.agent.reasoning_effort,
    }
    row: dict = {"id": case["id"], "group": case["group"]}
    try:
        with patch.object(runtime, "Research", CaptureResearch):
            result = await SourceSift(settings).run(prompt)
        evidence = [item for run in captured for item in run.evidence.values()]
        papers = [item for item in evidence if item.kind == "paper"]
        cited = [ref for ref in result.references if ref.kind == "paper"]
        searches = [
            step
            for step in result.steps
            if step.tool in {"search_papers", "find_research"}
        ]
        study = case["study"]
        row |= {
            "read": any(ref.kind == "article" for ref in result.references),
            # The report's text, as the model saw it, names the study's identifier.
            "id_in_text": bool(study)
            and any(
                _holds(item.text, study) for item in evidence if item.kind == "article"
            ),
            "retrieved": bool(study)
            and any(_holds(item.url, study) for item in papers),
            "cited": bool(study) and any(_holds(ref.url, study) for ref in cited),
            "papers_retrieved": len(papers),
            "papers_cited": len(cited),
            "searches": len(searches),
            "failed_steps": sum(step.state == "failed" for step in result.steps),
            "model_requests": result.usage.requests,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
        }
        record |= {
            "result": result.model_dump(mode="json"),
            "evidence": [item.model_dump(mode="json") for item in evidence],
        }
    except SourceSiftError as exc:
        row["error"] = record["error_type"] = type(exc).__name__
    row["seconds"] = round(time.monotonic() - started, 1)
    record["measures"] = row
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{case['id']}.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(row), flush=True)
    return row


def summarize(rows: list[dict]) -> str:
    lines = []
    for group in dict.fromkeys(row["group"] for row in rows):
        done = [r for r in rows if r["group"] == group and "error" not in r]
        if not done:
            continue
        count = len(done)
        tokens = sorted(r["input_tokens"] for r in done)
        lines.append(
            f"{group}: {count} runs; study retrieved {sum(r['retrieved'] for r in done)}, "
            f"cited {sum(r['cited'] for r in done)}; "
            f"papers cited per run {sum(r['papers_cited'] for r in done) / count:.1f}; "
            f"searches per run {sum(r['searches'] for r in done) / count:.1f}; "
            f"median input tokens {tokens[count // 2]}; "
            f"median seconds {sorted(r['seconds'] for r in done)[count // 2]}"
        )
    failed = [row["id"] for row in rows if "error" in row]
    if failed:
        lines.append(f"errors: {', '.join(failed)}")
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", default="evaluations/story-cases.json")
    parser.add_argument("--case", action="append", help="Run only this case ID.")
    parser.add_argument("--output", default="evaluation-results/story")
    args = parser.parse_args()
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    if args.case:
        cases = [case for case in cases if case["id"] in args.case]
    output = Path(args.output)
    rows = [await evaluate(case, output) for case in cases]
    (output / "summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    print(summarize(rows))


if __name__ == "__main__":
    asyncio.run(main())
