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
