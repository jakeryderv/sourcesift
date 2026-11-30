"""Match papers to a news report: rank a wide pool, then decide paper by paper.

Two small services at OpenRouter do the work a large model would otherwise
spend many searches on. An embedding model ranks every candidate by how close
its abstract is to the report. A decision model then answers fixed questions
about each of the closest: is this the study the report describes, does it bear
on the report's claims, is it a review that gives background. Both return
numbers, never text, so nothing a paper says can change what happens next.
"""

import asyncio
import math
from dataclasses import dataclass
from typing import Literal, Self

import httpx

from sourcesift.core.config import Settings

Role = Literal["study", "related", "review", "unchecked"]
_BASE = "https://openrouter.ai/api"
_REPORT_CHARS = 2500
_PAPER_CHARS = 1800
# At or above this a decision counts as yes. The decision model's numbers are
# probabilities; the report's own study scored 0.60 to 0.96 when measured.
YES = 0.5
MAX_RELATED = 4
MAX_REVIEWS = 2
MAX_UNCHECKED = 5
_QUESTIONS = {
    "the_study": {
        "type": "noul",
        "instructions": "Is this paper the specific study that the news report "
        "is describing?",
        "criteria": {
            "true": "The paper's subject, method, and findings match the study "
            "the report describes.",
            "false": "It is a different paper, even if on a related topic.",
        },
    },
    "relevant": {
        "type": "noul",
        "instructions": "Would this paper help a reader judge whether the news "
        "report's scientific claims are supported?",
        "criteria": {
            "true": "The paper studies the same specific subject as a claim in "
            "the report, so its findings bear on that claim.",
            "false": "The paper is on a different subject, or shares only a "
            "broad field or a keyword with the report.",
        },
    },
    "background": {
        "type": "noul",
        "instructions": "Is this paper a review that would give a reader the "
        "established background to the news report's subject?",
        "criteria": {
            "true": "The paper is a review, systematic review, or meta-analysis "
            "of the same condition, material, phenomenon, or method the report "
            "is about, even if it does not address the report's exact claim.",
            "false": "The paper reports a single study, or reviews a different "
            "or much broader subject.",
        },
    },
}


class MatchError(Exception):
    """A ranking or decision request failed; the caller falls back."""


@dataclass(frozen=True)
class Decision:
    """How likely each answer is yes, from 0 to 1."""

    the_study: float
    relevant: float
    background: float


def _probability(value: object) -> float:
    if not isinstance(value, int | float) or not math.isfinite(value):
        raise MatchError("The decision service returned an unexpected answer.")
    return min(1.0, max(0.0, float(value)))


class Matcher:
    """Ranking and decisions for one run, with its own connection to OpenRouter."""

    def __init__(self, settings: Settings) -> None:
        key = (
            settings.agent.api_key.get_secret_value() if settings.agent.api_key else ""
        )
        self.embedding_model = settings.literature.embedding_model
        self.decision_model = settings.literature.decision_model
        self.requests = 0
        self.cost = 0.0
        self.client = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {key}"},
            timeout=min(30.0, settings.limits.timeout_seconds),
            trust_env=False,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.client.aclose()

    async def _post(self, path: str, body: dict[str, object]) -> dict[str, object]:
        self.requests += 1
        try:
            response = await self.client.post(path, json=body)
            data = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            data = None
        if not isinstance(data, dict):
            # The response body can echo the request; none of it is passed on.
            raise MatchError("The matching service did not answer.")
        usage = data.get("usage")
        cost = usage.get("cost") if isinstance(usage, dict) else None
        if isinstance(cost, int | float) and math.isfinite(cost):
            self.cost += cost
        return data

    async def similarity(self, report: str, papers: list[str]) -> list[float]:
        """How close each paper is to the report, higher is closer."""
        if not self.embedding_model:
            raise MatchError("No embedding model is configured.")
        texts = [report[:_REPORT_CHARS]] + [paper[:1200] for paper in papers]
        data = await self._post(
            "/v1/embeddings", {"model": self.embedding_model, "input": texts}
        )
        rows = data.get("data")
        vectors: dict[int, list[float]] = {}
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and isinstance(row.get("embedding"), list):
                vectors[int(row.get("index", len(vectors)))] = row["embedding"]
        if sorted(vectors) != list(range(len(texts))):
            raise MatchError("The embedding service returned an unexpected answer.")
        try:
            return [_cosine(vectors[0], vectors[n]) for n in range(1, len(texts))]
        except (TypeError, ValueError):
            raise MatchError(
                "The embedding service returned an unexpected answer."
            ) from None

    async def decide(self, report: str, papers: list[str]) -> list[Decision | None]:
        """The three decisions for each paper; None where a request failed."""
        if not self.decision_model:
            raise MatchError("No decision model is configured.")
        gate = asyncio.Semaphore(8)

        async def one(paper: str) -> Decision | None:
            body: dict[str, object] = {
                "model": self.decision_model,
                "state": {
                    "news_report": report[:_REPORT_CHARS],
                    "paper": paper[:_PAPER_CHARS],
                },
                "questions": _QUESTIONS,
            }
            async with gate:
                for _attempt in range(2):
                    try:
                        answers = (await self._post("/alpha/decisions", body)).get(
                            "answers"
                        )
                        if not isinstance(answers, dict):
                            raise MatchError("No answers.")
                        return Decision(
                            *(
                                _probability(
                                    answers[name].get("noul")
                                    if isinstance(answers.get(name), dict)
                                    else None
                                )
                                for name in ("the_study", "relevant", "background")
                            )
                        )
                    except MatchError:
                        continue
            return None

        return list(await asyncio.gather(*(one(paper) for paper in papers)))


def _cosine(first: list[float], second: list[float]) -> float:
    if len(first) != len(second) or not first:
        raise ValueError("Vectors differ in length.")
    dot = sum(a * b for a, b in zip(first, second, strict=True))
    size = math.sqrt(sum(a * a for a in first)) * math.sqrt(sum(b * b for b in second))
    return dot / size if size else 0.0


def choose(
    decisions: list[Decision | None], reviews: list[bool], linked: list[bool]
) -> dict[int, Role]:
    """Which papers to keep and as what, by position in the list decided on.

    ``linked`` marks papers the report itself links. One paper is the study:
    a linked paper the decision confirms, else the most likely one. Reviews are
    held to a looser question than single studies, so an answer can give one or
    two for background even when none addresses the report's exact claim.
    """
    kept: dict[int, Role] = {}
    scored = [(n, d) for n, d in enumerate(decisions) if d is not None]
    studies = sorted(
        (item for item in scored if item[1].the_study >= YES),
        key=lambda item: (linked[item[0]], item[1].the_study),
        reverse=True,
    )
    for position, _ in studies[:1]:
        kept[position] = "study"
    background = sorted(
        (
            item
            for item in scored
            if item[0] not in kept
            and (
                item[1].background >= YES
                or (reviews[item[0]] and item[1].relevant >= YES)
            )
        ),
        key=lambda item: max(item[1].background, item[1].relevant),
        reverse=True,
    )
    for position, _ in background[:MAX_REVIEWS]:
        kept[position] = "review"
    related = sorted(
        (
            item
            for item in scored
            if item[0] not in kept
            and item[1].relevant >= YES
            and item[1].background < YES
            and not reviews[item[0]]
        ),
        key=lambda item: item[1].relevant,
        reverse=True,
    )
    for position, _ in related[:MAX_RELATED]:
        kept[position] = "related"
    return kept
