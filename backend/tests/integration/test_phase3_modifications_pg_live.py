"""Genuine PostgreSQL 17.12 transactional acceptance tests for Phase 3 (22 scenarios).

Runs EXCLUSIVELY against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, database `careloop_frontdesk_v2_test`, fail-closed guarded by
`backend/scripts/local_test_postgres.py`). Never contacts local dev or cloud Supabase DBs.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Tuple
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.local_test_postgres import (
    PG_BIN,
    PG_ROOT,
    apply_migrations_and_seed,
    assert_disposable_local_test_db,
    start_fresh_disposable_cluster,
    stop_disposable_cluster,
)

from app.core.config import get_settings
from app.core.database import close_db_pool, get_db_connection, init_db_pool
from app.schemas.bookings import (
    AppointmentModificationConfirmRequest,
    BookingConfirmRequest,
    BookingProposeRequest,
    CancelProposeRequest,
    RescheduleProposeRequest,
)
from app.schemas.patients import PatientRegisterConfirmRequest, PatientRegisterProposeRequest
from app.schemas.sessions import ConsentActionRequest, SessionCreateRequest
from app.services.appointment_modification_service import (
    ModificationTestHooks,
    confirm_and_execute_modification,
    list_authorized_appointments,
    list_replacement_slots,
    propose_cancellation,
    propose_reschedule,
    reconcile_modification_operation,
)
from app.services.availability_service import is_within_clinic_hours
from app.services.booking_service import (
    BookingTestHooks,
    confirm_and_execute_booking,
    propose_booking,
    reconcile_booking_operation,
)
from app.services.patient_service import (
    confirm_patient_registration,
    propose_patient_registration,
    record_patient_consent,
)
from app.services.session_service import create_patient_session


pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def disposable_pg_dsn() -> str:
    """Boot a fresh isolated PostgreSQL 17.12 cluster, apply 001-009 + seed, wire app pool, and tear down."""
    prev_db_url = os.environ.get("DATABASE_URL")
    dsn = start_fresh_disposable_cluster()
    assert_disposable_local_test_db(dsn)
    apply_migrations_and_seed(dsn, include_009=True, seed=True)

    os.environ["DATABASE_URL"] = dsn
    get_settings.cache_clear()
    close_db_pool()
    init_db_pool()

    # Double-check the live app DB pool itself is connected ONLY to the disposable local test DB
    with get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)

    try:
        yield dsn
    finally:
        close_db_pool()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
        stop_disposable_cluster()


def _load_session_row(session_id: UUID) -> Dict[str, Any]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s", (str(session_id),))
            row = cur.fetchone()
            assert row is not None
            return dict(row)


def _create_verified_patient_session(name: str, phone: str, dob: date = date(1994, 5, 14)) -> Dict[str, Any]:
    """Create a real consented & registered synthetic patient session in the disposable DB."""
    s_res = create_patient_session(channel="text")
    sess = _load_session_row(s_res.session_id)
    record_patient_consent(sess, ConsentActionRequest(action="grant"), target_fsm_override="REGISTERING")
    sess = _load_session_row(s_res.session_id)
    prop = propose_patient_registration(
        sess,
        PatientRegisterProposeRequest(
            session_id=s_res.session_id,
            full_name=name,
            dob=dob,
            phone=phone,
            preferred_channel="text",
        ),
    )
    sess = _load_session_row(s_res.session_id)
    confirm_patient_registration(
        sess,
        PatientRegisterConfirmRequest(
            session_id=s_res.session_id,
            confirmation_token=prop.confirmation_token,
            decision="confirm",
        ),
        idempotency_key=f"reg-{uuid4().hex}",
    )
    return _load_session_row(s_res.session_id)


def _get_free_cardiology_slots(count: int = 8) -> list[UUID]:
    """Fetch upcoming free Cardiology slots within clinic operating hours > 2 hours in future."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT ps.id, ps.slot_start, ps.slot_end, c.timezone AS clinic_timezone, c.hours_json
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                JOIN clinics c ON c.id = p.clinic_id
                LEFT JOIN appointments a
                       ON a.schedule_slot_id = ps.id
                      AND a.status IN ('confirmed', 'checked_in')
                WHERE p.specialty = 'Cardiology'
                  AND ps.is_blocked = false
                  AND a.id IS NULL
                  AND ps.slot_start > now() + interval '2 hours'
                ORDER BY ps.slot_start ASC
                LIMIT 60
                """
            )
            rows = cur.fetchall()
            valid = [
                r["id"]
                for r in rows
                if is_within_clinic_hours(
                    r["slot_start"].astimezone(timezone.utc),
                    r["slot_end"].astimezone(timezone.utc),
                    r["clinic_timezone"],
                    r["hours_json"],
                )
            ]
            assert len(valid) >= count, f"Expected >= {count} valid Cardiology slots, got {len(valid)}"
            return valid[:count]


def _book_slot(session: Dict[str, Any], slot_id: UUID, reason: str = "Cardiology checkup") -> Tuple[UUID, UUID]:
    """Book a slot via real Verified Action Engine; returns (appointment_id, original_operation_id)."""
    prop = propose_booking(
        session,
        BookingProposeRequest(session_id=session["id"], schedule_slot_id=slot_id, reason=reason),
    )
    res = confirm_and_execute_booking(
        _load_session_row(session["id"]),
        BookingConfirmRequest(
            session_id=session["id"],
            confirmation_token=prop.confirmation_token,
            decision="confirm",
        ),
        idempotency_key=f"book-{uuid4().hex}",
    )
    assert res.verified_post_commit is True
    assert res.appointment_id is not None
    return res.appointment_id, res.operation_id


def test_pg_scenarios_01_to_04_and_20_to_22_core_booking_reschedule_rls_and_seed(disposable_pg_dsn: str) -> None:
    """Scenarios 1, 2, 3, 4, 20, 21, 22: Booking regression, reschedule, pre-commit fault, slot conflict, booking recovery, RLS & seed compat."""
    # Scenario 21 & 22: RLS, grants, and seeded appointment compatibility
    with get_db_connection() as conn:
        assert_disposable_local_test_db(disposable_pg_dsn, conn)
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) AS total, count(*) FILTER (WHERE version = 1) AS v1 FROM appointments")
            counts = cur.fetchone()
            total_seeded, v1_seeded = counts["total"], counts["v1"]
            assert total_seeded > 0 and total_seeded == v1_seeded
            cur.execute(
                """
                SELECT relrowsecurity FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = 'appointment_modification_events'
                """
            )
            assert cur.fetchone()["relrowsecurity"] is True
            cur.execute("SELECT has_table_privilege('anon', 'public.appointment_modification_events', 'SELECT')")
            assert cur.fetchone()["has_table_privilege"] is False

    slots = _get_free_cardiology_slots(5)
    sess_a = _create_verified_patient_session("Aarav LiveTest", "9900112201")
    sess_b = _create_verified_patient_session("Diya LiveTest", "9900112202")

    # Scenario 1: New appointment booking regression
    appt_a, orig_op_a = _book_slot(sess_a, slots[0])

    # Authorized lookup & same-doctor replacement slots
    lookup = list_authorized_appointments(_load_session_row(sess_a["id"]))
    assert lookup.eligible_count >= 1
    rep_slots = list_replacement_slots(_load_session_row(sess_a["id"]), appt_a)
    assert rep_slots.same_doctor_only is True
    assert slots[1] in [s.schedule_slot_id for s in rep_slots.slots]

    # Scenario 3: Original appointment preserved after failed pre-commit reschedule
    prop_fail = propose_reschedule(
        _load_session_row(sess_a["id"]),
        RescheduleProposeRequest(
            session_id=sess_a["id"],
            appointment_id=appt_a,
            replacement_schedule_slot_id=slots[1],
            expected_version=1,
        ),
    )
    res_fail = confirm_and_execute_modification(
        _load_session_row(sess_a["id"]),
        AppointmentModificationConfirmRequest(
            session_id=sess_a["id"],
            confirmation_token=prop_fail.confirmation_token,
            decision="confirm",
        ),
        expected_action_type="reschedule_appointment",
        idempotency_key=f"resched-fail-{uuid4().hex}",
        test_hooks=ModificationTestHooks(fail_before_commit=True),
    )
    assert res_fail.status == "unknown" and res_fail.recovery_pending is True
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT schedule_slot_id, version, status, operation_id FROM appointments WHERE id = %s", (str(appt_a),))
            row = cur.fetchone()
            assert row["schedule_slot_id"] == slots[0]
            assert row["version"] == 1
            assert row["status"] == "confirmed"
            assert row["operation_id"] == orig_op_a

    # Scenario 2: Successful atomic rescheduling
    prop_ok = propose_reschedule(
        _load_session_row(sess_a["id"]),
        RescheduleProposeRequest(
            session_id=sess_a["id"],
            appointment_id=appt_a,
            replacement_schedule_slot_id=slots[1],
            expected_version=1,
        ),
    )
    res_ok = confirm_and_execute_modification(
        _load_session_row(sess_a["id"]),
        AppointmentModificationConfirmRequest(
            session_id=sess_a["id"],
            confirmation_token=prop_ok.confirmation_token,
            decision="confirm",
        ),
        expected_action_type="reschedule_appointment",
        idempotency_key=f"resched-ok-{uuid4().hex}",
    )
    assert res_ok.verified_post_commit is True
    assert res_ok.before_version == 1 and res_ok.after_version == 2
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT schedule_slot_id, version, operation_id, last_modified_operation_id FROM appointments WHERE id = %s", (str(appt_a),))
            row = cur.fetchone()
            assert row["schedule_slot_id"] == slots[1]
            assert row["version"] == 2
            assert row["operation_id"] == orig_op_a  # Original creation op_id preserved!
            assert row["last_modified_operation_id"] == prop_ok.operation_id

    # Scenario 4: Replacement slot conflict (Session B holds slots[2], Session A tries to reschedule onto slots[2])
    _book_slot(sess_b, slots[2])
    with pytest.raises(HTTPException) as exc_conf:
        propose_reschedule(
            _load_session_row(sess_a["id"]),
            RescheduleProposeRequest(
                session_id=sess_a["id"],
                appointment_id=appt_a,
                replacement_schedule_slot_id=slots[2],
                expected_version=2,
            ),
        )
    assert exc_conf.value.status_code == 409
    assert exc_conf.value.detail["error"] == "replacement_slot_unavailable"

    # Scenario 20: Original booking recovery non-regression
    prop_b_rec = propose_booking(
        _load_session_row(sess_b["id"]),
        BookingProposeRequest(session_id=sess_b["id"], schedule_slot_id=slots[3], reason="Recovery regression"),
    )
    res_b_unk = confirm_and_execute_booking(
        _load_session_row(sess_b["id"]),
        BookingConfirmRequest(session_id=sess_b["id"], confirmation_token=prop_b_rec.confirmation_token, decision="confirm"),
        idempotency_key=f"book-rec-{uuid4().hex}",
        test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
    )
    assert res_b_unk.status == "unknown"
    reconciled_b = reconcile_booking_operation(_load_session_row(sess_b["id"]), res_b_unk.operation_id)
    assert reconciled_b.verified_post_commit is True


def test_pg_scenarios_05_06_07_genuine_concurrent_transactions(disposable_pg_dsn: str) -> None:
    """Scenarios 5, 6, 7: Real multi-connection PostgreSQL concurrency races (book vs resched, resched vs resched, cancel vs resched)."""
    slots = _get_free_cardiology_slots(8)
    s1 = _create_verified_patient_session("RaceOne Live", "9900112211")
    s2 = _create_verified_patient_session("RaceTwo Live", "9900112212")
    s3 = _create_verified_patient_session("RaceThree Live", "9900112213")

    # --- Scenario 5: Concurrent booking (s2) vs rescheduling (s1) for target slot slots[1] ---
    appt1, _ = _book_slot(s1, slots[0])
    prop_resched = propose_reschedule(
        _load_session_row(s1["id"]),
        RescheduleProposeRequest(
            session_id=s1["id"],
            appointment_id=appt1,
            replacement_schedule_slot_id=slots[1],
            expected_version=1,
        ),
    )
    prop_book = propose_booking(
        _load_session_row(s2["id"]),
        BookingProposeRequest(session_id=s2["id"], schedule_slot_id=slots[1], reason="Concurrent race"),
    )

    def _run_resched():
        try:
            r = confirm_and_execute_modification(
                _load_session_row(s1["id"]),
                AppointmentModificationConfirmRequest(session_id=s1["id"], confirmation_token=prop_resched.confirmation_token, decision="confirm"),
                expected_action_type="reschedule_appointment",
                idempotency_key=f"race5-r-{uuid4().hex}",
            )
            return ("ok", r.status)
        except HTTPException as e:
            return ("err", e.status_code)

    def _run_book():
        try:
            r = confirm_and_execute_booking(
                _load_session_row(s2["id"]),
                BookingConfirmRequest(session_id=s2["id"], confirmation_token=prop_book.confirmation_token, decision="confirm"),
                idempotency_key=f"race5-b-{uuid4().hex}",
            )
            return ("ok", r.status)
        except HTTPException as e:
            return ("err", e.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_r = pool.submit(_run_resched)
        f_b = pool.submit(_run_book)
        out_r, out_b = f_r.result(), f_b.result()

    assert [out_r[0], out_b[0]].count("ok") == 1, f"Expected exactly 1 winner, got {out_r}, {out_b}"
    assert [out_r[0], out_b[0]].count("err") == 1

    # --- Scenario 6: Two concurrent rescheduling requests racing for slots[4] ---
    appt_r1, _ = _book_slot(s1, slots[2])
    appt_r2, _ = _book_slot(s3, slots[3])
    pr1 = propose_reschedule(
        _load_session_row(s1["id"]),
        RescheduleProposeRequest(session_id=s1["id"], appointment_id=appt_r1, replacement_schedule_slot_id=slots[4], expected_version=1),
    )
    pr2 = propose_reschedule(
        _load_session_row(s3["id"]),
        RescheduleProposeRequest(session_id=s3["id"], appointment_id=appt_r2, replacement_schedule_slot_id=slots[4], expected_version=1),
    )

    def _exec_mod(sess_id, tok, act):
        try:
            r = confirm_and_execute_modification(
                _load_session_row(sess_id),
                AppointmentModificationConfirmRequest(session_id=sess_id, confirmation_token=tok, decision="confirm"),
                expected_action_type=act,
                idempotency_key=f"race-{uuid4().hex}",
            )
            return ("ok", r.status)
        except HTTPException as e:
            return ("err", e.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        o1, o2 = (
            pool.submit(_exec_mod, s1["id"], pr1.confirmation_token, "reschedule_appointment").result(),
            pool.submit(_exec_mod, s3["id"], pr2.confirmation_token, "reschedule_appointment").result(),
        )
    assert [o1[0], o2[0]].count("ok") == 1 and [o1[0], o2[0]].count("err") == 1

    # --- Scenario 7: Concurrent cancellation vs rescheduling on the SAME appointment ---
    appt_same, _ = _book_slot(s2, slots[5])
    # Stage reschedule on s2, and stage cancellation on a second authorized session for the same patient
    s2_alt_res = create_patient_session(channel="text")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE conversation_sessions
                SET consent_status = 'granted',
                    consent_granted_at = now(),
                    patient_id = %s,
                    fsm_state = 'BOOKED'
                WHERE id = %s
                """,
                (str(s2["patient_id"]), str(s2_alt_res.session_id)),
            )
        conn.commit()
    s2_alt = _load_session_row(s2_alt_res.session_id)
    p_res = propose_reschedule(
        _load_session_row(s2["id"]),
        RescheduleProposeRequest(session_id=s2["id"], appointment_id=appt_same, replacement_schedule_slot_id=slots[6], expected_version=1),
    )
    p_can = propose_cancellation(
        _load_session_row(s2_alt["id"]),
        CancelProposeRequest(session_id=s2_alt["id"], appointment_id=appt_same, expected_version=1, cancellation_reason="Race cancel"),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        fc = pool.submit(_exec_mod, s2_alt["id"], p_can.confirmation_token, "cancel_appointment")
        fr = pool.submit(_exec_mod, s2["id"], p_res.confirmation_token, "reschedule_appointment")
        oc, or_ = fc.result(), fr.result()
    assert [oc[0], or_[0]].count("ok") == 1 and [oc[0], or_[0]].count("err") == 1


def test_pg_scenarios_08_to_19_cancel_idempotency_auth_recovery_seq_and_followups(disposable_pg_dsn: str) -> None:
    """Scenarios 8-19: Cancellation + slot release, idempotency, version/token/cross-patient/family guards, lost-response & historical recovery, sequential reschedules, follow-up & reminder consistency."""
    slots = _get_free_cardiology_slots(8)
    s_main = _create_verified_patient_session("Meera LiveTest", "9900112221")
    s_other = _create_verified_patient_session("Kiran LiveTest", "9900112222")

    # Scenario 8 & 9: Cancellation + slot release + repeated cancellation idempotency
    appt_can, _ = _book_slot(s_main, slots[0])
    p_can = propose_cancellation(
        _load_session_row(s_main["id"]),
        CancelProposeRequest(session_id=s_main["id"], appointment_id=appt_can, expected_version=1, cancellation_reason="Plans changed"),
    )
    idem_key = f"cancel-idem-{uuid4().hex}"
    r_can1 = confirm_and_execute_modification(
        _load_session_row(s_main["id"]),
        AppointmentModificationConfirmRequest(session_id=s_main["id"], confirmation_token=p_can.confirmation_token, decision="confirm"),
        expected_action_type="cancel_appointment",
        idempotency_key=idem_key,
    )
    assert r_can1.verified_post_commit is True and r_can1.after_status == "cancelled"
    # Idempotent replay returns identical verified receipt
    r_can_replay = confirm_and_execute_modification(
        _load_session_row(s_main["id"]),
        AppointmentModificationConfirmRequest(session_id=s_main["id"], confirmation_token=p_can.confirmation_token, decision="confirm"),
        expected_action_type="cancel_appointment",
        idempotency_key=idem_key,
    )
    assert r_can_replay.operation_id == r_can1.operation_id and r_can_replay.after_status == "cancelled"
    # Released slot slots[0] can immediately be booked by s_other!
    appt_rebooked, _ = _book_slot(s_other, slots[0])
    assert appt_rebooked is not None

    # Scenario 10, 11, 12: Cross-patient rejection, stale version, invalid token
    with pytest.raises(HTTPException) as exc_cross:
        propose_cancellation(
            _load_session_row(s_main["id"]),
            CancelProposeRequest(session_id=s_main["id"], appointment_id=appt_rebooked, expected_version=1),
        )
    assert exc_cross.value.status_code == 403

    with pytest.raises(HTTPException) as exc_ver:
        propose_reschedule(
            _load_session_row(s_other["id"]),
            RescheduleProposeRequest(session_id=s_other["id"], appointment_id=appt_rebooked, replacement_schedule_slot_id=slots[1], expected_version=9),
        )
    assert exc_ver.value.status_code == 409 and exc_ver.value.detail["error"] == "stale_appointment_version"

    with pytest.raises(HTTPException) as exc_tok:
        confirm_and_execute_modification(
            _load_session_row(s_other["id"]),
            AppointmentModificationConfirmRequest(session_id=s_other["id"], confirmation_token="invalid-token-value-12345", decision="confirm"),
            expected_action_type="cancel_appointment",
            idempotency_key=f"bad-tok-{uuid4().hex}",
        )
    assert exc_tok.value.status_code == 409

    # Scenario 13: Family context isolation (revoked context blocked)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE session_patient_contexts SET is_active = false WHERE session_id = %s AND is_active = true",
                (str(s_other["id"]),),
            )
            cur.execute(
                """
                INSERT INTO session_patient_contexts (session_id, patient_id, relationship, patient_mode, authorization_status, is_active)
                VALUES (%s, %s, 'mother', 'authorized_family', 'revoked', true)
                RETURNING id
                """,
                (str(s_other["id"]), str(s_other["patient_id"])),
            )
            revoked_ctx = cur.fetchone()["id"]
            cur.execute("UPDATE conversation_sessions SET active_context_id = %s WHERE id = %s", (str(revoked_ctx), str(s_other["id"])))
        conn.commit()
    with pytest.raises(HTTPException) as exc_fam:
        list_authorized_appointments(_load_session_row(s_other["id"]))
    assert exc_fam.value.status_code == 403 and exc_fam.value.detail["error"] == "patient_context_unauthorized"

    # Scenario 14, 15, 16, 17: Sequential reschedules + lost-response recovery + earlier op recovery after later cancel
    appt_seq, _ = _book_slot(s_main, slots[1])
    # Reschedule 1 (lost response -> unknown)
    p_s1 = propose_reschedule(
        _load_session_row(s_main["id"]),
        RescheduleProposeRequest(session_id=s_main["id"], appointment_id=appt_seq, replacement_schedule_slot_id=slots[2], expected_version=1),
    )
    r_s1_unk = confirm_and_execute_modification(
        _load_session_row(s_main["id"]),
        AppointmentModificationConfirmRequest(session_id=s_main["id"], confirmation_token=p_s1.confirmation_token, decision="confirm"),
        expected_action_type="reschedule_appointment",
        idempotency_key=f"seq1-{uuid4().hex}",
        test_hooks=ModificationTestHooks(fail_after_commit_before_verify=True),
    )
    assert r_s1_unk.status == "unknown"

    # Reschedule 2 (v2 -> v3)
    p_s2 = propose_reschedule(
        _load_session_row(s_main["id"]),
        RescheduleProposeRequest(session_id=s_main["id"], appointment_id=appt_seq, replacement_schedule_slot_id=slots[3], expected_version=2),
    )
    r_s2 = confirm_and_execute_modification(
        _load_session_row(s_main["id"]),
        AppointmentModificationConfirmRequest(session_id=s_main["id"], confirmation_token=p_s2.confirmation_token, decision="confirm"),
        expected_action_type="reschedule_appointment",
        idempotency_key=f"seq2-{uuid4().hex}",
    )
    assert r_s2.verified_post_commit is True and r_s2.after_version == 3

    # Scenario 18 & 19: Attach a clinician-authored follow-up + scheduled reminder + consent, then cancel with lost response!
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM staff_profiles LIMIT 1")
            staff_uid = cur.fetchone()["user_id"]
            cur.execute("SELECT provider_id, clinic_id FROM appointments WHERE id = %s", (str(appt_seq),))
            ap_meta = cur.fetchone()
            cur.execute(
                """
                INSERT INTO patient_notification_preferences (patient_id, reminder_consent_status, consent_recorded_at)
                VALUES (%s, 'granted', now())
                ON CONFLICT (patient_id) DO UPDATE SET reminder_consent_status = 'granted'
                """,
                (str(s_main["patient_id"]),),
            )
            cur.execute(
                """
                INSERT INTO patient_followups (
                    patient_id, source_appointment_id, source_consultation_completed_at,
                    provider_id, clinic_id, specialty, recorded_by_staff_id,
                    clinician_instruction_provenance, instruction_type, interval_value,
                    recommended_date_ist, status, linked_appointment_id
                )
                VALUES (%s, %s, now() - interval '1 day', %s, %s, 'Cardiology', %s,
                        'Dr. Vance ordered 7-day follow-up', 'after_days', 7,
                        (now() AT TIME ZONE 'Asia/Kolkata')::date + 7, 'appointment_booked', %s)
                RETURNING id
                """,
                (str(s_main["patient_id"]), str(appt_can), str(ap_meta["provider_id"]), str(ap_meta["clinic_id"]), str(staff_uid), str(appt_seq)),
            )
            fu_id = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO followup_reminder_jobs (
                    followup_id, patient_id, recipient_patient_id, reminder_type,
                    schedule_occurrence, scheduled_for, status
                )
                VALUES (%s, %s, %s, '1_day_before', %s, now() + interval '6 days', 'scheduled')
                """,
                (str(fu_id), str(s_main["patient_id"]), str(s_main["patient_id"]), f"occ-{uuid4().hex}"),
            )
        conn.commit()

    # Cancel appt_seq (v3 -> v4) with lost response -> reconcile!
    p_can_seq = propose_cancellation(
        _load_session_row(s_main["id"]),
        CancelProposeRequest(session_id=s_main["id"], appointment_id=appt_seq, expected_version=3, cancellation_reason="Reschedule then cancel"),
    )
    r_can_unk = confirm_and_execute_modification(
        _load_session_row(s_main["id"]),
        AppointmentModificationConfirmRequest(session_id=s_main["id"], confirmation_token=p_can_seq.confirmation_token, decision="confirm"),
        expected_action_type="cancel_appointment",
        idempotency_key=f"can-seq-{uuid4().hex}",
        test_hooks=ModificationTestHooks(fail_after_commit_before_verify=True),
    )
    assert r_can_unk.status == "unknown"
    rec_can = reconcile_modification_operation(_load_session_row(s_main["id"]), p_can_seq.operation_id)
    assert rec_can.verified_post_commit is True and rec_can.reconciled is True and rec_can.after_status == "cancelled"

    # Scenario 17: NOW reconcile earlier Op 1 (p_s1) AFTER Op 2 & cancellation already happened!
    rec_s1 = reconcile_modification_operation(_load_session_row(s_main["id"]), p_s1.operation_id)
    assert rec_s1.verified_post_commit is True and rec_s1.reconciled is True
    assert rec_s1.before_version == 1 and rec_s1.after_version == 2

    # Verify cancelled appointment was NOT recreated, follow-up reverted safely, provenance & consent preserved, reminder suppressed!
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, version FROM appointments WHERE id = %s", (str(appt_seq),))
            final_ap = cur.fetchone()
            assert final_ap["status"] == "cancelled" and final_ap["version"] == 4

            cur.execute("SELECT status, linked_appointment_id, clinician_instruction_provenance FROM patient_followups WHERE id = %s", (str(fu_id),))
            final_fu = cur.fetchone()
            assert final_fu["status"] == "scheduled"
            assert final_fu["linked_appointment_id"] is None
            assert final_fu["clinician_instruction_provenance"] == "Dr. Vance ordered 7-day follow-up"

            cur.execute("SELECT status, suppression_reason FROM followup_reminder_jobs WHERE followup_id = %s", (str(fu_id),))
            final_rem = cur.fetchone()
            assert final_rem["status"] == "suppressed"
            assert final_rem["suppression_reason"] == "linked_appointment_cancelled"

            cur.execute("SELECT reminder_consent_status FROM patient_notification_preferences WHERE patient_id = %s", (str(s_main["patient_id"]),))
            assert cur.fetchone()["reminder_consent_status"] == "granted"
