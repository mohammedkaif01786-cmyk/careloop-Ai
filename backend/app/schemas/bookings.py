"""Pydantic schemas for appointment availability and Verified Action Engine booking."""

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class AvailableSlotItem(BaseModel):
    """Authoritative slot returned from provider_schedules."""

    schedule_slot_id: UUID
    provider_id: UUID
    provider_name: str
    specialty: str
    clinic_id: UUID
    clinic_name: str
    clinic_timezone: str
    slot_start_utc: datetime
    slot_end_utc: datetime
    slot_start_ist: str
    slot_end_ist: str
    display_label_ist: str


class AvailabilityResponse(BaseModel):
    """List of available slots filtered by specialty, provider, or IST date."""

    timezone_display: str = "Asia/Kolkata"
    total_available: int
    slots: List[AvailableSlotItem]


class BookingProposeRequest(BaseModel):
    """Structured appointment booking proposal for Verified Action Engine."""

    session_id: UUID
    schedule_slot_id: UUID
    reason: str = Field(..., min_length=3, max_length=300)
    followup_id: Optional[UUID] = None


class BookingSummary(BaseModel):
    """Canonical immutable booking summary presented for patient confirmation."""

    patient_id: UUID
    provider_id: UUID
    provider_name: str
    clinic_id: UUID
    clinic_name: str
    schedule_slot_id: UUID
    specialty: str
    slot_start_utc: datetime
    slot_end_utc: datetime
    slot_start_ist: str
    slot_end_ist: str
    reason: str


class BookingProposeResponse(BaseModel):
    """Booking proposal awaiting explicit patient confirmation."""

    operation_id: UUID
    status: Literal["awaiting_confirmation"]
    confirmation_token: str
    expires_at: datetime
    booking_summary: BookingSummary
    confirmation_prompt: str


class BookingConfirmRequest(BaseModel):
    """Explicit confirmation or rejection for a pending booking proposal."""

    session_id: UUID
    confirmation_token: str = Field(..., min_length=16, max_length=128)
    decision: Literal["confirm", "reject"] = "confirm"


class BookingOperationResponse(BaseModel):
    """Authoritative booking outcome after execution and independent post-commit read-back."""

    operation_id: UUID
    status: Literal[
        "proposed",
        "awaiting_confirmation",
        "intent_persisted",
        "executing",
        "committed_unverified",
        "verified",
        "unknown",
        "rejected",
        "failed",
    ]
    verified_post_commit: bool = False
    appointment_id: Optional[UUID] = None
    patient_id: Optional[UUID] = None
    followup_id: Optional[UUID] = None
    schedule_slot_id: Optional[UUID] = None
    slot_start_utc: Optional[datetime] = None
    slot_start_ist: Optional[str] = None
    provider_name: Optional[str] = None
    clinic_name: Optional[str] = None
    recovery_pending: bool = False
    recovery_status: Optional[str] = None
    recovery_attempts: int = 0
    next_recovery_at: Optional[datetime] = None
    requires_staff_escalation: bool = False
    handoff_ticket_id: Optional[UUID] = None
    escalation_reason: Optional[str] = None
    message: str


# ---------------------------------------------------------------------------
# Phase 3: Authorized Appointment Lookup, Verified Rescheduling & Cancellation
# ---------------------------------------------------------------------------

class EligibleAppointmentItem(BaseModel):
    """Authorized appointment belonging to the active verified patient context."""

    appointment_id: UUID
    operation_id: UUID
    patient_id: UUID
    clinic_id: UUID
    clinic_name: str
    provider_id: UUID
    provider_name: str
    specialty: str
    schedule_slot_id: UUID
    slot_start_utc: datetime
    slot_end_utc: datetime
    slot_start_ist: str
    slot_end_ist: str
    display_label_ist: str
    status: str
    version: int = 1
    reschedule_count: int = 0
    rescheduled_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    last_modified_operation_id: Optional[UUID] = None
    can_reschedule: bool = False
    can_cancel: bool = False
    ineligible_reason: Optional[str] = None


class AppointmentLookupResponse(BaseModel):
    """Authorized patient appointment lookup response with modification policy metadata."""

    patient_id: UUID
    total: int
    eligible_count: int
    policy_notice: str
    appointments: List[EligibleAppointmentItem] = Field(default_factory=list)


class ReplacementSlotsResponse(BaseModel):
    """Same-doctor preferred replacement availability for a specific appointment."""

    appointment_id: UUID
    preferred_provider_id: UUID
    preferred_provider_name: str
    specialty: str
    same_doctor_only: bool = True
    policy_notice: str
    slots: List[AvailableSlotItem] = Field(default_factory=list)


class RescheduleProposeRequest(BaseModel):
    """Request to stage a durable verified rescheduling proposal."""

    session_id: UUID
    appointment_id: UUID
    replacement_schedule_slot_id: UUID
    expected_version: int = Field(..., ge=1)
    allow_alternative_provider: bool = False
    reason: Optional[str] = Field(default=None, max_length=240)


class CancelProposeRequest(BaseModel):
    """Request to stage a durable verified cancellation proposal."""

    session_id: UUID
    appointment_id: UUID
    expected_version: int = Field(..., ge=1)
    cancellation_reason: Optional[str] = Field(default=None, max_length=240)


class AppointmentModificationSummary(BaseModel):
    """Before-and-after review summary shown prior to explicit button confirmation."""

    action_type: Literal["reschedule_appointment", "cancel_appointment"]
    appointment_id: UUID
    patient_id: UUID
    expected_version: int
    original_clinic_name: str
    original_provider_name: str
    original_specialty: str
    original_slot_id: UUID
    original_slot_label_ist: str
    replacement_clinic_name: Optional[str] = None
    replacement_provider_name: Optional[str] = None
    replacement_specialty: Optional[str] = None
    replacement_slot_id: Optional[UUID] = None
    replacement_slot_label_ist: Optional[str] = None
    reason: Optional[str] = None
    policy_notice: str


class AppointmentModificationProposeResponse(BaseModel):
    """Durable modification proposal awaiting explicit patient confirmation."""

    operation_id: UUID
    action_type: Literal["reschedule_appointment", "cancel_appointment"]
    status: Literal["awaiting_confirmation"]
    confirmation_token: str
    expires_at: datetime
    summary: AppointmentModificationSummary
    confirmation_prompt: str


class AppointmentModificationConfirmRequest(BaseModel):
    """Explicit patient confirmation or rejection of a pending modification proposal."""

    session_id: UUID
    confirmation_token: str = Field(..., min_length=16, max_length=128)
    decision: Literal["confirm", "reject"] = "confirm"


class AppointmentModificationOperationResponse(BaseModel):
    """Authoritative verified receipt or recovery status for a reschedule/cancellation."""

    operation_id: UUID
    action_type: Literal["reschedule_appointment", "cancel_appointment"]
    status: Literal[
        "proposed",
        "awaiting_confirmation",
        "intent_persisted",
        "executing",
        "committed_unverified",
        "verified",
        "unknown",
        "rejected",
        "failed",
    ]
    verified_post_commit: bool = False
    appointment_id: Optional[UUID] = None
    patient_id: Optional[UUID] = None
    before_version: Optional[int] = None
    after_version: Optional[int] = None
    before_status: Optional[str] = None
    after_status: Optional[str] = None
    before_slot_label_ist: Optional[str] = None
    after_slot_label_ist: Optional[str] = None
    provider_name: Optional[str] = None
    clinic_name: Optional[str] = None
    cancellation_reason: Optional[str] = None
    recovery_pending: bool = False
    reconciled: bool = False
    message: str
