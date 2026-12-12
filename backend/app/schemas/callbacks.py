"""Pydantic schemas for Phase 5: Department-routed handoffs, verified callbacks & after-hours status."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

DepartmentQueueKey = Literal[
    "reception",
    "appointment_assistance",
    "billing_insurance",
    "diagnostics",
    "clinical_assistance",
]

CallbackStatus = Literal[
    "requested",
    "assigned",
    "acknowledged",
    "in_progress",
    "completed",
    "unable_to_reach",
    "cancelled",
]


class CallbackClinicItem(BaseModel):
    """Authoritative clinic option returned from the clinics table."""

    clinic_id: UUID
    name: str
    timezone: str


class CallbackClinicsResponse(BaseModel):
    """List of authoritative clinics eligible for callback requests."""

    clinics: List[CallbackClinicItem] = Field(default_factory=list)
    is_synthetic_demo: bool = True


class AfterHoursStatusResponse(BaseModel):
    """Clinic operating status computed in Asia/Kolkata with injectable clock support."""

    clinic_id: str
    clinic_name: str
    current_time_ist: str
    is_open: bool
    notice: str
    next_callback_window_start_utc: datetime
    next_callback_window_end_utc: datetime
    next_callback_window_label_ist: str
    urgent_safety_notice: str
    is_synthetic_demo: bool = True


class CallbackProposeRequest(BaseModel):
    """Request to stage a durable verified callback proposal."""

    session_id: UUID
    clinic_id: UUID
    department_queue: DepartmentQueueKey
    reason: str = Field(..., min_length=3, max_length=300)
    contact_phone: str = Field(..., min_length=7, max_length=24)
    callback_consent_given: bool
    preferred_window_start: datetime
    preferred_window_end: datetime
    preferred_language: str = Field(default="en-IN", max_length=16)
    priority: Literal["normal", "urgent"] = "normal"
    linked_appointment_id: Optional[UUID] = None
    linked_report_id: Optional[UUID] = None


class CallbackProposalSummary(BaseModel):
    """Grounded summary reviewed by the patient before explicit confirmation."""

    clinic_id: UUID
    clinic_name: str
    department_queue: DepartmentQueueKey
    reason: str
    contact_phone_e164: str
    preferred_language: str
    preferred_window_label_ist: str
    priority: Literal["normal", "urgent"]
    disclaimer: str


class CallbackProposeResponse(BaseModel):
    """Durable callback proposal awaiting explicit button confirmation."""

    operation_id: UUID
    status: Literal["awaiting_confirmation"]
    confirmation_token: str
    expires_at: datetime
    summary: CallbackProposalSummary
    confirmation_prompt: str


class CallbackConfirmRequest(BaseModel):
    """Explicit patient confirmation or rejection of a pending callback proposal."""

    session_id: UUID
    confirmation_token: str = Field(..., min_length=16, max_length=128)
    decision: Literal["confirm", "reject"] = "confirm"


class CallbackRequestItem(BaseModel):
    """Verified callback request record."""

    callback_id: UUID
    callback_reference: str
    operation_id: UUID
    session_id: UUID
    patient_id: Optional[UUID] = None
    patient_name: Optional[str] = None
    clinic_id: UUID
    clinic_name: str
    department_queue: DepartmentQueueKey
    priority: Literal["normal", "urgent"]
    preferred_language: str
    reason: str
    contact_phone_e164: str
    preferred_window_start_utc: datetime
    preferred_window_end_utc: datetime
    preferred_window_label_ist: str
    status: CallbackStatus
    assigned_staff_id: Optional[UUID] = None
    acknowledged_at_ist: Optional[str] = None
    completed_at_ist: Optional[str] = None
    cancelled_at_ist: Optional[str] = None
    outcome_notes: Optional[str] = None
    is_window_overdue: bool = False
    version: int = 1
    is_synthetic: bool = True
    created_at_ist: str


class CallbackOperationResponse(BaseModel):
    """Authoritative verified receipt or recovery outcome for a callback operation."""

    operation_id: UUID
    status: str
    verified_post_commit: bool = False
    callback: Optional[CallbackRequestItem] = None
    recovery_pending: bool = False
    reconciled: bool = False
    message: str


class PatientCallbacksResponse(BaseModel):
    """Authorized patient/session list of callback requests."""

    total: int
    disclaimer: str
    callbacks: List[CallbackRequestItem] = Field(default_factory=list)


class CallbackCancelRequest(BaseModel):
    """Explicit patient cancellation of an eligible callback request."""

    session_id: UUID
    reason: Optional[str] = Field(default=None, max_length=200)
    confirm_cancel: bool = True


class CallbackEventItem(BaseModel):
    """Immutable callback lifecycle audit event."""

    event_id: UUID
    callback_id: UUID
    previous_status: Optional[str] = None
    new_status: str
    previous_owner_id: Optional[UUID] = None
    new_owner_id: Optional[UUID] = None
    actor_type: str
    actor_id: str
    action: str
    notes: Optional[str] = None
    created_at_ist: str


class StaffCallbacksResponse(BaseModel):
    """Clinic-scoped staff callback board response."""

    total: int
    overdue_window_count: int
    items: List[CallbackRequestItem] = Field(default_factory=list)


class StaffCallbackDetailResponse(BaseModel):
    """Single callback request with immutable timeline."""

    callback: CallbackRequestItem
    history: List[CallbackEventItem] = Field(default_factory=list)


class StaffCallbackUpdateRequest(BaseModel):
    """Authorized staff transition/ownership update for a callback request."""

    new_status: CallbackStatus
    outcome_notes: Optional[str] = Field(default=None, max_length=300)
    expected_version: int = Field(..., ge=1)
