"""Authenticated patient-session laboratory report status API endpoints (Phase 4)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Header, Query

from app.core.security import validate_session_ownership
from app.schemas.lab_reports import LabReportItem, PatientLabReportsResponse
from app.services.lab_report_service import (
    get_authorized_patient_report,
    list_authorized_patient_reports,
)

router = APIRouter(prefix="/lab-reports", tags=["lab-reports"])


@router.get("", response_model=PatientLabReportsResponse)
def list_my_lab_reports_endpoint(
    session_id: UUID = Query(..., description="Owning session UUID"),
    preferred_language: str = Query(default="en-IN", max_length=16),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> PatientLabReportsResponse:
    """List synthetic laboratory report statuses for the active verified patient context only."""
    session = validate_session_ownership(session_id, x_session_token)
    return list_authorized_patient_reports(session=session, preferred_language=preferred_language)


@router.get("/{report_id}", response_model=LabReportItem)
def get_my_lab_report_endpoint(
    report_id: UUID,
    session_id: UUID = Query(..., description="Owning session UUID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> LabReportItem:
    """Retrieve a specific laboratory report only if owned by the active verified patient."""
    session = validate_session_ownership(session_id, x_session_token)
    return get_authorized_patient_report(session=session, report_id=report_id)
