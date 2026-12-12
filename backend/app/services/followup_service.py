"""Follow-up lifecycle management, calendar-month date arithmetic, and safe doctor-preferred rebooking."""

from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.schemas.lifecycle import (
    FollowupAmendRequest,
    FollowupAnalyticsSummary,
    FollowupCreateRequest,
    FollowupItem,
    FollowupListResponse,
    FollowupRebookStartResponse,
)
from app.services.availability_service import list_available_slots
from app.services.recovery_ledger import record_audit_event

IST_TZ = ZoneInfo("Asia/Kolkata")


def add_calendar_months(start_date: date, months: int) -> date:
    """True calendar-month addition clamping month-end days accurately (incl. leap years)."""
    if months < 1:
        raise ValueError("months must be >= 1")
    month_idx = (start_date.month - 1) + months
    target_year = start_date.year + (month_idx // 12)
    target_month = (month_idx % 12) + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    target_day = min(start_date.day, last_day)
    return date(target_year, target_month, target_day)


def calculate_followup_date_ist(
    *,
    consultation_completed_utc: datetime,
    instruction_type: str,
    specific_date_ist: Optional[date] = None,
    interval_value: Optional[int] = None,
) -> tuple[Optional[date], str]:
    """Compute IST follow-up date and normalized status cleanly; never infer conditional dates."""
    consult_ist = consultation_completed_utc.astimezone(IST_TZ).date()

    if instruction_type == "conditional":
        return None, "awaiting_clarification"

    if instruction_type == "specific_date":
        if specific_date_ist is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"error": "specific_date_required", "message": "specific_date_ist is required."},
            )
        if specific_date_ist < consult_ist:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "error": "followup_date_before_consultation",
                    "message": "Follow-up date cannot be earlier than the completed consultation date.",
                },
            )
        today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()
        return specific_date_ist, ("due" if specific_date_ist == today_ist else "scheduled")

    if interval_value is None or interval_value < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "interval_value_required", "message": "Positive interval_value is required."},
        )

    if instruction_type == "after_days":
        rec_date = consult_ist + timedelta(days=interval_value)
    elif instruction_type == "after_weeks":
        rec_date = consult_ist + timedelta(weeks=interval_value)
    elif instruction_type == "after_months":
        rec_date = add_calendar_months(consult_ist, interval_value)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_instruction_type", "message": f"Unsupported instruction_type: {instruction_type}"},
        )

    today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()
    return rec_date, ("due" if rec_date == today_ist else "scheduled")


