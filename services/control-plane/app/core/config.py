"""Application settings loaded from environment variables and ``.env``."""

from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-jwt-secret-change-me-in-production-0123456789"
DEV_VAULT_MASTER_KEY = "bmVtZXNpc3gtZGV2LXZhdWx0LW1hc3Rlci1rZXktMDE="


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

    # --- Authentication / JWT ---
    jwt_secret_key: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "nemesisx-control-plane"
    access_token_expire_minutes: int = Field(default=1440, ge=1, le=1440)
    # Registration is public during early milestones; set false once an IdP exists.
    allow_registration: bool = True

    # --- Secret Vault (AES-256-GCM) ---
    # Base64-encoded 32-byte master key. The default is for local development only.
    vault_master_key: str = DEV_VAULT_MASTER_KEY

    # --- Milestone 2: runner gRPC gateway / PKI / evidence storage ---
    pki_dir: str = "./data/pki"
    grpc_host: str = "127.0.0.1"
    # Hostname/IP advertised in EnrollRunnerResponse.control_plane_endpoint
    # (defaults to grpc_host; set to the reachable service name/IP behind NAT).
    grpc_advertise_host: str = ""
    grpc_port: int = 7443
    bootstrap_token_ttl_minutes: int = Field(default=30, ge=1, le=1440)
    runner_cert_ttl_days: int = Field(default=30, ge=1, le=3650)
    evidence_backend: str = "s3"  # "s3" (MinIO) or "local"
    evidence_local_dir: str = "./data/evidence"

    # --- Milestone 4: event bus / embedded gRPC / notifications / archive ---
    # "memory" keeps events in-process; "nats" requires NATS JetStream;
    # "auto" tries NATS first and falls back to the in-memory bus.
    event_bus: str = "auto"
    event_subject_prefix: str = "nemesisx.events"
    event_stream_name: str = "NEMESISX_EVENTS"
    event_buffer_size: int = Field(default=2000, ge=10, le=100_000)
    # Embed the RunnerControlService gRPC servers into the FastAPI lifespan
    # (shares the engine's RunnerSessionHub with the API process).
    grpc_embed_enabled: bool = False
    # 0 means "grpc_port + 1" (kept for compatibility with standalone mode).
    grpc_mtls_port: int = 0
    sse_keepalive_seconds: float = Field(default=10.0, ge=0.5, le=60.0)
    notification_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    archive_max_bytes: int = Field(default=200 * 1024 * 1024, ge=1024, le=1024 * 1024 * 1024)
    # --- Milestone 5: notification auto-broadcast / compose bootstrap / TLS SANs ---
    notification_auto_dispatch: bool = True
    # When set (non-empty), the control plane keeps a reusable bootstrap token
    # with this plaintext value active so containerised runners can enroll.
    runner_auto_bootstrap_token: str = ""
    # Extra DNS names / IPs embedded into the gRPC server certificate SAN.
    grpc_tls_extra_sans: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["control-plane"]
    )

    @field_validator("grpc_tls_extra_sans", mode="before")
    @classmethod
    def _parse_extra_sans(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    # --- Milestone 6: external extensions (MCP servers / skills) ---
    # Comma-separated allow-list of internal MCP hosts / IPs / CIDRs that may
    # bypass the default SSRF private-network block (e.g. "mcp.internal,10.0.0.5").
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    mcp_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)
    skill_import_max_bytes: int = Field(default=2 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    skill_zip_max_uncompressed_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=200 * 1024 * 1024
    )
    skill_zip_max_files: int = Field(default=200, ge=1, le=5000)
    # --- Workbench attachments (main-Agent command input) ---
    attachment_max_bytes: int = Field(
        default=20 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024
    )
    attachment_text_excerpt_chars: int = Field(default=4000, ge=0, le=50_000)

    @field_validator("mcp_allowed_hosts", mode="before")
    @classmethod
    def _parse_mcp_allowed_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        """Accept either a JSON array or a comma-separated list from the environment."""
        if isinstance(value, str):
            raw = value.strip()
            if raw and not raw.startswith("["):
                return [item.strip() for item in raw.split(",") if item.strip()]
        return value

    @field_validator("vault_master_key")
    @classmethod
    def _validate_vault_master_key(cls, value: str) -> str:
        """Ensure the master key decodes to exactly 32 bytes (AES-256)."""
        try:
            raw = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("vault_master_key must be valid base64") from exc
        if len(raw) != 32:
            raise ValueError("vault_master_key must decode to exactly 32 bytes")
        return value

    @model_validator(mode="after")
    def _forbid_dev_secrets_in_production(self) -> Settings:
        if self.app_env.lower() == "production":
            if self.jwt_secret_key == DEV_JWT_SECRET:
                raise ValueError("JWT_SECRET_KEY must be set in production")
            if self.vault_master_key == DEV_VAULT_MASTER_KEY:
                raise ValueError("VAULT_MASTER_KEY must be set in production")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached process-wide settings instance."""
    return Settings()
