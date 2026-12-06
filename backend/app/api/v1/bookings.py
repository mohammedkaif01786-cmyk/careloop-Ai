"""Verified Action Engine booking proposal, confirmation, and reconciliation endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.bookings import (
    BookingConfirmRequest,
    BookingOperationResponse,
    BookingProposeRequest,
    BookingProposeResponse,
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