def _row_to_followup_item(row: Dict[str, Any]) -> FollowupItem:
    rec_dt = row.get("recommended_date_ist")
    return FollowupItem(
        id=row["id"],
        patient_id=row["patient_id"],
        patient_name=row.get("patient_name") or "",
        patient_mrn=row.get("patient_mrn"),
        source_appointment_id=row["source_appointment_id"],
        source_consultation_completed_at=row["source_consultation_completed_at"],
        provider_id=row["provider_id"],
        provider_name=row.get("provider_name") or "",
        clinic_id=row["clinic_id"],
        clinic_name=row.get("clinic_name") or "",
        specialty=row["specialty"],
        recorded_by_staff_id=row["recorded_by_staff_id"],
        clinician_instruction_provenance=row["clinician_instruction_provenance"],
        instruction_type=row["instruction_type"],
        interval_value=row.get("interval_value"),
        condition_code=row.get("condition_code"),
        condition_label=row.get("condition_label"),
        patient_reported_ready=bool(row.get("patient_reported_ready")),
        patient_reported_ready_at=row.get("patient_reported_ready_at"),
        recommended_date_ist=rec_dt,
        recommended_date_display=rec_dt.strftime("%d-%m-%Y") if rec_dt else None,
        window_start_ist=row.get("window_start_ist"),
        window_end_ist=row.get("window_end_ist"),
        status=row["status"],
        linked_appointment_id=row.get("linked_appointment_id"),
        linked_operation_id=row.get("linked_operation_id"),
        requires_staff_intervention=bool(row.get("requires_staff_intervention")),
        intervention_reason=row.get("intervention_reason"),
        preferred_doctor_unavailable=bool(row.get("preferred_doctor_unavailable")),
        allow_alternative_provider=bool(row.get("allow_alternative_provider")),
        reminder_consent_status=row.get("reminder_consent_status") or "not_requested",
        pending_reminder_jobs=int(row.get("pending_reminder_jobs") or 0),
        sent_notifications=int(row.get("sent_notifications") or 0),
        amended_count=int(row.get("amended_count") or 0),
        amendment_reason=row.get("amendment_reason"),
        version=int(row.get("version") or 1),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def mark_appointment_consultation_completed(
    *,
    appointment_id: UUID,
    actor: StaffPrincipal,
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """Distinct staff confirmation that a synthetic appointment resulted in a completed consultation."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, patient_id, clinic_id, status, attendance_status,
                       followup_id, consultation_completed_at
                FROM appointments
                WHERE id = %s
                FOR UPDATE
                """,
                (str(appointment_id),),
            )
            appt = cur.fetchone()
            if appt is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "appointment_not_found", "message": "Appointment not found."},
                )
            enforce_clinic_scope(actor, appt["clinic_id"])
            if appt["attendance_status"] == "cancelled":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "appointment_cancelled", "message": "Cancelled appointment cannot complete consultation."},
                )

            cur.execute(
                """
                UPDATE appointments
                SET status = 'completed',
                    attendance_status = 'consultation_completed',
                    consultation_completed_at = coalesce(consultation_completed_at, now()),
                    consultation_completed_by_staff_id = coalesce(consultation_completed_by_staff_id, %s),
                    updated_at = now()
                WHERE id = %s
                RETURNING id, clinic_id, status, attendance_status, consultation_completed_at, followup_id
                """,
                (str(actor.user_id), str(appointment_id)),
            )
            updated = dict(cur.fetchone())

            # If this was a booked follow-up appointment, transition that follow-up to completed
            if updated.get("followup_id"):
                cur.execute(
                    """
                    UPDATE patient_followups
                    SET status = 'completed',
                        updated_at = now(),
                        version = version + 1
                    WHERE id = %s AND linked_appointment_id = %s
                    """,
                    (str(updated["followup_id"]), str(appointment_id)),
                )

        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(actor.user_id),
            entity_type="appointment",
            entity_id=str(appointment_id),
            action="consultation_completed_recorded",
            reason=note,
            clinic_id=appt["clinic_id"],
            previous_state=appt["attendance_status"],
            new_state="consultation_completed",
        )
        conn.commit()
    return updated


