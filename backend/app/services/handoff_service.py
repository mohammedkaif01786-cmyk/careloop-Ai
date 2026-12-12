"""Minimal concurrency-safe human handoff service using handoff_tickets."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID

import psycopg

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.schemas.safety import DestinationQueue, HandoffTicketResult, TicketDeliveryState
from app.services.recovery_ledger import append_ledger_event, record_audit_event

SLA_MINUTES_BY_PRIORITY = {
    "stat": 2,
    "urgent": 15,
    "normal": 60,
}

PRIORITY_RANK = {"normal": 1, "urgent": 2, "stat": 3}


def compute_sla_deadlines(priority: str, created_at: datetime) -> tuple[datetime, datetime]:
    """Compute canonical UTC (ack_sla_due_at, resolution_sla_due_at) anchored to ticket creation."""
    s = get_settings()
    ack_map = {
        "stat": s.ack_sla_stat_minutes,
        "urgent": s.ack_sla_urgent_minutes,
        "normal": s.ack_sla_normal_minutes,
    }
    res_map = {
        "stat": s.res_sla_stat_minutes,
        "urgent": s.res_sla_urgent_minutes,
        "normal": s.res_sla_normal_minutes,
    }
    ack_mins = ack_map.get(priority, s.ack_sla_normal_minutes)
    res_mins = res_map.get(priority, s.res_sla_normal_minutes)
    return (
        created_at + timedelta(minutes=ack_mins),
        created_at + timedelta(minutes=res_mins),
    )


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
    clinic_id: Optional[UUID] = None,
) -> HandoffTicketResult:
    """Create or reuse an active handoff ticket inside an existing locked session transaction.

    Caller MUST hold `SELECT ... FROM conversation_sessions WHERE id = %s FOR UPDATE`
    on `conn` to prevent concurrent duplicate active handoff tickets.
    """
    now_utc = datetime.now(timezone.utc)
    ack_sla_due_at, res_sla_due_at = compute_sla_deadlines(priority, now_utc)
    sla_due_at = res_sla_due_at
    resolved_clinic_id = clinic_id or (
        UUID(str(redacted_context["clinic_id"])) if redacted_context.get("clinic_id") else None
    )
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

        if resolved_clinic_id is None and operation_id is not None:
            cur.execute(
                "SELECT normalized_payload->>'clinic_id' AS cid FROM verified_actions WHERE operation_id = %s",
                (str(operation_id),),
            )
            va_cid_row = cur.fetchone()
            if va_cid_row and va_cid_row.get("cid"):
                resolved_clinic_id = UUID(str(va_cid_row["cid"]))

        cur.execute(
            """
            INSERT INTO handoff_tickets (
                session_id, patient_id, escalation_id, operation_id, clinic_id, reason_code,
                priority, status, summary, context_snapshot, sla_due_at,
                ack_sla_due_at, resolution_sla_due_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', %s, %s::jsonb, %s, %s, %s)
            RETURNING id, session_id, reason_code, priority, status, sla_due_at,
                      assigned_staff_id, acknowledged_at, resolved_at
            """,
            (
                str(session_id),
                str(patient_id) if patient_id else None,
                str(escalation_id) if escalation_id else None,
                str(operation_id) if operation_id else None,
                str(resolved_clinic_id) if resolved_clinic_id else None,
                reason_code,
                priority,
                summary,
                json.dumps(snapshot, default=str),
                sla_due_at,
                ack_sla_due_at,
                res_sla_due_at,
            ),
        )
        created = cur.fetchone()
        cur.execute(
            """
            INSERT INTO handoff_ownership_history (
                ticket_id, previous_owner_id, new_owner_id, previous_status, new_status,
                actor_type, actor_id, action, reason
            )
            VALUES (%s, NULL, NULL, NULL, 'open', 'system', 'handoff_service', 'ticket_created', %s)
            """,
            (str(created["id"]), reason_code),
        )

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
        new_state="open",
        reason=reason_code,
        operation_id=operation_id,
        ticket_id=created["id"],
        clinic_id=resolved_clinic_id,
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

    # Phase 9.5: Best-effort staff handoff email alert for clinic staff (outside commit tx)
    if ticket_res.persisted and not ticket_res.reused_existing and ticket_res.ticket_id is not None:
        try:
            from app.core import database as _db_mod
            if _db_mod._pool is not None:
                from app.services.email_notification_service import enqueue_clinic_staff_alert_emails
                _cid = (
                    UUID(str(redacted_context["clinic_id"]))
                    if redacted_context.get("clinic_id")
                    else None
                )
                _cname = "CareLoop Demo Clinic"
                if _cid is not None:
                    with get_db_connection() as _c:
                        with _c.cursor() as _cur:
                            _cur.execute("SELECT name FROM clinics WHERE id = %s", (str(_cid),))
                            _crow = _cur.fetchone()
                            if _crow and _crow.get("name"):
                                _cname = _crow["name"]
                enqueue_clinic_staff_alert_emails(
                    idempotency_prefix=f"email:staff_handoff:{ticket_res.ticket_id}",
                    clinic_id=_cid,
                    clinic_name=_cname,
                    notification_type="staff_urgent_handoff",
                    reference=f"HO-{str(ticket_res.ticket_id)[:8].upper()}",
                    queue_label=destination_queue.value,
                    related_operation_id=operation_id,
                )
        except Exception:
            pass

    return ticket_res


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
