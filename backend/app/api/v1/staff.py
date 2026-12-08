"""Protected CareLoop AI Staff Operations REST API (`/api/v1/staff/...`)."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.core.security import enforce_request_size_limit
from app.core.staff_auth import (
    StaffPrincipal,
    require_staff_member,
    require_staff_permission,
)
from app.schemas.staff import (
    HandoffClaimAckRequest,
    HandoffEscalateRequest,
    HandoffProgressRequest,
    HandoffReassignRequest,
    HandoffResolveRequest,
    StaffAnalyticsResponse,
    StaffAppointmentItem,
    StaffAppointmentListResponse,
    StaffAuditListResponse,
    StaffAuthSessionResponse,
    StaffDashboardSummaryResponse,
    StaffHandoffDetailResponse,
    StaffHandoffListResponse,
    StaffHandoffTicketItem,
    StaffLoginRequest,
    StaffLogoutRequest,
    StaffProfileResponse,
    StaffRecoveryDetailResponse,
    StaffRecoveryListResponse,
    StaffRefreshRequest,
    StaffSlaSummaryResponse,
    StaffStatusUpdateRequest,
    StaffWorkloadResponse,
)
from app.services.sla_service import get_sla_policy_snapshot, get_sla_summary_counts
from app.services.staff_analytics_service import (
    get_staff_analytics,
    get_staff_appointment_detail,
    get_staff_dashboard_summary,
    get_staff_recovery_detail,
    get_staff_workload,
    list_staff_appointments,
    list_staff_audit_events,
    list_staff_recoveries,
)
from app.services.staff_auth_service import (
    login_staff_with_supabase,
    logout_staff_with_supabase,
    principal_to_profile,
    refresh_staff_session_with_supabase,
    set_staff_active_status,
)
from app.services.staff_handoff_service import (
    acknowledge_and_claim_handoff,
    escalate_handoff_by_staff,
    get_staff_handoff_detail,
    list_staff_handoffs,
    reassign_handoff,
    resolve_handoff,
    update_handoff_progress,
)

router = APIRouter(prefix="/staff", tags=["staff"])


# --- Authentication & Profile ---


@router.post(
    "/auth/login",
    response_model=StaffAuthSessionResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_login_endpoint(payload: StaffLoginRequest) -> StaffAuthSessionResponse:
    """Sign in via Supabase Auth and verify server-controlled staff_profiles membership."""
    return login_staff_with_supabase(email=payload.email, password=payload.password)


@router.post(
    "/auth/refresh",
    response_model=StaffAuthSessionResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_refresh_endpoint(payload: StaffRefreshRequest) -> StaffAuthSessionResponse:
    """Refresh Supabase staff token and re-validate current DB activation status & permissions."""
    return refresh_staff_session_with_supabase(refresh_token=payload.refresh_token)


@router.post("/auth/logout")
def staff_logout_endpoint(
    payload: StaffLogoutRequest,
    _staff: StaffPrincipal = Depends(require_staff_member),
    authorization: str = Header(..., alias="Authorization"),
) -> Dict[str, object]:
    """Revoke Supabase staff session cleanly."""
    token = authorization.split(" ", 1)[1].strip()
    return logout_staff_with_supabase(token, scope=payload.scope)


@router.get("/me", response_model=StaffProfileResponse)
def staff_me_endpoint(
    staff: StaffPrincipal = Depends(require_staff_member),
) -> StaffProfileResponse:
    """Return authenticated staff identity, clinic scope, and server-side permissions."""
    return principal_to_profile(staff)


@router.post(
    "/accounts/{user_id}/status",
    response_model=StaffProfileResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def update_staff_status_endpoint(
    user_id: UUID,
    payload: StaffStatusUpdateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("manage_staff_status")),
) -> StaffProfileResponse:
    """Supervisor/admin activation or deactivation of a staff account within clinic scope."""
    return set_staff_active_status(
        actor=staff,
        target_user_id=user_id,
        is_active=payload.is_active,
        reason=payload.reason,
    )


# --- Dashboard Summary & Appointments ---


@router.get("/dashboard/summary", response_model=StaffDashboardSummaryResponse)
def staff_dashboard_summary_endpoint(
    staff: StaffPrincipal = Depends(require_staff_member),
) -> StaffDashboardSummaryResponse:
    """Return scoped live summary metrics for the operations command centre."""
    return get_staff_dashboard_summary(staff=staff)


@router.get("/appointments", response_model=StaffAppointmentListResponse)
def list_appointments_endpoint(
    specialty: Optional[str] = Query(default=None, max_length=80),
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=30),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    staff: StaffPrincipal = Depends(require_staff_permission("view_appointments")),
) -> StaffAppointmentListResponse:
    """List verified/confirmed appointments with pagination and clinic isolation."""
    return list_staff_appointments(
        staff=staff,
        specialty=specialty,
        appt_status=status_filter,
        date_from=date_from,
        date_to=date_to,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/appointments/{appointment_id}", response_model=StaffAppointmentItem)
def get_appointment_detail_endpoint(
    appointment_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_appointments")),
) -> StaffAppointmentItem:
    """Return authorized single appointment record."""
    return get_staff_appointment_detail(staff=staff, appointment_id=appointment_id)


# --- Autonomous Recovery Monitoring ---


@router.get("/recoveries", response_model=StaffRecoveryListResponse)
def list_recoveries_endpoint(
    recovery_status: Optional[str] = Query(default=None, max_length=40),
    search: Optional[str] = Query(default=None, max_length=120),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    staff: StaffPrincipal = Depends(require_staff_permission("view_recoveries")),
) -> StaffRecoveryListResponse:
    """Supervisor view of autonomous recovery operations."""
    return list_staff_recoveries(
        staff=staff,
        recovery_status=recovery_status,
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/recoveries/{operation_id}", response_model=StaffRecoveryDetailResponse)
def get_recovery_detail_endpoint(
    operation_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_recoveries")),
) -> StaffRecoveryDetailResponse:
    """Inspect single recovery operation with linked appointment and redacted attempt timeline."""
    return get_staff_recovery_detail(staff=staff, operation_id=operation_id)


# --- Accountable Human Handoff Queue ---


@router.get("/handoffs", response_model=StaffHandoffListResponse)
def list_handoffs_endpoint(
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=30),
    priority: Optional[str] = Query(default=None, max_length=20),
    queue: Optional[str] = Query(default=None, max_length=60),
    assigned_to_me: bool = Query(default=False),
    overdue_only: bool = Query(default=False),
    search: Optional[str] = Query(default=None, max_length=120),
    sort_by: str = Query(default="smart", pattern="^(smart|sla_due_at|created_at|priority)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    staff: StaffPrincipal = Depends(require_staff_permission("view_handoffs")),
) -> StaffHandoffListResponse:
    """List prioritized handoff requests filtered by role, clinic, and queue permissions."""
    return list_staff_handoffs(
        staff=staff,
        status_filter=status_filter,
        priority_filter=priority,
        queue_filter=queue,
        assigned_to_me=assigned_to_me,
        overdue_only=overdue_only,
        search=search,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )


@router.get("/handoffs/{ticket_id}", response_model=StaffHandoffDetailResponse)
def get_handoff_detail_endpoint(
    ticket_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_handoffs")),
) -> StaffHandoffDetailResponse:
    """Return handoff ticket details, ownership history, and linked recovery operation."""
    return get_staff_handoff_detail(staff=staff, ticket_id=ticket_id)


@router.post(
    "/handoffs/{ticket_id}/acknowledge",
    response_model=StaffHandoffTicketItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def acknowledge_handoff_endpoint(
    ticket_id: UUID,
    payload: HandoffClaimAckRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("claim_acknowledge_handoff")),
) -> StaffHandoffTicketItem:
    """Atomically acknowledge and claim ownership of a pending handoff ticket."""
    return acknowledge_and_claim_handoff(
        staff=staff,
        ticket_id=ticket_id,
        expected_version=payload.expected_version,
        note=payload.note,
    )


@router.post(
    "/handoffs/{ticket_id}/progress",
    response_model=StaffHandoffTicketItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def progress_handoff_endpoint(
    ticket_id: UUID,
    payload: HandoffProgressRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("manage_owned_handoff")),
) -> StaffHandoffTicketItem:
    """Transition an acknowledged handoff ticket to in_progress or record handling notes."""
    return update_handoff_progress(
        staff=staff,
        ticket_id=ticket_id,
        progress_note=payload.progress_note,
        expected_version=payload.expected_version,
    )


@router.post(
    "/handoffs/{ticket_id}/reassign",
    response_model=StaffHandoffTicketItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def reassign_handoff_endpoint(
    ticket_id: UUID,
    payload: HandoffReassignRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("reassign_handoff")),
) -> StaffHandoffTicketItem:
    """Supervisor-controlled ownership transfer preserving acknowledgement & audit history."""
    return reassign_handoff(
        actor=staff,
        ticket_id=ticket_id,
        target_staff_id=payload.target_staff_id,
        reason=payload.reason,
        expected_version=payload.expected_version,
    )


@router.post(
    "/handoffs/{ticket_id}/resolve",
    response_model=StaffHandoffTicketItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def resolve_handoff_endpoint(
    ticket_id: UUID,
    payload: HandoffResolveRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("resolve_owned_handoff")),
) -> StaffHandoffTicketItem:
    """Resolve an acknowledged/in-progress ticket with meaningful notes (does not verify bookings)."""
    return resolve_handoff(
        staff=staff,
        ticket_id=ticket_id,
        resolution_notes=payload.resolution_notes,
        expected_version=payload.expected_version,
    )


@router.post(
    "/handoffs/{ticket_id}/escalate",
    response_model=StaffHandoffTicketItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def escalate_handoff_endpoint(
    ticket_id: UUID,
    payload: HandoffEscalateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("escalate_owned_handoff")),
) -> StaffHandoffTicketItem:
    """Manually escalate a handoff ticket with durable reason and priority bump."""
    return escalate_handoff_by_staff(
        staff=staff,
        ticket_id=ticket_id,
        reason=payload.reason,
        priority=payload.priority,
        expected_version=payload.expected_version,
    )


# --- SLA, Workload, Analytics & Audit ---


@router.get("/sla/summary", response_model=StaffSlaSummaryResponse)
def sla_summary_endpoint(
    staff: StaffPrincipal = Depends(require_staff_member),
) -> StaffSlaSummaryResponse:
    """Return configured administrative SLA policy and live overdue counts."""
    policy = get_sla_policy_snapshot()
    counts = get_sla_summary_counts(staff.clinic_id)
    return StaffSlaSummaryResponse(
        ack_sla_minutes=policy["ack_sla_minutes"],
        resolution_sla_minutes=policy["resolution_sla_minutes"],
        **counts,
    )


@router.get("/workload", response_model=StaffWorkloadResponse)
def staff_workload_endpoint(
    staff: StaffPrincipal = Depends(require_staff_permission("view_own_workload")),
) -> StaffWorkloadResponse:
    """Return database-derived workload counts (own row for receptionist; clinic-wide for supervisor)."""
    return get_staff_workload(staff=staff)


@router.get("/analytics", response_model=StaffAnalyticsResponse)
def staff_analytics_endpoint(
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    include_synthetic_test_records: bool = Query(default=False),
    staff: StaffPrincipal = Depends(require_staff_permission("view_analytics")),
) -> StaffAnalyticsResponse:
    """Return supervisor-only operational analytics with explicit denominators and null-safe averages."""
    return get_staff_analytics(
        staff=staff,
        date_from=date_from,
        date_to=date_to,
        include_synthetic_test_records=include_synthetic_test_records,
    )


@router.get("/audit", response_model=StaffAuditListResponse)
def staff_audit_endpoint(
    entity_type: Optional[str] = Query(default=None, max_length=60),
    action: Optional[str] = Query(default=None, max_length=80),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    staff: StaffPrincipal = Depends(require_staff_permission("view_audit_history")),
) -> StaffAuditListResponse:
    """Return supervisor-only append-only operational accountability audit trail."""
    return list_staff_audit_events(
        staff=staff,
        entity_type=entity_type,
        action=action,
        limit=limit,
        offset=offset,
    )
