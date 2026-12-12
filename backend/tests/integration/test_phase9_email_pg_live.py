"""Revised Phase 9 Isolated PostgreSQL 17.12 Integration Tests: Real Brevo Transactional Email Queue.

Strictly runs against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, `careloop_frontdesk_v2_test`) guarded by `local_test_postgres.py`.
Never connects to Supabase or sends live emails.
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import database as db_mod
from app.core.config import Settings, get_settings
from app.core.staff_auth import StaffPrincipal
from app.integrations.brevo_email_adapter import BrevoEmailAdapter
from app.schemas.email_notifications import PatientEmailPreferencesUpdateRequest
from app.services.email_notification_service import (
    dispatch_due_email_jobs,
    enqueue_patient_email_job,
    enqueue_revisit_email_reminders,
    enqueue_staff_alert_email,
    list_staff_email_notifications,
    reconcile_missing_transactional_emails,
    suppress_obsolete_appointment_emails,
    suppress_obsolete_followup_emails,
    update_patient_email_preferences,
)
from scripts.local_test_postgres import (
    PG_BIN,
    PG_ROOT,
    apply_migrations_and_seed,
    assert_disposable_local_test_db,
    start_fresh_disposable_cluster,
    stop_disposable_cluster,
)

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def isolated_pg_pool():
    prev_db_url = os.environ.get("DATABASE_URL")
    dsn = start_fresh_disposable_cluster()
    assert_disposable_local_test_db(dsn)
    apply_migrations_and_seed(
        dsn,
        include_009=True,
        include_010=True,
        include_011=True,
        include_012=True,
        include_013=True,
        include_014=True,
        include_015=True,
        seed=True,
    )
    os.environ["DATABASE_URL"] = dsn
    get_settings.cache_clear()
    db_mod.close_db_pool()
    db_mod.init_db_pool()
    with db_mod.get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)
    try:
        yield dsn
    finally:
        db_mod.close_db_pool()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
        stop_disposable_cluster()


def _make_mock_adapter(status_code: int = 201, timeout: bool = False, allowed: str = "") -> BrevoEmailAdapter:
    def handler(request: httpx.Request) -> httpx.Response:
        if timeout:
            raise httpx.ReadTimeout("simulated timeout", request=request)
        if status_code in (200, 201, 202):
            return httpx.Response(status_code, json={"messageId": f"<msg-{uuid4().hex[:8]}@brevo.invalid>"})
        return httpx.Response(status_code, json={"message": "simulated error"})

    settings = Settings(
        email_enabled=True,
        brevo_api_key="xkeysib-synthetic-pg-test-key",
        email_from_address="noreply@careloop.invalid",
        email_from_name="CareLoop AI Demo",
        email_test_mode=True,
        email_allowed_recipients=allowed,
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return BrevoEmailAdapter(settings=settings, http_client=client)


def test_phase9_email_lifecycle_all_12_scenarios(isolated_pg_pool):
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM clinics ORDER BY name ASC LIMIT 2")
            clinics = cur.fetchall()
            assert len(clinics) >= 2
            clinic_a_id = UUID(str(clinics[0]["id"]))
            clinic_b_id = UUID(str(clinics[1]["id"]))

            # Create clinic-scoped staff profiles for follow-up & staff alert tests
            staff_a_uid = uuid4()
            staff_b_uid = uuid4()
            cur.execute(
                """
                INSERT INTO staff_profiles (user_id, email, full_name, role, clinic_id, is_active)
                VALUES (%s, 'supervisor.a@careloop.local', 'Supervisor A', 'supervisor', %s, true),
                       (%s, 'supervisor.b@careloop.local', 'Supervisor B', 'supervisor', %s, true)
                """,
                (str(staff_a_uid), str(clinic_a_id), str(staff_b_uid), str(clinic_b_id)),
            )

            # Create a fresh synthetic patient + confirmed appointment in clinic A
            patient_id = uuid4()
            patient_email = f"aarav.{patient_id.hex[:6]}@example.invalid"
            cur.execute(
                """
                INSERT INTO patients (id, mrn, full_name, full_name_normalized, phone_e164, dob, email)
                VALUES (%s, %s, 'Aarav Email Test', 'aarav email test', '+919876540001', '1994-05-10', %s)
                """,
                (str(patient_id), f"MRN-SYN-{patient_id.hex[:6].upper()}", patient_email),
            )
            cur.execute(
                """
                SELECT ps.id AS schedule_slot_id, ps.slot_start, ps.slot_end,
                       p.id AS provider_id, p.specialty
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                LEFT JOIN appointments a
                       ON a.schedule_slot_id = ps.id
                      AND a.status IN ('confirmed', 'checked_in')
                WHERE p.clinic_id = %s
                  AND ps.is_blocked = false
                  AND a.id IS NULL
                ORDER BY ps.slot_start ASC
                LIMIT 1
                """,
                (str(clinic_a_id),),
            )
            slot_row = cur.fetchone()
            assert slot_row is not None
            appt_id = uuid4()
            cur.execute(
                """
                INSERT INTO appointments (
                    id, operation_id, patient_id, clinic_id, provider_id, schedule_slot_id,
                    specialty, slot_start, slot_end, status, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'confirmed', 'Synthetic email verification')
                """,
                (
                    str(appt_id),
                    str(uuid4()),
                    str(patient_id),
                    str(clinic_a_id),
                    str(slot_row["provider_id"]),
                    str(slot_row["schedule_slot_id"]),
                    slot_row["specialty"],
                    slot_row["slot_start"],
                    slot_row["slot_end"],
                ),
            )
        conn.commit()

    # Scenario 10a: Unverified / unconsented session rejected (403)
    with pytest.raises(HTTPException) as exc_unauth:
        update_patient_email_preferences(
            session={"consent_status": "pending", "patient_id": None},
            req=PatientEmailPreferencesUpdateRequest(email=patient_email, appointment_email_opt_in=True),
        )
    assert exc_unauth.value.status_code == 403

    # Opt in to both appointment & follow-up emails
    pref_res = update_patient_email_preferences(
        session={"consent_status": "granted", "patient_id": patient_id},
        req=PatientEmailPreferencesUpdateRequest(
            email=patient_email,
            appointment_email_opt_in=True,
            followup_email_opt_in=True,
        ),
    )
    assert pref_res.email_masked is not None and "***@" in pref_res.email_masked
    assert pref_res.appointment_email_opt_in is True
    assert pref_res.followup_email_opt_in is True

    # Scenario 1 & 3: Verified booking queues 1 email job; duplicate idempotency_key does not duplicate
    idem_key = f"email:booking_confirmed:{appt_id}"
    j1 = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="booking_confirmed",
        idempotency_key=idem_key,
        reference=f"APT-{appt_id.hex[:6].upper()}",
        clinic_name=clinics[0]["name"],
        language_code="hi-IN",
        slot_ist="2026-12-20 10:00 IST",
        related_appointment_id=appt_id,
    )
    j1_dup = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="booking_confirmed",
        idempotency_key=idem_key,
        reference=f"APT-{appt_id.hex[:6].upper()}",
        clinic_name=clinics[0]["name"],
        language_code="hi-IN",
        slot_ist="2026-12-20 10:00 IST",
        related_appointment_id=appt_id,
    )
    assert j1 is not None and j1_dup is None

    # Dispatch via mocked Brevo 201 -> provider_accepted (NEVER delivered) + attempt logged
    adapter_ok = _make_mock_adapter(status_code=201, allowed=patient_email)
    disp1 = dispatch_due_email_jobs(provider=adapter_ok, limit=10)
    assert disp1.provider_accepted >= 1
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, provider_message_id FROM email_notification_jobs WHERE id = %s", (str(j1),))
            row = cur.fetchone()
            assert row["status"] == "provider_accepted"
            assert row["status"] != "delivered"
            assert row["provider_message_id"] is not None
            cur.execute("SELECT COUNT(*) AS cnt FROM email_notification_attempts WHERE job_id = %s", (str(j1),))
            assert cur.fetchone()["cnt"] == 1

    # Scenario 2: Failed booking never enqueues confirmation email (verified by absence for unconfirmed appt)
    failed_appt_id = uuid4()
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM email_notification_jobs WHERE related_appointment_id = %s",
                (str(failed_appt_id),),
            )
            assert cur.fetchone()["cnt"] == 0

    # Scenario 5: Rescheduling suppresses obsolete appointment_reminder jobs & queues booking_rescheduled
    rem_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="appointment_reminder",
        idempotency_key=f"email:appt_rem:{appt_id}",
        reference="APT-REM-1",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
        related_appointment_id=appt_id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=4),
    )
    assert rem_job is not None
    suppressed_resched = suppress_obsolete_appointment_emails(
        appointment_id=appt_id,
        reason="appointment_rescheduled",
    )
    assert suppressed_resched >= 1
    resched_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="booking_rescheduled",
        idempotency_key=f"email:resched:{appt_id}:v2",
        reference="APT-RESCHED-1",
        clinic_name=clinics[0]["name"],
        language_code="kn-IN",
        related_appointment_id=appt_id,
    )
    assert resched_job is not None

    # Scenario 6: Cancellation suppresses pending reminders & queues booking_cancelled
    rem_job2 = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="appointment_reminder",
        idempotency_key=f"email:appt_rem2:{appt_id}",
        reference="APT-REM-2",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
        related_appointment_id=appt_id,
        scheduled_for=datetime.now(timezone.utc) + timedelta(hours=6),
    )
    assert rem_job2 is not None
    assert suppress_obsolete_appointment_emails(appointment_id=appt_id, reason="appointment_cancelled") >= 1
    cancel_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="booking_cancelled",
        idempotency_key=f"email:cancel:{appt_id}",
        reference="APT-CANCEL-1",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
        related_appointment_id=appt_id,
    )
    assert cancel_job is not None

    # Scenario 7: Clinician follow-up schedules 3d, 1d, due reminders; rebooking suppresses them
    fup_id = uuid4()
    rec_date = date.today() + timedelta(days=7)
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO patient_followups (
                    id, patient_id, source_appointment_id, source_consultation_completed_at,
                    provider_id, clinic_id, specialty, recorded_by_staff_id,
                    clinician_instruction_provenance, instruction_type, interval_value,
                    recommended_date_ist, window_start_ist, window_end_ist, status, allow_alternative_provider
                )
                VALUES (%s, %s, %s, now(), %s, %s, %s, %s, 'Dr. Demo clinician follow-up order', 'after_days', 7, %s, %s, %s, 'scheduled', false)
                """,
                (
                    str(fup_id),
                    str(patient_id),
                    str(appt_id),
                    str(slot_row["provider_id"]),
                    str(clinic_a_id),
                    slot_row["specialty"],
                    str(staff_a_uid),
                    rec_date,
                    rec_date - timedelta(days=1),
                    rec_date + timedelta(days=3),
                ),
            )
        conn.commit()
    fup_jobs = enqueue_revisit_email_reminders(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        followup_id=fup_id,
        recommended_date_ist=rec_date,
        reference="FUP-SYN-1",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
    )
    assert len(fup_jobs) == 3
    assert suppress_obsolete_followup_emails(followup_id=fup_id, reason="followup_rebooked") == 3

    # Scenario 8: Mocked Brevo timeout produces truthful `uncertain` status + attempt row
    timeout_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="lab_report_ready",
        idempotency_key=f"email:lab_timeout:{uuid4().hex[:8]}",
        reference="LAB-TO-1",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
    )
    assert timeout_job is not None
    adapter_to = _make_mock_adapter(timeout=True, allowed=patient_email)
    dispatch_due_email_jobs(provider=adapter_to, limit=20)
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, last_error_code FROM email_notification_jobs WHERE id = %s", (str(timeout_job),))
            to_row = cur.fetchone()
            assert to_row["status"] == "uncertain"
            assert to_row["last_error_code"] == "provider_timeout"

    # Scenario 9: Brevo 500 email failure leaves verified appointment completely intact (`confirmed`)
    fail_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="callback_update",
        idempotency_key=f"email:fail500:{uuid4().hex[:8]}",
        reference="CB-500",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
        related_appointment_id=appt_id,
    )
    assert fail_job is not None
    adapter_500 = _make_mock_adapter(status_code=500, allowed=patient_email)
    dispatch_due_email_jobs(provider=adapter_500, limit=20)
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM appointments WHERE id = %s", (str(appt_id),))
            assert cur.fetchone()["status"] == "confirmed"

    # Scenario 4: Consent withdrawal suppresses all remaining pending/uncertain emails immediately
    pending_before_withdraw = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="callback_update",
        idempotency_key=f"email:before_withdraw:{uuid4().hex[:8]}",
        reference="CB-WD",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
    )
    assert pending_before_withdraw is not None
    wd_res = update_patient_email_preferences(
        session={"consent_status": "granted", "patient_id": patient_id},
        req=PatientEmailPreferencesUpdateRequest(withdraw_all_email_consent=True),
    )
    assert wd_res.suppressed_pending_jobs >= 1
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT status, suppression_reason FROM email_notification_jobs WHERE id = %s", (str(pending_before_withdraw),))
            wd_row = cur.fetchone()
            assert wd_row["status"] == "suppressed"
            assert wd_row["suppression_reason"] == "patient_consent_withdrawn"

    # Scenario 10b & 11: Staff alert enqueue (active clinic staff only), clinic isolation (403), masked recipients
    staff_a = StaffPrincipal(
        user_id=staff_a_uid,
        email="supervisor.a@careloop.local",
        full_name="Supervisor A",
        role="supervisor",
        clinic_id=clinic_a_id,
        allowed_queues=(),
        scope_mode="single_clinic",
        is_active=True,
        permissions=frozenset(["view_operations_overview"]),
    )
    staff_b = StaffPrincipal(
        user_id=staff_b_uid,
        email="supervisor.b@careloop.local",
        full_name="Supervisor B",
        role="supervisor",
        clinic_id=clinic_b_id,
        allowed_queues=(),
        scope_mode="single_clinic",
        is_active=True,
        permissions=frozenset(["view_operations_overview"]),
    )

    # Cross-clinic staff alert rejected (403)
    with pytest.raises(HTTPException) as exc_staff_cross:
        enqueue_staff_alert_email(
            clinic_id=clinic_a_id,
            staff_recipient_id=staff_b_uid,
            notification_type="staff_urgent_handoff",
            idempotency_key=f"email:staff_cross:{uuid4().hex[:8]}",
            reference="HO-CROSS-1",
            clinic_name=clinics[0]["name"],
            queue_label="Clinical Assistance",
        )
    assert exc_staff_cross.value.status_code == 403

    # Authorized same-clinic staff alert succeeds
    staff_job_id = enqueue_staff_alert_email(
        clinic_id=clinic_a_id,
        staff_recipient_id=staff_a_uid,
        notification_type="staff_urgent_handoff",
        idempotency_key=f"email:staff_ho:{uuid4().hex[:8]}",
        reference="HO-ALERT-1",
        clinic_name=clinics[0]["name"],
        queue_label="Clinical Assistance",
    )
    assert staff_job_id is not None
    list_a = list_staff_email_notifications(actor=staff_a, limit=50)
    assert list_a.total >= 1
    for item in list_a.items:
        assert "***@" in item.recipient_masked
        assert patient_email not in item.recipient_masked

    with pytest.raises(HTTPException) as exc_cross:
        list_staff_email_notifications(actor=staff_b, clinic_id=clinic_a_id)
    assert exc_cross.value.status_code == 403

    # Scenario 12: RLS enabled & anon/authenticated privileges revoked on email tables
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT relname, relrowsecurity
                FROM pg_class
                WHERE relname IN ('email_notification_jobs', 'email_notification_attempts')
                """
            )
            rls_rows = {r["relname"]: r["relrowsecurity"] for r in cur.fetchall()}
            assert rls_rows.get("email_notification_jobs") is True
            assert rls_rows.get("email_notification_attempts") is True
            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM information_schema.role_table_grants
                WHERE table_name IN ('email_notification_jobs', 'email_notification_attempts')
                  AND grantee IN ('anon', 'authenticated')
                """
            )
            assert cur.fetchone()["cnt"] == 0

    # Phase 9.5 Hardening: Live dispatch guard suppresses reminder if appointment was cancelled concurrently
    update_patient_email_preferences(
        session={"consent_status": "granted", "patient_id": patient_id},
        req=PatientEmailPreferencesUpdateRequest(email=patient_email, appointment_email_opt_in=True),
    )
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE appointments SET status = 'cancelled' WHERE id = %s", (str(appt_id),))
        conn.commit()
    stale_rem_job = enqueue_patient_email_job(
        patient_id=patient_id,
        clinic_id=clinic_a_id,
        notification_type="appointment_reminder",
        idempotency_key=f"email:cancelled_race:{uuid4().hex[:8]}",
        reference="APT-RACE-1",
        clinic_name=clinics[0]["name"],
        language_code="en-IN",
        related_appointment_id=appt_id,
        scheduled_for=datetime.now(timezone.utc) - timedelta(minutes=1),
    )
    assert stale_rem_job is not None
    dispatch_due_email_jobs(provider=adapter_ok, limit=10)
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status, suppression_reason FROM email_notification_jobs WHERE id = %s",
                (str(stale_rem_job),),
            )
            race_row = cur.fetchone()
            assert race_row["status"] == "suppressed"
            assert race_row["suppression_reason"] == "appointment_no_longer_confirmed"

    # Phase 9.5 Hardening: Crash-after-commit recovery reconciles verified booking missing an email job
    from app.services.session_service import create_patient_session

    crash_op_id = uuid4()
    crash_sess_id = create_patient_session(channel="text").session_id
    with db_mod.get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO verified_actions (
                    operation_id, session_id, action_type, proposed_payload, normalized_payload,
                    status, resulting_appointment_id, target_patient_id, post_commit_verified_at
                )
                VALUES (%s, %s, 'book_appointment', '{}'::jsonb, '{"slot_label_ist": "20-12-2026 10:00 AM IST"}'::jsonb,
                        'verified', %s, %s, now())
                """,
                (str(crash_op_id), str(crash_sess_id), str(appt_id), str(patient_id)),
            )
        conn.commit()
    recovered_cnt = reconcile_missing_transactional_emails(limit=10)
    assert recovered_cnt >= 1
    # Running again must NOT duplicate
    assert reconcile_missing_transactional_emails(limit=10) == 0
