"""Accountable Staff Handoff state machine, deterministic prioritization, and concurrency control."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.staff_auth import (
    StaffPrincipal,
    enforce_clinic_scope,
    enforce_queue_scope,
)
from app.schemas.staff import (
    HandoffOwnershipHistoryEntry,
    RecoveryAttemptEvent,
    StaffHandoffDetailResponse,
    StaffHandoffListResponse,
    StaffHandoffTicketItem,
    StaffRecoveryOperationSummary,
)
from app.services.handoff_service import PRIORITY_RANK
from app.services.recovery_ledger import append_ledger_event, record_audit_event
from app.services.sla_service import compute_sla_flags


def _score_and_highlight_ticket(row: Dict[str, Any], now_utc: datetime) -> tuple[int, List[str]]:
    """Deterministic, non-clinical administrative prioritization and explanation tags."""
    reasons: List[str] = []
    score = 0

    if row.get("is_locked_clinical"):
        score += 200
        reasons.append("Clinical lock active")

    prio = str(row.get("priority") or "normal")
    prio_pts = {"stat": 100, "urgent": 50, "normal": 10}.get(prio, 10)
    score += prio_pts
    reasons.append(f"Priority: {prio}")

    ack_over, res_over = compute_sla_flags(row, now_utc)
    if ack_over:
        score += 80
        reasons.append("Ack SLA overdue")
    if res_over:
        score += 60
        reasons.append("Resolution SLA overdue")

    rc = str(row.get("reason_code") or "")
    if rc in {"recovery_unresolved", "duplicate_conflict"}:
        score += 25
        reasons.append("Recovery requires review")

    if row.get("status") == "open":
        score += 15
        reasons.append("Unclaimed request")

    created_at = row.get("created_at")
    if isinstance(created_at, datetime):
        age_mins = max(0, int((now_utc - created_at).total_seconds() // 60))
        score += min(30, age_mins // 5)

    return score, reasons


def _row_to_ticket_item(row: Dict[str, Any], now_utc: Optional[datetime] = None) -> StaffHandoffTicketItem:
    now = now_utc or datetime.now(timezone.utc)
    ack_over, res_over = compute_sla_flags(row, now)
    score, reasons = _score_and_highlight_ticket(row, now)
    ctx = row.get("context_snapshot") or {}
    queue_name = str(ctx.get("destination_queue") or "Reception")
    return StaffHandoffTicketItem(
        ticket_id=row["id"],
        session_id=row["session_id"],
        patient_mrn=row.get("patient_mrn"),
        operation_id=row.get("operation_id"),
        escalation_id=row.get("escalation_id"),
        clinic_id=row.get("clinic_id"),
        reason_code=row["reason_code"],
        priority=row["priority"],
        status=row["status"],
        destination_queue=queue_name,
        clinical_escalation_active=bool(row.get("is_locked_clinical")),
        assigned_staff_id=row.get("assigned_staff_id"),
        assigned_staff_name=row.get("assigned_staff_name"),
        acknowledged_by_staff_id=row.get("acknowledged_by_staff_id"),
        resolved_by_staff_id=row.get("resolved_by_staff_id"),
        ack_sla_due_at=row.get("ack_sla_due_at"),
        resolution_sla_due_at=row.get("resolution_sla_due_at"),
        sla_due_at=row["sla_due_at"],
        ack_overdue=ack_over,
        resolution_overdue=res_over,
        sla_breached=bool(row.get("sla_breached")),
        overdue_escalation_level=int(row.get("overdue_escalation_level") or 0),
        escalated_overdue_at=row.get("escalated_overdue_at"),
        escalation_reason=row.get("escalation_reason"),
        acknowledged_at=row.get("acknowledged_at"),
        resolved_at=row.get("resolved_at"),
        resolution_notes=row.get("resolution_notes"),
        last_progress_note=row.get("last_progress_note"),
        summary=row["summary"],
        version=int(row.get("version") or 1),
        priority_score=score,
        highlight_reasons=reasons,
        created_at=row["created_at"],
        updated_at=row.get("updated_at") or row["created_at"],
    )


def _fetch_ticket_joined(cur: Any, ticket_id: UUID) -> Optional[Dict[str, Any]]:
    cur.execute(
        """
        SELECT ht.*,
               p.mrn AS patient_mrn,
               cs.is_locked_clinical,
               sp.full_name AS assigned_staff_name
        FROM handoff_tickets ht
        LEFT JOIN patients p ON p.id = ht.patient_id
        LEFT JOIN conversation_sessions cs ON cs.id = ht.session_id
        LEFT JOIN staff_profiles sp ON sp.user_id = ht.assigned_staff_id
        WHERE ht.id = %s
        """,
        (str(ticket_id),),
    )
    row = cur.fetchone()
    return dict(row) if row is not None else None


def _record_ownership_history(
    cur: Any,
    *,
    ticket_id: UUID,
    previous_owner_id: Optional[UUID],
    new_owner_id: Optional[UUID],
    previous_status: str,
    new_status: str,
    actor_id: UUID,
    action: str,
    reason: Optional[str] = None,
) -> None:
    cur.execute(
        """
        INSERT INTO handoff_ownership_history (
            ticket_id, previous_owner_id, new_owner_id,
            previous_status, new_status, actor_type, actor_id, action, reason
        )
        VALUES (%s, %s, %s, %s, %s, 'staff', %s, %s, %s)
        """,
        (
            str(ticket_id),
            str(previous_owner_id) if previous_owner_id else None,
            str(new_owner_id) if new_owner_id else None,
            previous_status,
            new_status,
            str(actor_id),
            action,
            reason,
        ),
    )


def list_staff_handoffs(
    *,
    staff: StaffPrincipal,
    status_filter: Optional[str] = None,
    priority_filter: Optional[str] = None,
    queue_filter: Optional[str] = None,
    assigned_to_me: bool = False,
    overdue_only: bool = False,
    search: Optional[str] = None,
    sort_by: str = "smart",
    limit: int = 25,
    offset: int = 0,
) -> StaffHandoffListResponse:
    """List authorized handoff tickets with deterministic smart prioritization and filters."""
    clauses = ["1=1"]
    params: List[Any] = []

    if staff.clinic_id is not None:
        clauses.append("ht.clinic_id = %s")
        params.append(str(staff.clinic_id))
    if staff.allowed_queues is not None and "view_all_queues" not in staff.permissions:
        clauses.append("(ht.context_snapshot->>'destination_queue') = ANY(%s)")
        params.append(list(staff.allowed_queues))
    if status_filter:
        clauses.append("ht.status = %s")
        params.append(status_filter)
    if priority_filter:
        clauses.append("ht.priority = %s")
        params.append(priority_filter)
    if queue_filter:
        clauses.append("(ht.context_snapshot->>'destination_queue') = %s")
        params.append(queue_filter)
    if assigned_to_me:
        clauses.append("ht.assigned_staff_id = %s")
        params.append(str(staff.user_id))
    if overdue_only:
        clauses.append(
            "ht.status IN ('open', 'acknowledged', 'in_progress') "
            "AND (ht.sla_breached = true OR ht.sla_due_at < now() OR coalesce(ht.ack_sla_due_at, ht.sla_due_at) < now())"
        )
    if search and search.strip():
        q = f"%{search.strip()}%"
        clauses.append("(ht.summary ILIKE %s OR coalesce(p.mrn, '') ILIKE %s OR ht.id::text ILIKE %s)")
        params.extend([q, q, q])

    where_sql = " AND ".join(clauses)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT ht.*,
                       p.mrn AS patient_mrn,
                       cs.is_locked_clinical,
                       sp.full_name AS assigned_staff_name
                FROM handoff_tickets ht
                LEFT JOIN patients p ON p.id = ht.patient_id
                LEFT JOIN conversation_sessions cs ON cs.id = ht.session_id
                LEFT JOIN staff_profiles sp ON sp.user_id = ht.assigned_staff_id
                WHERE {where_sql}
                ORDER BY ht.created_at DESC
                LIMIT 250
                """,
                params,
            )
            raw_rows = [dict(r) for r in cur.fetchall()]

    now_utc = datetime.now(timezone.utc)
    items = [_row_to_ticket_item(r, now_utc) for r in raw_rows]

    if sort_by == "sla_due_at":
        items.sort(key=lambda x: (x.sla_due_at, -x.priority_score))
    elif sort_by == "created_at":
        items.sort(key=lambda x: x.created_at, reverse=True)
    elif sort_by == "priority":
        items.sort(key=lambda x: (-PRIORITY_RANK.get(x.priority, 0), x.sla_due_at))
    else:
        items.sort(key=lambda x: (-x.priority_score, x.sla_due_at, x.created_at))

    total = len(items)
    sliced = items[offset : offset + limit]
    return StaffHandoffListResponse(total=total, limit=limit, offset=offset, items=sliced)


