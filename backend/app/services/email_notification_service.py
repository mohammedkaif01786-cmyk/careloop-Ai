"""Revised Phase 9: Durable Transactional Email Queue, Consent Management & Worker Service.

Guarantees:
  - Email is strictly optional for booking; email failure NEVER rolls back a verified appointment.
  - Unique `idempotency_key` prevents duplicate confirmation/reminder emails.
  - Live consent re-validated at dispatch time; opt-out immediately suppresses pending jobs.
  - Rescheduling/cancellation suppresses obsolete reminders.
  - Provider acceptance (`provider_accepted`) is NEVER misrepresented as confirmed `delivered`.
  - All staff dashboard responses mask recipient email addresses and enforce clinic isolation.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.integrations.brevo_email_adapter import (
    BrevoEmailAdapter,
    EmailProviderAdapter,
    EmailSendPayload,
)
from app.schemas.email_notifications import (
    EmailNotificationJobItem,
    EmailWorkerDispatchSummary,
    PatientEmailPreferencesResponse,
    PatientEmailPreferencesUpdateRequest,
    StaffEmailNotificationsResponse,
)
from app.services.email_templates import render_transactional_email

IST_TZ = ZoneInfo("Asia/Kolkata")
_EMAIL_FORMAT_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _fmt_ist(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


def validate_email_format(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if not _EMAIL_FORMAT_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_email_format", "message": "Please provide a valid email address."},
        )
    return cleaned


def mask_email_address(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return None
    local, domain = email.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def update_patient_email_preferences(
    *,
    session: Dict[str, Any],
    req: PatientEmailPreferencesUpdateRequest,
) -> PatientEmailPreferencesResponse:
    """Update optional patient email, separate appointment/follow-up opt-ins, or withdraw consent."""
    patient_id = session.get("patient_id")
    if session.get("consent_status") != "granted" or not patient_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "patient_authorization_required", "message": "Verified patient session required."},
        )

    clean_email = validate_email_format(req.email) if req.email and req.email.strip() else None
    clean_rep_email = (
        validate_email_format(req.representative_contact_email)
        if req.representative_contact_email and req.representative_contact_email.strip()
        else None
    )

    appt_opt = False if req.withdraw_all_email_consent else bool(req.appointment_email_opt_in)
    fup_opt = False if req.withdraw_all_email_consent else bool(req.followup_email_opt_in)
    any_opt = appt_opt or fup_opt
    rem_consent = "revoked" if req.withdraw_all_email_consent else ("granted" if any_opt else "declined")

    suppressed_count = 0
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if clean_email is not None:
                cur.execute("UPDATE patients SET email = %s WHERE id = %s", (clean_email, str(patient_id)))
            cur.execute("SELECT email FROM patients WHERE id = %s", (str(patient_id),))
            pat_row = cur.fetchone()
            effective_email = pat_row["email"] if pat_row else None

            cur.execute(
                """
                INSERT INTO patient_notification_preferences (
                    patient_id, reminder_consent_status, consent_recorded_at, consent_revoked_at,
                    email_opt_in, appointment_email_opt_in, followup_email_opt_in,
                    representative_contact_email, updated_at
                )
                VALUES (
                    %s, %s, CASE WHEN %s THEN now() ELSE NULL END, CASE WHEN %s THEN now() ELSE NULL END,
                    %s, %s, %s, %s, now()
                )
                ON CONFLICT (patient_id) DO UPDATE SET
                    reminder_consent_status = EXCLUDED.reminder_consent_status,
                    consent_recorded_at = COALESCE(patient_notification_preferences.consent_recorded_at, EXCLUDED.consent_recorded_at),
                    consent_revoked_at = CASE WHEN %s THEN now() ELSE patient_notification_preferences.consent_revoked_at END,
                    email_opt_in = EXCLUDED.email_opt_in,
                    appointment_email_opt_in = EXCLUDED.appointment_email_opt_in,
                    followup_email_opt_in = EXCLUDED.followup_email_opt_in,
                    representative_contact_email = COALESCE(EXCLUDED.representative_contact_email, patient_notification_preferences.representative_contact_email),
                    updated_at = now()
                """,
                (
                    str(patient_id),
                    rem_consent,
                    any_opt,
                    req.withdraw_all_email_consent,
                    any_opt,
                    appt_opt,
                    fup_opt,
                    clean_rep_email,
                    req.withdraw_all_email_consent,
                ),
            )

            if req.withdraw_all_email_consent or not any_opt:
                cur.execute(
                    """
                    UPDATE email_notification_jobs
                    SET status = 'suppressed',
                        suppression_reason = 'patient_consent_withdrawn',
                        updated_at = now()
                    WHERE patient_id = %s AND status IN ('pending', 'uncertain')
                    """,
                    (str(patient_id),),
                )
                suppressed_count = cur.rowcount or 0
        conn.commit()

    return PatientEmailPreferencesResponse(
        patient_id=UUID(str(patient_id)),
        email_masked=mask_email_address(effective_email),
        appointment_email_opt_in=appt_opt,
        followup_email_opt_in=fup_opt,
        representative_email_masked=mask_email_address(clean_rep_email),
        suppressed_pending_jobs=suppressed_count,
    )


def enqueue_patient_email_job(
    *,
    idempotency_key: str,
    clinic_id: Optional[UUID],
    clinic_name: str,
    patient_id: UUID,
    notification_type: str,
    reference: str,
    language_code: str = "en-IN",
    related_operation_id: Optional[UUID] = None,
    related_appointment_id: Optional[UUID] = None,
    related_followup_id: Optional[UUID] = None,
    slot_ist: Optional[str] = None,
    scheduled_for: Optional[datetime] = None,
    use_family_representative: bool = False,
) -> Optional[UUID]:
    """Durably enqueue a patient/family email job if explicit consent & email exist.

    Returns job_id if inserted, None if suppressed/no-email/deduplicated. Never rolls back bookings.
    """
    settings = get_settings()
    is_followup = notification_type.startswith("revisit_reminder_")
    lang = language_code if language_code in {"en-IN", "hi-IN", "kn-IN"} else "en-IN"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.email,
                       pref.reminder_consent_status,
                       pref.email_opt_in,
                       pref.appointment_email_opt_in,
                       pref.followup_email_opt_in,
                       pref.representative_contact_email
                FROM patients p
                LEFT JOIN patient_notification_preferences pref ON pref.patient_id = p.id
                WHERE p.id = %s
                """,
                (str(patient_id),),
            )
            row = cur.fetchone()
            if not row:
                return None

            if row.get("reminder_consent_status") == "revoked":
                return None
            if is_followup and not row.get("followup_email_opt_in"):
                return None
            if not is_followup and not (row.get("appointment_email_opt_in") or row.get("email_opt_in")):
                return None

            target_email = (
                row.get("representative_contact_email")
                if use_family_representative and row.get("representative_contact_email")
                else row.get("email")
            )
            if not target_email or not _EMAIL_FORMAT_RE.match(target_email.strip().lower()):
                return None

            clean_email = target_email.strip().lower()
            rendered = render_transactional_email(
                notification_type=notification_type,
                language_code=lang,
                reference=reference,
                clinic_name=clinic_name,
                portal_url=settings.portal_base_url,
                slot_ist=slot_ist,
                app_env=settings.app_env,
            )

            cur.execute(
                """
                INSERT INTO email_notification_jobs (
                    idempotency_key, clinic_id, patient_id, recipient_type,
                    recipient_email, recipient_masked, notification_type, language_code,
                    related_operation_id, related_appointment_id, related_followup_id,
                    subject, body_text, body_html, scheduled_for, status, provider_name, is_synthetic
                )
                VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s, 'pending', %s, true
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id
                """,
                (
                    idempotency_key,
                    str(clinic_id) if clinic_id else None,
                    str(patient_id),
                    "family_representative" if use_family_representative else "patient",
                    clean_email,
                    mask_email_address(clean_email) or "***",
                    notification_type,
                    lang,
                    str(related_operation_id) if related_operation_id else None,
                    str(related_appointment_id) if related_appointment_id else None,
                    str(related_followup_id) if related_followup_id else None,
                    rendered.subject,
                    rendered.body_text,
                    rendered.body_html,
                    scheduled_for or datetime.now(timezone.utc),
                    settings.email_provider,
                ),
            )
            inserted = cur.fetchone()
        conn.commit()
    return inserted["id"] if inserted else None


