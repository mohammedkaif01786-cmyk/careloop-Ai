"""Verified Action Engine core primitives: states, validation, and policy enforcement."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, Dict, Optional
from uuid import UUID, uuid4

import psycopg
from fastapi import HTTPException, status

from app.core.security import generate_confirmation_token, hash_token
from app.services.availability_service import format_ist_range, is_within_clinic_hours
from app.services.clinical_safety import is_session_clinically_locked
from app.services.recovery_ledger import append_ledger_event, record_audit_event

CONFIRMATION_TTL_MINUTES = 15


class ActionStatus(StrEnum):
    """Lifecycle states matching verified_actions.status SQL CHECK constraint."""

    PROPOSED = "proposed"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    INTENT_PERSISTED = "intent_persisted"
    EXECUTING = "executing"
    COMMITTED_UNVERIFIED = "committed_unverified"
    VERIFIED = "verified"
    UNKNOWN = "unknown"
    REJECTED = "rejected"
    FAILED = "failed"


def record_rejected_proposal(
    conn: psycopg.Connection,
    *,
    session_id: UUID | str,
    action_type: str,
    proposed_payload: Dict[str, Any],
    rejection_reason: str,
) -> None:
    """Persist an audited rejection entry in verified_actions."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO verified_actions (
                operation_id, session_id, action_type, proposed_payload, status, rejection_reason
            )
            VALUES (%s, %s, %s, %s::jsonb, %s, %s)
            """,
            (
                str(uuid4()),
                str(session_id),
                action_type,
                json.dumps(proposed_payload, default=str),
                ActionStatus.REJECTED.value,
                rejection_reason,
            ),
        )
    record_audit_event(
        conn,
        actor_type="system",
        actor_id="verified_action_engine",
        entity_type="conversation_session",
        entity_id=str(session_id),
        action="action_proposal_rejected",
        metadata={"action_type": action_type, "reason": rejection_reason},
    )


def validate_and_stage_booking_proposal(
    conn: psycopg.Connection,
    *,
    session: Dict[str, Any],
    schedule_slot_id: UUID,
    reason: str,
    followup_id: Optional[UUID] = None,
) -> Dict[str, Any]:
    """Step A & Step B: Validate booking preconditions and stage awaiting_confirmation action."""
    clean_reason = " ".join(reason.strip().split())
    if len(clean_reason) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_reason", "message": "Appointment reason must be at least 3 characters."},
        )

    proposed_payload = {
        "session_id": str(session["id"]),
        "schedule_slot_id": str(schedule_slot_id),
        "reason": clean_reason,
    }

    if is_session_clinically_locked(session):
        record_rejected_proposal(
            conn,
            session_id=session["id"],
            action_type="book_appointment",
            proposed_payload=proposed_payload,
            rejection_reason="clinical_lock_active",
        )
        conn.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )

    # Lock session row consistently before checking consent, registration, and staging proposal
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT fsm_state, is_locked_clinical, consent_status, patient_id, active_context_id
            FROM conversation_sessions
            WHERE id = %s
            FOR UPDATE
            """,
            (str(session["id"]),),
        )
        fresh_sess = cur.fetchone()
        if fresh_sess is None or is_session_clinically_locked(fresh_sess):
            record_rejected_proposal(
                conn,
                session_id=session["id"],
                action_type="book_appointment",
                proposed_payload=proposed_payload,
                rejection_reason="clinical_lock_active",
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
            )
        if fresh_sess["consent_status"] != "granted":
            record_rejected_proposal(
                conn,
                session_id=session["id"],
                action_type="book_appointment",
                proposed_payload=proposed_payload,
                rejection_reason="consent_required",
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "consent_required", "message": "Active patient consent is required before booking."},
            )
        patient_id = fresh_sess.get("patient_id")
        active_context_id = fresh_sess.get("active_context_id")
        if not patient_id:
            record_rejected_proposal(
                conn,
                session_id=session["id"],
                action_type="book_appointment",
                proposed_payload=proposed_payload,
                rejection_reason="registration_required",
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "registration_required", "message": "Patient registration is required before booking."},
            )
        if active_context_id:
            cur.execute(
                "SELECT authorization_status FROM session_patient_contexts WHERE id = %s",
                (str(active_context_id),),
            )
            ctx_row = cur.fetchone()
            if ctx_row and ctx_row["authorization_status"] in {"revoked", "declined"}:
                record_rejected_proposal(
                    conn,
                    session_id=session["id"],
                    action_type="book_appointment",
                    proposed_payload=proposed_payload,
                    rejection_reason="patient_context_unauthorized",
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "patient_context_unauthorized", "message": "Patient authorization is inactive or declined."},
                )
        if followup_id is not None:
            cur.execute(
                """
                SELECT id, patient_id, status
                FROM patient_followups
                WHERE id = %s AND patient_id = %s
                """,
                (str(followup_id), str(patient_id)),
            )
            fu_row = cur.fetchone()
            if fu_row is None or fu_row["status"] in {"appointment_booked", "completed", "withdrawn", "cancelled"}:
                record_rejected_proposal(
                    conn,
                    session_id=session["id"],
                    action_type="book_appointment",
                    proposed_payload=proposed_payload,
                    rejection_reason="followup_ineligible",
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "followup_ineligible", "message": "Follow-up is not eligible for booking."},
                )

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, consent_given, is_synthetic
            FROM patients
            WHERE id = %s
            """,
            (str(patient_id),),
        )
        patient = cur.fetchone()
        if patient is None or not patient["consent_given"] or not patient["is_synthetic"]:
            record_rejected_proposal(
                conn,
                session_id=session["id"],
                action_type="book_appointment",
                proposed_payload=proposed_payload,
                rejection_reason="patient_consent_or_synthetic_invalid",
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "unauthorized_patient", "message": "Consented synthetic patient record required."},
            )

        cur.execute(
            """
            SELECT ps.id AS schedule_slot_id,
                   ps.slot_start,
                   ps.slot_end,
                   ps.is_blocked,
                   p.id AS provider_id,
                   p.full_name AS provider_name,
                   p.specialty,
                   p.is_active AS provider_active,
                   c.id AS clinic_id,
                   c.name AS clinic_name,
                   c.timezone AS clinic_timezone,
                   c.hours_json,
                   a.id AS existing_appointment_id
            FROM provider_schedules ps
            JOIN providers p ON p.id = ps.provider_id
            JOIN clinics c ON c.id = p.clinic_id
            LEFT JOIN appointments a
                   ON a.schedule_slot_id = ps.id
                  AND a.status IN ('confirmed', 'checked_in')
            WHERE ps.id = %s
            """,
            (str(schedule_slot_id),),
        )
        slot = cur.fetchone()

    def _reject(code: str, message: str, http_status: int) -> None:
        record_rejected_proposal(
            conn,
            session_id=session["id"],
            action_type="book_appointment",
            proposed_payload=proposed_payload,
            rejection_reason=code,
        )
        conn.commit()
        raise HTTPException(status_code=http_status, detail={"error": code, "message": message})

    if slot is None:
        _reject("invalid_schedule_slot", "Authoritative schedule_slot_id was not found.", status.HTTP_404_NOT_FOUND)
    if not slot["provider_active"]:
        _reject("provider_inactive", "Selected provider is not currently active.", status.HTTP_409_CONFLICT)
    if slot["is_blocked"]:
        _reject("slot_blocked", "Selected schedule slot is blocked.", status.HTTP_409_CONFLICT)
    if slot["existing_appointment_id"] is not None:
        _reject("slot_already_booked", "Selected schedule slot is already booked.", status.HTTP_409_CONFLICT)
    if slot["slot_start"] <= datetime.now(timezone.utc):
        _reject("slot_in_past", "Cannot book an appointment slot in the past.", status.HTTP_422_UNPROCESSABLE_CONTENT)
    if not is_within_clinic_hours(
        slot["slot_start"], slot["slot_end"], slot["clinic_timezone"], slot["hours_json"]
    ):
        _reject(
            "outside_clinic_hours",
            "Selected slot falls outside clinic operating hours.",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    slot_start_utc = slot["slot_start"].astimezone(timezone.utc)
    slot_end_utc = slot["slot_end"].astimezone(timezone.utc)
    slot_start_ist, slot_end_ist, label_ist = format_ist_range(slot_start_utc, slot_end_utc)

    operation_id = uuid4()
    conf_token = generate_confirmation_token()
    conf_hash = hash_token(conf_token)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

    normalized_payload = {
        "patient_id": str(patient_id),
        "patient_context_id": str(active_context_id) if active_context_id else None,
        "followup_id": str(followup_id) if followup_id else None,
        "provider_id": str(slot["provider_id"]),
        "provider_name": slot["provider_name"],
        "clinic_id": str(slot["clinic_id"]),
        "clinic_name": slot["clinic_name"],
        "schedule_slot_id": str(slot["schedule_slot_id"]),
        "specialty": slot["specialty"],
        "slot_start_utc": slot_start_utc.isoformat(),
        "slot_end_utc": slot_end_utc.isoformat(),
        "slot_start_ist": slot_start_ist,
        "slot_end_ist": slot_end_ist,
        "reason": clean_reason,
        "expires_at": expires_at.isoformat(),
    }

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE verified_actions
            SET status = 'rejected', rejection_reason = 'superseded'
            WHERE session_id = %s
              AND action_type = 'book_appointment'
              AND status = 'awaiting_confirmation'
            """,
            (str(session["id"]),),
        )
        cur.execute(
            """
            INSERT INTO verified_actions (
                operation_id, session_id, action_type, proposed_payload,
                normalized_payload, status, confirmation_token_hash,
                patient_context_id, target_patient_id, followup_id
            )
            VALUES (%s, %s, 'book_appointment', %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s)
            """,
            (
                str(operation_id),
                str(session["id"]),
                json.dumps(proposed_payload),
                json.dumps(normalized_payload),
                ActionStatus.AWAITING_CONFIRMATION.value,
                conf_hash,
                str(active_context_id) if active_context_id else None,
                str(patient_id),
                str(followup_id) if followup_id else None,
            ),
        )
        pending_summary = {
            "operation_id": str(operation_id),
            "action_type": "book_appointment",
            "schedule_slot_id": str(slot["schedule_slot_id"]),
            "slot_start_ist": slot_start_ist,
            "provider_name": slot["provider_name"],
            "expires_at": expires_at.isoformat(),
        }
        cur.execute(
            """
            UPDATE conversation_sessions
            SET fsm_state = 'CONFIRMING_BOOKING',
                pending_action = %s::jsonb,
                updated_at = now()
            WHERE id = %s
            """,
            (json.dumps(pending_summary), str(session["id"])),
        )

    append_ledger_event(
        conn,
        session_id=session["id"],
        event_type="booking_proposed",
        input_channel="system",
        redacted_summary=f"Booking proposed for {slot['specialty']} ({label_ist}); awaiting confirmation.",
    )
    conn.commit()

    return {
        "operation_id": operation_id,
        "confirmation_token": conf_token,
        "expires_at": expires_at,
        "normalized_payload": normalized_payload,
        "label_ist": label_ist,
    }