def get_staff_handoff_detail(
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
) -> StaffHandoffDetailResponse:
    """Return authorized handoff ticket + ownership history + related operation & audit events."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            row = _fetch_ticket_joined(cur, ticket_id)
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "handoff_not_found", "message": "Handoff ticket not found."},
                )
            ctx = row.get("context_snapshot") or {}
            enforce_clinic_scope(staff, row.get("clinic_id"))
            enforce_queue_scope(staff, ctx.get("destination_queue"))

            cur.execute(
                """
                SELECT id, ticket_id, previous_owner_id, new_owner_id,
                       previous_status, new_status, actor_type, actor_id, action, reason, created_at
                FROM handoff_ownership_history
                WHERE ticket_id = %s
                ORDER BY created_at ASC
                """,
                (str(ticket_id),),
            )
            hist_rows = [HandoffOwnershipHistoryEntry(**dict(r)) for r in cur.fetchall()]

            related_op: Optional[StaffRecoveryOperationSummary] = None
            if row.get("operation_id"):
                cur.execute(
                    """
                    SELECT operation_id, session_id,
                           (normalized_payload->>'clinic_id')::uuid AS clinic_id,
                           status AS action_status, recovery_status, recovery_eligible,
                           recovery_attempts, lease_epoch, locked_by_worker, locked_until,
                           next_recovery_at, last_recovery_attempt_at, recovery_completed_at,
                           last_failure_code, requires_staff_escalation, escalation_reason,
                           handoff_ticket_id, resulting_appointment_id, created_at
                    FROM verified_actions
                    WHERE operation_id = %s
                    """,
                    (str(row["operation_id"]),),
                )
                op_r = cur.fetchone()
                if op_r is not None:
                    related_op = StaffRecoveryOperationSummary(**dict(op_r))

            audit_events: List[RecoveryAttemptEvent] = []
            if "view_audit_history" in staff.permissions:
                cur.execute(
                    """
                    SELECT id AS event_id, actor_type, actor_id, action,
                           previous_state, new_state, reason, metadata, created_at
                    FROM audit_events
                    WHERE ticket_id = %s OR entity_id = %s
                    ORDER BY created_at DESC
                    LIMIT 50
                    """,
                    (str(ticket_id), str(ticket_id)),
                )
                audit_events = [RecoveryAttemptEvent(**dict(r)) for r in cur.fetchall()]

    return StaffHandoffDetailResponse(
        ticket=_row_to_ticket_item(row),
        ownership_history=hist_rows,
        related_operation=related_op,
        related_audit_events=audit_events,
    )


def _lock_and_authorize_ticket(
    cur: Any,
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
    expected_version: Optional[int],
) -> Dict[str, Any]:
    cur.execute("SELECT * FROM handoff_tickets WHERE id = %s FOR UPDATE", (str(ticket_id),))
    locked = cur.fetchone()
    if locked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "handoff_not_found", "message": "Handoff ticket not found."},
        )
    ctx = locked.get("context_snapshot") or {}
    enforce_clinic_scope(staff, locked.get("clinic_id"))
    enforce_queue_scope(staff, ctx.get("destination_queue"))
    if expected_version is not None and int(locked.get("version") or 1) != expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "stale_handoff_version",
                "message": "Ticket was modified concurrently; refresh before retrying.",
            },
        )
    return dict(locked)


def acknowledge_and_claim_handoff(
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
    expected_version: Optional[int] = None,
    note: Optional[str] = None,
) -> StaffHandoffTicketItem:
    """Atomically acknowledge and claim an open handoff ticket; idempotent for same owner."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            locked = _lock_and_authorize_ticket(
                cur, staff=staff, ticket_id=ticket_id, expected_version=expected_version
            )
            st = locked["status"]
            owner = locked.get("assigned_staff_id")
            if st == "resolved":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "ticket_already_resolved", "message": "Resolved tickets cannot be claimed."},
                )
            if st in {"acknowledged", "in_progress"}:
                if owner == staff.user_id:
                    joined = _fetch_ticket_joined(cur, ticket_id)
                    conn.rollback()
                    return _row_to_ticket_item(joined or locked)
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "already_claimed", "message": "Ticket is already claimed by another staff member."},
                )

            now_utc = datetime.now(timezone.utc)
            clean_note = note.strip() if note and note.strip() else locked.get("last_progress_note")
            cur.execute(
                """
                UPDATE handoff_tickets
                SET status = 'acknowledged',
                    assigned_staff_id = %s,
                    acknowledged_by_staff_id = coalesce(acknowledged_by_staff_id, %s),
                    acknowledged_at = coalesce(acknowledged_at, %s),
                    last_progress_note = %s,
                    last_updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = %s
                WHERE id = %s
                """,
                (
                    str(staff.user_id),
                    str(staff.user_id),
                    now_utc,
                    clean_note,
                    str(staff.user_id),
                    now_utc,
                    str(ticket_id),
                ),
            )
            _record_ownership_history(
                cur,
                ticket_id=ticket_id,
                previous_owner_id=owner,
                new_owner_id=staff.user_id,
                previous_status="open",
                new_status="acknowledged",
                actor_id=staff.user_id,
                action="claimed_and_acknowledged",
                reason=clean_note,
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff.user_id),
            entity_type="handoff_ticket",
            entity_id=str(ticket_id),
            action="handoff_acknowledged",
            previous_state="open",
            new_state="acknowledged",
            reason=clean_note,
            operation_id=locked.get("operation_id"),
            ticket_id=ticket_id,
            clinic_id=locked.get("clinic_id"),
        )
        append_ledger_event(
            conn,
            session_id=locked["session_id"],
            event_type="handoff_acknowledged",
            input_channel="system",
            redacted_summary=f"Staff member acknowledged handoff ticket {ticket_id}.",
        )
        conn.commit()

        with conn.cursor() as cur2:
            joined = _fetch_ticket_joined(cur2, ticket_id)
            return _row_to_ticket_item(joined or locked)


