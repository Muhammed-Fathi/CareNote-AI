"""Typed application settings.

Configuration is environment-first with safe local defaults (``AGENTS.md`` §7).
No secret is ever given a real default and ``.env`` is gitignored; see
``.env.example`` for the documented keys.

Settings cover the P1 foundation (ASGI bind address, SQLite URL, environment
name, optional explicit git SHA), P2 session/demo settings, P3 OCR/Tesseract
settings, and the owner-authorized isolated academic demo settings: the
disabled-by-default ``DEMO_WORKFLOW_ENABLED`` gate, its separate SQLite URL, and
loopback-only Ollama drafting with an honest deterministic fallback.
``.env.example`` is updated in the same change that introduces a key.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.paths import REPO_ROOT, RUNTIME_DIR
from app.core.version import UNKNOWN_GIT_SHA, resolve_git_sha

DEFAULT_DATABASE_URL = f"sqlite:///{(RUNTIME_DIR / 'app.db').as_posix()}"
DEFAULT_DEMO_WORKFLOW_DATABASE_URL = f"sqlite:///{(RUNTIME_DIR / 'demo_workflow.db').as_posix()}"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
SUPPORTED_LOCAL_MODEL = "qwen2.5:3b-instruct"

Environment = Literal["local", "ci", "test"]


def validate_loopback_http_url(value: str) -> str:
    """Accept only plain-HTTP loopback base URLs (no credentials/query/fragment)."""
    candidate = value.strip().rstrip("/")
    parts = urlsplit(candidate)
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError("loopback http:// URL required")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("loopback URL must not carry credentials, query or fragment")
    if parts.path not in ("", "/"):
        raise ValueError("loopback base URL must be an origin without a path")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("loopback URL port must be an integer in 1..65535") from None
    if port == 0:
        raise ValueError("loopback URL port must be in 1..65535")
    host = parts.hostname.lower()
    if host == "localhost":
        return candidate
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError(
            "only literal loopback hosts (127.0.0.1, ::1, localhost) are allowed"
        ) from None
    # Do not rely on ``address.is_loopback``: Python 3.12 reports True for the
    # IPv4-mapped IPv6 literal ``::ffff:127.0.0.1`` whereas 3.11 reports False.
    # Only the canonical 127.0.0.1 and ::1 literals are accepted on every runtime;
    # IPv4-mapped / 6to4 / Teredo transition addresses are always refused.
    if isinstance(address, ipaddress.IPv6Address):
        if address != ipaddress.IPv6Address("::1") or address.ipv4_mapped is not None:
            raise ValueError("only ::1 (never IPv4-mapped IPv6) is allowed")
    elif address != ipaddress.IPv4Address("127.0.0.1"):
        raise ValueError("only 127.0.0.1 is allowed")
    return candidate


class Settings(BaseSettings):
    """Runtime configuration resolved from environment variables / ``.env``."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- application -------------------------------------------------------
    app_env: Environment = Field(default="local", description="local | ci | test")
    app_host: str = Field(default="127.0.0.1", description="ASGI bind host (loopback only)")
    app_port: int = Field(default=8000, ge=1, le=65535)
    app_git_sha: str | None = Field(
        default=None,
        description="Explicit build SHA; overrides git detection. Must be 7-40 hex chars.",
    )
    log_level: Literal["critical", "error", "warning", "info", "debug"] = "info"

    # --- database ----------------------------------------------------------
    database_url: str = Field(
        default=DEFAULT_DATABASE_URL,
        description="SQLAlchemy URL. Relative SQLite paths are resolved against the repo root.",
    )

    @field_validator("database_url")
    @classmethod
    def _resolve_sqlite_path(cls, value: str) -> str:
        """Make relative SQLite paths repository-root relative.

        A bare ``sqlite:///data/runtime/app.db`` would otherwise resolve against
        the current working directory, which differs between ``start.ps1``,
        pytest and Alembic on Windows.
        """
        prefix = "sqlite:///"
        if not value.startswith(prefix):
            return value
        raw = value[len(prefix) :]
        if raw == ":memory:" or raw.startswith("file:"):
            return value
        from pathlib import Path

        path = Path(raw)
        if not path.is_absolute():
            path = REPO_ROOT / path
        return f"{prefix}{path.as_posix()}"

    @field_validator("app_git_sha")
    @classmethod
    def _validate_sha(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        candidate = value.strip().lower()
        if len(candidate) < 7 or len(candidate) > 40:
            raise ValueError("APP_GIT_SHA must be 7-40 hexadecimal characters")
        if any(ch not in "0123456789abcdef" for ch in candidate):
            raise ValueError("APP_GIT_SHA must be hexadecimal")
        return candidate

    # --- P2 authentication and demo administration --------------------------
    # Session tokens are opaque and stored hashed. The TTL is a P2 decision
    # ("Token TTL and refresh are P2 decisions", API_CONTRACT.md §1.2): 60
    # minutes, configurable, no refresh token in the MVP.
    session_ttl_minutes: int = Field(
        default=60,
        ge=1,
        le=1440,
        description="Session lifetime in minutes (1-1440).",
    )
    login_rate_limit_attempts: int = Field(
        default=5,
        ge=1,
        le=100,
        description="Failed logins tolerated per username inside the window.",
    )
    login_rate_limit_window_seconds: int = Field(
        default=300,
        ge=1,
        le=3600,
        description="Rolling window for the login failure counter.",
    )
    demo_mode: bool = Field(
        default=False,
        description=(
            "Enables POST /api/v1/demo/reset. False by default so the destructive "
            "demo operation is never reachable by accident (OQ-04)."
        ),
    )
    demo_seed_password: SecretStr | None = Field(
        default=None,
        description=(
            "Local-only demo account password used when seeding synthetic users. "
            "Supplied through the environment; never committed, never defaulted, "
            "never returned by an endpoint or written to a log."
        ),
    )

    # --- P3 document ingestion and OCR --------------------------------------
    # Bounds are configuration because RESOURCE limits are not contract constants
    # and must be tunable per machine (``REQ-ING-05``). Defaults mirror
    # ``EXTRACTION_PROVENANCE.md`` §1-§2 exactly.
    max_upload_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=1,
        le=104_857_600,
        description="Upload cap in bytes. Contract default 10 MiB (REQ-ING-01).",
    )
    max_pdf_pages: int = Field(
        default=20,
        ge=1,
        le=200,
        description="Page cap for PDFs (REQ-ING-05).",
    )
    max_image_pixels: int = Field(
        default=40_000_000,
        ge=1,
        le=400_000_000,
        description="Decoded image pixel cap; guards decompression bombs.",
    )
    extraction_timeout_seconds: int = Field(
        default=20,
        ge=1,
        le=300,
        description="Wall-clock budget for one document's extraction.",
    )
    text_layer_min_chars: int = Field(
        default=40,
        ge=1,
        le=10_000,
        description=(
            "A page with at least this many non-whitespace characters counts as "
            "having a usable text layer (EXTRACTION_PROVENANCE.md §2)."
        ),
    )
    max_extracted_facts: int = Field(
        default=40,
        ge=1,
        le=400,
        description="Fact cap per document (EXTRACTION_PROVENANCE.md §2 bounds).",
    )
    max_page_text_chars: int = Field(
        default=20_000,
        ge=100,
        le=20_000,
        description=(
            "Per-page extracted text cap before span parsing and durable persistence; "
            "bounded to match document_page_text's 20000-character schema limit "
            "(DATA_DICTIONARY.md §2.6a, EXTRACTION_PROVENANCE.md §5)."
        ),
    )
    tesseract_cmd: str | None = Field(
        default=None,
        description=(
            "Path to the Tesseract binary. Unset means 'not configured': OCR is "
            "reported unavailable rather than attempted (ASM-01). Never a secret."
        ),
    )
    ocr_language: str = Field(
        default="eng",
        pattern="^[a-z]{3}(\\+[a-z]{3})*$",
        description="OCR language allowlist. Only 'eng' in the MVP; 'ara' needs an owner decision.",
    )
    ocr_confidence_floor: float = Field(
        default=0.70,
        ge=0.0,
        le=1.0,
        description=(
            "DEMO_ONLY. Below this engine-reported confidence a fact is flagged "
            "low_confidence and blocked. Not a clinical or accuracy claim "
            "(DEMO_REVIEW_RULES.md §9)."
        ),
    )
    conflict_tolerance: float = Field(
        default=0.0,
        ge=0.0,
        le=1000.0,
        description=(
            "DEMO_ONLY. Same-day source conflict tolerance for VI-006. 0 means "
            "exact equality is required (DEMO_REVIEW_RULES.md §9)."
        ),
    )

    upload_dir: str | None = Field(
        default=None,
        description=(
            "Directory for stored synthetic uploads. Unset uses the gitignored "
            "runtime default (data/runtime/uploads). Tests point this at a "
            "temporary directory so no test can write into the repository."
        ),
    )

    # --- Emergency academic demonstration workflow (Arena 9) -----------------
    # Disabled by default. Both DEMO_MODE=true and DEMO_WORKFLOW_ENABLED=true are
    # required (and APP_ENV must be local/test) before any /demo/workflow route
    # is mounted, preserving the default P1-P3 OpenAPI and safety guards.
    demo_workflow_enabled: bool = Field(
        default=False,
        description=(
            "Mounts the isolated /api/v1/demo/workflow router only when DEMO_MODE "
            "is also true and APP_ENV is local or test. False by default."
        ),
    )
    demo_workflow_database_url: str = Field(
        default=DEFAULT_DEMO_WORKFLOW_DATABASE_URL,
        description=(
            "Separate isolated SQLite store for demo run snapshots, approval "
            "decisions, in-app tasks and notifications. Never the accepted app.db."
        ),
    )

    @field_validator("demo_workflow_database_url")
    @classmethod
    def _resolve_demo_sqlite_path(cls, value: str) -> str:
        resolved = cls._resolve_sqlite_path(value)
        if not resolved.startswith("sqlite"):
            raise ValueError("demo workflow store must be SQLite")
        return resolved

    # --- P5 local drafting provider (loopback Ollama + honest fallback) ------
    ollama_base_url: str = Field(
        default=DEFAULT_OLLAMA_BASE_URL,
        description="Loopback-only Ollama base URL. Non-loopback hosts are refused.",
    )
    ollama_model: str | None = Field(
        default=None,
        description=(
            "Configured local Ollama model tag (supported demo model: "
            "qwen2.5:3b-instruct). Unset means not configured: deterministic fallback."
        ),
    )
    ollama_timeout_seconds: float = Field(
        default=45.0,
        ge=1.0,
        le=180.0,
        description="Per-attempt wall-clock timeout for local Ollama drafting.",
    )
    ollama_cpu_only: bool = Field(
        default=False,
        description=(
            "Optional CPU-only inference toggle for constrained local GPUs. When true, "
            "sends num_gpu=0 in Ollama options without forcing CPU-only on all machines."
        ),
    )
    ollama_num_gpu: int | None = Field(
        default=None,
        ge=0,
        le=256,
        description=(
            "Optional explicit Ollama num_gpu layer count (0 forces CPU-only). "
            "Unset lets Ollama choose its hardware default unless OLLAMA_CPU_ONLY=true."
        ),
    )
    llm_fallback_enabled: bool = Field(
        default=True,
        description=(
            "When true, unavailable/timeout/invalid Ollama output degrades to a "
            "labelled deterministic fallback. When false, returns 503 E_MODEL_UNAVAILABLE."
        ),
    )

    @field_validator("ollama_base_url")
    @classmethod
    def _validate_ollama_loopback(cls, value: str) -> str:
        return validate_loopback_http_url(value)

    @field_validator("ollama_model", mode="before")
    @classmethod
    def _empty_model_is_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if len(cleaned) > 64 or any(ch.isspace() for ch in cleaned):
                raise ValueError("OLLAMA_MODEL must be a bounded non-blank model tag")
            return cleaned
        return value

    @property
    def demo_workflow_active(self) -> bool:
        """True only inside an explicitly enabled local/test synthetic demo."""
        return bool(
            self.demo_mode and self.demo_workflow_enabled and self.app_env in ("local", "test")
        )

    @field_validator("demo_seed_password", mode="before")
    @classmethod
    def _empty_password_is_none(cls, value: object) -> object:
        """Treat an empty environment value as "not configured"."""
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value if value.get_secret_value() else None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # --- derived helpers ---------------------------------------------------
    @property
    def git_sha(self) -> str:
        """Build SHA: explicit setting wins, then git detection, else ``unknown``."""
        return self.app_git_sha or resolve_git_sha()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor used by the app, tests and scripts."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached settings (used by tests that patch the environment)."""
    get_settings.cache_clear()


__all__ = [
    "DEFAULT_DATABASE_URL",
    "DEFAULT_DEMO_WORKFLOW_DATABASE_URL",
    "DEFAULT_OLLAMA_BASE_URL",
    "SUPPORTED_LOCAL_MODEL",
    "UNKNOWN_GIT_SHA",
    "Settings",
    "get_settings",
    "reset_settings_cache",
    "validate_loopback_http_url",
]
