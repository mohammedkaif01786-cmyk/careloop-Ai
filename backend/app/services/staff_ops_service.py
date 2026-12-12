"""Phase 6: Unified Staff Operations Console, Redacted Conversation Monitor & Versioned KB Management."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import psycopg
from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.schemas.staff_ops import (
    KnowledgeArchiveRequest,
    KnowledgeAuditEventItem,
    KnowledgeDraftCreateRequest,
    KnowledgeDraftUpdateRequest,
    KnowledgePublishRequest,
    KnowledgeRevisionItem,
    KnowledgeRevisionListResponse,
    MonitoredConversationDetailResponse,
    MonitoredConversationItem,
    MonitoredConversationListResponse,
    RedactedLedgerEntryItem,
    UnifiedOperationsOverviewResponse,
    UnifiedWorkQueueItem,
    UnifiedWorkQueueResponse,
)
from app.services.availability_service import IST_TZ
from app.services.recovery_ledger import record_audit_event

CONVERSATION_PRIVACY_NOTICE = (
    "Redacted operational metadata only (manual/periodic refresh). Raw transcripts, audio, "
    "tokens, passwords, access codes, and personal contact details are never exposed."
)

# Reject prompt-injection / executable payloads & unsafe clinical overrides in KB drafts
_UNSAFE_KB_INJECTION_RE = re.compile(
    r"(?:"
    r"ignore\s+(?:all\s+|previous\s+)?instructions|"
    r"system\s+prompt|"
    r"bypass\s+(?:clinical|safety|consent|confirmation|112)|"
    r"override\s+(?:clinical|safety|112)|"
    r"disable\s+(?:clinical\s+)?(?:safety|emergency|112)|"
    r"(?:do\s+not|don't|never)\s+call\s+112|"
    r"<\s*script\b|javascript:|drop\s+table|delete\s+from|execute\s+sql|"
    r"\b(?:stop\s+taking\s+your\s+(?:medicine|medication)|prescribe\s+\w+|take\s+\d+\s*mg\s+of|fast\s+for\s+\d+\s+hours)\b"
    r")",
    re.IGNORECASE,
)

_SENSITIVE_REDACT_RE = re.compile(
    r"(?:\+?\d[\d\s\-]{8,16}\d|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|SYN-[A-Z0-9-]{6,}|Bearer\s+\S+)",
    re.IGNORECASE,
)


def _fmt_ist(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


def _redact_sensitive_text(text: Optional[str]) -> str:
    if not text:
        return ""
    return _SENSITIVE_REDACT_RE.sub("[REDACTED]", text)[:240]


def validate_kb_content_safety(answers_json: Dict[str, str], aliases_json: Optional[List[str]] = None) -> None:
    """Block prompt injection, executable scripts, and unsafe clinical overrides in knowledge entries."""
    if not answers_json or not (answers_json.get("en-IN") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "missing_english_answer", "message": "At least an English ('en-IN') answer is required."},
        )
    for lang_key, val in answers_json.items():
        if not isinstance(val, str) or len(val.strip()) < 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"error": "invalid_answer_text", "message": f"Answer text for '{lang_key}' is too short."},
            )
        if _UNSAFE_KB_INJECTION_RE.search(val):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "error": "unsafe_knowledge_content",
                    "message": "Knowledge entries are treated strictly as administrative data and cannot contain executable instructions, prompt overrides, or clinical prescribing/fasting advice.",
                },
            )
    for alias in aliases_json or []:
        if _UNSAFE_KB_INJECTION_RE.search(alias):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"error": "unsafe_knowledge_content", "message": "Unsafe instruction-like text rejected in aliases."},
            )


def _resolve_effective_clinic(actor: StaffPrincipal, requested_clinic_id: Optional[UUID]) -> Optional[UUID]:
    if actor.scope_mode == "single_clinic":
        if requested_clinic_id is not None and actor.clinic_id is not None and requested_clinic_id != actor.clinic_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "clinic_scope_violation", "message": "Access outside your assigned clinic is forbidden."},
            )
        return actor.clinic_id
    return requested_clinic_id


def get_unified_operations_overview(
    actor: StaffPrincipal,
    *,
    clinic_id: Optional[UUID] = None,
) -> UnifiedOperationsOverviewResponse:
    """Return 100% database-derived clinic-scoped operational counts."""
    eff_clinic = _resolve_effective_clinic(actor, clinic_id)
    clinic_param = str(eff_clinic) if eff_clinic else None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # Appointments (today in IST & upcoming confirmed)
            cur.execute(
                """
                SELECT
                    count(*) FILTER (
                        WHERE status IN ('confirmed', 'checked_in')
                          AND (slot_start AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date
                    ) AS todays_appts,
                    count(*) FILTER (
                        WHERE status = 'confirmed' AND slot_start > now()
                    ) AS upcoming_appts
                FROM appointments
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (clinic_param, clinic_param),
            )
            ap = cur.fetchone()

            # Handoffs (pending, unassigned, overdue urgent)
            cur.execute(
                """
                SELECT
                    count(*) FILTER (WHERE status IN ('open', 'acknowledged', 'in_progress')) AS pending_h,
                    count(*) FILTER (WHERE status = 'open' AND assigned_staff_id IS NULL) AS unassigned_h,
                    count(*) FILTER (
                        WHERE status IN ('open', 'acknowledged', 'in_progress')
                          AND priority IN ('stat', 'urgent')
                          AND (coalesce(ack_sla_due_at, sla_due_at) < now() OR sla_due_at < now())
                    ) AS overdue_urgent_h
                FROM handoff_tickets
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (clinic_param, clinic_param),
            )
            ht = cur.fetchone()

            # Callbacks (pending & expired callback windows)
            cur.execute(
                """
                SELECT
                    count(*) FILTER (WHERE status IN ('requested', 'assigned', 'acknowledged', 'in_progress', 'unable_to_reach')) AS pending_cb,
                    count(*) FILTER (
                        WHERE status IN ('requested', 'assigned', 'acknowledged', 'in_progress', 'unable_to_reach')
                          AND preferred_window_end < now()
                    ) AS expired_cb
                FROM callback_requests
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (clinic_param, clinic_param),
            )
            cb = cur.fetchone()

            # Pending lab reports
            cur.execute(
                """
                SELECT count(*) AS pending_lab
                FROM lab_reports
                WHERE status IN ('ordered', 'sample_collected', 'processing', 'delayed')
                  AND (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (clinic_param, clinic_param),
            )
            lab = cur.fetchone()

    return UnifiedOperationsOverviewResponse(
        scope_mode=actor.scope_mode,
        effective_clinic_id=eff_clinic,
        refreshed_at_ist=_fmt_ist(datetime.now(timezone.utc)) or "",
        todays_appointments=int(ap["todays_appts"] or 0),
        upcoming_appointments=int(ap["upcoming_appts"] or 0),
        pending_handoffs=int(ht["pending_h"] or 0),
        unassigned_handoffs=int(ht["unassigned_h"] or 0),
        overdue_urgent_handoffs=int(ht["overdue_urgent_h"] or 0),
        pending_callbacks=int(cb["pending_cb"] or 0),
        expired_callback_windows=int(cb["expired_cb"] or 0),
        pending_lab_reports=int(lab["pending_lab"] or 0),
    )


def list_monitored_conversations(
    actor: StaffPrincipal,
    *,
    clinic_id: Optional[UUID] = None,
    limit: int = 40,
) -> MonitoredConversationListResponse:
    """Return clinic-scoped redacted conversation metadata (never raw transcripts or secrets)."""
    eff_clinic = _resolve_effective_clinic(actor, clinic_id)
    clinic_param = str(eff_clinic) if eff_clinic else None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH session_clinics AS (
                    SELECT s.id AS session_id,
                           coalesce(
                               (SELECT a.clinic_id FROM appointments a WHERE a.source_session_id = s.id ORDER BY a.created_at DESC LIMIT 1),
                               (SELECT h.clinic_id FROM handoff_tickets h WHERE h.session_id = s.id ORDER BY h.created_at DESC LIMIT 1),
                               (SELECT cb.clinic_id FROM callback_requests cb WHERE cb.session_id = s.id ORDER BY cb.created_at DESC LIMIT 1)
                           ) AS clinic_id
                    FROM conversation_sessions s
                )
                SELECT s.id AS session_id,
                       sc.clinic_id,
                       c.name AS clinic_name,
                       s.fsm_state,
                       s.is_locked_clinical,
                       s.pending_action,
                       s.updated_at,
                       (SELECT h.status FROM handoff_tickets h WHERE h.session_id = s.id ORDER BY h.created_at DESC LIMIT 1) AS handoff_status,
                       (SELECT va.operation_id FROM verified_actions va WHERE va.session_id = s.id ORDER BY va.created_at DESC LIMIT 1) AS latest_operation_id,
                       (SELECT va.recovery_status FROM verified_actions va WHERE va.session_id = s.id ORDER BY va.created_at DESC LIMIT 1) AS recovery_status
                FROM conversation_sessions s
                JOIN session_clinics sc ON sc.session_id = s.id
                LEFT JOIN clinics c ON c.id = sc.clinic_id
                WHERE (%s::uuid IS NULL OR sc.clinic_id = %s::uuid)
                ORDER BY s.updated_at DESC
                LIMIT %s
                """,
                (clinic_param, clinic_param, max(1, min(limit, 100))),
            )
            rows = cur.fetchall()

    items: List[MonitoredConversationItem] = []
    for r in rows:
        pa = r.get("pending_action") if isinstance(r.get("pending_action"), dict) else {}
        items.append(
            MonitoredConversationItem(
                session_id=r["session_id"],
                conversation_reference=f"CONV-{str(r['session_id'])[:8].upper()}",
                clinic_id=r.get("clinic_id"),
                clinic_name=r.get("clinic_name"),
                preferred_language="en-IN",
                fsm_state=r["fsm_state"],
                is_locked_clinical=bool(r.get("is_locked_clinical", False)),
                last_activity_ist=_fmt_ist(r["updated_at"]) or "",
                pending_action_type=pa.get("action_type"),
                handoff_status=r.get("handoff_status"),
                latest_operation_id=r.get("latest_operation_id"),
                recovery_status=r.get("recovery_status"),
            )
        )
    return MonitoredConversationListResponse(
        total=len(items),
        privacy_notice=CONVERSATION_PRIVACY_NOTICE,
        items=items,
    )