def update_handoff_progress(
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
    progress_note: str,
    expected_version: Optional[int] = None,
) -> StaffHandoffTicketItem:
    """Transition acknowledged -> in_progress (or update progress note) by owner or supervisor."""
    clean_note = progress_note.strip()
    if len(clean_note) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_progress_note", "message": "Progress note must be at least 3 characters."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            locked = _lock_and_authorize_ticket(
                cur, staff=staff, ticket_id=ticket_id, expected_version=expected_version
            )
            st = locked["status"]
            if st == "open":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "invalid_state_transition", "message": "Ticket must be acknowledged before beginning handling."},
                )
            if st == "resolved":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "ticket_already_resolved", "message": "Resolved tickets cannot return to in_progress."},
                )
            if locked.get("assigned_staff_id") != staff.user_id and "reassign_handoff" not in staff.permissions:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "not_ticket_owner", "message": "Only the assigned owner or a supervisor can update handling progress."},
                )

            now_utc = datetime.now(timezone.utc)
            cur.execute(
                """
                UPDATE handoff_tickets
                SET status = 'in_progress',
                    last_progress_note = %s,
                    last_updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = %s
                WHERE id = %s
                """,
                (clean_note, str(staff.user_id), now_utc, str(ticket_id)),
            )
            _record_ownership_history(
                cur,
                ticket_id=ticket_id,
                previous_owner_id=locked.get("assigned_staff_id"),
                new_owner_id=locked.get("assigned_staff_id"),
                previous_status=st,
                new_status="in_progress",
                actor_id=staff.user_id,
                action="handling_progress_updated",
                reason=clean_note,
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff.user_id),
            entity_type="handoff_ticket",
            entity_id=str(ticket_id),
            action="handoff_in_progress",
            previous_state=st,
            new_state="in_progress",
            reason=clean_note,
            operation_id=locked.get("operation_id"),
            ticket_id=ticket_id,
            clinic_id=locked.get("clinic_id"),
        )
        conn.commit()
        with conn.cursor() as cur2:
            joined = _fetch_ticket_joined(cur2, ticket_id)
            return _row_to_ticket_item(joined or locked)


