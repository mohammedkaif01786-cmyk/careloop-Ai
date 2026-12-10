"""Database-derived operational analytics, appointments, recovery history, workload, and audit logs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.schemas.staff import (
    MetricDefinition,
    RecoveryAttemptEvent,
    StaffAnalyticsResponse,
    StaffAppointmentItem,
    StaffAppointmentListResponse,
    StaffAuditListResponse,
    StaffDashboardSummaryResponse,
    StaffRecoveryDetailResponse,
    StaffRecoveryListResponse,
    StaffRecoveryOperationSummary,
    StaffWorkloadItem,
    StaffWorkloadResponse,
)
from app.services.availability_service import format_ist_range
from app.services.sla_service import get_sla_policy_snapshot, get_sla_summary_counts
from app.services.staff_auth_service import principal_to_profile

METRIC_DEFINITIONS: List[MetricDefinition] = [
    MetricDefinition(
        name="verified_bookings",
        numerator="COUNT(appointments) where status IN ('confirmed', 'checked_in', 'completed') and linked operation is verified (or seeded)",
        denominator="Absolute count within clinic scope and date filter",
        eligible_population="Confirmed/checked-in/completed appointments in scoped clinic(s)",
        date_field="appointments.created_at (Asia/Kolkata bucket)",
        notes="Excludes rejected or uncommitted proposals.",
    ),
    MetricDefinition(
        name="recovery_success_rate",
        numerator="COUNT(verified_actions) where recovery_status = 'recovered'",
        denominator="COUNT(verified_actions) where recovery_status IN ('recovered', 'escalated', 'terminal_failed')",
        eligible_population="Completed recovery lifecycle outcomes (pending/scheduled/in_progress excluded from denominator)",
        date_field="verified_actions.created_at",
        notes="Returns null when denominator is 0 instead of reporting a misleading 0%.",
    ),
    MetricDefinition(
        name="avg_recovery_duration_seconds",
        numerator="SUM(EXTRACT(EPOCH FROM recovery_completed_at - created_at)) for recovered operations",
        denominator="COUNT(recovered operations with valid non-null timestamps)",
        eligible_population="Recovered verified_actions only",
        date_field="verified_actions.recovery_completed_at",
        notes="Returns null when no valid recovered records exist.",
    ),
    MetricDefinition(
        name="avg_acknowledgement_duration_seconds",
        numerator="SUM(EXTRACT(EPOCH FROM acknowledged_at - created_at))",
        denominator="COUNT(handoff_tickets where acknowledged_at >= created_at)",
        eligible_population="Acknowledged, in-progress, or resolved handoff tickets",
        date_field="handoff_tickets.acknowledged_at",
        notes="Anchored strictly to handoff_tickets.created_at; null when unacknowledged.",
    ),
    MetricDefinition(
        name="avg_resolution_duration_seconds",
        numerator="SUM(EXTRACT(EPOCH FROM resolved_at - created_at))",
        denominator="COUNT(handoff_tickets where resolved_at >= created_at)",
        eligible_population="Resolved handoff tickets only",
        date_field="handoff_tickets.resolved_at",
        notes="Returns null when 0 resolved tickets exist.",
    ),
]


def list_staff_appointments(
    *,
    staff: StaffPrincipal,
    specialty: Optional[str] = None,
    appt_status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    search: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
) -> StaffAppointmentListResponse:
    """List verified/confirmed appointments scoped strictly by authorized clinic."""
    clauses = ["1=1"]
    params: List[Any] = []
    if staff.clinic_id is not None:
        clauses.append("a.clinic_id = %s")
        params.append(str(staff.clinic_id))
    if specialty:
        clauses.append("lower(a.specialty) = lower(%s)")
        params.append(specialty.strip())
    if appt_status:
        clauses.append("a.status = %s")
        params.append(appt_status.strip())
    if date_from:
        clauses.append("a.slot_start >= %s")
        params.append(date_from)
    if date_to:
        clauses.append("a.slot_start <= %s")
        params.append(date_to)
    if search and search.strip():
        q = f"%{search.strip()}%"
        clauses.append("(p.mrn ILIKE %s OR p.full_name ILIKE %s OR a.id::text ILIKE %s OR a.operation_id::text ILIKE %s)")
        params.extend([q, q, q, q])

    where_sql = " AND ".join(clauses)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT count(*) AS cnt
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                WHERE {where_sql}
                """,
                params,
            )
            total = int((cur.fetchone() or {}).get("cnt") or 0)

            cur.execute(
                f"""
                SELECT a.id AS appointment_id, a.operation_id, a.patient_id, p.mrn AS patient_mrn,
                       p.full_name AS patient_name, a.specialty, a.provider_id,
                       pr.full_name AS provider_name, a.clinic_id, c.name AS clinic_name,
                       a.schedule_slot_id, a.slot_start AS slot_start_utc,
                       a.slot_end AS slot_end_utc, a.status,
                       coalesce(a.attendance_status, 'scheduled') AS attendance_status,
                       a.consultation_completed_at, a.followup_id,
                       a.reason, a.created_at,
                       coalesce(va.recovery_status = 'recovered', false) AS recovered_by_worker
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                JOIN providers pr ON pr.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                LEFT JOIN verified_actions va ON va.operation_id = a.operation_id
                WHERE {where_sql}
                ORDER BY a.slot_start ASC
                LIMIT %s OFFSET %s
                """,
                [*params, limit, offset],
            )
            rows = cur.fetchall()

    items: List[StaffAppointmentItem] = []
    for r in rows:
        s_ist, _, _ = format_ist_range(
            r["slot_start_utc"].astimezone(timezone.utc),
            r["slot_end_utc"].astimezone(timezone.utc),
        )
        items.append(
            StaffAppointmentItem(
                appointment_id=r["appointment_id"],
                operation_id=r["operation_id"],
                patient_id=r["patient_id"],
                patient_mrn=r["patient_mrn"],
                patient_name=r["patient_name"],
                specialty=r["specialty"],
                provider_id=r["provider_id"],
                provider_name=r["provider_name"],
                clinic_id=r["clinic_id"],
                clinic_name=r["clinic_name"],
                schedule_slot_id=r["schedule_slot_id"],
                slot_start_utc=r["slot_start_utc"],
                slot_end_utc=r["slot_end_utc"],
                slot_start_ist=s_ist,
                status=r["status"],
                attendance_status=r.get("attendance_status") or "scheduled",
                consultation_completed_at=r.get("consultation_completed_at"),
                followup_id=r.get("followup_id"),
                reason=r["reason"],
                recovered_by_worker=bool(r["recovered_by_worker"]),
                created_at=r["created_at"],
            )
        )
    return StaffAppointmentListResponse(total=total, limit=limit, offset=offset, items=items)


