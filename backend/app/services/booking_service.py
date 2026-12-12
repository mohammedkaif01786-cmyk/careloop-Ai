"""Verified booking execution, independent post-commit read-back, and unknown-outcome reconciliation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID

import psycopg
from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import canonical_request_hash, hash_token, verify_token_hash
from app.schemas.bookings import (
    BookingConfirmRequest,
    BookingOperationResponse,
    BookingProposeRequest,
    BookingProposeResponse,
    BookingSummary,
)
from app.services.availability_service import format_ist_range, is_within_clinic_hours
from app.services.clinical_safety import is_session_clinically_locked
from app.services.recovery_ledger import append_ledger_event, record_audit_event
from app.services.verified_actions import ActionStatus, validate_and_stage_booking_proposal


class SimulatedBookingFaultError(RuntimeError):
    """Test-only exception used to exercise pre-commit and lost-response recovery paths."""


@dataclass
class BookingTestHooks:
    """Internal test-only fault-injection hooks (never exposed via HTTP endpoints)."""

    fail_before_intent_persist: bool = False
    fail_before_commit: bool = False
    fail_after_commit_before_verify: bool = False


def propose_booking(
    session: Dict[str, Any],
    req: BookingProposeRequest,
) -> BookingProposeResponse:
    """Validate booking proposal via Verified Action Engine and issue confirmation token."""
    with get_db_connection() as conn:
        staged = validate_and_stage_booking_proposal(
            conn,
            session=session,
            schedule_slot_id=req.schedule_slot_id,
            reason=req.reason,
            followup_id=req.followup_id,
        )

    np = staged["normalized_payload"]
    summary = BookingSummary(
        patient_id=UUID(np["patient_id"]),
        provider_id=UUID(np["provider_id"]),
        provider_name=np["provider_name"],
        clinic_id=UUID(np["clinic_id"]),
        clinic_name=np["clinic_name"],
        schedule_slot_id=UUID(np["schedule_slot_id"]),
        specialty=np["specialty"],
        slot_start_utc=datetime.fromisoformat(np["slot_start_utc"]),
        slot_end_utc=datetime.fromisoformat(np["slot_end_utc"]),
        slot_start_ist=np["slot_start_ist"],
        slot_end_ist=np["slot_end_ist"],
        reason=np["reason"],
    )
    prompt = (
        f"Please confirm booking with {summary.provider_name} ({summary.specialty}) "
        f"at {summary.clinic_name} on {staged['label_ist']} for: {summary.reason}."
    )
    return BookingProposeResponse(
        operation_id=staged["operation_id"],
        status="awaiting_confirmation",
        confirmation_token=staged["confirmation_token"],
        expires_at=staged["expires_at"],
        booking_summary=summary,
        confirmation_prompt=prompt,
    )


def _build_verified_response(
    *,
    operation_id: UUID,
    appt_row: Dict[str, Any],
    normalized_payload: Dict[str, Any],
    reconciled: bool = False,
) -> BookingOperationResponse:
    """Deterministic confirmation message built exclusively by backend from committed DB row."""
    slot_start_utc = appt_row["slot_start"].astimezone(timezone.utc)
    slot_end_utc = appt_row["slot_end"].astimezone(timezone.utc)
    slot_start_ist, _, label_ist = format_ist_range(slot_start_utc, slot_end_utc)
    provider_name = appt_row.get("provider_name") or normalized_payload["provider_name"]
    clinic_name = appt_row.get("clinic_name") or normalized_payload["clinic_name"]
    verb = "reconciled and verified" if reconciled else "confirmed and verified"

    return BookingOperationResponse(
        operation_id=operation_id,
        status=ActionStatus.VERIFIED.value,
        verified_post_commit=True,
        appointment_id=appt_row["id"],
        patient_id=appt_row.get("patient_id") or (UUID(normalized_payload["patient_id"]) if normalized_payload.get("patient_id") else None),
        followup_id=appt_row.get("followup_id") or (UUID(normalized_payload["followup_id"]) if normalized_payload.get("followup_id") else None),
        schedule_slot_id=appt_row["schedule_slot_id"],
        slot_start_utc=slot_start_utc,
        slot_start_ist=slot_start_ist,
        provider_name=provider_name,
        clinic_name=clinic_name,
        recovery_pending=False,
        message=(
            f"Appointment {verb} (Reference {appt_row['id']}): "
            f"{provider_name} at {clinic_name} on {label_ist}."
        ),
    )


def _finalize_followup_link_and_suppress_reminders_in_tx(
    cur: Any,
    *,
    followup_id: Any,
    appointment_id: Any,
    operation_id: Any,
) -> None:
    """Link verified booking to follow-up and atomically suppress future rebooking reminders."""
    if not followup_id:
        return
    cur.execute(
        """
        UPDATE patient_followups
        SET status = CASE
                WHEN status IN ('completed', 'withdrawn', 'cancelled') THEN status
                ELSE 'appointment_booked'
            END,
            linked_appointment_id = coalesce(linked_appointment_id, %s),
            linked_operation_id = coalesce(linked_operation_id, %s),
            requires_staff_intervention = false,
            updated_at = now()
        WHERE id = %s
        """,
        (str(appointment_id), str(operation_id), str(followup_id)),
    )
    cur.execute(
        """
        UPDATE followup_reminder_jobs
        SET status = 'suppressed',
            suppression_reason = 'verified_booking_linked',
            updated_at = now()
        WHERE followup_id = %s
          AND status IN ('scheduled', 'in_progress')
        """,
        (str(followup_id),),
    )


def _independent_post_commit_readback(
    operation_id: UUID,
    normalized_payload: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Step E: Open an independent DB connection to read back and compare committed appointment."""
    with get_db_connection() as verify_conn:
        with verify_conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.id, a.operation_id, a.patient_id, a.provider_id, a.clinic_id,
                       a.schedule_slot_id, a.followup_id, a.slot_start, a.slot_end, a.status,
                       p.full_name AS provider_name, c.name AS clinic_name
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.operation_id = %s
                """,
                (str(operation_id),),
            )
            appt = cur.fetchone()

    if appt is None:
        return None

    matches = (
        str(appt["patient_id"]) == normalized_payload["patient_id"]
        and str(appt["provider_id"]) == normalized_payload["provider_id"]
        and str(appt["clinic_id"]) == normalized_payload["clinic_id"]
        and str(appt["schedule_slot_id"]) == normalized_payload["schedule_slot_id"]
        and appt["status"] == "confirmed"
    )
    if not matches:
        return None
    return dict(appt)


def _save_idempotency_record(
    conn: psycopg.Connection,
    *,
    scoped_key: str,
    req_hash: str,
    operation_id: UUID,
    response_status: int,
    response_obj: BookingOperationResponse,
) -> None:
    """Persist idempotency cache record for safe retry replay."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO idempotency_keys (
                key, endpoint, request_hash, operation_id, response_status, response_body, expires_at
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, now() + interval '24 hours')
            ON CONFLICT (key) DO UPDATE SET
                response_status = EXCLUDED.response_status,
                response_body = EXCLUDED.response_body
            """,
            (
                scoped_key,
                "bookings/confirm",
                req_hash,
                str(operation_id),
                response_status,
                json.dumps(response_obj.model_dump(mode="json")),
            ),
        )


def reconcile_booking_operation(
    session: Dict[str, Any],
    operation_id: UUID,
) -> BookingOperationResponse:
    """Step F: Reconcile an operation using original operation_id without duplicating bookings."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, operation_id, session_id, action_type, normalized_payload,
                       status, rejection_reason, idempotency_key, resulting_appointment_id, last_error,
                       recovery_status, recovery_attempts, next_recovery_at,
                       requires_staff_escalation, handoff_ticket_id, escalation_reason,
                       patient_context_id, target_patient_id, followup_id
                FROM verified_actions
                WHERE session_id = %s AND operation_id = %s AND action_type = 'book_appointment'
                """,
                (str(session["id"]), str(operation_id)),
            )
            action = cur.fetchone()

    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "operation_not_found", "message": "Booking operation not found for this session."},
        )

    np = action["normalized_payload"] or {}
    current_status = action["status"]

    if current_status in {
        ActionStatus.AWAITING_CONFIRMATION.value,
        ActionStatus.PROPOSED.value,
    }:
        return BookingOperationResponse(
            operation_id=operation_id,
            status=current_status,
            verified_post_commit=False,
            recovery_pending=False,
            message="Booking is still awaiting explicit patient confirmation.",
        )

    if current_status in {ActionStatus.REJECTED.value, ActionStatus.FAILED.value}:
        return BookingOperationResponse(
            operation_id=operation_id,
            status=current_status,
            verified_post_commit=False,
            recovery_pending=False,
            recovery_status=action.get("recovery_status"),
            recovery_attempts=int(action.get("recovery_attempts") or 0),
            requires_staff_escalation=bool(action.get("requires_staff_escalation")),
            handoff_ticket_id=action.get("handoff_ticket_id"),
            escalation_reason=action.get("escalation_reason"),
            message=f"Booking did not succeed ({action['rejection_reason'] or action['last_error'] or current_status}).",
        )

    # For VERIFIED, COMMITTED_UNVERIFIED, EXECUTING, INTENT_PERSISTED, or UNKNOWN:
    # Always inspect the actual PostgreSQL appointments table by original operation_id.
    # Hardening Rule 4 & 5: Read-only reconciliation works even when session is escalated,
    # and never marks an uncertain booking as failed if the DB read-back itself fails.
    try:
        committed_appt = _independent_post_commit_readback(operation_id, np)
    except Exception:
        return BookingOperationResponse(
            operation_id=operation_id,
            status=ActionStatus.UNKNOWN.value,
            verified_post_commit=False,
            recovery_pending=True,
            message=(
                f"Unable to verify booking outcome for operation {operation_id} right now. "
                "Recovery pending: original operation state preserved."
            ),
        )

    if committed_appt is not None:
        resp_obj = _build_verified_response(
            operation_id=operation_id,
            appt_row=committed_appt,
            normalized_payload=np,
            reconciled=(current_status != ActionStatus.VERIFIED.value),
        )
        resp_obj.recovery_attempts = int(action.get("recovery_attempts") or 0)
        resp_obj.recovery_status = (
            "recovered" if (current_status != ActionStatus.VERIFIED.value or resp_obj.recovery_attempts > 0) else action.get("recovery_status")
        )
        if current_status != ActionStatus.VERIFIED.value:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE verified_actions
                        SET status = %s,
                            resulting_appointment_id = %s,
                            post_commit_verified_at = now(),
                            executed_at = coalesce(executed_at, now()),
                            recovery_eligible = false,
                            recovery_status = 'recovered',
                            recovery_completed_at = coalesce(recovery_completed_at, now()),
                            terminal_recovery_state = 'manual_reconciled_verified',
                            requires_staff_escalation = false,
                            locked_by_worker = NULL,
                            locked_until = NULL,
                            worker_claim_token = NULL
                        WHERE id = %s
                          AND status <> 'verified'
                        """,
                        (ActionStatus.VERIFIED.value, str(committed_appt["id"]), str(action["id"])),
                    )
                    cur.execute(
                        """
                        UPDATE conversation_sessions
                        SET fsm_state = CASE
                                WHEN is_locked_clinical OR fsm_state = 'ESCALATED' THEN 'ESCALATED'
                                WHEN patient_id IS NOT DISTINCT FROM %s THEN 'BOOKED'
                                ELSE fsm_state
                            END,
                            pending_action = CASE
                                WHEN patient_id IS NOT DISTINCT FROM %s THEN NULL
                                ELSE pending_action
                            END,
                            updated_at = now()
                        WHERE id = %s
                        """,
                        (
                            str(committed_appt["patient_id"]),
                            str(committed_appt["patient_id"]),
                            str(session["id"]),
                        ),
                    )
                    _finalize_followup_link_and_suppress_reminders_in_tx(
                        cur,
                        followup_id=action.get("followup_id") or np.get("followup_id"),
                        appointment_id=committed_appt["id"],
                        operation_id=operation_id,
                    )
                    if action.get("idempotency_key"):
                        cur.execute(
                            """
                            UPDATE idempotency_keys
                            SET response_status = 200,
                                response_body = %s::jsonb
                            WHERE key = %s
                            """,
                            (json.dumps(resp_obj.model_dump(mode="json")), action["idempotency_key"]),
                        )
                append_ledger_event(
                    conn,
                    session_id=session["id"],
                    event_type="booking_reconciled_verified",
                    redacted_summary=f"Reconciled appointment {committed_appt['id']} via operation_id.",
                )
                record_audit_event(
                    conn,
                    actor_type="system",
                    actor_id="reconciliation_service",
                    entity_type="appointment",
                    entity_id=str(committed_appt["id"]),
                    action="operation_reconciled_verified",
                    metadata={"operation_id": str(operation_id), "previous_status": current_status},
                )
                conn.commit()
        return resp_obj

    # No committed appointment row exists for operation_id
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verified_actions
                SET status = %s,
                    last_error = coalesce(last_error, 'reconciled_no_committed_appointment'),
                    recovery_eligible = false,
                    recovery_status = CASE
                        WHEN requires_staff_escalation THEN 'escalated'
                        ELSE 'terminal_failed'
                    END,
                    locked_by_worker = NULL,
                    locked_until = NULL,
                    worker_claim_token = NULL
                WHERE id = %s
                  AND status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown')
                """,
                (ActionStatus.FAILED.value, str(action["id"])),
            )
            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = 'SLOT_SELECTION', pending_action = NULL, updated_at = now()
                WHERE id = %s
                  AND fsm_state = 'CONFIRMING_BOOKING'
                  AND NOT is_locked_clinical
                """,
                (str(session["id"]),),
            )
        record_audit_event(
            conn,
            actor_type="system",
            actor_id="reconciliation_service",
            entity_type="verified_action",
            entity_id=str(operation_id),
            action="operation_reconciled_not_committed",
            metadata={"previous_status": current_status},
        )
        conn.commit()

    return BookingOperationResponse(
        operation_id=operation_id,
        status=ActionStatus.FAILED.value,
        verified_post_commit=False,
        recovery_pending=False,
        recovery_status="escalated" if action.get("requires_staff_escalation") else "terminal_failed",
        recovery_attempts=int(action.get("recovery_attempts") or 0),
        requires_staff_escalation=bool(action.get("requires_staff_escalation")),
        handoff_ticket_id=action.get("handoff_ticket_id"),
        escalation_reason=action.get("escalation_reason"),
        message="Reconciliation confirmed no appointment was committed for this operation. You may select a slot again.",
    )