def reassign_handoff(
    *,
    actor: StaffPrincipal,
    ticket_id: UUID,
    target_staff_id: UUID,
    reason: str,
    expected_version: Optional[int] = None,
) -> StaffHandoffTicketItem:
    """Supervisor-only reassignment preserving original acknowledgement & full ownership history."""
    clean_reason = reason.strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            locked = _lock_and_authorize_ticket(
                cur, staff=actor, ticket_id=ticket_id, expected_version=expected_version
            )
            st = locked["status"]
            if st == "resolved":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "ticket_already_resolved", "message": "Cannot reassign a resolved ticket."},
                )

            cur.execute(
                """
                SELECT user_id, is_active, clinic_id, role
                FROM staff_profiles
                WHERE user_id = %s
                """,
                (str(target_staff_id),),
            )
            target = cur.fetchone()
            if target is None or not target["is_active"]:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "target_staff_unavailable", "message": "Target staff account not found or inactive."},
                )
            enforce_clinic_scope(actor, target.get("clinic_id"))
            if locked.get("clinic_id") and target.get("clinic_id") and target["clinic_id"] != locked["clinic_id"]:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "cross_scope_reassignment", "message": "Target staff belongs to another clinic scope."},
                )

            prev_owner = locked.get("assigned_staff_id")
            if prev_owner == target_staff_id:
                joined = _fetch_ticket_joined(cur, ticket_id)
                conn.rollback()
                return _row_to_ticket_item(joined or locked)

            new_status = "acknowledged" if st == "open" else st
            now_utc = datetime.now(timezone.utc)
            cur.execute(
                """
                UPDATE handoff_tickets
                SET status = %s,
                    assigned_staff_id = %s,
                    acknowledged_by_staff_id = coalesce(acknowledged_by_staff_id, %s),
                    acknowledged_at = coalesce(acknowledged_at, %s),
                    last_updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = %s
                WHERE id = %s
                """,
                (
                    new_status,
                    str(target_staff_id),
                    str(actor.user_id),
                    now_utc,
                    str(actor.user_id),
                    now_utc,
                    str(ticket_id),
                ),
            )
            _record_ownership_history(
                cur,
                ticket_id=ticket_id,
                previous_owner_id=prev_owner,
                new_owner_id=target_staff_id,
                previous_status=st,
                new_status=new_status,
                actor_id=actor.user_id,
                action="reassigned",
                reason=clean_reason,
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(actor.user_id),
            entity_type="handoff_ticket",
            entity_id=str(ticket_id),
            action="handoff_reassigned",
            metadata={"previous_owner_id": str(prev_owner) if prev_owner else None, "new_owner_id": str(target_staff_id)},
            previous_state=st,
            new_state=new_status,
            reason=clean_reason,
            operation_id=locked.get("operation_id"),
            ticket_id=ticket_id,
            clinic_id=locked.get("clinic_id"),
        )
        conn.commit()
        with conn.cursor() as cur2:
            joined = _fetch_ticket_joined(cur2, ticket_id)
            return _row_to_ticket_item(joined or locked)


