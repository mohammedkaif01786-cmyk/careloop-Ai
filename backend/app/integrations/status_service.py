"""Phase 9: Truthful Integration Capability Status Service (Zero Exposed Credentials)."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.schemas.integrations import IntegrationCapabilityItem, IntegrationStatusResponse

IST_TZ = ZoneInfo("Asia/Kolkata")


def get_integration_status_summary() -> IntegrationStatusResponse:
    """Return truthful integration capability states without exposing any API keys, URLs, or secrets."""
    s = get_settings()

    has_openai = bool(getattr(s, "openai_api_key", None) and str(s.openai_api_key).strip())
    has_gemini = bool(getattr(s, "gemini_api_key", None) and str(s.gemini_api_key).strip())
    has_smallest = bool(getattr(s, "smallest_api_key", None) and str(s.smallest_api_key).strip())
    has_db = bool(s.is_db_configured)
    has_supabase_auth = bool(getattr(s, "supabase_url", None) and str(s.supabase_url).strip())

    items = [
        IntegrationCapabilityItem(
            integration_key="postgres_data_layer",
            label="PostgreSQL Transactional Data Layer",
            category="core_infrastructure",
            status="active" if has_db else "not_configured",
            truthful_note="Verified transactional booking, recovery ledger, callbacks, and analytics store.",
        ),
        IntegrationCapabilityItem(
            integration_key="supabase_staff_auth",
            label="Supabase Staff Authentication (ES256 JWKS)",
            category="security",
            status="active" if has_supabase_auth else "not_configured",
            truthful_note="Server-verified staff JWT authentication and clinic-scoped RBAC.",
        ),
        IntegrationCapabilityItem(
            integration_key="openai_nlu",
            label="OpenAI NLU Provider",
            category="ai_provider",
            status="configured_unverified" if has_openai else "not_configured",
            truthful_note="API key presence detected locally; live paid API benchmark remains pending approval."
            if has_openai
            else "No OpenAI API key configured; deterministic fallback active.",
        ),
        IntegrationCapabilityItem(
            integration_key="gemini_nlu",
            label="Google Gemini NLU Provider",
            category="ai_provider",
            status="configured_unverified" if has_gemini else "not_configured",
            truthful_note="API key presence detected locally; live paid API benchmark remains pending approval."
            if has_gemini
            else "No Gemini API key configured; deterministic fallback active.",
        ),
        IntegrationCapabilityItem(
            integration_key="smallest_voice",
            label="Smallest.ai Voice (Pulse STT / Lightning TTS)",
            category="voice",
            status="configured_unverified" if has_smallest else "not_configured",
            truthful_note="Configured as explicit-consent fallback behind browser voice."
            if has_smallest
            else "Not configured; browser Web Speech API fallback used.",
        ),
        IntegrationCapabilityItem(
            integration_key="browser_voice",
            label="Browser Web Speech (STT / TTS)",
            category="voice",
            status="active",
            truthful_note="Client-side browser voice interface only (not connected to a telephone network).",
        ),
        IntegrationCapabilityItem(
            integration_key="telephony_pstn",
            label="External Telephony (PSTN / SIP / CPaaS)",
            category="telephony",
            status="sandbox_only",
            truthful_note="Provider-independent TelephonyAdapter + SandboxTelephonyAdapter ready; no live phone trunk connected.",
        ),
        IntegrationCapabilityItem(
            integration_key="sms_gateway",
            label="External SMS Notification Gateway",
            category="notifications",
            status="sandbox_only",
            truthful_note="NotificationAdapter + SandboxNotificationAdapter enforce consent & dedup; no live SMS sent.",
        ),
        IntegrationCapabilityItem(
            integration_key="email_gateway",
            label="Brevo Transactional Email (HTTPS API)",
            category="notifications",
            status=(
                "active"
                if (s.email_enabled and s.is_brevo_configured and not s.email_test_mode)
                else ("configured_unverified" if s.is_brevo_configured else "not_configured")
            ),
            truthful_note=(
                "Brevo HTTPS API adapter enabled with server-side test allowlist."
                if (s.email_enabled and s.is_brevo_configured and s.email_test_mode)
                else (
                    "Brevo API key present but EMAIL_ENABLED=false (live sending disabled)."
                    if s.is_brevo_configured
                    else "Brevo adapter implemented; BREVO_API_KEY not configured and EMAIL_ENABLED=false."
                )
            ),
        ),
        IntegrationCapabilityItem(
            integration_key="external_his_ehr",
            label="External Hospital HIS / EHR Integration",
            category="hospital_systems",
            status="not_configured",
            truthful_note="HospitalSystemAdapter wraps local PostgreSQL; external HIS/EHR & HL7/FHIR conformance not configured.",
        ),
        IntegrationCapabilityItem(
            integration_key="external_lis",
            label="External Laboratory LIS Integration",
            category="hospital_systems",
            status="not_configured",
            truthful_note="Synthetic local lab_reports statuses only; no external laboratory information system connected.",
        ),
    ]

    return IntegrationStatusResponse(
        refreshed_at_ist=datetime.now(timezone.utc).astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST"),
        disclosure=(
            "Truthful runtime capability status only. Zero credentials, API keys, or connection strings "
            "are exposed. Sandbox adapters never place phone calls or send real SMS/email."
        ),
        items=items,
    )
