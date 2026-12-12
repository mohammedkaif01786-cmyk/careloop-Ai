"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Typed runtime configuration for CareLoop AI."""

    model_config = SettingsConfigDict(
        env_file=(ROOT_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8000)
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    database_url: str = Field(default="")
    db_sslmode: str = Field(default="require")

    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_jwks_url: str = Field(default="")
    supabase_jwt_secret: str = Field(default="")
    supabase_jwt_audience: str = Field(default="authenticated")
    supabase_service_role_key: str = Field(default="")
    staff_allowed_jwt_algs: str = Field(default="ES256,RS256")

    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash")

    openai_api_key: str = Field(default="")
    openai_model: str = Field(default="gpt-5-nano")
    openai_reasoning_effort: str = Field(default="minimal")

    primary_nlu_provider: str = Field(default="openai")
    nlu_allow_cross_provider_fallback: bool = Field(default=False)
    nlu_timeout_ms: int = Field(default=8000, ge=1000, le=30000)

    smallest_api_key: str = Field(default="")
    smallest_base_url: str = Field(default="https://api.smallest.ai/waves/v1")
    smallest_tts_model: str = Field(default="lightning-v3.1")
    smallest_tts_voice_en: str = Field(default="chinmayi")
    smallest_tts_voice_hi: str = Field(default="chinmayi")
    smallest_tts_voice_kn: str = Field(default="chinmayi")
    smallest_stt_model: str = Field(default="pulse")
    smallest_timeout_ms: int = Field(default=10000, ge=1000, le=30000)

    recovery_worker_poll_seconds: float = Field(default=5.0, ge=0.1)
    recovery_worker_lease_seconds: int = Field(default=30, ge=5)
    recovery_worker_max_attempts: int = Field(default=3, ge=1)
    recovery_worker_base_backoff_seconds: float = Field(default=5.0, ge=0.0)
    recovery_worker_max_backoff_seconds: float = Field(default=60.0, ge=0.0)
    recovery_worker_batch_size: int = Field(default=10, ge=1, le=50)
    recovery_worker_embedded_enabled: bool = Field(default=False)

    ack_sla_stat_minutes: int = Field(default=2, ge=1)
    ack_sla_urgent_minutes: int = Field(default=10, ge=1)
    ack_sla_normal_minutes: int = Field(default=30, ge=1)
    res_sla_stat_minutes: int = Field(default=15, ge=1)
    res_sla_urgent_minutes: int = Field(default=45, ge=1)
    res_sla_normal_minutes: int = Field(default=180, ge=1)
    sla_sweep_enabled: bool = Field(default=True)

    # Phase 9: Transactional Email (Brevo HTTPS API — disabled by default until approved)
    email_provider: str = Field(default="sandbox")
    email_enabled: bool = Field(default=False)
    brevo_api_key: str = Field(default="")
    email_from_address: str = Field(default="noreply@careloop.local")
    email_from_name: str = Field(default="CareLoop AI Hospital Reception")
    email_test_mode: bool = Field(default=True)
    email_allowed_recipients: str = Field(default="")
    email_timeout_ms: int = Field(default=10000, ge=1000, le=30000)
    portal_base_url: str = Field(default="https://careloop-ai-frontend.onrender.com")

    # Phase 10: Authenticated Cloud Scheduler Secret (Backend Only; Fail-Closed When Unset)
    worker_cron_secret: str = Field(default="")

    @property
    def effective_issuer(self) -> str:
        """Canonical Supabase Auth JWT issuer URL."""
        base = self.supabase_url.strip().rstrip("/")
        if base and "YOUR_PROJECT_REF" not in base:
            return f"{base}/auth/v1"
        return ""

    @property
    def allowed_jwt_alg_list(self) -> List[str]:
        return [a.strip() for a in self.staff_allowed_jwt_algs.split(",") if a.strip()]

    @property
    def is_supabase_auth_configured(self) -> bool:
        anon = self.supabase_anon_key.strip()
        base = self.supabase_url.strip()
        return bool(base and "YOUR_PROJECT_REF" not in base and anon and "YOUR_SUPABASE_ANON_KEY" not in anon)

    @property
    def cors_origin_list(self) -> List[str]:
        """Return non-empty trimmed CORS origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def effective_jwks_url(self) -> str:
        """Return explicit JWKS URL or derive it from SUPABASE_URL."""
        if self.supabase_jwks_url.strip():
            return self.supabase_jwks_url.strip()
        base = self.supabase_url.strip().rstrip("/")
        if base and "YOUR_PROJECT_REF" not in base:
            return f"{base}/auth/v1/.well-known/jwks.json"
        return ""

    @property
    def is_db_configured(self) -> bool:
        """True when a real DATABASE_URL (not placeholder) is configured."""
        url = self.database_url.strip()
        placeholders = ("YOUR_PASSWORD", "YOUR-PASSWORD", "YOUR_PROJECT_REF")
        return bool(url) and not any(token in url for token in placeholders)

    @property
    def is_gemini_configured(self) -> bool:
        """True when a real GEMINI_API_KEY (not placeholder) is configured."""
        return bool(self.gemini_api_key) and "YOUR_GEMINI_API_KEY" not in self.gemini_api_key

    @property
    def is_brevo_configured(self) -> bool:
        """True when a real BREVO_API_KEY (not placeholder) is configured."""
        key = self.brevo_api_key.strip()
        return bool(key) and "YOUR_BREVO_API_KEY" not in key

    @property
    def email_allowed_recipient_set(self) -> set[str]:
        """Lowercased allowlist of permitted recipients when EMAIL_TEST_MODE=true."""
        return {
            addr.strip().lower()
            for addr in self.email_allowed_recipients.split(",")
            if addr.strip() and "@" in addr
        }

    @property
    def is_openai_configured(self) -> bool:
        """True when a real OPENAI_API_KEY (not placeholder) is configured."""
        key = self.openai_api_key.strip()
        return bool(key) and "YOUR_OPENAI_API_KEY" not in key

    @property
    def is_smallest_configured(self) -> bool:
        """True when a real SMALLEST_API_KEY (not placeholder) is configured."""
        key = self.smallest_api_key.strip()
        return bool(key) and "YOUR_SMALLEST_API_KEY" not in key


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
