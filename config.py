"""Configuration for the QWeather MCP server.

Settings are read from environment variables (and an optional ``.env`` file).

Credentials are *not* validated at import time so that offline tooling (unit
tests, schema generation) can import this module without a ``.env``. Call
:func:`require_credentials` before serving, or construct :class:`QWeatherAPI`
which performs the same check.  This keeps failures fast and actionable instead
of surfacing later as a cryptic ``FileNotFoundError`` on the private key.
"""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(RuntimeError):
    """Raised when the server is missing required configuration."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    qweather_api_host: str = Field(default="", alias="QWEATHER_API_HOST")
    private_key_path: str = Field(default="keys/ed25519-private.pem", alias="PRIVATE_KEY_PATH")

    key_id: str = Field(default="", alias="QWEATHER_KEY_ID")
    project_id: str = Field(default="", alias="QWEATHER_PROJECT_ID")

    # Transport / runtime options.
    host: str = Field(default="127.0.0.1", alias="MCP_HOST")
    port: int = Field(default=8000, alias="MCP_PORT")
    cache_ttl: int = Field(default=300, alias="MCP_CACHE_TTL")

    @field_validator("qweather_api_host", "private_key_path", "key_id", "project_id", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("qweather_api_host")
    @classmethod
    def _validate_host(cls, value: str) -> str:
        if value and not value.startswith(("http://", "https://")):
            raise ValueError(
                f"QWEATHER_API_HOST must start with http:// or https://, got '{value}'"
            )
        return value.rstrip("/")

    @field_validator("port")
    @classmethod
    def _validate_port(cls, value: int) -> int:
        if not (1 <= value <= 65535):
            raise ValueError(f"MCP_PORT must be between 1 and 65535, got {value}")
        return value


settings = Settings()


def missing_credentials(settings_obj: Settings | None = None) -> list[str]:
    """Return the names of required settings that are empty."""
    cfg = settings_obj or settings
    missing = []
    if not cfg.qweather_api_host:
        missing.append("QWEATHER_API_HOST")
    if not cfg.key_id:
        missing.append("QWEATHER_KEY_ID")
    if not cfg.project_id:
        missing.append("QWEATHER_PROJECT_ID")
    return missing


def require_credentials(settings_obj: Settings | None = None) -> None:
    """Raise :class:`ConfigurationError` listing every missing required setting."""
    cfg = settings_obj or settings
    missing = missing_credentials(cfg)
    if missing:
        raise ConfigurationError(
            "Missing required QWeather configuration: "
            + ", ".join(missing)
            + ". Copy .env.example to .env and fill in the values "
            "(see https://dev.qweather.com/docs/configuration/)."
        )
    if not Path(cfg.private_key_path).is_file():
        raise ConfigurationError(
            f"QWeather private key not found at '{cfg.private_key_path}'. "
            "Generate an Ed25519 key pair and point PRIVATE_KEY_PATH at it, or mount it "
            "into the container (see README, '密钥注入方式')."
        )
