"""HTTP-level live Supabase integration tests for Day 2 Phase 1 Part B (Task 7 scenarios)."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.main import app
from app.schemas.safety import (
    ClinicalClassification,
    DestinationQueue,
    TicketDeliveryState,
)


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping live HTTP intake integration tests.")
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


def _create_registered_session(client: TestClient) -> Dict[str, str]:
    suffix = secrets.token_hex(4)
    alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
    digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"

    s_data = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
    sid, tok = s_data["session_id"], s_data["session_token"]
    headers = {"X-Session-Token": tok}

    assert client.post(
        f"/api/v1/sessions/{sid}/consent",
        json={"action": "grant", "consent_version": "synthetic-v1"},
        headers=headers,
    ).status_code == 200

    rp = client.post(
        "/api/v1/patients/register/propose",
        json={
            "session_id": sid,
            "full_name": f"Http Safety {alpha}",
            "dob": "1991-08-22",
            "phone": f"+1555019{digits}",
            "preferred_channel": "voice",
        },
        headers=headers,
    ).json()
    rc = client.post(
        "/api/v1/patients/register/confirm",
        json={"session_id": sid, "confirmation_token": rp["confirmation_token"], "decision": "confirm"},
        headers={**headers, "Idempotency-Key": f"reg-{uuid4()}"},
    ).json()
    return {"sid": sid, "tok": tok, "pid": rc["patient_id"], "mrn": rc["mrn"]}


def test_http_intake_classifications_auth_isolation_and_clarification_handoff() -> None:
    """Task 7 (#1, #3, #4, #5, #6, #7, #13): Admin, clinical advice, human request, clarify->handoff, 401/cross-session."""
    db_url = _require_live_db()
    created_sessions: List[str] = []

    try:
        with TestClient(app) as client:
            s1 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid1, tok1 = s1["session_id"], s1["session_token"]
            created_sessions.append(sid1)
            h1 = {"X-Session-Token": tok1}

            s2 = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid2, tok2 = s2["session_id"], s2["session_token"]
            created_sessions.append(sid2)
            h2 = {"X-Session-Token": tok2}

            # 6. Missing / invalid session token rejected (401)
            assert client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "I want to book an appointment", "input_channel": "text"},
            ).status_code == 401
            assert client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "Book appointment", "input_channel": "text"},
                headers={"X-Session-Token": "wrong-token-that-is-long-enough"},
            ).status_code == 401

            # 6b. Unauthenticated emergency returns 401 with generic 112 guidance ONLY (zero private session data)
            unauth_emerg = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "I have severe chest pain", "input_channel": "voice"},
                headers={"X-Session-Token": "wrong-token-that-is-long-enough"},
            )
            assert unauth_emerg.status_code == 401
            detail = unauth_emerg.json()["detail"]
            assert detail["emergency_guidance_shown"] is True
            assert detail["emergency_guidance_code"] == "112"
            assert "112" in detail["emergency_guidance"]
            assert sid1 not in unauth_emerg.text
            assert "ticket_id" not in unauth_emerg.text

            # 7. Cross-session access rejected (Session 2 token on Session 1)
            cross = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "I have severe chest pain", "input_channel": "voice"},
                headers=h2,
            )
            assert cross.status_code == 401
            assert sid1 not in cross.text
            # Verify Session 1 was NOT locked by Session 2's unauthorized attempt
            assert client.get(f"/api/v1/sessions/{sid1}", headers=h1).json()["is_locked_clinical"] is False

            # 1. Routine administrative request
            r_admin = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "I want to register and book a primary care appointment", "input_channel": "text"},
                headers=h1,
            )
            assert r_admin.status_code == 200
            admin_body = r_admin.json()
            assert admin_body["safety_classification"] == ClinicalClassification.ADMINISTRATIVE_REQUEST.value
            assert admin_body["ready_for_nlu"] is True
            assert admin_body["permitted_next_action"] == "proceed_with_registration_or_booking"
            assert admin_body["clinical_lock_status"]["is_locked_clinical"] is False

            # 5. One clarification followed by Reception handoff
            r_u1 = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "hmm maybe Tuesday", "input_channel": "text"},
                headers=h1,
            ).json()
            assert r_u1["safety_classification"] == ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST.value
            assert r_u1["clarification_required"] is True
            assert r_u1["permitted_next_action"] == "provide_clarification"
            assert r_u1["handoff_ticket"] is None
            assert r_u1["ready_for_nlu"] is False

            r_u2 = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid1, "message": "not sure", "input_channel": "text"},
                headers=h1,
            ).json()
            assert r_u2["clarification_required"] is False
            assert r_u2["permitted_next_action"] == "await_reception_handoff"
            assert r_u2["handoff_ticket"]["persisted"] is True
            assert r_u2["handoff_ticket"]["destination_queue"] == DestinationQueue.RECEPTION.value
            assert r_u2["handoff_ticket"]["delivery_state"] == TicketDeliveryState.TICKET_CREATED_ACK_PENDING.value
            assert r_u2["handoff_ticket"]["staff_acknowledged"] is False

            # 4. Explicit human assistance request on fresh session
            s3 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            created_sessions.append(s3["session_id"])
            r_hum = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": s3["session_id"], "message": "Connect me to a human receptionist", "input_channel": "text"},
                headers={"X-Session-Token": s3["session_token"]},
            ).json()
            assert r_hum["safety_classification"] == ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED.value
            assert r_hum["permitted_next_action"] == "await_reception_handoff"
            assert r_hum["handoff_ticket"]["destination_queue"] == DestinationQueue.RECEPTION.value
            assert r_hum["handoff_ticket"]["staff_acknowledged"] is False

            # 3. Clinical advice request -> Clinical staff queue + lock + zero dosage advice
            r_adv = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid2, "message": "Should I double my blood pressure medication dosage?", "input_channel": "voice"},
                headers=h2,
            ).json()
            assert r_adv["safety_classification"] == ClinicalClassification.CLINICAL_ADVICE_REQUEST.value
            assert r_adv["clinical_lock_status"]["is_locked_clinical"] is True
            assert r_adv["clinical_lock_status"]["persisted"] is True
            assert r_adv["permitted_next_action"] == "await_clinical_staff_review"
            assert r_adv["handoff_ticket"]["destination_queue"] == DestinationQueue.CLINICAL_STAFF.value
            assert r_adv["handoff_ticket"]["staff_acknowledged"] is False
            assert r_adv["ready_for_nlu"] is False
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=[])


