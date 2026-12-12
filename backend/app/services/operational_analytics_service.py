"""Phase 7: Evidence-Based Operational Analytics & Privacy-Preserving Event Service.

Every number returned by this service is derived strictly from verified PostgreSQL records
(`conversation_sessions`, `verified_actions`, `appointments`, `appointment_modification_events`,
`handoff_tickets`, `callback_requests`, `lab_reports`, and allowlisted `operational_analytics_events`).

Zero fabricated statistics, zero invented cost savings, zero unverified automation claims,
and zero raw transcript/audio/PII persistence.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core import database as db_mod
from app.core.config import get_settings
from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal
from app.schemas.operational_analytics import (
    AutomationEffectivenessSummary,
    DailyOperationalTrendPoint,
    OperationalAnalyticsResponse,
    OperationalEventInput,
    OperationalMetricDefinition,
    ProviderPerformanceItem,
)

IST_TZ = ZoneInfo("Asia/Kolkata")
MAX_ANALYTICS_WINDOW_DAYS = 90

_PII_REJECT_RE = re.compile(
    r"(?:(?<![0-9a-fA-F])(?:\+\d{1,3}[\s-]?)?[6-9]\d{9}(?![0-9a-fA-F])|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|Bearer\s+\S+|eyJ[A-Za-z0-9_-]+\.)",
    re.IGNORECASE,
)

UNSUPPORTED_METRICS_DISCLOSURE: List[str] = [
    "Hospital cost savings / ROI (not measured in synthetic prototype)",
    "Receptionist FTE workload reduction (not measured in synthetic prototype)",
    "Patient satisfaction / CSAT / NPS scores (no survey instrument implemented)",
    "Live telephony PSTN call drop rate (no telephony trunk connected)",
    "Hospital HIS / EHR write latency (no external hospital HIS integrated)",
]


def _fmt_ist(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


def _safe_rate(numerator: int, denominator: int) -> Optional[float]:
    """Return null (None) whenever denominator is 0 rather than a misleading 0% or NaN."""
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def parse_ist_date_range(
    date_from_ist: Optional[str],
    date_to_ist: Optional[str],
) -> Tuple[str, str, datetime, datetime]:
    """Parse & validate bounded Asia/Kolkata YYYY-MM-DD dates into exact UTC [start, end] instants."""
    today_ist = datetime.now(IST_TZ).date()
    try:
        start_d = date.fromisoformat(date_from_ist) if date_from_ist else (today_ist - timedelta(days=13))
        end_d = date.fromisoformat(date_to_ist) if date_to_ist else today_ist
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_date_format", "message": "Dates must use YYYY-MM-DD format (Asia/Kolkata)."},
        ) from exc

    if end_d < start_d:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_date_range", "message": "date_to_ist cannot precede date_from_ist."},
        )
    if (end_d - start_d).days > MAX_ANALYTICS_WINDOW_DAYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "date_range_too_large",
                "message": f"Analytics window is bounded to at most {MAX_ANALYTICS_WINDOW_DAYS} days.",
            },
        )

    start_utc = datetime.combine(start_d, time.min, tzinfo=IST_TZ).astimezone(timezone.utc)
    end_utc = datetime.combine(end_d, time.max, tzinfo=IST_TZ).astimezone(timezone.utc)
    return start_d.isoformat(), end_d.isoformat(), start_utc, end_utc


def _resolve_analytics_clinic(actor: StaffPrincipal, requested_clinic_id: Optional[UUID]) -> Optional[UUID]:
    if "view_analytics" not in actor.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "insufficient_staff_permission", "message": "Analytics permission required."},
        )
    if actor.scope_mode == "single_clinic":
        if (
            requested_clinic_id is not None
            and actor.clinic_id is not None
            and requested_clinic_id != actor.clinic_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "clinic_scope_violation", "message": "Cross-clinic analytics access is forbidden."},
            )
        return actor.clinic_id
    return requested_clinic_id


def validate_operational_event(event: OperationalEventInput) -> None:
    """Reject any accidental PII, bearer tokens, or non-pseudonymous strings in analytics fields."""
    for field_name, val in (
        ("session_ref", event.session_ref),
        ("dedup_key", event.dedup_key or ""),
        ("department", event.department or ""),
    ):
        if val and _PII_REJECT_RE.search(val):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "error": "analytics_pii_rejected",
                    "message": f"Sensitive PII or token pattern rejected in analytics field '{field_name}'.",
                },
            )


def record_operational_event(event: OperationalEventInput) -> bool:
    """Persist an allowlisted, deduplicated operational analytics event when DB pool is active.

    Returns True if a new row was inserted, False if deduplicated or skipped (offline unit test).
    """
    validate_operational_event(event)
    if db_mod._pool is None or not get_settings().is_db_configured:
        return False

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO operational_analytics_events (
                        dedup_key,
                        event_category,
                        clinic_id,
                        session_ref,
                        operation_id,
                        department,
                        language_code,
                        provider_id,
                        outcome,
                        duration_ms,
                        is_synthetic,
                        is_demo_scenario
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s)
                    ON CONFLICT (dedup_key) DO NOTHING
                    RETURNING id
                    """,
                    (
                        event.dedup_key,
                        event.event_category,
                        str(event.clinic_id) if event.clinic_id else None,
                        event.session_ref,
                        str(event.operation_id) if event.operation_id else None,
                        event.department,
                        event.language_code,
                        event.provider_id,
                        event.outcome,
                        event.duration_ms,
                        bool(event.is_demo_scenario),
                    ),
                )
                row = cur.fetchone()
            conn.commit()
            return row is not None
    except Exception:
        return False


