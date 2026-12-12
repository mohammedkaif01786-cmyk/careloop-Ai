"""Pydantic schemas for the deterministic CareLoop AI Conversation Orchestrator."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.bookings import AvailableSlotItem, BookingOperationResponse
from app.schemas.knowledge import KnowledgeAnswerMetadata
from app.schemas.lifecycle import (
    ActivePatientContextSummary,
    ConversationAppointmentSummaryItem,
)
from app.schemas.safety import ClinicalClassification, HandoffTicketResult


SupportedLanguage = Literal["en-IN", "hi-IN", "kn-IN"]


class StructuredRegistrationInput(BaseModel):
    """Structured synthetic demographic fields processed locally (never sent to Gemini)."""

    full_name: Optional[str] = Field(default=None, max_length=120)
    dob: Optional[str] = Field(default=None, max_length=32)
    phone: Optional[str] = Field(default=None, max_length=24)
    email: Optional[str] = Field(default=None, max_length=160)


class ConversationTurnRequest(BaseModel):
    """Structured turn input to the conversation orchestrator."""

    session_id: UUID
    message: str = Field(..., min_length=1, max_length=1000)
    input_channel: Literal["voice", "text"] = "text"
    selected_schedule_slot_id: Optional[UUID] = None
    confirmation_token: Optional[str] = Field(default=None, min_length=16, max_length=128)
    confirm_decision: Optional[Literal["confirm", "reject"]] = None
    preferred_language: Optional[str] = Field(default="en-IN", max_length=16)
    registration_data: Optional[StructuredRegistrationInput] = None
    followup_id: Optional[UUID] = None
    clinic_id: Optional[str] = Field(default=None, max_length=80)


class SessionStageInfo(BaseModel):
    """Maps conceptual MVP stages onto existing PostgreSQL fsm_state values."""

    fsm_state: str
    workflow_stage: Literal[
        "GREETING",
        "CONSENT",
        "REGISTRATION",
        "REGISTRATION_CONFIRMATION",
        "DEPARTMENT_SELECTION",
        "SLOT_SELECTION",
        "BOOKING_CONFIRMATION",
        "VERIFIED_BOOKING",
        "ESCALATED",
        "HANDOFF",
    ]
    consent_status: str
    patient_id: Optional[UUID] = None
    last_checkpoint_seq: int


class PendingConfirmationPayload(BaseModel):
    """Pending explicit confirmation details (confirmation_token is never sent to Gemini)."""

    operation_id: UUID
    action_type: Literal["register_patient", "book_appointment"]
    confirmation_token: Optional[str] = None
    expires_at: Optional[datetime] = None
    summary: Dict[str, Any] = Field(default_factory=dict)
    confirmation_prompt: Optional[str] = None


class SafetyStatusSummary(BaseModel):
    """Clinical safety gate result for the turn."""

    classification: ClinicalClassification
    is_locked_clinical: bool
    emergency_guidance_shown: bool = False
    emergency_guidance_code: Optional[str] = None
    guidance_message: Optional[str] = None


class ConversationTurnResponse(BaseModel):
    """Frontend-ready structured orchestrator response."""

    assistant_message: str
    session_state: SessionStageInfo
    collected_fields: Dict[str, Any] = Field(default_factory=dict)
    missing_fields: List[str] = Field(default_factory=list)
    available_slots: List[AvailableSlotItem] = Field(default_factory=list)
    pending_confirmation: Optional[PendingConfirmationPayload] = None
    permitted_next_action: str
    safety_status: SafetyStatusSummary
    handoff_status: Optional[HandoffTicketResult] = None
    booking_verification_status: Optional[BookingOperationResponse] = None
    recovery_pending: bool = False
    nlu_status: str = "not_invoked"
    response_language: str = "en-IN"
    active_context: Optional[ActivePatientContextSummary] = None
    session_appointments: List[ConversationAppointmentSummaryItem] = Field(default_factory=list)
    synthetic_access_code: Optional[str] = None
    knowledge_answer: Optional[KnowledgeAnswerMetadata] = None