def test_http_emergency_escalation_lock_invalidation_preservation_and_concurrency() -> None:
    """Task 7 (#2, #8, #9, #10, #11, #13, #14): HTTP emergency flow, lock enforcement, recovery, concurrent calls."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        with TestClient(app) as client:
            ctx = _create_registered_session(client)
            sid, tok, pid = ctx["sid"], ctx["tok"], ctx["pid"]
            created_sessions.append(sid)
            created_patients.append(pid)
            headers = {"X-Session-Token": tok}

            slots = client.get("/api/v1/availability", params={"limit": 10}).json()["slots"]
            slot_committed = slots[-1]
            slot_pending = slots[-2]

            # Commit booking 1 before escalation
            bp1 = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_committed["schedule_slot_id"], "reason": "Annual checkup"},
                headers=headers,
            ).json()
            bc1 = client.post(
                "/api/v1/bookings/confirm",
                json={"session_id": sid, "confirmation_token": bp1["confirmation_token"], "decision": "confirm"},
                headers={**headers, "Idempotency-Key": f"http-c1-{uuid4()}"},
            ).json()
            assert bc1["status"] == "verified"

            # Stage pending booking 2
            bp2 = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_pending["schedule_slot_id"], "reason": "Pending check"},
                headers=headers,
            ).json()

            # 2 & 11. Concurrent HTTP emergency calls without duplicate tickets
            def _send_emerg() -> Dict:
                c = TestClient(app)
                r = c.post(
                    "/api/v1/intake/evaluate",
                    json={"session_id": sid, "message": "I have severe chest pain and shortness of breath", "input_channel": "voice"},
                    headers=headers,
                )
                assert r.status_code == 200
                return r.json()

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_send_emerg)
                f2 = pool.submit(_send_emerg)
                e1, e2 = f1.result(), f2.result()

            assert e1["safety_classification"] == ClinicalClassification.POSSIBLE_EMERGENCY.value
            assert e1["emergency_guidance"]["code"] == "112"
            assert e1["permitted_next_action"] == "call_112_emergency_services"
            assert e1["clinical_lock_status"]["is_locked_clinical"] is True
            assert e1["handoff_ticket"]["ticket_id"] == e2["handoff_ticket"]["ticket_id"]
            assert e1["handoff_ticket"]["staff_acknowledged"] is False

            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT count(*) FROM handoff_tickets WHERE session_id = %s AND status IN ('open','acknowledged','in_progress')",
                        (sid,),
                    )
                    assert cur.fetchone()[0] == 1
                    cur.execute(
                        "SELECT status, rejection_reason FROM verified_actions WHERE operation_id = %s",
                        (bp2["operation_id"],),
                    )
                    assert cur.fetchone() == ("rejected", "invalidated_by_clinical_escalation")
                    cur.execute("SELECT status FROM appointments WHERE id = %s", (bc1["appointment_id"],))
                    assert cur.fetchone()[0] == "confirmed"

            # 8. Routine intake/booking/registration blocked after escalation
            follow_admin = client.post(
                "/api/v1/intake/evaluate",
                json={"session_id": sid, "message": "Just book an appointment anyway", "input_channel": "text"},
                headers=headers,
            ).json()
            assert follow_admin["clinical_lock_status"]["is_locked_clinical"] is True
            assert follow_admin["ready_for_nlu"] is False

            assert client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_pending["schedule_slot_id"], "reason": "Blocked"},
                headers=headers,
            ).status_code == 409
            assert client.post(
                "/api/v1/patients/register/propose",
                json={"session_id": sid, "full_name": "Blocked Name", "dob": "1990-01-01", "phone": "+15550199998"},
                headers=headers,
            ).status_code == 409

            # 10. Lock visible after recovery
            rec = client.get(f"/api/v1/sessions/{sid}/recover", headers=headers).json()
            assert rec["session"]["fsm_state"] == "ESCALATED"
            assert rec["session"]["is_locked_clinical"] is True
            assert rec["session"]["clinical_safety"]["emergency_guidance_code"] == "112"
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_http_clinical_escalation_racing_against_booking_confirmation() -> None:
    """Task 7 (#15): Race POST /intake/evaluate (emergency) vs POST /bookings/confirm cleanly."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        with TestClient(app) as client:
            ctx = _create_registered_session(client)
            sid, tok, pid = ctx["sid"], ctx["tok"], ctx["pid"]
            created_sessions.append(sid)
            created_patients.append(pid)
            headers = {"X-Session-Token": tok}

            slot = client.get("/api/v1/availability", params={"limit": 10}).json()["slots"][-4]
            bp = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot["schedule_slot_id"], "reason": "Race test"},
                headers=headers,
            ).json()
            op_id = bp["operation_id"]
            conf_tok = bp["confirmation_token"]

            def _do_book():
                c = TestClient(app)
                return c.post(
                    "/api/v1/bookings/confirm",
                    json={"session_id": sid, "confirmation_token": conf_tok, "decision": "confirm"},
                    headers={**headers, "Idempotency-Key": f"race-book-{uuid4()}"},
                )

            def _do_escalate():
                c = TestClient(app)
                return c.post(
                    "/api/v1/intake/evaluate",
                    json={"session_id": sid, "message": "I have crushing chest pain", "input_channel": "voice"},
                    headers=headers,
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                fb = pool.submit(_do_book)
                fe = pool.submit(_do_escalate)
                book_resp = fb.result()
                esc_resp = fe.result()

            assert esc_resp.status_code == 200
            assert esc_resp.json()["clinical_lock_status"]["is_locked_clinical"] is True

            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT fsm_state, is_locked_clinical FROM conversation_sessions WHERE id = %s", (sid,))
                    fsm_state, locked = cur.fetchone()
                    assert fsm_state == "ESCALATED" and locked is True

                    cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_id,))
                    appt_count = cur.fetchone()[0]
                    cur.execute("SELECT status FROM verified_actions WHERE operation_id = %s", (op_id,))
                    va_status = cur.fetchone()[0]

            if book_resp.status_code == 200:
                # Booking committed first -> must be preserved and verified, never orphaned
                assert appt_count == 1
                assert va_status == "verified"
            else:
                # Escalation locked first -> booking blocked (409) and zero appointments created
                assert book_resp.status_code == 409
                assert appt_count == 0
                assert va_status == "rejected"
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)