def get_staff_appointment_detail(
    *,
    staff: StaffPrincipal,
    appointment_id: UUID,
) -> StaffAppointmentItem:
    """Fetch a single authorized appointment with strict hospital/clinic IDOR check."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.id AS appointment_id, a.operation_id, a.patient_id, p.mrn AS patient_mrn,
                       p.full_name AS patient_name, a.specialty, a.provider_id,
                       pr.full_name AS provider_name, a.clinic_id, c.name AS clinic_name,
                       a.schedule_slot_id, a.slot_start AS slot_start_utc,
                       a.slot_end AS slot_end_utc, a.status,
                       coalesce(a.attendance_status, 'scheduled') AS attendance_status,
                       a.consultation_completed_at, a.followup_id,
                       a.reason, a.created_at,
                       coalesce(va.recovery_status = 'recovered', false) AS recovered_by_worker
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                JOIN providers pr ON pr.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                LEFT JOIN verified_actions va ON va.operation_id = a.operation_id
                WHERE a.id = %s
                """,
                (str(appointment_id),),
            )
            r = cur.fetchone()
    if r is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "appointment_not_found", "message": "Appointment not found."},
        )
    enforce_clinic_scope(staff, r["clinic_id"])
    s_ist, _, _ = format_ist_range(
        r["slot_start_utc"].astimezone(timezone.utc),
        r["slot_end_utc"].astimezone(timezone.utc),
    )
    return StaffAppointmentItem(
        appointment_id=r["appointment_id"],
        operation_id=r["operation_id"],
        patient_mrn=r["patient_mrn"],
        patient_name=r["patient_name"],
        specialty=r["specialty"],
        provider_id=r["provider_id"],
        provider_name=r["provider_name"],
        clinic_id=r["clinic_id"],
        clinic_name=r["clinic_name"],
        schedule_slot_id=r["schedule_slot_id"],
        slot_start_utc=r["slot_start_utc"],
        slot_end_utc=r["slot_end_utc"],
        slot_start_ist=s_ist,
        status=r["status"],
        reason=r["reason"],
        recovered_by_worker=bool(r["recovered_by_worker"]),
        created_at=r["created_at"],
    )


