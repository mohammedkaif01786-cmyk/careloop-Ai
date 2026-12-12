"""Pydantic schemas for authorized synthetic laboratory report status tracking (Phase 4).

Strictly administrative status metadata only — zero laboratory measurement values
or clinical interpretations.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field

LabReportStatus = Literal[
    "ordered",
    "sample_collected",
    "processing",
    "ready",
    "delayed",
    "cancelled",
]


class LabReportItem(BaseModel):
    """Authorized administrative laboratory report status record (synthetic demo only)."""

    report_id: UUID
    report_reference: str
    patient_id: UUID
    patient_name: Optional[str] = None
    patient_mrn: Optional[str] = None
    clinic_id: UUID
    clinic_name: str
    test_name: str
    collected_at_utc: Optional[datetime] = None
    collected_at_ist: Optional[str] = None
    status: LabReportStatus
    expected_available_at_utc: Optional[datetime] = None
    expected_available_at_ist: Optional[str] = None
    ready_at_utc: Optional[datetime] = None
    ready_at_ist: Optional[str] = None
    delay_reason: Optional[str] = None
    collection_instructions: str
    updated_by_staff_id: Optional[UUID] = None
    version: int = 1
    is_synthetic: bool = True
    updated_at_utc: datetime
    updated_at_ist: str


class PatientLabReportsResponse(BaseModel):
    """Authorized patient-context lab reports listing."""

    patient_id: UUID
    total: int
    synthetic_demo_notice: str
    reports: List[LabReportItem] = Field(default_factory=list)


class LabReportStatusEventItem(BaseModel):
    """Immutable audit record of a single laboratory report status transition."""

    event_id: UUID
    report_id: UUID
    previous_status: Optional[str] = None
    new_status: LabReportStatus
    expected_available_at_ist: Optional[str] = None
    reason: Optional[str] = None
    actor_type: str
    actor_id: str
    created_at_utc: datetime
    created_at_ist: str


class StaffLabReportsResponse(BaseModel):
    """Clinic-scoped staff view of synthetic laboratory report statuses."""

    total: int
    items: List[LabReportItem] = Field(default_factory=list)


class StaffLabReportDetailResponse(BaseModel):
    """Detailed staff view of a laboratory report including immutable audit trail."""

    report: LabReportItem
    history: List[LabReportStatusEventItem] = Field(default_factory=list)


class StaffLabReportUpdateRequest(BaseModel):
    """Authorized staff status transition payload."""

    new_status: LabReportStatus
    expected_available_at: Optional[datetime] = None
    reason: Optional[str] = Field(default=None, max_length=240)
    expected_version: Optional[int] = Field(default=None, ge=1)
