"""Central configuration. Everything is overridable via environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return float(default)


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


def _b(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # --- Gemini -----------------------------------------------------------
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    text_model: str = field(default_factory=lambda: os.getenv("TEXT_MODEL", "gemini-3.8-flash"))
    live_model: str = field(default_factory=lambda: os.getenv("LIVE_MODEL", "gemini-3.8-live"))
    judge_model: str = field(default_factory=lambda: os.getenv("JUDGE_MODEL", "gemini-3.8-flash"))
    live_voice: str = field(default_factory=lambda: os.getenv("LIVE_VOICE", "Achernar"))
    # Mock mode runs the whole product without any API key (rule-based, deterministic).
    mock: bool = field(default_factory=lambda: _b("LOANLENS_MOCK", not bool(os.getenv("GEMINI_API_KEY"))))

    # --- Budgets / token governance ---------------------------------------
    session_token_budget: int = field(default_factory=lambda: _i("SESSION_TOKEN_BUDGET", 400_000))
    session_cost_budget_usd: float = field(default_factory=lambda: _f("SESSION_COST_BUDGET_USD", 0.60))
    daily_cost_budget_usd: float = field(default_factory=lambda: _f("DAILY_COST_BUDGET_USD", 25.0))
    max_doc_tokens: int = field(default_factory=lambda: _i("MAX_DOC_TOKENS", 250_000))
    max_output_tokens: int = field(default_factory=lambda: _i("MAX_OUTPUT_TOKENS", 4096))
    live_max_seconds: int = field(default_factory=lambda: _i("LIVE_MAX_SECONDS", 600))
    max_live_sessions: int = field(default_factory=lambda: _i("MAX_LIVE_SESSIONS", 25))
    live_idle_seconds: int = field(default_factory=lambda: _i("LIVE_IDLE_SECONDS", 90))
    live_compress_trigger_tokens: int = field(default_factory=lambda: _i("LIVE_COMPRESS_TRIGGER_TOKENS", 20_000))

    # --- Uploads / privacy --------------------------------------------------
    max_upload_mb: int = field(default_factory=lambda: _i("MAX_UPLOAD_MB", 10))
    max_pages: int = field(default_factory=lambda: _i("MAX_PAGES", 100))
    max_docs_per_session: int = field(default_factory=lambda: _i("MAX_DOCS_PER_SESSION", 3))
    data_ttl_minutes: int = field(default_factory=lambda: _i("DATA_TTL_MINUTES", 30))
    redact_before_llm: bool = field(default_factory=lambda: _b("REDACT_BEFORE_LLM", True))

    # --- Guardrails ---------------------------------------------------------
    max_user_chars: int = field(default_factory=lambda: _i("MAX_USER_CHARS", 1500))
    rate_limit_per_min: int = field(default_factory=lambda: _i("RATE_LIMIT_PER_MIN", 40))
    confidence_escalation_threshold: float = field(default_factory=lambda: _f("CONFIDENCE_ESCALATION", 0.6))
    allowed_langs: tuple = ("en", "ta", "hi")

    # --- Security -----------------------------------------------------------
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", "dev-only-change-me"))
    admin_token: str = field(default_factory=lambda: os.getenv("ADMIN_TOKEN", ""))
    allow_origins: str = field(default_factory=lambda: os.getenv("ALLOW_ORIGINS", ""))
    allow_direct_live: bool = field(default_factory=lambda: _b("ALLOW_DIRECT_LIVE", False))

    # --- Storage ------------------------------------------------------------
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", str(ROOT / "data" / "loanlens.db")))
    blob_dir: str = field(default_factory=lambda: os.getenv("BLOB_DIR", str(ROOT / "data" / "blobs")))
    gcs_bucket: str = field(default_factory=lambda: os.getenv("GCS_BUCKET", ""))
    pricing_path: str = field(default_factory=lambda: os.getenv("PRICING_PATH", str(ROOT / "config" / "pricing.json")))

    # --- Observability --------------------------------------------------------
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    gcp_project: str = field(default_factory=lambda: os.getenv("GOOGLE_CLOUD_PROJECT", ""))
    log_user_text: bool = field(default_factory=lambda: _b("LOG_USER_TEXT", False))


def get_settings() -> Settings:
    return Settings()