def get_monitored_conversation_detail(
    actor: StaffPrincipal,
    session_id: UUID,
) -> MonitoredConversationDetailResponse:
    """Return redacted ledger timeline for a single conversation within authorized clinic scope."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.id AS session_id,
                       coalesce(
                           (SELECT a.clinic_id FROM appointments a WHERE a.source_session_id = s.id ORDER BY a.created_at DESC LIMIT 1),
                           (SELECT h.clinic_id FROM handoff_tickets h WHERE h.session_id = s.id ORDER BY h.created_at DESC LIMIT 1),
                           (SELECT cb.clinic_id FROM callback_requests cb WHERE cb.session_id = s.id ORDER BY cb.created_at DESC LIMIT 1)
                       ) AS clinic_id,
                       s.fsm_state,
                       s.is_locked_clinical,
                       s.pending_action,
                       s.updated_at,
                       (SELECT h.status FROM handoff_tickets h WHERE h.session_id = s.id ORDER BY h.created_at DESC LIMIT 1) AS handoff_status,
                       (SELECT va.operation_id FROM verified_actions va WHERE va.session_id = s.id ORDER BY va.created_at DESC LIMIT 1) AS latest_operation_id,
                       (SELECT va.recovery_status FROM verified_actions va WHERE va.session_id = s.id ORDER BY va.created_at DESC LIMIT 1) AS recovery_status
                FROM conversation_sessions s
                WHERE s.id = %s
                """,
                (str(session_id),),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "conversation_not_found"})

            if actor.scope_mode == "single_clinic":
                if row["clinic_id"] is None:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "clinic_scope_violation", "message": "Conversation is not bound to your assigned clinic."},
                    )
                enforce_clinic_scope(actor, row["clinic_id"])

            clinic_name = None
            if row["clinic_id"]:
                cur.execute("SELECT name FROM clinics WHERE id = %s", (str(row["clinic_id"]),))
                crow = cur.fetchone()
                if crow:
                    clinic_name = crow["name"]

            cur.execute(
                """
                SELECT seq, event_type, input_channel, redacted_summary, error_code, created_at
                FROM recovery_ledger_events
                WHERE session_id = %s
                ORDER BY seq ASC
                LIMIT 50
                """,
                (str(session_id),),
            )
            evs = cur.fetchall()

    pa = row.get("pending_action") if isinstance(row.get("pending_action"), dict) else {}
    conv = MonitoredConversationItem(
        session_id=row["session_id"],
        conversation_reference=f"CONV-{str(row['session_id'])[:8].upper()}",
        clinic_id=row.get("clinic_id"),
        clinic_name=clinic_name,
        fsm_state=row["fsm_state"],
        is_locked_clinical=bool(row.get("is_locked_clinical", False)),
        last_activity_ist=_fmt_ist(row["updated_at"]) or "",
        pending_action_type=pa.get("action_type"),
        handoff_status=row.get("handoff_status"),
        latest_operation_id=row.get("latest_operation_id"),
        recovery_status=row.get("recovery_status"),
    )
    timeline = [
        RedactedLedgerEntryItem(
            seq=int(e["seq"]),
            event_type=e["event_type"],
            input_channel=e["input_channel"],
            redacted_summary=_redact_sensitive_text(e.get("redacted_summary")),
            error_code=e.get("error_code"),
            created_at_ist=_fmt_ist(e["created_at"]) or "",
        )
        for e in evs
    ]
    return MonitoredConversationDetailResponse(conversation=conv, redacted_timeline=timeline)