def enqueue_revisit_email_reminders(
    *,
    followup_id: UUID,
    clinic_id: UUID,
    clinic_name: str,
    patient_id: UUID,
    recommended_date_ist: date,
    reference: str,
    language_code: str = "en-IN",
) -> List[UUID]:
    """Schedule 3-days-before, 1-day-before, and due-date email reminders for clinician-authored follow-ups."""
    created_ids: List[UUID] = []
    date_label = recommended_date_ist.strftime("%d-%m-%Y")
    for ntype, offset_days in (
        ("revisit_reminder_3d", -3),
        ("revisit_reminder_1d", -1),
        ("revisit_reminder_due", 0),
    ):
        sched_day = recommended_date_ist + timedelta(days=offset_days)
        sched_utc = datetime.combine(sched_day, time(9, 0), tzinfo=IST_TZ).astimezone(timezone.utc)
        jid = enqueue_patient_email_job(
            idempotency_key=f"revisit:{followup_id}:{ntype}:{recommended_date_ist.isoformat()}",
            clinic_id=clinic_id,
            clinic_name=clinic_name,
            patient_id=patient_id,
            notification_type=ntype,
            reference=reference,
            language_code=language_code,
            related_followup_id=followup_id,
            slot_ist=date_label,
            scheduled_for=sched_utc,
        )
        if jid is not None:
            created_ids.append(jid)
    return created_ids