def resolve_handoff(
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
    resolution_notes: str,
    expected_version: Optional[int] = None,
) -> StaffHandoffTicketItem:
    """Resolve an acknowledged/in-progress handoff ticket without modifying bookings/verified_actions."""
    clean_notes = resolution_notes.strip()
    if len(clean_notes) < 5:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "resolution_reason_required", "message": "Meaningful resolution_notes (>= 5 chars) required."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            locked = _lock_and_authorize_ticket(
                cur, staff=staff, ticket_id=ticket_id, expected_version=expected_version
            )
            st = locked["status"]
            if st == "open":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "invalid_state_transition", "message": "Open handoff tickets must be acknowledged before resolving."},
                )
            if st == "resolved":
                if (
                    locked.get("resolved_by_staff_id") == staff.user_id
                    and (locked.get("resolution_notes") or "").strip() == clean_notes
                ):
                    joined = _fetch_ticket_joined(cur, ticket_id)
                    conn.rollback()
                    return _row_to_ticket_item(joined or locked)
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "ticket_already_resolved", "message": "Handoff ticket is already resolved."},
                )
            if locked.get("assigned_staff_id") != staff.user_id and "escalate_any_handoff" not in staff.permissions:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "not_ticket_owner", "message": "Only the assigned owner or a supervisor can resolve this request."},
                )

            now_utc = datetime.now(timezone.utc)
            cur.execute(
                """
                UPDATE handoff_tickets
                SET status = 'resolved',
                    resolved_by_staff_id = %s,
                    resolved_at = %s,
                    resolution_notes = %s,
                    last_updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = %s
                WHERE id = %s
                """,
                (str(staff.user_id), now_utc, clean_notes, str(staff.user_id), now_utc, str(ticket_id)),
            )
            _record_ownership_history(
                cur,
                ticket_id=ticket_id,
                previous_owner_id=locked.get("assigned_staff_id"),
                new_owner_id=locked.get("assigned_staff_id"),
                previous_status=st,
                new_status="resolved",
                actor_id=staff.user_id,
                action="resolved",
                reason=clean_notes,
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff.user_id),
            entity_type="handoff_ticket",
            entity_id=str(ticket_id),
            action="handoff_resolved",
            previous_state=st,
            new_state="resolved",
            reason=clean_notes,
            operation_id=locked.get("operation_id"),
            ticket_id=ticket_id,
            clinic_id=locked.get("clinic_id"),
        )
        append_ledger_event(
            conn,
            session_id=locked["session_id"],
            event_type="handoff_resolved",
            input_channel="system",
            redacted_summary=f"Staff resolved handoff ticket {ticket_id}.",
        )
        conn.commit()
        with conn.cursor() as cur2:
            joined = _fetch_ticket_joined(cur2, ticket_id)
            return _row_to_ticket_item(joined or locked)