def create_followup_instruction(
    *,
    req: FollowupCreateRequest,
    actor: StaffPrincipal,
) -> FollowupItem:
    """Persist clinician-provided follow-up after completed consultation and schedule eligible reminders."""
    clean_prov = " ".join(req.clinician_instruction_provenance.strip().split())
    if actor.role == "receptionist" and (
        len(clean_prov) < 8 or "self" in clean_prov.lower() or "receptionist decided" in clean_prov.lower()
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "clinician_provenance_required",
                "message": "Reception staff cannot independently prescribe medical follow-ups; cite clinician instruction provenance.",
            },
        )

    if req.instruction_type == "conditional" and not req.condition_code:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "condition_code_required", "message": "condition_code is required for conditional follow-ups."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.id, a.patient_id, a.provider_id, a.clinic_id, a.specialty,
                       a.status, a.attendance_status, a.consultation_completed_at, a.slot_start
                FROM appointments a
                WHERE a.id = %s
                FOR UPDATE
                """,
                (str(req.source_appointment_id),),
            )
            appt = cur.fetchone()
            if appt is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "appointment_not_found", "message": "Source appointment not found."},
                )
            enforce_clinic_scope(actor, appt["clinic_id"])

            if appt["attendance_status"] != "consultation_completed" and appt["status"] != "completed":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "consultation_not_completed",
                        "message": "Cannot record doctor follow-up before consultation completion is confirmed.",
                    },
                )

            completed_ts = appt["consultation_completed_at"] or appt["slot_start"]
            rec_date, initial_status = calculate_followup_date_ist(
                consultation_completed_utc=completed_ts,
                instruction_type=req.instruction_type,
                specific_date_ist=req.specific_date_ist,
                interval_value=req.interval_value,
            )
            win_start = rec_date
            win_end = (rec_date + timedelta(days=req.window_days_after)) if rec_date else None

            cur.execute(
                """
                SELECT id FROM patient_followups
                WHERE source_appointment_id = %s AND status NOT IN ('withdrawn', 'cancelled')
                """,
                (str(req.source_appointment_id),),
            )
            if cur.fetchone() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "followup_already_exists",
                        "message": "An active follow-up instruction already exists for this consultation.",
                    },
                )

            cur.execute(
                """
                INSERT INTO patient_followups (
                    patient_id, source_appointment_id, source_consultation_completed_at,
                    provider_id, clinic_id, specialty, recorded_by_staff_id,
                    clinician_instruction_provenance, instruction_type, interval_value,
                    condition_code, condition_label, recommended_date_ist,
                    window_start_ist, window_end_ist, status, allow_alternative_provider
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    str(appt["patient_id"]),
                    str(appt["id"]),
                    completed_ts,
                    str(appt["provider_id"]),
                    str(appt["clinic_id"]),
                    appt["specialty"],
                    str(actor.user_id),
                    clean_prov,
                    req.instruction_type,
                    req.interval_value,
                    req.condition_code,
                    req.condition_label,
                    rec_date,
                    win_start,
                    win_end,
                    initial_status,
                    req.allow_alternative_provider,
                ),
            )
            followup_id = cur.fetchone()["id"]

            if req.enable_reminders and rec_date is not None:
                from app.services.notification_service import schedule_reminder_jobs_for_followup_in_tx

                schedule_reminder_jobs_for_followup_in_tx(
                    cur,
                    followup_id=followup_id,
                    patient_id=appt["patient_id"],
                    recommended_date_ist=rec_date,
                )

        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(actor.user_id),
            entity_type="patient_followup",
            entity_id=str(followup_id),
            action="followup_instruction_recorded",
            clinic_id=appt["clinic_id"],
            new_state=initial_status,
            metadata={
                "instruction_type": req.instruction_type,
                "recommended_date_ist": rec_date.isoformat() if rec_date else None,
                "provenance": clean_prov[:120],
            },
        )
        conn.commit()

    # Phase 9.5: Best-effort clinician-authored revisit email reminder scheduling (3d, 1d, due date)
    if req.enable_reminders and rec_date is not None:
        try:
            from app.core import database as _db_mod
            if _db_mod._pool is not None:
                from app.services.email_notification_service import enqueue_revisit_email_reminders
                _clinic_name = "CareLoop Demo Clinic"
                with get_db_connection() as _c:
                    with _c.cursor() as _cur:
                        _cur.execute("SELECT name FROM clinics WHERE id = %s", (str(appt["clinic_id"]),))
                        _crow = _cur.fetchone()
                        if _crow and _crow.get("name"):
                            _clinic_name = _crow["name"]
                enqueue_revisit_email_reminders(
                    followup_id=followup_id,
                    clinic_id=appt["clinic_id"],
                    clinic_name=_clinic_name,
                    patient_id=appt["patient_id"],
                    recommended_date_ist=rec_date,
                    reference=f"FUP-{str(followup_id)[:8].upper()}",
                    language_code="en-IN",
                )
        except Exception:
            pass

    return get_followup_by_id(followup_id)


