"""Pydantic schemas for Day 3.6 Intelligent Patient Lifecycle Management."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

FamilyRelationship = Literal[
    "self", "mother", "father", "spouse", "brother", "sister", "child", "other"
]
PatientContextMode = Literal["new", "returning", "authorized_family"]
ContextAuthorizationStatus = Literal[
    "pending",
    "authorized_self",
    "authorized_representative",
    "authorized_guardian",
    "authorized_returning",
    "revoked",
    "declined",
]


class ActivePatientContextSummary(BaseModel):
    """Isolated patient context state for one active patient inside a reception session."""

    context_id: UUID
    session_id: UUID
    patient_id: Optional[UUID] = None
    caller_patient_id: Optional[UUID] = None
    relationship: FamilyRelationship = "self"
    patient_mode: PatientContextMode = "new"
    authorization_status: ContextAuthorizationStatus = "pending"
    representative_consent_given: bool = False
    minor_guardian_confirmed: bool = False
    display_name: Optional[str] = None
    mrn: Optional[str] = None
    active_request_label: Optional[str] = None
    active_followup_id: Optional[UUID] = None


class ConversationAppointmentSummaryItem(BaseModel):
    """Verified appointment receipt summary belonging to authorized patients in the conversation."""

    appointment_id: UUID
    operation_id: UUID
    patient_id: UUID
    patient_name: str
    relationship: FamilyRelationship = "self"
    provider_id: UUID
    provider_name: str
    specialty: str
    clinic_id: UUID
    clinic_name: str
    slot_start_utc: datetime
    slot_end_utc: datetime
    slot_start_ist: str
    slot_label_ist: str
    status: str
    attendance_status: str = "scheduled"
    followup_id: Optional[UUID] = None
    verified_post_commit: bool = True


class ConversationAppointmentSummaryResponse(BaseModel):
    """Authorized summary of separately verified appointments in this conversation."""

    session_id: UUID
    active_patient_id: Optional[UUID] = None
    caller_patient_id: Optional[UUID] = None
    total_verified: int
    appointments: List[ConversationAppointmentSummaryItem] = Field(default_factory=list)


class IssuePatientAccessCredentialRequest(BaseModel):
    """Staff request to issue a synthetic revocable returning-patient / representative code."""

    scope: Literal["self_only", "returning_and_representative", "guardian"] = (
        "returning_and_representative"
    )
    expires_days: int = Field(default=30, ge=1, le=90)


class IssuePatientAccessCredentialResponse(BaseModel):
    """One-time plain synthetic credential returned only upon creation; DB stores SHA-256 hash."""

    credential_id: UUID
    patient_id: UUID
    code_prefix: str
    access_code: str
    scope: str
    expires_at: datetime
    prototype_notice: str = (
        "Synthetic demonstration access credential only; not equivalent to production identity verification."
    )


class RevokeCredentialRequest(BaseModel):
    """Staff revocation of a synthetic returning-patient credential."""

    reason: str = Field(..., min_length=3, max_length=200)


class VerifyReturningPatientRequest(BaseModel):
    """Returning-patient synthetic credential verification request inside an active session."""

    access_code: str = Field(..., min_length=8, max_length=64)
    relationship: FamilyRelationship = "self"
    representative_consent_given: Optional[bool] = None
    minor_guardian_confirmed: Optional[bool] = None


class VerifyReturningPatientResponse(BaseModel):
    """Verified returning-patient session context update."""

    verified: bool
    active_context: ActivePatientContextSummary
    fsm_state: str
    workflow_stage: str
    appointments: List[ConversationAppointmentSummaryItem] = Field(default_factory=list)
    followups: List["FollowupItem"] = Field(default_factory=list)
    message: str


class SwitchPatientContextRequest(BaseModel):
    """Explicit patient-context switch inside one continuous reception conversation."""

    mode: Literal["self_new_booking", "new_family_member", "returning_patient"]
    relationship: FamilyRelationship = "self"
    representative_consent_given: Optional[bool] = None
    minor_guardian_confirmed: Optional[bool] = None
    access_code: Optional[str] = Field(default=None, min_length=8, max_length=64)
    preferred_language: Optional[str] = Field(default="en-IN", max_length=16)


class SwitchPatientContextResponse(BaseModel):
    """Outcome of switching or initializing a family/returning patient context."""

    active_context: ActivePatientContextSummary
    fsm_state: str
    workflow_stage: str
    collected_fields: Dict[str, Any] = Field(default_factory=dict)
    pending_confirmation_cleared: bool = True
    message: str


# --- Follow-up Management & Notifications ---

FollowupInstructionType = Literal[
    "specific_date", "after_days", "after_weeks", "after_months", "conditional"
]
FollowupConditionCode = Literal[
    "after_completing_medicines",
    "after_diagnostic_tests",
    "after_receiving_reports",
    "after_completing_treatment",
    "custom_clinician_condition",
]
FollowupStatus = Literal[
    "awaiting_clarification",
    "scheduled",
    "due",
    "booking_in_progress",
    "appointment_booked",
    "completed",
    "overdue",
    "withdrawn",
    "cancelled",
]


class ConsultationCompleteRequest(BaseModel):
    """Staff action recording that a synthetic appointment resulted in a completed consultation."""

    attendance_status: Literal["consultation_completed"] = "consultation_completed"
    note: Optional[str] = Field(default=None, max_length=200)


class FollowupCreateRequest(BaseModel):
    """Clinician-provided administrative follow-up recorded by authorized staff."""

    source_appointment_id: UUID
    clinician_instruction_provenance: str = Field(..., min_length=4, max_length=240)
    instruction_type: FollowupInstructionType
    specific_date_ist: Optional[date] = None
    interval_value: Optional[int] = Field(default=None, ge=1, le=365)
    condition_code: Optional[FollowupConditionCode] = None
    condition_label: Optional[str] = Field(default=None, max_length=120)
    window_days_after: int = Field(default=7, ge=0, le=90)
    enable_reminders: bool = True
    allow_alternative_provider: bool = False


class FollowupAmendRequest(BaseModel):
    """Authorized staff amendment of an existing follow-up date, interval, or status."""

    recommended_date_ist: Optional[date] = None
    instruction_type: Optional[FollowupInstructionType] = None
    interval_value: Optional[int] = Field(default=None, ge=1, le=365)
    status: Optional[Literal["scheduled", "due", "completed", "withdrawn", "cancelled"]] = None
    allow_alternative_provider: Optional[bool] = None
    amendment_reason: str = Field(..., min_length=4, max_length=240)


class FollowupItem(BaseModel):
    """Durable clinician-recommended administrative follow-up record."""

    id: UUID
    patient_id: UUID
    patient_name: str
    patient_mrn: Optional[str] = None
    source_appointment_id: UUID
    source_consultation_completed_at: datetime
    provider_id: UUID
    provider_name: str
    clinic_id: UUID
    clinic_name: str
    specialty: str
    recorded_by_staff_id: UUID
    clinician_instruction_provenance: str
    instruction_type: FollowupInstructionType
    interval_value: Optional[int] = None
    condition_code: Optional[str] = None
    condition_label: Optional[str] = None
    patient_reported_ready: bool = False
    patient_reported_ready_at: Optional[datetime] = None
    recommended_date_ist: Optional[date] = None
    recommended_date_display: Optional[str] = None
    window_start_ist: Optional[date] = None
    window_end_ist: Optional[date] = None
    status: FollowupStatus
    linked_appointment_id: Optional[UUID] = None
    linked_operation_id: Optional[UUID] = None
    requires_staff_intervention: bool = False
    intervention_reason: Optional[str] = None
    preferred_doctor_unavailable: bool = False
    allow_alternative_provider: bool = False
    reminder_consent_status: str = "not_requested"
    pending_reminder_jobs: int = 0
    sent_notifications: int = 0
    amended_count: int = 0
    amendment_reason: Optional[str] = None
    version: int = 1
    created_at: datetime
    updated_at: datetime


class FollowupListResponse(BaseModel):
    """List of follow-ups with bucketed counts derived from DB."""

    items: List[FollowupItem] = Field(default_factory=list)
    total: int


class FollowupAnalyticsSummary(BaseModel):
    """Database-derived follow-up and notification metrics with explicit denominators."""

    followups_recommended: int
    followups_eligible_for_reminders: int
    due_today_count: int
    overdue_count: int
    awaiting_clarification_count: int
    notifications_created_in_app: int
    notifications_delivered_by_channel: Dict[str, int] = Field(default_factory=dict)
    followups_rebooked_verified: int
    followup_consultations_completed: int
    administrative_intervention_required: int
    reminder_opt_out_count: int
    failed_reminder_jobs: int
    rebooking_rate_denominator: int
    rebooking_completion_ratio: Optional[float] = None


class NotificationPreferenceUpdateRequest(BaseModel):
    """Explicit patient-specific notification consent and preference update."""

    consent_action: Literal["grant", "decline", "revoke"]
    preferred_channel: Literal["in_app", "browser_push", "sms", "whatsapp", "email", "voice"] = "in_app"
    browser_push_opt_in: bool = False
    sms_opt_in: bool = False
    whatsapp_opt_in: bool = False
    email_opt_in: bool = False


class NotificationPreferenceResponse(BaseModel):
    """Persisted patient-specific reminder consent and preference summary."""

    patient_id: UUID
    reminder_consent_status: str
    consent_recorded_at: Optional[datetime] = None
    consent_revoked_at: Optional[datetime] = None
    preferred_channel: str
    browser_push_opt_in: bool
    sms_opt_in: bool
    whatsapp_opt_in: bool
    email_opt_in: bool
    snoozed_until: Optional[datetime] = None
    channel_availability_note: str = (
        "Genuine persistent in-app notifications active; external SMS/WhatsApp/Email dispatch not active without provider integration."
    )


class PatientNotificationItem(BaseModel):
    """Privacy-preserving in-app notification returned only to authorized patient session."""

    id: UUID
    followup_id: UUID
    patient_id: UUID
    channel: str
    delivery_status: str
    title_en: str
    title_hi: str
    title_kn: str
    body_en: str
    body_hi: str
    body_kn: str
    recommended_date_ist: Optional[date] = None
    recommended_date_display: Optional[str] = None
    followup_status: Optional[str] = None
    specialty: Optional[str] = None
    provider_name: Optional[str] = None
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime


class NotificationInboxResponse(BaseModel):
    """Authorized patient notification inbox & reminder consent preferences."""

    patient_id: UUID
    unread_count: int
    notifications: List[PatientNotificationItem] = Field(default_factory=list)
    preferences: NotificationPreferenceResponse
    followups: List[FollowupItem] = Field(default_factory=list)


class SnoozeReminderRequest(BaseModel):
    """Snooze a reminder for a bounded number of hours or days."""

    snooze_hours: int = Field(default=24, ge=1, le=168)


class FollowupRebookStartResponse(BaseModel):
    """Prefilled authorized rebooking slots for an eligible follow-up."""

    followup: FollowupItem
    same_doctor_available: bool
    slots: List[Any] = Field(default_factory=list)
    alternative_slots: List[Any] = Field(default_factory=list)
    availability_notice: str
    requires_staff_assistance: bool = False


class DemoReminderTriggerRequest(BaseModel):
    """Development/staff-restricted controlled synthetic due-reminder execution."""

    followup_id: UUID
    reminder_type: Literal["3_days_before", "1_day_before", "due_date"] = "due_date"
    run_worker_now: bool = True


class ReminderWorkerRunResponse(BaseModel):
    """Structured telemetry result for a single reminder worker sweep."""

    claimed: int = 0
    sent_in_app: int = 0
    suppressed: int = 0
    retried: int = 0
    escalated: int = 0
    errors: int = 0
    duration_ms: float = 0.0
