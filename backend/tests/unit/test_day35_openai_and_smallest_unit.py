"""Unit tests for Phase 2 & 3: OpenAI NLU, multi-provider router, Smallest.ai TTS/STT, and natural prompts."""

from __future__ import annotations

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.services import gemini_nlu, nlu_router, openai_nlu, voice_provider_service
from app.services.conversation_service import _format_patient_registration_prompt


def test_openai_nlu_privacy_redaction_and_error_classification(monkeypatch) -> None:
    """OpenAI NLU redacts PII, blocks secrets, parses strict JSON schema, and maps 401/429/timeout without retries."""
    openai_nlu.reset_openai_cooldown_for_tests()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-1234567890")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5-nano")
    get_settings.cache_clear()

    # 1. Secret blocking before any outbound HTTP call
    calls = []

    def _never_called(*_a, **_kw):
        calls.append(1)
        raise AssertionError("Must not call OpenAI when secret detected")

    r_sec = openai_nlu.extract_administrative_intent_openai(
        user_text="Here is AIzaSyFakeKeyValue1234567890 for cardiology",
        http_post=_never_called,
    )
    assert r_sec.ok is False and r_sec.status == "privacy_blocked" and not calls

    # 2. HTTP 401 invalid credentials -> mapped cleanly, single attempt
    def _post_401(*_a, **_kw):
        calls.append(1)
        return SimpleNamespace(status_code=401, text="invalid_api_key")

    r_401 = openai_nlu.extract_administrative_intent_openai(
        user_text="I want cardiology tomorrow morning",
        http_post=_post_401,
    )
    assert r_401.ok is False and r_401.status == "invalid_credentials" and len(calls) == 1

    # 3. HTTP 429 quota -> sets cooldown, mapped cleanly
    def _post_429(*_a, **_kw):
        return SimpleNamespace(status_code=429, text="insufficient_quota")

    r_429 = openai_nlu.extract_administrative_intent_openai(
        user_text="I want cardiology tomorrow morning",
        http_post=_post_429,
    )
    assert r_429.ok is False and r_429.status == "quota_exhausted"

    # 4. Timeout -> clean timeout status
    def _post_timeout(*_a, **_kw):
        raise httpx.ReadTimeout("timeout")

    r_to = openai_nlu.extract_administrative_intent_openai(
        user_text="I want cardiology tomorrow morning",
        http_post=_post_timeout,
    )
    assert r_to.ok is False and r_to.status == "timeout"

    # 5. Invalid schema -> rejected cleanly
    def _post_bad_schema(*_a, **_kw):
        body = {"choices": [{"message": {"content": json.dumps({"intent": "delete_everything"})}}]}
        return SimpleNamespace(status_code=200, json=lambda: body)

    r_bad = openai_nlu.extract_administrative_intent_openai(
        user_text="I want cardiology tomorrow morning",
        http_post=_post_bad_schema,
    )
    assert r_bad.ok is False and r_bad.status == "malformed_response"

    # 6. Valid structured response preserves redaction & extracts telemetry
    captured_payloads = []

    def _post_ok(_url, *, headers=None, json=None, timeout=None):
        captured_payloads.append(json)
        content = {
            "intent": "book_appointment",
            "extracted_fields": {
                "full_name": None,
                "dob": None,
                "phone": None,
                "email": None,
                "specialty": "Cardiology",
                "preferred_date_text": "tomorrow",
                "preferred_time_window": "morning",
                "reason": "Routine follow up",
                "consent_decision": None,
            },
            "clarification_required": False,
            "clarification_question": None,
            "proposed_next_step": "check_availability",
        }
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "model": "gpt-5-nano",
                "choices": [{"message": {"content": json_lib_dumps(content)}}],
                "usage": {"prompt_tokens": 90, "completion_tokens": 30, "total_tokens": 120},
            },
        )

    import json as _j
    json_lib_dumps = _j.dumps
    r_ok = openai_nlu.extract_administrative_intent_openai(
        user_text="Book cardiology tomorrow for Aarav Demo phone 9900007722 email aarav@example.invalid",
        collected_field_names=["consent"],
        http_post=_post_ok,
    )
    assert r_ok.ok is True and r_ok.provider == "openai" and r_ok.total_tokens == 120
    assert r_ok.proposal is not None and r_ok.proposal.extracted_fields.specialty == "Cardiology"
    sent_msg = str(captured_payloads[0])
    assert "9900007722" not in sent_msg and "aarav@example.invalid" not in sent_msg
    openai_nlu.reset_openai_cooldown_for_tests()
    get_settings.cache_clear()


