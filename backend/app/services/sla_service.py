"""Administrative SLA policy evaluation and idempotent overdue escalation sweep."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import UUID

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.services.recovery_ledger import record_audit_event


@dataclass
class SlaSweepResult:
    scanned: int = 0
    unack_escalated: int = 0
    resolution_escalated: int = 0


def get_sla_policy_snapshot() -> Dict[str, Any]:
    """Return canonical configured dual SLA policies (anchored to ticket.created_at)."""
    s = get_settings()
    return {
        "anchored_to": "ticket_created_at_utc",
        "ack_sla_minutes": {
            "stat": s.ack_sla_stat_minutes,
            "urgent": s.ack_sla_urgent_minutes,
            "normal": s.ack_sla_normal_minutes,
        },
        "resolution_sla_minutes": {
            "stat": s.res_sla_stat_minutes,
            "urgent": s.res_sla_urgent_minutes,
            "normal": s.res_sla_normal_minutes,
        },
        "note": "Administrative SLA demonstration policies only; not a clinical response guarantee.",
    }


def compute_sla_flags(ticket: Dict[str, Any], now_utc: Optional[datetime] = None) -> tuple[bool, bool]:
    """Compute live (ack_overdue, resolution_overdue) booleans without mutating state."""
    now = now_utc or datetime.now(timezone.utc)
    st = ticket.get("status")
    ack_due = ticket.get("ack_sla_due_at") or ticket.get("sla_due_at")
    res_due = ticket.get("resolution_sla_due_at") or ticket.get("sla_due_at")

    ack_overdue = bool(st == "open" and ack_due is not None and now > ack_due)
    resolution_overdue = bool(
        st in {"open", "acknowledged", "in_progress"} and res_due is not None and now > res_due
    )
    return ack_overdue, resolution_overdue


def evaluate_sla_overdue_sweep(*, actor_id: str = "sla_monitor", batch_size: int = 50) -> SlaSweepResult:
    """Detect and idempotently escalate overdue open/unacknowledged and active unresolved tickets."""
    result = SlaSweepResult()
    escalated_for_alerts: list[Dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, clinic_id, operation_id, status, priority,
                       coalesce(ack_sla_due_at, sla_due_at) AS eff_ack_due,
                       coalesce(resolution_sla_due_at, sla_due_at) AS eff_res_due,
                       assigned_staff_id, overdue_escalation_level, sla_breached
                FROM handoff_tickets
                WHERE status IN ('open', 'acknowledged', 'in_progress')
                  AND (
                      (status = 'open' AND coalesce(ack_sla_due_at, sla_due_at) < %s AND overdue_escalation_level < 1)
                      OR
                      (status IN ('acknowledged', 'in_progress') AND coalesce(resolution_sla_due_at, sla_due_at) < %s AND overdue_escalation_level < 2)
                  )
                ORDER BY sla_due_at ASC
                LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (now_utc, now_utc, batch_size),
            )
            rows = cur.fetchall()
            result.scanned = len(rows)

            for row in rows:
                ticket_id = row["id"]
                prev_level = int(row["overdue_escalation_level"] or 0)
                st = row["status"]
                if st == "open" and prev_level < 1:
                    new_level = 1
                    esc_reason = "acknowledgement_sla_overdue"
                    action_name = "sla_unacknowledged_overdue_escalated"
                elif st in {"acknowledged", "in_progress"} and prev_level < 2:
                    new_level = 2
                    esc_reason = "resolution_sla_overdue"
                    action_name = "sla_resolution_overdue_escalated"
                else:
                    continue

                prev_priority = row["priority"]
                next_priority = "urgent" if prev_priority == "normal" else prev_priority

                cur.execute(
                    """
                    UPDATE handoff_tickets
                    SET sla_breached = true,
                        overdue_escalation_level = %s,
                        escalated_overdue_at = %s,
                        escalation_reason = coalesce(escalation_reason, %s),
                        priority = %s,
                        version = version + 1,
                        updated_at = %s
                    WHERE id = %s
                      AND overdue_escalation_level < %s
                    RETURNING id
                    """,
                    (new_level, now_utc, esc_reason, next_priority, now_utc, str(ticket_id), new_level),
                )
                if cur.fetchone() is None:
                    continue

                if new_level == 1:
                    result.unack_escalated += 1
                else:
                    result.resolution_escalated += 1

                escalated_for_alerts.append(
                    {
                        "ticket_id": ticket_id,
                        "clinic_id": row.get("clinic_id"),
                        "new_level": new_level,
                        "operation_id": row.get("operation_id"),
                    }
                )

                cur.execute(
                    """
                    INSERT INTO handoff_ownership_history (
                        ticket_id, previous_owner_id, new_owner_id,
                        previous_status, new_status, actor_type, actor_id, action, reason
                    )
                    VALUES (%s, %s, %s, %s, %s, 'recovery_worker', %s, %s, %s)
                    """,
                    (
                        str(ticket_id),
                        str(row["assigned_staff_id"]) if row.get("assigned_staff_id") else None,
                        str(row["assigned_staff_id"]) if row.get("assigned_staff_id") else None,
                        st,
                        st,
                        actor_id,
                        action_name,
                        esc_reason,
                    ),
                )
                record_audit_event(
                    conn,
                    actor_type="recovery_worker",
                    actor_id=actor_id,
                    entity_type="handoff_ticket",
                    entity_id=str(ticket_id),
                    action=action_name,
                    metadata={
                        "previous_priority": prev_priority,
                        "new_priority": next_priority,
                        "overdue_escalation_level": new_level,
                    },
                    previous_state=st,
                    new_state=st,
                    reason=esc_reason,
                    operation_id=row.get("operation_id"),
                    ticket_id=ticket_id,
                    clinic_id=row.get("clinic_id"),
                )
        conn.commit()

    # Phase 9.5: Best-effort staff SLA overdue & supervisor escalation email alerts
    if escalated_for_alerts:
        try:
            from app.core import database as _db_mod
            if _db_mod._pool is not None:
                from app.services.email_notification_service import enqueue_clinic_staff_alert_emails
                for item in escalated_for_alerts:
                    cid = item.get("clinic_id")
                    if cid is None:
                        continue
                    cname = "CareLoop Demo Clinic"
                    with get_db_connection() as _c:
                        with _c.cursor() as _cur:
                            _cur.execute("SELECT name FROM clinics WHERE id = %s", (str(cid),))
                            _crow = _cur.fetchone()
                            if _crow and _crow.get("name"):
                                cname = _crow["name"]
                    ntype = "staff_sla_overdue" if item["new_level"] == 1 else "staff_supervisor_escalation"
                    enqueue_clinic_staff_alert_emails(
                        idempotency_prefix=f"email:{ntype}:{item['ticket_id']}:lvl{item['new_level']}",
                        clinic_id=UUID(str(cid)),
                        clinic_name=cname,
                        notification_type=ntype,
                        reference=f"HO-{str(item['ticket_id'])[:8].upper()}",
                        queue_label="Supervisor Escalation" if item["new_level"] >= 2 else "SLA Overdue Queue",
                        roles=("supervisor", "admin"),
                        related_operation_id=item.get("operation_id"),
                    )
        except Exception:
            pass

    return result


def get_sla_summary_counts(clinic_id: Optional[UUID] = None) -> Dict[str, int]:
    """Return scoped live SLA overdue breakdown from handoff_tickets."""
    now_utc = datetime.now(timezone.utc)
    clauses = ["1=1"]
    params: list[Any] = [now_utc, now_utc]
    if clinic_id is not None:
        clauses.append("clinic_id = %s")
        params.append(str(clinic_id))
    where_sql = " AND ".join(clauses)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT
                    count(*) FILTER (
                        WHERE status = 'open' AND coalesce(ack_sla_due_at, sla_due_at) < %s
                    ) AS unacknowledged_overdue,
                    count(*) FILTER (
                        WHERE status IN ('acknowledged', 'in_progress')
                          AND coalesce(resolution_sla_due_at, sla_due_at) < %s
                    ) AS active_unresolved_overdue,
                    count(*) FILTER (WHERE sla_breached = true) AS total_escalated_overdue
                FROM handoff_tickets
                WHERE {where_sql}
                """,
                params,
            )
            row = cur.fetchone() or {}

    return {
        "unacknowledged_overdue": int(row.get("unacknowledged_overdue") or 0),
        "acknowledged_or_in_progress_overdue": int(row.get("active_unresolved_overdue") or 0),
        "total_escalated_overdue": int(row.get("total_escalated_overdue") or 0),
    }
