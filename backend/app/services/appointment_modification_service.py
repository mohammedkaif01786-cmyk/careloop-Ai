"""Phase 3: Authorized appointment lookup, atomic verified rescheduling, cancellation & recovery.

Key architectural guarantees:
1. Authorization: requires active consented session + verified patient_id + active authorized
   session_patient_contexts (never trusts appointment_id or phone alone).
2. Atomic Rescheduling: updates the appointment in place inside ONE PostgreSQL transaction with
   deterministic lock ordering (conversation_sessions -> verified_actions -> appointments ->
   provider_schedules ordered by UUID ASC). Original appointment stays intact on any failure.
3. Immutable History: preserves appointments.operation_id (original booking identity) and records
   every reschedule/cancellation in appointment_modification_events inside the same transaction.
4. Independent Post-Commit Read-Back & Recovery: verifies via appointment_modification_events
   (by operation_id), so earlier operations recover cleanly even after subsequent modifications.
5. Follow-Up & Reminder Consistency: cancellation safely reverts linked 'appointment_booked'
   follow-ups to 'due'/'scheduled' and suppresses stale booking-linked reminders without altering
   clinician provenance or reminder consent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID, uuid4

import psycopg
from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import (
    canonical_request_hash,
    generate_confirmation_token,
    hash_token,
    verify_token_hash,
)
from app.schemas.bookings import (
    AppointmentLookupResponse,
    AppointmentModificationConfirmRequest,
    AppointmentModificationOperationResponse,
    AppointmentModificationProposeResponse,
    AppointmentModificationSummary,
    AvailableSlotItem,
    CancelProposeRequest,
    EligibleAppointmentItem,
    ReplacementSlotsResponse,
    RescheduleProposeRequest,
)
from app.services.availability_service import format_ist_range, is_within_clinic_hours
from app.services.clinical_safety import is_session_clinically_locked
from app.services.recovery_ledger import append_ledger_event, record_audit_event
from app.services.verified_actions import CONFIRMATION_TTL_MINUTES, ActionStatus, record_rejected_proposal

# Synthetic demo hospital appointment modification policy (grounded, no invented fees/refunds)
MIN_MODIFICATION_NOTICE_MINUTES = 60
MAX_RESCHEDULES_PER_APPOINTMENT = 3
MODIFICATION_POLICY_NOTICE = (
    "Synthetic Demo Policy: Confirmed upcoming appointments may be rescheduled (up to 3 times) or "
    "cancelled at least 60 minutes before the scheduled start time. Completed or already-cancelled "
    "appointments cannot be modified. No cancellation fee or refund is promised by this assistant."
)
ALLOWED_ACTIVE_CONTEXT_AUTH = {
    "authorized_self",
    "authorized_representative",
    "authorized_guardian",
    "authorized_returning",
}


class SimulatedModificationFaultError(RuntimeError):
    """Test-only exception to exercise pre-commit and lost-response modification recovery."""


@dataclass
class ModificationTestHooks:
    """Internal test-only fault-injection hooks (never exposed via HTTP)."""

    fail_before_commit: bool = False
    fail_after_commit_before_verify: bool = False


def _evaluate_appointment_eligibility(
    appt_row: Dict[str, Any],
    *,
    now_utc: Optional[datetime] = None,
) -> Tuple[bool, bool, Optional[str]]:
    """Return (can_reschedule, can_cancel, ineligible_reason) from grounded demo policy."""
    now = now_utc or datetime.now(timezone.utc)
    appt_status = str(appt_row.get("status") or "")
    if appt_status == "completed":
        return False, False, "completed_appointment_immutable"
    if appt_status == "cancelled":
        return False, False, "already_cancelled"
    if appt_status == "checked_in":
        return False, False, "checked_in_requires_staff"
    if appt_status != "confirmed":
        return False, False, "ineligible_status"

    slot_start = appt_row["slot_start"]
    if isinstance(slot_start, str):
        slot_start = datetime.fromisoformat(slot_start)
    if slot_start.tzinfo is None:
        slot_start = slot_start.replace(tzinfo=timezone.utc)

    cutoff = now + timedelta(minutes=MIN_MODIFICATION_NOTICE_MINUTES)
    if slot_start <= cutoff:
        return False, False, "within_60min_staff_only_window"

    reschedule_cnt = int(appt_row.get("reschedule_count") or 0)
    can_reschedule = reschedule_cnt < MAX_RESCHEDULES_PER_APPOINTMENT
    reason = "max_reschedules_reached_staff_only" if not can_reschedule else None
    return can_reschedule, True, reason


def _assert_authorized_patient_session(
    cur: Any,
    session: Dict[str, Any],
    *,
    lock_session: bool = False,
) -> Tuple[Dict[str, Any], UUID, Optional[UUID]]:
    """Verify session is unlocked, consented, verified to a patient_id, and active context is authorized."""
    if is_session_clinically_locked(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )

    lock_clause = " FOR UPDATE" if lock_session else ""
    cur.execute(
        f"""
        SELECT id, fsm_state, is_locked_clinical, consent_status, patient_id, active_context_id, last_checkpoint_seq
        FROM conversation_sessions
        WHERE id = %s{lock_clause}
        """,
        (str(session["id"]),),
    )
    fresh = cur.fetchone()
    if fresh is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "session_not_found", "message": "Session not found."},
        )
    if is_session_clinically_locked(fresh):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )
    if fresh["consent_status"] != "granted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "consent_required", "message": "Active patient consent is required."},
        )
    patient_id = fresh.get("patient_id")
    if not patient_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "patient_verification_required",
                "message": "Please complete patient registration or returning-patient verification first.",
            },
        )

    active_context_id = fresh.get("active_context_id")
    if active_context_id:
        cur.execute(
            """
            SELECT id, patient_id, authorization_status
            FROM session_patient_contexts
            WHERE id = %s AND session_id = %s
            """,
            (str(active_context_id), str(session["id"])),
        )
        ctx = cur.fetchone()
        if ctx is None or ctx["authorization_status"] not in ALLOWED_ACTIVE_CONTEXT_AUTH:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "patient_context_unauthorized",
                    "message": "Active patient or family representative authorization is not active.",
                },
            )
        if ctx.get("patient_id") and str(ctx["patient_id"]) != str(patient_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "patient_context_mismatch",
                    "message": "Active patient context does not match verified session patient.",
                },
            )

    return dict(fresh), UUID(str(patient_id)), (UUID(str(active_context_id)) if active_context_id else None)


def list_authorized_appointments(
    session: Dict[str, Any],
    *,
    include_ineligible: bool = True,
) -> AppointmentLookupResponse:
    """Retrieve appointments belonging strictly to the active verified patient context."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh, patient_id, _ctx_id = _assert_authorized_patient_session(cur, session, lock_session=False)
            cur.execute(
                """
                SELECT a.id AS appointment_id,
                       a.operation_id,
                       a.patient_id,
                       a.clinic_id,
                       c.name AS clinic_name,
                       a.provider_id,
                       p.full_name AS provider_name,
                       a.specialty,
                       a.schedule_slot_id,
                       a.slot_start,
                       a.slot_end,
                       a.status,
                       coalesce(a.version, 1) AS version,
                       coalesce(a.reschedule_count, 0) AS reschedule_count,
                       a.rescheduled_at,
                       a.cancelled_at,
                       a.cancellation_reason,
                       a.last_modified_operation_id
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.patient_id = %s
                ORDER BY a.slot_start ASC
                LIMIT 50
                """,
                (str(patient_id),),
            )
            rows = cur.fetchall()

    now_utc = datetime.now(timezone.utc)
    items: List[EligibleAppointmentItem] = []
    eligible_count = 0
    for row in rows:
        can_resched, can_cancel, inelig = _evaluate_appointment_eligibility(row, now_utc=now_utc)
        if can_resched or can_cancel:
            eligible_count += 1
        elif not include_ineligible:
            continue
        start_utc = row["slot_start"].astimezone(timezone.utc)
        end_utc = row["slot_end"].astimezone(timezone.utc)
        start_ist, end_ist, label_ist = format_ist_range(start_utc, end_utc)
        items.append(
            EligibleAppointmentItem(
                appointment_id=row["appointment_id"],
                operation_id=row["operation_id"],
                patient_id=row["patient_id"],
                clinic_id=row["clinic_id"],
                clinic_name=row["clinic_name"],
                provider_id=row["provider_id"],
                provider_name=row["provider_name"],
                specialty=row["specialty"],
                schedule_slot_id=row["schedule_slot_id"],
                slot_start_utc=start_utc,
                slot_end_utc=end_utc,
                slot_start_ist=start_ist,
                slot_end_ist=end_ist,
                display_label_ist=label_ist,
                status=row["status"],
                version=int(row["version"]),
                reschedule_count=int(row["reschedule_count"]),
                rescheduled_at=row.get("rescheduled_at"),
                cancelled_at=row.get("cancelled_at"),
                cancellation_reason=row.get("cancellation_reason"),
                last_modified_operation_id=row.get("last_modified_operation_id"),
                can_reschedule=can_resched,
                can_cancel=can_cancel,
                ineligible_reason=inelig,
            )
        )

    return AppointmentLookupResponse(
        patient_id=patient_id,
        total=len(items),
        eligible_count=eligible_count,
        policy_notice=MODIFICATION_POLICY_NOTICE,
        appointments=items,
    )