def list_unified_work_queue(
    actor: StaffPrincipal,
    *,
    clinic_id: Optional[UUID] = None,
    department_queue: Optional[str] = None,
    priority: Optional[str] = None,
    assigned_filter: Optional[str] = None,
) -> UnifiedWorkQueueResponse:
    """Combine open handoffs and open callbacks in one clinic-scoped priority view."""
    eff_clinic = _resolve_effective_clinic(actor, clinic_id)
    clinic_param = str(eff_clinic) if eff_clinic else None
    dept_low = department_queue.strip().lower() if department_queue else None
    prio_low = priority.strip().lower() if priority else None
    now = datetime.now(timezone.utc)

    items: List[UnifiedWorkQueueItem] = []
    overdue_h = 0
    expired_cb = 0

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT h.id, h.clinic_id, c.name AS clinic_name,
                       coalesce(h.department_queue, 'reception') AS department_queue,
                       h.priority, h.status, h.assigned_staff_id, h.acknowledged_at,
                       coalesce(h.ack_sla_due_at, h.sla_due_at) AS deadline_at,
                       h.summary, coalesce(h.version, 1) AS version
                FROM handoff_tickets h
                LEFT JOIN clinics c ON c.id = h.clinic_id
                WHERE h.status IN ('open', 'acknowledged', 'in_progress')
                  AND (%s::uuid IS NULL OR h.clinic_id = %s::uuid)
                ORDER BY (h.priority = 'stat') DESC, (h.priority = 'urgent') DESC, h.sla_due_at ASC
                LIMIT 50
                """,
                (clinic_param, clinic_param),
            )
            for r in cur.fetchall():
                if dept_low and r["department_queue"].lower() != dept_low:
                    continue
                if prio_low and r["priority"].lower() != prio_low:
                    continue
                if assigned_filter == "assigned" and r["assigned_staff_id"] is None:
                    continue
                if assigned_filter == "unassigned" and r["assigned_staff_id"] is not None:
                    continue
                is_ov = r["deadline_at"] is not None and r["deadline_at"].astimezone(timezone.utc) < now
                if is_ov:
                    overdue_h += 1
                items.append(
                    UnifiedWorkQueueItem(
                        item_kind="handoff",
                        item_id=r["id"],
                        reference=f"HND-{str(r['id'])[:8].upper()}",
                        clinic_id=r.get("clinic_id"),
                        clinic_name=r.get("clinic_name"),
                        department_queue=r["department_queue"],
                        priority=r["priority"],
                        status=r["status"],
                        assigned_staff_id=r.get("assigned_staff_id"),
                        acknowledged=r.get("acknowledged_at") is not None,
                        timing_kind="urgent_handoff_sla",
                        deadline_ist=_fmt_ist(r.get("deadline_at")),
                        is_overdue=is_ov,
                        summary=_redact_sensitive_text(r["summary"]),
                        version=int(r["version"]),
                    )
                )

            cur.execute(
                """
                SELECT cb.id, cb.callback_reference, cb.clinic_id, c.name AS clinic_name,
                       cb.department_queue, cb.priority, cb.status, cb.assigned_staff_id,
                       cb.acknowledged_at, cb.preferred_window_end, cb.reason, cb.version
                FROM callback_requests cb
                JOIN clinics c ON c.id = cb.clinic_id
                WHERE cb.status IN ('requested', 'assigned', 'acknowledged', 'in_progress', 'unable_to_reach')
                  AND (%s::uuid IS NULL OR cb.clinic_id = %s::uuid)
                ORDER BY (cb.priority = 'urgent') DESC, cb.preferred_window_start ASC
                LIMIT 50
                """,
                (clinic_param, clinic_param),
            )
            for r in cur.fetchall():
                if dept_low and r["department_queue"].lower() != dept_low:
                    continue
                if prio_low and r["priority"].lower() != prio_low:
                    continue
                if assigned_filter == "assigned" and r["assigned_staff_id"] is None:
                    continue
                if assigned_filter == "unassigned" and r["assigned_staff_id"] is not None:
                    continue
                is_exp = r["preferred_window_end"].astimezone(timezone.utc) < now
                if is_exp:
                    expired_cb += 1
                items.append(
                    UnifiedWorkQueueItem(
                        item_kind="callback",
                        item_id=r["id"],
                        reference=r["callback_reference"],
                        clinic_id=r["clinic_id"],
                        clinic_name=r["clinic_name"],
                        department_queue=r["department_queue"],
                        priority=r["priority"],
                        status=r["status"],
                        assigned_staff_id=r.get("assigned_staff_id"),
                        acknowledged=r.get("acknowledged_at") is not None,
                        timing_kind="callback_window_expiry",
                        deadline_ist=_fmt_ist(r["preferred_window_end"]),
                        is_overdue=is_exp,
                        summary=_redact_sensitive_text(r["reason"]),
                        version=int(r["version"]),
                    )
                )

    return UnifiedWorkQueueResponse(
        total=len(items),
        overdue_handoff_count=overdue_h,
        expired_callback_count=expired_cb,
        items=items,
    )


# ---------------------------------------------------------------------------
# Versioned Hospital Knowledge Management (Draft -> Publish -> Archive / Rollback)
# ---------------------------------------------------------------------------

def _row_to_kb_revision(r: Dict[str, Any]) -> KnowledgeRevisionItem:
    return KnowledgeRevisionItem(
        revision_id=r["id"],
        entry_key=r["entry_key"],
        clinic_id=r.get("clinic_id"),
        clinic_name=r["clinic_name"],
        department=r["department"],
        category=r["category"],
        version_number=int(r["version_number"]),
        status=r["status"],
        answers_json=dict(r["answers_json"] or {}),
        aliases_json=list(r.get("aliases_json") or []),
        source_reference=r["source_reference"],
        escalation_destination=r["escalation_destination"],
        review_notes=r.get("review_notes"),
        created_by_staff_id=r.get("created_by_staff_id"),
        published_by_staff_id=r.get("published_by_staff_id"),
        published_at_ist=_fmt_ist(r.get("published_at")),
        archived_at_ist=_fmt_ist(r.get("archived_at")),
        row_version=int(r.get("row_version") or 1),
        is_synthetic=bool(r.get("is_synthetic", True)),
        updated_at_ist=_fmt_ist(r["updated_at"]) or "",
    )


def list_kb_revisions(
    actor: StaffPrincipal,
    *,
    entry_key: Optional[str] = None,
    status_filter: Optional[str] = None,
) -> KnowledgeRevisionListResponse:
    """List versioned hospital knowledge revisions & immutable audit history."""
    clauses = ["is_synthetic = true"]
    params: List[Any] = []
    if actor.scope_mode == "single_clinic" and actor.clinic_id is not None:
        clauses.append("(clinic_id IS NULL OR clinic_id = %s)")
        params.append(str(actor.clinic_id))
    if entry_key:
        clauses.append("entry_key = %s")
        params.append(entry_key.strip())
    if status_filter:
        clauses.append("status = %s")
        params.append(status_filter.strip().lower())

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT * FROM hospital_knowledge_entries
                WHERE {' AND '.join(clauses)}
                ORDER BY entry_key ASC, version_number DESC
                LIMIT 100
                """,
                tuple(params),
            )
            revs = [_row_to_kb_revision(dict(r)) for r in cur.fetchall()]

            if entry_key:
                cur.execute(
                    "SELECT * FROM hospital_knowledge_audit_events WHERE entry_key = %s ORDER BY created_at ASC LIMIT 100",
                    (entry_key.strip(),),
                )
            else:
                cur.execute("SELECT * FROM hospital_knowledge_audit_events ORDER BY created_at DESC LIMIT 60")
            audits = [
                KnowledgeAuditEventItem(
                    event_id=e["id"],
                    revision_id=e["revision_id"],
                    entry_key=e["entry_key"],
                    version_number=int(e["version_number"]),
                    action=e["action"],
                    previous_status=e.get("previous_status"),
                    new_status=e["new_status"],
                    actor_staff_id=e.get("actor_staff_id"),
                    notes=e.get("notes"),
                    created_at_ist=_fmt_ist(e["created_at"]) or "",
                )
                for e in cur.fetchall()
            ]
    return KnowledgeRevisionListResponse(total=len(revs), revisions=revs, audit_events=audits)


