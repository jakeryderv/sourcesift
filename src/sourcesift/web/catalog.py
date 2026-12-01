"""The OpenRouter models a conversation can use, for the page's model picker."""

import time
from typing import Any

import httpx

from sourcesift.core.config import Settings
from sourcesift.errors import ModelError

_URL = "https://openrouter.ai/api/v1/models"
# The list changes rarely; one request serves the page for this long.
_KEPT_SECONDS = 600.0


def _per_million(value: object) -> float | None:
    try:
        return round(float(str(value)) * 1_000_000, 4)
    except ValueError:
        return None


def describe(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The models that can call tools, with what the picker shows of each."""
    found = []
    for model in models:
        supported = model.get("supported_parameters") or []
        if not isinstance(model.get("id"), str) or "tools" not in supported:
            continue
        pricing = model.get("pricing") or {}
        found.append(
            {
                "id": model["id"],
                "name": str(model.get("name") or model["id"]),
                "context": model.get("context_length"),
                "input": _per_million(pricing.get("prompt")),
                "output": _per_million(pricing.get("completion")),
                "effort": "reasoning" in supported,
            }
        )
    return sorted(found, key=lambda item: item["name"].casefold())


class ModelCatalog:
    """Reads the list once and keeps it for a while."""

    def __init__(self) -> None:
        self._models: list[dict[str, Any]] = []
        self._read_at = 0.0

    async def models(self, settings: Settings) -> list[dict[str, Any]]:
        if self._models and time.monotonic() - self._read_at < _KEPT_SECONDS:
            return self._models
        key = settings.agent.api_key
        headers = {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                # With a key, the account's own list: models its privacy
                # settings rule out are left off.
                response = await client.get(
                    f"{_URL}/user" if key else _URL, headers=headers
                )
                if response.status_code in (401, 403, 404) and key:
                    response = await client.get(_URL)
                response.raise_for_status()
                data = response.json()["data"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise ModelError(
                "The model list could not be read from OpenRouter."
            ) from None
        self._models = describe(data)
        self._read_at = time.monotonic()
        return self._models