def amend_followup_instruction(
    *,
    followup_id: UUID,
    req: FollowupAmendRequest,
    actor: StaffPrincipal,
) -> FollowupItem:
    """Amend follow-up date/status with full audit trail and safe rescheduling of future reminders."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM patient_followups WHERE id = %s FOR UPDATE
                """,
                (str(followup_id),),
            )
            fu = cur.fetchone()
            if fu is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "followup_not_found", "message": "Follow-up record not found."},
                )
            enforce_clinic_scope(actor, fu["clinic_id"])

            prev_status = fu["status"]
            new_rec_date = fu.get("recommended_date_ist")
            new_type = req.instruction_type or fu["instruction_type"]
            new_interval = req.interval_value if req.interval_value is not None else fu.get("interval_value")
            new_status = req.status or fu["status"]

            if req.recommended_date_ist is not None:
                new_rec_date = req.recommended_date_ist
                today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()
                if new_status in {"awaiting_clarification", "scheduled", "due", "overdue"}:
                    new_status = "due" if new_rec_date == today_ist else ("overdue" if new_rec_date < today_ist else "scheduled")
            elif req.instruction_type and req.instruction_type != "conditional":
                new_rec_date, calc_status = calculate_followup_date_ist(
                    consultation_completed_utc=fu["source_consultation_completed_at"],
                    instruction_type=req.instruction_type,
                    specific_date_ist=req.recommended_date_ist,
                    interval_value=new_interval,
                )
                if req.status is None:
                    new_status = calc_status

            allow_alt = (
                req.allow_alternative_provider
                if req.allow_alternative_provider is not None
                else bool(fu["allow_alternative_provider"])
            )
            win_end = (new_rec_date + timedelta(days=7)) if new_rec_date else fu.get("window_end_ist")

            cur.execute(
                """
                UPDATE patient_followups
                SET instruction_type = %s,
                    interval_value = %s,
                    recommended_date_ist = %s,
                    window_start_ist = coalesce(%s, window_start_ist),
                    window_end_ist = %s,
                    status = %s,
                    allow_alternative_provider = %s,
                    amended_count = amended_count + 1,
                    last_amended_by_staff_id = %s,
                    amendment_reason = %s,
                    version = version + 1,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    new_type,
                    new_interval,
                    new_rec_date,
                    new_rec_date,
                    win_end,
                    new_status,
                    allow_alt,
                    str(actor.user_id),
                    req.amendment_reason.strip(),
                    str(followup_id),
                ),
            )

            # Suppress stale pending reminder jobs whenever date changed or follow-up closed
            if new_rec_date != fu.get("recommended_date_ist") or new_status in {"withdrawn", "cancelled", "completed", "appointment_booked"}:
                cur.execute(
                    """
                    UPDATE followup_reminder_jobs
                    SET status = 'suppressed',
                        suppression_reason = %s,
                        updated_at = now()
                    WHERE followup_id = %s AND status IN ('scheduled', 'in_progress')
                    """,
                    ("date_amended" if new_rec_date != fu.get("recommended_date_ist") else f"status_{new_status}", str(followup_id)),
                )
            if new_rec_date is not None and new_status in {"scheduled", "due", "overdue"}:
                from app.services.notification_service import schedule_reminder_jobs_for_followup_in_tx

                schedule_reminder_jobs_for_followup_in_tx(
                    cur,
                    followup_id=followup_id,
                    patient_id=fu["patient_id"],
                    recommended_date_ist=new_rec_date,
                )

        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(actor.user_id),
            entity_type="patient_followup",
            entity_id=str(followup_id),
            action="followup_instruction_amended",
            reason=req.amendment_reason.strip(),
            clinic_id=fu["clinic_id"],
            previous_state=prev_status,
            new_state=new_status,
            metadata={
                "old_date": fu["recommended_date_ist"].isoformat() if fu.get("recommended_date_ist") else None,
                "new_date": new_rec_date.isoformat() if new_rec_date else None,
            },
        )
        conn.commit()

    # Phase 9.5: Suppress obsolete revisit emails if cancelled or date changed
    if new_status == "cancelled" or (new_rec_date is not None and new_rec_date != fu.get("recommended_date_ist")):
        try:
            from app.core import database as _db_mod
            if _db_mod._pool is not None:
                from app.services.email_notification_service import suppress_obsolete_followup_emails
                suppress_obsolete_followup_emails(
                    followup_id,
                    "followup_cancelled" if new_status == "cancelled" else "followup_amended",
                )
        except Exception:
            pass

    return get_followup_by_id(followup_id)


def get_followup_by_id(followup_id: UUID) -> FollowupItem:
    """Fetch a single joined follow-up record cleanly."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT f.*,
                       p.full_name AS patient_name, p.mrn AS patient_mrn,
                       pr.full_name AS provider_name,
                       c.name AS clinic_name,
                       coalesce(npref.reminder_consent_status, 'not_requested') AS reminder_consent_status,
                       (SELECT count(*) FROM followup_reminder_jobs rj WHERE rj.followup_id = f.id AND rj.status = 'scheduled') AS pending_reminder_jobs,
                       (SELECT count(*) FROM patient_notifications pn WHERE pn.followup_id = f.id) AS sent_notifications
                FROM patient_followups f
                JOIN patients p ON p.id = f.patient_id
                JOIN providers pr ON pr.id = f.provider_id
                JOIN clinics c ON c.id = f.clinic_id
                LEFT JOIN patient_notification_preferences npref ON npref.patient_id = f.patient_id
                WHERE f.id = %s
                """,
                (str(followup_id),),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "followup_not_found"})
    return _row_to_followup_item(dict(row))


def list_patient_followups_for_authorized_patient(*, patient_id: Optional[UUID]) -> List[FollowupItem]:
    """List follow-ups strictly scoped to the verified active patient."""
    if not patient_id:
        return []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT f.*,
                       p.full_name AS patient_name, p.mrn AS patient_mrn,
                       pr.full_name AS provider_name,
                       c.name AS clinic_name,
                       coalesce(npref.reminder_consent_status, 'not_requested') AS reminder_consent_status,
                       (SELECT count(*) FROM followup_reminder_jobs rj WHERE rj.followup_id = f.id AND rj.status = 'scheduled') AS pending_reminder_jobs,
                       (SELECT count(*) FROM patient_notifications pn WHERE pn.followup_id = f.id) AS sent_notifications
                FROM patient_followups f
                JOIN patients p ON p.id = f.patient_id
                JOIN providers pr ON pr.id = f.provider_id
                JOIN clinics c ON c.id = f.clinic_id
                LEFT JOIN patient_notification_preferences npref ON npref.patient_id = f.patient_id
                WHERE f.patient_id = %s
                  AND f.status NOT IN ('withdrawn', 'cancelled')
                ORDER BY f.recommended_date_ist ASC NULLS LAST, f.created_at DESC
                LIMIT 20
                """,
                (str(patient_id),),
            )
            rows = cur.fetchall()
    return [_row_to_followup_item(dict(r)) for r in rows]


