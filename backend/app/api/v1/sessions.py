"""Session lifecycle, consent recording, and authorized recovery endpoints."""

from typing import Any, Dict
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.security import enforce_request_size_limit, require_patient_session
from app.schemas.email_notifications import (
    PatientEmailPreferencesResponse,
    PatientEmailPreferencesUpdateRequest,
)
from app.schemas.sessions import (
    ConsentActionRequest,
    ConsentActionResponse,
    SessionCreateRequest,
    SessionCreateResponse,
    SessionRecoverResponse,
    SessionStatusResponse,
)
from app.services.email_notification_service import update_patient_email_preferences
from app.services.patient_service import record_patient_consent
from app.services.session_service import (
    build_session_status,
    create_patient_session,
    recover_authorized_session,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post(
    "",
    response_model=SessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_request_size_limit)],
)
def create_session_endpoint(payload: SessionCreateRequest) -> SessionCreateResponse:
    """Create a new patient intake session and return a one-time X-Session-Token."""
    return create_patient_session(channel=payload.channel)


@router.get("/{session_id}", response_model=SessionStatusResponse)
def get_session_status_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> SessionStatusResponse:
    """Return authorized session status (requires X-Session-Token)."""
    return build_session_status(session)


@router.get("/{session_id}/recover", response_model=SessionRecoverResponse)
def recover_session_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> SessionRecoverResponse:
    """Restore session checkpoint and minimal ledger history (requires X-Session-Token)."""
    return recover_authorized_session(session)


@router.post(
    "/{session_id}/consent",
    response_model=ConsentActionResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def record_consent_endpoint(
    session_id: UUID,
    payload: ConsentActionRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> ConsentActionResponse:
    """Record explicit patient consent grant, decline, or withdrawal."""
    _ = session_id  # Validated in require_patient_session
    return record_patient_consent(session=session, req=payload)


@router.patch(
    "/{session_id}/email-preferences",
    response_model=PatientEmailPreferencesResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def update_email_preferences_endpoint(
    session_id: UUID,
    payload: PatientEmailPreferencesUpdateRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> PatientEmailPreferencesResponse:
    """Update optional patient email, separate appointment/follow-up opt-ins, or withdraw consent."""
    _ = session_id  # Validated in require_patient_session
    return update_patient_email_preferences(session=session, req=payload)