def escalate_handoff_by_staff(
    *,
    staff: StaffPrincipal,
    ticket_id: UUID,
    reason: str,
    priority: str = "urgent",
    expected_version: Optional[int] = None,
) -> StaffHandoffTicketItem:
    """Authorized manual escalation (idempotent on identical priority + reason; preserves ownership)."""
    clean_reason = reason.strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            locked = _lock_and_authorize_ticket(
                cur, staff=staff, ticket_id=ticket_id, expected_version=expected_version
            )
            st = locked["status"]
            if st == "resolved":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "ticket_already_resolved", "message": "Resolved tickets cannot be escalated."},
                )
            if (
                "escalate_any_handoff" not in staff.permissions
                and locked.get("assigned_staff_id") not in {None, staff.user_id}
            ):
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "not_ticket_owner", "message": "Only assigned staff or supervisors can escalate this ticket."},
                )

            cur_prio = locked["priority"]
            next_prio = priority if PRIORITY_RANK.get(priority, 0) > PRIORITY_RANK.get(cur_prio, 0) else cur_prio
            if (
                locked.get("sla_breached")
                and next_prio == cur_prio
                and (locked.get("escalation_reason") or "").strip() == clean_reason
            ):
                joined = _fetch_ticket_joined(cur, ticket_id)
                conn.rollback()
                return _row_to_ticket_item(joined or locked)

            now_utc = datetime.now(timezone.utc)
            next_level = max(1, int(locked.get("overdue_escalation_level") or 0))
            cur.execute(
                """
                UPDATE handoff_tickets
                SET priority = %s,
                    sla_breached = true,
                    overdue_escalation_level = %s,
                    escalated_overdue_at = coalesce(escalated_overdue_at, %s),
                    escalation_reason = %s,
                    last_updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = %s
                WHERE id = %s
                """,
                (next_prio, next_level, now_utc, clean_reason, str(staff.user_id), now_utc, str(ticket_id)),
            )
            _record_ownership_history(
                cur,
                ticket_id=ticket_id,
                previous_owner_id=locked.get("assigned_staff_id"),
                new_owner_id=locked.get("assigned_staff_id"),
                previous_status=st,
                new_status=st,
                actor_id=staff.user_id,
                action="staff_escalated",
                reason=clean_reason,
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff.user_id),
            entity_type="handoff_ticket",
            entity_id=str(ticket_id),
            action="handoff_staff_escalated",
            metadata={"previous_priority": cur_prio, "new_priority": next_prio},
            previous_state=st,
            new_state=st,
            reason=clean_reason,
            operation_id=locked.get("operation_id"),
            ticket_id=ticket_id,
            clinic_id=locked.get("clinic_id"),
        )
        conn.commit()
        with conn.cursor() as cur2:
            joined = _fetch_ticket_joined(cur2, ticket_id)
            return _row_to_ticket_item(joined or locked)
