"""Application settings loaded from environment variables and ``.env``."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the NemesisX control plane."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "nemesisx-control-plane"
    app_env: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000

    database_url: str = "postgresql+asyncpg://nemesisx:nemesisx@localhost:5432/nemesisx"
    nats_url: str = "nats://localhost:4222"

    s3_endpoint: str = "http://localhost:9000"
    s3_access_key: str = "nemesisx"
    s3_secret_key: str = "nemesisx-secret"
    s3_bucket: str = "nemesisx-evidence"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        """Accept either a JSON array or a comma-separated list from the environment."""
        if isinstance(value, str):
            raw = value.strip()
            if raw and not raw.startswith("["):
                return [item.strip() for item in raw.split(",") if item.strip()]
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached process-wide settings instance."""
    return Settings()