def confirm_and_execute_booking(
    session: Dict[str, Any],
    req: BookingConfirmRequest,
    idempotency_key: str,
    test_hooks: Optional[BookingTestHooks] = None,
) -> BookingOperationResponse:
    """Steps C, D, E, F: Persist intent, execute atomic booking TX, verify post-commit, handle unknown."""
    if not idempotency_key or len(idempotency_key.strip()) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "missing_idempotency_key", "message": "Idempotency-Key header is required."},
        )

    hooks = test_hooks or BookingTestHooks()
    scoped_idem_key = f"book:{session['id']}:{idempotency_key.strip()}"
    req_hash = canonical_request_hash(
        {
            "endpoint": "bookings/confirm",
            "session_id": str(session["id"]),
            "confirmation_token": req.confirmation_token,
            "decision": req.decision,
        }
    )

    # 0. Check session-bound idempotency cache first
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT request_hash, operation_id, response_status, response_body
                FROM idempotency_keys
                WHERE key = %s AND expires_at > now()
                """,
                (scoped_idem_key,),
            )
            cached = cur.fetchone()
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "idempotency_payload_mismatch",
                            "message": "Idempotency-Key was already used with an altered payload.",
                        },
                    )
                cached_body = cached["response_body"]
                if cached_body.get("status") in {"unknown", "committed_unverified", "executing", "intent_persisted"}:
                    return reconcile_booking_operation(session, UUID(cached_body["operation_id"]))
                return BookingOperationResponse(**cached_body)

            # 1. Validate confirmation token for this session
            conf_hash = hash_token(req.confirmation_token)
            cur.execute(
                """
                SELECT id, operation_id, normalized_payload, status, confirmation_token_hash,
                       patient_context_id, target_patient_id, followup_id
                FROM verified_actions
                WHERE session_id = %s
                  AND action_type = 'book_appointment'
                  AND confirmation_token_hash = %s
                """,
                (str(session["id"]), conf_hash),
            )
            action = cur.fetchone()

    if action is None or not verify_token_hash(req.confirmation_token, action["confirmation_token_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_confirmation_token", "message": "Invalid booking confirmation token."},
        )

    operation_id = action["operation_id"]
    np = action["normalized_payload"]

    if action["status"] != ActionStatus.AWAITING_CONFIRMATION.value:
        if action["status"] in {
            ActionStatus.INTENT_PERSISTED.value,
            ActionStatus.EXECUTING.value,
            ActionStatus.COMMITTED_UNVERIFIED.value,
            ActionStatus.UNKNOWN.value,
        }:
            return reconcile_booking_operation(session, operation_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "confirmation_token_already_consumed",
                "message": f"Booking proposal is already in '{action['status']}' state.",
            },
        )

    if is_session_clinically_locked(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )

    expires_at = datetime.fromisoformat(np["expires_at"])
    if expires_at <= datetime.now(timezone.utc):
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s, rejection_reason = 'confirmation_expired'
                    WHERE id = %s
                    """,
                    (ActionStatus.REJECTED.value, str(action["id"])),
                )
            conn.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={"error": "confirmation_expired", "message": "Booking confirmation token has expired."},
        )

    if req.decision == "reject":
        resp_obj = BookingOperationResponse(
            operation_id=operation_id,
            status=ActionStatus.REJECTED.value,
            verified_post_commit=False,
            recovery_pending=False,
            message="Booking cancelled prior to execution. No appointment was created.",
        )
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s, rejection_reason = 'patient_declined', idempotency_key = %s
                    WHERE id = %s
                    """,
                    (ActionStatus.REJECTED.value, scoped_idem_key, str(action["id"])),
                )
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'SLOT_SELECTION', pending_action = NULL, updated_at = now()
                    WHERE id = %s
                      AND NOT is_locked_clinical
                      AND fsm_state <> 'ESCALATED'
                    """,
                    (str(session["id"]),),
                )
            _save_idempotency_record(
                conn,
                scoped_key=scoped_idem_key,
                req_hash=req_hash,
                operation_id=operation_id,
                response_status=200,
                response_obj=resp_obj,
            )
            append_ledger_event(
                conn,
                session_id=session["id"],
                event_type="booking_rejected",
                redacted_summary="Patient declined booking confirmation; zero appointments created.",
            )
            conn.commit()
        return resp_obj

    # 2. Step C — Persist confirmed booking intent BEFORE attempting appointment mutation
    try:
        if hooks.fail_before_intent_persist:
            raise SimulatedBookingFaultError("Simulated database outage before intent persistence.")

        with get_db_connection() as intent_conn:
            with intent_conn.cursor() as cur:
                # Lock session row consistently before persisting booking intent
                cur.execute(
                    """
                    SELECT consent_status, is_locked_clinical, fsm_state, patient_id, active_context_id
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session["id"]),),
                )
                sess_check = cur.fetchone()
                if sess_check is None or is_session_clinically_locked(sess_check):
                    intent_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
                    )
                if sess_check["consent_status"] != "granted":
                    intent_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "consent_required", "message": "Active patient consent is required."},
                    )
                expected_pid = action.get("target_patient_id") or np.get("patient_id")
                if expected_pid and str(sess_check.get("patient_id")) != str(expected_pid):
                    intent_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "stale_patient_context_token",
                            "message": "Booking confirmation does not match the currently active patient. Please select a slot for the active patient.",
                        },
                    )
                if (
                    action.get("patient_context_id")
                    and sess_check.get("active_context_id")
                    and str(action["patient_context_id"]) != str(sess_check["active_context_id"])
                ):
                    intent_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "stale_patient_context_token",
                            "message": "Booking confirmation belongs to a prior patient context.",
                        },
                    )

                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        idempotency_key = %s,
                        intent_persisted_at = now(),
                        recovery_eligible = true,
                        recovery_status = 'pending',
                        next_recovery_at = now() + interval '10 seconds'
                    WHERE id = %s AND status = %s
                    RETURNING id
                    """,
                    (
                        ActionStatus.INTENT_PERSISTED.value,
                        scoped_idem_key,
                        str(action["id"]),
                        ActionStatus.AWAITING_CONFIRMATION.value,
                    ),
                )
                updated_intent = cur.fetchone()
                if updated_intent is None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "concurrent_confirmation", "message": "Booking confirmation already in progress."},
                    )
            append_ledger_event(
                intent_conn,
                session_id=session["id"],
                event_type="booking_intent_persisted",
                redacted_summary=f"Confirmed booking intent persisted (operation_id={operation_id}).",
            )
            intent_conn.commit()
    except HTTPException:
        raise
    except Exception as exc:
        # Step C guarantee: do NOT promise recovery when DB failed before intent persistence
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "booking_intent_not_persisted",
                "recovery_pending": False,
                "message": "Database unavailable before booking intent could be saved. No booking was made and recovery cannot be promised.",
            },
        ) from exc

    # 3. Step D — Execute atomic PostgreSQL booking transaction
    committed = False
    try:
        with get_db_connection() as tx_conn:
            with tx_conn.cursor() as cur:
                # Deterministic lock ordering: conversation_sessions -> verified_actions -> provider_schedules
                cur.execute(
                    """
                    SELECT consent_status, is_locked_clinical, fsm_state
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session["id"]),),
                )
                sess_row = cur.fetchone()
                if sess_row is None or is_session_clinically_locked(sess_row) or sess_row["consent_status"] != "granted":
                    tx_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT if (sess_row and is_session_clinically_locked(sess_row)) else status.HTTP_403_FORBIDDEN,
                        detail={"error": "consent_or_lock_invalid", "message": "Consent inactive or clinical lock active."},
                    )

                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s, execution_started_at = now()
                    WHERE id = %s
                    """,
                    (ActionStatus.EXECUTING.value, str(action["id"])),
                )
                # Lock authoritative slot row
                cur.execute(
                    """
                    SELECT ps.id, ps.slot_start, ps.slot_end, ps.is_blocked,
                           p.id AS provider_id, p.is_active AS provider_active,
                           c.id AS clinic_id, c.timezone AS clinic_timezone, c.hours_json
                    FROM provider_schedules ps
                    JOIN providers p ON p.id = ps.provider_id
                    JOIN clinics c ON c.id = p.clinic_id
                    WHERE ps.id = %s
                    FOR UPDATE OF ps
                    """,
                    (np["schedule_slot_id"],),
                )
                slot_row = cur.fetchone()
                if (
                    slot_row is None
                    or slot_row["is_blocked"]
                    or not slot_row["provider_active"]
                    or slot_row["slot_start"] <= datetime.now(timezone.utc)
                    or not is_within_clinic_hours(
                        slot_row["slot_start"],
                        slot_row["slot_end"],
                        slot_row["clinic_timezone"],
                        slot_row["hours_json"],
                    )
                ):
                    tx_conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "slot_unavailable", "message": "Selected slot is no longer available."},
                    )

                if hooks.fail_before_commit:
                    raise SimulatedBookingFaultError("Simulated database failure before transaction commit.")

                cur.execute(
                    """
                    INSERT INTO appointments (
                        operation_id, patient_id, provider_id, clinic_id,
                        schedule_slot_id, specialty, slot_start, slot_end,
                        reason, status, source_session_id, source_context_id, followup_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'confirmed', %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        str(operation_id),
                        np["patient_id"],
                        np["provider_id"],
                        np["clinic_id"],
                        np["schedule_slot_id"],
                        np["specialty"],
                        np["slot_start_utc"],
                        np["slot_end_utc"],
                        np["reason"],
                        str(session["id"]),
                        np.get("patient_context_id") or (str(action["patient_context_id"]) if action.get("patient_context_id") else None),
                        np.get("followup_id") or (str(action["followup_id"]) if action.get("followup_id") else None),
                    ),
                )
                appt_id = cur.fetchone()["id"]

                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        resulting_appointment_id = %s,
                        executed_at = now(),
                        recovery_eligible = true,
                        recovery_status = 'pending'
                    WHERE id = %s
                    """,
                    (ActionStatus.COMMITTED_UNVERIFIED.value, str(appt_id), str(action["id"])),
                )
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = CASE
                            WHEN patient_id IS NOT DISTINCT FROM %s THEN 'BOOKED'
                            ELSE fsm_state
                        END,
                        pending_action = CASE
                            WHEN patient_id IS NOT DISTINCT FROM %s THEN NULL
                            ELSE pending_action
                        END,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (np["patient_id"], np["patient_id"], str(session["id"])),
                )
                record_audit_event(
                    tx_conn,
                    actor_type="patient_session",
                    actor_id=str(session["id"]),
                    entity_type="appointment",
                    entity_id=str(appt_id),
                    action="appointment_committed_unverified",
                    metadata={"operation_id": str(operation_id), "schedule_slot_id": np["schedule_slot_id"]},
                )

            tx_conn.commit()
            committed = True

            if hooks.fail_after_commit_before_verify:
                raise SimulatedBookingFaultError("Simulated lost response after real PostgreSQL commit.")

    except HTTPException as http_exc:
        detail_err = (
            http_exc.detail.get("error") if isinstance(http_exc.detail, dict) else "booking_rejected"
        )
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        rejection_reason = %s,
                        recovery_eligible = false,
                        recovery_status = 'terminal_failed'
                    WHERE id = %s
                    """,
                    (ActionStatus.FAILED.value, str(detail_err), str(action["id"])),
                )
            err_conn.commit()
        raise
    except psycopg.errors.UniqueViolation as exc:
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        rejection_reason = 'slot_already_booked',
                        recovery_eligible = false,
                        recovery_status = 'terminal_failed'
                    WHERE id = %s
                    """,
                    (ActionStatus.FAILED.value, str(action["id"])),
                )
            err_conn.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "slot_already_booked",
                "message": "This appointment slot was just booked by another request. Please pick another slot.",
            },
        ) from exc
    except psycopg.errors.ExclusionViolation as exc:
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        rejection_reason = 'patient_overlapping_appointment',
                        recovery_eligible = false,
                        recovery_status = 'terminal_failed'
                    WHERE id = %s
                    """,
                    (ActionStatus.FAILED.value, str(action["id"])),
                )
            err_conn.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "patient_overlapping_appointment",
                "message": "You already have a confirmed overlapping appointment at this time.",
            },
        ) from exc
    except SimulatedBookingFaultError as exc:
        if not committed:
            # Known pre-commit rollback: mark FAILED and preserve operation_id
            with get_db_connection() as err_conn:
                with err_conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE verified_actions
                        SET status = %s,
                            last_error = %s,
                            recovery_eligible = false,
                            recovery_status = 'terminal_failed'
                        WHERE id = %s
                        """,
                        (ActionStatus.FAILED.value, str(exc), str(action["id"])),
                    )
                err_conn.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error": "transaction_rolled_back",
                    "operation_id": str(operation_id),
                    "recovery_pending": False,
                    "message": "Booking transaction rolled back before commit. No appointment was created.",
                },
            ) from exc

        # Lost response / post-commit ambiguity: record UNKNOWN & return recovery-pending response
        unknown_resp = BookingOperationResponse(
            operation_id=operation_id,
            status=ActionStatus.UNKNOWN.value,
            verified_post_commit=False,
            recovery_pending=True,
            recovery_status="scheduled",
            message=(
                f"Booking outcome could not be confirmed immediately (operation {operation_id}). "
                "Recovery pending: check booking operation status before retrying."
            ),
        )
        with get_db_connection() as unk_conn:
            with unk_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        last_error = %s,
                        last_failure_code = %s,
                        recovery_eligible = true,
                        recovery_status = 'scheduled',
                        next_recovery_at = now() + interval '10 seconds'
                    WHERE id = %s
                    """,
                    (ActionStatus.UNKNOWN.value, str(exc), type(exc).__name__, str(action["id"])),
                )
            _save_idempotency_record(
                unk_conn,
                scoped_key=scoped_idem_key,
                req_hash=req_hash,
                operation_id=operation_id,
                response_status=202,
                response_obj=unknown_resp,
            )
            unk_conn.commit()
        return unknown_resp
    except (psycopg.OperationalError, psycopg.InterfaceError, TimeoutError) as exc:
        # Network/socket drop with unknown commit outcome
        unknown_resp = BookingOperationResponse(
            operation_id=operation_id,
            status=ActionStatus.UNKNOWN.value,
            verified_post_commit=False,
            recovery_pending=True,
            recovery_status="scheduled",
            message=(
                f"Connection interrupted while finalizing booking (operation {operation_id}). "
                "Recovery pending: verify status using operation_id."
            ),
        )
        try:
            with get_db_connection() as unk_conn:
                with unk_conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE verified_actions
                        SET status = %s,
                            last_error = %s,
                            last_failure_code = %s,
                            recovery_eligible = true,
                            recovery_status = 'scheduled',
                            next_recovery_at = now() + interval '10 seconds'
                        WHERE id = %s
                        """,
                        (ActionStatus.UNKNOWN.value, type(exc).__name__, type(exc).__name__, str(action["id"])),
                    )
                _save_idempotency_record(
                    unk_conn,
                    scoped_key=scoped_idem_key,
                    req_hash=req_hash,
                    operation_id=operation_id,
                    response_status=202,
                    response_obj=unknown_resp,
                )
                unk_conn.commit()
        except Exception:
            pass
        return unknown_resp

    # 4. Step E — Independent post-commit read-back verification
    verified_appt = _independent_post_commit_readback(operation_id, np)
    if verified_appt is None:
        unknown_resp = BookingOperationResponse(
            operation_id=operation_id,
            status=ActionStatus.UNKNOWN.value,
            verified_post_commit=False,
            recovery_pending=True,
            recovery_status="scheduled",
            message="Independent post-commit verification did not confirm the appointment. Recovery pending.",
        )
        with get_db_connection() as unk_conn:
            with unk_conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        last_error = 'post_commit_readback_mismatch',
                        last_failure_code = 'post_commit_readback_mismatch',
                        recovery_eligible = true,
                        recovery_status = 'scheduled',
                        next_recovery_at = now() + interval '10 seconds'
                    WHERE id = %s
                    """,
                    (ActionStatus.UNKNOWN.value, str(action["id"])),
                )
            _save_idempotency_record(
                unk_conn,
                scoped_key=scoped_idem_key,
                req_hash=req_hash,
                operation_id=operation_id,
                response_status=202,
                response_obj=unknown_resp,
            )
            unk_conn.commit()
        return unknown_resp

    verified_resp = _build_verified_response(
        operation_id=operation_id,
        appt_row=verified_appt,
        normalized_payload=np,
        reconciled=False,
    )
    with get_db_connection() as fin_conn:
        with fin_conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verified_actions
                SET status = %s,
                    resulting_appointment_id = %s,
                    post_commit_verified_at = now(),
                    recovery_eligible = false,
                    recovery_status = CASE WHEN recovery_attempts > 0 THEN 'recovered' ELSE 'none' END,
                    recovery_completed_at = now(),
                    locked_by_worker = NULL,
                    locked_until = NULL,
                    worker_claim_token = NULL
                WHERE id = %s
                """,
                (ActionStatus.VERIFIED.value, str(verified_appt["id"]), str(action["id"])),
            )
            _finalize_followup_link_and_suppress_reminders_in_tx(
                cur,
                followup_id=action.get("followup_id") or np.get("followup_id"),
                appointment_id=verified_appt["id"],
                operation_id=operation_id,
            )
        _save_idempotency_record(
            fin_conn,
            scoped_key=scoped_idem_key,
            req_hash=req_hash,
            operation_id=operation_id,
            response_status=200,
            response_obj=verified_resp,
        )
        append_ledger_event(
            fin_conn,
            session_id=session["id"],
            event_type="booking_verified",
            redacted_summary=f"Appointment {verified_appt['id']} independently verified post-commit.",
        )
        record_audit_event(
            fin_conn,
            actor_type="system",
            actor_id="verified_action_engine",
            entity_type="appointment",
            entity_id=str(verified_appt["id"]),
            action="appointment_verified_post_commit",
            metadata={"operation_id": str(operation_id)},
        )
        fin_conn.commit()

    # Phase 9.5: Best-effort post-commit transactional email enqueueing (never rolls back verified booking)
    try:
        from app.core import database as _db_mod
        if _db_mod._pool is not None:
            from app.services.email_notification_service import (
                enqueue_patient_email_job,
                suppress_obsolete_followup_emails,
            )
            _pat_id = UUID(str(verified_appt["patient_id"]))
            _clinic_id = UUID(str(verified_appt["clinic_id"])) if verified_appt.get("clinic_id") else None
            _lang = str((session.get("collected_slots") or {}).get("preferred_language") or "en-IN")
            _use_rep = bool(session.get("patient_id") and str(session["patient_id"]) != str(_pat_id))
            _ref = f"APT-{str(verified_appt['id'])[:8].upper()}"
            _clinic_name = str(np.get("clinic_name") or "CareLoop Demo Clinic")
            _slot_ist = str(np.get("slot_label_ist") or "")
            enqueue_patient_email_job(
                idempotency_key=f"email:booking_confirmed:{operation_id}",
                clinic_id=_clinic_id,
                clinic_name=_clinic_name,
                patient_id=_pat_id,
                notification_type="booking_confirmed",
                reference=_ref,
                language_code=_lang,
                related_operation_id=operation_id,
                related_appointment_id=verified_appt["id"],
                slot_ist=_slot_ist,
                use_family_representative=_use_rep,
            )
            _slot_start = verified_appt.get("slot_start")
            if isinstance(_slot_start, str):
                try:
                    _slot_start = datetime.fromisoformat(_slot_start)
                except ValueError:
                    _slot_start = None
            if isinstance(_slot_start, datetime):
                _rem_at = _slot_start - timedelta(hours=2)
                if _rem_at > datetime.now(timezone.utc):
                    enqueue_patient_email_job(
                        idempotency_key=f"email:appointment_reminder:{verified_appt['id']}:v1",
                        clinic_id=_clinic_id,
                        clinic_name=_clinic_name,
                        patient_id=_pat_id,
                        notification_type="appointment_reminder",
                        reference=_ref,
                        language_code=_lang,
                        related_operation_id=operation_id,
                        related_appointment_id=verified_appt["id"],
                        slot_ist=_slot_ist,
                        scheduled_for=_rem_at,
                        use_family_representative=_use_rep,
                    )
            _fup_id = action.get("followup_id") or np.get("followup_id")
            if _fup_id:
                suppress_obsolete_followup_emails(UUID(str(_fup_id)), "followup_rebooked")
    except Exception:
        pass

    return verified_resp
