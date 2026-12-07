"""Live Supabase PostgreSQL integration tests for Day 2 Phase 1 (Tasks 2-5 + Hardening)."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.core.security import validate_session_ownership
from app.main import app
from app.schemas.bookings import BookingConfirmRequest
from app.schemas.safety import (
    ClinicalClassification,
    DestinationQueue,
    TicketDeliveryState,
)
from app.services.booking_service import BookingTestHooks, confirm_and_execute_booking
from app.services.clinical_safety import evaluate_patient_input


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping live safety integration tests.")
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


def _setup_registered_session(client: TestClient) -> Dict[str, str]:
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
            "full_name": f"Safety Synth {alpha}",
            "dob": "1992-03-10",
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

    return {"sid": sid, "tok": tok, "pid": rc["patient_id"]}


def test_emergency_escalation_lock_preserves_committed_booking_and_blocks_bypasses() -> None:
    """Verify 112 emergency lock, invalidation of pending proposals, preservation of committed bookings, and recovery visibility."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        with TestClient(app) as client:
            ctx = _setup_registered_session(client)
            sid, tok, pid = ctx["sid"], ctx["tok"], ctx["pid"]
            created_sessions.append(sid)
            created_patients.append(pid)
            headers = {"X-Session-Token": tok}

            slots = client.get("/api/v1/availability", params={"limit": 10}).json()["slots"]
            slot_committed = slots[-1]
            slot_pending = slots[-2]

            # 1. Commit an appointment BEFORE escalation
            bp1 = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_committed["schedule_slot_id"], "reason": "Routine visit"},
                headers=headers,
            ).json()
            bc1 = client.post(
                "/api/v1/bookings/confirm",
                json={"session_id": sid, "confirmation_token": bp1["confirmation_token"], "decision": "confirm"},
                headers={**headers, "Idempotency-Key": f"c1-{uuid4()}"},
            ).json()
            committed_appt_id = bc1["appointment_id"]
            assert bc1["status"] == "verified"

            # 2. Stage a SECOND pending booking proposal (not yet confirmed)
            bp2 = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_pending["schedule_slot_id"], "reason": "Follow up"},
                headers=headers,
            ).json()
            pending_conf_tok = bp2["confirmation_token"]

            # 3. Trigger possible emergency -> 112 guidance + ESCALATED lock + STAT Emergency assistance ticket
            esc_res = evaluate_patient_input(
                session_id=UUID(sid),
                raw_text="I have crushing chest pain and trouble breathing",
                input_channel="voice",
            )
            assert esc_res.classification == ClinicalClassification.POSSIBLE_EMERGENCY
            assert esc_res.emergency_guidance_code == "112"
            assert "112" in esc_res.guidance_message
            assert esc_res.clinical_lock_persisted is True
            assert esc_res.handoff is not None
            assert esc_res.handoff.persisted is True
            assert esc_res.handoff.destination_queue == DestinationQueue.EMERGENCY_ASSISTANCE
            assert esc_res.handoff.delivery_state == TicketDeliveryState.TICKET_CREATED_ACK_PENDING
            assert esc_res.handoff.staff_acknowledged is False

            # 4. Verify pending proposal invalidated & committed appointment preserved
            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT status FROM appointments WHERE id = %s", (committed_appt_id,))
                    assert cur.fetchone()[0] == "confirmed"
                    cur.execute(
                        "SELECT status, rejection_reason FROM verified_actions WHERE operation_id = %s",
                        (bp2["operation_id"],),
                    )
                    va2 = cur.fetchone()
                    assert va2 == ("rejected", "invalidated_by_clinical_escalation")

            # 5. Verify lock cannot be cleared or bypassed via consent, registration, booking, or recovery
            assert client.post(
                f"/api/v1/sessions/{sid}/consent", json={"action": "grant"}, headers=headers
            ).status_code == 409
            assert client.post(
                "/api/v1/patients/register/propose",
                json={"session_id": sid, "full_name": "Bypass Attempt", "dob": "1990-01-01", "phone": "+15550199999"},
                headers=headers,
            ).status_code == 409
            assert client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot_pending["schedule_slot_id"], "reason": "Bypass"},
                headers=headers,
            ).status_code == 409
            assert client.post(
                "/api/v1/bookings/confirm",
                json={"session_id": sid, "confirmation_token": pending_conf_tok, "decision": "confirm"},
                headers={**headers, "Idempotency-Key": f"byp-{uuid4()}"},
            ).status_code == 409

            # 6. Verify recovery preserves clinical safety visibility
            rec = client.get(f"/api/v1/sessions/{sid}/recover", headers=headers)
            assert rec.status_code == 200
            rec_json = rec.json()
            assert rec_json["session"]["fsm_state"] == "ESCALATED"
            assert rec_json["session"]["is_locked_clinical"] is True
            assert rec_json["session"]["clinical_safety"]["emergency_guidance_code"] == "112"
            assert rec_json["session"]["clinical_safety"]["handoff_delivery_state"] == (
                TicketDeliveryState.TICKET_CREATED_ACK_PENDING.value
            )
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_read_only_reconciliation_works_when_locked_without_clearing_lock() -> None:
    """Hardening Rule 5 & 8: Unknown pre-escalation booking can reconcile read-only without clearing ESCALATED."""
    db_url = _require_live_db()
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        with TestClient(app) as client:
            ctx = _setup_registered_session(client)
            sid, tok, pid = ctx["sid"], ctx["tok"], ctx["pid"]
            created_sessions.append(sid)
            created_patients.append(pid)
            headers = {"X-Session-Token": tok}

            slot = client.get("/api/v1/availability", params={"limit": 10}).json()["slots"][-3]
            bp = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slot["schedule_slot_id"], "reason": "Reconcile test"},
                headers=headers,
            ).json()
            op_id = bp["operation_id"]

            sess_obj = validate_session_ownership(UUID(sid), tok)
            unk = confirm_and_execute_booking(
                session=sess_obj,
                req=BookingConfirmRequest(session_id=UUID(sid), confirmation_token=bp["confirmation_token"], decision="confirm"),
                idempotency_key=f"rec-{uuid4()}",
                test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
            )
            assert unk.status == "unknown"

            # Escalate session afterward
            esc = evaluate_patient_input(session_id=UUID(sid), raw_text="I feel dizzy and nauseous")
            assert esc.clinical_lock_persisted is True

            # Read-only reconciliation still verifies the already-committed operation
            op_resp = client.get(f"/api/v1/bookings/operations/{op_id}", params={"session_id": sid}, headers=headers)
            assert op_resp.status_code == 200
            assert op_resp.json()["status"] == "verified"

            # Clinical lock must remain intact
            st = client.get(f"/api/v1/sessions/{sid}", headers=headers).json()
            assert st["fsm_state"] == "ESCALATED"
            assert st["is_locked_clinical"] is True
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_concurrent_escalations_prevent_duplicate_active_tickets_and_unclear_clarification_flow() -> None:
    """Verify concurrency-safe duplicate active handoff prevention and unclear request -> clarify -> handoff."""
    db_url = _require_live_db()
    created_sessions: List[str] = []

    try:
        with TestClient(app) as client:
            s1 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid1 = s1["session_id"]
            created_sessions.append(sid1)

            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(evaluate_patient_input, session_id=UUID(sid1), raw_text="I have severe chest pain")
                f2 = pool.submit(evaluate_patient_input, session_id=UUID(sid1), raw_text="I have severe chest pain")
                r1, r2 = f1.result(), f2.result()

            assert r1.handoff is not None and r2.handoff is not None
            assert r1.handoff.ticket_id == r2.handoff.ticket_id

            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT count(*) FROM handoff_tickets WHERE session_id = %s AND status IN ('open','acknowledged','in_progress')",
                        (sid1,),
                    )
                    assert cur.fetchone()[0] == 1

            # Unclear administrative request: 1st asks clarification, 2nd creates Reception handoff ticket
            s2 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid2 = s2["session_id"]
            created_sessions.append(sid2)

            u1 = evaluate_patient_input(session_id=UUID(sid2), raw_text="uh maybe Tuesday")
            assert u1.classification == ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST
            assert u1.clarification_required is True
            assert u1.handoff is None

            u2 = evaluate_patient_input(session_id=UUID(sid2), raw_text="still not sure what to pick")
            assert u2.classification == ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST
            assert u2.clarification_required is False
            assert u2.handoff is not None
            assert u2.handoff.persisted is True
            assert u2.handoff.destination_queue == DestinationQueue.RECEPTION
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=[])