def report_conditional_followup_ready(
    *,
    followup_id: UUID,
    patient_id: UUID,
    session_id: UUID,
) -> FollowupItem:
    """Allow an authorized patient with a conditional follow-up to notify reception that they completed meds/tests."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE patient_followups
                SET patient_reported_ready = true,
                    patient_reported_ready_at = now(),
                    requires_staff_intervention = true,
                    intervention_reason = coalesce(intervention_reason, 'patient_reported_conditional_readiness'),
                    updated_at = now()
                WHERE id = %s AND patient_id = %s AND status = 'awaiting_clarification'
                RETURNING id, clinic_id
                """,
                (str(followup_id), str(patient_id)),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "conditional_followup_not_found", "message": "Eligible conditional follow-up not found."},
                )
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(session_id),
            entity_type="patient_followup",
            entity_id=str(followup_id),
            action="conditional_followup_patient_ready_reported",
            clinic_id=row["clinic_id"],
        )
        conn.commit()
    return get_followup_by_id(followup_id)


def prepare_followup_rebooking(
    *,
    session: Dict[str, Any],
    followup_id: UUID,
) -> FollowupRebookStartResponse:
    """Authorized one-click rebooking setup: verifies ownership, prefers original doctor, checks real slots."""
    active_pid = session.get("patient_id")
    if not active_pid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "patient_authorization_required", "message": "Authorize the patient before opening follow-up rebooking."},
        )

    fu = get_followup_by_id(followup_id)
    if str(fu.patient_id) != str(active_pid):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "cross_patient_followup_forbidden", "message": "This follow-up belongs to a different patient."},
        )
    if fu.status in {"appointment_booked", "completed", "withdrawn", "cancelled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "followup_already_closed", "message": f"Follow-up is already in '{fu.status}' state."},
        )

    # Prefer the exact clinician who issued the follow-up instruction
    same_doc = list_available_slots(
        specialty=fu.specialty,
        provider_id=fu.provider_id,
        date_ist=fu.recommended_date_ist,
        limit=10,
    ).slots
    if not same_doc and fu.recommended_date_ist is not None:
        # Check broader upcoming slots for the same clinician without fabricating or auto-substituting
        same_doc = [
            s
            for s in list_available_slots(specialty=fu.specialty, provider_id=fu.provider_id, limit=10).slots
            if s.slot_start_utc.astimezone(IST_TZ).date() >= fu.recommended_date_ist
        ]

    alt_slots = []
    same_doctor_available = len(same_doc) > 0
    requires_staff = False

    if same_doctor_available:
        notice = (
            f"Found {len(same_doc)} open slot(s) with {fu.provider_name} "
            f"(recommended date: {fu.recommended_date_display or 'flexible'})."
        )
    else:
        if fu.allow_alternative_provider:
            alt_slots = list_available_slots(
                specialty=fu.specialty,
                date_ist=fu.recommended_date_ist,
                limit=8,
            ).slots or list_available_slots(specialty=fu.specialty, limit=8).slots
            notice = (
                f"{fu.provider_name} currently has no open slots near {fu.recommended_date_display or 'that window'}. "
                f"Alternative {fu.specialty} providers are shown if you wish to choose one, or you may request staff assistance."
            )
        else:
            requires_staff = True
            notice = (
                f"{fu.provider_name} currently has no open slots near {fu.recommended_date_display or 'that window'}. "
                "Because the follow-up specifies this doctor, please request reception staff assistance."
            )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE patient_followups
                SET status = CASE WHEN status IN ('scheduled', 'due', 'overdue') THEN 'booking_in_progress' ELSE status END,
                    preferred_doctor_unavailable = %s,
                    requires_staff_intervention = CASE WHEN %s THEN true ELSE requires_staff_intervention END,
                    intervention_reason = CASE WHEN %s THEN coalesce(intervention_reason, 'preferred_doctor_unavailable') ELSE intervention_reason END,
                    updated_at = now()
                WHERE id = %s
                """,
                (not same_doctor_available, requires_staff, requires_staff, str(followup_id)),
            )
            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = 'SLOT_SELECTION',
                    collected_slots = coalesce(collected_slots, '{}'::jsonb) || %s::jsonb,
                    updated_at = now()
                WHERE id = %s AND NOT is_locked_clinical AND fsm_state <> 'ESCALATED'
                """,
                (
                    json.dumps(
                        {
                            "specialty": fu.specialty,
                            "preferred_date_ist": fu.recommended_date_ist.isoformat() if fu.recommended_date_ist else None,
                            "reason": f"Follow-up visit ({fu.clinician_instruction_provenance[:80]})",
                            "followup_id": str(fu.id),
                        }
                    ),
                    str(session["id"]),
                ),
            )
        conn.commit()

    refreshed_fu = get_followup_by_id(followup_id)
    return FollowupRebookStartResponse(
        followup=refreshed_fu,
        same_doctor_available=same_doctor_available,
        slots=same_doc,
        alternative_slots=alt_slots,
        availability_notice=notice,
        requires_staff_assistance=requires_staff,
    )