def create_kb_draft(actor: StaffPrincipal, req: KnowledgeDraftCreateRequest) -> KnowledgeRevisionItem:
    """Create a new versioned draft revision (never immediately live for patients)."""
    if "edit_knowledge_draft" not in actor.permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "insufficient_staff_permission"})
    if req.clinic_id is not None:
        enforce_clinic_scope(actor, req.clinic_id)
    validate_kb_content_safety(req.answers_json, req.aliases_json)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT coalesce(max(version_number), 0) AS max_v FROM hospital_knowledge_entries WHERE entry_key = %s",
                (req.entry_key.strip(),),
            )
            next_v = int(cur.fetchone()["max_v"]) + 1
            cur.execute(
                """
                INSERT INTO hospital_knowledge_entries (
                    entry_key, clinic_id, clinic_name, department, category,
                    version_number, status, answers_json, aliases_json,
                    source_reference, escalation_destination, review_notes,
                    created_by_staff_id, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'draft', %s::jsonb, %s::jsonb, %s, %s, %s, %s, true)
                RETURNING *
                """,
                (
                    req.entry_key.strip(),
                    str(req.clinic_id) if req.clinic_id else None,
                    req.clinic_name.strip(),
                    req.department.strip(),
                    req.category,
                    next_v,
                    json.dumps(req.answers_json),
                    json.dumps(req.aliases_json),
                    req.source_reference.strip(),
                    req.escalation_destination.strip(),
                    (req.review_notes or "").strip() or None,
                    str(actor.user_id),
                ),
            )
            created = dict(cur.fetchone())
            cur.execute(
                """
                INSERT INTO hospital_knowledge_audit_events (
                    revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                )
                VALUES (%s, %s, %s, 'draft_created', NULL, 'draft', %s, %s)
                """,
                (str(created["id"]), created["entry_key"], next_v, str(actor.user_id), req.review_notes),
            )
            record_audit_event(
                conn,
                actor_type="staff",
                actor_id=str(actor.user_id),
                entity_type="hospital_knowledge_entry",
                entity_id=str(created["id"]),
                action="kb_draft_created",
                metadata={"entry_key": created["entry_key"], "version_number": next_v},
            )
        conn.commit()
    return _row_to_kb_revision(created)


