"""Autonomous database-backed follow-up reminder worker with atomic claims and duplicate suppression."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.schemas.lifecycle import ReminderWorkerRunResponse
from app.services.notification_service import (
    InAppNotificationChannel,
    StubExternalChannelAdapter,
    build_privacy_preserving_notification_copy,
)
from app.services.recovery_ledger import record_audit_event

logger = logging.getLogger("careloop.reminder_worker")
IST_TZ = ZoneInfo("Asia/Kolkata")
MAX_REMINDER_ATTEMPTS = 3


class SimulatedReminderFaultError(RuntimeError):
    """Test-only fault injection exception for reminder worker retry and crash tests."""


@dataclass
class ReminderWorkerHooks:
    """Internal test-only fault hooks for autonomous reminder worker tests (never exposed via HTTP)."""

    fail_transient_delivery: bool = False
    fail_after_insert_before_commit: bool = False


def claim_due_reminder_jobs(*, worker_id: str, batch_size: int = 10, lease_seconds: int = 30) -> List[Dict[str, Any]]:
    """Atomically claim due scheduled reminder jobs using FOR UPDATE SKIP LOCKED and leases."""
    claims: List[Dict[str, Any]] = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM followup_reminder_jobs
                WHERE status IN ('scheduled', 'in_progress')
                  AND scheduled_for <= now()
                  AND (next_retry_at IS NULL OR next_retry_at <= now())
                  AND (locked_until IS NULL OR locked_until <= now())
                ORDER BY scheduled_for ASC, created_at ASC
                LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (batch_size,),
            )
            rows = cur.fetchall()
            for row in rows:
                claim_token = uuid4()
                cur.execute(
                    """
                    UPDATE followup_reminder_jobs
                    SET worker_claim_token = %s,
                        lease_epoch = lease_epoch + 1,
                        locked_until = now() + (%s * interval '1 second'),
                        status = 'in_progress',
                        attempts = attempts + 1,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING *
                    """,
                    (str(claim_token), lease_seconds, str(row["id"])),
                )
                claims.append(dict(cur.fetchone()))
        conn.commit()
    return claims


def sweep_overdue_followups() -> int:
    """Mark past-due scheduled/due follow-ups cleanly as overdue without modifying completed/booked ones."""
    today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE patient_followups
                SET status = 'overdue',
                    requires_staff_intervention = CASE
                        WHEN window_end_ist IS NOT NULL AND window_end_ist < %s THEN true
                        WHEN recommended_date_ist <= (%s - interval '3 days')::date THEN true
                        ELSE requires_staff_intervention
                    END,
                    intervention_reason = CASE
                        WHEN window_end_ist IS NOT NULL AND window_end_ist < %s THEN coalesce(intervention_reason, 'followup_overdue_past_window')
                        ELSE intervention_reason
                    END,
                    updated_at = now()
                WHERE recommended_date_ist < %s
                  AND status IN ('scheduled', 'due')
                  AND linked_appointment_id IS NULL
                RETURNING id
                """,
                (today_ist, today_ist, today_ist, today_ist),
            )
            cnt = len(cur.fetchall())
        conn.commit()
    return cnt


