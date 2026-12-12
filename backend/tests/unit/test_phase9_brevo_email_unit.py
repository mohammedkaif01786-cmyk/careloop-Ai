"""Revised Phase 9 Unit Tests: Brevo HTTPS Email Adapter, Multilingual Templates & Validation."""

from __future__ import annotations

import json
import httpx
import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.integrations.brevo_email_adapter import (
    BREVO_SMTP_EMAIL_URL,
    BrevoEmailAdapter,
    EmailSendPayload,
)
from app.services.email_notification_service import mask_email_address, validate_email_format
from app.services.email_templates import (
    DEFAULT_TRUSTED_PORTAL_URL,
    render_transactional_email,
    resolve_trusted_portal_url,
)


def _sample_payload(to_email: str = "aarav.demo@example.invalid") -> EmailSendPayload:
    return EmailSendPayload(
        to_email=to_email,
        subject="CareLoop AI: Appointment Confirmed (APT-DEMO-1)",
        text_content="Your appointment is verified. Open CareLoop Portal.",
        html_content="<p>Your appointment is verified.</p>",
        idempotency_key="email:booking_confirmed:demo-001",
        to_name="Aarav Demo",
    )


def test_brevo_adapter_disabled_and_allowlist_guards():
    # Disabled by default -> suppressed without any HTTP call
    disabled_settings = Settings(
        email_enabled=False,
        brevo_api_key="xkeysib-synthetic-test-key-000",
        email_from_address="noreply@careloop.invalid",
    )
    adapter = BrevoEmailAdapter(settings=disabled_settings)
    res = adapter.send_email(_sample_payload())
    assert res.outcome == "suppressed"
    assert res.error_code == "email_disabled"

    # Test mode enabled -> non-allowlisted recipient is suppressed without any HTTP call
    test_mode_settings = Settings(
        email_enabled=True,
        brevo_api_key="xkeysib-synthetic-test-key-000",
        email_from_address="noreply@careloop.invalid",
        email_test_mode=True,
        email_allowed_recipients="allowed.demo@example.invalid",
    )
    adapter_tm = BrevoEmailAdapter(settings=test_mode_settings)
    res_blocked = adapter_tm.send_email(_sample_payload("blocked.demo@example.invalid"))
    assert res_blocked.outcome == "suppressed"
    assert res_blocked.error_code == "recipient_not_allowlisted"


def test_brevo_adapter_mocked_http_201_timeout_and_500():
    captured_requests = []

    def handler_201(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        assert str(request.url) == BREVO_SMTP_EMAIL_URL
        assert request.headers["api-key"] == "xkeysib-synthetic-test-key-000"
        body = json.loads(request.content.decode("utf-8"))
        assert body["to"][0]["email"] == "allowed.demo@example.invalid"
        assert body["headers"]["X-CareLoop-Idempotency-Key"] == "email:booking_confirmed:demo-001"
        return httpx.Response(201, json={"messageId": "<20261212.demo@smtp-relay.mailin.fr>"})

    settings = Settings(
        email_enabled=True,
        brevo_api_key="xkeysib-synthetic-test-key-000",
        email_from_address="noreply@careloop.invalid",
        email_from_name="CareLoop AI Test",
        email_test_mode=True,
        email_allowed_recipients="allowed.demo@example.invalid",
    )

    with httpx.Client(transport=httpx.MockTransport(handler_201)) as client:
        adapter = BrevoEmailAdapter(settings=settings, http_client=client)
        res = adapter.send_email(_sample_payload("allowed.demo@example.invalid"))
        # CRITICAL HONESTY CHECK: HTTP 201 is provider_accepted, NEVER confirmed delivered
        assert res.outcome == "provider_accepted"
        assert res.outcome != "delivered"
        assert res.http_status == 201
        assert res.provider_message_id == "<20261212.demo@smtp-relay.mailin.fr>"
        assert len(captured_requests) == 1

    # Timeout -> uncertain (never blindly marked failed or sent)
    def handler_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout", request=request)

    with httpx.Client(transport=httpx.MockTransport(handler_timeout)) as client:
        adapter = BrevoEmailAdapter(settings=settings, http_client=client)
        res_to = adapter.send_email(_sample_payload("allowed.demo@example.invalid"))
        assert res_to.outcome == "uncertain"
        assert res_to.retryable is True
        assert res_to.error_code == "provider_timeout"

    # HTTP 503 -> retryable failed
    def handler_503(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "service unavailable"})

    with httpx.Client(transport=httpx.MockTransport(handler_503)) as client:
        adapter = BrevoEmailAdapter(settings=settings, http_client=client)
        res_503 = adapter.send_email(_sample_payload("allowed.demo@example.invalid"))
        assert res_503.outcome == "failed"
        assert res_503.retryable is True
        assert res_503.http_status == 503


