"""Minimal concurrency-safe human handoff service using handoff_tickets."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID

import psycopg

from app.core.database import get_db_connection
from app.schemas.safety import DestinationQueue, HandoffTicketResult, TicketDeliveryState
from app.services.recovery_ledger import append_ledger_event, record_audit_event

SLA_MINUTES_BY_PRIORITY = {
    "stat": 2,
    "urgent": 15,
    "normal": 60,
}

PRIORITY_RANK = {"normal": 1, "urgent": 2, "stat": 3}


def derive_ticket_delivery_state(ticket_row: Dict[str, Any]) -> TicketDeliveryState:
    """Derive explicit delivery & acknowledgement state solely from persisted DB evidence."""
    status = ticket_row.get("status")
    if status == "resolved" and ticket_row.get("resolved_at") is not None:
        return TicketDeliveryState.TICKET_RESOLVED
    if (
        status in {"acknowledged", "in_progress"}
        and ticket_row.get("assigned_staff_id") is not None
        and ticket_row.get("acknowledged_at") is not None
    ):
        return TicketDeliveryState.STAFF_ACKNOWLEDGED
    return TicketDeliveryState.TICKET_CREATED_ACK_PENDING


def create_or_reuse_handoff_in_tx(
    conn: psycopg.Connection,
    *,
    session_id: UUID,
    patient_id: Optional[UUID],
    escalation_id: Optional[UUID],
    reason_code: str,
    priority: str,
    destination_queue: DestinationQueue,
    summary: str,
    redacted_context: Dict[str, Any],
    operation_id: Optional[UUID] = None,
) -> HandoffTicketResult:
    """Create or reuse an active handoff ticket inside an existing locked session transaction.

    Caller MUST hold `SELECT ... FROM conversation_sessions WHERE id = %s FOR UPDATE`
    on `conn` to prevent concurrent duplicate active handoff tickets.
    """
    sla_due_at = datetime.now(timezone.utc) + timedelta(minutes=SLA_MINUTES_BY_PRIORITY[priority])
    snapshot = {
        "destination_queue": destination_queue.value,
        "queue_notice": "Demonstration queue label only; no live hospital staff monitoring claimed.",
        **redacted_context,
    }

    with conn.cursor() as cur:
        if operation_id is not None:
            cur.execute(
                """
                SELECT id, session_id, reason_code, priority, status, sla_due_at,
                       assigned_staff_id, acknowledged_at, resolved_at, context_snapshot
                FROM handoff_tickets
                WHERE (operation_id = %s OR (session_id = %s AND reason_code = %s))
                  AND status IN ('open', 'acknowledged', 'in_progress')
                ORDER BY created_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                (str(operation_id), str(session_id), reason_code),
            )
        else:
            cur.execute(
                """
                SELECT id, session_id, reason_code, priority, status, sla_due_at,
                       assigned_staff_id, acknowledged_at, resolved_at, context_snapshot
                FROM handoff_tickets
                WHERE session_id = %s
                  AND reason_code = %s
                  AND status IN ('open', 'acknowledged', 'in_progress')
                ORDER BY created_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                (str(session_id), reason_code),
            )
        existing = cur.fetchone()

        if existing is not None:
            # Upgrade priority/queue if a higher-urgency escalation arrives on the same unresolved ticket
            existing_prio = existing["priority"]
            if PRIORITY_RANK.get(priority, 0) > PRIORITY_RANK.get(existing_prio, 0):
                cur.execute(
                    """
                    UPDATE handoff_tickets
                    SET priority = %s,
                        escalation_id = coalesce(%s, escalation_id),
                        sla_due_at = LEAST(sla_due_at, %s),
                        summary = %s,
                        context_snapshot = %s::jsonb
                    WHERE id = %s
                    RETURNING id, session_id, reason_code, priority, status, sla_due_at,
                              assigned_staff_id, acknowledged_at, resolved_at, context_snapshot
                    """,
                    (
                        priority,
                        str(escalation_id) if escalation_id else None,
                        sla_due_at,
                        summary,
                        json.dumps(snapshot, default=str),
                        str(existing["id"]),
                    ),
                )
                existing = cur.fetchone()

            delivery_state = derive_ticket_delivery_state(existing)
            queue_val = (existing.get("context_snapshot") or {}).get(
                "destination_queue", destination_queue.value
            )
            return HandoffTicketResult(
                delivery_state=delivery_state,
                persisted=True,
                reused_existing=True,
                ticket_id=existing["id"],
                session_id=existing["session_id"],
                reason_code=existing["reason_code"],
                priority=existing["priority"],
                destination_queue=DestinationQueue(queue_val),
                ticket_status=existing["status"],
                sla_due_at=existing["sla_due_at"],
                acknowledged_at=existing["acknowledged_at"],
                resolved_at=existing["resolved_at"],
                staff_acknowledged=(delivery_state == TicketDeliveryState.STAFF_ACKNOWLEDGED),
                status_message=_status_message_for_state(delivery_state, existing["id"], DestinationQueue(queue_val)),
            )

        cur.execute(
            """
            INSERT INTO handoff_tickets (
                session_id, patient_id, escalation_id, operation_id, reason_code,
                priority, status, summary, context_snapshot, sla_due_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, 'open', %s, %s::jsonb, %s)
            RETURNING id, session_id, reason_code, priority, status, sla_due_at,
                      assigned_staff_id, acknowledged_at, resolved_at
            """,
            (
                str(session_id),
                str(patient_id) if patient_id else None,
                str(escalation_id) if escalation_id else None,
                str(operation_id) if operation_id else None,
                reason_code,
                priority,
                summary,
                json.dumps(snapshot, default=str),
                sla_due_at,
            ),
        )
        created = cur.fetchone()

    record_audit_event(
        conn,
        actor_type="system",
        actor_id="handoff_service",
        entity_type="handoff_ticket",
        entity_id=str(created["id"]),
        action="handoff_ticket_created",
        metadata={
            "reason_code": reason_code,
            "priority": priority,
            "destination_queue": destination_queue.value,
        },
    )
    delivery_state = derive_ticket_delivery_state(created)
    return HandoffTicketResult(
        delivery_state=delivery_state,
        persisted=True,
        reused_existing=False,
        ticket_id=created["id"],
        session_id=created["session_id"],
        reason_code=created["reason_code"],
        priority=created["priority"],
        destination_queue=destination_queue,
        ticket_status=created["status"],
        sla_due_at=created["sla_due_at"],
        acknowledged_at=created["acknowledged_at"],
        resolved_at=created["resolved_at"],
        staff_acknowledged=False,
        status_message=_status_message_for_state(delivery_state, created["id"], destination_queue),
    )


def create_handoff_ticket(
    *,
    session_id: UUID,
    reason_code: str,
    priority: str,
    destination_queue: DestinationQueue,
    summary: str,
    redacted_context: Dict[str, Any],
    operation_id: Optional[UUID] = None,
    set_session_handoff_state: bool = True,
) -> HandoffTicketResult:
    """Safely create or reuse a handoff ticket in PostgreSQL, handling DB outages honestly."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, patient_id, fsm_state, is_locked_clinical
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session_id),),
                )
                sess = cur.fetchone()
                if sess is None:
                    return HandoffTicketResult(
                        delivery_state=TicketDeliveryState.TICKET_PERSISTENCE_FAILED,
                        persisted=False,
                        session_id=session_id,
                        error_detail="session_not_found",
                        status_message="Unable to persist handoff ticket because the session record was not found.",
                    )

                ticket_res = create_or_reuse_handoff_in_tx(
                    conn,
                    session_id=session_id,
                    patient_id=sess["patient_id"],
                    escalation_id=None,
                    reason_code=reason_code,
                    priority=priority,
                    destination_queue=destination_queue,
                    summary=summary,
                    redacted_context=redacted_context,
                    operation_id=operation_id,
                )

                # Never overwrite an existing ESCALATED clinical lock with HANDOFF
                if (
                    set_session_handoff_state
                    and not sess["is_locked_clinical"]
                    and sess["fsm_state"] != "ESCALATED"
                ):
                    cur.execute(
                        """
                        UPDATE conversation_sessions
                        SET fsm_state = 'HANDOFF', updated_at = now()
                        WHERE id = %s
                        """,
                        (str(session_id),),
                    )

            append_ledger_event(
                conn,
                session_id=session_id,
                event_type="handoff_triggered",
                input_channel="system",
                redacted_summary=(
                    f"Handoff ticket {ticket_res.ticket_id} ({reason_code}, queue={destination_queue.value})."
                ),
            )
            conn.commit()
            return ticket_res
    except Exception as exc:
        return HandoffTicketResult(
            delivery_state=TicketDeliveryState.TICKET_PERSISTENCE_FAILED,
            persisted=False,
            session_id=session_id,
            reason_code=reason_code,
            priority=priority,  # type: ignore[arg-type]
            destination_queue=destination_queue,
            error_detail=type(exc).__name__,
            status_message=(
                "Could not save a handoff ticket due to a database error. "
                "Do not assume staff have been notified."
            ),
        )


def _status_message_for_state(
    state: TicketDeliveryState,
    ticket_id: UUID,
    queue: DestinationQueue,
) -> str:
    if state == TicketDeliveryState.TICKET_RESOLVED:
        return f"Handoff ticket {ticket_id} ({queue.value}) has been resolved."
    if state == TicketDeliveryState.STAFF_ACKNOWLEDGED:
        return f"Handoff ticket {ticket_id} ({queue.value}) has been acknowledged by staff."
    return (
        f"Handoff ticket {ticket_id} was created for demonstration queue '{queue.value}'. "
        "Staff acknowledgement is pending."
    )
