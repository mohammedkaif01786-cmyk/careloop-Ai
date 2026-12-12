"""Protected CareLoop AI Staff Operations REST API (`/api/v1/staff/...`)."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.core.database import get_db_connection
from app.core.security import enforce_request_size_limit
from app.core.staff_auth import (
    StaffPrincipal,
    enforce_clinic_scope,
    require_staff_member,
    require_staff_permission,
)
from app.schemas.callbacks import (
    StaffCallbackDetailResponse,
    StaffCallbacksResponse,
    StaffCallbackUpdateRequest,
)
from app.schemas.knowledge import StaffKnowledgeCatalogResponse
from app.schemas.lab_reports import (
    StaffLabReportDetailResponse,
    StaffLabReportsResponse,
    StaffLabReportUpdateRequest,
)
from app.schemas.lifecycle import (
    ConsultationCompleteRequest,
    DemoReminderTriggerRequest,
    FollowupAmendRequest,
    FollowupAnalyticsSummary,
    FollowupCreateRequest,
    FollowupItem,
    FollowupListResponse,
    IssuePatientAccessCredentialRequest,
    IssuePatientAccessCredentialResponse,
    ReminderWorkerRunResponse,
    RevokeCredentialRequest,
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
from app.services.followup_service import (
    amend_followup_instruction,
    create_followup_instruction,
    get_followup_analytics,
    list_staff_followups,
    mark_appointment_consultation_completed,
)
from app.services.callback_and_routing_service import (
    get_staff_callback_detail,
    list_staff_callbacks,
    update_staff_callback,
)
from app.schemas.email_notifications import StaffEmailNotificationsResponse
from app.schemas.integrations import IntegrationStatusResponse
from app.schemas.operational_analytics import OperationalAnalyticsResponse
from app.schemas.quality_evaluation import (
    EvaluationReviewCreateRequest,
    EvaluationReviewItem,
    EvaluationRunDetailResponse,
    EvaluationRunListResponse,
)
from app.schemas.staff_ops import (
    KnowledgeArchiveRequest,
    KnowledgeDraftCreateRequest,
    KnowledgeDraftUpdateRequest,
    KnowledgePublishRequest,
    KnowledgeRevisionItem,
    KnowledgeRevisionListResponse,
    MonitoredConversationDetailResponse,
    MonitoredConversationListResponse,
    UnifiedOperationsOverviewResponse,
    UnifiedWorkQueueResponse,
)
from app.integrations.status_service import get_integration_status_summary
from app.services.email_notification_service import list_staff_email_notifications
from app.services.operational_analytics_service import get_operational_analytics
from app.services.quality_evaluation_service import (
    add_quality_evaluation_review,
    get_quality_evaluation_run_detail,
    list_quality_evaluation_runs,
)
from app.services.staff_ops_service import (
    archive_kb_revision,
    create_kb_draft,
    get_monitored_conversation_detail,
    get_unified_operations_overview,
    list_kb_revisions,
    list_monitored_conversations,
    list_unified_work_queue,
    publish_kb_revision,
    rollback_kb_entry,
    update_kb_draft,
)
from app.services.hospital_knowledge_service import get_staff_knowledge_catalog
from app.services.lab_report_service import (
    get_staff_lab_report_detail,
    list_staff_lab_reports,
    update_staff_lab_report_status,
)
from app.services.patient_context_service import (
    issue_patient_access_credential_in_tx,
    revoke_patient_access_credential,
)
from app.services.reminder_worker import trigger_synthetic_due_reminder_demo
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


# --- Patient Access Credentials & Follow-Up Command Centre (Day 3.6) ---


@router.post(
    "/patients/{patient_id}/access-credentials",
    response_model=IssuePatientAccessCredentialResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def issue_patient_credential_endpoint(
    patient_id: UUID,
    payload: IssuePatientAccessCredentialRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("issue_synthetic_access_code")),
) -> IssuePatientAccessCredentialResponse:
    """Issue a high-entropy revocable synthetic access credential for a patient."""
    with get_db_connection() as conn:
        if staff.clinic_id is not None:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT clinic_id FROM appointments WHERE patient_id = %s LIMIT 1",
                    (str(patient_id),),
                )
                row = cur.fetchone()
                if row and row.get("clinic_id"):
                    enforce_clinic_scope(staff, row["clinic_id"])
        res = issue_patient_access_credential_in_tx(
            conn,
            patient_id=patient_id,
            issued_by_staff_id=staff.user_id,
            scope=payload.scope,
            expires_days=payload.expires_days,
        )
        conn.commit()
    return res


@router.post(
    "/access-credentials/{credential_id}/revoke",
    dependencies=[Depends(enforce_request_size_limit)],
)
def revoke_patient_credential_endpoint(
    credential_id: UUID,
    payload: RevokeCredentialRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("revoke_access_credentials")),
) -> Dict[str, object]:
    """Revoke an active synthetic returning-patient access credential immediately."""
    return revoke_patient_access_credential(
        credential_id=credential_id,
        staff_id=staff.user_id,
        reason=payload.reason,
    )


@router.post(
    "/appointments/{appointment_id}/complete-consultation",
    dependencies=[Depends(enforce_request_size_limit)],
)
def complete_consultation_endpoint(
    appointment_id: UUID,
    payload: ConsultationCompleteRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("record_consultation_completion")),
) -> Dict[str, object]:
    """Record explicitly that a synthetic appointment consultation took place."""
    return mark_appointment_consultation_completed(
        appointment_id=appointment_id,
        actor=staff,
        note=payload.note,
    )


@router.get("/followups", response_model=FollowupListResponse)
def list_followups_endpoint(
    bucket: Optional[str] = Query(
        default=None,
        pattern="^(upcoming|due_today|overdue|awaiting_clarification|rebooked|completed|opted_out|intervention_needed)$",
    ),
    staff: StaffPrincipal = Depends(require_staff_permission("view_followups")),
) -> FollowupListResponse:
    """List clinician-recommended follow-ups scoped to authorized clinic and lifecycle bucket."""
    return list_staff_followups(actor=staff, bucket=bucket)


@router.get("/followups/analytics", response_model=FollowupAnalyticsSummary)
def followup_analytics_endpoint(
    staff: StaffPrincipal = Depends(require_staff_permission("view_followups")),
) -> FollowupAnalyticsSummary:
    """Return strictly database-derived follow-up & reminder analytics with explicit denominators."""
    return get_followup_analytics(actor=staff)


@router.post(
    "/followups",
    response_model=FollowupItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def create_followup_endpoint(
    payload: FollowupCreateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("record_followup_provenance")),
) -> FollowupItem:
    """Record a clinician-recommended administrative follow-up for a completed synthetic consultation."""
    return create_followup_instruction(req=payload, actor=staff)


@router.patch(
    "/followups/{followup_id}",
    response_model=FollowupItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def amend_followup_endpoint(
    followup_id: UUID,
    payload: FollowupAmendRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("amend_followup")),
) -> FollowupItem:
    """Amend follow-up date/status with full audit trail and reschedule pending reminders."""
    return amend_followup_instruction(followup_id=followup_id, req=payload, actor=staff)


@router.post(
    "/followups/demo-trigger-reminders",
    response_model=ReminderWorkerRunResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def trigger_demo_reminders_endpoint(
    payload: DemoReminderTriggerRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("trigger_demo_reminders")),
) -> ReminderWorkerRunResponse:
    """Staff/dev-only controlled trigger for demonstrating synthetic due-reminder worker execution."""
    return trigger_synthetic_due_reminder_demo(
        followup_id=payload.followup_id,
        reminder_type=payload.reminder_type,
        staff_id=staff.user_id,
        run_worker_now=payload.run_worker_now,
    )


@router.get("/knowledge", response_model=StaffKnowledgeCatalogResponse)
def list_staff_knowledge_catalog(
    _staff: StaffPrincipal = Depends(require_staff_member),
) -> StaffKnowledgeCatalogResponse:
    """Authorized read-only visibility of grounded hospital knowledge entries, versions & categories."""
    return get_staff_knowledge_catalog()


@router.get("/lab-reports", response_model=StaffLabReportsResponse)
def list_staff_lab_reports_endpoint(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    staff: StaffPrincipal = Depends(require_staff_permission("view_lab_reports")),
) -> StaffLabReportsResponse:
    """List synthetic laboratory report statuses scoped to authorized staff clinic(s)."""
    return list_staff_lab_reports(actor=staff, status_filter=status_filter, limit=limit)


@router.get("/lab-reports/{report_id}", response_model=StaffLabReportDetailResponse)
def get_staff_lab_report_detail_endpoint(
    report_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_lab_reports")),
) -> StaffLabReportDetailResponse:
    """Retrieve single laboratory report + immutable status-transition history within clinic scope."""
    return get_staff_lab_report_detail(actor=staff, report_id=report_id)


@router.patch(
    "/lab-reports/{report_id}",
    response_model=StaffLabReportDetailResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def update_staff_lab_report_endpoint(
    report_id: UUID,
    payload: StaffLabReportUpdateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("update_lab_report_status")),
) -> StaffLabReportDetailResponse:
    """Update a synthetic laboratory report status with RBAC, clinic isolation, and immutable audit trail."""
    return update_staff_lab_report_status(actor=staff, report_id=report_id, req=payload)


@router.get("/callbacks", response_model=StaffCallbacksResponse)
def list_staff_callbacks_endpoint(
    department_queue: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    staff: StaffPrincipal = Depends(require_staff_permission("view_handoffs")),
) -> StaffCallbacksResponse:
    """Clinic-scoped staff callback board with queue, status, and priority filters."""
    return list_staff_callbacks(
        actor=staff,
        department_queue=department_queue,
        status_filter=status_filter,
        priority_filter=priority,
        limit=limit,
    )


@router.get("/callbacks/{callback_id}", response_model=StaffCallbackDetailResponse)
def get_staff_callback_detail_endpoint(
    callback_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_handoffs")),
) -> StaffCallbackDetailResponse:
    """Single callback request with immutable activity timeline within authorized clinic scope."""
    return get_staff_callback_detail(actor=staff, callback_id=callback_id)


@router.patch(
    "/callbacks/{callback_id}",
    response_model=StaffCallbackDetailResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def update_staff_callback_endpoint(
    callback_id: UUID,
    payload: StaffCallbackUpdateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("claim_acknowledge_handoff")),
) -> StaffCallbackDetailResponse:
    """Update callback ownership/status with clinic isolation, optimistic version & outcome validation."""
    return update_staff_callback(actor=staff, callback_id=callback_id, req=payload)


# =============================================================================
# Phase 6 — Unified Operations Overview, Conversation Monitoring & Versioned KB
# =============================================================================


@router.get(
    "/operations/overview",
    response_model=UnifiedOperationsOverviewResponse,
)
def staff_operations_overview_endpoint(
    clinic_id: Optional[UUID] = Query(default=None),
    staff: StaffPrincipal = Depends(require_staff_permission("view_operations_overview")),
) -> UnifiedOperationsOverviewResponse:
    """Clinic-scoped live DB-derived operational counts (appointments, handoffs, callbacks, lab reports)."""
    return get_unified_operations_overview(actor=staff, clinic_id=clinic_id)


@router.get(
    "/operations/work-queue",
    response_model=UnifiedWorkQueueResponse,
)
def staff_unified_work_queue_endpoint(
    clinic_id: Optional[UUID] = Query(default=None),
    department_queue: Optional[str] = Query(default=None, max_length=64),
    priority: Optional[str] = Query(default=None, max_length=32),
    assigned_filter: Optional[str] = Query(default=None, max_length=32),
    staff: StaffPrincipal = Depends(require_staff_permission("view_handoffs")),
) -> UnifiedWorkQueueResponse:
    """Unified priority work queue combining open handoffs & callbacks with distinct SLA vs window semantics."""
    return list_unified_work_queue(
        actor=staff,
        clinic_id=clinic_id,
        department_queue=department_queue,
        priority=priority,
        assigned_filter=assigned_filter,
    )


@router.get(
    "/conversations",
    response_model=MonitoredConversationListResponse,
)
def staff_list_conversations_endpoint(
    clinic_id: Optional[UUID] = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    staff: StaffPrincipal = Depends(require_staff_permission("view_conversations_metadata")),
) -> MonitoredConversationListResponse:
    """Authorized clinic-scoped redacted conversation metadata list (manual/periodic refresh)."""
    return list_monitored_conversations(
        actor=staff,
        clinic_id=clinic_id,
        limit=limit,
    )


@router.get(
    "/conversations/{session_id}",
    response_model=MonitoredConversationDetailResponse,
)
def staff_conversation_detail_endpoint(
    session_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_conversations_metadata")),
) -> MonitoredConversationDetailResponse:
    """Redacted conversation metadata detail & operation ledger summary within authorized clinic scope."""
    return get_monitored_conversation_detail(actor=staff, session_id=session_id)


@router.get(
    "/knowledge/revisions",
    response_model=KnowledgeRevisionListResponse,
)
def staff_list_kb_revisions_endpoint(
    entry_key: Optional[str] = Query(default=None, max_length=120),
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=32),
    staff: StaffPrincipal = Depends(require_staff_permission("view_knowledge")),
) -> KnowledgeRevisionListResponse:
    """List versioned hospital knowledge revisions and immutable audit trail."""
    return list_kb_revisions(
        actor=staff,
        entry_key=entry_key,
        status_filter=status_filter,
    )


@router.post(
    "/knowledge/drafts",
    response_model=KnowledgeRevisionItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_create_kb_draft_endpoint(
    payload: KnowledgeDraftCreateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("edit_knowledge_draft")),
) -> KnowledgeRevisionItem:
    """Create a new hospital knowledge draft revision (supervisor/admin only)."""
    return create_kb_draft(actor=staff, req=payload)


@router.patch(
    "/knowledge/drafts/{revision_id}",
    response_model=KnowledgeRevisionItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_update_kb_draft_endpoint(
    revision_id: UUID,
    payload: KnowledgeDraftUpdateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("edit_knowledge_draft")),
) -> KnowledgeRevisionItem:
    """Edit an existing draft revision (published/archived revisions are immutable)."""
    return update_kb_draft(actor=staff, revision_id=revision_id, req=payload)


@router.post(
    "/knowledge/revisions/{revision_id}/publish",
    response_model=KnowledgeRevisionItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_publish_kb_revision_endpoint(
    revision_id: UUID,
    payload: KnowledgePublishRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("publish_knowledge")),
) -> KnowledgeRevisionItem:
    """Atomically publish a draft revision after explicit confirmation (archives previous published)."""
    return publish_kb_revision(actor=staff, revision_id=revision_id, req=payload)


@router.post(
    "/knowledge/revisions/{revision_id}/archive",
    response_model=KnowledgeRevisionItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_archive_kb_revision_endpoint(
    revision_id: UUID,
    payload: KnowledgeArchiveRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("archive_knowledge")),
) -> KnowledgeRevisionItem:
    """Archive a draft or published revision (immediately excludes it from patient responses)."""
    return archive_kb_revision(actor=staff, revision_id=revision_id, req=payload)


@router.post(
    "/knowledge/entries/{entry_key}/rollback/{target_version}",
    response_model=KnowledgeRevisionItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_rollback_kb_entry_endpoint(
    entry_key: str,
    target_version: int,
    payload: KnowledgePublishRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("publish_knowledge")),
) -> KnowledgeRevisionItem:
    """Atomically roll back an entry to a prior revision by publishing a new version with its content."""
    if not payload.confirm_publish:
        from fastapi import HTTPException, status as http_status

        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "explicit_publish_confirmation_required", "message": "Explicit confirm_publish=true is required to roll back."},
        )
    return rollback_kb_entry(
        actor=staff,
        entry_key=entry_key,
        target_version=target_version,
        notes=payload.review_notes,
    )


# =============================================================================
# Phase 7 — Evidence-Based Real Operational Analytics
# =============================================================================


@router.get(
    "/analytics/operational",
    response_model=OperationalAnalyticsResponse,
)
def staff_operational_analytics_endpoint(
    date_from_ist: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    date_to_ist: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    clinic_id: Optional[UUID] = Query(default=None),
    department: Optional[str] = Query(default=None, max_length=48),
    language_code: Optional[str] = Query(default=None, pattern=r"^(en-IN|hi-IN|kn-IN)$"),
    provider_id: Optional[str] = Query(default=None, max_length=32),
    include_demo_scenarios: bool = Query(default=True),
    staff: StaffPrincipal = Depends(require_staff_permission("view_analytics")),
) -> OperationalAnalyticsResponse:
    """Comprehensive evidence-based operational analytics within bounded Asia/Kolkata boundaries."""
    return get_operational_analytics(
        actor=staff,
        date_from_ist=date_from_ist,
        date_to_ist=date_to_ist,
        clinic_id=clinic_id,
        department=department,
        language_code=language_code,
        provider_id=provider_id,
        include_demo_scenarios=include_demo_scenarios,
    )


# =============================================================================
# Phase 8 — Automated AI Quality Evaluation & Reliability Benchmarking
# =============================================================================


@router.get(
    "/quality-evaluation/runs",
    response_model=EvaluationRunListResponse,
)
def staff_list_quality_eval_runs_endpoint(
    limit: int = Query(default=20, ge=1, le=50),
    staff: StaffPrincipal = Depends(require_staff_permission("view_quality_evaluation")),
) -> EvaluationRunListResponse:
    """List stored synthetic quality evaluation runs (consumes zero external API quota)."""
    return list_quality_evaluation_runs(actor=staff, limit=limit)


@router.get(
    "/quality-evaluation/runs/{run_id}",
    response_model=EvaluationRunDetailResponse,
)
def staff_quality_eval_run_detail_endpoint(
    run_id: UUID,
    staff: StaffPrincipal = Depends(require_staff_permission("view_quality_evaluation")),
) -> EvaluationRunDetailResponse:
    """Inspect immutable scenario results, category/language breakdowns & fair baseline comparison."""
    return get_quality_evaluation_run_detail(actor=staff, run_id=run_id)


@router.post(
    "/quality-evaluation/results/{result_id}/reviews",
    response_model=EvaluationReviewItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def staff_add_quality_eval_review_endpoint(
    result_id: UUID,
    payload: EvaluationReviewCreateRequest,
    staff: StaffPrincipal = Depends(require_staff_permission("review_quality_evaluation")),
) -> EvaluationReviewItem:
    """Append an authorized staff quality review note without altering immutable execution evidence."""
    return add_quality_evaluation_review(actor=staff, result_id=result_id, req=payload)


# =============================================================================
# Phase 9 — External Integration Readiness (Read-Only Truthful Status)
# =============================================================================


@router.get(
    "/integrations/status",
    response_model=IntegrationStatusResponse,
)
def staff_integrations_status_endpoint(
    _staff: StaffPrincipal = Depends(require_staff_permission("view_operations_overview")),
) -> IntegrationStatusResponse:
    """Return truthful integration capability states without exposing any secrets or credentials."""
    return get_integration_status_summary()


@router.get(
    "/notifications",
    response_model=StaffEmailNotificationsResponse,
)
def staff_email_notifications_endpoint(
    clinic_id: Optional[UUID] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=50, ge=1, le=100),
    staff: StaffPrincipal = Depends(require_staff_permission("view_operations_overview")),
) -> StaffEmailNotificationsResponse:
    """List clinic-scoped masked transactional email notification jobs and provider evidence."""
    return list_staff_email_notifications(
        actor=staff,
        clinic_id=clinic_id,
        status_filter=status_filter,
        limit=limit,
    )
