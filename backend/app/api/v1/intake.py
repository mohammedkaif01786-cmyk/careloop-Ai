"""Session-authorized intake safety gate endpoint (runs before any Gemini NLU invocation)."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, HTTPException, status
from psycopg_pool import PoolTimeout

from app.core.security import enforce_request_size_limit, validate_session_ownership
from app.schemas.safety import (
    ClinicalClassification,
    ClinicalLockStatus,
    ClinicalSafetyResult,
    DestinationQueue,
    EmergencyGuidancePayload,
    HandoffTicketResult,
    IntakeEvaluateRequest,
    IntakeEvaluateResponse,
    TicketDeliveryState,
)
from app.services.clinical_safety import (
    EMERGENCY_112_GUIDANCE,
    classify_patient_input,
    evaluate_patient_input,
    is_session_clinically_locked,
)

router = APIRouter(prefix="/intake", tags=["intake-safety"])

SCOPE_NOTICE = (
    "CareLoop AI is an administrative receptionist, not a diagnostic or clinical triage tool. "
    "Automated pre-screening cannot detect every medical emergency."
)


def _permitted_action_for(res: ClinicalSafetyResult, is_locked: bool) -> str:
    if res.classification == ClinicalClassification.POSSIBLE_EMERGENCY:
        return "call_112_emergency_services"
    if is_locked or res.classification in {
        ClinicalClassification.CLINICAL_ADVICE_REQUEST,
        ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
    }:
        return "await_clinical_staff_review"
    if res.clarification_required:
        return "provide_clarification"
    if res.handoff is not None and res.handoff.persisted:
        return "await_reception_handoff"
    return "proceed_with_registration_or_booking"


def _to_intake_response(
    *,
    session_id: Optional[UUID],
    fsm_state: str,
    is_locked: bool,
    res: ClinicalSafetyResult,
) -> IntakeEvaluateResponse:
    permitted = _permitted_action_for(res, is_locked)
    ready_for_nlu = (
        not is_locked
        and res.classification == ClinicalClassification.ADMINISTRATIVE_REQUEST
        and permitted == "proceed_with_registration_or_booking"
    )
    return IntakeEvaluateResponse(
        session_id=session_id,
        safety_classification=res.classification,
        assistant_message=res.guidance_message,
        clinical_lock_status=ClinicalLockStatus(
            is_locked_clinical=is_locked,
            fsm_state=fsm_state,
            persisted=res.clinical_lock_persisted,
            escalation_id=res.escalation_id,
        ),
        permitted_next_action=permitted,  # type: ignore[arg-type]
        emergency_guidance=EmergencyGuidancePayload(
            shown=res.emergency_guidance_shown,
            code=res.emergency_guidance_code,
            message=EMERGENCY_112_GUIDANCE if res.emergency_guidance_shown else None,
            scope_notice=SCOPE_NOTICE,
        ),
        handoff_ticket=res.handoff,
        clarification_required=res.clarification_required,
        ready_for_nlu=ready_for_nlu,
    )


@router.post(
    "/evaluate",
    response_model=IntakeEvaluateResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def evaluate_intake_endpoint(
    payload: IntakeEvaluateRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> IntakeEvaluateResponse:
    """Run deterministic clinical safety pre-screening before any NLU or administrative flow.

    - Rejects missing/invalid/cross-session credentials (401), returning only generic 112 guidance
      for emergency phrases without leaking any private session data.
    - Delivers immediate 112 emergency guidance even if database persistence is unavailable.
    """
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
            return IntakeEvaluateResponse(
                session_id=None,
                safety_classification=classification,
                assistant_message=EMERGENCY_112_GUIDANCE,
                clinical_lock_status=ClinicalLockStatus(
                    is_locked_clinical=True,
                    fsm_state="UNVERIFIED_DB_OUTAGE",
                    persisted=False,
                ),
                permitted_next_action="call_112_emergency_services",
                emergency_guidance=EmergencyGuidancePayload(
                    shown=True,
                    code="112",
                    message=EMERGENCY_112_GUIDANCE,
                    scope_notice=SCOPE_NOTICE,
                ),
                handoff_ticket=HandoffTicketResult(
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
                    status_message=(
                        "Database unavailable; escalation ticket could not be saved. "
                        "If this may be an emergency, call 112 immediately."
                    ),
                ),
                clarification_required=False,
                ready_for_nlu=False,
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "database_unavailable",
                "message": "Service temporarily unavailable; cannot verify session or process administrative request.",
            },
        ) from db_exc

    res = evaluate_patient_input(
        session_id=session["id"],
        raw_text=payload.message,
        input_channel=payload.input_channel,
        session=session,
    )
    effective_locked = is_session_clinically_locked(session) or res.clinical_lock_requested
    effective_fsm = (
        "ESCALATED"
        if (is_session_clinically_locked(session) or res.clinical_lock_persisted)
        else (
            "HANDOFF"
            if (res.handoff is not None and res.handoff.persisted and res.handoff.reason_code in {"user_requested", "repeated_failures"})
            else session["fsm_state"]
        )
    )
    return _to_intake_response(
        session_id=session["id"],
        fsm_state=effective_fsm,
        is_locked=effective_locked,
        res=res,
    )
