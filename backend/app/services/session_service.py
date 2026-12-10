"""Secure patient session creation, status, and authorized recovery services."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.core.database import get_db_connection
from app.core.security import generate_session_token, hash_token
from app.schemas.bookings import AvailableSlotItem, BookingOperationResponse
from app.schemas.sessions import (
    ClinicalSafetyStatusSummary,
    LedgerEventSummary,
    SessionCreateResponse,
    SessionRecoverResponse,
    SessionStatusResponse,
)
from app.services.availability_service import format_ist_range, list_available_slots
from app.services.clinical_safety import EMERGENCY_112_GUIDANCE, is_session_clinically_locked
from app.services.handoff_service import derive_ticket_delivery_state
from app.services.recovery_ledger import (
    append_ledger_event,
    record_audit_event,
    sanitize_pending_action,
)

SESSION_TTL_HOURS = 4


def create_patient_session(channel: str = "voice") -> SessionCreateResponse:
    """Create a cryptographically protected patient session and return its one-time token."""
    plain_token = generate_session_token()
    token_hash = hash_token(plain_token)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversation_sessions (
                    session_token_hash, consent_status, fsm_state, expires_at
                )
                VALUES (%s, 'pending', 'GREETING', %s)
                RETURNING id, fsm_state, consent_status, expires_at
                """,
                (token_hash, expires_at),
            )
            row = cur.fetchone()

        append_ledger_event(
            conn,
            session_id=row["id"],
            event_type="session_started",
            input_channel=channel,
            redacted_summary=f"Session initialized via {channel} channel; consent pending.",
        )
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(row["id"]),
            entity_type="conversation_session",
            entity_id=str(row["id"]),
            action="session_created",
            metadata={"channel": channel},
        )
        conn.commit()

    return SessionCreateResponse(
        session_id=row["id"],
        session_token=plain_token,
        fsm_state=row["fsm_state"],
        consent_status=row["consent_status"],
        expires_at=row["expires_at"],
    )


def _build_latest_recovery_operation(
    cur: Any,
    session_id: Any,
) -> Optional[BookingOperationResponse]:
    """Load latest non-trivial booking operation so refreshed/recovered sessions see truthful worker status."""
    cur.execute(
        """
        SELECT va.operation_id, va.status, va.resulting_appointment_id, va.normalized_payload,
               va.rejection_reason, va.last_error, va.recovery_status, va.recovery_attempts,
               va.next_recovery_at, va.requires_staff_escalation, va.handoff_ticket_id,
               va.escalation_reason,
               a.id AS appt_id, a.schedule_slot_id AS appt_slot_id, a.slot_start AS appt_start,
               a.slot_end AS appt_end, a.status AS appt_status,
               p.full_name AS provider_name, c.name AS clinic_name
        FROM verified_actions va
        LEFT JOIN appointments a ON a.operation_id = va.operation_id
        LEFT JOIN providers p ON p.id = a.provider_id
        LEFT JOIN clinics c ON c.id = a.clinic_id
        WHERE va.session_id = %s
          AND va.action_type = 'book_appointment'
          AND va.status NOT IN ('proposed', 'awaiting_confirmation', 'rejected')
        ORDER BY va.created_at DESC
        LIMIT 1
        """,
        (str(session_id),),
    )
    row = cur.fetchone()
    if row is None:
        return None

    np = row.get("normalized_payload") or {}
    op_status = row["status"]
    rec_status = row.get("recovery_status")
    req_esc = bool(row.get("requires_staff_escalation"))
    verified_ok = bool(
        op_status == "verified" and row.get("appt_id") is not None and row.get("appt_status") == "confirmed"
    )
    rec_pending = bool(
        not verified_ok
        and not req_esc
        and op_status in {"intent_persisted", "executing", "committed_unverified", "unknown"}
    )

    slot_start_utc = row["appt_start"].astimezone(timezone.utc) if row.get("appt_start") else None
    slot_end_utc = row["appt_end"].astimezone(timezone.utc) if row.get("appt_end") else None
    slot_start_ist = None
    label_ist = None
    if slot_start_utc and slot_end_utc:
        slot_start_ist, _, label_ist = format_ist_range(slot_start_utc, slot_end_utc)

    provider_name = row.get("provider_name") or np.get("provider_name")
    clinic_name = row.get("clinic_name") or np.get("clinic_name")

    if verified_ok:
        msg = (
            f"Appointment confirmed and verified (Reference {row['appt_id']}): "
            f"{provider_name} at {clinic_name} on {label_ist}."
        )
    elif req_esc or rec_status == "escalated":
        msg = (
            f"Human assistance required ({row.get('escalation_reason') or 'unresolved recovery'}). "
            f"Handoff ticket: {row.get('handoff_ticket_id') or 'pending'}."
        )
    elif rec_status == "in_progress":
        msg = "Autonomous recovery in progress for your appointment request."
    elif rec_status == "scheduled":
        msg = "Recovery scheduled: outcome will be verified automatically without creating duplicates."
    elif op_status in {"committed_unverified", "intent_persisted", "executing"}:
        msg = "Verification pending: checking database appointment confirmation."
    else:
        msg = f"Booking operation status: {row.get('rejection_reason') or row.get('last_error') or op_status}."

    return BookingOperationResponse(
        operation_id=row["operation_id"],
        status=op_status,
        verified_post_commit=verified_ok,
        appointment_id=row.get("appt_id"),
        schedule_slot_id=row.get("appt_slot_id") or np.get("schedule_slot_id"),
        slot_start_utc=slot_start_utc,
        slot_start_ist=slot_start_ist,
        provider_name=provider_name,
        clinic_name=clinic_name,
        recovery_pending=rec_pending,
        recovery_status=rec_status,
        recovery_attempts=int(row.get("recovery_attempts") or 0),
        next_recovery_at=row.get("next_recovery_at"),
        requires_staff_escalation=req_esc,
        handoff_ticket_id=row.get("handoff_ticket_id"),
        escalation_reason=row.get("escalation_reason"),
        message=msg,
    )


