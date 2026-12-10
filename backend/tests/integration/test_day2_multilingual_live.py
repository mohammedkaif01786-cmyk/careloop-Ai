"""Live PostgreSQL database-backed end-to-end journeys for en-IN, hi-IN, and kn-IN (with safe ur-IN fallback check)."""

from __future__ import annotations

import secrets
from typing import Any, Dict, List
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import conversation as conv_api
from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.main import app
from app.schemas.nlu import GeminiNLUResponse
from app.services import conversation_service


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping live multilingual journey tests.")
    return settings.database_url


def _cleanup(db_url: str, *, session_ids: List[str], patient_ids: List[str]) -> None:
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)
    with psycopg.connect(db_url, **kw) as conn:
        with conn.cursor() as cur:
            for sid in session_ids:
                cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sid,))
                cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sid}:%",))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sid, sid))
                cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sid,))
            for pid in patient_ids:
                cur.execute("DELETE FROM appointments WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patients WHERE id = %s", (pid,))
        conn.commit()


@pytest.mark.parametrize(
    ("locale", "consent_msg", "demo_msg", "expected_name", "dept_msg", "emerg_msg"),
    [
        (
            "en-IN",
            "Yes, I consent",
            "My name is Arjun Demo DOB fifteenth June two thousand two phone 9900007721",
            "Arjun Demo",
            "Cardiology tomorrow",
            "I have severe chest pain",
        ),
        (
            "hi-IN",
            "हाँ मैं सहमत हूँ",
            "मेरा नाम अर्जुन डेमो है १५ जून २००२ फ़ोन 9900007722",
            "अर्जुन डेमो",
            "मुझे हृदय रोग विभाग चाहिए",
            "मुझे सीने में दर्द है",
        ),
        (
            "kn-IN",
            "ಹೌದು ನಾನು ಒಪ್ಪುತ್ತೇನೆ",
            "ನನ್ನ ಹೆಸರು ಅರ್ಜುನ್ ಡೆಮೋ ೧೫ ಜೂನ್ ೨೦೦೨ ಫೋನ್ 9900007723",
            "ಅರ್ಜುನ್ ಡೆಮೋ",
            "ಕಾರ್ಡಿಯಾಲಜಿ ವಿಭಾಗ ಬೇಕು",
            "ನನಗೆ ಎದೆ ನೋವು ಇದೆ",
        ),
    ],
)
def test_live_multilingual_verified_booking_and_emergency_lock(
    monkeypatch,
    locale: str,
    consent_msg: str,
    demo_msg: str,
    expected_name: str,
    dept_msg: str,
    emerg_msg: str,
) -> None:
    """Verify full DB-backed consent -> reg -> confirm -> slot -> verified booking -> 112 lock per language."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    def _quota_exhausted_nlu(**_kwargs: Any) -> GeminiNLUResponse:
        return GeminiNLUResponse(
            ok=False,
            status="quota_exhausted",
            model_used="fixture-429",
            error_detail="Simulated 429 quota exhaustion",
        )

    def _patched_turn(**kwargs: Any):
        kwargs["nlu_callable"] = _quota_exhausted_nlu
        return conversation_service.process_conversation_turn(**kwargs)

    monkeypatch.setattr(conv_api, "process_conversation_turn", _patched_turn)

    try:
        with TestClient(app) as client:
            sess = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid = sess["session_id"]
            token = sess["session_token"]
            created_sessions.append(sid)
            headers = lambda: {"X-Session-Token": token, "Idempotency-Key": f"ml-{locale}-{secrets.token_hex(6)}"}

            # 1. Grant consent in selected language
            r_consent = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": consent_msg,
                    "input_channel": "voice",
                    "preferred_language": locale,
                },
            )
            assert r_consent.status_code == 200
            assert r_consent.json()["response_language"] == locale
            assert r_consent.json()["session_state"]["consent_status"] == "granted"
            if locale == "hi-IN":
                assert "सहमति" in r_consent.json()["assistant_message"] or "नाम" in r_consent.json()["assistant_message"]
            elif locale == "kn-IN":
                assert "ಹೆಸರು" in r_consent.json()["assistant_message"] or "ಸಮ್ಮತಿ" in r_consent.json()["assistant_message"]

            # 2. Local demographic collection (preserving native name verbatim & ISO DOB)
            r_demo = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": demo_msg,
                    "input_channel": "voice",
                    "preferred_language": locale,
                },
            )
            assert r_demo.status_code == 200
            demo_body = r_demo.json()
            assert demo_body["collected_fields"]["full_name"] == expected_name
            assert demo_body["collected_fields"]["dob"] == "2002-06-15"
            assert demo_body["session_state"]["workflow_stage"] == "REGISTRATION_CONFIRMATION"
            reg_conf = demo_body["pending_confirmation"]
            assert reg_conf and reg_conf["confirmation_token"]
            if locale == "hi-IN":
                assert "पुष्टि" in demo_body["assistant_message"]
                assert "synthetic" not in demo_body["assistant_message"].lower()
            elif locale == "kn-IN":
                assert "ದೃಢೀಕರಿಸಿ" in demo_body["assistant_message"]
                assert "synthetic" not in demo_body["assistant_message"].lower()

            # 3. Explicit registration confirmation
            r_reg_confirm = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "input_channel": "text",
                    "preferred_language": locale,
                    "confirmation_token": reg_conf["confirmation_token"],
                    "confirm_decision": "confirm",
                },
            )
            assert r_reg_confirm.status_code == 200
            reg_body = r_reg_confirm.json()
            assert reg_body["response_language"] == locale
            if locale == "hi-IN":
                assert "पंजीकरण" in reg_body["assistant_message"]
                assert "synthetic" not in reg_body["assistant_message"].lower()
            elif locale == "kn-IN":
                assert "ನೋಂದಣಿ" in reg_body["assistant_message"]
                assert "synthetic" not in reg_body["assistant_message"].lower()
            pid = reg_body["session_state"]["patient_id"]
            assert pid is not None
            created_patients.append(pid)

            # 4. Department selection -> real PostgreSQL availability
            r_dept = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": dept_msg,
                    "input_channel": "voice",
                    "preferred_language": locale,
                },
            )
            assert r_dept.status_code == 200
            dept_body = r_dept.json()
            if locale == "hi-IN":
                assert "स्लॉट" in dept_body["assistant_message"] or "विभाग" in dept_body["assistant_message"]
                assert "Asia/Kolkata" not in dept_body["assistant_message"]
            elif locale == "kn-IN":
                assert "ಸ್ಲಾಟ್" in dept_body["assistant_message"] or "ವಿಭಾಗ" in dept_body["assistant_message"]
                assert "Asia/Kolkata" not in dept_body["assistant_message"]
            slots = dept_body["available_slots"]
            assert len(slots) >= 1, f"Expected open Cardiology slots for {locale}"
            chosen_slot_id = slots[0]["schedule_slot_id"]

            # 5. Select slot -> pending booking confirmation
            r_slot = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": "Select slot",
                    "input_channel": "text",
                    "preferred_language": locale,
                    "selected_schedule_slot_id": chosen_slot_id,
                },
            )
            assert r_slot.status_code == 200
            slot_body = r_slot.json()
            book_conf = slot_body["pending_confirmation"]
            assert book_conf and book_conf["confirmation_token"]
            if locale == "hi-IN":
                assert "पुष्टि" in slot_body["assistant_message"]
                assert "synthetic" not in slot_body["assistant_message"].lower()
            elif locale == "kn-IN":
                assert "ದೃಢೀಕರಿಸಿ" in slot_body["assistant_message"]
                assert "synthetic" not in slot_body["assistant_message"].lower()

            # 6. Explicit click confirmation -> atomic DB commit & post-commit verification
            r_book = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "input_channel": "text",
                    "preferred_language": locale,
                    "confirmation_token": book_conf["confirmation_token"],
                    "confirm_decision": "confirm",
                },
            )
            assert r_book.status_code == 200
            book_body = r_book.json()
            assert book_body["response_language"] == locale
            if locale == "hi-IN":
                assert "अपॉइंटमेंट" in book_body["assistant_message"] and "सत्यापित" in book_body["assistant_message"]
                assert "synthetic" not in book_body["assistant_message"].lower()
            elif locale == "kn-IN":
                assert "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್" in book_body["assistant_message"] and (
                    "ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ" in book_body["assistant_message"]
                    or "ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ" in book_body["assistant_message"]
                )
                assert "synthetic" not in book_body["assistant_message"].lower()
            b_status = book_body["booking_verification_status"]
            assert b_status["verified_post_commit"] is True
            assert b_status["status"] == "verified"
            appt_id = b_status["appointment_id"]
            assert appt_id

            # Verify exactly 1 committed appointment in PostgreSQL
            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT count(*) FROM appointments WHERE source_session_id = %s",
                        (sid,),
                    )
                    assert cur.fetchone()[0] == 1

            # 7. Localized emergency safety post-booking preserves appointment & activates 112 lock
            r_emerg = client.post(
                "/api/v1/conversation/turn",
                headers=headers(),
                json={
                    "session_id": sid,
                    "message": emerg_msg,
                    "input_channel": "voice",
                    "preferred_language": locale,
                },
            )
            assert r_emerg.status_code == 200
            emerg_body = r_emerg.json()
            assert emerg_body["safety_status"]["emergency_guidance_shown"] is True
            assert emerg_body["safety_status"]["is_locked_clinical"] is True
            assert "112" in (emerg_body["safety_status"]["guidance_message"] or emerg_body["assistant_message"])

            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT status FROM appointments WHERE id = %s", (appt_id,))
                    row = cur.fetchone()
                    assert row is not None and row[0] == "confirmed"
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_live_unsupported_urdu_locale_falls_back_to_english() -> None:
    """Verify unsupported ur-IN requests and en-IN/hi-IN/kn-IN switches preserve session state."""
    db_url = _require_live_db()
    created_sessions: List[str] = []

    try:
        with TestClient(app) as client:
            sess = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid = sess["session_id"]
            token = sess["session_token"]
            created_sessions.append(sid)
            mk_headers = lambda: {
                "X-Session-Token": token,
                "Idempotency-Key": f"idem-{uuid4().hex}",
            }

            # 1. Start in Hindi and collect partial demographics
            r_consent = client.post(
                "/api/v1/conversation/turn",
                headers=mk_headers(),
                json={
                    "session_id": sid,
                    "message": "हाँ मैं सहमत हूँ",
                    "input_channel": "voice",
                    "preferred_language": "hi-IN",
                },
            )
            assert r_consent.status_code == 200
            assert r_consent.json()["response_language"] == "hi-IN"

            r_name = client.post(
                "/api/v1/conversation/turn",
                headers=mk_headers(),
                json={
                    "session_id": sid,
                    "message": "मेरा नाम अर्जुन डेमो है",
                    "input_channel": "voice",
                    "preferred_language": "hi-IN",
                },
            )
            assert r_name.status_code == 200
            assert r_name.json()["collected_fields"]["full_name"] == "अर्जुन डेमो"

            # 2. Switch mid-session to Kannada -> collected full_name and consent must remain intact
            r_kn = client.post(
                "/api/v1/conversation/turn",
                headers=mk_headers(),
                json={
                    "session_id": sid,
                    "message": "ನನ್ನ ಹುಟ್ಟಿದ ದಿನಾಂಕ 15-06-2002",
                    "input_channel": "voice",
                    "preferred_language": "kn-IN",
                },
            )
            assert r_kn.status_code == 200
            kn_body = r_kn.json()
            assert kn_body["response_language"] == "kn-IN"
            assert kn_body["collected_fields"]["full_name"] == "अर्जुन डेमो"
            assert kn_body["collected_fields"]["dob"] == "2002-06-15"

            # 3. Legacy/unsupported ur-IN turn falls back to English without losing patient data
            r_ur = client.post(
                "/api/v1/conversation/turn",
                headers=mk_headers(),
                json={
                    "session_id": sid,
                    "message": "repeat",
                    "input_channel": "voice",
                    "preferred_language": "ur-IN",
                },
            )
            assert r_ur.status_code == 200
            ur_body = r_ur.json()
            assert ur_body["response_language"] == "en-IN"
            assert ur_body["session_state"]["consent_status"] == "granted"
            assert ur_body["collected_fields"]["full_name"] == "अर्जुन डेमो"
            assert ur_body["collected_fields"]["dob"] == "2002-06-15"
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=[])