def list_staff_recoveries(
    *,
    staff: StaffPrincipal,
    recovery_status: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 25,
    offset: int = 0,
) -> StaffRecoveryListResponse:
    """List recovery operations filtered by authorized clinic scope and recovery status."""
    clauses = ["va.action_type = 'book_appointment'"]
    params: List[Any] = []
    if staff.clinic_id is not None:
        clauses.append("(va.normalized_payload->>'clinic_id')::uuid = %s")
        params.append(str(staff.clinic_id))
    if recovery_status:
        clauses.append("va.recovery_status = %s")
        params.append(recovery_status.strip())
    if search and search.strip():
        q = f"%{search.strip()}%"
        clauses.append("(va.operation_id::text ILIKE %s OR coalesce(va.last_failure_code, '') ILIKE %s)")
        params.extend([q, q])

    where_sql = " AND ".join(clauses)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) AS cnt FROM verified_actions va WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)

            cur.execute(
                f"""
                SELECT va.operation_id, va.session_id,
                       (va.normalized_payload->>'clinic_id')::uuid AS clinic_id,
                       va.status AS action_status, va.recovery_status, va.recovery_eligible,
                       va.recovery_attempts, va.lease_epoch, va.locked_by_worker, va.locked_until,
                       va.next_recovery_at, va.last_recovery_attempt_at, va.recovery_completed_at,
                       va.last_failure_code, va.requires_staff_escalation, va.escalation_reason,
                       va.handoff_ticket_id, va.resulting_appointment_id, va.created_at
                FROM verified_actions va
                WHERE {where_sql}
                ORDER BY va.created_at DESC
                LIMIT %s OFFSET %s
                """,
                [*params, limit, offset],
            )
            items = [StaffRecoveryOperationSummary(**dict(r)) for r in cur.fetchall()]
    return StaffRecoveryListResponse(total=total, limit=limit, offset=offset, items=items)


def get_staff_recovery_detail(
    *,
    staff: StaffPrincipal,
    operation_id: UUID,
) -> StaffRecoveryDetailResponse:
    """Inspect single recovery operation + related appointment + attempt/audit timeline."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT va.operation_id, va.session_id,
                       (va.normalized_payload->>'clinic_id')::uuid AS clinic_id,
                       va.status AS action_status, va.recovery_status, va.recovery_eligible,
                       va.recovery_attempts, va.lease_epoch, va.locked_by_worker, va.locked_until,
                       va.next_recovery_at, va.last_recovery_attempt_at, va.recovery_completed_at,
                       va.last_failure_code, va.requires_staff_escalation, va.escalation_reason,
                       va.handoff_ticket_id, va.resulting_appointment_id, va.created_at
                FROM verified_actions va
                WHERE va.operation_id = %s
                """,
                (str(operation_id),),
            )
            op_row = cur.fetchone()
            if op_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "operation_not_found", "message": "Operation not found."},
                )
            enforce_clinic_scope(staff, op_row.get("clinic_id"))

            appt_item: Optional[StaffAppointmentItem] = None
            cur.execute(
                """
                SELECT a.id AS appointment_id, a.operation_id, p.mrn AS patient_mrn,
                       p.full_name AS patient_name, a.specialty, a.provider_id,
                       pr.full_name AS provider_name, a.clinic_id, c.name AS clinic_name,
                       a.schedule_slot_id, a.slot_start AS slot_start_utc,
                       a.slot_end AS slot_end_utc, a.status, a.reason, a.created_at,
                       coalesce(%s = 'recovered', false) AS recovered_by_worker
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                JOIN providers pr ON pr.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.operation_id = %s
                """,
                (op_row["recovery_status"], str(operation_id)),
            )
            ar = cur.fetchone()
            if ar is not None:
                s_ist, _, _ = format_ist_range(
                    ar["slot_start_utc"].astimezone(timezone.utc),
                    ar["slot_end_utc"].astimezone(timezone.utc),
                )
                appt_item = StaffAppointmentItem(**{**dict(ar), "slot_start_ist": s_ist})

            cur.execute(
                """
                SELECT id AS event_id, actor_type, actor_id, action,
                       previous_state, new_state, reason, metadata, created_at
                FROM audit_events
                WHERE operation_id = %s
                   OR entity_id = %s
                   OR metadata->>'operation_id' = %s
                ORDER BY created_at ASC
                """,
                (str(operation_id), str(operation_id), str(operation_id)),
            )
            history = [RecoveryAttemptEvent(**dict(r)) for r in cur.fetchall()]

    return StaffRecoveryDetailResponse(
        operation=StaffRecoveryOperationSummary(**dict(op_row)),
        appointment=appt_item,
        attempt_history=history,
    )


