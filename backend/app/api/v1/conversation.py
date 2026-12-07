"""Session-authorized Conversation Orchestrator HTTP endpoint."""

from __future__ import annotations

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from psycopg_pool import PoolTimeout

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.conversation import (
    ConversationTurnRequest,
    ConversationTurnResponse,
    SafetyStatusSummary,
    SessionStageInfo,
)
from app.schemas.safety import (
    ClinicalClassification,
    DestinationQueue,
    HandoffTicketResult,
    TicketDeliveryState,
)
from app.services.clinical_safety import EMERGENCY_112_GUIDANCE, classify_patient_input
from app.services.conversation_service import process_conversation_turn

router = APIRouter(prefix="/conversation", tags=["conversation"])

SCOPE_NOTICE = (
    "CareLoop AI is an administrative receptionist, not a diagnostic or clinical triage tool. "
    "Automated pre-screening cannot detect every medical emergency."
)


@router.post(
    "/turn",
    response_model=ConversationTurnResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def conversation_turn_endpoint(
    payload: ConversationTurnRequest,
    response: Response,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
    idempotency_key: str = Header(default="", alias="Idempotency-Key"),
) -> ConversationTurnResponse:
    """Process one deterministic + NLU-assisted conversation turn.

    - Requires valid X-Session-Token before checking idempotency cache or private session state.
    - Requires a session-scoped Idempotency-Key header (>= 8 chars).
    - Delivers generic 112 safety guidance on unauthenticated emergencies (401) or DB outage.
    """
    if not idempotency_key or len(idempotency_key.strip()) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "missing_idempotency_key",
                "message": "Idempotency-Key header (minimum 8 characters) is required for conversation turns.",
            },
        )

    try:
        session = validate_session_ownership(payload.session_id, x_session_token)
    except HTTPException as auth_exc:
        if auth_exc.status_code == status.HTTP_401_UNAUTHORIZED:
            classification, _ = classify_patient_input(payload.message)
            if classification in {
                ClinicalClassification.POSSIBLE_EMERGENCY,
                ClinicalClassification.CLINICAL_ADVICE_REQUEST,
                ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
            }:
                base_detail = dict(auth_exc.detail) if isinstance(auth_exc.detail, dict) else {"error": "unauthorized"}
                base_detail.update(
                    {
                        "emergency_guidance_shown": True,
                        "emergency_guidance_code": "112",
                        "emergency_guidance": EMERGENCY_112_GUIDANCE,
                        "scope_notice": SCOPE_NOTICE,
                    }
                )
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=base_detail) from auth_exc
        raise
    except (psycopg.OperationalError, psycopg.InterfaceError, PoolTimeout, RuntimeError) as db_exc:
        classification, _ = classify_patient_input(payload.message)
        if classification in {
            ClinicalClassification.POSSIBLE_EMERGENCY,
            ClinicalClassification.CLINICAL_ADVICE_REQUEST,
            ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
        }:
            return ConversationTurnResponse(
                assistant_message=EMERGENCY_112_GUIDANCE,
                session_state=SessionStageInfo(
                    fsm_state="UNVERIFIED_DB_OUTAGE",
                    workflow_stage="ESCALATED",
                    consent_status="unknown",
                    patient_id=None,
                    last_checkpoint_seq=0,
                ),
                collected_fields={},
                missing_fields=[],
                permitted_next_action="call_112_emergency_services",
                safety_status=SafetyStatusSummary(
                    classification=classification,
                    is_locked_clinical=True,
                    emergency_guidance_shown=True,
                    emergency_guidance_code="112",
                    guidance_message=EMERGENCY_112_GUIDANCE,
                ),
                handoff_status=HandoffTicketResult(
                    delivery_state=TicketDeliveryState.TICKET_PERSISTENCE_FAILED,
                    persisted=False,
                    session_id=payload.session_id,
                    reason_code="clinical_escalation",
                    priority="stat" if classification == ClinicalClassification.POSSIBLE_EMERGENCY else "urgent",
                    destination_queue=(
                        DestinationQueue.EMERGENCY_ASSISTANCE
                        if classification == ClinicalClassification.POSSIBLE_EMERGENCY
                        else DestinationQueue.CLINICAL_STAFF
                    ),
                    error_detail=type(db_exc).__name__,
                    status_message="Database unavailable; escalation ticket could not be saved. Call 112 immediately if urgent.",
                ),
                recovery_pending=False,
                nlu_status="not_invoked_db_outage",
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "database_unavailable",
                "message": "Service temporarily unavailable; cannot verify session.",
            },
        ) from db_exc

    result = process_conversation_turn(
        session=session,
        req=payload,
        turn_idempotency_key=idempotency_key,
    )
    if result.recovery_pending:
        response.status_code = status.HTTP_202_ACCEPTED
    return result
