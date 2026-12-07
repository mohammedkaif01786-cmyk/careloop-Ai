"""Controlled failure & recovery HTTP integration tests using isolated test-only hooks."""

from __future__ import annotations

import secrets
from typing import Any, List
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import conversation as conv_api
from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.main import app
from app.schemas.nlu import ExtractedNLUFields, GeminiNLUResponse, NLUExtractionPayload
from app.services import conversation_service
from app.services.booking_service import BookingTestHooks


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping controlled failure tests.")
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


def test_controlled_pre_intent_failure_lost_response_202_reconcile_and_lock_preservation(monkeypatch) -> None:
    """Verify 503 pre-intent failure, 202 lost-response recovery, 1-row reconciliation, and clinical lock preservation."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []
    orig_confirm_booking = conversation_service.confirm_and_execute_booking
    orig_process = conversation_service.process_conversation_turn

    def _fixture_nlu(*, user_text: str, **_kwargs: Any) -> GeminiNLUResponse:
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="fixture",
            proposal=NLUExtractionPayload(
                intent="book_appointment",
                extracted_fields=ExtractedNLUFields(
                    specialty="Primary Care" if "primary care" in user_text.lower() else None,
                    preferred_date_text="tomorrow" if "tomorrow" in user_text.lower() else None,
                    reason="Controlled failure test consultation",
                ),
                clarification_required=False,
                proposed_next_step="check_availability",
            ),
        )

    monkeypatch.setattr(
        conv_api,
        "process_conversation_turn",
        lambda **kw: orig_process(**kw, nlu_callable=_fixture_nlu),
    )

    try:
        with TestClient(app) as client:
            # 1. Session + Consent Decline -> Grant -> Invalid input -> Valid local registration
            s = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid, tok = s["session_id"], s["session_token"]
            created_sessions.append(sid)
            headers = {"X-Session-Token": tok}

            declined = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": "Decline consent"},
                headers={**headers, "Idempotency-Key": f"cdecl-{uuid4()}"},
            )
            assert declined.status_code == 200
            assert declined.json()["session_state"]["consent_status"] == "declined"

            granted = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": "Yes, I consent"},
                headers={**headers, "Idempotency-Key": f"cgrnt-{uuid4()}"},
            )
            assert granted.status_code == 200
            assert granted.json()["session_state"]["consent_status"] == "granted"

            suffix = secrets.token_hex(4)
            alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
            digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"

            # Invalid DOB + valid name -> rejects invalid date while preserving valid name
            bad_reg = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": f"Full name Ctrl Test {alpha}, DOB 31/02/2002"},
                headers={**headers, "Idempotency-Key": f"badreg-{uuid4()}"},
            ).json()
            assert bad_reg["session_state"]["workflow_stage"] == "REGISTRATION"
            assert bad_reg["collected_fields"]["full_name"] == f"Ctrl Test {alpha}"
            assert "dob" not in bad_reg["collected_fields"]
            assert bad_reg["nlu_status"] == "not_invoked_local_registration"

            reg_prop = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": f"DOB 15/06/2002 phone +91 99000 1{digits}"},
                headers={**headers, "Idempotency-Key": f"regp-{uuid4()}"},
            ).json()
            assert reg_prop["session_state"]["workflow_stage"] == "REGISTRATION_CONFIRMATION"
            reg_tok = reg_prop["pending_confirmation"]["confirmation_token"]

            reg_ok = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "confirmation_token": reg_tok,
                    "confirm_decision": "confirm",
                },
                headers={**headers, "Idempotency-Key": f"regok-{uuid4()}"},
            ).json()
            assert reg_ok["session_state"]["workflow_stage"] == "DEPARTMENT_SELECTION"
            created_patients.append(reg_ok["session_state"]["patient_id"])

            # 2. Availability & Booking Proposal (deterministic NLU fixture — zero Gemini quota used)
            avail = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": "Primary Care tomorrow"},
                headers={**headers, "Idempotency-Key": f"avail-{uuid4()}"},
            ).json()
            if not avail["available_slots"]:
                pytest.skip("No open Primary Care slots found for controlled failure test.")
            chosen = avail["available_slots"][-1]

            book_prop = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid,
                    "message": "Select slot",
                    "selected_schedule_slot_id": chosen["schedule_slot_id"],
                },
                headers={**headers, "Idempotency-Key": f"bkprop-{uuid4()}"},
            ).json()
            assert book_prop["session_state"]["workflow_stage"] == "BOOKING_CONFIRMATION"
            op_id = book_prop["pending_confirmation"]["operation_id"]
            book_tok = book_prop["pending_confirmation"]["confirmation_token"]

            # 3. Controlled failure BEFORE intent persistence -> 503, 0 appointments
            conversation_service.confirm_and_execute_booking = lambda sess, req, idempotency_key: orig_confirm_booking(
                sess,
                req,
                idempotency_key=idempotency_key,
                test_hooks=BookingTestHooks(fail_before_intent_persist=True),
            )
            pre_fail = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                },
                headers={**headers, "Idempotency-Key": f"prefail-{uuid4()}"},
            )
            assert pre_fail.status_code == 503
            assert pre_fail.json()["detail"]["recovery_pending"] is False

            # 4. Controlled lost response AFTER DB commit -> HTTP 202 recovery_pending=True
            conversation_service.confirm_and_execute_booking = lambda sess, req, idempotency_key: orig_confirm_booking(
                sess,
                req,
                idempotency_key=idempotency_key,
                test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
            )
            confirm_key = f"bkconfirm-{uuid4()}"
            lost_resp = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                },
                headers={**headers, "Idempotency-Key": confirm_key},
            )
            assert lost_resp.status_code == 202
            lost_body = lost_resp.json()
            assert lost_body["recovery_pending"] is True
            assert lost_body["booking_verification_status"]["status"] == "unknown"

            # Restore normal confirmation handler
            conversation_service.confirm_and_execute_booking = orig_confirm_booking

            # 5. Reconcile existing operation via GET /api/v1/bookings/operations/{op_id}
            rec = client.get(
                f"/api/v1/bookings/operations/{op_id}",
                params={"session_id": sid},
                headers=headers,
            )
            assert rec.status_code == 200
            rec_body = rec.json()
            assert rec_body["status"] == "verified"
            assert rec_body["verified_post_commit"] is True
            appt_id = rec_body["appointment_id"]
            assert appt_id is not None

            # Replaying the exact confirmation key returns cached 202 or reconciled single appointment (never creates a 2nd row)
            replay = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid,
                    "message": "Confirm",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                },
                headers={**headers, "Idempotency-Key": confirm_key},
            )
            assert replay.status_code in (200, 202)

            # Verify PostgreSQL contains EXACTLY ONE appointment for this operation
            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT id, status FROM appointments WHERE operation_id = %s", (op_id,))
                    rows = cur.fetchall()
            assert len(rows) == 1
            assert str(rows[0][0]) == appt_id
            assert rows[0][1] == "confirmed"

            # 6. Clinical escalation preserves committed appointment and blocks subsequent routine booking
            esc = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": "I have severe chest pain right now"},
                headers={**headers, "Idempotency-Key": f"esc-{uuid4()}"},
            ).json()
            assert esc["safety_status"]["emergency_guidance_code"] == "112"
            assert esc["safety_status"]["is_locked_clinical"] is True

            blocked = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid, "message": "Book Cardiology tomorrow"},
                headers={**headers, "Idempotency-Key": f"blk-{uuid4()}"},
            ).json()
            assert blocked["session_state"]["workflow_stage"] == "ESCALATED"
            assert blocked["nlu_status"] == "not_invoked_clinical_lock"

            rec_after_esc = client.get(
                f"/api/v1/bookings/operations/{op_id}",
                params={"session_id": sid},
                headers=headers,
            ).json()
            assert rec_after_esc["appointment_id"] == appt_id
            assert rec_after_esc["status"] == "verified"
    finally:
        conversation_service.confirm_and_execute_booking = orig_confirm_booking
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)
