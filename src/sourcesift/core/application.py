"""Shared async application with a synchronous convenience method."""

import asyncio
from pathlib import Path

from pydantic import ValidationError

from sourcesift.agents.runtime import check_prompt, run_agent, validate_model_access
from sourcesift.core.config import Settings, load_settings
from sourcesift.core.session import Session
from sourcesift.core.store import ConversationInfo, SessionStore
from sourcesift.errors import ConfigurationError, InputError
from sourcesift.models import Request, Result
from sourcesift.news import News, NewsDesk
from sourcesift.newsstore import NewsStore
from sourcesift.sources import BUILTIN_CATALOG, Source, SourceRegistry


class SourceSift:
    """Run independent requests through the shared application.

    Args:
        settings: Explicit resolved settings; bypasses file/environment loading.
        config_path: Optional TOML path when settings are not supplied.
        model: Explicit OpenRouter model ID overriding config/environment values.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        config_path: str | Path | None = None,
        model: str | None = None,
    ) -> None:
        if settings is not None and (config_path is not None or model is not None):
            raise ConfigurationError(
                "Pass resolved settings or config/model overrides, not both."
            )
        self.settings = (
            settings
            if settings is not None
            else load_settings(
                config_path,
                overrides={"agent": {"model": model}} if model is not None else None,
            )
        )

        self._desk: NewsDesk | None = None
        self._store: NewsStore | None = None
        if any("query" in s.capabilities for s in self.settings.sources.custom):
            raise ConfigurationError("A configured source must offer a feed.")
        catalog = SourceRegistry((*BUILTIN_CATALOG, *self.settings.sources.custom))
        disabled = set(self.settings.sources.disabled)
        if disabled - {source.id for source in catalog.list()}:
            raise ConfigurationError("Disabled source IDs must exist in the catalog.")
        self.registry = SourceRegistry(
            source for source in catalog.list() if source.id not in disabled
        )

    def register_source(self, source: Source) -> None:
        """Add a definition for future runs; duplicate identities are rejected.

        Call before starting requests. Each run snapshots the immutable registry.
        """
        if "query" in source.capabilities:
            raise ConfigurationError("A registered source must offer a feed.")
        self.registry = SourceRegistry((*self.registry.list(), source))

    def session(
        self,
        *,
        save: bool | None = None,
        resume: bool | str = False,
    ) -> Session:
        """Create an independent conversation.

        It stays in memory unless ``save`` is true or ``[sessions].save`` is set.
        ``resume=True`` continues the most recently saved conversation, and
        ``resume="<id>"`` the one with that ID from ``conversations()``.
        """
        return Session(
            self.settings,
            self.registry,
            save=self.settings.sessions.save if save is None else save,
            resume=resume,
            news=self._news_for_agent,
            kept=self._store,
        )

    def keep_news(self, path: str | Path | None) -> None:
        """Keep news reports in a store: a file at ``path``, or memory if None.

        With a store the feeds are read only on a refresh, and reports stay
        listed after their feeds have dropped them.
        """
        self._store = NewsStore(path)
        self._desk = None

    @property
    def desk(self) -> NewsDesk:
        """The news desk for the current catalog."""
        if self._desk is None or self._desk.registry is not self.registry:
            self._desk = NewsDesk(self.settings, self.registry, self._store)
        return self._desk

    async def news(self, *, refresh: bool = False, days: int | None = None) -> News:
        """Science, health, and technology stories of a period, grouped across outlets.

        Reads the ``science_feeds`` of every enabled source; no model is called.
        Without a news store the list is kept for ``[limits].feed_cache_seconds``
        unless ``refresh``; with one, feeds are read only on ``refresh``.
        """
        return await self.desk.news(refresh=refresh, days=days)

    async def _news_for_agent(self) -> News:
        # A question about the news needs a list even before the first refresh.
        return await self.desk.news(fill=True)

    def conversations(self) -> list[ConversationInfo]:
        """Saved conversations, most recently updated first."""
        return SessionStore(self.settings.sessions.directory).list()

    def delete_conversation(self, conversation_id: str) -> None:
        """Delete a saved conversation and the artifacts saved with it."""
        SessionStore(self.settings.sessions.directory).delete(conversation_id)

    async def run(
        self,
        request: str | Request,
        *,
        artifacts: bool = False,
    ) -> Result:
        """Run one request; no previous run's conversation is retained.

        Use Request for plain output. ``artifacts`` lets the model write documents, returned in
        ``Result.artifacts``; nothing is written to disk.
        """
        try:
            parsed = Request(prompt=request) if isinstance(request, str) else request
        except ValidationError:
            raise InputError("Provide a nonempty prompt.") from None
        validate_model_access(self.settings)
        check_prompt(parsed.prompt, self.settings)
        return await run_agent(
            parsed,
            self.settings,
            self.registry,
            artifacts=artifacts,
            news=self._news_for_agent,
            kept=self._store,
        )

    def run_sync(
        self,
        request: str | Request,
        *,
        artifacts: bool = False,
    ) -> Result:
        """Run from an ordinary script; use await run() inside an active event loop."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise InputError(
                "run_sync() cannot run inside an event loop; use await app.run(...)."
            )
        return asyncio.run(self.run(request, artifacts=artifacts))