def get_operational_analytics(
    *,
    actor: StaffPrincipal,
    date_from_ist: Optional[str] = None,
    date_to_ist: Optional[str] = None,
    clinic_id: Optional[UUID] = None,
    department: Optional[str] = None,
    language_code: Optional[str] = None,
    provider_id: Optional[str] = None,
    include_demo_scenarios: bool = True,
) -> OperationalAnalyticsResponse:
    """Compute comprehensive, 100% database-derived operational analytics within Asia/Kolkata boundaries."""
    eff_clinic = _resolve_analytics_clinic(actor, clinic_id)
    clinic_param = str(eff_clinic) if eff_clinic else None
    dept_filter = department.strip() if department and department.strip() else None
    lang_filter = language_code.strip() if language_code and language_code.strip() else None
    prov_filter = provider_id.strip() if provider_id and provider_id.strip() else None

    d_from_str, d_to_str, start_utc, end_utc = parse_ist_date_range(date_from_ist, date_to_ist)
    now_utc = datetime.now(timezone.utc)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # 1. Clinic-scoped conversations & 6-way server-verified Automation Effectiveness
            cur.execute(
                """
                WITH session_clinics AS (
                    SELECT s.id AS session_id,
                           s.fsm_state,
                           s.expires_at,
                           s.created_at,
                           coalesce(
                               (SELECT a.clinic_id FROM appointments a WHERE a.source_session_id = s.id ORDER BY a.created_at DESC LIMIT 1),
                               (SELECT h.clinic_id FROM handoff_tickets h WHERE h.session_id = s.id ORDER BY h.created_at DESC LIMIT 1),
                               (SELECT cb.clinic_id FROM callback_requests cb WHERE cb.session_id = s.id ORDER BY cb.created_at DESC LIMIT 1),
                               (SELECT (va.normalized_payload->>'clinic_id')::uuid
                                FROM verified_actions va
                                WHERE va.session_id = s.id
                                  AND va.normalized_payload ? 'clinic_id'
                                  AND (va.normalized_payload->>'clinic_id') ~ '^[0-9a-fA-F-]{36}$'
                                ORDER BY va.created_at DESC LIMIT 1)
                           ) AS clinic_id,
                           EXISTS (
                               SELECT 1 FROM verified_actions va
                               WHERE va.session_id = s.id AND va.status = 'verified'
                           ) AS has_verified_action,
                           EXISTS (
                               SELECT 1 FROM verified_actions va
                               WHERE va.session_id = s.id AND va.status IN ('failed', 'rejected', 'uncertain')
                           ) AS has_unresolved_action,
                           EXISTS (
                               SELECT 1 FROM handoff_tickets h WHERE h.session_id = s.id
                           ) AS has_any_handoff,
                           EXISTS (
                               SELECT 1 FROM handoff_tickets h WHERE h.session_id = s.id AND h.status = 'resolved'
                           ) AS has_resolved_handoff,
                           EXISTS (
                               SELECT 1 FROM handoff_tickets h WHERE h.session_id = s.id AND h.status IN ('open', 'acknowledged', 'in_progress')
                           ) AS has_open_handoff,
                           EXISTS (
                               SELECT 1 FROM callback_requests cb WHERE cb.session_id = s.id
                           ) AS has_any_callback,
                           EXISTS (
                               SELECT 1 FROM callback_requests cb WHERE cb.session_id = s.id AND cb.status = 'completed'
                           ) AS has_completed_callback,
                           EXISTS (
                               SELECT 1 FROM callback_requests cb WHERE cb.session_id = s.id AND cb.status IN ('requested', 'acknowledged', 'in_progress')
                           ) AS has_open_callback
                    FROM conversation_sessions s
                    WHERE s.created_at >= %s AND s.created_at <= %s
                )
                SELECT
                    count(*) AS total_convs,
                    count(*) FILTER (
                        WHERE has_verified_action AND NOT has_any_handoff AND NOT has_any_callback
                    ) AS verified_autonomous,
                    count(*) FILTER (
                        WHERE (has_resolved_handoff OR has_completed_callback)
                          AND NOT has_open_handoff AND NOT has_open_callback
                    ) AS staff_assisted,
                    count(*) FILTER (
                        WHERE has_open_handoff OR has_open_callback
                    ) AS human_handoff,
                    count(*) FILTER (
                        WHERE NOT has_verified_action AND NOT has_any_handoff AND NOT has_any_callback
                          AND has_unresolved_action
                    ) AS unresolved_req,
                    count(*) FILTER (
                        WHERE NOT has_verified_action AND NOT has_any_handoff AND NOT has_any_callback
                          AND NOT has_unresolved_action
                          AND (expires_at < %s OR fsm_state IN ('EXPIRED', 'ABANDONED'))
                    ) AS abandoned_or_expired
                FROM session_clinics
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (start_utc, end_utc, now_utc, clinic_param, clinic_param),
            )
            conv_row = cur.fetchone() or {}
            total_convs = int(conv_row.get("total_convs") or 0)
            auto_verified = int(conv_row.get("verified_autonomous") or 0)
            staff_assisted = int(conv_row.get("staff_assisted") or 0)
            human_handoff = int(conv_row.get("human_handoff") or 0)
            unresolved_req = int(conv_row.get("unresolved_req") or 0)
            abandoned_exp = int(conv_row.get("abandoned_or_expired") or 0)
            unclassified = max(0, total_convs - (auto_verified + staff_assisted + human_handoff + unresolved_req + abandoned_exp))

            # 2-6. Distinct Protected Operations from verified_actions (deduplicated by operation_id)
            cur.execute(
                """
                WITH scoped_ops AS (
                    SELECT DISTINCT ON (va.operation_id)
                           va.operation_id,
                           va.action_type,
                           va.status,
                           va.recovery_status,
                           va.created_at,
                           coalesce(
                               CASE
                                   WHEN va.normalized_payload ? 'clinic_id'
                                        AND (va.normalized_payload->>'clinic_id') ~ '^[0-9a-fA-F-]{36}$'
                                   THEN (va.normalized_payload->>'clinic_id')::uuid
                                   WHEN va.proposed_payload ? 'clinic_id'
                                        AND (va.proposed_payload->>'clinic_id') ~ '^[0-9a-fA-F-]{36}$'
                                   THEN (va.proposed_payload->>'clinic_id')::uuid
                                   ELSE NULL
                               END,
                               (SELECT a.clinic_id FROM appointments a WHERE a.source_session_id = va.session_id ORDER BY a.created_at DESC LIMIT 1),
                               (SELECT cb.clinic_id FROM callback_requests cb WHERE cb.operation_id = va.operation_id LIMIT 1),
                               (SELECT h.clinic_id FROM handoff_tickets h WHERE h.session_id = va.session_id ORDER BY h.created_at DESC LIMIT 1)
                           ) AS clinic_id
                    FROM verified_actions va
                    WHERE va.created_at >= %s AND va.created_at <= %s
                    ORDER BY va.operation_id, va.created_at DESC
                )
                SELECT
                    count(DISTINCT operation_id) AS total_ops,
                    count(DISTINCT operation_id) FILTER (WHERE status = 'verified') AS verified_ops,
                    count(DISTINCT operation_id) FILTER (WHERE status IN ('failed', 'rejected')) AS failed_rejected_ops,
                    count(DISTINCT operation_id) FILTER (WHERE status IN ('proposed', 'executing', 'uncertain')) AS pending_uncertain_ops,
                    count(DISTINCT operation_id) FILTER (WHERE recovery_status = 'recovered') AS recovered_ops,
                    count(DISTINCT operation_id) FILTER (WHERE recovery_status IN ('escalated', 'failed')) AS recovery_unresolved_ops,
                    count(DISTINCT operation_id) FILTER (WHERE action_type = 'book_appointment') AS booking_reqs,
                    count(DISTINCT operation_id) FILTER (WHERE action_type = 'book_appointment' AND status = 'verified') AS booking_verified,
                    count(DISTINCT operation_id) FILTER (WHERE action_type = 'reschedule_appointment' AND status = 'verified') AS reschedule_verified,
                    count(DISTINCT operation_id) FILTER (WHERE action_type = 'cancel_appointment' AND status = 'verified') AS cancel_verified
                FROM scoped_ops
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                """,
                (start_utc, end_utc, clinic_param, clinic_param),
            )
            op_row = cur.fetchone() or {}
            total_ops = int(op_row.get("total_ops") or 0)
            verified_ops = int(op_row.get("verified_ops") or 0)
            failed_rejected_ops = int(op_row.get("failed_rejected_ops") or 0)
            pending_uncertain_ops = int(op_row.get("pending_uncertain_ops") or 0)
            recovered_ops = int(op_row.get("recovered_ops") or 0)
            recovery_unresolved_ops = int(op_row.get("recovery_unresolved_ops") or 0)
            booking_reqs = int(op_row.get("booking_reqs") or 0)
            booking_verified = int(op_row.get("booking_verified") or 0)
            reschedule_verified = int(op_row.get("reschedule_verified") or 0)
            cancel_verified = int(op_row.get("cancel_verified") or 0)

            # Daily operation trends in Asia/Kolkata
            cur.execute(
                """
                WITH scoped_ops AS (
                    SELECT DISTINCT ON (va.operation_id)
                           va.operation_id,
                           va.status,
                           va.recovery_status,
                           va.created_at,
                           coalesce(
                               CASE
                                   WHEN va.normalized_payload ? 'clinic_id'
                                        AND (va.normalized_payload->>'clinic_id') ~ '^[0-9a-fA-F-]{36}$'
                                   THEN (va.normalized_payload->>'clinic_id')::uuid
                                   WHEN va.proposed_payload ? 'clinic_id'
                                        AND (va.proposed_payload->>'clinic_id') ~ '^[0-9a-fA-F-]{36}$'
                                   THEN (va.proposed_payload->>'clinic_id')::uuid
                                   ELSE NULL
                               END,
                               (SELECT a.clinic_id FROM appointments a WHERE a.source_session_id = va.session_id ORDER BY a.created_at DESC LIMIT 1),
                               (SELECT cb.clinic_id FROM callback_requests cb WHERE cb.operation_id = va.operation_id LIMIT 1),
                               (SELECT h.clinic_id FROM handoff_tickets h WHERE h.session_id = va.session_id ORDER BY h.created_at DESC LIMIT 1)
                           ) AS clinic_id
                    FROM verified_actions va
                    WHERE va.created_at >= %s AND va.created_at <= %s
                    ORDER BY va.operation_id, va.created_at DESC
                )
                SELECT
                    to_char(timezone('Asia/Kolkata', created_at), 'YYYY-MM-DD') AS day_ist,
                    count(DISTINCT operation_id) AS total_unique_operations,
                    count(DISTINCT operation_id) FILTER (WHERE status = 'verified') AS verified_operations,
                    count(DISTINCT operation_id) FILTER (WHERE status IN ('failed', 'rejected')) AS failed_or_rejected_operations,
                    count(DISTINCT operation_id) FILTER (WHERE recovery_status = 'recovered') AS recovered_operations
                FROM scoped_ops
                WHERE (%s::uuid IS NULL OR clinic_id = %s::uuid)
                GROUP BY 1
                ORDER BY 1 ASC
                """,
                (start_utc, end_utc, clinic_param, clinic_param),
            )
            daily_trends = [
                DailyOperationalTrendPoint(
                    date_ist=r["day_ist"],
                    total_unique_operations=int(r["total_unique_operations"]),
                    verified_operations=int(r["verified_operations"]),
                    failed_or_rejected_operations=int(r["failed_or_rejected_operations"]),
                    recovered_operations=int(r["recovered_operations"]),
                )
                for r in cur.fetchall()
            ]

            # 7-8. Appointment outcome distribution
            appt_clauses = ["a.created_at >= %s", "a.created_at <= %s"]
            appt_params: List[Any] = [start_utc, end_utc]
            if clinic_param:
                appt_clauses.append("a.clinic_id = %s")
                appt_params.append(clinic_param)
            if dept_filter:
                appt_clauses.append("lower(a.specialty) = lower(%s)")
                appt_params.append(dept_filter)
            cur.execute(
                f"""
                SELECT a.status, count(*) AS cnt
                FROM appointments a
                WHERE {' AND '.join(appt_clauses)}
                GROUP BY a.status
                ORDER BY cnt DESC, a.status ASC
                """,
                tuple(appt_params),
            )
            appt_dist = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}

            # 9-11. Handoff volume, status distribution, ack/resolution latency & urgent SLA breaches
            ht_clauses = ["h.created_at >= %s", "h.created_at <= %s"]
            ht_params: List[Any] = [start_utc, end_utc]
            if clinic_param:
                ht_clauses.append("h.clinic_id = %s")
                ht_params.append(clinic_param)
            if dept_filter:
                ht_clauses.append("lower(coalesce(h.department_queue, '')) = lower(%s)")
                ht_params.append(dept_filter)
            ht_where = " AND ".join(ht_clauses)
            cur.execute(
                f"""
                SELECT
                    count(*) AS total_ht,
                    avg(extract(epoch FROM (h.acknowledged_at - h.created_at))) FILTER (WHERE h.acknowledged_at IS NOT NULL) AS avg_ack_sec,
                    count(*) FILTER (WHERE h.acknowledged_at IS NOT NULL) AS ack_samples,
                    avg(extract(epoch FROM (h.resolved_at - h.created_at))) FILTER (WHERE h.resolved_at IS NOT NULL) AS avg_res_sec,
                    count(*) FILTER (WHERE h.resolved_at IS NOT NULL) AS res_samples,
                    count(*) FILTER (
                        WHERE h.priority IN ('urgent', 'stat')
                          AND (h.sla_breached = true OR (h.status <> 'resolved' AND coalesce(h.ack_sla_due_at, h.sla_due_at) < %s))
                    ) AS urgent_sla_breaches
                FROM handoff_tickets h
                WHERE {ht_where}
                """,
                tuple([now_utc] + ht_params),
            )
            ht_row = cur.fetchone() or {}
            handoff_total = int(ht_row.get("total_ht") or 0)
            avg_ack_sec = round(float(ht_row["avg_ack_sec"]), 2) if ht_row.get("avg_ack_sec") is not None else None
            ack_samples = int(ht_row.get("ack_samples") or 0)
            avg_res_sec = round(float(ht_row["avg_res_sec"]), 2) if ht_row.get("avg_res_sec") is not None else None
            res_samples = int(ht_row.get("res_samples") or 0)
            urgent_sla_breaches = int(ht_row.get("urgent_sla_breaches") or 0)

            cur.execute(
                f"""
                SELECT h.status, count(*) AS cnt
                FROM handoff_tickets h
                WHERE {ht_where}
                GROUP BY h.status
                ORDER BY cnt DESC, h.status ASC
                """,
                tuple(ht_params),
            )
            handoff_dist = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}

            # 12-13. Callback volume, completion rate & expired callback windows
            cb_clauses = ["cb.created_at >= %s", "cb.created_at <= %s"]
            cb_params: List[Any] = [start_utc, end_utc]
            if clinic_param:
                cb_clauses.append("cb.clinic_id = %s")
                cb_params.append(clinic_param)
            if dept_filter:
                cb_clauses.append("lower(cb.department_queue) = lower(%s)")
                cb_params.append(dept_filter)
            cb_where = " AND ".join(cb_clauses)
            cur.execute(
                f"""
                SELECT
                    count(*) AS total_cb,
                    count(*) FILTER (WHERE cb.status = 'completed') AS completed_cb,
                    count(*) FILTER (
                        WHERE cb.status IN ('requested', 'acknowledged', 'in_progress')
                          AND cb.preferred_window_end < %s
                    ) AS expired_cb
                FROM callback_requests cb
                WHERE {cb_where}
                """,
                tuple([now_utc] + cb_params),
            )
            cb_row = cur.fetchone() or {}
            cb_total = int(cb_row.get("total_cb") or 0)
            cb_completed = int(cb_row.get("completed_cb") or 0)
            cb_expired = int(cb_row.get("expired_cb") or 0)

            cur.execute(
                f"""
                SELECT cb.status, count(*) AS cnt
                FROM callback_requests cb
                WHERE {cb_where}
                GROUP BY cb.status
                ORDER BY cnt DESC, cb.status ASC
                """,
                tuple(cb_params),
            )
            cb_dist = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}

            # 14. Laboratory report status distribution
            lab_clauses = ["lr.created_at >= %s", "lr.created_at <= %s"]
            lab_params: List[Any] = [start_utc, end_utc]
            if clinic_param:
                lab_clauses.append("lr.clinic_id = %s")
                lab_params.append(clinic_param)
            cur.execute(
                f"""
                SELECT lr.status, count(*) AS cnt
                FROM lab_reports lr
                WHERE {' AND '.join(lab_clauses)}
                GROUP BY lr.status
                ORDER BY cnt DESC, lr.status ASC
                """,
                tuple(lab_params),
            )
            lab_dist = {r["status"]: int(r["cnt"]) for r in cur.fetchall()}
            lab_total = sum(lab_dist.values())

            # 15-18. Privacy-Preserving Structured Operational Events (KB, Language, Providers, Latency)
            ev_clauses = ["e.created_at >= %s", "e.created_at <= %s"]
            ev_params: List[Any] = [start_utc, end_utc]
            if clinic_param:
                ev_clauses.append("e.clinic_id = %s")
                ev_params.append(clinic_param)
            if dept_filter:
                ev_clauses.append("lower(coalesce(e.department, '')) = lower(%s)")
                ev_params.append(dept_filter)
            if lang_filter:
                ev_clauses.append("e.language_code = %s")
                ev_params.append(lang_filter)
            if prov_filter:
                ev_clauses.append("e.provider_id = %s")
                ev_params.append(prov_filter)
            if not include_demo_scenarios:
                ev_clauses.append("e.is_demo_scenario = false")
            ev_where = " AND ".join(ev_clauses)

            cur.execute(
                f"""
                SELECT
                    count(*) FILTER (WHERE e.event_category = 'knowledge_query') AS kb_total,
                    count(*) FILTER (WHERE e.event_category = 'knowledge_query' AND e.outcome = 'answered') AS kb_answered,
                    count(*) FILTER (WHERE e.event_category = 'knowledge_query' AND e.outcome = 'clarification_needed') AS kb_clarify,
                    count(*) FILTER (WHERE e.event_category = 'knowledge_query' AND e.outcome = 'unknown_escalated') AS kb_escalated,
                    count(*) FILTER (WHERE e.event_category = 'knowledge_query' AND e.outcome = 'clinical_safety_blocked') AS kb_safety,
                    count(*) FILTER (WHERE e.event_category = 'nlu_inference') AS nlu_total,
                    count(*) FILTER (
                        WHERE e.event_category = 'nlu_inference'
                          AND (e.provider_id = 'deterministic_fallback' OR e.outcome = 'fallback')
                    ) AS nlu_fallback,
                    avg(e.duration_ms) FILTER (WHERE e.duration_ms IS NOT NULL) AS avg_lat_ms,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY e.duration_ms) FILTER (WHERE e.duration_ms IS NOT NULL) AS p95_lat_ms,
                    count(*) FILTER (WHERE e.duration_ms IS NOT NULL) AS lat_samples,
                    bool_or(e.is_demo_scenario) AS has_demo
                FROM operational_analytics_events e
                WHERE {ev_where}
                """,
                tuple(ev_params),
            )
            ev_row = cur.fetchone() or {}
            kb_total = int(ev_row.get("kb_total") or 0)
            kb_answered = int(ev_row.get("kb_answered") or 0)
            kb_clarify = int(ev_row.get("kb_clarify") or 0)
            kb_escalated = int(ev_row.get("kb_escalated") or 0)
            kb_safety = int(ev_row.get("kb_safety") or 0)
            nlu_total = int(ev_row.get("nlu_total") or 0)
            nlu_fallback = int(ev_row.get("nlu_fallback") or 0)
            overall_avg_lat = round(float(ev_row["avg_lat_ms"]), 1) if ev_row.get("avg_lat_ms") is not None else None
            overall_p95_lat = round(float(ev_row["p95_lat_ms"]), 1) if ev_row.get("p95_lat_ms") is not None else None
            lat_samples = int(ev_row.get("lat_samples") or 0)
            has_demo = bool(ev_row.get("has_demo"))

            cur.execute(
                f"""
                SELECT e.language_code, count(*) AS cnt
                FROM operational_analytics_events e
                WHERE {ev_where}
                GROUP BY e.language_code
                ORDER BY cnt DESC, e.language_code ASC
                """,
                tuple(ev_params),
            )
            lang_dist = {r["language_code"]: int(r["cnt"]) for r in cur.fetchall()}

            cur.execute(
                f"""
                SELECT
                    e.provider_id,
                    count(*) AS total_events,
                    count(*) FILTER (WHERE e.outcome IN ('success', 'answered', 'completed')) AS success_events,
                    count(*) FILTER (WHERE e.outcome IN ('fallback', 'timeout', 'error', 'rejected')) AS fallback_or_error_events,
                    avg(e.duration_ms) FILTER (WHERE e.duration_ms IS NOT NULL) AS avg_latency_ms,
                    percentile_cont(0.95) WITHIN GROUP (ORDER BY e.duration_ms) FILTER (WHERE e.duration_ms IS NOT NULL) AS p95_latency_ms,
                    count(*) FILTER (WHERE e.duration_ms IS NOT NULL) AS latency_sample_count
                FROM operational_analytics_events e
                WHERE {ev_where}
                GROUP BY e.provider_id
                ORDER BY total_events DESC, e.provider_id ASC
                """,
                tuple(ev_params),
            )
            provider_perf = [
                ProviderPerformanceItem(
                    provider_id=r["provider_id"],
                    total_events=int(r["total_events"]),
                    success_events=int(r["success_events"]),
                    fallback_or_error_events=int(r["fallback_or_error_events"]),
                    avg_latency_ms=round(float(r["avg_latency_ms"]), 1) if r.get("avg_latency_ms") is not None else None,
                    p95_latency_ms=round(float(r["p95_latency_ms"]), 1) if r.get("p95_latency_ms") is not None else None,
                    latency_sample_count=int(r["latency_sample_count"]),
                )
                for r in cur.fetchall()
            ]

    terminal_recovery_denom = recovered_ops + recovery_unresolved_ops
    auto_summary = AutomationEffectivenessSummary(
        total_classified_conversations=total_convs,
        verified_autonomous_completion=auto_verified,
        staff_assisted_completion=staff_assisted,
        human_handoff=human_handoff,
        unresolved_request=unresolved_req,
        abandoned_or_expired=abandoned_exp,
        unclassified=unclassified,
        verified_autonomous_rate=_safe_rate(auto_verified, total_convs),
        methodology_note=(
            "A conversation is counted as Verified Autonomous Completion ONLY when it has >=1 "
            "server-verified protected action and zero human handoff/callback escalations. "
            "Unclassified active sessions and conversations without handoffs are NEVER assumed successful."
        ),
    )

    definitions = [
        OperationalMetricDefinition(
            metric_key="verified_operation_success_rate",
            label="Verified Operation Success Rate",
            numerator="COUNT(DISTINCT operation_id) where verified_actions.status = 'verified'",
            denominator="COUNT(DISTINCT operation_id) across all protected action requests in window",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Pending/uncertain operations are included in denominator and excluded from numerator.",
            sample_count=total_ops,
        ),
        OperationalMetricDefinition(
            metric_key="verified_booking_conversion_rate",
            label="Verified Booking Conversion Rate",
            numerator="COUNT(DISTINCT operation_id) where action_type='book_appointment' AND status='verified'",
            denominator="COUNT(DISTINCT operation_id) where action_type='book_appointment'",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Deduplicated by operation_id; idempotent retries do not inflate requests or successes.",
            sample_count=booking_reqs,
        ),
        OperationalMetricDefinition(
            metric_key="recovery_success_rate",
            label="Autonomous Recovery Success Rate",
            numerator="COUNT(DISTINCT operation_id) where recovery_status='recovered'",
            denominator="Recovered + Escalated/Failed recovery operations",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Returns null ('Insufficient data') when no terminal recovery operations exist.",
            sample_count=terminal_recovery_denom,
        ),
        OperationalMetricDefinition(
            metric_key="callback_completion_rate",
            label="Callback Completion Rate",
            numerator="COUNT(callback_requests) where status='completed'",
            denominator="COUNT(callback_requests) created in window",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Clinic-scoped synthetic callback requests; expired windows tracked separately.",
            sample_count=cb_total,
        ),
        OperationalMetricDefinition(
            metric_key="knowledge_answer_rate",
            label="Hospital Knowledge Grounded Answer Rate",
            numerator="COUNT(operational_analytics_events) where category='knowledge_query' AND outcome='answered'",
            denominator="COUNT(operational_analytics_events) where category='knowledge_query'",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Clinical safety overrides and unknown escalations are counted in denominator, not answered.",
            sample_count=kb_total,
        ),
        OperationalMetricDefinition(
            metric_key="nlu_fallback_rate",
            label="NLU Deterministic Fallback Rate",
            numerator="COUNT(operational_analytics_events) where category='nlu_inference' AND (provider='deterministic_fallback' OR outcome='fallback')",
            denominator="COUNT(operational_analytics_events) where category='nlu_inference'",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Measured only from server-recorded NLU inference events.",
            sample_count=nlu_total,
        ),
        OperationalMetricDefinition(
            metric_key="verified_autonomous_rate",
            label="Verified Autonomous Completion Rate",
            numerator="Conversations with >=1 verified_actions.status='verified' AND zero handoff/callback tickets",
            denominator="Total recorded conversations in authorized clinic scope & window",
            time_boundary=f"{d_from_str} to {d_to_str} (Asia/Kolkata)",
            inclusion_criteria="Excludes unverified, abandoned, expired, and unclassified sessions from numerator.",
            sample_count=total_convs,
        ),
    ]

    return OperationalAnalyticsResponse(
        scope_mode=actor.scope_mode,
        effective_clinic_id=eff_clinic,
        date_from_ist=d_from_str,
        date_to_ist=d_to_str,
        timezone_display="Asia/Kolkata",
        synthetic_data_notice=(
            "Synthetic demo & test-generated operational data only. Does not represent real hospital "
            "patient volume, clinical outcomes, or commercial adoption."
        ),
        contains_demo_scenarios=has_demo,
        refreshed_at_ist=_fmt_ist(now_utc),
        total_recorded_conversations=total_convs,
        total_protected_action_requests=total_ops,
        verified_successful_operations=verified_ops,
        failed_and_rejected_operations=failed_rejected_ops,
        pending_and_uncertain_operations=pending_uncertain_ops,
        recovered_operations=recovered_ops,
        verified_operation_success_rate=_safe_rate(verified_ops, total_ops),
        recovery_success_rate=_safe_rate(recovered_ops, terminal_recovery_denom),
        booking_requests=booking_reqs,
        verified_bookings=booking_verified,
        verified_booking_conversion_rate=_safe_rate(booking_verified, booking_reqs),
        verified_reschedules=reschedule_verified,
        verified_cancellations=cancel_verified,
        appointment_outcome_distribution=appt_dist,
        handoff_request_volume=handoff_total,
        handoff_status_distribution=handoff_dist,
        avg_handoff_ack_seconds=avg_ack_sec,
        handoff_ack_sample_count=ack_samples,
        avg_handoff_resolution_seconds=avg_res_sec,
        handoff_resolution_sample_count=res_samples,
        urgent_handoff_sla_breaches=urgent_sla_breaches,
        callback_request_volume=cb_total,
        callback_completed_count=cb_completed,
        callback_completion_rate=_safe_rate(cb_completed, cb_total),
        expired_callback_windows=cb_expired,
        callback_status_distribution=cb_dist,
        lab_report_total=lab_total,
        lab_report_status_distribution=lab_dist,
        knowledge_query_volume=kb_total,
        knowledge_answered_count=kb_answered,
        knowledge_clarification_count=kb_clarify,
        knowledge_escalated_count=kb_escalated,
        knowledge_safety_blocked_count=kb_safety,
        knowledge_answer_rate=_safe_rate(kb_answered, kb_total),
        language_usage_distribution=lang_dist,
        provider_performance=provider_perf,
        nlu_fallback_count=nlu_fallback,
        nlu_fallback_rate=_safe_rate(nlu_fallback, nlu_total),
        overall_avg_response_latency_ms=overall_avg_lat,
        overall_p95_response_latency_ms=overall_p95_lat,
        latency_sample_count=lat_samples,
        automation_effectiveness=auto_summary,
        daily_operation_trends=daily_trends,
        metric_definitions=definitions,
        unsupported_metrics=list(UNSUPPORTED_METRICS_DISCLOSURE),
    )
