"""Pydantic schemas for secure patient sessions and recovery."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.bookings import AvailableSlotItem, BookingOperationResponse


class SessionCreateRequest(BaseModel):
    """Request to initialize a new patient intake session."""

    channel: Literal["voice", "text"] = "voice"


class SessionCreateResponse(BaseModel):
    """Returned once upon session creation; session_token is never re-exposed later."""

    session_id: UUID
    session_token: str
    fsm_state: str
    consent_status: str
    expires_at: datetime


class ClinicalSafetyStatusSummary(BaseModel):
    """Persistent clinical safety and handoff visibility for session recovery."""

    is_locked_clinical: bool
    emergency_guidance_code: Optional[str] = None
    guidance_message: Optional[str] = None
    latest_escalation_id: Optional[UUID] = None
    active_handoff_ticket_id: Optional[UUID] = None
    handoff_delivery_state: Optional[str] = None
    handoff_ticket_status: Optional[str] = None
    destination_queue: Optional[str] = None


class SessionStatusResponse(BaseModel):
    """Authorized session state summary (excludes secret token hashes)."""

    session_id: UUID
    patient_id: Optional[UUID] = None
    consent_status: str
    consent_granted_at: Optional[datetime] = None
    fsm_state: str
    collected_slots: Dict[str, Any] = Field(default_factory=dict)
    pending_action: Optional[Dict[str, Any]] = None
    failure_count: int
    is_locked_clinical: bool
    last_checkpoint_seq: int
    expires_at: datetime
    clinical_safety: Optional[ClinicalSafetyStatusSummary] = None
    latest_recovery_operation: Optional[BookingOperationResponse] = None


class LedgerEventSummary(BaseModel):
    """Minimal redacted recovery ledger event entry."""

    seq: int
    event_type: str
    input_channel: str
    redacted_summary: Optional[str] = None
    error_code: Optional[str] = None
    created_at: datetime


class SessionRecoverResponse(BaseModel):
    """Authorized recovery payload from Persistent Recovery Ledger."""

    session: SessionStatusResponse
    recent_events: List[LedgerEventSummary] = Field(default_factory=list)
    available_slots: List[AvailableSlotItem] = Field(default_factory=list)


class ConsentActionRequest(BaseModel):
    """Explicit patient consent grant, decline, or withdrawal."""

    action: Literal["grant", "decline", "withdraw"]
    consent_version: str = Field(default="synthetic-v1", min_length=2, max_length=40)


class ConsentActionResponse(BaseModel):
    """Result of explicit consent recording."""

    session_id: UUID
    consent_status: str
    consent_granted_at: Optional[datetime] = None
    fsm_state: str
    message: str