def list_replacement_slots(
    session: Dict[str, Any],
    appointment_id: UUID,
    *,
    allow_alternative_provider: bool = False,
    limit: int = 12,
) -> ReplacementSlotsResponse:
    """Retrieve replacement slots preferring the same doctor & clinic."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh, patient_id, _ctx_id = _assert_authorized_patient_session(cur, session, lock_session=False)
            cur.execute(
                """
                SELECT a.id, a.patient_id, a.provider_id, a.clinic_id, a.schedule_slot_id,
                       a.specialty, a.slot_start, a.slot_end, a.status,
                       coalesce(a.reschedule_count, 0) AS reschedule_count,
                       p.full_name AS provider_name
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                WHERE a.id = %s AND a.patient_id = %s
                """,
                (str(appointment_id), str(patient_id)),
            )
            appt = cur.fetchone()
            if appt is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "appointment_not_found", "message": "Appointment not found for active patient."},
                )
            can_resched, _can_cancel, inelig = _evaluate_appointment_eligibility(appt)
            if not can_resched:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": inelig or "appointment_not_reschedulable",
                        "message": "This appointment is not eligible for self-service rescheduling.",
                    },
                )

            provider_filter = "AND p.id = %s" if not allow_alternative_provider else "AND lower(p.specialty) = lower(%s)"
            filter_val = str(appt["provider_id"]) if not allow_alternative_provider else str(appt["specialty"])
            cur.execute(
                f"""
                SELECT ps.id AS schedule_slot_id,
                       ps.slot_start,
                       ps.slot_end,
                       p.id AS provider_id,
                       p.full_name AS provider_name,
                       p.specialty,
                       c.id AS clinic_id,
                       c.name AS clinic_name,
                       c.timezone AS clinic_timezone,
                       c.hours_json
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                JOIN clinics c ON c.id = p.clinic_id
                LEFT JOIN appointments occ
                       ON occ.schedule_slot_id = ps.id
                      AND occ.status IN ('confirmed', 'checked_in')
                WHERE ps.is_blocked = false
                  AND p.is_active = true
                  AND occ.id IS NULL
                  AND ps.id <> %s
                  AND ps.slot_start > now() + interval '15 minutes'
                  {provider_filter}
                ORDER BY (p.id = %s) DESC, ps.slot_start ASC
                LIMIT %s
                """,
                (str(appt["schedule_slot_id"]), filter_val, str(appt["provider_id"]), max(1, min(limit, 30))),
            )
            rows = cur.fetchall()

    slots: List[AvailableSlotItem] = []
    for r in rows:
        start_utc = r["slot_start"].astimezone(timezone.utc)
        end_utc = r["slot_end"].astimezone(timezone.utc)
        if not is_within_clinic_hours(start_utc, end_utc, r["clinic_timezone"], r["hours_json"]):
            continue
        start_ist, end_ist, label_ist = format_ist_range(start_utc, end_utc)
        slots.append(
            AvailableSlotItem(
                schedule_slot_id=r["schedule_slot_id"],
                provider_id=r["provider_id"],
                provider_name=r["provider_name"],
                specialty=r["specialty"],
                clinic_id=r["clinic_id"],
                clinic_name=r["clinic_name"],
                clinic_timezone=r["clinic_timezone"],
                slot_start_utc=start_utc,
                slot_end_utc=end_utc,
                slot_start_ist=start_ist,
                slot_end_ist=end_ist,
                display_label_ist=label_ist,
            )
        )

    return ReplacementSlotsResponse(
        appointment_id=appointment_id,
        preferred_provider_id=appt["provider_id"],
        preferred_provider_name=appt["provider_name"],
        specialty=appt["specialty"],
        same_doctor_only=not allow_alternative_provider,
        policy_notice=MODIFICATION_POLICY_NOTICE,
        slots=slots,
    )


def propose_reschedule(
    session: Dict[str, Any],
    req: RescheduleProposeRequest,
) -> AppointmentModificationProposeResponse:
    """Validate preconditions and stage a durable awaiting_confirmation rescheduling proposal."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            fresh_sess, patient_id, ctx_id = _assert_authorized_patient_session(cur, session, lock_session=True)

            cur.execute(
                """
                SELECT a.id, a.patient_id, a.provider_id, a.clinic_id, a.schedule_slot_id,
                       a.specialty, a.slot_start, a.slot_end, a.status,
                       coalesce(a.version, 1) AS version,
                       coalesce(a.reschedule_count, 0) AS reschedule_count,
                       p.full_name AS provider_name, c.name AS clinic_name
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.id = %s
                """,
                (str(req.appointment_id),),
            )
            appt = cur.fetchone()
            if appt is None or str(appt["patient_id"]) != str(patient_id):
                record_rejected_proposal(
                    conn,
                    session_id=session["id"],
                    action_type="reschedule_appointment",
                    proposed_payload=req.model_dump(mode="json"),
                    rejection_reason="appointment_not_found_or_unauthorized",
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "appointment_unauthorized", "message": "Appointment does not belong to active patient."},
                )

            if int(appt["version"]) != req.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "stale_appointment_version",
                        "message": "Appointment was modified since you loaded it. Please refresh and try again.",
                    },
                )

            can_resched, _can_cancel, inelig = _evaluate_appointment_eligibility(appt)
            if not can_resched:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": inelig or "appointment_not_reschedulable",
                        "message": "This appointment is not eligible for self-service rescheduling.",
                    },
                )

            if str(req.replacement_schedule_slot_id) == str(appt["schedule_slot_id"]):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={"error": "same_slot_selected", "message": "Please select a different appointment time slot."},
                )

            cur.execute(
                """
                SELECT ps.id AS schedule_slot_id, ps.slot_start, ps.slot_end, ps.is_blocked,
                       p.id AS provider_id, p.full_name AS provider_name, p.specialty, p.is_active AS provider_active,
                       c.id AS clinic_id, c.name AS clinic_name, c.timezone AS clinic_timezone, c.hours_json,
                       occ.id AS existing_appt_id
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                JOIN clinics c ON c.id = p.clinic_id
                LEFT JOIN appointments occ
                       ON occ.schedule_slot_id = ps.id
                      AND occ.status IN ('confirmed', 'checked_in')
                WHERE ps.id = %s
                """,
                (str(req.replacement_schedule_slot_id),),
            )
            rep = cur.fetchone()
            if rep is None or not rep["provider_active"] or rep["is_blocked"] or rep["existing_appt_id"] is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "replacement_slot_unavailable", "message": "The selected replacement slot is no longer available."},
                )

            if str(rep["provider_id"]) != str(appt["provider_id"]) and not req.allow_alternative_provider:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "alternative_provider_not_authorized",
                        "message": "Please select a slot with the same doctor or explicitly allow an alternative doctor.",
                    },
                )

            rep_start_utc = rep["slot_start"].astimezone(timezone.utc)
            rep_end_utc = rep["slot_end"].astimezone(timezone.utc)
            if rep_start_utc <= datetime.now(timezone.utc) or not is_within_clinic_hours(
                rep_start_utc, rep_end_utc, rep["clinic_timezone"], rep["hours_json"]
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail={"error": "outside_clinic_hours", "message": "Replacement slot is outside clinic hours."},
                )

            # Invalidate any prior awaiting_confirmation modification proposals for this session
            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'rejected', rejection_reason = 'superseded_by_new_proposal'
                WHERE session_id = %s
                  AND action_type IN ('reschedule_appointment', 'cancel_appointment')
                  AND status = 'awaiting_confirmation'
                """,
                (str(session["id"]),),
            )

            orig_start_utc = appt["slot_start"].astimezone(timezone.utc)
            orig_end_utc = appt["slot_end"].astimezone(timezone.utc)
            _, _, orig_label_ist = format_ist_range(orig_start_utc, orig_end_utc)
            rep_start_ist, rep_end_ist, rep_label_ist = format_ist_range(rep_start_utc, rep_end_utc)

            operation_id = uuid4()
            token = generate_confirmation_token()
            token_hash = hash_token(token)
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

            normalized_payload = {
                "appointment_id": str(appt["id"]),
                "patient_id": str(patient_id),
                "patient_context_id": str(ctx_id) if ctx_id else None,
                "expected_version": int(appt["version"]),
                "original_slot_id": str(appt["schedule_slot_id"]),
                "original_provider_id": str(appt["provider_id"]),
                "original_provider_name": appt["provider_name"],
                "original_clinic_id": str(appt["clinic_id"]),
                "original_clinic_name": appt["clinic_name"],
                "original_specialty": appt["specialty"],
                "original_slot_start_utc": orig_start_utc.isoformat(),
                "original_slot_end_utc": orig_end_utc.isoformat(),
                "original_slot_label_ist": orig_label_ist,
                "replacement_slot_id": str(rep["schedule_slot_id"]),
                "replacement_provider_id": str(rep["provider_id"]),
                "replacement_provider_name": rep["provider_name"],
                "replacement_clinic_id": str(rep["clinic_id"]),
                "replacement_clinic_name": rep["clinic_name"],
                "replacement_specialty": rep["specialty"],
                "replacement_slot_start_utc": rep_start_utc.isoformat(),
                "replacement_slot_end_utc": rep_end_utc.isoformat(),
                "replacement_slot_start_ist": rep_start_ist,
                "replacement_slot_end_ist": rep_end_ist,
                "replacement_slot_label_ist": rep_label_ist,
                "allow_alternative_provider": bool(req.allow_alternative_provider),
                "reason": (req.reason or "").strip() or None,
                "expires_at": expires_at.isoformat(),
            }

            cur.execute(
                """
                INSERT INTO verified_actions (
                    operation_id, session_id, action_type, proposed_payload, normalized_payload,
                    status, confirmation_token_hash, patient_context_id, target_patient_id, target_appointment_id
                )
                VALUES (%s, %s, 'reschedule_appointment', %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s)
                """,
                (
                    str(operation_id),
                    str(session["id"]),
                    json.dumps(req.model_dump(mode="json")),
                    json.dumps(normalized_payload),
                    ActionStatus.AWAITING_CONFIRMATION.value,
                    token_hash,
                    str(ctx_id) if ctx_id else None,
                    str(patient_id),
                    str(appt["id"]),
                ),
            )
            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = 'CONFIRMING_RESCHEDULE',
                    pending_action = %s::jsonb,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    json.dumps({"operation_id": str(operation_id), "action_type": "reschedule_appointment"}),
                    str(session["id"]),
                ),
            )
            append_ledger_event(
                conn,
                session_id=session["id"],
                event_type="reschedule_proposed",
                input_channel="text",
                redacted_summary=f"Staged reschedule proposal {operation_id} for appointment {appt['id']}.",
            )
            conn.commit()

    summary = AppointmentModificationSummary(
        action_type="reschedule_appointment",
        appointment_id=appt["id"],
        patient_id=patient_id,
        expected_version=int(appt["version"]),
        original_clinic_name=appt["clinic_name"],
        original_provider_name=appt["provider_name"],
        original_specialty=appt["specialty"],
        original_slot_id=appt["schedule_slot_id"],
        original_slot_label_ist=orig_label_ist,
        replacement_clinic_name=rep["clinic_name"],
        replacement_provider_name=rep["provider_name"],
        replacement_specialty=rep["specialty"],
        replacement_slot_id=rep["schedule_slot_id"],
        replacement_slot_label_ist=rep_label_ist,
        reason=(req.reason or "").strip() or None,
        policy_notice=MODIFICATION_POLICY_NOTICE,
    )
    prompt = (
        f"Please confirm moving your appointment with {summary.original_provider_name} "
        f"from {summary.original_slot_label_ist} to {summary.replacement_slot_label_ist} "
        f"({summary.replacement_provider_name} at {summary.replacement_clinic_name})."
    )
    return AppointmentModificationProposeResponse(
        operation_id=operation_id,
        action_type="reschedule_appointment",
        status="awaiting_confirmation",
        confirmation_token=token,
        expires_at=expires_at,
        summary=summary,
        confirmation_prompt=prompt,
    )


def propose_cancellation(
    session: Dict[str, Any],
    req: CancelProposeRequest,
) -> AppointmentModificationProposeResponse:
    """Validate preconditions and stage a durable awaiting_confirmation cancellation proposal."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh_sess, patient_id, ctx_id = _assert_authorized_patient_session(cur, session, lock_session=True)
            cur.execute(
                """
                SELECT a.id, a.patient_id, a.provider_id, a.clinic_id, a.schedule_slot_id,
                       a.specialty, a.slot_start, a.slot_end, a.status,
                       coalesce(a.version, 1) AS version,
                       coalesce(a.reschedule_count, 0) AS reschedule_count,
                       p.full_name AS provider_name, c.name AS clinic_name
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.id = %s
                """,
                (str(req.appointment_id),),
            )
            appt = cur.fetchone()
            if appt is None or str(appt["patient_id"]) != str(patient_id):
                record_rejected_proposal(
                    conn,
                    session_id=session["id"],
                    action_type="cancel_appointment",
                    proposed_payload=req.model_dump(mode="json"),
                    rejection_reason="appointment_not_found_or_unauthorized",
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "appointment_unauthorized", "message": "Appointment does not belong to active patient."},
                )

            if int(appt["version"]) != req.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "stale_appointment_version",
                        "message": "Appointment was modified since you loaded it. Please refresh and try again.",
                    },
                )

            _can_resched, can_cancel, inelig = _evaluate_appointment_eligibility(appt)
            if not can_cancel:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": inelig or "appointment_not_cancellable",
                        "message": "This appointment is not eligible for self-service cancellation.",
                    },
                )

            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'rejected', rejection_reason = 'superseded_by_new_proposal'
                WHERE session_id = %s
                  AND action_type IN ('reschedule_appointment', 'cancel_appointment')
                  AND status = 'awaiting_confirmation'
                """,
                (str(session["id"]),),
            )

            orig_start_utc = appt["slot_start"].astimezone(timezone.utc)
            orig_end_utc = appt["slot_end"].astimezone(timezone.utc)
            _, _, orig_label_ist = format_ist_range(orig_start_utc, orig_end_utc)

            operation_id = uuid4()
            token = generate_confirmation_token()
            token_hash = hash_token(token)
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

            clean_reason = (req.cancellation_reason or "").strip() or None
            normalized_payload = {
                "appointment_id": str(appt["id"]),
                "patient_id": str(patient_id),
                "patient_context_id": str(ctx_id) if ctx_id else None,
                "expected_version": int(appt["version"]),
                "original_slot_id": str(appt["schedule_slot_id"]),
                "original_provider_id": str(appt["provider_id"]),
                "original_provider_name": appt["provider_name"],
                "original_clinic_id": str(appt["clinic_id"]),
                "original_clinic_name": appt["clinic_name"],
                "original_specialty": appt["specialty"],
                "original_slot_start_utc": orig_start_utc.isoformat(),
                "original_slot_end_utc": orig_end_utc.isoformat(),
                "original_slot_label_ist": orig_label_ist,
                "cancellation_reason": clean_reason,
                "expires_at": expires_at.isoformat(),
            }

            cur.execute(
                """
                INSERT INTO verified_actions (
                    operation_id, session_id, action_type, proposed_payload, normalized_payload,
                    status, confirmation_token_hash, patient_context_id, target_patient_id, target_appointment_id
                )
                VALUES (%s, %s, 'cancel_appointment', %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s)
                """,
                (
                    str(operation_id),
                    str(session["id"]),
                    json.dumps(req.model_dump(mode="json")),
                    json.dumps(normalized_payload),
                    ActionStatus.AWAITING_CONFIRMATION.value,
                    token_hash,
                    str(ctx_id) if ctx_id else None,
                    str(patient_id),
                    str(appt["id"]),
                ),
            )
            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = 'CONFIRMING_CANCELLATION',
                    pending_action = %s::jsonb,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    json.dumps({"operation_id": str(operation_id), "action_type": "cancel_appointment"}),
                    str(session["id"]),
                ),
            )
            append_ledger_event(
                conn,
                session_id=session["id"],
                event_type="cancellation_proposed",
                input_channel="text",
                redacted_summary=f"Staged cancellation proposal {operation_id} for appointment {appt['id']}.",
            )
            conn.commit()

    summary = AppointmentModificationSummary(
        action_type="cancel_appointment",
        appointment_id=appt["id"],
        patient_id=patient_id,
        expected_version=int(appt["version"]),
        original_clinic_name=appt["clinic_name"],
        original_provider_name=appt["provider_name"],
        original_specialty=appt["specialty"],
        original_slot_id=appt["schedule_slot_id"],
        original_slot_label_ist=orig_label_ist,
        reason=clean_reason,
        policy_notice=MODIFICATION_POLICY_NOTICE,
    )
    prompt = (
        f"Please confirm cancellation of your appointment with {summary.original_provider_name} "
        f"({summary.original_specialty}) at {summary.original_clinic_name} on {summary.original_slot_label_ist}."
    )
    return AppointmentModificationProposeResponse(
        operation_id=operation_id,
        action_type="cancel_appointment",
        status="awaiting_confirmation",
        confirmation_token=token,
        expires_at=expires_at,
        summary=summary,
        confirmation_prompt=prompt,
    )


def _independent_modification_readback(operation_id: UUID) -> Optional[Dict[str, Any]]:
    """Open an independent DB connection and verify immutable appointment_modification_events row."""
    with get_db_connection() as verify_conn:
        with verify_conn.cursor() as cur:
            cur.execute(
                """
                SELECT e.operation_id, e.appointment_id, e.patient_id, e.action_type,
                       e.before_version, e.after_version, e.before_status, e.after_status,
                       e.before_slot_start, e.before_slot_end, e.after_slot_start, e.after_slot_end,
                       e.before_clinic_id, e.after_clinic_id,
                       e.reason,
                       p.full_name AS provider_name,
                       c.name AS clinic_name
                FROM appointment_modification_events e
                LEFT JOIN providers p ON p.id = e.after_provider_id
                LEFT JOIN clinics c ON c.id = e.after_clinic_id
                WHERE e.operation_id = %s
                """,
                (str(operation_id),),
            )
            row = cur.fetchone()
    return dict(row) if row is not None else None


def _build_verified_mod_response(
    event_row: Dict[str, Any],
    *,
    reconciled: bool = False,
) -> AppointmentModificationOperationResponse:
    """Build deterministic verified receipt exclusively from committed immutable event evidence."""
    _, _, before_lbl = format_ist_range(
        event_row["before_slot_start"].astimezone(timezone.utc),
        event_row["before_slot_end"].astimezone(timezone.utc),
    )
    _, _, after_lbl = format_ist_range(
        event_row["after_slot_start"].astimezone(timezone.utc),
        event_row["after_slot_end"].astimezone(timezone.utc),
    )
    verb = "reconciled and verified" if reconciled else "confirmed and verified"
    if event_row["action_type"] == "reschedule_appointment":
        msg = (
            f"Appointment reschedule {verb} (Reference {event_row['appointment_id']}): "
            f"moved from {before_lbl} to {after_lbl} with {event_row.get('provider_name') or 'your doctor'} "
            f"at {event_row.get('clinic_name') or 'clinic'}."
        )
    else:
        msg = (
            f"Appointment cancellation {verb} (Reference {event_row['appointment_id']}): "
            f"your appointment on {before_lbl} has been cancelled and the slot released."
        )

    return AppointmentModificationOperationResponse(
        operation_id=event_row["operation_id"],
        action_type=event_row["action_type"],
        status=ActionStatus.VERIFIED.value,
        verified_post_commit=True,
        appointment_id=event_row["appointment_id"],
        patient_id=event_row["patient_id"],
        before_version=int(event_row["before_version"]),
        after_version=int(event_row["after_version"]),
        before_status=event_row["before_status"],
        after_status=event_row["after_status"],
        before_slot_label_ist=before_lbl,
        after_slot_label_ist=after_lbl if event_row["action_type"] == "reschedule_appointment" else None,
        provider_name=event_row.get("provider_name"),
        clinic_name=event_row.get("clinic_name"),
        cancellation_reason=event_row.get("reason") if event_row["action_type"] == "cancel_appointment" else None,
        recovery_pending=False,
        reconciled=reconciled,
        message=msg,
    )


def _sync_followup_on_cancellation_in_tx(cur: Any, *, appointment_id: UUID) -> None:
    """Safely update linked follow-up & suppress stale booking-linked reminders on cancellation.

    Never alters clinician_instruction_provenance or patient_notification_preferences.
    """
    cur.execute(
        """
        UPDATE patient_followups
        SET status = CASE
                WHEN status = 'appointment_booked'
                 AND recommended_date_ist IS NOT NULL
                 AND recommended_date_ist > (now() AT TIME ZONE 'Asia/Kolkata')::date
                THEN 'scheduled'
                WHEN status = 'appointment_booked' THEN 'due'
                ELSE status
            END,
            linked_appointment_id = CASE WHEN linked_appointment_id = %s THEN NULL ELSE linked_appointment_id END,
            linked_operation_id = CASE WHEN linked_appointment_id = %s THEN NULL ELSE linked_operation_id END,
            updated_at = now()
        WHERE linked_appointment_id = %s
        RETURNING id
        """,
        (str(appointment_id), str(appointment_id), str(appointment_id)),
    )
    fu_rows = cur.fetchall()
    for fu in fu_rows:
        cur.execute(
            """
            UPDATE followup_reminder_jobs
            SET status = 'suppressed',
                suppression_reason = 'linked_appointment_cancelled',
                updated_at = now()
            WHERE followup_id = %s
              AND status IN ('scheduled', 'in_progress')
            """,
            (str(fu["id"]),),
        )


def confirm_and_execute_modification(
    session: Dict[str, Any],
    req: AppointmentModificationConfirmRequest,
    *,
    expected_action_type: str,
    idempotency_key: str,
    test_hooks: Optional[ModificationTestHooks] = None,
) -> AppointmentModificationOperationResponse:
    """Execute verified rescheduling or cancellation atomically with independent read-back."""
    hooks = test_hooks or ModificationTestHooks()
    clean_idem = idempotency_key.strip()
    if not clean_idem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "missing_idempotency_key", "message": "Idempotency-Key header is required."},
        )

    scoped_key = f"{session['id']}:{expected_action_type}:{clean_idem}"
    req_hash = canonical_request_hash(
        {
            "session_id": str(session["id"]),
            "action_type": expected_action_type,
            "confirmation_token": req.confirmation_token,
            "decision": req.decision,
        }
    )

    # 1. Check idempotency replay FIRST
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT request_hash, response_body FROM idempotency_keys WHERE key = %s",
                (scoped_key,),
            )
            cached = cur.fetchone()
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "idempotency_key_mismatch", "message": "Idempotency-Key reused with different payload."},
                    )
                return AppointmentModificationOperationResponse(**cached["response_body"])

    # 2. Validate session, token, and execute atomically with deterministic lock order
    operation_id: Optional[UUID] = None
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Lock 1: conversation_sessions
                _fresh_sess, patient_id, ctx_id = _assert_authorized_patient_session(cur, session, lock_session=True)

                # Lock 2: verified_actions by confirmation_token_hash
                token_hash = hash_token(req.confirmation_token)
                cur.execute(
                    """
                    SELECT id, operation_id, session_id, action_type, normalized_payload,
                           status, confirmation_token_hash, patient_context_id, target_patient_id, target_appointment_id
                    FROM verified_actions
                    WHERE session_id = %s
                      AND action_type = %s
                      AND confirmation_token_hash = %s
                    FOR UPDATE
                    """,
                    (str(session["id"]), expected_action_type, token_hash),
                )
                action = cur.fetchone()
                if action is None or not verify_token_hash(req.confirmation_token, action["confirmation_token_hash"]):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "invalid_confirmation_token", "message": "Confirmation token is invalid or not found."},
                    )

                operation_id = UUID(str(action["operation_id"]))
                np: Dict[str, Any] = dict(action["normalized_payload"] or {})

                # If already verified, return idempotent receipt from immutable event
                if action["status"] == ActionStatus.VERIFIED.value:
                    ev = _independent_modification_readback(operation_id)
                    if ev is not None:
                        return _build_verified_mod_response(ev, reconciled=False)

                if action["status"] != ActionStatus.AWAITING_CONFIRMATION.value:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "confirmation_already_processed",
                            "message": f"Modification proposal is no longer awaiting confirmation (status={action['status']}).",
                        },
                    )

                # Context binding check (stale proposal after context switch)
                if action.get("patient_context_id") and ctx_id and str(action["patient_context_id"]) != str(ctx_id):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "stale_patient_context_token", "message": "Active patient context changed since proposal."},
                    )
                if str(np.get("patient_id")) != str(patient_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "patient_context_mismatch", "message": "Proposal belongs to a different patient context."},
                    )

                # Expiry check
                exp_str = np.get("expires_at")
                if exp_str and datetime.fromisoformat(exp_str) < datetime.now(timezone.utc):
                    cur.execute(
                        "UPDATE verified_actions SET status = 'rejected', rejection_reason = 'expired' WHERE operation_id = %s",
                        (str(operation_id),),
                    )
                    cur.execute(
                        "UPDATE conversation_sessions SET fsm_state = 'BOOKED', pending_action = NULL, updated_at = now() WHERE id = %s",
                        (str(session["id"]),),
                    )
                    conn.commit()
                    raise HTTPException(
                        status_code=status.HTTP_410_GONE,
                        detail={"error": "confirmation_expired", "message": "Confirmation token expired. Please start again."},
                    )

                # Handle explicit patient rejection
                if req.decision == "reject":
                    cur.execute(
                        "UPDATE verified_actions SET status = 'rejected', rejection_reason = 'user_rejected' WHERE operation_id = %s",
                        (str(operation_id),),
                    )
                    cur.execute(
                        "UPDATE conversation_sessions SET fsm_state = 'BOOKED', pending_action = NULL, updated_at = now() WHERE id = %s",
                        (str(session["id"]),),
                    )
                    conn.commit()
                    return AppointmentModificationOperationResponse(
                        operation_id=operation_id,
                        action_type=expected_action_type,  # type: ignore[arg-type]
                        status="rejected",
                        verified_post_commit=False,
                        appointment_id=UUID(np["appointment_id"]),
                        patient_id=patient_id,
                        message="Modification cancelled at your request. Your existing appointment remains unchanged.",
                    )

                # Mark executing
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'executing',
                        idempotency_key = %s,
                        intent_persisted_at = coalesce(intent_persisted_at, now()),
                        execution_started_at = now()
                    WHERE operation_id = %s
                    """,
                    (scoped_key, str(operation_id)),
                )

                # Lock 3: appointments row FOR UPDATE
                appt_id = UUID(np["appointment_id"])
                cur.execute(
                    """
                    SELECT id, patient_id, provider_id, clinic_id, schedule_slot_id,
                           specialty, slot_start, slot_end, status,
                           coalesce(version, 1) AS version,
                           coalesce(reschedule_count, 0) AS reschedule_count
                    FROM appointments
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(appt_id),),
                )
                appt = cur.fetchone()
                if appt is None or str(appt["patient_id"]) != str(patient_id):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "appointment_unauthorized", "message": "Appointment ownership verification failed."},
                    )

                before_version = int(appt["version"])
                expected_version = int(np["expected_version"])

                # Idempotent already-cancelled check
                if expected_action_type == "cancel_appointment" and appt["status"] == "cancelled":
                    cur.execute(
                        """
                        SELECT operation_id, appointment_id, patient_id, action_type,
                               before_version, after_version, before_status, after_status,
                               before_slot_start, before_slot_end, after_slot_start, after_slot_end,
                               reason
                        FROM appointment_modification_events
                        WHERE appointment_id = %s AND action_type = 'cancel_appointment'
                        ORDER BY created_at DESC LIMIT 1
                        """,
                        (str(appt_id),),
                    )
                    prev_ev = cur.fetchone()
                    cur.execute(
                        "UPDATE verified_actions SET status = 'rejected', rejection_reason = 'already_cancelled' WHERE operation_id = %s",
                        (str(operation_id),),
                    )
                    cur.execute(
                        "UPDATE conversation_sessions SET fsm_state = 'BOOKED', pending_action = NULL, updated_at = now() WHERE id = %s",
                        (str(session["id"]),),
                    )
                    conn.commit()
                    return AppointmentModificationOperationResponse(
                        operation_id=operation_id,
                        action_type="cancel_appointment",
                        status="verified",
                        verified_post_commit=True,
                        appointment_id=appt_id,
                        patient_id=patient_id,
                        before_version=before_version,
                        after_version=before_version,
                        before_status="cancelled",
                        after_status="cancelled",
                        cancellation_reason=prev_ev.get("reason") if prev_ev else None,
                        message=f"Appointment {appt_id} was already cancelled.",
                    )

                if before_version != expected_version:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "stale_appointment_version",
                            "message": "Appointment changed before confirmation. Your original state is preserved; please refresh.",
                        },
                    )

                if expected_action_type == "reschedule_appointment":
                    can_resched, _can_cancel, inelig = _evaluate_appointment_eligibility(appt)
                    if not can_resched:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"error": inelig or "appointment_not_reschedulable", "message": "Appointment is no longer eligible for rescheduling."},
                        )

                    old_slot_id = str(appt["schedule_slot_id"])
                    new_slot_id = str(np["replacement_slot_id"])
                    # Lock 4: deterministic ascending UUID lock order on provider_schedules
                    ordered_slots = sorted({old_slot_id, new_slot_id})
                    cur.execute(
                        """
                        SELECT ps.id, ps.provider_id, ps.slot_start, ps.slot_end, ps.is_blocked,
                               p.clinic_id, p.specialty, p.is_active AS provider_active,
                               c.timezone AS clinic_timezone, c.hours_json
                        FROM provider_schedules ps
                        JOIN providers p ON p.id = ps.provider_id
                        JOIN clinics c ON c.id = p.clinic_id
                        WHERE ps.id = ANY(%s::uuid[])
                        ORDER BY ps.id ASC
                        FOR UPDATE
                        """,
                        (ordered_slots,),
                    )
                    locked_slots = {str(r["id"]): r for r in cur.fetchall()}
                    new_slot = locked_slots.get(new_slot_id)
                    if new_slot is None or new_slot["is_blocked"] or not new_slot["provider_active"]:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"error": "replacement_slot_unavailable", "message": "Replacement slot is no longer available. Your original appointment remains active."},
                        )

                    cur.execute(
                        """
                        SELECT id FROM appointments
                        WHERE schedule_slot_id = %s
                          AND status IN ('confirmed', 'checked_in')
                          AND id <> %s
                        """,
                        (new_slot_id, str(appt_id)),
                    )
                    if cur.fetchone() is not None:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"error": "replacement_slot_unavailable", "message": "Replacement slot was booked by another request. Your original appointment remains active."},
                        )

                    if hooks.fail_before_commit:
                        raise SimulatedModificationFaultError("Simulated pre-commit fault during reschedule.")

                    after_version = before_version + 1
                    cur.execute(
                        """
                        UPDATE appointments
                        SET schedule_slot_id = %s,
                            provider_id = %s,
                            clinic_id = %s,
                            specialty = %s,
                            slot_start = %s,
                            slot_end = %s,
                            version = %s,
                            last_modified_operation_id = %s,
                            rescheduled_from_slot_id = %s,
                            rescheduled_at = now(),
                            reschedule_count = coalesce(reschedule_count, 0) + 1,
                            updated_at = now()
                        WHERE id = %s AND version = %s
                        """,
                        (
                            new_slot_id,
                            str(new_slot["provider_id"]),
                            str(new_slot["clinic_id"]),
                            new_slot["specialty"],
                            new_slot["slot_start"],
                            new_slot["slot_end"],
                            after_version,
                            str(operation_id),
                            old_slot_id,
                            str(appt_id),
                            before_version,
                        ),
                    )
                    cur.execute(
                        """
                        INSERT INTO appointment_modification_events (
                            operation_id, appointment_id, patient_id, action_type,
                            before_version, after_version, before_status, after_status,
                            before_slot_id, after_slot_id, before_provider_id, after_provider_id,
                            before_clinic_id, after_clinic_id,
                            before_slot_start, before_slot_end, after_slot_start, after_slot_end,
                            reason, performed_by_session_id
                        )
                        VALUES (%s, %s, %s, 'reschedule_appointment', %s, %s, %s, 'confirmed',
                                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            str(operation_id),
                            str(appt_id),
                            str(patient_id),
                            before_version,
                            after_version,
                            appt["status"],
                            old_slot_id,
                            new_slot_id,
                            str(appt["provider_id"]),
                            str(new_slot["provider_id"]),
                            str(appt["clinic_id"]),
                            str(new_slot["clinic_id"]),
                            appt["slot_start"],
                            appt["slot_end"],
                            new_slot["slot_start"],
                            new_slot["slot_end"],
                            np.get("reason"),
                            str(session["id"]),
                        ),
                    )
                else:
                    # cancel_appointment
                    _can_resched, can_cancel, inelig = _evaluate_appointment_eligibility(appt)
                    if not can_cancel:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={"error": inelig or "appointment_not_cancellable", "message": "Appointment is no longer eligible for cancellation."},
                        )

                    if hooks.fail_before_commit:
                        raise SimulatedModificationFaultError("Simulated pre-commit fault during cancellation.")

                    after_version = before_version + 1
                    cancel_reason = np.get("cancellation_reason")
                    cur.execute(
                        """
                        UPDATE appointments
                        SET status = 'cancelled',
                            attendance_status = 'cancelled',
                            cancelled_at = now(),
                            cancellation_reason = %s,
                            version = %s,
                            last_modified_operation_id = %s,
                            updated_at = now()
                        WHERE id = %s AND version = %s
                        """,
                        (cancel_reason, after_version, str(operation_id), str(appt_id), before_version),
                    )
                    cur.execute(
                        """
                        INSERT INTO appointment_modification_events (
                            operation_id, appointment_id, patient_id, action_type,
                            before_version, after_version, before_status, after_status,
                            before_slot_id, after_slot_id, before_provider_id, after_provider_id,
                            before_clinic_id, after_clinic_id,
                            before_slot_start, before_slot_end, after_slot_start, after_slot_end,
                            reason, performed_by_session_id
                        )
                        VALUES (%s, %s, %s, 'cancel_appointment', %s, %s, %s, 'cancelled',
                                %s, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            str(operation_id),
                            str(appt_id),
                            str(patient_id),
                            before_version,
                            after_version,
                            appt["status"],
                            str(appt["schedule_slot_id"]),
                            str(appt["provider_id"]),
                            str(appt["provider_id"]),
                            str(appt["clinic_id"]),
                            str(appt["clinic_id"]),
                            appt["slot_start"],
                            appt["slot_end"],
                            appt["slot_start"],
                            appt["slot_end"],
                            cancel_reason,
                            str(session["id"]),
                        ),
                    )
                    _sync_followup_on_cancellation_in_tx(cur, appointment_id=appt_id)

                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'committed_unverified',
                        resulting_appointment_id = %s,
                        executed_at = now()
                    WHERE operation_id = %s
                    """,
                    (str(appt_id), str(operation_id)),
                )
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'BOOKED', pending_action = NULL, updated_at = now()
                    WHERE id = %s
                    """,
                    (str(session["id"]),),
                )
                record_audit_event(
                    conn,
                    actor_type="patient_session",
                    actor_id=str(session["id"]),
                    entity_type="appointment",
                    entity_id=str(appt_id),
                    action=expected_action_type,
                    metadata={"operation_id": str(operation_id), "before_version": before_version, "after_version": after_version},
                )
                conn.commit()
    except HTTPException:
        raise
    except (psycopg.errors.UniqueViolation, psycopg.errors.ExclusionViolation):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "slot_conflict",
                "message": "The replacement slot conflicted with another active appointment. Your original appointment remains active.",
            },
        )
    except (psycopg.errors.DeadlockDetected, psycopg.errors.SerializationFailure):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "concurrent_modification_conflict",
                "message": "Another update was in progress. Your original appointment was preserved; please retry.",
            },
        )
    except SimulatedModificationFaultError:
        if operation_id is not None:
            with get_db_connection() as err_conn:
                with err_conn.cursor() as cur:
                    cur.execute(
                        "UPDATE verified_actions SET status = 'unknown', recovery_eligible = true, recovery_status = 'pending', last_error = 'pre_commit_fault' WHERE operation_id = %s",
                        (str(operation_id),),
                    )
                err_conn.commit()
        return AppointmentModificationOperationResponse(
            operation_id=operation_id or uuid4(),
            action_type=expected_action_type,  # type: ignore[arg-type]
            status="unknown",
            verified_post_commit=False,
            recovery_pending=True,
            message="Modification outcome is uncertain due to an interrupted connection. Check operation status before retrying.",
        )

    assert operation_id is not None

    # 3. Independent Post-Commit Read-Back Verification
    if hooks.fail_after_commit_before_verify:
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    "UPDATE verified_actions SET status = 'unknown', recovery_eligible = true, recovery_status = 'pending', last_error = 'lost_response_after_commit' WHERE operation_id = %s",
                    (str(operation_id),),
                )
            err_conn.commit()
        return AppointmentModificationOperationResponse(
            operation_id=operation_id,
            action_type=expected_action_type,  # type: ignore[arg-type]
            status="unknown",
            verified_post_commit=False,
            recovery_pending=True,
            message="Modification was submitted, but confirmation read-back was interrupted. Reconciling status safely.",
        )

    ev = _independent_modification_readback(operation_id)
    if ev is None:
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    "UPDATE verified_actions SET status = 'unknown', recovery_eligible = true, recovery_status = 'pending', last_error = 'readback_missing' WHERE operation_id = %s",
                    (str(operation_id),),
                )
            err_conn.commit()
        return AppointmentModificationOperationResponse(
            operation_id=operation_id,
            action_type=expected_action_type,  # type: ignore[arg-type]
            status="unknown",
            verified_post_commit=False,
            recovery_pending=True,
            message="Independent verification could not confirm the update yet. Recovery is pending.",
        )

    res = _build_verified_mod_response(ev, reconciled=False)
    with get_db_connection() as fin_conn:
        with fin_conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'verified',
                    post_commit_verified_at = now(),
                    recovery_status = 'none'
                WHERE operation_id = %s
                """,
                (str(operation_id),),
            )
            cur.execute(
                """
                INSERT INTO idempotency_keys (key, endpoint, request_hash, operation_id, response_status, response_body, expires_at)
                VALUES (%s, %s, %s, %s, 200, %s::jsonb, now() + interval '24 hours')
                ON CONFLICT (key) DO UPDATE SET response_body = EXCLUDED.response_body
                """,
                (scoped_key, f"bookings/{expected_action_type}", req_hash, str(operation_id), json.dumps(res.model_dump(mode="json"))),
            )
        fin_conn.commit()

    # Phase 9.5: Best-effort post-commit transactional email enqueue & stale reminder suppression
    try:
        from app.core import database as _db_mod
        if _db_mod._pool is not None:
            from app.services.email_notification_service import (
                enqueue_patient_email_job,
                suppress_obsolete_appointment_emails,
            )
            _pat_id = UUID(str(ev["patient_id"]))
            _raw_cid = ev.get("after_clinic_id") or ev.get("before_clinic_id")
            _clinic_id = UUID(str(_raw_cid)) if _raw_cid else None
            _lang = str((session.get("collected_slots") or {}).get("preferred_language") or "en-IN")
            _use_rep = bool(session.get("patient_id") and str(session["patient_id"]) != str(_pat_id))
            _ref = f"APT-{str(ev['appointment_id'])[:8].upper()}"
            _clinic_name = str(
                ev.get("clinic_name")
                or getattr(res, "clinic_name", None)
                or "CareLoop Demo Clinic"
            )
            _slot_label = str(getattr(res, "after_slot_label_ist", None) or "")
            if expected_action_type == "reschedule_appointment":
                suppress_obsolete_appointment_emails(ev["appointment_id"], "appointment_rescheduled")
                enqueue_patient_email_job(
                    idempotency_key=f"email:booking_rescheduled:{operation_id}",
                    clinic_id=_clinic_id,
                    clinic_name=_clinic_name,
                    patient_id=_pat_id,
                    notification_type="booking_rescheduled",
                    reference=_ref,
                    language_code=_lang,
                    related_operation_id=operation_id,
                    related_appointment_id=ev["appointment_id"],
                    slot_ist=_slot_label,
                    use_family_representative=_use_rep,
                )
                if isinstance(ev.get("after_slot_start"), datetime):
                    _rem_at = ev["after_slot_start"] - timedelta(hours=2)
                    if _rem_at > datetime.now(timezone.utc):
                        enqueue_patient_email_job(
                            idempotency_key=f"email:appointment_reminder:{ev['appointment_id']}:v{ev['after_version']}",
                            clinic_id=_clinic_id,
                            clinic_name=_clinic_name,
                            patient_id=_pat_id,
                            notification_type="appointment_reminder",
                            reference=_ref,
                            language_code=_lang,
                            related_operation_id=operation_id,
                            related_appointment_id=ev["appointment_id"],
                            slot_ist=_slot_label,
                            scheduled_for=_rem_at,
                            use_family_representative=_use_rep,
                        )
            else:
                suppress_obsolete_appointment_emails(ev["appointment_id"], "appointment_cancelled")
                enqueue_patient_email_job(
                    idempotency_key=f"email:booking_cancelled:{operation_id}",
                    clinic_id=_clinic_id,
                    clinic_name=_clinic_name,
                    patient_id=_pat_id,
                    notification_type="booking_cancelled",
                    reference=_ref,
                    language_code=_lang,
                    related_operation_id=operation_id,
                    related_appointment_id=ev["appointment_id"],
                    use_family_representative=_use_rep,
                )
    except Exception:
        pass

    return res


