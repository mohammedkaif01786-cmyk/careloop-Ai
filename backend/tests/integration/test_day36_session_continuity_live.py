"""Day 3.6 Phase 1 Live Integration Tests: Session Continuity, Language Switch, and Expired Session Guards."""

from __future__ import annotations

import secrets
from typing import Any, Dict, List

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
        pytest.skip("Live DATABASE_URL not configured; skipping Day 3.6 Phase 1 integration tests.")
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


def test_day36_phase1_hindi_reg_conflict_kannada_switch_booking_and_refresh(monkeypatch) -> None:
    """Reproduce and verify Phase 1 fix:
    1) Duplicate registration 409 resets fsm_state='REGISTERING' and clears pending_action;
       switching to Kannada & asking for Cardiology NEVER returns slots before patient_id exists.
    2) Fresh Hindi registration -> Kannada language switch -> Cardiology slots -> browser refresh
       restores slots cleanly -> explicit Kannada confirmation -> verified DB booking -> refresh recovery
       and expired-session 401 rejection.
    """
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    def _no_ai_nlu(**_kwargs: Any) -> GeminiNLUResponse:
        return GeminiNLUResponse(
            ok=False,
            status="quota_exhausted",
            model_used="fixture-deterministic",
            error_detail="Deterministic Phase 1 route",
        )

    def _patched_turn(**kwargs: Any):
        kwargs["nlu_callable"] = _no_ai_nlu
        return conversation_service.process_conversation_turn(**kwargs)

    monkeypatch.setattr(conv_api, "process_conversation_turn", _patched_turn)

    unique_phone = f"+9198{secrets.randbelow(90000000) + 10000000}"

    try:
        with TestClient(app) as client:
            # Seed existing patient directly in a first session so session 2 collides on confirm
            s1 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid1, tok1 = s1["session_id"], s1["session_token"]
            created_sessions.append(sid1)
            h1 = lambda: {"X-Session-Token": tok1, "Idempotency-Key": f"p1s1-{secrets.token_hex(6)}"}

            assert client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Yes, I consent",
                    "preferred_language": "en-IN",
                },
            ).status_code == 200
            r1_prop = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Submitted",
                    "preferred_language": "en-IN",
                    "registration_data": {
                        "full_name": "Kavya Continuity",
                        "dob": "1999-07-14",
                        "phone": unique_phone,
                    },
                },
            )
            assert r1_prop.status_code == 200
            reg1_tok = r1_prop.json()["pending_confirmation"]["confirmation_token"]
            r1_conf = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Confirm",
                    "confirmation_token": reg1_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "en-IN",
                },
            )
            assert r1_conf.status_code == 200
            created_patients.append(r1_conf.json()["session_state"]["patient_id"])

            # Session 2: Hindi intake -> collides with duplicate_identity_protected (409)
            s2 = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid2, tok2 = s2["session_id"], s2["session_token"]
            created_sessions.append(sid2)
            h2 = lambda: {"X-Session-Token": tok2, "Idempotency-Key": f"p1s2-{secrets.token_hex(6)}"}

            client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "हाँ मैं सहमत हूँ",
                    "input_channel": "voice",
                    "preferred_language": "hi-IN",
                },
            )
            r_dup_prop = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "Submitted",
                    "preferred_language": "hi-IN",
                    "registration_data": {
                        "full_name": "Kavya Continuity",
                        "dob": "14-07-1999",
                        "phone": unique_phone,
                    },
                },
            )
            dup_tok = r_dup_prop.json()["pending_confirmation"]["confirmation_token"]
            r_dup_conf = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "पुष्टि करें",
                    "confirmation_token": dup_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "hi-IN",
                },
            )
            assert r_dup_conf.status_code == 409
            assert r_dup_conf.json()["detail"]["error"] == "duplicate_identity_protected"

            # Recover must show REGISTERING (NOT stuck CONFIRMING_REGISTRATION) and NO patient_id
            rec_after_409 = client.get(f"/api/v1/sessions/{sid2}/recover", headers={"X-Session-Token": tok2})
            assert rec_after_409.status_code == 200
            assert rec_after_409.json()["session"]["fsm_state"] == "REGISTERING"
            assert rec_after_409.json()["session"]["patient_id"] is None

            # Switch to Kannada & ask for Cardiology BEFORE registering -> MUST NOT expose slots or SLOT_SELECTION without patient_id!
            r_early_kn = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "ಕಾರ್ಡಿಯಾಲಜಿ ವಿಭಾಗ ಬೇಕು",
                    "preferred_language": "kn-IN",
                },
            )
            assert r_early_kn.status_code == 200
            early_body = r_early_kn.json()
            assert early_body["response_language"] == "kn-IN"
            assert early_body["session_state"]["patient_id"] is None
            assert early_body["session_state"]["workflow_stage"] in {"REGISTRATION", "REGISTRATION_CONFIRMATION"}
            assert early_body["available_slots"] == []

            # Now register fresh demo patient in Hindi -> confirm -> switch to Kannada -> Cardiology slots
            unique_phone_2 = f"+9197{secrets.randbelow(90000000) + 10000000}"
            r_reg2_prop = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "मेरा नाम दीपा शर्मा जन्म तिथि 08-04-2003 मोबाइल " + unique_phone_2,
                    "preferred_language": "hi-IN",
                },
            )
            assert r_reg2_prop.status_code == 200
            reg2_tok = r_reg2_prop.json()["pending_confirmation"]["confirmation_token"]
            r_reg2_conf = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "पुष्टि करें",
                    "confirmation_token": reg2_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "hi-IN",
                },
            )
            assert r_reg2_conf.status_code == 200
            created_patients.append(r_reg2_conf.json()["session_state"]["patient_id"])

            # Language switch to Kannada preserves registered session and fetches Cardiology availability
            r_kn_slots = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "ಕಾರ್ಡಿಯಾಲಜಿ ವಿಭಾಗ ಬೇಕು",
                    "preferred_language": "kn-IN",
                },
            )
            assert r_kn_slots.status_code == 200
            kn_slots_body = r_kn_slots.json()
            assert kn_slots_body["session_state"]["workflow_stage"] == "SLOT_SELECTION"
            assert len(kn_slots_body["available_slots"]) >= 1
            chosen_slot_id = kn_slots_body["available_slots"][0]["schedule_slot_id"]

            # Browser refresh during SLOT_SELECTION restores available_slots cleanly!
            rec_slots = client.get(f"/api/v1/sessions/{sid2}/recover", headers={"X-Session-Token": tok2})
            assert rec_slots.status_code == 200
            assert len(rec_slots.json()["available_slots"]) >= 1

            # Select slot & confirm in Kannada -> independently verified DB booking
            r_pick = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "ಈ ಸಮಯವನ್ನು ಆರಿಸಿ",
                    "selected_schedule_slot_id": chosen_slot_id,
                    "preferred_language": "kn-IN",
                },
            )
            assert r_pick.status_code == 200
            book_tok = r_pick.json()["pending_confirmation"]["confirmation_token"]

            r_book = client.post(
                "/api/v1/conversation/turn",
                headers=h2(),
                json={
                    "session_id": sid2,
                    "message": "ದೃಢೀಕರಿಸಿ",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "kn-IN",
                },
            )
            assert r_book.status_code == 200
            assert r_book.json()["booking_verification_status"]["verified_post_commit"] is True

            # Refresh after booking restores latest_recovery_operation (verified receipt)
            rec_booked = client.get(f"/api/v1/sessions/{sid2}/recover", headers={"X-Session-Token": tok2})
            assert rec_booked.status_code == 200
            assert rec_booked.json()["session"]["latest_recovery_operation"]["verified_post_commit"] is True

            # Expire session in DB -> protected turn and recover must reject cleanly with 401 session_expired
            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE conversation_sessions SET expires_at = now() - interval '5 minutes' WHERE id = %s",
                        (sid2,),
                    )
                conn.commit()

            r_exp = client.get(f"/api/v1/sessions/{sid2}/recover", headers={"X-Session-Token": tok2})
            assert r_exp.status_code == 401
            assert r_exp.json()["detail"]["error"] == "session_expired"
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)
