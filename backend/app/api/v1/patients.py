"""Consent-based synthetic patient registration endpoints."""

from fastapi import APIRouter, Depends, Header

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.patients import (
    PatientRegisterConfirmRequest,
    PatientRegisterConfirmResponse,
    PatientRegisterProposeRequest,
    PatientRegisterProposeResponse,
)
from app.services.patient_service import (
    confirm_patient_registration,
    propose_patient_registration,
)

router = APIRouter(prefix="/patients", tags=["patients"])


@router.post(
    "/register/propose",
    response_model=PatientRegisterProposeResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def propose_registration_endpoint(
    payload: PatientRegisterProposeRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> PatientRegisterProposeResponse:
    """Validate synthetic patient registration details and issue confirmation token."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return propose_patient_registration(session=session, req=payload)


@router.post(
    "/register/confirm",
    response_model=PatientRegisterConfirmResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def confirm_registration_endpoint(
    payload: PatientRegisterConfirmRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> PatientRegisterConfirmResponse:
    """Confirm or reject pending synthetic patient registration."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return confirm_patient_registration(
        session=session,
        req=payload,
        idempotency_key=idempotency_key,
    )