def reconcile_modification_operation(
    session: Dict[str, Any],
    operation_id: UUID,
) -> AppointmentModificationOperationResponse:
    """Reconcile an uncertain reschedule or cancellation using immutable appointment_modification_events.

    Correctly recovers an earlier operation even if a subsequent modification has already occurred,
    and NEVER recreates a cancelled appointment or blindly replays a mutation.
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh_sess, patient_id, _ctx_id = _assert_authorized_patient_session(cur, session, lock_session=False)
            cur.execute(
                """
                SELECT operation_id, session_id, action_type, status, target_patient_id, target_appointment_id, last_error
                FROM verified_actions
                WHERE session_id = %s
                  AND operation_id = %s
                  AND action_type IN ('reschedule_appointment', 'cancel_appointment')
                """,
                (str(session["id"]), str(operation_id)),
            )
            action = cur.fetchone()

    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "operation_not_found", "message": "Modification operation not found for this session."},
        )
    if action.get("target_patient_id") and str(action["target_patient_id"]) != str(patient_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "patient_context_mismatch", "message": "Operation belongs to a different patient context."},
        )

    # Check immutable event history FIRST — works even if later operations advanced appointments.version!
    ev = _independent_modification_readback(operation_id)
    if ev is not None:
        with get_db_connection() as fin_conn:
            with fin_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'verified',
                        post_commit_verified_at = coalesce(post_commit_verified_at, now()),
                        recovery_status = 'recovered',
                        recovery_completed_at = coalesce(recovery_completed_at, now())
                    WHERE operation_id = %s
                    """,
                    (str(operation_id),),
                )
            fin_conn.commit()
        return _build_verified_mod_response(ev, reconciled=True)

    # Event does not exist -> transaction never committed (original appointment untouched!)
    return AppointmentModificationOperationResponse(
        operation_id=operation_id,
        action_type=action["action_type"],
        status=action["status"],
        verified_post_commit=False,
        appointment_id=action.get("target_appointment_id"),
        patient_id=patient_id,
        recovery_pending=action["status"] in {"unknown", "intent_persisted", "executing", "committed_unverified"},
        reconciled=False,
        message=(
            "This modification did not commit before the interruption. Your original appointment was preserved; "
            "you may safely review and submit a fresh request."
        ),
    )