def get_staff_workload(*, staff: StaffPrincipal) -> StaffWorkloadResponse:
    """Compute real database-derived staff workload within authorized clinic scope."""
    clinic_filter = "AND sp.clinic_id = %s" if staff.clinic_id is not None else ""
    params: List[Any] = [str(staff.clinic_id)] if staff.clinic_id is not None else []
    if "view_workload" not in staff.permissions:
        clinic_filter += " AND sp.user_id = %s"
        params.append(str(staff.user_id))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT sp.user_id, sp.full_name, sp.role, sp.clinic_id, sp.is_active,
                       count(ht.id) FILTER (WHERE ht.status IN ('acknowledged', 'in_progress', 'resolved')) AS assigned_count,
                       count(ht.id) FILTER (WHERE ht.status = 'in_progress') AS active_count,
                       count(ht.id) FILTER (WHERE ht.status IN ('acknowledged', 'in_progress')) AS unresolved_count,
                       count(ht.id) FILTER (
                           WHERE ht.status IN ('acknowledged', 'in_progress')
                             AND coalesce(ht.resolution_sla_due_at, ht.sla_due_at) < now()
                       ) AS overdue_assigned_count,
                       count(ht.id) FILTER (
                           WHERE ht.status = 'resolved'
                             AND ht.resolved_at >= now() - interval '24 hours'
                       ) AS recently_resolved_count
                FROM staff_profiles sp
                LEFT JOIN handoff_tickets ht ON ht.assigned_staff_id = sp.user_id
                WHERE 1=1 {clinic_filter}
                GROUP BY sp.user_id, sp.full_name, sp.role, sp.clinic_id, sp.is_active
                ORDER BY unresolved_count DESC, sp.full_name ASC
                """,
                params,
            )
            members = [StaffWorkloadItem(**dict(r)) for r in cur.fetchall()]

    return StaffWorkloadResponse(scope_mode=staff.scope_mode, staff_members=members)


def get_staff_analytics(
    *,
    staff: StaffPrincipal,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    include_synthetic_test_records: bool = False,
) -> StaffAnalyticsResponse:
    """Database-derived operational metrics with explicit denominators, null on empty, and scope filters."""
    appt_clauses = ["a.status IN ('confirmed', 'checked_in', 'completed')"]
    appt_params: List[Any] = []
    va_clauses = ["va.action_type = 'book_appointment'"]
    va_params: List[Any] = []
    ht_clauses = ["1=1"]
    ht_params: List[Any] = []

    if staff.clinic_id is not None:
        appt_clauses.append("a.clinic_id = %s")
        appt_params.append(str(staff.clinic_id))
        va_clauses.append("(va.normalized_payload->>'clinic_id')::uuid = %s")
        va_params.append(str(staff.clinic_id))
        ht_clauses.append("ht.clinic_id = %s")
        ht_params.append(str(staff.clinic_id))

    if not include_synthetic_test_records:
        # Exclude obvious ephemeral unit/integration test subjects while preserving demo records
        appt_clauses.append("p.full_name NOT LIKE 'Test Synth %%'")
        va_clauses.append(
            "NOT EXISTS (SELECT 1 FROM conversation_sessions cs JOIN patients p ON p.id = cs.patient_id "
            "WHERE cs.id = va.session_id AND p.full_name LIKE 'Test Synth %%')"
        )
        ht_clauses.append(
            "NOT EXISTS (SELECT 1 FROM patients p WHERE p.id = ht.patient_id AND p.full_name LIKE 'Test Synth %%')"
        )

    if date_from:
        appt_clauses.append("a.created_at >= %s")
        appt_params.append(date_from)
        va_clauses.append("va.created_at >= %s")
        va_params.append(date_from)
        ht_clauses.append("ht.created_at >= %s")
        ht_params.append(date_from)
    if date_to:
        appt_clauses.append("a.created_at <= %s")
        appt_params.append(date_to)
        va_clauses.append("va.created_at <= %s")
        va_params.append(date_to)
        ht_clauses.append("ht.created_at <= %s")
        ht_params.append(date_to)

    appt_where = " AND ".join(appt_clauses)
    va_where = " AND ".join(va_clauses)
    ht_where = " AND ".join(ht_clauses)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # 1. Appointments count + department distribution + daily activity (Asia/Kolkata)
            cur.execute(
                f"""
                SELECT a.specialty, count(*) AS cnt
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                WHERE {appt_where}
                GROUP BY a.specialty
                ORDER BY cnt DESC, a.specialty ASC
                """,
                appt_params,
            )
            dept_dist = {r["specialty"]: int(r["cnt"]) for r in cur.fetchall()}
            verified_bookings = sum(dept_dist.values())

            cur.execute(
                f"""
                SELECT to_char(timezone('Asia/Kolkata', a.created_at), 'YYYY-MM-DD') AS day_ist,
                       count(*) AS bookings_count
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                WHERE {appt_where}
                GROUP BY 1
                ORDER BY 1 DESC
                LIMIT 14
                """,
                appt_params,
            )
            daily_activity = [{"date_ist": r["day_ist"], "verified_bookings": int(r["bookings_count"])} for r in cur.fetchall()]

            # 2. Recovery operations metrics
            cur.execute(
                f"""
                SELECT
                    count(*) FILTER (
                        WHERE va.recovery_status IN ('pending', 'scheduled', 'in_progress')
                           OR va.status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown')
                    ) AS pending_rec,
                    count(*) FILTER (WHERE va.recovery_status = 'recovered') AS recovered_rec,
                    count(*) FILTER (WHERE va.recovery_status IN ('escalated', 'terminal_failed')) AS unresolved_rec,
                    avg(EXTRACT(EPOCH FROM (va.recovery_completed_at - va.created_at)))
                        FILTER (
                            WHERE va.recovery_status = 'recovered'
                              AND va.recovery_completed_at IS NOT NULL
                              AND va.recovery_completed_at >= va.created_at
                        ) AS avg_rec_sec
                FROM verified_actions va
                WHERE {va_where}
                """,
                va_params,
            )
            vr = cur.fetchone() or {}
            pending_rec = int(vr.get("pending_rec") or 0)
            recovered_rec = int(vr.get("recovered_rec") or 0)
            unresolved_rec = int(vr.get("unresolved_rec") or 0)
            denom = recovered_rec + unresolved_rec
            rec_rate = round(recovered_rec / denom, 4) if denom > 0 else None
            avg_rec_sec = round(float(vr["avg_rec_sec"]), 2) if vr.get("avg_rec_sec") is not None else None

            cur.execute(
                f"""
                SELECT va.recovery_attempts::text AS att, count(*) AS cnt
                FROM verified_actions va
                WHERE {va_where} AND (va.recovery_attempts > 0 OR va.recovery_status <> 'none')
                GROUP BY va.recovery_attempts
                ORDER BY va.recovery_attempts ASC
                """,
                va_params,
            )
            attempt_dist = {r["att"]: int(r["cnt"]) for r in cur.fetchall()}

            cur.execute(
                f"""
                SELECT coalesce(va.last_failure_code, 'none') AS code, count(*) AS cnt
                FROM verified_actions va
                WHERE {va_where} AND va.last_failure_code IS NOT NULL
                GROUP BY 1
                ORDER BY cnt DESC
                """,
                va_params,
            )
            failure_cats = {r["code"]: int(r["cnt"]) for r in cur.fetchall()}

            cur.execute(
                f"""
                SELECT coalesce(va.escalation_reason, 'unspecified') AS reason, count(*) AS cnt
                FROM verified_actions va
                WHERE {va_where} AND va.requires_staff_escalation = true
                GROUP BY 1
                ORDER BY cnt DESC
                """,
                va_params,
            )
            esc_reasons = {r["reason"]: int(r["cnt"]) for r in cur.fetchall()}

            # 3. Handoff counts + ack/resolution durations
            cur.execute(
                f"""
                SELECT
                    count(*) FILTER (WHERE ht.status = 'open') AS pending_ht,
                    count(*) FILTER (WHERE ht.status = 'acknowledged') AS ack_ht,
                    count(*) FILTER (WHERE ht.status = 'in_progress') AS in_prog_ht,
                    count(*) FILTER (WHERE ht.status = 'resolved') AS resolved_ht,
                    count(*) FILTER (
                        WHERE ht.status IN ('open', 'acknowledged', 'in_progress')
                          AND coalesce(ht.resolution_sla_due_at, ht.sla_due_at) < now()
                    ) AS overdue_ht,
                    avg(EXTRACT(EPOCH FROM (ht.acknowledged_at - ht.created_at)))
                        FILTER (WHERE ht.acknowledged_at IS NOT NULL AND ht.acknowledged_at >= ht.created_at) AS avg_ack_sec,
                    avg(EXTRACT(EPOCH FROM (ht.resolved_at - ht.created_at)))
                        FILTER (WHERE ht.resolved_at IS NOT NULL AND ht.resolved_at >= ht.created_at) AS avg_res_sec
                FROM handoff_tickets ht
                WHERE {ht_where}
                """,
                ht_params,
            )
            hr = cur.fetchone() or {}

    return StaffAnalyticsResponse(
        date_from=date_from,
        date_to=date_to,
        include_synthetic_test_records=include_synthetic_test_records,
        verified_bookings=verified_bookings,
        department_distribution=dept_dist,
        pending_recovery_operations=pending_rec,
        successfully_recovered_operations=recovered_rec,
        unresolved_operations=unresolved_rec,
        recovery_success_rate=rec_rate,
        avg_recovery_duration_seconds=avg_rec_sec,
        attempt_distribution=attempt_dist,
        failure_categories=failure_cats,
        escalation_reasons=esc_reasons,
        pending_handoffs=int(hr.get("pending_ht") or 0),
        acknowledged_handoffs=int(hr.get("ack_ht") or 0),
        in_progress_handoffs=int(hr.get("in_prog_ht") or 0),
        resolved_handoffs=int(hr.get("resolved_ht") or 0),
        overdue_handoffs=int(hr.get("overdue_ht") or 0),
        avg_acknowledgement_duration_seconds=(
            round(float(hr["avg_ack_sec"]), 2) if hr.get("avg_ack_sec") is not None else None
        ),
        avg_resolution_duration_seconds=(
            round(float(hr["avg_res_sec"]), 2) if hr.get("avg_res_sec") is not None else None
        ),
        daily_activity=daily_activity,
        metric_definitions=METRIC_DEFINITIONS,
    )


def get_staff_dashboard_summary(*, staff: StaffPrincipal) -> StaffDashboardSummaryResponse:
    """Role & clinic-scoped executive summary reusing exact DB analytics."""
    analytics = get_staff_analytics(staff=staff, include_synthetic_test_records=True)
    sla_counts = get_sla_summary_counts(staff.clinic_id)
    return StaffDashboardSummaryResponse(
        staff=principal_to_profile(staff),
        verified_bookings=analytics.verified_bookings,
        pending_recoveries=analytics.pending_recovery_operations,
        recovered_operations=analytics.successfully_recovered_operations,
        escalated_unresolved_operations=analytics.unresolved_operations,
        pending_handoffs=analytics.pending_handoffs,
        acknowledged_handoffs=analytics.acknowledged_handoffs,
        in_progress_handoffs=analytics.in_progress_handoffs,
        resolved_handoffs=analytics.resolved_handoffs,
        overdue_handoffs=analytics.overdue_handoffs,
        sla_policy_summary={**get_sla_policy_snapshot(), **sla_counts},
    )


def list_staff_audit_events(
    *,
    staff: StaffPrincipal,
    entity_type: Optional[str] = None,
    action: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> StaffAuditListResponse:
    """Supervisor-only read of append-only accountability audit events."""
    clauses = ["1=1"]
    params: List[Any] = []
    if staff.clinic_id is not None:
        clauses.append("(clinic_id = %s OR clinic_id IS NULL)")
        params.append(str(staff.clinic_id))
    if entity_type:
        clauses.append("entity_type = %s")
        params.append(entity_type.strip())
    if action:
        clauses.append("action = %s")
        params.append(action.strip())

    where_sql = " AND ".join(clauses)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) AS cnt FROM audit_events WHERE {where_sql}", params)
            total = int((cur.fetchone() or {}).get("cnt") or 0)
            cur.execute(
                f"""
                SELECT id AS event_id, actor_type, actor_id, action,
                       previous_state, new_state, reason, metadata, created_at
                FROM audit_events
                WHERE {where_sql}
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                [*params, limit, offset],
            )
            items = [RecoveryAttemptEvent(**dict(r)) for r in cur.fetchall()]
    return StaffAuditListResponse(total=total, limit=limit, offset=offset, items=items)