def suppress_obsolete_appointment_emails(appointment_id: UUID, reason: str) -> int:
    """Suppress stale pending appointment reminders after cancellation or rescheduling."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE email_notification_jobs
                SET status = 'suppressed', suppression_reason = %s, updated_at = now()
                WHERE related_appointment_id = %s
                  AND notification_type = 'appointment_reminder'
                  AND status IN ('pending', 'uncertain')
                """,
                (reason, str(appointment_id)),
            )
            cnt = cur.rowcount or 0
        conn.commit()
    return cnt


def suppress_obsolete_followup_emails(followup_id: UUID, reason: str) -> int:
    """Suppress stale revisit reminders after rebooking, cancellation, or consent withdrawal."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE email_notification_jobs
                SET status = 'suppressed', suppression_reason = %s, updated_at = now()
                WHERE related_followup_id = %s
                  AND status IN ('pending', 'uncertain')
                """,
                (reason, str(followup_id)),
            )
            cnt = cur.rowcount or 0
        conn.commit()
    return cnt


def enqueue_staff_alert_email(
    *,
    idempotency_key: str,
    clinic_id: UUID,
    clinic_name: str,
    staff_recipient_id: UUID,
    notification_type: str,
    reference: str,
    queue_label: str = "Reception",
    related_operation_id: Optional[UUID] = None,
) -> Optional[UUID]:
    """Enqueue an authorized staff operational alert email (verified active staff recipient only)."""
    settings = get_settings()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, email, is_active, clinic_id
                FROM staff_profiles
                WHERE user_id = %s AND is_active = true
                """,
                (str(staff_recipient_id),),
            )
            sp = cur.fetchone()
            if not sp or not sp.get("email") or not _EMAIL_FORMAT_RE.match(sp["email"].strip().lower()):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "unauthorized_staff_recipient", "message": "Recipient is not an active verified staff member."},
                )
            if sp.get("clinic_id") is not None and sp["clinic_id"] != clinic_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "clinic_scope_violation", "message": "Staff recipient is outside target clinic scope."},
                )
            clean_email = sp["email"].strip().lower()
            rendered = render_transactional_email(
                notification_type=notification_type,
                language_code="en-IN",
                reference=reference,
                clinic_name=clinic_name,
                portal_url=settings.portal_base_url,
                queue_label=queue_label,
                app_env=settings.app_env,
            )
            cur.execute(
                """
                INSERT INTO email_notification_jobs (
                    idempotency_key, clinic_id, staff_recipient_id, recipient_type,
                    recipient_email, recipient_masked, notification_type, language_code,
                    related_operation_id, subject, body_text, body_html,
                    scheduled_for, status, provider_name, is_synthetic
                )
                VALUES (
                    %s, %s, %s, 'staff',
                    %s, %s, %s, 'en-IN',
                    %s, %s, %s, %s,
                    now(), 'pending', %s, true
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id
                """,
                (
                    idempotency_key,
                    str(clinic_id),
                    str(staff_recipient_id),
                    clean_email,
                    mask_email_address(clean_email) or "***",
                    notification_type,
                    str(related_operation_id) if related_operation_id else None,
                    rendered.subject,
                    rendered.body_text,
                    rendered.body_html,
                    settings.email_provider,
                ),
            )
            inserted = cur.fetchone()
        conn.commit()
    return inserted["id"] if inserted else None


def enqueue_clinic_staff_alert_emails(
    *,
    idempotency_prefix: str,
    clinic_id: Optional[UUID],
    clinic_name: str,
    notification_type: str,
    reference: str,
    queue_label: str = "Reception",
    roles: tuple[str, ...] = ("supervisor", "admin", "receptionist"),
    related_operation_id: Optional[UUID] = None,
) -> List[UUID]:
    """Enqueue operational alert emails to active verified staff members in the target clinic."""
    if clinic_id is None:
        return []
    staff_ids: List[UUID] = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id
                FROM staff_profiles
                WHERE is_active = true
                  AND (clinic_id = %s OR clinic_id IS NULL)
                  AND role::text = ANY(%s)
                  AND email IS NOT NULL
                LIMIT 5
                """,
                (str(clinic_id), list(roles)),
            )
            for row in cur.fetchall():
                staff_ids.append(UUID(str(row["user_id"])))
    created: List[UUID] = []
    for sid in staff_ids:
        try:
            jid = enqueue_staff_alert_email(
                idempotency_key=f"{idempotency_prefix}:{sid}",
                clinic_id=clinic_id,
                clinic_name=clinic_name,
                staff_recipient_id=sid,
                notification_type=notification_type,
                reference=reference,
                queue_label=queue_label,
                related_operation_id=related_operation_id,
            )
            if jid is not None:
                created.append(jid)
        except Exception:
            continue
    return created


