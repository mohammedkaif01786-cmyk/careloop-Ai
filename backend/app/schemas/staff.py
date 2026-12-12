"""Pydantic request and response models for protected CareLoop AI Staff Operations API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class StaffLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=6, max_length=256)


class StaffRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=8, max_length=4096)


class StaffLogoutRequest(BaseModel):
    scope: Literal["local", "global"] = "local"


class StaffProfileResponse(BaseModel):
    user_id: UUID
    email: str
    full_name: str
    role: Literal["receptionist", "supervisor", "nurse", "clinician", "admin"]
    is_active: bool
    clinic_id: Optional[UUID] = None
    scope_mode: Literal["all_clinics", "single_clinic"]
    allowed_queues: Optional[List[str]] = None
    permissions: List[str] = Field(default_factory=list)


class StaffAuthSessionResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: Literal["bearer"] = "bearer"
    expires_in: Optional[int] = None
    expires_at: Optional[datetime] = None
    staff: StaffProfileResponse


class StaffStatusUpdateRequest(BaseModel):
    is_active: bool
    reason: str = Field(..., min_length=3, max_length=300)


class StaffAppointmentItem(BaseModel):
    appointment_id: UUID
    operation_id: UUID
    patient_id: Optional[UUID] = None
    patient_mrn: str
    patient_name: str
    specialty: str
    provider_id: UUID
    provider_name: str
    clinic_id: UUID
    clinic_name: str
    schedule_slot_id: UUID
    slot_start_utc: datetime
    slot_end_utc: datetime
    slot_start_ist: str
    status: str
    attendance_status: str = "scheduled"
    consultation_completed_at: Optional[datetime] = None
    followup_id: Optional[UUID] = None
    reason: str
    recovered_by_worker: bool = False
    version: int = 1
    reschedule_count: int = 0
    rescheduled_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    last_modified_operation_id: Optional[UUID] = None
    created_at: datetime


class StaffAppointmentListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[StaffAppointmentItem] = Field(default_factory=list)


class StaffRecoveryOperationSummary(BaseModel):
    operation_id: UUID
    session_id: UUID
    clinic_id: Optional[UUID] = None
    action_status: str
    recovery_status: str
    recovery_eligible: bool
    recovery_attempts: int
    lease_epoch: int
    locked_by_worker: Optional[str] = None
    locked_until: Optional[datetime] = None
    next_recovery_at: Optional[datetime] = None
    last_recovery_attempt_at: Optional[datetime] = None
    recovery_completed_at: Optional[datetime] = None
    last_failure_code: Optional[str] = None
    requires_staff_escalation: bool = False
    escalation_reason: Optional[str] = None
    handoff_ticket_id: Optional[UUID] = None
    resulting_appointment_id: Optional[UUID] = None
    created_at: datetime


class StaffRecoveryListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[StaffRecoveryOperationSummary] = Field(default_factory=list)


class RecoveryAttemptEvent(BaseModel):
    event_id: UUID
    actor_type: str
    actor_id: str
    action: str
    previous_state: Optional[str] = None
    new_state: Optional[str] = None
    reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class StaffRecoveryDetailResponse(BaseModel):
    operation: StaffRecoveryOperationSummary
    appointment: Optional[StaffAppointmentItem] = None
    attempt_history: List[RecoveryAttemptEvent] = Field(default_factory=list)


class HandoffOwnershipHistoryEntry(BaseModel):
    id: UUID
    ticket_id: UUID
    previous_owner_id: Optional[UUID] = None
    new_owner_id: Optional[UUID] = None
    previous_status: Optional[str] = None
    new_status: Optional[str] = None
    actor_type: str
    actor_id: str
    action: str
    reason: Optional[str] = None
    created_at: datetime


class StaffHandoffTicketItem(BaseModel):
    ticket_id: UUID
    session_id: UUID
    patient_mrn: Optional[str] = None
    operation_id: Optional[UUID] = None
    escalation_id: Optional[UUID] = None
    clinic_id: Optional[UUID] = None
    reason_code: str
    priority: Literal["stat", "urgent", "normal"]
    status: Literal["open", "acknowledged", "in_progress", "resolved"]
    destination_queue: str
    clinical_escalation_active: bool = False
    assigned_staff_id: Optional[UUID] = None
    assigned_staff_name: Optional[str] = None
    acknowledged_by_staff_id: Optional[UUID] = None
    resolved_by_staff_id: Optional[UUID] = None
    ack_sla_due_at: Optional[datetime] = None
    resolution_sla_due_at: Optional[datetime] = None
    sla_due_at: datetime
    ack_overdue: bool = False
    resolution_overdue: bool = False
    sla_breached: bool = False
    overdue_escalation_level: int = 0
    escalated_overdue_at: Optional[datetime] = None
    escalation_reason: Optional[str] = None
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    resolution_notes: Optional[str] = None
    last_progress_note: Optional[str] = None
    summary: str
    version: int = 1
    priority_score: int = 0
    highlight_reasons: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class StaffHandoffListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[StaffHandoffTicketItem] = Field(default_factory=list)


class StaffHandoffDetailResponse(BaseModel):
    ticket: StaffHandoffTicketItem
    ownership_history: List[HandoffOwnershipHistoryEntry] = Field(default_factory=list)
    related_operation: Optional[StaffRecoveryOperationSummary] = None
    related_audit_events: List[RecoveryAttemptEvent] = Field(default_factory=list)


class HandoffClaimAckRequest(BaseModel):
    expected_version: Optional[int] = Field(default=None, ge=1)
    note: Optional[str] = Field(default=None, max_length=300)


class HandoffProgressRequest(BaseModel):
    expected_version: Optional[int] = Field(default=None, ge=1)
    progress_note: str = Field(..., min_length=3, max_length=500)


class HandoffReassignRequest(BaseModel):
    target_staff_id: UUID
    reason: str = Field(..., min_length=5, max_length=300)
    expected_version: Optional[int] = Field(default=None, ge=1)


class HandoffResolveRequest(BaseModel):
    resolution_notes: str = Field(..., min_length=5, max_length=500)
    expected_version: Optional[int] = Field(default=None, ge=1)


class HandoffEscalateRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=300)
    priority: Literal["stat", "urgent", "normal"] = "urgent"
    expected_version: Optional[int] = Field(default=None, ge=1)


class StaffWorkloadItem(BaseModel):
    user_id: UUID
    full_name: str
    role: str
    clinic_id: Optional[UUID] = None
    is_active: bool
    assigned_count: int
    active_count: int
    unresolved_count: int
    overdue_assigned_count: int
    recently_resolved_count: int


class StaffWorkloadResponse(BaseModel):
    scope_mode: str
    recently_resolved_window_hours: int = 24
    staff_members: List[StaffWorkloadItem] = Field(default_factory=list)


class MetricDefinition(BaseModel):
    name: str
    numerator: str
    denominator: str
    eligible_population: str
    date_field: str
    notes: str


class StaffAnalyticsResponse(BaseModel):
    timezone_display: str = "Asia/Kolkata"
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    include_synthetic_test_records: bool = False
    verified_bookings: int
    department_distribution: Dict[str, int] = Field(default_factory=dict)
    pending_recovery_operations: int
    successfully_recovered_operations: int
    unresolved_operations: int
    recovery_success_rate: Optional[float] = None
    avg_recovery_duration_seconds: Optional[float] = None
    attempt_distribution: Dict[str, int] = Field(default_factory=dict)
    failure_categories: Dict[str, int] = Field(default_factory=dict)
    escalation_reasons: Dict[str, int] = Field(default_factory=dict)
    pending_handoffs: int
    acknowledged_handoffs: int
    in_progress_handoffs: int
    resolved_handoffs: int
    overdue_handoffs: int
    avg_acknowledgement_duration_seconds: Optional[float] = None
    avg_resolution_duration_seconds: Optional[float] = None
    daily_activity: List[Dict[str, Any]] = Field(default_factory=list)
    metric_definitions: List[MetricDefinition] = Field(default_factory=list)


class StaffDashboardSummaryResponse(BaseModel):
    staff: StaffProfileResponse
    verified_bookings: int
    pending_recoveries: int
    recovered_operations: int
    escalated_unresolved_operations: int
    pending_handoffs: int
    acknowledged_handoffs: int
    in_progress_handoffs: int
    resolved_handoffs: int
    overdue_handoffs: int
    sla_policy_summary: Dict[str, Any] = Field(default_factory=dict)


class StaffAuditListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[RecoveryAttemptEvent] = Field(default_factory=list)


class StaffSlaSummaryResponse(BaseModel):
    ack_sla_minutes: Dict[str, int]
    resolution_sla_minutes: Dict[str, int]
    anchored_to: Literal["ticket_created_at_utc"] = "ticket_created_at_utc"
    unacknowledged_overdue: int
    acknowledged_or_in_progress_overdue: int
    total_escalated_overdue: int
    disclaimer: str = "Administrative SLA demonstration policies only; not a clinical response guarantee."
