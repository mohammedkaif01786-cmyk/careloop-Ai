"""Pydantic schemas for Phase 6: Unified Staff Operations Console & Versioned Knowledge Management."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

KnowledgeRevisionStatus = Literal["draft", "published", "archived", "rejected"]


class UnifiedOperationsOverviewResponse(BaseModel):
    """Clinic-scoped live database-derived operational counts (zero fabricated statistics)."""

    scope_mode: str
    effective_clinic_id: Optional[UUID] = None
    refreshed_at_ist: str
    refresh_mode: Literal["manual_or_periodic_poll"] = "manual_or_periodic_poll"
    todays_appointments: int = 0
    upcoming_appointments: int = 0
    pending_handoffs: int = 0
    unassigned_handoffs: int = 0
    overdue_urgent_handoffs: int = 0
    pending_callbacks: int = 0
    expired_callback_windows: int = 0
    pending_lab_reports: int = 0


class MonitoredConversationItem(BaseModel):
    """Minimized, redacted conversation metadata for authorized staff monitoring."""

    session_id: UUID
    conversation_reference: str
    clinic_id: Optional[UUID] = None
    clinic_name: Optional[str] = None
    preferred_language: str = "en-IN"
    fsm_state: str
    is_locked_clinical: bool = False
    last_activity_ist: str
    pending_action_type: Optional[str] = None
    handoff_status: Optional[str] = None
    latest_operation_id: Optional[UUID] = None
    recovery_status: Optional[str] = None


class MonitoredConversationListResponse(BaseModel):
    """List of clinic-scoped redacted conversations (explicitly non-streaming)."""

    total: int
    refresh_mode: Literal["manual_or_periodic_poll"] = "manual_or_periodic_poll"
    privacy_notice: str
    items: List[MonitoredConversationItem] = Field(default_factory=list)


class RedactedLedgerEntryItem(BaseModel):
    """Minimized redacted ledger summary (never raw transcripts, tokens, or raw PII)."""

    seq: int
    event_type: str
    input_channel: str
    redacted_summary: str
    error_code: Optional[str] = None
    created_at_ist: str


class MonitoredConversationDetailResponse(BaseModel):
    """Authorized redacted conversation detail view."""

    conversation: MonitoredConversationItem
    redacted_timeline: List[RedactedLedgerEntryItem] = Field(default_factory=list)


class UnifiedWorkQueueItem(BaseModel):
    """Single item in the unified priority queue (reusing handoff_tickets & callback_requests)."""

    item_kind: Literal["handoff", "callback"]
    item_id: UUID
    reference: str
    clinic_id: Optional[UUID] = None
    clinic_name: Optional[str] = None
    department_queue: str
    priority: str
    status: str
    assigned_staff_id: Optional[UUID] = None
    acknowledged: bool = False
    timing_kind: Literal["urgent_handoff_sla", "callback_window_expiry"]
    deadline_ist: Optional[str] = None
    is_overdue: bool = False
    summary: str
    version: int = 1


class UnifiedWorkQueueResponse(BaseModel):
    """Unified priority work queue preserving distinct handoff SLA vs callback window semantics."""

    total: int
    overdue_handoff_count: int
    expired_callback_count: int
    items: List[UnifiedWorkQueueItem] = Field(default_factory=list)


class KnowledgeRevisionItem(BaseModel):
    """Versioned hospital knowledge revision record."""

    revision_id: UUID
    entry_key: str
    clinic_id: Optional[UUID] = None
    clinic_name: str
    department: str
    category: str
    version_number: int
    status: KnowledgeRevisionStatus
    answers_json: Dict[str, str]
    aliases_json: List[str] = Field(default_factory=list)
    source_reference: str
    escalation_destination: str
    review_notes: Optional[str] = None
    created_by_staff_id: Optional[UUID] = None
    published_by_staff_id: Optional[UUID] = None
    published_at_ist: Optional[str] = None
    archived_at_ist: Optional[str] = None
    row_version: int = 1
    is_synthetic: bool = True
    updated_at_ist: str


class KnowledgeAuditEventItem(BaseModel):
    """Immutable audit record for knowledge draft/edit/publish/archive/rollback."""

    event_id: UUID
    revision_id: UUID
    entry_key: str
    version_number: int
    action: str
    previous_status: Optional[str] = None
    new_status: str
    actor_staff_id: Optional[UUID] = None
    notes: Optional[str] = None
    created_at_ist: str


class KnowledgeRevisionListResponse(BaseModel):
    """Versioned staff knowledge catalog + immutable audit events."""

    total: int
    revisions: List[KnowledgeRevisionItem] = Field(default_factory=list)
    audit_events: List[KnowledgeAuditEventItem] = Field(default_factory=list)


class KnowledgeDraftCreateRequest(BaseModel):
    """Create a new draft revision for a hospital knowledge entry."""

    entry_key: str = Field(..., min_length=3, max_length=64)
    clinic_id: Optional[UUID] = None
    clinic_name: str = Field(..., min_length=2, max_length=160)
    department: str = Field(..., min_length=2, max_length=80)
    category: Literal[
        "directions",
        "visiting_hours",
        "billing",
        "insurance",
        "test_preparation",
        "sample_collection",
        "policies",
    ]
    answers_json: Dict[str, str]
    aliases_json: List[str] = Field(default_factory=list)
    source_reference: str = Field(..., min_length=3, max_length=64)
    escalation_destination: str = Field(default="RECEPTION", max_length=40)
    review_notes: Optional[str] = Field(default=None, max_length=300)


class KnowledgeDraftUpdateRequest(BaseModel):
    """Edit an existing draft revision (never edits published revisions directly)."""

    answers_json: Dict[str, str]
    aliases_json: Optional[List[str]] = None
    review_notes: Optional[str] = Field(default=None, max_length=300)
    expected_row_version: int = Field(..., ge=1)


class KnowledgePublishRequest(BaseModel):
    """Explicit confirmation to atomically publish an approved draft revision."""

    confirm_publish: bool
    expected_row_version: int = Field(..., ge=1)
    review_notes: Optional[str] = Field(default=None, max_length=300)


class KnowledgeArchiveRequest(BaseModel):
    """Archive an obsolete knowledge revision."""

    reason: Optional[str] = Field(default=None, max_length=240)
    expected_row_version: int = Field(..., ge=1)