def update_kb_draft(
    actor: StaffPrincipal,
    revision_id: UUID,
    req: KnowledgeDraftUpdateRequest,
) -> KnowledgeRevisionItem:
    """Edit a draft knowledge revision with optimistic concurrency & safety validation."""
    if "edit_knowledge_draft" not in actor.permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "insufficient_staff_permission"})
    validate_kb_content_safety(req.answers_json, req.aliases_json)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hospital_knowledge_entries WHERE id = %s FOR UPDATE", (str(revision_id),))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_revision_not_found"})
            if row["clinic_id"] is not None:
                enforce_clinic_scope(actor, row["clinic_id"])
            if row["status"] != "draft":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "only_draft_editable", "message": "Published or archived revisions are immutable; create a new draft instead."},
                )
            if int(row["row_version"]) != req.expected_row_version:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": "stale_revision_version"})

            next_aliases = req.aliases_json if req.aliases_json is not None else list(row.get("aliases_json") or [])
            cur.execute(
                """
                UPDATE hospital_knowledge_entries
                SET answers_json = %s::jsonb,
                    aliases_json = %s::jsonb,
                    review_notes = coalesce(%s, review_notes),
                    row_version = row_version + 1,
                    updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (json.dumps(req.answers_json), json.dumps(next_aliases), req.review_notes, str(revision_id)),
            )
            updated = dict(cur.fetchone())
            cur.execute(
                """
                INSERT INTO hospital_knowledge_audit_events (
                    revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                )
                VALUES (%s, %s, %s, 'draft_edited', 'draft', 'draft', %s, %s)
                """,
                (str(revision_id), updated["entry_key"], updated["version_number"], str(actor.user_id), req.review_notes),
            )
        conn.commit()
    return _row_to_kb_revision(updated)


def publish_kb_revision(
    actor: StaffPrincipal,
    revision_id: UUID,
    req: KnowledgePublishRequest,
) -> KnowledgeRevisionItem:
    """Atomically publish an approved draft revision, archiving any prior published revision."""
    if "publish_knowledge" not in actor.permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "insufficient_staff_permission"})
    if not req.confirm_publish:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "explicit_publish_confirmation_required", "message": "Explicit publish confirmation is required."},
        )

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT entry_key FROM hospital_knowledge_entries WHERE id = %s", (str(revision_id),))
                key_row = cur.fetchone()
                if key_row is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_revision_not_found"})
                entry_key = key_row["entry_key"]

                # Lock ALL revisions of this entry_key deterministically to prevent concurrent publish races!
                cur.execute(
                    "SELECT * FROM hospital_knowledge_entries WHERE entry_key = %s ORDER BY version_number ASC FOR UPDATE",
                    (entry_key,),
                )
                revs = {str(r["id"]): dict(r) for r in cur.fetchall()}
                target = revs.get(str(revision_id))
                if target is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_revision_not_found"})
                if target["clinic_id"] is not None:
                    enforce_clinic_scope(actor, target["clinic_id"])
                if target["status"] != "draft":
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "revision_not_draft", "message": f"Cannot publish revision in status '{target['status']}'."},
                    )
                if int(target["row_version"]) != req.expected_row_version:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": "stale_revision_version"})

                # Re-validate safety before publishing
                validate_kb_content_safety(dict(target["answers_json"] or {}), list(target.get("aliases_json") or []))

                # Archive any currently published revision for this entry_key
                for r in revs.values():
                    if r["status"] == "published" and str(r["id"]) != str(revision_id):
                        cur.execute(
                            """
                            UPDATE hospital_knowledge_entries
                            SET status = 'archived', archived_at = now(), row_version = row_version + 1, updated_at = now()
                            WHERE id = %s
                            """,
                            (str(r["id"]),),
                        )
                        cur.execute(
                            """
                            INSERT INTO hospital_knowledge_audit_events (
                                revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                            )
                            VALUES (%s, %s, %s, 'archived', 'published', 'archived', %s, %s)
                            """,
                            (str(r["id"]), entry_key, r["version_number"], str(actor.user_id), f"Superseded by v{target['version_number']}"),
                        )

                cur.execute(
                    """
                    UPDATE hospital_knowledge_entries
                    SET status = 'published',
                        published_by_staff_id = %s,
                        published_at = now(),
                        review_notes = coalesce(%s, review_notes),
                        row_version = row_version + 1,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING *
                    """,
                    (str(actor.user_id), req.review_notes, str(revision_id)),
                )
                published = dict(cur.fetchone())
                cur.execute(
                    """
                    INSERT INTO hospital_knowledge_audit_events (
                        revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                    )
                    VALUES (%s, %s, %s, 'published', 'draft', 'published', %s, %s)
                    """,
                    (str(revision_id), entry_key, published["version_number"], str(actor.user_id), req.review_notes),
                )
                record_audit_event(
                    conn,
                    actor_type="staff",
                    actor_id=str(actor.user_id),
                    entity_type="hospital_knowledge_entry",
                    entity_id=str(revision_id),
                    action="kb_revision_published",
                    metadata={"entry_key": entry_key, "version_number": published["version_number"]},
                )
            conn.commit()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "concurrent_publish_conflict", "message": "Another revision was published concurrently. Refresh and retry."},
        )
    return _row_to_kb_revision(published)


def archive_kb_revision(
    actor: StaffPrincipal,
    revision_id: UUID,
    req: KnowledgeArchiveRequest,
) -> KnowledgeRevisionItem:
    """Archive an obsolete knowledge revision (removes it from patient runtime answers immediately)."""
    if "archive_knowledge" not in actor.permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "insufficient_staff_permission"})

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hospital_knowledge_entries WHERE id = %s FOR UPDATE", (str(revision_id),))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_revision_not_found"})
            if row["clinic_id"] is not None:
                enforce_clinic_scope(actor, row["clinic_id"])
            if int(row["row_version"]) != req.expected_row_version:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": "stale_revision_version"})
            prev_status = row["status"]
            if prev_status == "archived":
                return _row_to_kb_revision(dict(row))

            cur.execute(
                """
                UPDATE hospital_knowledge_entries
                SET status = 'archived', archived_at = now(), row_version = row_version + 1, updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (str(revision_id),),
            )
            archived = dict(cur.fetchone())
            cur.execute(
                """
                INSERT INTO hospital_knowledge_audit_events (
                    revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                )
                VALUES (%s, %s, %s, 'archived', %s, 'archived', %s, %s)
                """,
                (str(revision_id), archived["entry_key"], archived["version_number"], prev_status, str(actor.user_id), req.reason),
            )
        conn.commit()
    return _row_to_kb_revision(archived)


