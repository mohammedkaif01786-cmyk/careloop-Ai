"""Verified Action Engine booking proposal, confirmation, and reconciliation endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.bookings import (
    AppointmentLookupResponse,
    AppointmentModificationConfirmRequest,
    AppointmentModificationOperationResponse,
    AppointmentModificationProposeResponse,
    BookingConfirmRequest,
    BookingOperationResponse,
    BookingProposeRequest,
    BookingProposeResponse,
    CancelProposeRequest,
    ReplacementSlotsResponse,
    RescheduleProposeRequest,
)
from app.services.appointment_modification_service import (
    confirm_and_execute_modification,
    list_authorized_appointments,
    list_replacement_slots,
    propose_cancellation,
    propose_reschedule,
    reconcile_modification_operation,
)
from app.services.booking_service import (
    confirm_and_execute_booking,
    propose_booking,
    reconcile_booking_operation,
)

router = APIRouter(prefix="/bookings", tags=["bookings"])


@router.post(
    "/propose",
    response_model=BookingProposeResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def propose_booking_endpoint(
    payload: BookingProposeRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> BookingProposeResponse:
    """Validate booking proposal and return single-use confirmation token (no DB booking created yet)."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return propose_booking(session=session, req=payload)


@router.post(
    "/confirm",
    response_model=BookingOperationResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def confirm_booking_endpoint(
    payload: BookingConfirmRequest,
    response: Response,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> BookingOperationResponse:
    """Persist intent, execute atomic booking transaction, and perform independent post-commit read-back."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    result = confirm_and_execute_booking(
        session=session,
        req=payload,
        idempotency_key=idempotency_key,
    )
    if result.status == "unknown":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.get("/operations/{operation_id}", response_model=BookingOperationResponse)
def get_booking_operation_status_endpoint(
    operation_id: UUID,
    session_id: UUID = Query(..., description="Owning session UUID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> BookingOperationResponse:
    """Authorized booking operation status and reconciliation by original operation_id."""
    session = validate_session_ownership(session_id, x_session_token)
    return reconcile_booking_operation(session=session, operation_id=operation_id)


# ---------------------------------------------------------------------------
# Phase 3: Authorized Appointment Lookup, Verified Rescheduling & Cancellation
# ---------------------------------------------------------------------------

@router.get("/appointments", response_model=AppointmentLookupResponse)
def list_authorized_appointments_endpoint(
    session_id: UUID = Query(..., description="Owning session UUID"),
    include_ineligible: bool = Query(default=True),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> AppointmentLookupResponse:
    """Retrieve appointments belonging strictly to the active verified patient context."""
    session = validate_session_ownership(session_id, x_session_token)
    return list_authorized_appointments(session=session, include_ineligible=include_ineligible)


@router.get("/appointments/{appointment_id}/replacement-slots", response_model=ReplacementSlotsResponse)
def list_replacement_slots_endpoint(
    appointment_id: UUID,
    session_id: UUID = Query(..., description="Owning session UUID"),
    allow_alternative_provider: bool = Query(default=False),
    limit: int = Query(default=12, ge=1, le=30),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> ReplacementSlotsResponse:
    """Retrieve replacement slots preferring the same doctor & clinic."""
    session = validate_session_ownership(session_id, x_session_token)
    return list_replacement_slots(
        session=session,
        appointment_id=appointment_id,
        allow_alternative_provider=allow_alternative_provider,
        limit=limit,
    )


@router.post(
    "/reschedule/propose",
    response_model=AppointmentModificationProposeResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def propose_reschedule_endpoint(
    payload: RescheduleProposeRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> AppointmentModificationProposeResponse:
    """Stage a durable verified rescheduling proposal requiring explicit confirmation."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return propose_reschedule(session=session, req=payload)


@router.post(
    "/reschedule/confirm",
    response_model=AppointmentModificationOperationResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def confirm_reschedule_endpoint(
    payload: AppointmentModificationConfirmRequest,
    response: Response,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> AppointmentModificationOperationResponse:
    """Execute verified atomic rescheduling with independent post-commit read-back."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    result = confirm_and_execute_modification(
        session=session,
        req=payload,
        expected_action_type="reschedule_appointment",
        idempotency_key=idempotency_key,
    )
    if result.status == "unknown":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post(
    "/cancel/propose",
    response_model=AppointmentModificationProposeResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def propose_cancel_endpoint(
    payload: CancelProposeRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> AppointmentModificationProposeResponse:
    """Stage a durable verified cancellation proposal requiring explicit confirmation."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    return propose_cancellation(session=session, req=payload)


@router.post(
    "/cancel/confirm",
    response_model=AppointmentModificationOperationResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def confirm_cancel_endpoint(
    payload: AppointmentModificationConfirmRequest,
    response: Response,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> AppointmentModificationOperationResponse:
    """Execute verified atomic cancellation & slot release with independent post-commit read-back."""
    session = validate_session_ownership(payload.session_id, x_session_token)
    result = confirm_and_execute_modification(
        session=session,
        req=payload,
        expected_action_type="cancel_appointment",
        idempotency_key=idempotency_key,
    )
    if result.status == "unknown":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.get("/modifications/{operation_id}", response_model=AppointmentModificationOperationResponse)
def reconcile_modification_endpoint(
    operation_id: UUID,
    session_id: UUID = Query(..., description="Owning session UUID"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> AppointmentModificationOperationResponse:
    """Reconcile an uncertain rescheduling or cancellation outcome by operation_id."""
    session = validate_session_ownership(session_id, x_session_token)
    return reconcile_modification_operation(session=session, operation_id=operation_id)
