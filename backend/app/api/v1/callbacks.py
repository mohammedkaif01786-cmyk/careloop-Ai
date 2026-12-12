"""Authenticated patient-session callback request & public after-hours status endpoints (Phase 5)."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.callbacks import (
    AfterHoursStatusResponse,
    CallbackCancelRequest,
    CallbackClinicsResponse,
    CallbackConfirmRequest,
    CallbackOperationResponse,
    CallbackProposeRequest,
    CallbackProposeResponse,
    CallbackRequestItem,
    PatientCallbacksResponse,
)
from app.services.callback_and_routing_service import (
    cancel_patient_callback,
    confirm_and_execute_callback,
    evaluate_clinic_operating_status,
    list_callback_clinics,
    list_patient_callbacks,
    propose_callback,
    reconcile_callback_operation,
)

router = APIRouter(prefix="/callbacks", tags=["callbacks"])


@router.get("/clinics", response_model=CallbackClinicsResponse)
def list_callback_clinics_endpoint() -> CallbackClinicsResponse:
    """Return authoritative clinics from PostgreSQL for callback selection."""
    return list_callback_clinics()


@router.get("/after-hours-status", response_model=AfterHoursStatusResponse)
def get_after_hours_status_endpoint(
    clinic_id: Optional[str] = Query(default=None),
    preferred_language: str = Query(default="en-IN", max_length=16),
) -> AfterHoursStatusResponse:
    """Return clinic open/closed status & next eligible callback window from authoritative DB clinic hours."""
    return evaluate_clinic_operating_status(clinic_id=clinic_id, preferred_language=preferred_language)


@router.get("", response_model=PatientCallbacksResponse)
def list_my_callbacks_endpoint(
    session_id: UUID = Query(..., description="Owning session UUID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> PatientCallbacksResponse:
    """List verified callback requests belonging strictly to this session / active patient."""
    session = validate_session_ownership(session_id, x_session_token)
    return list_patient_callbacks(session=session)


@router.post(
    "/propose",
    response_model=CallbackProposeResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def propose_callback_endpoint(
    payload: CallbackProposeRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> CallbackProposeResponse:
    """Validate callback consent & IST window and stage durable proposal awaiting explicit confirmation."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return propose_callback(session=session, req=payload)


@router.post(
    "/confirm",
    response_model=CallbackOperationResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def confirm_callback_endpoint(
    payload: CallbackConfirmRequest,
    response: Response,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> CallbackOperationResponse:
    """Persist verified callback request with Idempotency-Key & independent post-commit read-back."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    result = confirm_and_execute_callback(
        session=session,
        req=payload,
        idempotency_key=idempotency_key,
    )
    if result.status == "unknown":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.get("/operations/{operation_id}", response_model=CallbackOperationResponse)
def reconcile_callback_endpoint(
    operation_id: UUID,
    session_id: UUID = Query(..., description="Owning session UUID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> CallbackOperationResponse:
    """Reconcile an uncertain callback submission by original operation_id."""
    session = validate_session_ownership(session_id, x_session_token)
    return reconcile_callback_operation(session=session, operation_id=operation_id)


@router.post(
    "/{callback_id}/cancel",
    response_model=CallbackRequestItem,
    dependencies=[Depends(enforce_request_size_limit)],
)
def cancel_callback_endpoint(
    callback_id: UUID,
    payload: CallbackCancelRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> CallbackRequestItem:
    """Cancel an eligible callback request with explicit confirmation."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return cancel_patient_callback(session=session, callback_id=callback_id, req=payload)
