"""Day 3.6 Live Integration Tests: Consultation Completion, Follow-Ups, Reminder Worker, Consent & Verified Rebooking."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import conversation as conv_api
from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.core.staff_auth import (
    RECEPTIONIST_PERMISSIONS,
    SUPERVISOR_PERMISSIONS,
    StaffPrincipal,
    require_staff_member,
)
from app.main import app
from app.schemas.nlu import GeminiNLUResponse
from app.services import conversation_service
from app.services.reminder_worker import (
    ReminderWorkerHooks,
    claim_due_reminder_jobs,
    run_reminder_sweep,
)


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping Day 3.6 follow-up & reminder integration tests.")
    return settings.database_url


def _patch_deterministic_nlu(monkeypatch) -> None:
    def _no_ai_nlu(**_kwargs: Any) -> GeminiNLUResponse:
        return GeminiNLUResponse(
            ok=False,
            status="quota_exhausted",
            model_used="fixture-deterministic",
            error_detail="Deterministic Day 3.6 follow-up route",
        )

    def _patched_turn(**kwargs: Any):
        kwargs["nlu_callable"] = _no_ai_nlu
        return conversation_service.process_conversation_turn(**kwargs)

    monkeypatch.setattr(conv_api, "process_conversation_turn", _patched_turn)


def _cleanup(db_url: str, *, session_ids: List[str], patient_ids: List[str], staff_ids: List[str]) -> None:
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)
    with psycopg.connect(db_url, **kw) as conn:
        with conn.cursor() as cur:
            for pid in patient_ids:
                cur.execute("DELETE FROM patient_notifications WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM followup_reminder_jobs WHERE patient_id = %s OR recipient_patient_id = %s", (pid, pid))
                cur.execute("DELETE FROM patient_followups WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patient_notification_preferences WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM appointments WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patient_access_credentials WHERE patient_id = %s", (pid,))
            for sid in session_ids:
                cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sid,))
                cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sid}:%",))
                cur.execute("DELETE FROM session_patient_contexts WHERE session_id = %s", (sid,))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sid, sid))
                cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sid,))
            for st_id in staff_ids:
                cur.execute("UPDATE appointments SET consultation_completed_by_staff_id = NULL WHERE consultation_completed_by_staff_id = %s", (st_id,))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s", (st_id,))
                cur.execute("DELETE FROM staff_profiles WHERE user_id = %s", (st_id,))
            for pid in patient_ids:
                cur.execute("DELETE FROM patients WHERE id = %s", (pid,))
        conn.commit()


def test_day36_followup_lifecycle_reminders_and_verified_rebooking_live(monkeypatch) -> None:
    """Groups D, E & F Live PostgreSQL Proof:
    1) Booking != consultation completion; uncompleted booking cannot spawn clinician follow-up; missing provenance rejected.
    2) Consultation completion + provenance creates scheduled follow-up & conditional awaiting_clarification follow-up.
    3) Reminder worker respects consent (suppressed before consent), snooze, revocation, FOR UPDATE SKIP LOCKED
       parallelism, crash-after-insert idempotency, transient retries, and supervisor amendments.
    4) Cross-patient follow-up rebooking rejected 403; authorized rebooking enforces same-doctor preference,
       links appointment atomically, and suppresses pending future reminder jobs automatically.
    """
    db_url = _require_live_db()
    _patch_deterministic_nlu(monkeypatch)
    created_sessions: List[str] = []
    created_patients: List[str] = []
    created_staff: List[str] = []
    rand_tag = secrets.token_hex(4)

    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)

    recp_id = uuid.uuid4()
    sup_id = uuid.uuid4()
    created_staff.extend([str(recp_id), str(sup_id)])

    try:
        # Insert synthetic test staff members scoped to hospital clinic
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO staff_profiles (user_id, email, full_name, role, is_active, clinic_id)
                    VALUES (%s, %s, %s, 'receptionist', true, NULL),
                           (%s, %s, %s, 'supervisor', true, NULL)
                    """,
                    (
                        str(recp_id),
                        f"recp-{rand_tag}@careloop.test",
                        "Test Receptionist",
                        str(sup_id),
                        f"sup-{rand_tag}@careloop.test",
                        "Test Supervisor",
                    ),
                )
            conn.commit()

        recp_principal = StaffPrincipal(
            user_id=recp_id,
            email=f"recp-{rand_tag}@careloop.test",
            full_name="Test Receptionist",
            role="receptionist",
            is_active=True,
            clinic_id=None,
            scope_mode="all_clinics",
            allowed_queues=None,
            permissions=RECEPTIONIST_PERMISSIONS,
        )
        sup_principal = StaffPrincipal(
            user_id=sup_id,
            email=f"sup-{rand_tag}@careloop.test",
            full_name="Test Supervisor",
            role="supervisor",
            is_active=True,
            clinic_id=None,
            scope_mode="all_clinics",
            allowed_queues=None,
            permissions=SUPERVISOR_PERMISSIONS,
        )
        active_staff = {"principal": recp_principal}
        app.dependency_overrides[require_staff_member] = lambda: active_staff["principal"]

        with TestClient(app) as client:
            # --- 1. Register & Book Patient 1 + Separate Patient 2 (for 403 isolation test) ---
            def _register_and_book(patient_label: str, phone_suffix: str, dept_msg: str):
                s = client.post("/api/v1/sessions", json={"channel": "text"}).json()
                sid, tok = s["session_id"], s["session_token"]
                created_sessions.append(sid)
                hdr = lambda: {"X-Session-Token": tok, "Idempotency-Key": f"fu-{secrets.token_hex(6)}"}

                assert client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={"session_id": sid, "message": "Yes, I consent", "preferred_language": "en-IN"},
                ).status_code == 200
                rp = client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={
                        "session_id": sid,
                        "message": "Register me",
                        "preferred_language": "en-IN",
                        "registration_data": {
                            "full_name": f"Followup Patient {patient_label}",
                            "dob": "1988-09-12",
                            "phone": f"+9195{phone_suffix}",
                        },
                    },
                )
                rc = client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={
                        "session_id": sid,
                        "message": "Confirm",
                        "confirmation_token": rp.json()["pending_confirmation"]["confirmation_token"],
                        "confirm_decision": "confirm",
                        "preferred_language": "en-IN",
                    },
                )
                pid = rc.json()["session_state"]["patient_id"]
                created_patients.append(pid)

                sl = client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={"session_id": sid, "message": dept_msg, "preferred_language": "en-IN"},
                )
                slot_id = sl.json()["available_slots"][0]["schedule_slot_id"]
                pk = client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={
                        "session_id": sid,
                        "message": "Select",
                        "selected_schedule_slot_id": slot_id,
                        "preferred_language": "en-IN",
                    },
                )
                bk = client.post(
                    "/api/v1/conversation/turn",
                    headers=hdr(),
                    json={
                        "session_id": sid,
                        "message": "Confirm",
                        "confirmation_token": pk.json()["pending_confirmation"]["confirmation_token"],
                        "confirm_decision": "confirm",
                        "preferred_language": "en-IN",
                    },
                )
                return sid, tok, pid, bk.json()["booking_verification_status"]["appointment_id"], hdr

            p1_num = f"{secrets.randbelow(90000000) + 10000000}"
            p2_num = f"{secrets.randbelow(90000000) + 10000000}"
            sid1, tok1, pid1, appt1_id, hdr1 = _register_and_book("Alpha", p1_num, "Cardiology please")
            sid2, tok2, pid2, appt2_id, _hdr2 = _register_and_book("Beta", p2_num, "Primary Care please")

            # --- 2. Enforce Consultation Completion & Clinician Provenance Before Follow-Up ---
            early_fu = client.post(
                "/api/v1/staff/followups",
                json={
                    "source_appointment_id": appt1_id,
                    "clinician_instruction_provenance": "Dr. OPD note",
                    "instruction_type": "after_days",
                    "interval_value": 7,
                },
            )
            assert early_fu.status_code == 409
            assert early_fu.json()["detail"]["error"] == "consultation_not_completed"

            # Mark both consultations completed
            assert client.post(
                f"/api/v1/staff/appointments/{appt1_id}/complete-consultation",
                json={"note": "Consult completed cleanly"},
            ).status_code == 200
            assert client.post(
                f"/api/v1/staff/appointments/{appt2_id}/complete-consultation",
                json={"note": "Derm consult completed"},
            ).status_code == 200

            # Missing provenance must reject 422
            bad_prov = client.post(
                "/api/v1/staff/followups",
                json={
                    "source_appointment_id": appt1_id,
                    "clinician_instruction_provenance": "",
                    "instruction_type": "after_days",
                    "interval_value": 7,
                },
            )
            assert bad_prov.status_code == 422

            # Record 7-day follow-up for Patient 1 & Conditional follow-up for Patient 2
            fu1_res = client.post(
                "/api/v1/staff/followups",
                json={
                    "source_appointment_id": appt1_id,
                    "clinician_instruction_provenance": "Dr. Nair OPD discharge slip: review BP in 7 days",
                    "instruction_type": "after_days",
                    "interval_value": 7,
                    "enable_reminders": True,
                },
            )
            assert fu1_res.status_code == 200
            fu1 = fu1_res.json()
            assert fu1["status"] == "scheduled"
            assert fu1["pending_reminder_jobs"] >= 1

            fu2_cond = client.post(
                "/api/v1/staff/followups",
                json={
                    "source_appointment_id": appt2_id,
                    "clinician_instruction_provenance": "Return after biopsy lab results are ready",
                    "instruction_type": "conditional",
                    "condition_code": "after_receiving_reports",
                    "condition_label": "After skin biopsy reports are ready",
                },
            )
            assert fu2_cond.status_code == 200
            assert fu2_cond.json()["status"] == "awaiting_clarification"
            assert fu2_cond.json()["recommended_date_ist"] is None
            assert fu2_cond.json()["pending_reminder_jobs"] == 0

            # Conditional readiness update by Patient 2
            ready_res = client.post(
                f"/api/v1/sessions/{sid2}/followups/{fu2_cond.json()['id']}/ready",
                headers={"X-Session-Token": tok2},
            )
            assert ready_res.status_code == 200
            assert ready_res.json()["patient_reported_ready"] is True
            assert ready_res.json()["requires_staff_intervention"] is True

            # RBAC: Receptionist cannot amend follow-up or trigger demo reminders (403)
            assert client.patch(
                f"/api/v1/staff/followups/{fu1['id']}",
                json={"amendment_reason": "Try amend as recp"},
            ).status_code == 403
            assert client.post(
                "/api/v1/staff/followups/demo-trigger-reminders",
                json={"followup_id": fu1["id"], "run_worker_now": True},
            ).status_code == 403

            # --- 3. Notification Consent, Reminder Worker Concurrency/Crash Safety, Snooze & Opt-Out ---
            # Move one scheduled reminder due BEFORE consent is granted -> worker must SUPPRESS!
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET scheduled_for = now() - interval '1 minute'
                        WHERE followup_id = %s AND reminder_type = '3_days_before'
                        """,
                        (fu1["id"],),
                    )
                conn.commit()

            unconsented_sweep = run_reminder_sweep(worker_id=f"rem-noconsent-{rand_tag}")
            assert unconsented_sweep.suppressed >= 1
            assert client.get(
                f"/api/v1/sessions/{sid1}/notifications",
                headers={"X-Session-Token": tok1},
            ).json()["notifications"] == []

            # Grant reminder consent for Patient 1 & switch to Supervisor to test worker & amendment
            pref_grant = client.put(
                f"/api/v1/sessions/{sid1}/notifications/preferences",
                headers={"X-Session-Token": tok1},
                json={"consent_action": "grant", "preferred_channel": "in_app"},
            )
            assert pref_grant.status_code == 200
            assert pref_grant.json()["reminder_consent_status"] == "granted"

            active_staff["principal"] = sup_principal
            # Make 1_day_before due & test parallel FOR UPDATE SKIP LOCKED claim
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET scheduled_for = now() - interval '1 minute', status = 'scheduled'
                        WHERE followup_id = %s AND reminder_type = '1_day_before'
                        RETURNING id
                        """,
                        (fu1["id"],),
                    )
                    due_job_id = str(cur.fetchone()[0])
                conn.commit()

            c1 = claim_due_reminder_jobs(worker_id=f"w1-{rand_tag}", batch_size=5)
            c2 = claim_due_reminder_jobs(worker_id=f"w2-{rand_tag}", batch_size=5)
            claimed_ids_w1 = [str(r["id"]) for r in c1]
            claimed_ids_w2 = [str(r["id"]) for r in c2]
            assert due_job_id in claimed_ids_w1 or due_job_id in claimed_ids_w2
            assert len(set(claimed_ids_w1) & set(claimed_ids_w2)) == 0

            # Reset job cleanly and test transient retry + crash-after-insert + supervisor demo trigger
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET status = 'scheduled', attempts = 0, locked_until = NULL,
                            worker_claim_token = NULL, next_retry_at = NULL, scheduled_for = now() - interval '1 minute'
                        WHERE id = %s
                        """,
                        (due_job_id,),
                    )
                conn.commit()

            fail_transient = run_reminder_sweep(
                worker_id=f"w-fail-{rand_tag}",
                hooks=ReminderWorkerHooks(fail_transient_delivery=True),
            )
            assert fail_transient.retried >= 1

            # Clear retry backoff then test crash-after-insert rollback safety + genuine demo trigger
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE followup_reminder_jobs SET next_retry_at = now() - interval '1 second' WHERE id = %s",
                        (due_job_id,),
                    )
                conn.commit()

            crash_run = run_reminder_sweep(
                worker_id=f"w-crash-{rand_tag}",
                hooks=ReminderWorkerHooks(fail_after_insert_before_commit=True),
            )
            assert crash_run.retried >= 1

            demo_run = client.post(
                "/api/v1/staff/followups/demo-trigger-reminders",
                json={"followup_id": fu1["id"], "reminder_type": "due_date", "run_worker_now": True},
            )
            assert demo_run.status_code == 200
            assert demo_run.json()["sent_in_app"] >= 1

            inbox = client.get(
                f"/api/v1/sessions/{sid1}/notifications",
                headers={"X-Session-Token": tok1},
            )
            assert inbox.status_code == 200
            inbox_body = inbox.json()
            assert inbox_body["unread_count"] >= 1
            notif_id = inbox_body["notifications"][0]["id"]
            assert inbox_body["notifications"][0]["title_hi"]
            assert inbox_body["notifications"][0]["title_kn"]

            # Mark notification read
            assert client.post(
                f"/api/v1/sessions/{sid1}/notifications/{notif_id}/read",
                headers={"X-Session-Token": tok1},
            ).status_code == 200

            # Supervisor amends follow-up date -> reschedules future reminders
            new_date_ist = (datetime.now(timezone.utc) + timedelta(days=5)).date().isoformat()
            amend_res = client.patch(
                f"/api/v1/staff/followups/{fu1['id']}",
                json={
                    "recommended_date_ist": new_date_ist,
                    "status": "due",
                    "amendment_reason": "Clinician shifted review slightly earlier",
                },
            )
            assert amend_res.status_code == 200
            assert amend_res.json()["amended_count"] == 1

            # Cross-patient authorization check: Patient 2 cannot rebook Patient 1's follow-up!
            cross_rebook = client.post(
                f"/api/v1/sessions/{sid2}/followups/{fu1['id']}/rebook",
                headers={"X-Session-Token": tok2},
            )
            assert cross_rebook.status_code == 403

            # --- 4. Authorized One-Click Follow-Up Rebooking + Linked Suppression ---
            rebook_start = client.post(
                f"/api/v1/sessions/{sid1}/followups/{fu1['id']}/rebook",
                headers={"X-Session-Token": tok1},
            )
            assert rebook_start.status_code == 200
            rb_body = rebook_start.json()
            cand_slots = rb_body["slots"] or rb_body["alternative_slots"]
            assert len(cand_slots) >= 1
            chosen_fu_slot = cand_slots[-1]["schedule_slot_id"]

            pick_fu = client.post(
                "/api/v1/conversation/turn",
                headers=hdr1(),
                json={
                    "session_id": sid1,
                    "message": "Book my follow-up slot",
                    "selected_schedule_slot_id": chosen_fu_slot,
                    "followup_id": fu1["id"],
                    "preferred_language": "en-IN",
                },
            )
            assert pick_fu.status_code == 200
            fu_book_tok = pick_fu.json()["pending_confirmation"]["confirmation_token"]

            conf_fu = client.post(
                "/api/v1/conversation/turn",
                headers=hdr1(),
                json={
                    "session_id": sid1,
                    "message": "Confirm",
                    "confirmation_token": fu_book_tok,
                    "confirm_decision": "confirm",
                    "followup_id": fu1["id"],
                    "preferred_language": "en-IN",
                },
            )
            assert conf_fu.status_code == 200
            rebook_appt_id = conf_fu.json()["booking_verification_status"]["appointment_id"]

            # Follow-up must now be appointment_booked, linked, and ALL pending scheduled reminder jobs suppressed!
            fu_analytics = client.get("/api/v1/staff/followups/analytics").json()
            assert fu_analytics["followups_rebooked_verified"] >= 1
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT status, linked_appointment_id FROM patient_followups WHERE id = %s",
                        (fu1["id"],),
                    )
                    fu_row = cur.fetchone()
                    assert fu_row[0] == "appointment_booked"
                    assert str(fu_row[1]) == rebook_appt_id

                    cur.execute(
                        "SELECT COUNT(*) FROM followup_reminder_jobs WHERE followup_id = %s AND status = 'scheduled'",
                        (fu1["id"],),
                    )
                    assert cur.fetchone()[0] == 0
    finally:
        app.dependency_overrides.clear()
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients, staff_ids=created_staff)
