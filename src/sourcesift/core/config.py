"""Resolve TOML, supported environment settings, and explicit overrides."""

import os
import stat
import tomllib
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from platformdirs import user_config_path
from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, EnvSettingsSource, SettingsConfigDict

from sourcesift.errors import ConfigurationError
from sourcesift.models import Contract
from sourcesift.sources import Source


class AgentSettings(Contract):
    """OpenRouter model and credential. No model is selected implicitly."""

    model: str | None = None
    reasoning_effort: (
        Literal["none", "minimal", "low", "medium", "high", "xhigh"] | None
    ) = None
    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)

    @field_validator("model")
    @classmethod
    def model_identifier(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or "/" not in value or any(c.isspace() for c in value)
        ):
            raise ValueError("model must be an OpenRouter provider/model identifier")
        return value


class ArtifactsSettings(Contract):
    """Where artifacts are saved on request; the platform default if unset."""

    directory: Path | None = None


class SessionsSettings(Contract):
    """Opt-in conversation saving; the platform default directory if unset."""

    save: bool = False
    directory: Path | None = None


class LiteratureSettings(Contract):
    """How papers are matched to a news report.

    Both models are OpenRouter identifiers used with the same credential as the
    main model. Set one to an empty string to switch that stage off: without an
    embedding model the pool is not ranked, and without a decision model the
    closest papers are returned unchecked.
    """

    embedding_model: str = "openai/text-embedding-3-small"
    decision_model: str = "typesafe/jev-1.14"
    # Optional and free: OpenAlex allows more searches a day with a key.
    openalex_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)


class SourcesSettings(Contract):
    """Enabled catalog additions and freshness settings; selection stays semantic."""

    disabled: tuple[str, ...] = ()
    custom: tuple[Source, ...] = Field(default=(), max_length=32)
    timezone: str = "UTC"
    recent_days: int = Field(default=7, ge=1, le=90)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("timezone must be an IANA zone name") from None
        return value


class Limits(Contract):
    """Request and session limits. Byte limits count UTF-8 data, not model tokens."""

    max_input_bytes: int = Field(default=131072, ge=1, le=10485760)
    timeout_seconds: float = Field(default=240, gt=0, le=600, allow_inf_nan=False)
    max_output_tokens: int = Field(default=8192, ge=1, le=32768)
    max_model_requests: int = Field(default=10, ge=1, le=20)
    max_tool_calls: int = Field(default=14, ge=0, le=30)
    max_sources: int = Field(default=3, ge=1, le=16)
    max_items: int = Field(default=30, ge=1, le=100)
    max_items_per_source: int = Field(default=10, ge=1, le=30)
    max_artifact_chars: int = Field(default=40000, ge=1000, le=200000)
    max_articles: int = Field(default=6, ge=0, le=30)
    max_http_requests: int = Field(default=40, ge=1, le=100)
    http_timeout_seconds: float = Field(default=10, gt=0, le=60, allow_inf_nan=False)
    max_response_bytes: int = Field(default=2097152, ge=1024, le=10485760)
    max_item_chars: int = Field(default=10000, ge=100, le=50000)
    max_evidence_chars: int = Field(default=60000, ge=100, le=300000)
    feed_cache_seconds: float = Field(default=600, ge=0, le=86400, allow_inf_nan=False)
    max_session_turns: int = Field(default=20, ge=1, le=100)
    max_session_bytes: int = Field(default=524288, ge=1024, le=10485760)


class Settings(Contract):
    """Resolved application settings shared by the SDK and CLI."""

    agent: AgentSettings = Field(default_factory=AgentSettings)
    limits: Limits = Field(default_factory=Limits)
    artifacts: ArtifactsSettings = Field(default_factory=ArtifactsSettings)
    sessions: SessionsSettings = Field(default_factory=SessionsSettings)
    sources: SourcesSettings = Field(default_factory=SourcesSettings)
    literature: LiteratureSettings = Field(default_factory=LiteratureSettings)


class _Environment(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SOURCESIFT_", case_sensitive=True)
    MODEL: str | None = None
    REASONING_EFFORT: str | None = None
    api_key: SecretStr | None = Field(
        default=None, validation_alias="OPENROUTER_API_KEY"
    )
    openalex: SecretStr | None = Field(
        default=None, validation_alias="OPENALEX_API_KEY"
    )


def default_config_path() -> Path:
    """Return the platform's per-user SourceSift config.toml location."""
    return user_config_path("sourcesift", appauthor=False) / "config.toml"


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def load_settings(
    config_path: str | Path | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> Settings:
    """Load defaults < TOML < environment < explicit nested overrides.

    An absent default config is allowed. An explicitly selected config must exist.
    Supported environment variables are SOURCESIFT_CONFIG, SOURCESIFT_MODEL,
    SOURCESIFT_REASONING_EFFORT, OPENROUTER_API_KEY, and OPENALEX_API_KEY. No dotenv files or working-directory config are loaded.
    """
    selected = (
        config_path if config_path is not None else os.environ.get("SOURCESIFT_CONFIG")
    )
    try:
        path = (
            Path(selected).expanduser()
            if selected is not None
            else default_config_path()
        ).resolve()
    except (OSError, RuntimeError, ValueError):
        raise ConfigurationError("Cannot resolve the configuration path.") from None
    data: dict[str, Any] = {}
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise ConfigurationError("Configuration must be a regular TOML file.")
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ConfigurationError("Configuration exceeds the 64 KiB limit.")
        data = tomllib.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        if selected is not None:
            raise ConfigurationError(
                "Selected configuration file does not exist."
            ) from None
    except (OSError, UnicodeError, ValueError):
        raise ConfigurationError("Cannot read configuration as UTF-8 TOML.") from None
    # Credentials belong in the environment or SDK, never in TOML.
    literature = data.get("literature")
    if isinstance(literature, dict) and "openalex_api_key" in literature:
        raise ConfigurationError("Use OPENALEX_API_KEY for the OpenAlex key.")
    if isinstance(data.get("agent"), dict) and "api_key" in data["agent"]:
        raise ConfigurationError(
            "Use OPENROUTER_API_KEY or an SDK override for credentials."
        )
    for section in ("artifacts", "sessions"):
        table = data.get(section)
        if isinstance(table, dict) and isinstance(table.get("directory"), str):
            table["directory"] = str(
                path.parent / Path(table["directory"]).expanduser()
            )
    env = EnvSettingsSource(_Environment)()
    agent_env = {}
    if "MODEL" in env:
        agent_env["model"] = env["MODEL"]
    if "REASONING_EFFORT" in env:
        agent_env["reasoning_effort"] = env["REASONING_EFFORT"]
    if "OPENROUTER_API_KEY" in env:
        agent_env["api_key"] = env["OPENROUTER_API_KEY"]
    if agent_env:
        data = _merge(data, {"agent": agent_env})
    if "OPENALEX_API_KEY" in env:
        data = _merge(
            data, {"literature": {"openalex_api_key": env["OPENALEX_API_KEY"]}}
        )
    data = _merge(data, overrides or {})
    try:
        settings = Settings.model_validate(data)
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        raise ConfigurationError(f"Invalid configuration fields: {fields}.") from None
    return settings