def _suppress_job_fenced(
    *,
    job: Dict[str, Any],
    reason: str,
    worker_id: str,
) -> str:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE followup_reminder_jobs
                SET status = 'suppressed',
                    suppression_reason = %s,
                    worker_claim_token = NULL,
                    locked_until = NULL,
                    updated_at = now()
                WHERE id = %s
                  AND worker_claim_token = %s
                  AND lease_epoch = %s
                RETURNING id
                """,
                (reason, str(job["id"]), str(job["worker_claim_token"]), job["lease_epoch"]),
            )
            if cur.fetchone() is None:
                conn.rollback()
                return "stale_fenced"
        record_audit_event(
            conn,
            actor_type="recovery_worker",
            actor_id=worker_id,
            entity_type="followup_reminder_job",
            entity_id=str(job["id"]),
            action="reminder_suppressed",
            reason=reason,
        )
        conn.commit()
    return "suppressed"


def _process_single_reminder_job(
    job: Dict[str, Any],
    *,
    worker_id: str,
    hooks: Optional[ReminderWorkerHooks] = None,
) -> str:
    hook_cfg = hooks or ReminderWorkerHooks()
    job_id = job["id"]
    claim_token = job["worker_claim_token"]
    lease_epoch = job["lease_epoch"]
    attempts = int(job["attempts"])

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Re-verify current follow-up, linked bookings, notification consent, and snooze state
                cur.execute(
                    """
                    SELECT * FROM patient_followups WHERE id = %s FOR SHARE
                    """,
                    (str(job["followup_id"]),),
                )
                fu = cur.fetchone()
                if fu is None or fu["status"] in {"appointment_booked", "completed", "withdrawn", "cancelled"} or fu.get("linked_appointment_id") is not None:
                    conn.rollback()
                    return _suppress_job_fenced(job=job, reason="followup_already_booked_or_closed", worker_id=worker_id)

                # Independent check against appointments table in case verified booking arrived concurrently
                cur.execute(
                    """
                    SELECT id FROM appointments
                    WHERE followup_id = %s AND status IN ('confirmed', 'checked_in', 'completed')
                    LIMIT 1
                    """,
                    (str(job["followup_id"]),),
                )
                if cur.fetchone() is not None:
                    conn.rollback()
                    return _suppress_job_fenced(job=job, reason="verified_booking_exists", worker_id=worker_id)

                # Verify explicit patient notification consent
                cur.execute(
                    """
                    SELECT reminder_consent_status, snoozed_until
                    FROM patient_notification_preferences
                    WHERE patient_id = %s
                    """,
                    (str(job["recipient_patient_id"]),),
                )
                pref = cur.fetchone()
                if pref is None or pref["reminder_consent_status"] != "granted":
                    conn.rollback()
                    return _suppress_job_fenced(
                        job=job,
                        reason=f"consent_{pref['reminder_consent_status'] if pref else 'not_requested'}",
                        worker_id=worker_id,
                    )

                # If patient has no remaining active access credentials when previous credentials were explicitly revoked
                cur.execute(
                    """
                    SELECT
                        count(*) FILTER (WHERE revoked_at IS NOT NULL) AS revoked_cnt,
                        count(*) FILTER (WHERE revoked_at IS NULL AND expires_at > now()) AS valid_cnt
                    FROM patient_access_credentials
                    WHERE patient_id = %s
                    """,
                    (str(job["recipient_patient_id"]),),
                )
                cred_stats = cur.fetchone()
                if cred_stats and cred_stats["revoked_cnt"] > 0 and cred_stats["valid_cnt"] == 0:
                    conn.rollback()
                    return _suppress_job_fenced(job=job, reason="patient_authorization_revoked", worker_id=worker_id)

                if pref.get("snoozed_until") and pref["snoozed_until"] > datetime.now(timezone.utc):
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET status = 'scheduled',
                            scheduled_for = %s,
                            attempts = GREATEST(0, attempts - 1),
                            worker_claim_token = NULL,
                            locked_until = NULL,
                            updated_at = now()
                        WHERE id = %s AND worker_claim_token = %s AND lease_epoch = %s
                        """,
                        (pref["snoozed_until"], str(job_id), str(claim_token), lease_epoch),
                    )
                    conn.commit()
                    return "snoozed"

                if hook_cfg.fail_transient_delivery:
                    raise SimulatedReminderFaultError("Simulated transient reminder delivery failure.")

                channel_name = job.get("channel") or "in_app"
                dispatcher = InAppNotificationChannel() if channel_name == "in_app" else StubExternalChannelAdapter(channel_name)
                payload = build_privacy_preserving_notification_copy(fu.get("recommended_date_ist"))
                delivery_status = dispatcher.deliver(cur=cur, job_row=job, notification_payload=payload)

                if hook_cfg.fail_after_insert_before_commit:
                    raise SimulatedReminderFaultError("Simulated worker crash after insert before commit.")

                cur.execute(
                    """
                    UPDATE followup_reminder_jobs
                    SET status = 'sent',
                        delivered_at = now(),
                        last_error_category = NULL,
                        worker_claim_token = NULL,
                        locked_until = NULL,
                        updated_at = now()
                    WHERE id = %s
                      AND worker_claim_token = %s
                      AND lease_epoch = %s
                      AND locked_until >= now()
                    RETURNING id
                    """,
                    (str(job_id), str(claim_token), lease_epoch),
                )
                if cur.fetchone() is None:
                    conn.rollback()
                    return "stale_fenced"

                if job["reminder_type"] == "due_date" and fu["status"] == "scheduled":
                    cur.execute(
                        "UPDATE patient_followups SET status = 'due', updated_at = now() WHERE id = %s",
                        (str(fu["id"]),),
                    )

            record_audit_event(
                conn,
                actor_type="recovery_worker",
                actor_id=worker_id,
                entity_type="followup_reminder_job",
                entity_id=str(job_id),
                action="reminder_notification_persisted",
                metadata={"channel": channel_name, "delivery_status": delivery_status, "reminder_type": job["reminder_type"]},
            )
            conn.commit()
        return "sent_in_app"
    except Exception as exc:
        err_code = type(exc).__name__
        exhausted = attempts >= MAX_REMINDER_ATTEMPTS
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                if exhausted:
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET status = 'escalated',
                            last_error_category = %s,
                            worker_claim_token = NULL,
                            locked_until = NULL,
                            updated_at = now()
                        WHERE id = %s AND worker_claim_token = %s AND lease_epoch = %s
                        RETURNING followup_id
                        """,
                        (err_code, str(job_id), str(claim_token), lease_epoch),
                    )
                    esc_row = cur.fetchone()
                    if esc_row:
                        cur.execute(
                            """
                            UPDATE patient_followups
                            SET requires_staff_intervention = true,
                                intervention_reason = coalesce(intervention_reason, 'reminder_delivery_escalated'),
                                updated_at = now()
                            WHERE id = %s
                            """,
                            (str(esc_row["followup_id"]),),
                        )
                else:
                    delay_s = min(60, 5 * (2 ** max(0, attempts - 1)))
                    cur.execute(
                        """
                        UPDATE followup_reminder_jobs
                        SET status = 'scheduled',
                            last_error_category = %s,
                            next_retry_at = now() + (%s * interval '1 second'),
                            worker_claim_token = NULL,
                            locked_until = NULL,
                            updated_at = now()
                        WHERE id = %s AND worker_claim_token = %s AND lease_epoch = %s
                        """,
                        (err_code, delay_s, str(job_id), str(claim_token), lease_epoch),
                    )
            err_conn.commit()
        return "escalated" if exhausted else "retried"


def run_reminder_sweep(
    *,
    worker_id: Optional[str] = None,
    batch_size: int = 10,
    lease_seconds: int = 30,
    hooks: Optional[ReminderWorkerHooks] = None,
) -> ReminderWorkerRunResponse:
    """Execute one bounded reminder sweep across overdue follow-ups and due scheduled reminder jobs."""
    t0 = time.perf_counter()
    wid = worker_id or f"rem-worker-{uuid4().hex[:8]}"
    sweep_overdue_followups()
    claims = claim_due_reminder_jobs(worker_id=wid, batch_size=batch_size, lease_seconds=lease_seconds)
    out = ReminderWorkerRunResponse(claimed=len(claims))

    for job in claims:
        outcome = _process_single_reminder_job(job, worker_id=wid, hooks=hooks)
        if outcome == "sent_in_app":
            out.sent_in_app += 1
        elif outcome in {"suppressed", "snoozed"}:
            out.suppressed += 1
        elif outcome == "retried":
            out.retried += 1
        elif outcome == "escalated":
            out.escalated += 1
        elif outcome not in {"stale_fenced"}:
            out.errors += 1

    out.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return out


def trigger_synthetic_due_reminder_demo(
    *,
    followup_id: UUID,
    reminder_type: str = "due_date",
    staff_id: UUID,
    run_worker_now: bool = True,
) -> ReminderWorkerRunResponse:
    """Development/staff-restricted trigger for seeding one immediate due reminder job without altering system clock."""
    settings = get_settings()
    if settings.app_env.lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "demo_trigger_disabled_in_production", "message": "Demo reminder triggers are disabled in production."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, patient_id, clinic_id, recommended_date_ist, status FROM patient_followups WHERE id = %s",
                (str(followup_id),),
            )
            fu = cur.fetchone()
            if fu is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "followup_not_found"})
            if fu["status"] in {"appointment_booked", "completed", "withdrawn", "cancelled", "awaiting_clarification"}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "followup_ineligible_for_demo_reminder", "message": f"Follow-up is '{fu['status']}'."},
                )

            rec_date = fu["recommended_date_ist"] or datetime.now(timezone.utc).astimezone(IST_TZ).date()
            occurrence = f"{rec_date.isoformat()}:{reminder_type}"
            cur.execute(
                """
                INSERT INTO followup_reminder_jobs (
                    followup_id, patient_id, recipient_patient_id,
                    reminder_type, schedule_occurrence, scheduled_for, channel, status
                )
                VALUES (%s, %s, %s, %s, %s, now() - interval '5 seconds', 'in_app', 'scheduled')
                ON CONFLICT (followup_id, schedule_occurrence, recipient_patient_id, channel)
                DO UPDATE SET
                    scheduled_for = CASE
                        WHEN followup_reminder_jobs.status = 'scheduled' THEN now() - interval '5 seconds'
                        ELSE followup_reminder_jobs.scheduled_for
                    END,
                    updated_at = now()
                """,
                (str(fu["id"]), str(fu["patient_id"]), str(fu["patient_id"]), reminder_type, occurrence),
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff_id),
            entity_type="patient_followup",
            entity_id=str(followup_id),
            action="demo_due_reminder_triggered",
            clinic_id=fu["clinic_id"],
            metadata={"reminder_type": reminder_type},
        )
        conn.commit()

    if run_worker_now:
        return run_reminder_sweep(worker_id=f"staff-demo-{str(staff_id)[:8]}")
    return ReminderWorkerRunResponse()