def dispatch_due_email_jobs(
    *,
    provider: Optional[EmailProviderAdapter] = None,
    limit: int = 20,
    now_utc: Optional[datetime] = None,
) -> EmailWorkerDispatchSummary:
    """Claim due email jobs, re-verify live consent at dispatch time, send via provider & audit attempts."""
    adapter = provider or BrevoEmailAdapter()
    now_ts = now_utc or datetime.now(timezone.utc)
    summary = EmailWorkerDispatchSummary()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT j.*
                FROM email_notification_jobs j
                WHERE j.status = 'pending'
                  AND j.scheduled_for <= %s
                  AND (j.next_retry_at IS NULL OR j.next_retry_at <= %s)
                  AND j.attempts < j.max_attempts
                ORDER BY j.scheduled_for ASC
                LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (now_ts, now_ts, max(1, min(limit, 50))),
            )
            jobs = [dict(r) for r in cur.fetchall()]
            for j in jobs:
                cur.execute(
                    "UPDATE email_notification_jobs SET status = 'processing', updated_at = now() WHERE id = %s",
                    (str(j["id"]),),
                )
        conn.commit()

    summary.claimed = len(jobs)
    for j in jobs:
        job_id = j["id"]
        attempt_num = int(j["attempts"]) + 1

        # Re-verify live patient consent at dispatch time!
        consent_ok = True
        if j["recipient_type"] in ("patient", "family_representative") and j.get("patient_id"):
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT reminder_consent_status, email_opt_in, appointment_email_opt_in, followup_email_opt_in
                        FROM patient_notification_preferences
                        WHERE patient_id = %s
                        """,
                        (str(j["patient_id"]),),
                    )
                    pref = cur.fetchone()
                    is_fup = str(j["notification_type"]).startswith("revisit_reminder_")
                    if not pref or pref.get("reminder_consent_status") == "revoked":
                        consent_ok = False
                    elif is_fup and not pref.get("followup_email_opt_in"):
                        consent_ok = False
                    elif not is_fup and not (pref.get("appointment_email_opt_in") or pref.get("email_opt_in")):
                        consent_ok = False

        if not consent_ok:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE email_notification_jobs
                        SET status = 'suppressed', suppression_reason = 'consent_withdrawn_before_dispatch', updated_at = now()
                        WHERE id = %s
                        """,
                        (str(job_id),),
                    )
                    cur.execute(
                        """
                        INSERT INTO email_notification_attempts (job_id, attempt_number, provider_name, outcome_status, error_code, error_detail)
                        VALUES (%s, %s, %s, 'suppressed', 'consent_withdrawn', 'Suppressed at dispatch time after consent check.')
                        """,
                        (str(job_id), attempt_num, adapter.provider_name),
                    )
                conn.commit()
            summary.suppressed += 1
            continue

        # Phase 9.5 Hardening: Re-verify live appointment & follow-up state at dispatch time
        # Prevents a cancelled appointment or closed follow-up from dispatching a reminder under concurrent worker races.
        stale_reason: Optional[str] = None
        if j["notification_type"] == "appointment_reminder" and j.get("related_appointment_id"):
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT status FROM appointments WHERE id = %s",
                        (str(j["related_appointment_id"]),),
                    )
                    arow = cur.fetchone()
                    if not arow or arow.get("status") != "confirmed":
                        stale_reason = "appointment_no_longer_confirmed"
        elif str(j["notification_type"]).startswith("revisit_reminder_") and j.get("related_followup_id"):
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT status FROM patient_followups WHERE id = %s",
                        (str(j["related_followup_id"]),),
                    )
                    frow = cur.fetchone()
                    if not frow or frow.get("status") in {"booked", "completed", "cancelled"}:
                        stale_reason = "followup_no_longer_open"

        if stale_reason:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE email_notification_jobs
                        SET status = 'suppressed', suppression_reason = %s, updated_at = now()
                        WHERE id = %s
                        """,
                        (stale_reason, str(job_id)),
                    )
                    cur.execute(
                        """
                        INSERT INTO email_notification_attempts (job_id, attempt_number, provider_name, outcome_status, error_code, error_detail)
                        VALUES (%s, %s, %s, 'suppressed', %s, 'Suppressed at dispatch time after live entity status re-check.')
                        """,
                        (str(job_id), attempt_num, adapter.provider_name, stale_reason),
                    )
                conn.commit()
            summary.suppressed += 1
            continue

        res = adapter.send_email(
            EmailSendPayload(
                to_email=j["recipient_email"],
                subject=j["subject"],
                text_content=j["body_text"],
                html_content=j["body_html"],
                idempotency_key=j["idempotency_key"],
            )
        )

        next_status = res.outcome
        next_retry = None
        if res.outcome == "failed" and res.retryable and attempt_num < int(j["max_attempts"]):
            next_status = "pending"
            next_retry = now_ts + timedelta(seconds=30 * attempt_num)

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE email_notification_jobs
                    SET status = %s,
                        provider_name = %s,
                        provider_message_id = COALESCE(%s, provider_message_id),
                        attempts = %s,
                        next_retry_at = %s,
                        last_error_code = %s,
                        last_error_message = %s,
                        suppression_reason = CASE WHEN %s = 'suppressed' THEN %s ELSE suppression_reason END,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (
                        next_status,
                        res.provider_name,
                        res.provider_message_id,
                        attempt_num,
                        next_retry,
                        res.error_code,
                        res.error_detail,
                        res.outcome,
                        res.error_code,
                        str(job_id),
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO email_notification_attempts (
                        job_id, attempt_number, provider_name, http_status,
                        outcome_status, provider_message_id, error_code, error_detail
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        str(job_id),
                        attempt_num,
                        res.provider_name,
                        res.http_status,
                        res.outcome,
                        res.provider_message_id,
                        res.error_code,
                        res.error_detail,
                    ),
                )
            conn.commit()

        if res.outcome == "provider_accepted":
            summary.provider_accepted += 1
        elif res.outcome == "suppressed":
            summary.suppressed += 1
        elif res.outcome == "uncertain":
            summary.uncertain += 1
        else:
            summary.failed += 1

    return summary


def reconcile_missing_transactional_emails(limit: int = 20, *, lookback_hours: int = 168) -> int:
    """Durable crash-recovery sweep for verified operations that committed before email enqueueing.

    Finds recently verified booking/reschedule/cancel operations (default 7-day / 168h window) that have no
    matching email_notification_jobs row yet, and idempotently enqueues them using the exact
    same deterministic idempotency_key (`email:{ntype}:{operation_id}`).
    """
    action_to_notif = {
        "book_appointment": "booking_confirmed",
        "reschedule_appointment": "booking_rescheduled",
        "cancel_appointment": "booking_cancelled",
    }
    recovered = 0
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, lookback_hours))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT va.operation_id, va.action_type, va.resulting_appointment_id,
                       va.target_appointment_id, va.target_patient_id, va.normalized_payload,
                       a.patient_id AS appt_patient_id, a.clinic_id AS appt_clinic_id,
                       c.name AS clinic_name
                FROM verified_actions va
                LEFT JOIN appointments a
                       ON a.id = COALESCE(va.resulting_appointment_id, va.target_appointment_id)
                LEFT JOIN clinics c ON c.id = a.clinic_id
                LEFT JOIN email_notification_jobs ej
                       ON ej.related_operation_id = va.operation_id
                      AND ej.notification_type IN ('booking_confirmed', 'booking_rescheduled', 'booking_cancelled')
                WHERE va.status = 'verified'
                  AND va.action_type IN ('book_appointment', 'reschedule_appointment', 'cancel_appointment')
                  AND va.post_commit_verified_at >= %s
                  AND ej.id IS NULL
                ORDER BY va.post_commit_verified_at ASC
                LIMIT %s
                """,
                (cutoff, max(1, min(limit, 50))),
            )
            rows = [dict(r) for r in cur.fetchall()]

    for row in rows:
        ntype = action_to_notif.get(row["action_type"])
        pat_id = row.get("appt_patient_id") or row.get("target_patient_id")
        appt_id = row.get("resulting_appointment_id") or row.get("target_appointment_id")
        if not ntype or not pat_id:
            continue
        np = row.get("normalized_payload") or {}
        ref = f"APT-{str(appt_id)[:8].upper()}" if appt_id else f"OP-{str(row['operation_id'])[:8].upper()}"
        slot_ist = str(np.get("slot_label_ist") or np.get("replacement_slot_label_ist") or "")
        jid = enqueue_patient_email_job(
            idempotency_key=f"email:{ntype}:{row['operation_id']}",
            clinic_id=row.get("appt_clinic_id"),
            clinic_name=str(row.get("clinic_name") or np.get("clinic_name") or "CareLoop Demo Clinic"),
            patient_id=UUID(str(pat_id)),
            notification_type=ntype,
            reference=ref,
            language_code="en-IN",
            related_operation_id=row["operation_id"],
            related_appointment_id=appt_id,
            slot_ist=slot_ist,
        )
        if jid is not None:
            recovered += 1
    return recovered


