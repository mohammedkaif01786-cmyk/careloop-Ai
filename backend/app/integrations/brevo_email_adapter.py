"""Revised Phase 9: Provider-Independent Email Adapter & Real Brevo HTTPS API Provider.

Uses `POST https://api.brevo.com/v3/smtp/email` via existing `httpx` dependency.

Safety & Honesty Guarantees:
  - Disabled by default (`EMAIL_ENABLED=false`).
  - When `EMAIL_TEST_MODE=true`, strictly enforces `EMAIL_ALLOWED_RECIPIENTS` allowlist.
  - HTTP 200/201/202 returns `provider_accepted` (NEVER `delivered`!).
  - Network timeouts return `uncertain` so the durable worker reconciles without duplicating sends.
  - Never logs or returns `BREVO_API_KEY`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional, Protocol

import httpx

from app.core.config import Settings, get_settings

BREVO_SMTP_EMAIL_URL = "https://api.brevo.com/v3/smtp/email"

EmailProviderOutcome = Literal["provider_accepted", "failed", "suppressed", "uncertain"]


@dataclass
class EmailSendPayload:
    to_email: str
    subject: str
    text_content: str
    html_content: str
    idempotency_key: str
    to_name: Optional[str] = None


@dataclass
class EmailProviderResult:
    provider_name: str
    outcome: EmailProviderOutcome
    http_status: Optional[int] = None
    provider_message_id: Optional[str] = None
    error_code: Optional[str] = None
    error_detail: Optional[str] = None
    retryable: bool = False


class EmailProviderAdapter(Protocol):
    """Provider-independent transactional email interface."""

    provider_name: str

    def send_email(self, payload: EmailSendPayload) -> EmailProviderResult: ...


class BrevoEmailAdapter:
    """Real Brevo HTTPS API transactional email adapter (`POST https://api.brevo.com/v3/smtp/email`)."""

    provider_name = "brevo"

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._http_client = http_client

    def send_email(self, payload: EmailSendPayload) -> EmailProviderResult:
        s = self._settings
        if not s.email_enabled:
            return EmailProviderResult(
                provider_name=self.provider_name,
                outcome="suppressed",
                error_code="email_disabled",
                error_detail="EMAIL_ENABLED is false; live sending disabled.",
                retryable=False,
            )

        if not s.is_brevo_configured:
            return EmailProviderResult(
                provider_name=self.provider_name,
                outcome="failed",
                error_code="brevo_not_configured",
                error_detail="BREVO_API_KEY is not configured on the server.",
                retryable=False,
            )

        recipient_norm = payload.to_email.strip().lower()
        if s.email_test_mode:
            allowed = s.email_allowed_recipient_set
            if not allowed or recipient_norm not in allowed:
                return EmailProviderResult(
                    provider_name=self.provider_name,
                    outcome="suppressed",
                    error_code="recipient_not_allowlisted",
                    error_detail="EMAIL_TEST_MODE is active and recipient is not in EMAIL_ALLOWED_RECIPIENTS.",
                    retryable=False,
                )

        body = {
            "sender": {
                "name": s.email_from_name.strip() or "CareLoop AI",
                "email": s.email_from_address.strip(),
            },
            "to": [
                {
                    "email": recipient_norm,
                    **({"name": payload.to_name.strip()[:80]} if payload.to_name else {}),
                }
            ],
            "subject": payload.subject[:200],
            "textContent": payload.text_content,
            "htmlContent": payload.html_content,
            "headers": {
                "X-CareLoop-Idempotency-Key": payload.idempotency_key[:120],
            },
        }
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "api-key": s.brevo_api_key.strip(),
        }
        timeout_sec = max(1.0, s.email_timeout_ms / 1000.0)

        try:
            if self._http_client is not None:
                resp = self._http_client.post(
                    BREVO_SMTP_EMAIL_URL,
                    json=body,
                    headers=headers,
                    timeout=timeout_sec,
                )
            else:
                with httpx.Client(timeout=timeout_sec) as client:
                    resp = client.post(
                        BREVO_SMTP_EMAIL_URL,
                        json=body,
                        headers=headers,
                    )
        except httpx.TimeoutException:
            return EmailProviderResult(
                provider_name=self.provider_name,
                outcome="uncertain",
                error_code="provider_timeout",
                error_detail="Brevo HTTPS request timed out; delivery outcome is uncertain and requires reconciliation.",
                retryable=True,
            )
        except httpx.HTTPError as exc:
            return EmailProviderResult(
                provider_name=self.provider_name,
                outcome="uncertain",
                error_code="provider_network_error",
                error_detail=f"Network error contacting Brevo ({type(exc).__name__}); outcome uncertain.",
                retryable=True,
            )

        if resp.status_code in (200, 201, 202):
            msg_id = None
            try:
                data = resp.json()
                if isinstance(data, dict) and data.get("messageId"):
                    msg_id = str(data["messageId"])[:160]
            except Exception:
                msg_id = None
            # HONESTY: HTTP 201 means Brevo accepted the email for queuing, NOT confirmed inbox delivery!
            return EmailProviderResult(
                provider_name=self.provider_name,
                outcome="provider_accepted",
                http_status=resp.status_code,
                provider_message_id=msg_id,
                retryable=False,
            )

        retryable = resp.status_code in (429, 500, 502, 503, 504)
        return EmailProviderResult(
            provider_name=self.provider_name,
            outcome="failed",
            http_status=resp.status_code,
            error_code=f"brevo_http_{resp.status_code}",
            error_detail=f"Brevo returned HTTP {resp.status_code}.",
            retryable=retryable,
        )