def test_multilingual_email_templates_data_minimization_and_validation():
    for lang in ("en-IN", "hi-IN", "kn-IN"):
        for ntype in (
            "booking_confirmed",
            "booking_rescheduled",
            "booking_cancelled",
            "appointment_reminder",
            "revisit_reminder_3d",
            "lab_report_ready",
            "callback_update",
        ):
            rendered = render_transactional_email(
                notification_type=ntype,
                language_code=lang,
                reference="REF-SYN-100",
                clinic_name="CareLoop Demo Clinic",
                slot_ist="2026-12-15 10:30 IST",
                portal_url="https://careloop-demo.example.invalid",
            )
            assert "REF-SYN-100" in rendered.subject
            assert "https://careloop-demo.example.invalid" in rendered.body_text
            # Ensure no sensitive clinical or credential keywords leak into generated template values
            assert "HbA1c" not in rendered.body_text
            assert "password" not in rendered.body_text.lower()

    # Staff alert template
    staff_alert = render_transactional_email(
        notification_type="staff_urgent_handoff",
        language_code="en-IN",
        reference="HO-999",
        clinic_name="CareLoop Demo Clinic",
        portal_url="https://careloop-demo.example.invalid",
        queue_label="Clinical Assistance",
    )
    assert "HO-999" in staff_alert.subject
    assert "/staff" in staff_alert.body_text

    # Email validation & masking
    assert validate_email_format("  Aarav.Demo@Example.Invalid ") == "aarav.demo@example.invalid"
    assert mask_email_address("aarav.demo@example.invalid") == "aa***@example.invalid"
    with pytest.raises(HTTPException) as exc:
        validate_email_format("not-an-email")
    assert exc.value.status_code == 422


def test_phase95_trusted_portal_url_and_responsive_html_templates():
    # Hosted/production environments MUST enforce HTTPS and reject localhost HTTP or javascript:
    assert resolve_trusted_portal_url("http://127.0.0.1:5173", app_env="production") == DEFAULT_TRUSTED_PORTAL_URL
    assert resolve_trusted_portal_url("http://localhost:5173", app_env="production") == DEFAULT_TRUSTED_PORTAL_URL
    assert resolve_trusted_portal_url("javascript:alert(1)", app_env="development") == DEFAULT_TRUSTED_PORTAL_URL
    assert resolve_trusted_portal_url("http://127.0.0.1:5173", app_env="development") == "http://127.0.0.1:5173"
    assert (
        resolve_trusted_portal_url("https://careloop-ai-frontend.onrender.com/", app_env="production")
        == "https://careloop-ai-frontend.onrender.com"
    )

    for lang in ("en-IN", "hi-IN", "kn-IN"):
        rendered = render_transactional_email(
            notification_type="booking_confirmed",
            language_code=lang,
            reference="APT-DEMO-95",
            clinic_name="CareLoop Central Clinic",
            slot_ist="20-12-2026 10:30 AM IST",
            portal_url="http://127.0.0.1:5173",
            app_env="production",
        )
        assert "max-width:600px" in rendered.body_html
        assert DEFAULT_TRUSTED_PORTAL_URL in rendered.body_html
        assert "#email-preferences" in rendered.body_html
        assert "127.0.0.1" not in rendered.body_html

