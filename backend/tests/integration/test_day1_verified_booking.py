"""Genuine live Supabase PostgreSQL integration tests covering all 20 Phase 6 scenarios.

Uses uniquely identified synthetic test fixtures and cleans up ONLY test-created rows by exact ID,
leaving seeded demonstration data intact. Never mocks database success.
"""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.core.security import validate_session_ownership
from app.main import app
from app.schemas.bookings import BookingConfirmRequest
from app.services.booking_service import (
    BookingTestHooks,
    confirm_and_execute_booking,
)


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping live Supabase integration tests.")
    return settings.database_url


def _cleanup_test_records(
    db_url: str,
    *,
    session_ids: List[str] | None = None,
    patient_ids: List[str] | None = None,
    appointment_ids: List[str] | None = None,
    schedule_ids: List[str] | None = None,
) -> None:
    """Remove only rows explicitly created by a test (never touches seeded demo records)."""
    kwargs = build_conn_kwargs(db_url)
    kwargs.pop("row_factory", None)
    with psycopg.connect(db_url, **kwargs) as conn:
        with conn.cursor() as cur:
            for appt_id in appointment_ids or []:
                cur.execute("DELETE FROM appointments WHERE id = %s", (appt_id,))
            for sess_id in session_ids or []:
                cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sess_id,))
                cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sess_id}:%",))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sess_id, sess_id))
                cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sess_id,))
            for pat_id in patient_ids or []:
                cur.execute("DELETE FROM appointments WHERE patient_id = %s", (pat_id,))
                cur.execute("DELETE FROM patients WHERE id = %s", (pat_id,))
            for sched_id in schedule_ids or []:
                cur.execute("DELETE FROM provider_schedules WHERE id = %s", (sched_id,))
        conn.commit()


def _create_consented_registered_session(
    client: TestClient,
    suffix: str,
) -> Tuple[str, str, str, str]:
    """Helper: create session, grant consent, propose + confirm unique synthetic patient."""
    s_resp = client.post("/api/v1/sessions", json={"channel": "voice"})
    assert s_resp.status_code == 201
    s_data = s_resp.json()
    sid = s_data["session_id"]
    token = s_data["session_token"]
    headers = {"X-Session-Token": token}

    c_resp = client.post(
        f"/api/v1/sessions/{sid}/consent",
        json={"action": "grant", "consent_version": "synthetic-v1"},
        headers=headers,
    )
    assert c_resp.status_code == 200

    # Unique synthetic alpha suffix + unique synthetic phone
    alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
    digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"
    reg_prop = client.post(
        "/api/v1/patients/register/propose",
        json={
            "session_id": sid,
            "full_name": f"Test Synth {alpha}",
            "dob": "1991-04-12",
            "phone": f"+1555019{digits}",
            "email": f"synth.{suffix[:8]}@synthetic.careloop.local",
            "preferred_channel": "voice",
        },
        headers=headers,
    )
    assert reg_prop.status_code == 200
    conf_token = reg_prop.json()["confirmation_token"]

    reg_conf = client.post(
        "/api/v1/patients/register/confirm",
        json={"session_id": sid, "confirmation_token": conf_token, "decision": "confirm"},
        headers={**headers, "Idempotency-Key": f"reg-{uuid4()}"},
    )
    assert reg_conf.status_code == 200
    reg_data = reg_conf.json()
    return sid, token, reg_data["patient_id"], reg_data["mrn"]


def _get_open_slot_ids(client: TestClient, count: int = 2, specialty: str | None = None) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": 50}
    if specialty:
        params["specialty"] = specialty
    resp = client.get("/api/v1/availability", params=params)
    assert resp.status_code == 200
    slots = resp.json()["slots"]
    assert len(slots) >= count
    return slots