def test_nlu_router_single_provider_and_no_double_spend(monkeypatch) -> None:
    """Router invokes only one paid provider per turn unless cross-provider fallback is explicitly enabled."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-1234567890")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyFakeTestKey1234567890")
    monkeypatch.setenv("PRIMARY_NLU_PROVIDER", "openai")
    monkeypatch.setenv("NLU_ALLOW_CROSS_PROVIDER_FALLBACK", "false")
    get_settings.cache_clear()

    counts = {"openai": 0, "gemini": 0}

    def _fail_openai(**_kw):
        counts["openai"] += 1
        return nlu_router.ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="quota_exhausted",
            model_used="gpt-5-nano",
        )

    def _ok_gemini(**_kw):
        counts["gemini"] += 1
        return nlu_router.ProviderNLUResponse(
            ok=True,
            provider="gemini",
            status="ok",
            model_used="gemini-3.5-flash",
        )

    monkeypatch.setattr(nlu_router, "extract_administrative_intent_openai", _fail_openai)
    monkeypatch.setattr(nlu_router, "extract_gemini_intent", _ok_gemini)

    # Default: cross_provider_fallback=False -> does NOT double-spend Gemini on OpenAI quota failure
    res_no_double = nlu_router.route_administrative_nlu(user_text="Book appointment tomorrow")
    assert res_no_double.ok is False and counts == {"openai": 1, "gemini": 0}

    # Explicit opt-in: falls back once to Gemini
    res_opt = nlu_router.route_administrative_nlu(
        user_text="Book appointment tomorrow",
        allow_cross_provider_fallback=True,
    )
    assert res_opt.ok is True and counts == {"openai": 2, "gemini": 1}

    # Primary=gemini_only -> calls Gemini only
    res_gem = nlu_router.route_administrative_nlu(
        user_text="Book appointment tomorrow",
        primary_provider="gemini_only",
    )
    assert res_gem.provider == "gemini" and counts["gemini"] == 2
    get_settings.cache_clear()


def test_smallest_tts_sanitization_cooldown_and_stt_consent_guard(monkeypatch) -> None:
    """Voice provider strips UUIDs/PII, trips cooldown on 401/429, and rejects unconsented STT."""
    voice_provider_service.reset_smallest_cooldown_for_tests()
    cleaned = voice_provider_service.sanitize_text_for_tts(
        "Appointment a3dedd24-9c63-457a-8ceb-dcfe5671d586 for SYN-ABC123 confirmed; copy sent to aarav@example.invalid"
    )
    assert "a3dedd24" not in cleaned and "SYN-ABC123" not in cleaned and "aarav@example.invalid" not in cleaned

    monkeypatch.setenv("SMALLEST_API_KEY", "sm-test-key-123456")
    get_settings.cache_clear()

    # STT HTTP 402 trips cooldown -> 503
    with pytest.raises(HTTPException) as exc:
        voice_provider_service.transcribe_smallest_pulse(
            audio_bytes=b"RIFF" + b"\x00" * 100,
            locale="hi-IN",
            http_post=lambda *_a, **_kw: SimpleNamespace(status_code=402, text="credits exhausted"),
        )
    assert exc.value.status_code == 503
    assert voice_provider_service.get_voice_capabilities()["cooldown_active"] is True
    voice_provider_service.reset_smallest_cooldown_for_tests()

    # FastAPI endpoint rejects STT without granted session consent
    from app.api.v1 import voice as voice_api
    monkeypatch.setattr(
        voice_api,
        "validate_session_ownership",
        lambda sid, tok: {"id": sid, "consent_status": "pending", "is_locked_clinical": False},
    )
    client = TestClient(app)
    r_stt = client.post(
        f"/api/v1/voice/stt?session_id={uuid4()}&locale=en-IN",
        headers={"X-Session-Token": "tok", "Content-Type": "audio/wav"},
        content=b"RIFF" + b"\x00" * 120,
    )
    assert r_stt.status_code == 403 and r_stt.json()["detail"]["error"] == "consent_required_for_external_audio"

    # Clinically locked session rejects external STT (409)
    monkeypatch.setattr(
        voice_api,
        "validate_session_ownership",
        lambda sid, tok: {"id": sid, "consent_status": "granted", "is_locked_clinical": True},
    )
    r_locked = client.post(
        f"/api/v1/voice/stt?session_id={uuid4()}&locale=en-IN",
        headers={"X-Session-Token": "tok", "Content-Type": "audio/wav"},
        content=b"RIFF" + b"\x00" * 120,
    )
    assert r_locked.status_code == 409 and r_locked.json()["detail"]["error"] == "clinical_lock_active"

    # Consented unlocked session transcribes audio & flags 112 safety pre-screen without leaking API key
    monkeypatch.setattr(
        voice_api,
        "validate_session_ownership",
        lambda sid, tok: {"id": sid, "consent_status": "granted", "is_locked_clinical": False},
    )
    monkeypatch.setattr(
        voice_api,
        "transcribe_smallest_pulse",
        lambda *, audio_bytes, locale, content_type: {
            "transcript": "I have severe chest pain",
            "language": locale,
            "provider": "smallest_ai",
            "model": "pulse",
            "latency_ms": 42.0,
        },
    )
    r_ok = client.post(
        f"/api/v1/voice/stt?session_id={uuid4()}&locale=kn-IN",
        headers={"X-Session-Token": "tok", "Content-Type": "audio/wav"},
        content=b"RIFF" + b"\x00" * 200,
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["transcript"] == "I have severe chest pain"
    assert body["language"] == "kn-IN"
    assert body["requires_emergency_112"] is True
    assert "sm-test-key-123456" not in json.dumps(body)

    # Size & empty audio guards
    with pytest.raises(HTTPException) as exc_short:
        voice_provider_service.transcribe_smallest_pulse(audio_bytes=b"123", locale="en-IN")
    assert exc_short.value.status_code == 422

    with pytest.raises(HTTPException) as exc_big:
        voice_provider_service.transcribe_smallest_pulse(audio_bytes=b"\x00" * (2 * 1024 * 1024 + 1), locale="en-IN")
    assert exc_big.value.status_code == 413
    get_settings.cache_clear()


def test_natural_receptionist_context_aware_prompts() -> None:
    """Natural receptionist remembers previously collected registration fields without leaking keys."""
    p_dob = _format_patient_registration_prompt(
        ["dob", "phone"],
        [],
        lang="en-IN",
        collected_fields={"full_name": "Priya Demo"},
    )
    assert "full_name" not in p_dob and "dob" not in p_dob

    p_just_dob = _format_patient_registration_prompt(
        ["dob"],
        [],
        lang="en-IN",
        collected_fields={"full_name": "Priya Demo"},
    )
    assert "name noted" in p_just_dob.lower()

    p_just_phone = _format_patient_registration_prompt(
        ["phone"],
        [],
        lang="en-IN",
        collected_fields={"full_name": "Priya Demo", "dob": "1996-08-14"},
    )
    assert "name and date of birth" in p_just_phone.lower()
