"""Live PostgreSQL database-backed end-to-end journeys for en-IN, hi-IN, kn-IN, and ur-IN."""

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
        (
            "ur-IN",
            "جی ہاں میں رضامند ہوں",
            "میرا نام ارجن ڈیمو ہے ۱۵ جون ۲۰۰۲ فون 9900007724",
            "ارجن ڈیمو",
            "کارڈیالوجی شعبہ چاہیے",
            "مجھے سینے میں درد ہے",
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
            slots = r_dept.json()["available_slots"]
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
            book_conf = r_slot.json()["pending_confirmation"]
            assert book_conf and book_conf["confirmation_token"]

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