def list_staff_email_notifications(
    *,
    actor: StaffPrincipal,
    clinic_id: Optional[UUID] = None,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> StaffEmailNotificationsResponse:
    """List clinic-scoped masked transactional email jobs for the Staff Notifications tab."""
    if actor.scope_mode == "single_clinic":
        if clinic_id is not None and actor.clinic_id is not None and clinic_id != actor.clinic_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "clinic_scope_violation", "message": "Cross-clinic notification access is forbidden."},
            )
        eff_clinic = actor.clinic_id
    else:
        eff_clinic = clinic_id

    clauses = ["j.is_synthetic = true"]
    params: List[Any] = []
    if eff_clinic is not None:
        clauses.append("j.clinic_id = %s")
        params.append(str(eff_clinic))
    if status_filter:
        clauses.append("j.status = %s")
        params.append(status_filter.strip().lower())
    params.append(max(1, min(limit, 100)))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT j.*
                FROM email_notification_jobs j
                WHERE {' AND '.join(clauses)}
                ORDER BY j.created_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()

    s = get_settings()
    mode_note = (
        f"Provider={s.email_provider} · Enabled={s.email_enabled} · TestMode={s.email_test_mode}. "
        "Recipient addresses are masked; provider_accepted is never shown as confirmed delivered."
    )
    items = [
        EmailNotificationJobItem(
            job_id=r["id"],
            clinic_id=r.get("clinic_id"),
            recipient_type=r["recipient_type"],
            recipient_masked=r["recipient_masked"],
            notification_type=r["notification_type"],
            language_code=r["language_code"],
            related_operation_id=r.get("related_operation_id"),
            related_appointment_id=r.get("related_appointment_id"),
            scheduled_for_ist=_fmt_ist(r["scheduled_for"]),
            status=r["status"],
            provider_name=r["provider_name"],
            provider_message_id=r.get("provider_message_id"),
            attempts=int(r["attempts"]),
            max_attempts=int(r["max_attempts"]),
            last_error_code=r.get("last_error_code"),
            last_error_message=r.get("last_error_message"),
            suppression_reason=r.get("suppression_reason"),
            delivery_evidence=r.get("delivery_evidence"),
            updated_at_ist=_fmt_ist(r["updated_at"]),
        )
        for r in rows
    ]
    return StaffEmailNotificationsResponse(total=len(items), provider_mode_note=mode_note, items=items)
