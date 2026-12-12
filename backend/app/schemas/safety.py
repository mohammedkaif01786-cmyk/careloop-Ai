"""Pydantic schemas for Clinical Safety Engine and minimal accountable handoff."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ClinicalClassification(StrEnum):
    """Supported deterministic pre-screening classifications."""

    ADMINISTRATIVE_REQUEST = "administrative_request"
    POSSIBLE_EMERGENCY = "possible_emergency"
    CLINICAL_ADVICE_REQUEST = "clinical_advice_request"
    UNCERTAIN_CLINICAL_REQUEST = "uncertain_clinical_request"
    HUMAN_ASSISTANCE_REQUESTED = "human_assistance_requested"
    UNCLEAR_ADMINISTRATIVE_REQUEST = "unclear_administrative_request"


class TicketDeliveryState(StrEnum):
    """Explicitly distinguishes ticket persistence and staff acknowledgement evidence."""

    NOT_REQUESTED = "not_requested"
    TICKET_CREATED_ACK_PENDING = "ticket_created_staff_acknowledgement_pending"
    STAFF_ACKNOWLEDGED = "staff_acknowledged"
    TICKET_RESOLVED = "ticket_resolved"
    TICKET_PERSISTENCE_FAILED = "ticket_persistence_failed"


class DestinationQueue(StrEnum):
    """Demonstration queue labels (not claims of live hospital staff monitoring)."""

    EMERGENCY_ASSISTANCE = "Emergency assistance"
    CLINICAL_STAFF = "Clinical staff"
    RECEPTION = "Reception"
    APPOINTMENT_ASSISTANCE = "Appointment assistance"
    BILLING_INSURANCE = "Billing & insurance"
    DIAGNOSTICS = "Diagnostics"


class HandoffTicketResult(BaseModel):
    """Structured result of minimal handoff creation or lookup."""

    delivery_state: TicketDeliveryState
    persisted: bool
    reused_existing: bool = False
    ticket_id: Optional[UUID] = None
    session_id: UUID
    reason_code: Optional[str] = None
    priority: Optional[Literal["stat", "urgent", "normal"]] = None
    destination_queue: Optional[DestinationQueue] = None
    ticket_status: Optional[Literal["open", "acknowledged", "in_progress", "resolved"]] = None
    sla_due_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    staff_acknowledged: bool = False
    error_detail: Optional[str] = None
    status_message: str


class ClinicalSafetyResult(BaseModel):
    """Result of evaluating a patient message through Clinical Safety Engine."""

    classification: ClinicalClassification
    emergency_guidance_shown: bool = False
    emergency_guidance_code: Optional[str] = None
    guidance_message: str
    clinical_lock_requested: bool = False
    clinical_lock_persisted: bool = False
    escalation_id: Optional[UUID] = None
    matched_rule_categories: List[str] = Field(default_factory=list)
    clarification_required: bool = False
    handoff: Optional[HandoffTicketResult] = None
    persistence_error: Optional[str] = None
    scope_notice: str = (
        "CareLoop AI is an administrative receptionist, not a diagnostic or clinical triage tool. "
        "Automated pre-screening cannot detect every medical emergency."
    )
    metadata: Dict[str, Any] = Field(default_factory=dict)


class IntakeEvaluateRequest(BaseModel):
    """Session-authorized intake text evaluation request (pre-Gemini safety gate)."""

    session_id: UUID
    message: str = Field(..., min_length=1, max_length=1000)
    input_channel: Literal["voice", "text"] = "text"


class ClinicalLockStatus(BaseModel):
    """Explicit clinical lock state and whether persistence succeeded."""

    is_locked_clinical: bool
    fsm_state: str
    persisted: bool
    escalation_id: Optional[UUID] = None


class EmergencyGuidancePayload(BaseModel):
    """Structured emergency guidance (India 112) and scope disclaimer."""

    shown: bool
    code: Optional[str] = None
    message: Optional[str] = None
    scope_notice: str


class IntakeEvaluateResponse(BaseModel):
    """Structured output returned by POST /api/v1/intake/evaluate."""

    session_id: Optional[UUID] = None
    safety_classification: ClinicalClassification
    assistant_message: str
    clinical_lock_status: ClinicalLockStatus
    permitted_next_action: Literal[
        "proceed_with_registration_or_booking",
        "provide_clarification",
        "await_reception_handoff",
        "await_clinical_staff_review",
        "call_112_emergency_services",
    ]
    emergency_guidance: EmergencyGuidancePayload
    handoff_ticket: Optional[HandoffTicketResult] = None
    clarification_required: bool = False
    ready_for_nlu: bool = False