def list_staff_followups(
    *,
    actor: StaffPrincipal,
    bucket: Optional[str] = None,
) -> FollowupListResponse:
    """List database-backed follow-ups within staff clinic scope filtered by lifecycle bucket."""
    clauses: List[str] = []
    params: List[Any] = []
    if actor.clinic_id is not None:
        clauses.append("f.clinic_id = %s")
        params.append(str(actor.clinic_id))

    today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()
    if bucket == "due_today":
        clauses.append("f.recommended_date_ist = %s AND f.status IN ('scheduled', 'due', 'booking_in_progress')")
        params.append(today_ist)
    elif bucket == "overdue":
        clauses.append("(f.status = 'overdue' OR (f.recommended_date_ist < %s AND f.status IN ('scheduled', 'due', 'booking_in_progress')))")
        params.append(today_ist)
    elif bucket == "upcoming":
        clauses.append("f.recommended_date_ist > %s AND f.status IN ('scheduled', 'due')")
        params.append(today_ist)
    elif bucket == "awaiting_clarification":
        clauses.append("f.status = 'awaiting_clarification'")
    elif bucket == "rebooked":
        clauses.append("f.status = 'appointment_booked'")
    elif bucket == "completed":
        clauses.append("f.status = 'completed'")
    elif bucket == "opted_out":
        clauses.append("npref.reminder_consent_status IN ('declined', 'revoked')")
    elif bucket == "intervention_needed":
        clauses.append("(f.requires_staff_intervention = true OR EXISTS (SELECT 1 FROM followup_reminder_jobs rj WHERE rj.followup_id = f.id AND rj.status IN ('failed', 'escalated')))")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT f.*,
                       p.full_name AS patient_name, p.mrn AS patient_mrn,
                       pr.full_name AS provider_name,
                       c.name AS clinic_name,
                       coalesce(npref.reminder_consent_status, 'not_requested') AS reminder_consent_status,
                       (SELECT count(*) FROM followup_reminder_jobs rj WHERE rj.followup_id = f.id AND rj.status = 'scheduled') AS pending_reminder_jobs,
                       (SELECT count(*) FROM patient_notifications pn WHERE pn.followup_id = f.id) AS sent_notifications
                FROM patient_followups f
                JOIN patients p ON p.id = f.patient_id
                JOIN providers pr ON pr.id = f.provider_id
                JOIN clinics c ON c.id = f.clinic_id
                LEFT JOIN patient_notification_preferences npref ON npref.patient_id = f.patient_id
                {where_sql}
                ORDER BY f.recommended_date_ist ASC NULLS LAST, f.created_at DESC
                LIMIT 100
                """,
                tuple(params),
            )
            rows = cur.fetchall()

    items = [_row_to_followup_item(dict(r)) for r in rows]
    return FollowupListResponse(items=items, total=len(items))


def get_followup_analytics(*, actor: StaffPrincipal) -> FollowupAnalyticsSummary:
    """Compute strictly DB-derived follow-up metrics with explicit denominators (zero fake data)."""
    clinic_filter = "WHERE f.clinic_id = %s" if actor.clinic_id else ""
    clinic_params = (str(actor.clinic_id),) if actor.clinic_id else ()
    today_ist = datetime.now(timezone.utc).astimezone(IST_TZ).date()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT count(*) AS total_recommended,
                       count(*) FILTER (WHERE npref.reminder_consent_status = 'granted' AND f.recommended_date_ist IS NOT NULL AND f.status NOT IN ('withdrawn', 'cancelled', 'completed')) AS eligible_reminders,
                       count(*) FILTER (WHERE f.recommended_date_ist = %s AND f.status IN ('scheduled', 'due', 'booking_in_progress')) AS due_today,
                       count(*) FILTER (WHERE f.status = 'overdue' OR (f.recommended_date_ist < %s AND f.status IN ('scheduled', 'due', 'booking_in_progress'))) AS overdue_cnt,
                       count(*) FILTER (WHERE f.status = 'awaiting_clarification') AS awaiting_clarification,
                       count(*) FILTER (WHERE f.status IN ('appointment_booked', 'completed') AND f.linked_appointment_id IS NOT NULL) AS rebooked_verified,
                       count(*) FILTER (WHERE f.status = 'completed') AS completed_consults,
                       count(*) FILTER (WHERE f.requires_staff_intervention = true) AS intervention_needed,
                       count(*) FILTER (WHERE npref.reminder_consent_status IN ('declined', 'revoked')) AS opted_out,
                       count(*) FILTER (WHERE f.status NOT IN ('withdrawn', 'cancelled')) AS denominator_active
                FROM patient_followups f
                LEFT JOIN patient_notification_preferences npref ON npref.patient_id = f.patient_id
                {clinic_filter}
                """,
                (today_ist, today_ist) + clinic_params,
            )
            agg = dict(cur.fetchone() or {})

            if actor.clinic_id:
                cur.execute(
                    """
                    SELECT pn.delivery_status, count(*) AS cnt
                    FROM patient_notifications pn
                    JOIN patient_followups f ON f.id = pn.followup_id
                    WHERE f.clinic_id = %s
                    GROUP BY pn.delivery_status
                    """,
                    (str(actor.clinic_id),),
                )
            else:
                cur.execute("SELECT delivery_status, count(*) AS cnt FROM patient_notifications GROUP BY delivery_status")
            by_delivery = {r["delivery_status"]: int(r["cnt"]) for r in cur.fetchall()}

            if actor.clinic_id:
                cur.execute(
                    """
                    SELECT count(*) AS failed_jobs
                    FROM followup_reminder_jobs rj
                    JOIN patient_followups f ON f.id = rj.followup_id
                    WHERE f.clinic_id = %s AND rj.status IN ('failed', 'escalated')
                    """,
                    (str(actor.clinic_id),),
                )
            else:
                cur.execute("SELECT count(*) AS failed_jobs FROM followup_reminder_jobs WHERE status IN ('failed', 'escalated')")
            failed_jobs = int((cur.fetchone() or {}).get("failed_jobs") or 0)

    denom = int(agg.get("denominator_active") or 0)
    rebooked = int(agg.get("rebooked_verified") or 0)
    total_notif = sum(by_delivery.values())

    return FollowupAnalyticsSummary(
        followups_recommended=int(agg.get("total_recommended") or 0),
        followups_eligible_for_reminders=int(agg.get("eligible_reminders") or 0),
        due_today_count=int(agg.get("due_today") or 0),
        overdue_count=int(agg.get("overdue_cnt") or 0),
        awaiting_clarification_count=int(agg.get("awaiting_clarification") or 0),
        notifications_created_in_app=total_notif,
        notifications_delivered_by_channel=by_delivery,
        followups_rebooked_verified=rebooked,
        followup_consultations_completed=int(agg.get("completed_consults") or 0),
        administrative_intervention_required=int(agg.get("intervention_needed") or 0),
        reminder_opt_out_count=int(agg.get("opted_out") or 0),
        failed_reminder_jobs=failed_jobs,
        rebooking_rate_denominator=denom,
        rebooking_completion_ratio=round(rebooked / denom, 4) if denom > 0 else None,
    )