def rollback_kb_entry(
    actor: StaffPrincipal,
    entry_key: str,
    target_version: int,
    *,
    notes: Optional[str] = None,
) -> KnowledgeRevisionItem:
    """Roll back an entry to a prior approved version by publishing a new version with its verified content."""
    if "publish_knowledge" not in actor.permissions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "insufficient_staff_permission"})

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM hospital_knowledge_entries WHERE entry_key = %s ORDER BY version_number ASC FOR UPDATE",
                (entry_key.strip(),),
            )
            revs = [dict(r) for r in cur.fetchall()]
            if not revs:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_entry_not_found"})

            source = next((r for r in revs if int(r["version_number"]) == target_version), None)
            if source is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "kb_target_version_not_found"})
            if source["clinic_id"] is not None:
                enforce_clinic_scope(actor, source["clinic_id"])

            next_v = max(int(r["version_number"]) for r in revs) + 1
            for r in revs:
                if r["status"] == "published":
                    cur.execute(
                        "UPDATE hospital_knowledge_entries SET status = 'archived', archived_at = now(), row_version = row_version + 1, updated_at = now() WHERE id = %s",
                        (str(r["id"]),),
                    )

            cur.execute(
                """
                INSERT INTO hospital_knowledge_entries (
                    entry_key, clinic_id, clinic_name, department, category,
                    version_number, status, answers_json, aliases_json,
                    source_reference, escalation_destination, review_notes,
                    created_by_staff_id, published_by_staff_id, published_at, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'published', %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, now(), true)
                RETURNING *
                """,
                (
                    source["entry_key"],
                    str(source["clinic_id"]) if source["clinic_id"] else None,
                    source["clinic_name"],
                    source["department"],
                    source["category"],
                    next_v,
                    json.dumps(source["answers_json"]),
                    json.dumps(source["aliases_json"]),
                    source["source_reference"],
                    source["escalation_destination"],
                    notes or f"Rolled back to v{target_version}",
                    str(actor.user_id),
                    str(actor.user_id),
                ),
            )
            rolled = dict(cur.fetchone())
            cur.execute(
                """
                INSERT INTO hospital_knowledge_audit_events (
                    revision_id, entry_key, version_number, action, previous_status, new_status, actor_staff_id, notes
                )
                VALUES (%s, %s, %s, 'rolled_back', 'archived', 'published', %s, %s)
                """,
                (str(rolled["id"]), entry_key, next_v, str(actor.user_id), notes or f"Rolled back to v{target_version}"),
            )
        conn.commit()
    return _row_to_kb_revision(rolled)


def get_published_kb_override(entry_key: str) -> Optional[Dict[str, Any]]:
    """Return ONLY an active 'published' DB revision for patient runtime queries (never draft/archived)."""
    try:
        from app.core import database as db_mod
        from app.core.config import get_settings

        if db_mod._pool is None or not get_settings().is_db_configured:
            return None
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT entry_key, clinic_id, clinic_name, department, category,
                           version_number, answers_json, source_reference, escalation_destination, updated_at
                    FROM hospital_knowledge_entries
                    WHERE entry_key = %s AND status = 'published' AND is_synthetic = true
                    LIMIT 1
                    """,
                    (entry_key,),
                )
                row = cur.fetchone()
                return dict(row) if row is not None else None
    except Exception:
        return None