def _load_session_telemetry(
    session: Dict[str, Any],
) -> tuple[Optional[ClinicalSafetyStatusSummary], Optional[BookingOperationResponse]]:
    """Load persisted clinical safety, handoff status, and latest recovery operation in one DB checkout."""
    locked = is_session_clinically_locked(session)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, emergency_guidance_code
                FROM clinical_escalations
                WHERE session_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (str(session["id"]),),
            )
            esc = cur.fetchone()
            cur.execute(
                """
                SELECT id, status, assigned_staff_id, acknowledged_at, resolved_at, context_snapshot
                FROM handoff_tickets
                WHERE session_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (str(session["id"]),),
            )
            ticket = cur.fetchone()
            latest_op = _build_latest_recovery_operation(cur, session["id"])

    clinical: Optional[ClinicalSafetyStatusSummary] = None
    if locked or esc is not None or ticket is not None:
        delivery_state = derive_ticket_delivery_state(ticket).value if ticket is not None else None
        queue_val = (ticket.get("context_snapshot") or {}).get("destination_queue") if ticket is not None else None
        clinical = ClinicalSafetyStatusSummary(
            is_locked_clinical=locked,
            emergency_guidance_code=(esc["emergency_guidance_code"] if esc else ("112" if locked else None)),
            guidance_message=(EMERGENCY_112_GUIDANCE if locked else None),
            latest_escalation_id=esc["id"] if esc else None,
            active_handoff_ticket_id=ticket["id"] if ticket else None,
            handoff_delivery_state=delivery_state,
            handoff_ticket_status=ticket["status"] if ticket is not None else None,
            destination_queue=queue_val,
        )
    return clinical, latest_op


def build_session_status(session: Dict[str, Any]) -> SessionStatusResponse:
    """Map an authenticated DB session record to a safe response model."""
    locked = is_session_clinically_locked(session)
    clinical, latest_op = _load_session_telemetry(session)
    return SessionStatusResponse(
        session_id=session["id"],
        patient_id=session.get("patient_id"),
        consent_status=session["consent_status"],
        consent_granted_at=session.get("consent_granted_at"),
        fsm_state=session["fsm_state"],
        collected_slots=session.get("collected_slots") or {},
        pending_action=sanitize_pending_action(session.get("pending_action")),
        failure_count=session.get("failure_count", 0),
        is_locked_clinical=locked,
        last_checkpoint_seq=session.get("last_checkpoint_seq", 0),
        expires_at=session["expires_at"],
        clinical_safety=clinical,
        latest_recovery_operation=latest_op,
    )


def recover_authorized_session(session: Dict[str, Any]) -> SessionRecoverResponse:
    """Load recent minimal recovery ledger events for an already-authenticated session."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT seq, event_type, input_channel, redacted_summary, error_code, created_at
                FROM recovery_ledger_events
                WHERE session_id = %s
                ORDER BY seq DESC
                LIMIT 20
                """,
                (str(session["id"]),),
            )
            rows = cur.fetchall()

    events = [LedgerEventSummary(**dict(r)) for r in reversed(rows)]
    status_obj = build_session_status(session)

    slots: list[AvailableSlotItem] = []
    collected = status_obj.collected_slots or {}
    if (
        status_obj.patient_id is not None
        and not status_obj.is_locked_clinical
        and status_obj.fsm_state == "SLOT_SELECTION"
        and isinstance(collected.get("specialty"), str)
        and collected.get("specialty")
    ):
        try:
            date_filter = (
                date.fromisoformat(str(collected["preferred_date_ist"]))
                if collected.get("preferred_date_ist")
                else None
            )
        except ValueError:
            date_filter = None
        try:
            avail = list_available_slots(specialty=str(collected["specialty"]), date_ist=date_filter, limit=10)
            slots = avail.slots
            if date_filter is not None and not slots:
                slots = list_available_slots(specialty=str(collected["specialty"]), date_ist=None, limit=10).slots
        except Exception:
            slots = []

    return SessionRecoverResponse(
        session=status_obj,
        recent_events=events,
        available_slots=slots,
    )
