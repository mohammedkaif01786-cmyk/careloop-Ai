"""Authenticated patient lifecycle endpoints: multi-patient context switching, returning verification, follow-ups, and inbox."""

from __future__ import annotations

from typing import Any, Dict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.database import get_db_connection
from app.core.security import enforce_request_size_limit, require_patient_session
from app.schemas.lifecycle import (
    ActivePatientContextSummary,
    ConversationAppointmentSummaryResponse,
    FollowupRebookStartResponse,
    NotificationInboxResponse,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdateRequest,
    PatientNotificationItem,
    SnoozeReminderRequest,
    SwitchPatientContextRequest,
    SwitchPatientContextResponse,
    VerifyReturningPatientRequest,
    VerifyReturningPatientResponse,
)
from app.services.followup_service import (
    prepare_followup_rebooking,
    report_conditional_followup_ready,
)
from app.services.notification_service import (
    list_patient_notifications_inbox,
    mark_patient_notification_read,
    snooze_patient_reminders,
    update_notification_preferences,
)
from app.services.patient_context_service import (
    get_active_context_summary,
    list_session_verified_appointments,
    switch_patient_context,
    verify_returning_patient_credential,
)
from app.services.recovery_ledger import append_ledger_event

router = APIRouter(prefix="/sessions", tags=["patient-lifecycle"])


def _require_verified_patient(session: Dict[str, Any]) -> UUID:
    pid = session.get("patient_id")
    if not pid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "patient_authorization_required",
                "message": "Register or verify your patient profile before accessing notifications or follow-ups.",
            },
        )
    return pid if isinstance(pid, UUID) else UUID(str(pid))


@router.get("/{session_id}/contexts/active", response_model=ActivePatientContextSummary)
def get_active_context_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> ActivePatientContextSummary:
    """Return active isolated patient context inside the authenticated reception session."""
    return get_active_context_summary(session)


@router.post(
    "/{session_id}/contexts/switch",
    response_model=SwitchPatientContextResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def switch_patient_context_endpoint(
    payload: SwitchPatientContextRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> SwitchPatientContextResponse:
    """Switch active patient inside one conversation (self another booking, family member, or returning verification)."""
    return switch_patient_context(session, payload)


@router.post(
    "/{session_id}/returning/verify",
    response_model=VerifyReturningPatientResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def verify_returning_patient_endpoint(
    payload: VerifyReturningPatientRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> VerifyReturningPatientResponse:
    """Verify high-entropy synthetic returning-patient/representative credential (non-enumerating)."""
    return verify_returning_patient_credential(
        session,
        access_code=payload.access_code,
        relationship=payload.relationship,
        representative_consent_given=payload.representative_consent_given,
        minor_guardian_confirmed=payload.minor_guardian_confirmed,
    )


@router.get("/{session_id}/appointments", response_model=ConversationAppointmentSummaryResponse)
def list_session_appointments_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> ConversationAppointmentSummaryResponse:
    """List verified appointments strictly scoped to authorized patients in this conversation."""
    return list_session_verified_appointments(session)


@router.post("/{session_id}/end")
def end_conversation_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> Dict[str, Any]:
    """Politely close conversation UI flow while preserving all verified appointments and safety rules."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE conversation_sessions SET conversation_closed = true, updated_at = now() WHERE id = %s",
                (str(session["id"]),),
            )
        append_ledger_event(
            conn,
            session_id=session["id"],
            event_type="conversation_closed",
            input_channel="system",
            redacted_summary="Patient ended conversation politely; verified appointments preserved.",
        )
        conn.commit()
    return {"closed": True, "session_id": str(session["id"])}


@router.get("/{session_id}/notifications", response_model=NotificationInboxResponse)
def list_patient_notifications_endpoint(
    session: Dict[str, Any] = Depends(require_patient_session),
) -> NotificationInboxResponse:
    """Load privacy-preserving in-app notifications & follow-ups strictly for authorized active patient."""
    pid = _require_verified_patient(session)
    return list_patient_notifications_inbox(patient_id=pid)


@router.post(
    "/{session_id}/notifications/{notification_id}/read",
    response_model=PatientNotificationItem,
)
def mark_notification_read_endpoint(
    notification_id: UUID,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> PatientNotificationItem:
    """Mark an in-app notification as read strictly within authorized patient scope."""
    pid = _require_verified_patient(session)
    return mark_patient_notification_read(notification_id=notification_id, patient_id=pid)


@router.put(
    "/{session_id}/notifications/preferences",
    response_model=NotificationPreferenceResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def update_notification_preferences_endpoint(
    payload: NotificationPreferenceUpdateRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> NotificationPreferenceResponse:
    """Grant, decline, or revoke patient-specific administrative follow-up reminder consent."""
    pid = _require_verified_patient(session)
    return update_notification_preferences(patient_id=pid, session_id=session["id"], req=payload)


@router.post(
    "/{session_id}/notifications/snooze",
    response_model=NotificationPreferenceResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def snooze_notifications_endpoint(
    payload: SnoozeReminderRequest,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> NotificationPreferenceResponse:
    """Defer pending follow-up reminders politely without cancelling recommended follow-ups."""
    pid = _require_verified_patient(session)
    return snooze_patient_reminders(
        patient_id=pid,
        session_id=session["id"],
        snooze_hours=payload.snooze_hours,
    )


@router.post(
    "/{session_id}/followups/{followup_id}/rebook",
    response_model=FollowupRebookStartResponse,
)
def start_followup_rebooking_endpoint(
    followup_id: UUID,
    session: Dict[str, Any] = Depends(require_patient_session),
) -> FollowupRebookStartResponse:
    """Open authorized follow-up rebooking with same-doctor slots without skipping confirmation."""
    return prepare_followup_rebooking(session=session, followup_id=followup_id)


@router.post(
    "/{session_id}/followups/{followup_id}/ready",
)
def report_conditional_ready_endpoint(
    followup_id: UUID,
    session: Dict[str, Any] = Depends(require_patient_session),
):
    """Allow an authorized patient to notify reception they are ready to schedule a conditional follow-up."""
    pid = _require_verified_patient(session)
    return report_conditional_followup_ready(
        followup_id=followup_id,
        patient_id=pid,
        session_id=session["id"],
    )