def test_01_02_03_session_security_expiration_and_cross_session_isolation() -> None:
    """Tests 1, 2, 3: Secure session creation, invalid/expired token, cross-session isolation."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []

    try:
        # 1. Secure session creation
        r1 = client.post("/api/v1/sessions", json={"channel": "voice"})
        assert r1.status_code == 201
        d1 = r1.json()
        sid1, tok1 = d1["session_id"], d1["session_token"]
        created_sessions.append(sid1)
        assert len(tok1) >= 40

        r2 = client.post("/api/v1/sessions", json={"channel": "text"})
        assert r2.status_code == 201
        d2 = r2.json()
        sid2, tok2 = d2["session_id"], d2["session_token"]
        created_sessions.append(sid2)

        # Session UUID alone (missing token) rejected
        assert client.get(f"/api/v1/sessions/{sid1}").status_code == 401
        assert client.get(f"/api/v1/sessions/{sid1}/recover").status_code == 401

        # 2. Invalid token rejected
        assert client.get(
            f"/api/v1/sessions/{sid1}",
            headers={"X-Session-Token": "invalid-token-of-sufficient-length"},
        ).status_code == 401

        # 3. Cross-session unauthorized access rejected
        assert client.get(
            f"/api/v1/sessions/{sid1}",
            headers={"X-Session-Token": tok2},
        ).status_code == 401
        assert client.post(
            f"/api/v1/sessions/{sid1}/consent",
            json={"action": "grant"},
            headers={"X-Session-Token": tok2},
        ).status_code == 401

        # Authorized access succeeds and never exposes token hash
        ok_resp = client.get(f"/api/v1/sessions/{sid1}/recover", headers={"X-Session-Token": tok1})
        assert ok_resp.status_code == 200
        assert "session_token_hash" not in ok_resp.text

        # 2b. Expired session rejected
        kwargs = build_conn_kwargs(db_url)
        kwargs.pop("row_factory", None)
        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE conversation_sessions SET expires_at = now() - interval '5 minutes' WHERE id = %s",
                    (sid2,),
                )
            conn.commit()
        exp_resp = client.get(f"/api/v1/sessions/{sid2}", headers={"X-Session-Token": tok2})
        assert exp_resp.status_code == 401
        assert exp_resp.json()["detail"]["error"] == "session_expired"
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions)


def test_04_05_06_07_consent_and_synthetic_registration_guarantees() -> None:
    """Tests 4, 5, 6, 7: Consent enforcement, valid registration, invalid fields, anti-enumeration duplicate."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        # 4. Registration without consent rejected (pending + declined + withdrawn)
        s1 = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
        sid1, tok1 = s1["session_id"], s1["session_token"]
        created_sessions.append(sid1)
        h1 = {"X-Session-Token": tok1}

        no_consent = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid1,
                "full_name": "Aarav Test",
                "dob": "1990-01-15",
                "phone": "+15550191111",
            },
            headers=h1,
        )
        assert no_consent.status_code == 403

        # Decline consent
        dec = client.post(f"/api/v1/sessions/{sid1}/consent", json={"action": "decline"}, headers=h1)
        assert dec.status_code == 200
        assert dec.json()["consent_status"] == "declined"
        assert client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid1,
                "full_name": "Aarav Test",
                "dob": "1990-01-15",
                "phone": "+15550191111",
            },
            headers=h1,
        ).status_code == 403

        # Grant then withdraw consent
        assert client.post(f"/api/v1/sessions/{sid1}/consent", json={"action": "grant"}, headers=h1).status_code == 200
        wd = client.post(f"/api/v1/sessions/{sid1}/consent", json={"action": "withdraw"}, headers=h1)
        assert wd.status_code == 200
        assert wd.json()["consent_status"] == "declined"

        # Re-grant consent for Test 6 & Test 5
        assert client.post(f"/api/v1/sessions/{sid1}/consent", json={"action": "grant"}, headers=h1).status_code == 200

        # 6. Invalid registration details rejected (future DOB, bad name, bad phone)
        bad_dob = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid1,
                "full_name": "Valid Name",
                "dob": "2099-05-01",
                "phone": "+15550191112",
            },
            headers=h1,
        )
        assert bad_dob.status_code == 422

        bad_phone = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid1,
                "full_name": "Valid Name",
                "dob": "1992-05-01",
                "phone": "not-a-number",
            },
            headers=h1,
        )
        assert bad_phone.status_code == 422

        # 5. Valid synthetic registration (propose does not commit until confirm)
        suffix = secrets.token_hex(4)
        alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
        digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"
        unique_name = f"Synth Reg {alpha}"
        unique_phone = f"+1555019{digits}"

        prop = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid1,
                "full_name": f"  {unique_name}  ",
                "dob": "1993-07-21",
                "phone": unique_phone,
                "email": f"reg.{suffix}@synthetic.careloop.local",
                "preferred_channel": "voice",
            },
            headers=h1,
        )
        assert prop.status_code == 200
        conf_tok = prop.json()["confirmation_token"]

        conf = client.post(
            "/api/v1/patients/register/confirm",
            json={"session_id": sid1, "confirmation_token": conf_tok, "decision": "confirm"},
            headers={**h1, "Idempotency-Key": f"reg-{uuid4()}"},
        )
        assert conf.status_code == 200
        cdata = conf.json()
        assert cdata["status"] == "verified"
        assert cdata["consent_given"] is True
        assert cdata["is_synthetic"] is True
        assert cdata["mrn"].startswith("SYN-")
        created_patients.append(cdata["patient_id"])

        # 7. Duplicate patient registration from another session is blocked AND never exposes existing record
        s2 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
        sid2, tok2 = s2["session_id"], s2["session_token"]
        created_sessions.append(sid2)
        h2 = {"X-Session-Token": tok2}
        assert client.post(f"/api/v1/sessions/{sid2}/consent", json={"action": "grant"}, headers=h2).status_code == 200

        prop2 = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid2,
                "full_name": unique_name,
                "dob": "1993-07-21",
                "phone": unique_phone,
            },
            headers=h2,
        )
        assert prop2.status_code == 200
        dup_conf = client.post(
            "/api/v1/patients/register/confirm",
            json={
                "session_id": sid2,
                "confirmation_token": prop2.json()["confirmation_token"],
                "decision": "confirm",
            },
            headers={**h2, "Idempotency-Key": f"dup-{uuid4()}"},
        )
        assert dup_conf.status_code == 409
        assert cdata["mrn"] not in dup_conf.text
        assert cdata["patient_id"] not in dup_conf.text
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_08_09_10_11_12_13_verified_booking_and_idempotency() -> None:
    """Tests 8, 9, 10, 11, 12, 13: Real availability, confirmation gate, post-commit verification, retry, mismatch."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        sid, tok, pat_id, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid)
        created_patients.append(pat_id)
        headers = {"X-Session-Token": tok}

        # 8. Real available slots with Asia/Kolkata display
        slots = _get_open_slot_ids(client, count=2)
        chosen = slots[-1]
        assert chosen["slot_start_ist"].endswith("+05:30")

        # 9. Booking proposal does NOT create appointment before confirmation; invalid token rejected
        b_prop = client.post(
            "/api/v1/bookings/propose",
            json={
                "session_id": sid,
                "schedule_slot_id": chosen["schedule_slot_id"],
                "reason": "General annual consultation",
            },
            headers=headers,
        )
        assert b_prop.status_code == 200
        bp_data = b_prop.json()
        op_id = bp_data["operation_id"]
        conf_tok = bp_data["confirmation_token"]

        kwargs = build_conn_kwargs(db_url)
        kwargs.pop("row_factory", None)
        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_id,))
                assert cur.fetchone()[0] == 0

        bad_conf = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": "tampered-invalid-token-1234", "decision": "confirm"},
            headers={**headers, "Idempotency-Key": f"bad-{uuid4()}"},
        )
        assert bad_conf.status_code == 400

        # 10 & 11. Confirmed booking + independent post-commit read-back verification
        idem_key = f"book-{uuid4()}"
        b_conf = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": conf_tok, "decision": "confirm"},
            headers={**headers, "Idempotency-Key": idem_key},
        )
        assert b_conf.status_code == 200
        bc_data = b_conf.json()
        assert bc_data["status"] == "verified"
        assert bc_data["verified_post_commit"] is True
        assert bc_data["appointment_id"] is not None

        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, post_commit_verified_at, resulting_appointment_id FROM verified_actions WHERE operation_id = %s",
                    (op_id,),
                )
                va = cur.fetchone()
                assert va[0] == "verified"
                assert va[1] is not None
                assert str(va[2]) == bc_data["appointment_id"]

        # 12. Duplicate confirmation retry returns identical verified appointment without creating a second row
        retry = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": conf_tok, "decision": "confirm"},
            headers={**headers, "Idempotency-Key": idem_key},
        )
        assert retry.status_code == 200
        assert retry.json()["appointment_id"] == bc_data["appointment_id"]

        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_id,))
                assert cur.fetchone()[0] == 1

        # 13. Reused Idempotency-Key with altered payload rejected
        altered = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": conf_tok, "decision": "reject"},
            headers={**headers, "Idempotency-Key": idem_key},
        )
        assert altered.status_code == 409
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_14_15_16_concurrency_overlap_and_unavailable_slot_guards() -> None:
    """Tests 14, 15, 16: Concurrent same-slot race, same-patient overlap exclusion, past/unavailable slot."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []
    created_schedules: List[str] = []

    try:
        sid1, tok1, pat1, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        sid2, tok2, pat2, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.extend([sid1, sid2])
        created_patients.extend([pat1, pat2])

        # Find two different providers with open slots at the EXACT SAME timestamp
        slots = _get_open_slot_ids(client, count=20)
        by_time: Dict[str, List[Dict[str, Any]]] = {}
        for s in slots:
            by_time.setdefault(s["slot_start_utc"], []).append(s)
        pair = next((lst for lst in by_time.values() if len(lst) >= 2), None)
        assert pair is not None, "Expected at least two providers open at a matching slot time."
        target_slot = pair[-1]
        same_time_other_provider_slot = pair[-2]

        # Both sessions propose the exact same target_slot BEFORE either confirms
        p1 = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid1, "schedule_slot_id": target_slot["schedule_slot_id"], "reason": "Concurrent A"},
            headers={"X-Session-Token": tok1},
        )
        p2 = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid2, "schedule_slot_id": target_slot["schedule_slot_id"], "reason": "Concurrent B"},
            headers={"X-Session-Token": tok2},
        )
        assert p1.status_code == 200 and p2.status_code == 200

        def _confirm_race(sid: str, tok: str, ctok: str) -> int:
            c = TestClient(app)
            r = c.post(
                "/api/v1/bookings/confirm",
                json={"session_id": sid, "confirmation_token": ctok, "decision": "confirm"},
                headers={"X-Session-Token": tok, "Idempotency-Key": f"race-{uuid4()}"},
            )
            return r.status_code

        # 14. Concurrent confirmations using independent threads/connections
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_confirm_race, sid1, tok1, p1.json()["confirmation_token"])
            f2 = pool.submit(_confirm_race, sid2, tok2, p2.json()["confirmation_token"])
            codes = sorted([f1.result(), f2.result()])

        assert codes == [200, 409], f"Expected one 200 winner and one 409 conflict, got {codes}"

        kwargs = build_conn_kwargs(db_url)
        kwargs.pop("row_factory", None)
        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*), min(patient_id::text) FROM appointments WHERE schedule_slot_id = %s AND status = 'confirmed'",
                    (target_slot["schedule_slot_id"],),
                )
                cnt, winner_patient = cur.fetchone()
                assert cnt == 1

        winner_sid, winner_tok = (sid1, tok1) if winner_patient == pat1 else (sid2, tok2)

        # 15. Same-patient overlapping appointment with a DIFFERENT provider at the same time must be rejected
        overlap_prop = client.post(
            "/api/v1/bookings/propose",
            json={
                "session_id": winner_sid,
                "schedule_slot_id": same_time_other_provider_slot["schedule_slot_id"],
                "reason": "Overlapping check",
            },
            headers={"X-Session-Token": winner_tok},
        )
        assert overlap_prop.status_code == 200
        overlap_conf = client.post(
            "/api/v1/bookings/confirm",
            json={
                "session_id": winner_sid,
                "confirmation_token": overlap_prop.json()["confirmation_token"],
                "decision": "confirm",
            },
            headers={"X-Session-Token": winner_tok, "Idempotency-Key": f"ovl-{uuid4()}"},
        )
        assert overlap_conf.status_code == 409
        assert overlap_conf.json()["detail"]["error"] == "patient_overlapping_appointment"

        # 16a. Booking already-booked slot rejected
        loser_sid, loser_tok = (sid2, tok2) if winner_sid == sid1 else (sid1, tok1)
        already_booked = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": loser_sid, "schedule_slot_id": target_slot["schedule_slot_id"], "reason": "Booked slot"},
            headers={"X-Session-Token": loser_tok},
        )
        assert already_booked.status_code == 409

        # 16b. Past slot rejected
        past_slot_id = str(uuid4())
        created_schedules.append(past_slot_id)
        past_start = datetime.now(timezone.utc) - timedelta(days=2)
        past_end = past_start + timedelta(minutes=30)
        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO provider_schedules (id, provider_id, slot_start, slot_end, is_blocked)
                    VALUES (%s, %s, %s, %s, false)
                    """,
                    (past_slot_id, target_slot["provider_id"], past_start, past_end),
                )
            conn.commit()

        past_prop = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": loser_sid, "schedule_slot_id": past_slot_id, "reason": "Past slot check"},
            headers={"X-Session-Token": loser_tok},
        )
        assert past_prop.status_code == 422
        assert past_prop.json()["detail"]["error"] == "slot_in_past"
    finally:
        _cleanup_test_records(
            db_url,
            session_ids=created_sessions,
            patient_ids=created_patients,
            schedule_ids=created_schedules,
        )


def test_17_18_19_20_failure_lost_response_and_reconciliation() -> None:
    """Tests 17, 18, 19, 20: Pre-commit rollback, lost response after commit, reconciliation, pre-intent outage."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        sid, tok, pat_id, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid)
        created_patients.append(pat_id)
        headers = {"X-Session-Token": tok}
        session_obj = validate_session_ownership(UUID(sid), tok)

        slots = _get_open_slot_ids(client, count=5)
        slot_a, slot_b, slot_c = slots[-1], slots[-2], slots[-3]

        # 20. Database unavailable BEFORE intent persistence -> no false recovery promise
        p20 = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid, "schedule_slot_id": slot_a["schedule_slot_id"], "reason": "Pre-intent outage"},
            headers=headers,
        )
        assert p20.status_code == 200
        with pytest.raises(Exception) as exc_20:
            confirm_and_execute_booking(
                session=session_obj,
                req=BookingConfirmRequest(
                    session_id=UUID(sid),
                    confirmation_token=p20.json()["confirmation_token"],
                    decision="confirm",
                ),
                idempotency_key=f"preint-{uuid4()}",
                test_hooks=BookingTestHooks(fail_before_intent_persist=True),
            )
        assert exc_20.value.status_code == 503
        assert exc_20.value.detail["recovery_pending"] is False

        # 17. Database failure BEFORE transaction commit -> clean rollback, 0 appointments created
        p17 = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid, "schedule_slot_id": slot_b["schedule_slot_id"], "reason": "Pre-commit failure"},
            headers=headers,
        )
        assert p17.status_code == 200
        op17 = p17.json()["operation_id"]
        with pytest.raises(Exception) as exc_17:
            confirm_and_execute_booking(
                session=session_obj,
                req=BookingConfirmRequest(
                    session_id=UUID(sid),
                    confirmation_token=p17.json()["confirmation_token"],
                    decision="confirm",
                ),
                idempotency_key=f"precom-{uuid4()}",
                test_hooks=BookingTestHooks(fail_before_commit=True),
            )
        assert exc_17.value.status_code == 503
        assert exc_17.value.detail["error"] == "transaction_rolled_back"

        kwargs = build_conn_kwargs(db_url)
        kwargs.pop("row_factory", None)
        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op17,))
                assert cur.fetchone()[0] == 0

        # 18. Lost response AFTER an actual successful DB commit -> status='unknown', recovery_pending=True
        p18 = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid, "schedule_slot_id": slot_c["schedule_slot_id"], "reason": "Lost response test"},
            headers=headers,
        )
        assert p18.status_code == 200
        op18 = p18.json()["operation_id"]
        idem18 = f"lost-{uuid4()}"

        lost_res = confirm_and_execute_booking(
            session=session_obj,
            req=BookingConfirmRequest(
                session_id=UUID(sid),
                confirmation_token=p18.json()["confirmation_token"],
                decision="confirm",
            ),
            idempotency_key=idem18,
            test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
        )
        assert lost_res.status == "unknown"
        assert lost_res.recovery_pending is True
        assert lost_res.verified_post_commit is False

        # 19. Reconcile using original operation_id -> promotes to verified WITHOUT duplicating appointment
        rec_resp = client.get(
            f"/api/v1/bookings/operations/{op18}",
            params={"session_id": sid},
            headers=headers,
        )
        assert rec_resp.status_code == 200
        rec_data = rec_resp.json()
        assert rec_data["status"] == "verified"
        assert rec_data["verified_post_commit"] is True
        assert rec_data["appointment_id"] is not None

        # Even retrying original confirm with same Idempotency-Key returns same reconciled appointment
        retry_lost = client.post(
            "/api/v1/bookings/confirm",
            json={
                "session_id": sid,
                "confirmation_token": p18.json()["confirmation_token"],
                "decision": "confirm",
            },
            headers={**headers, "Idempotency-Key": idem18},
        )
        assert retry_lost.status_code == 200
        assert retry_lost.json()["appointment_id"] == rec_data["appointment_id"]

        with psycopg.connect(db_url, **kwargs) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op18,))
                assert cur.fetchone()[0] == 1
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)
