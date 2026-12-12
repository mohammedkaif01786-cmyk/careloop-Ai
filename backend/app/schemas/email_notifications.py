"""Pydantic schemas for Revised Phase 9: Real Transactional Email Queue & Patient Preferences."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

EmailJobStatus = Literal[
    "pending",
    "processing",
    "provider_accepted",
    "delivered",
    "failed",
    "suppressed",
    "uncertain",
]

EmailNotificationType = Literal[
    "booking_confirmed",
    "booking_rescheduled",
    "booking_cancelled",
    "appointment_reminder",
    "revisit_reminder_3d",
    "revisit_reminder_1d",
    "revisit_reminder_due",
    "lab_report_ready",
    "callback_update",
    "staff_urgent_handoff",
    "staff_callback_assigned",
    "staff_sla_overdue",
    "staff_supervisor_escalation",
]


class PatientEmailPreferencesUpdateRequest(BaseModel):
    """Optional patient email, explicit separate opt-ins, representative contact & withdrawal."""

    email: Optional[str] = Field(default=None, max_length=160)
    appointment_email_opt_in: bool = False
    followup_email_opt_in: bool = False
    representative_contact_email: Optional[str] = Field(default=None, max_length=160)
    withdraw_all_email_consent: bool = False


class PatientEmailPreferencesResponse(BaseModel):
    patient_id: UUID
    email_masked: Optional[str] = None
    appointment_email_opt_in: bool
    followup_email_opt_in: bool
    representative_email_masked: Optional[str] = None
    suppressed_pending_jobs: int = 0


class EmailNotificationJobItem(BaseModel):
    """Clinic-scoped masked staff view of a durable email notification job."""

    job_id: UUID
    clinic_id: Optional[UUID] = None
    recipient_type: str
    recipient_masked: str
    notification_type: str
    language_code: str
    related_operation_id: Optional[UUID] = None
    related_appointment_id: Optional[UUID] = None
    scheduled_for_ist: str
    status: EmailJobStatus
    provider_name: str
    provider_message_id: Optional[str] = None
    attempts: int
    max_attempts: int
    last_error_code: Optional[str] = None
    last_error_message: Optional[str] = None
    suppression_reason: Optional[str] = None
    delivery_evidence: Optional[Dict[str, Any]] = None
    updated_at_ist: str


class StaffEmailNotificationsResponse(BaseModel):
    total: int
    provider_mode_note: str
    items: List[EmailNotificationJobItem] = Field(default_factory=list)


class EmailWorkerDispatchSummary(BaseModel):
    claimed: int = 0
    provider_accepted: int = 0
    suppressed: int = 0
    failed: int = 0
    uncertain: int = 0
