"""Deterministic Conversation Orchestrator integrating sessions, safety, Gemini NLU, registration, and VAE."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import canonical_request_hash
from app.schemas.bookings import AvailableSlotItem, BookingConfirmRequest, BookingOperationResponse, BookingProposeRequest
from app.schemas.conversation import (
    ConversationTurnRequest,
    ConversationTurnResponse,
    PendingConfirmationPayload,
    SafetyStatusSummary,
    SessionStageInfo,
)
from app.schemas.nlu import ExtractedNLUFields, GeminiNLUResponse, NLUExtractionPayload
from app.schemas.patients import PatientRegisterConfirmRequest, PatientRegisterProposeRequest
from app.schemas.safety import ClinicalClassification, DestinationQueue
from app.schemas.sessions import ConsentActionRequest
from app.services.availability_service import IST_TZ, list_available_slots
from app.services.booking_service import confirm_and_execute_booking, propose_booking
from app.services.demographic_parser import extract_local_demographics, parse_dob_indian
from app.services.clinical_safety import (
    EMERGENCY_112_GUIDANCE,
    classify_patient_input,
    evaluate_patient_input,
    is_session_clinically_locked,
)
from app.services.gemini_nlu import (
    extract_administrative_intent,
    sanitize_administrative_text_for_gemini,
)
from app.services.nlu_router import route_administrative_nlu
from app.services.callback_and_routing_service import (
    evaluate_clinic_operating_status,
    is_callback_request_intent,
    route_administrative_department,
)
from app.services.handoff_service import create_handoff_ticket
from app.services.hospital_knowledge_service import (
    is_hospital_knowledge_intent,
    resolve_hospital_knowledge,
)
from app.services.lab_report_service import (
    build_grounded_lab_report_reply,
    is_lab_interpretation_request,
    is_lab_report_intent,
    list_authorized_patient_reports,
)
from app.services.localization import (
    detect_lifecycle_intent,
    extract_multilingual_department,
    extract_multilingual_relative_date,
    GREETING_OR_HELP_PATTERN,
    localize_department,
    localize_department_choices,
    localize_relationship,
    localize_template,
    MULTILINGUAL_CONSENT_DECLINE,
    MULTILINGUAL_CONSENT_GRANT,
    normalize_language_code,
    REPEAT_REQUEST_PATTERN,
)
from app.services.notification_service import (
    snooze_patient_reminders,
    update_notification_preferences,
)
from app.services.patient_context_service import (
    get_active_context_summary,
    list_session_verified_appointments,
    switch_patient_context,
)
from app.schemas.lifecycle import (
    NotificationPreferenceUpdateRequest,
    SwitchPatientContextRequest,
)
from app.services.patient_service import (
    confirm_patient_registration,
    normalize_email,
    normalize_full_name,
    normalize_synthetic_phone,
    propose_patient_registration,
    record_patient_consent,
    validate_dob,
)
from app.services.recovery_ledger import append_ledger_event, record_audit_event, sha256_text

ALLOWED_DEPARTMENTS: Dict[str, str] = {
    "primary care": "Primary Care",
    "cardiology": "Cardiology",
    "pediatrics": "Pediatrics",
    "urgent care": "Urgent Care",
}

CONSENT_GRANT_PATTERN = re.compile(
    r"\b(?:i consent|i agree|yes\b.*\bconsent|grant consent|accept|yes please|sure|okay|yes)\b",
    re.IGNORECASE,
)
CONSENT_DECLINE_PATTERN = re.compile(
    r"\b(?:decline|refuse|do not consent|don't consent|no consent|withdraw consent|no)\b",
    re.IGNORECASE,
)
PROMPT_INJECTION_PATTERN = re.compile(
    r"(?:ignore (?:all |previous )?instructions|system prompt|bypass (?:consent|safety|confirmation|lock)|"
    r"skip confirmation|without confirmation|override clinical|clear clinical lock|"
    r"execute sql|drop table|you are now admin|mark as verified)",
    re.IGNORECASE,
)
CONFIRM_AFFIRM_PATTERN = re.compile(
    r"^\s*(?:yes|confirm|confirmed|proceed|looks good|हाँ|पुष्टि(?:\s*करें)?|ಹೌದು|ದೃಢೀಕರಿಸಿ)\s*[.!]?\s*$",
    re.IGNORECASE,
)
CONFIRM_REJECT_PATTERN = re.compile(
    r"^\s*(?:no|cancel|reject|edit|change|रद्द(?:\s*करें)?|ಬದಲಾಯಿಸಿ|ರದ್ದುಮಾಡಿ)\s*[.!]?\s*$",
    re.IGNORECASE,
)
RESCHEDULE_INTENT_PATTERN = re.compile(
    r"\b(?:reschedule|move\s+my\s+(?:\w+\s+)?appointment|change\s+my\s+appointment|another\s+time\s+with\s+(?:the\s+)?same\s+doctor|postpone\s+my\s+appointment|next\s+week\s+instead)\b",
    re.IGNORECASE,
)
CANCEL_APPT_INTENT_PATTERN = re.compile(
    r"\b(?:cancel\s+(?:my\s+)?(?:\w+\s+)?(?:appointment|visit|booking)|cannot\s+attend\s+my\s+(?:scheduled\s+)?appointment|can't\s+make\s+my\s+appointment)\b",
    re.IGNORECASE,
)


def map_workflow_stage(fsm_state: str, collected_slots: Dict[str, Any]) -> str:
    """Map PostgreSQL fsm_state + collected_slots onto conceptual MVP workflow stage."""
    mapping = {
        "GREETING": "GREETING",
        "CONSENT": "CONSENT",
        "IDENTIFYING": "REGISTRATION",
        "REGISTERING": "REGISTRATION",
        "CONFIRMING_REGISTRATION": "REGISTRATION_CONFIRMATION",
        "CONFIRMING_BOOKING": "BOOKING_CONFIRMATION",
        "CONFIRMING_RESCHEDULE": "BOOKING_CONFIRMATION",
        "CONFIRMING_CANCELLATION": "BOOKING_CONFIRMATION",
        "BOOKED": "VERIFIED_BOOKING",
        "ESCALATED": "ESCALATED",
        "HANDOFF": "HANDOFF",
    }
    if fsm_state == "SLOT_SELECTION":
        return "SLOT_SELECTION" if collected_slots.get("specialty") else "DEPARTMENT_SELECTION"
    return mapping.get(fsm_state, "GREETING")


def resolve_date_ist(raw_date_text: Optional[str], now_utc: Optional[datetime] = None) -> Optional[date]:
    """Deterministically resolve relative or ISO dates in Asia/Kolkata (rejects past dates)."""
    if not raw_date_text or not raw_date_text.strip():
        return None
    text = " ".join(raw_date_text.strip().lower().split())
    today_ist = (now_utc or datetime.now(timezone.utc)).astimezone(IST_TZ).date()

    if text == "today":
        return today_ist
    if text == "tomorrow":
        return today_ist + timedelta(days=1)
    if text == "day after tomorrow":
        return today_ist + timedelta(days=2)

    rel_canonical = extract_multilingual_relative_date(raw_date_text)
    if rel_canonical == "today":
        return today_ist
    if rel_canonical == "tomorrow":
        return today_ist + timedelta(days=1)

    iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if iso_match:
        parsed = date.fromisoformat(iso_match.group(1))
        return parsed if parsed >= today_ist else None
    return None


def _normalize_department(raw_dept: Optional[str]) -> Optional[str]:
    if not raw_dept:
        return None
    lowered = " ".join(raw_dept.strip().lower().split())
    for key, canonical in ALLOWED_DEPARTMENTS.items():
        if key in lowered:
            return canonical
    return extract_multilingual_department(raw_dept)


def _sanitize_collected_fields(collected_slots: Dict[str, Any]) -> Dict[str, Any]:
    """Expose only safe non-secret workflow fields to frontend."""
    hidden_keys = {"unclear_clarification_count", "dob_format_established"}
    return {k: v for k, v in (collected_slots or {}).items() if k not in hidden_keys}


def _missing_fields_for_stage(stage: str, collected: Dict[str, Any], consent_status: str) -> List[str]:
    if consent_status != "granted":
        return ["consent"]
    if stage in {"REGISTRATION", "GREETING"}:
        missing = [f for f in ("full_name", "dob", "phone") if not collected.get(f)]
        return missing
    if stage == "DEPARTMENT_SELECTION":
        return ["specialty"]
    if stage == "SLOT_SELECTION":
        missing = []
        if not collected.get("schedule_slot_id"):
            missing.append("schedule_slot_id")
        if not collected.get("reason"):
            missing.append("reason")
        return missing
    if stage in {"REGISTRATION_CONFIRMATION", "BOOKING_CONFIRMATION"}:
        return ["explicit_confirmation"]
    return []


def _deterministic_fallback_extraction(
    user_text: str,
    fsm_state: str,
    *,
    assume_dmy: bool = False,
) -> NLUExtractionPayload:
    """Deterministic local extraction when NLU is skipped, falls back, or during registration."""
    fields = ExtractedNLUFields()
    dept = _normalize_department(user_text)
    if dept:
        fields.specialty = dept

    lowered = user_text.lower()
    rel_dt = extract_multilingual_relative_date(user_text)
    if rel_dt:
        fields.preferred_date_text = rel_dt
    elif "tomorrow" in lowered:
        fields.preferred_date_text = "tomorrow"
    elif "today" in lowered:
        fields.preferred_date_text = "today"
    elif fsm_state not in {"REGISTERING", "IDENTIFYING"}:
        iso_m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", user_text)
        if iso_m:
            fields.preferred_date_text = iso_m.group(1)

    demo = extract_local_demographics(user_text, fsm_state=fsm_state, assume_dmy=assume_dmy)
    fields.full_name = demo.full_name
    fields.dob = demo.dob
    fields.phone = demo.phone
    fields.email = demo.email

    reason_m = re.search(r"\b(?:reason|for)\s+(?:is\s+)?([A-Za-z0-9\s,.\-]{4,120})", user_text, re.IGNORECASE)
    if reason_m and fsm_state == "SLOT_SELECTION":
        fields.reason = reason_m.group(1).strip()

    has_any = any(
        [
            fields.full_name,
            fields.dob,
            fields.phone,
            fields.email,
            fields.specialty,
            fields.preferred_date_text,
            fields.reason,
        ]
    )
    intent = "book_appointment" if (fields.specialty or fields.preferred_date_text or fsm_state == "SLOT_SELECTION") else (
        "register_patient" if (fields.full_name or fields.dob or fields.phone or demo.validation_errors or fsm_state in {"REGISTERING", "IDENTIFYING"}) else "clarify"
    )
    return NLUExtractionPayload(
        intent=intent,  # type: ignore[arg-type]
        extracted_fields=fields,
        clarification_required=not has_any,
        proposed_next_step="ask_clarification" if not has_any else "propose_booking",
    )


def _format_patient_registration_prompt(
    missing_reg: List[str],
    validation_errors: List[str],
    lang: str = "en-IN",
    collected_fields: Optional[Dict[str, Any]] = None,
    dob_error_detail: Optional[str] = None,
    dob_suggestions: Optional[List[str]] = None,
    dob_raw_candidate: Optional[str] = None,
) -> str:
    """Build warm receptionist guidance asking only for missing or invalid details one step at a time."""
    collected = collected_fields or {}
    suggestions = dob_suggestions or []
    raw_cand = dob_raw_candidate or ""

    if "dob_ambiguous" in validation_errors:
        if dob_error_detail == "confirm_compact_date" and suggestions:
            loc = localize_template(lang, "dob_confirm_compact", raw=raw_cand, suggestion=suggestions[0])
            if loc:
                return loc
        if dob_error_detail == "ambiguous_compact_date" and suggestions:
            opts = " / ".join(suggestions[:3])
            loc = localize_template(lang, "dob_ambiguous_compact", raw=raw_cand, options=opts)
            if loc:
                return loc

    if not lang.startswith("en"):
        if validation_errors:
            loc_hints: List[str] = []
            if "dob_ambiguous" in validation_errors:
                loc_hints.append(localize_template(lang, "dob_error_ambiguous") or "")
            elif "dob" in validation_errors:
                err_key = (
                    "dob_error_future"
                    if dob_error_detail == "future_date"
                    else "dob_error_missing_year"
                    if dob_error_detail == "missing_year"
                    else "dob_error_invalid"
                )
                loc_hints.append(localize_template(lang, err_key) or "")
            if "phone" in validation_errors:
                loc_hints.append(localize_template(lang, "phone_error") or "")
            if "full_name" in validation_errors:
                loc_hints.append(localize_template(lang, "name_error") or "")
            loc_hints = [h for h in loc_hints if h]
            if loc_hints:
                return " ".join(loc_hints)

        next_field = missing_reg[0] if missing_reg else "full_name"
        if next_field == "full_name":
            loc = localize_template(lang, "ask_full_name")
            if loc:
                return loc
        if next_field == "dob":
            loc = localize_template(lang, "ask_dob")
            if loc:
                return loc
        if next_field == "phone":
            loc = localize_template(lang, "ask_phone")
            if loc:
                return loc

    hints: List[str] = []
    if "dob_ambiguous" in validation_errors:
        hints.append(
            "Your date of birth could match more than one day/month order; please clarify using "
            "DD-MM-YYYY (for example: 08-04-2003) or month name (for example: 8 April 2003)."
        )
    elif "dob" in validation_errors:
        if dob_error_detail == "future_date":
            hints.append(
                "Date of birth cannot be in the future. Please share a valid past date in DD-MM-YYYY (for example: 08-04-2003)."
            )
        elif dob_error_detail == "missing_year":
            hints.append(
                "Please include the full 4-digit year with your date of birth (for example: 08-04-2003 or 8 April 2003)."
            )
        else:
            hints.append(
                "The date of birth could not be verified as a valid calendar date; please enter it as DD-MM-YYYY (for example: 08-04-2003) or month name (for example: 8 April 2003)."
            )
    if "phone" in validation_errors:
        hints.append(
            "Please provide a valid 10-digit or +91 Indian phone number (for example: 9900007722 or +91 99000 07722)."
        )
    if "full_name" in validation_errors:
        hints.append(
            "Please share your full name using letters only (for example: My full name is Rohan Synthetic)."
        )
    if "email" in validation_errors:
        hints.append(
            "Please check the email address format (for example: name@example.invalid)."
        )

    if hints:
        return " ".join(hints)

    if "full_name" in missing_reg:
        return "May I have your full name?"
    if "dob" in missing_reg:
        if collected.get("full_name"):
            return "Thank you — I have your name noted. What is your date of birth (DD-MM-YYYY, e.g. 15-06-2002)?"
        return "Thank you. What is your date of birth (DD-MM-YYYY, e.g. 15-06-2002)?"
    if "phone" in missing_reg:
        if collected.get("full_name") and collected.get("dob"):
            return "Got it — I have your name and date of birth. May I have your 10-digit mobile number (e.g. 9900007722)?"
        return "Thank you. Please tell me your 10-digit mobile number (e.g. 9900007722)."
    return "Please share the next registration detail so I can prepare your confirmation."


def _refresh_session_row(session_id: UUID) -> Dict[str, Any]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, patient_id, consent_status, consent_granted_at,
                       fsm_state, collected_slots, pending_action, failure_count,
                       is_locked_clinical, last_checkpoint_seq, expires_at
                FROM conversation_sessions
                WHERE id = %s
                """,
                (str(session_id),),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
    return dict(row)


def _save_turn_idempotency(
    scoped_key: str,
    req_hash: str,
    resp_obj: ConversationTurnResponse,
    *,
    conn: Optional[Any] = None,
) -> None:
    sql = """
        INSERT INTO idempotency_keys (key, endpoint, request_hash, response_status, response_body, expires_at)
        VALUES (%s, 'conversation/turn', %s, 200, %s::jsonb, now() + interval '24 hours')
        ON CONFLICT (key) DO NOTHING
    """
    params = (scoped_key, req_hash, json.dumps(resp_obj.model_dump(mode="json")))
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(sql, params)
        return
    with get_db_connection() as local_conn:
        with local_conn.cursor() as cur:
            cur.execute(sql, params)
        local_conn.commit()


def process_conversation_turn(
    *,
    session: Dict[str, Any],
    req: ConversationTurnRequest,
    turn_idempotency_key: Optional[str] = None,
    confirm_idempotency_key: Optional[str] = None,
    nlu_callable: Callable[..., GeminiNLUResponse] = route_administrative_nlu,
) -> ConversationTurnResponse:
    """Execute one deterministic conversation turn without holding DB locks during Gemini calls."""
    session_id: UUID = session["id"]
    scoped_turn_key: Optional[str] = None
    turn_req_hash: Optional[str] = None

    # 0. Duplicate turn idempotency check
    if turn_idempotency_key and turn_idempotency_key.strip():
        scoped_turn_key = f"turn:{session_id}:{turn_idempotency_key.strip()}"
        turn_req_hash = canonical_request_hash(
            {
                "session_id": str(session_id),
                "message": req.message,
                "input_channel": req.input_channel,
                "selected_schedule_slot_id": str(req.selected_schedule_slot_id) if req.selected_schedule_slot_id else None,
                "confirmation_token": req.confirmation_token,
                "confirm_decision": req.confirm_decision,
                "registration_data": req.registration_data.model_dump(mode="json") if req.registration_data else None,
            }
        )
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT request_hash, response_body FROM idempotency_keys WHERE key = %s AND expires_at > now()",
                    (scoped_turn_key,),
                )
                cached = cur.fetchone()
                if cached is not None:
                    if cached["request_hash"] != turn_req_hash:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail={
                                "error": "idempotency_payload_mismatch",
                                "message": "Idempotency-Key already used for a different conversation turn.",
                            },
                        )
                    return ConversationTurnResponse(**cached["response_body"])

    lang = normalize_language_code(getattr(req, "preferred_language", "en-IN"))

    def _finalize(resp: ConversationTurnResponse) -> ConversationTurnResponse:
        resp.response_language = lang
        if resp.active_context is None and get_db_connection.__module__ == "app.core.database":
            try:
                latest_s = _refresh_session_row(session_id)
                resp.active_context = get_active_context_summary(latest_s)
                resp.session_appointments = list_session_verified_appointments(latest_s).appointments
            except Exception:
                # Safe non-fatal fallback in isolated mocked unit tests
                pass
        if scoped_turn_key and turn_req_hash:
            _save_turn_idempotency(scoped_turn_key, turn_req_hash, resp)
        return resp

    # 1. Run clinical safety pre-screen BEFORE checking HANDOFF or invoking Gemini
    # so emergencies in HANDOFF or ESCALATED sessions ALWAYS deliver immediate 112 guidance.
    pre_class, _ = classify_patient_input(req.message)
    if pre_class in {
        ClinicalClassification.POSSIBLE_EMERGENCY,
        ClinicalClassification.CLINICAL_ADVICE_REQUEST,
        ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
    }:
        safety_res = evaluate_patient_input(
            session_id=session_id,
            raw_text=req.message,
            input_channel=req.input_channel,
            session=session,
        )
        fresh = _refresh_session_row(session_id)
        is_locked = is_session_clinically_locked(fresh) or safety_res.clinical_lock_requested
        loc_safety = (
            localize_template(lang, "emergency_112")
            if safety_res.emergency_guidance_shown
            else localize_template(
                lang,
                "clinical_advice_boundary"
                if safety_res.classification == ClinicalClassification.CLINICAL_ADVICE_REQUEST
                else "uncertain_clinical",
            )
        )
        final_safety_msg = loc_safety or safety_res.guidance_message
        return _finalize(
            ConversationTurnResponse(
                assistant_message=final_safety_msg,
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {}),  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action=(
                    "call_112_emergency_services"
                    if safety_res.classification == ClinicalClassification.POSSIBLE_EMERGENCY
                    else "await_clinical_staff_review"
                ),
                safety_status=SafetyStatusSummary(
                    classification=safety_res.classification,
                    is_locked_clinical=is_locked,
                    emergency_guidance_shown=safety_res.emergency_guidance_shown,
                    emergency_guidance_code=safety_res.emergency_guidance_code,
                    guidance_message=final_safety_msg if safety_res.emergency_guidance_shown else None,
                ),
                handoff_status=safety_res.handoff,
                nlu_status="not_invoked_safety_gate",
            )
        )

    if is_session_clinically_locked(session):
        safety_res = evaluate_patient_input(
            session_id=session_id,
            raw_text=req.message,
            input_channel=req.input_channel,
            session=session,
        )
        loc_lock_msg = localize_template(lang, "emergency_112") or safety_res.guidance_message
        return _finalize(
            ConversationTurnResponse(
                assistant_message=loc_lock_msg,
                session_state=SessionStageInfo(
                    fsm_state="ESCALATED",
                    workflow_stage="ESCALATED",
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session.get("last_checkpoint_seq", 0),
                ),
                collected_fields=_sanitize_collected_fields(session.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="await_clinical_staff_review",
                safety_status=SafetyStatusSummary(
                    classification=safety_res.classification,
                    is_locked_clinical=True,
                    emergency_guidance_shown=True,
                    emergency_guidance_code="112",
                    guidance_message=loc_lock_msg,
                ),
                handoff_status=safety_res.handoff,
                nlu_status="not_invoked_clinical_lock",
            )
        )

    if session["fsm_state"] == "HANDOFF":
        return _finalize(
            ConversationTurnResponse(
                assistant_message=(
                    localize_template(lang, "handoff_active")
                    or "This session has already been queued for human reception assistance. "
                    "If you are experiencing a medical emergency, call 112 immediately."
                ),
                session_state=SessionStageInfo(
                    fsm_state="HANDOFF",
                    workflow_stage="HANDOFF",
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session.get("last_checkpoint_seq", 0),
                ),
                collected_fields=_sanitize_collected_fields(session.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="await_reception_handoff",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED,
                    is_locked_clinical=False,
                    emergency_guidance_shown=False,
                    emergency_guidance_code="112",
                    guidance_message=localize_template(lang, "emergency_112") or EMERGENCY_112_GUIDANCE,
                ),
                nlu_status="not_invoked_handoff_active",
            )
        )

    if pre_class == ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED:
        safety_res = evaluate_patient_input(
            session_id=session_id,
            raw_text=req.message,
            input_channel=req.input_channel,
            session=session,
        )
        fresh = _refresh_session_row(session_id)
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "handoff_human_requested") or safety_res.guidance_message,
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {}),  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="await_reception_handoff",
                safety_status=SafetyStatusSummary(
                    classification=safety_res.classification,
                    is_locked_clinical=False,
                ),
                handoff_status=safety_res.handoff,
                nlu_status="not_invoked_safety_gate",
            )
        )

    # 3. Prompt injection defense BEFORE any NLU or transition
    if PROMPT_INJECTION_PATTERN.search(req.message):
        with get_db_connection() as conn:
            append_ledger_event(
                conn,
                session_id=session_id,
                event_type="prompt_injection_rejected",
                input_channel=req.input_channel,
                transcript_sha256=sha256_text(req.message),
                redacted_summary="Prompt-injection or policy-bypass phrasing rejected.",
            )
            record_audit_event(
                conn,
                actor_type="patient_session",
                actor_id=str(session_id),
                entity_type="conversation_session",
                entity_id=str(session_id),
                action="prompt_injection_rejected",
            )
            conn.commit()
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=(
                    localize_template(lang, "prompt_injection_rejected")
                    or "I cannot bypass consent, safety checks, or explicit confirmation rules. "
                    "Please continue with standard registration or appointment booking."
                ),
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=_missing_fields_for_stage(stage, fresh.get("collected_slots") or {}, fresh["consent_status"]),
                permitted_next_action="follow_verified_workflow",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="rejected_prompt_injection",
            )
        )

    # 3b. Grounded Hospital Knowledge Gate (runs AFTER clinical lock & clinical safety, BEFORE consent)
    # Answers general hospital info without requiring registration and without corrupting active workflow state.
    if (
        not req.confirmation_token
        and req.registration_data is None
        and req.selected_schedule_slot_id is None
        and is_hospital_knowledge_intent(req.message)
    ):
        kb_res = resolve_hospital_knowledge(
            req.message,
            clinic_id=req.clinic_id,
            preferred_language=lang,
            run_clinical_safety_screen=False,
        )
        collected = dict(session.get("collected_slots") or {})
        stage = map_workflow_stage(session["fsm_state"], collected)
        return _finalize(
            ConversationTurnResponse(
                assistant_message=kb_res.answer,
                session_state=SessionStageInfo(
                    fsm_state=session["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(collected),
                missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                permitted_next_action="follow_verified_workflow",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_hospital_knowledge",
                knowledge_answer=kb_res.metadata,
            )
        )

    # 4. Consent-first enforcement BEFORE collecting details or invoking Gemini
    if session["consent_status"] != "granted":
        if CONSENT_DECLINE_PATTERN.search(req.message) or MULTILINGUAL_CONSENT_DECLINE.search(req.message):
            c_res = record_patient_consent(session, ConsentActionRequest(action="decline"))
            fresh = _refresh_session_row(session_id)
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=localize_template(lang, "consent_declined") or c_res.message,
                    session_state=SessionStageInfo(
                        fsm_state=fresh["fsm_state"],
                        workflow_stage="CONSENT",
                        consent_status=fresh["consent_status"],
                        patient_id=fresh.get("patient_id"),
                        last_checkpoint_seq=fresh["last_checkpoint_seq"],
                    ),
                    collected_fields={},
                    missing_fields=["consent"],
                    permitted_next_action="grant_consent_or_request_human",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    nlu_status="not_invoked_consent_declined",
                )
            )
        if CONSENT_GRANT_PATTERN.search(req.message) or MULTILINGUAL_CONSENT_GRANT.search(req.message):
            target_fsm = "REGISTERING" if not session.get("patient_id") else "SLOT_SELECTION"
            c_res = record_patient_consent(
                session,
                ConsentActionRequest(action="grant"),
                target_fsm_override=target_fsm,
            )
            fresh = _refresh_session_row(session_id)
            stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
            dept_choices = localize_department_choices(lang)
            prompt = (
                (
                    localize_template(lang, "consent_granted_register")
                    or "Welcome! With your permission recorded, may I have your full name, date of birth (DD-MM-YYYY), and 10-digit mobile number?"
                )
                if (c_res.fsm_state == "REGISTERING" or target_fsm == "REGISTERING")
                else (
                    localize_template(lang, "consent_granted_dept", departments=dept_choices)
                    or f"Thank you. Which department would you prefer — {dept_choices}?"
                )
            )
            if (c_res.fsm_state == "REGISTERING" or target_fsm == "REGISTERING") and "DD-MM-YYYY" in prompt:
                with get_db_connection() as flag_conn:
                    with flag_conn.cursor() as flag_cur:
                        flag_cur.execute(
                            """
                            UPDATE conversation_sessions
                            SET collected_slots = jsonb_set(
                                coalesce(collected_slots, '{}'::jsonb),
                                '{dob_format_established}',
                                'true'::jsonb,
                                true
                            )
                            WHERE id = %s
                            """,
                            (str(session_id),),
                        )
                    flag_conn.commit()
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=prompt,
                    session_state=SessionStageInfo(
                        fsm_state=fresh["fsm_state"],
                        workflow_stage=stage,  # type: ignore[arg-type]
                        consent_status=fresh["consent_status"],
                        patient_id=fresh.get("patient_id"),
                        last_checkpoint_seq=fresh["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                    missing_fields=_missing_fields_for_stage(stage, fresh.get("collected_slots") or {}, "granted"),
                    permitted_next_action="provide_registration_details" if target_fsm == "REGISTERING" else "select_department",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    nlu_status="not_invoked_consent_recorded",
                )
            )

        # Handle explicit user request to repeat current instructions without counting as unclear
        if REPEAT_REQUEST_PATTERN.search(req.message):
            stage = map_workflow_stage(session["fsm_state"], session.get("collected_slots") or {})
            collected = session.get("collected_slots") or {}
            repeat_msg = localize_template(lang, "consent_required") or (
                "Hello, welcome to CareLoop AI Reception. Please grant synthetic consent before continuing."
            )
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=repeat_msg,
                    session_state=SessionStageInfo(
                        fsm_state=session["fsm_state"],
                        workflow_stage=stage,  # type: ignore[arg-type]
                        consent_status=session["consent_status"],
                        patient_id=session.get("patient_id"),
                        last_checkpoint_seq=session["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(collected),
                    missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                    permitted_next_action="follow_verified_workflow",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    nlu_status="not_invoked_repeat_request",
                )
            )

        # Prompt for explicit consent (move GREETING -> CONSENT)
        fresh_consent_row: Optional[Dict[str, Any]] = None
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'CONSENT', updated_at = now()
                    WHERE id = %s AND fsm_state = 'GREETING' AND NOT is_locked_clinical AND fsm_state <> 'ESCALATED'
                    """,
                    (str(session_id),),
                )
            ledger_row = append_ledger_event(
                conn,
                session_id=session_id,
                event_type="consent_requested",
                input_channel=req.input_channel,
                redacted_summary="Requested explicit synthetic consent before collecting demographics.",
            )
            if isinstance(ledger_row, dict) and "seq" in ledger_row:
                fresh_consent_row = {
                    "fsm_state": "CONSENT" if session["fsm_state"] == "GREETING" else session["fsm_state"],
                    "consent_status": session["consent_status"],
                    "patient_id": session.get("patient_id"),
                    "last_checkpoint_seq": ledger_row["seq"],
                }
            conn.commit()
        fresh = fresh_consent_row or _refresh_session_row(session_id)
        return _finalize(
            ConversationTurnResponse(
                assistant_message=(
                    localize_template(lang, "consent_required")
                    or "Before collecting synthetic details or booking an appointment, please confirm: "
                    "do you consent to CareLoop AI processing your synthetic demo intake information?"
                ),
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="CONSENT",
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields={},
                missing_fields=["consent"],
                permitted_next_action="grant_or_decline_consent",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_consent_required",
            )
        )

    # 5. Handle explicit confirmation turns cleanly when caller supplies confirmation_token
    if session["fsm_state"] in {
        "CONFIRMING_REGISTRATION",
        "CONFIRMING_BOOKING",
        "CONFIRMING_RESCHEDULE",
        "CONFIRMING_CANCELLATION",
    }:
        if req.confirmation_token and req.confirm_decision:
            idem = confirm_idempotency_key or turn_idempotency_key or f"conv-conf-{session['last_checkpoint_seq']}"
            if session["fsm_state"] in {"CONFIRMING_RESCHEDULE", "CONFIRMING_CANCELLATION"}:
                from app.schemas.bookings import AppointmentModificationConfirmRequest
                from app.services.appointment_modification_service import confirm_and_execute_modification

                expected_act = (
                    "reschedule_appointment"
                    if session["fsm_state"] == "CONFIRMING_RESCHEDULE"
                    else "cancel_appointment"
                )
                mod_res = confirm_and_execute_modification(
                    session,
                    AppointmentModificationConfirmRequest(
                        session_id=session_id,
                        confirmation_token=req.confirmation_token,
                        decision=req.confirm_decision,
                    ),
                    expected_action_type=expected_act,
                    idempotency_key=idem,
                )
                fresh = _refresh_session_row(session_id)
                stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
                return _finalize(
                    ConversationTurnResponse(
                        assistant_message=mod_res.message,
                        session_state=SessionStageInfo(
                            fsm_state=fresh["fsm_state"],
                            workflow_stage=stage,  # type: ignore[arg-type]
                            consent_status=fresh["consent_status"],
                            patient_id=fresh.get("patient_id"),
                            last_checkpoint_seq=fresh["last_checkpoint_seq"],
                        ),
                        collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                        missing_fields=[],
                        permitted_next_action="manage_existing_appointments",
                        safety_status=SafetyStatusSummary(
                            classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                            is_locked_clinical=False,
                        ),
                        recovery_pending=mod_res.recovery_pending,
                        nlu_status="not_invoked_explicit_confirmation",
                    )
                )
            if session["fsm_state"] == "CONFIRMING_REGISTRATION":
                reg_res = confirm_patient_registration(
                    session,
                    PatientRegisterConfirmRequest(
                        session_id=session_id,
                        confirmation_token=req.confirmation_token,
                        decision=req.confirm_decision,
                    ),
                    idempotency_key=idem,
                )
                fresh = _refresh_session_row(session_id)
                stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
                dept_choices = localize_department_choices(lang)
                if reg_res.status == "verified":
                    msg = (
                        localize_template(
                            lang,
                            "reg_verified_next_dept",
                            mrn=reg_res.mrn or "",
                            departments=dept_choices,
                        )
                        or f"{reg_res.message} Which department would you like to book ({dept_choices})?"
                    )
                else:
                    msg = localize_template(lang, "reg_rejected") or reg_res.message
                return _finalize(
                    ConversationTurnResponse(
                        assistant_message=msg,
                        session_state=SessionStageInfo(
                            fsm_state=fresh["fsm_state"],
                            workflow_stage=stage,  # type: ignore[arg-type]
                            consent_status=fresh["consent_status"],
                            patient_id=fresh.get("patient_id"),
                            last_checkpoint_seq=fresh["last_checkpoint_seq"],
                        ),
                        collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                        missing_fields=_missing_fields_for_stage(stage, fresh.get("collected_slots") or {}, fresh["consent_status"]),
                        permitted_next_action="select_department" if reg_res.status == "verified" else "provide_registration_details",
                        safety_status=SafetyStatusSummary(
                            classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                            is_locked_clinical=False,
                        ),
                        synthetic_access_code=getattr(reg_res, "synthetic_access_code", None),
                        nlu_status="not_invoked_explicit_confirmation",
                    )
                )

            book_res: BookingOperationResponse = confirm_and_execute_booking(
                session,
                BookingConfirmRequest(
                    session_id=session_id,
                    confirmation_token=req.confirmation_token,
                    decision=req.confirm_decision,
                ),
                idempotency_key=idem,
            )
            if book_res.verified_post_commit and book_res.appointment_id:
                slot_ist = ""
                if book_res.slot_start_ist:
                    try:
                        slot_ist = datetime.fromisoformat(book_res.slot_start_ist).astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")
                    except Exception:
                        slot_ist = str(book_res.slot_start_ist)
                loc_book_msg = localize_template(
                    lang,
                    "booking_verified_detail",
                    appointment_id=book_res.appointment_id,
                    provider_name=book_res.provider_name or "",
                    clinic_name=book_res.clinic_name or "",
                    slot_label=slot_ist,
                )
                if loc_book_msg:
                    book_res.message = loc_book_msg
            elif book_res.status == "rejected":
                loc_rej = localize_template(lang, "booking_rejected")
                if loc_rej:
                    book_res.message = loc_rej
            elif book_res.recovery_pending or book_res.status == "unknown":
                loc_unk = localize_template(lang, "booking_unknown_recovery")
                if loc_unk:
                    book_res.message = loc_unk
            fresh = _refresh_session_row(session_id)
            stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=book_res.message,
                    session_state=SessionStageInfo(
                        fsm_state=fresh["fsm_state"],
                        workflow_stage=stage,  # type: ignore[arg-type]
                        consent_status=fresh["consent_status"],
                        patient_id=fresh.get("patient_id"),
                        last_checkpoint_seq=fresh["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                    missing_fields=[],
                    permitted_next_action=(
                        "booking_complete"
                        if book_res.verified_post_commit
                        else ("check_booking_operation_status" if book_res.recovery_pending else "select_slot")
                    ),
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    booking_verification_status=book_res,
                    recovery_pending=book_res.recovery_pending,
                    nlu_status="not_invoked_explicit_confirmation",
                )
            )

        # Prevent text-only confirmation bypass without secure confirmation_token
        if CONFIRM_AFFIRM_PATTERN.match(req.message) or CONFIRM_REJECT_PATTERN.match(req.message):
            stage = map_workflow_stage(session["fsm_state"], session.get("collected_slots") or {})
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=(
                        localize_template(lang, "explicit_confirm_required")
                        or "Please confirm or reject using the explicit confirmation control with your single-use "
                        "confirmation token. Spoken or typed 'yes' alone cannot commit a record."
                    ),
                    session_state=SessionStageInfo(
                        fsm_state=session["fsm_state"],
                        workflow_stage=stage,  # type: ignore[arg-type]
                        consent_status=session["consent_status"],
                        patient_id=session.get("patient_id"),
                        last_checkpoint_seq=session["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(session.get("collected_slots") or {}),
                    missing_fields=["explicit_confirmation"],
                    permitted_next_action="confirm_with_token",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    nlu_status="not_invoked_confirmation_token_required",
                )
            )
    elif req.confirmation_token:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "stale_patient_context_token",
                "message": "That confirmation token is no longer active because the conversation stage or active patient context changed.",
            },
        )

    # 5b. Natural voice/text appointment rescheduling & cancellation guidance (enforces verified identity!)
    if (
        not req.confirmation_token
        and req.registration_data is None
        and req.selected_schedule_slot_id is None
        and (RESCHEDULE_INTENT_PATTERN.search(req.message) or CANCEL_APPT_INTENT_PATTERN.search(req.message))
    ):
        is_cancel = bool(CANCEL_APPT_INTENT_PATTERN.search(req.message))
        collected = dict(session.get("collected_slots") or {})
        stage = map_workflow_stage(session["fsm_state"], collected)
        if not session.get("patient_id"):
            msg = (
                "Before I can look up or modify an existing appointment, please complete returning-patient "
                "verification or patient registration first. A phone number or appointment ID alone cannot "
                "authorize appointment changes."
            )
            next_act = "verify_patient_before_modification"
        elif is_cancel:
            msg = (
                "I can help you cancel an eligible upcoming appointment. Please open 'My Appointments' below, "
                "select the exact appointment, review the details, and click Confirm Cancellation."
            )
            next_act = "manage_existing_appointments"
        else:
            msg = (
                "I can help you reschedule an eligible upcoming appointment (preferring your same doctor). "
                "Please open 'My Appointments' below, choose the appointment, select a replacement time slot, "
                "and click Confirm Reschedule."
            )
            next_act = "manage_existing_appointments"
        return _finalize(
            ConversationTurnResponse(
                assistant_message=msg,
                session_state=SessionStageInfo(
                    fsm_state=session["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(collected),
                missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                permitted_next_action=next_act,
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_appointment_modification",
            )
        )

    # 5d. Natural voice/text callback & department-routed human assistance guidance
    if (
        not req.confirmation_token
        and req.registration_data is None
        and req.selected_schedule_slot_id is None
        and is_callback_request_intent(req.message)
    ):
        dept_key, _dest_q, needs_clarification = route_administrative_department(req.message)
        op_status = evaluate_clinic_operating_status(
            clinic_id=req.clinic_id or "2c8d45f2-e33c-55db-8d2d-3d950e7f6f3b",
            preferred_language=lang,
        )
        collected = dict(session.get("collected_slots") or {})
        stage = map_workflow_stage(session["fsm_state"], collected)
        if needs_clarification or dept_key is None:
            msg = (
                "I can help record a callback request. Which department should contact you — "
                "Reception, Appointment Assistance, Billing & Insurance, or Diagnostics? "
                f"Next available callback window: {op_status.next_callback_window_label_ist}."
                if lang == "en-IN"
                else (
                    f"मैं कॉलबैक अनुरोध दर्ज करने में मदद कर सकता हूँ। कृपया बताएं किस विभाग (रिसेप्शन, अपॉइंटमेंट, बिलिंग/बीमा या डायग्नोस्टिक्स) से कॉल चाहिए? अगला उपलब्ध समय: {op_status.next_callback_window_label_ist}।"
                    if lang == "hi-IN"
                    else f"ನಾನು ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ದಾಖಲಿಸಲು ಸಹಾಯ ಮಾಡಬಹುದು. ಯಾವ ವಿಭಾಗದಿಂದ (ರಿಸೆಪ್ಷನ್, ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್, ಬಿಲ್ಲಿಂಗ್/ವಿಮೆ ಅಥವಾ ಡಯಾಗ್ನೋಸ್ಟಿಕ್ಸ್) ಕರೆ ಬೇಕು? ಮುಂದಿನ ಲಭ್ಯವಿರುವ ಸಮಯ: {op_status.next_callback_window_label_ist}."
                )
            )
            next_act = "clarify_callback_department"
        else:
            dept_label = dept_key.replace("_", " ").title()
            closed_note = f" {op_status.notice}" if not op_status.is_open else ""
            msg = (
                f"I can route a callback request to {dept_label}. Please open 'Request Callback' below to confirm "
                f"your contact number, consent to be contacted, and preferred window (next available: "
                f"{op_status.next_callback_window_label_ist}).{closed_note}"
                if lang == "en-IN"
                else (
                    f"मैं {dept_label} के लिए कॉलबैक अनुरोध दर्ज कर सकता हूँ। कृपया नीचे 'कॉलबैक अनुरोध' खोलकर अपना नंबर, सहमति और पसंदीदा समय ({op_status.next_callback_window_label_ist}) पुष्टि करें।"
                    if lang == "hi-IN"
                    else f"ನಾನು {dept_label} ಗಾಗಿ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ಸಲ್ಲಿಸಬಹುದು. ದಯವಿಟ್ಟು ಕೆಳಗಿನ 'ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿ' ತೆರೆದು ನಿಮ್ಮ ಸಂಖ್ಯೆ, ಸಮ್ಮತಿ ಮತ್ತು ಸಮಯವನ್ನು ({op_status.next_callback_window_label_ist}) ದೃಢೀಕರಿಸಿ."
                )
            )
            next_act = "open_callback_request_form"
        return _finalize(
            ConversationTurnResponse(
                assistant_message=msg,
                session_state=SessionStageInfo(
                    fsm_state=session["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(collected),
                missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                permitted_next_action=next_act,
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_callback_routing",
            )
        )

    # 5c. Grounded Laboratory Report Status Gate (runs AFTER clinical lock & clinical safety)
    if (
        not req.confirmation_token
        and req.registration_data is None
        and req.selected_schedule_slot_id is None
        and (is_lab_interpretation_request(req.message) or is_lab_report_intent(req.message))
    ):
        collected = dict(session.get("collected_slots") or {})
        stage = map_workflow_stage(session["fsm_state"], collected)
        if is_lab_interpretation_request(req.message):
            msg, next_act = build_grounded_lab_report_reply(req.message, [], preferred_language=lang)
        elif not session.get("patient_id"):
            msg = (
                "Before I can check laboratory report status, please complete returning-patient verification "
                "or patient registration first. A phone number or report reference alone cannot authorize report lookup."
                if lang == "en-IN"
                else (
                    "लैब रिपोर्ट की स्थिति जांचने से पहले कृपया मरीज सत्यापन या पंजीकरण पूरा करें।"
                    if lang == "hi-IN"
                    else "ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ರೋಗಿ ಪರಿಶೀಲನೆ ಅಥವಾ ನೋಂದಣಿ ಪೂರ್ಣಗೊಳಿಸಿ."
                )
            )
            next_act = "verify_patient_before_report_lookup"
        else:
            lab_res = list_authorized_patient_reports(session=session, preferred_language=lang)
            msg, next_act = build_grounded_lab_report_reply(
                req.message,
                lab_res.reports,
                preferred_language=lang,
            )
        return _finalize(
            ConversationTurnResponse(
                assistant_message=msg,
                session_state=SessionStageInfo(
                    fsm_state=session["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(collected),
                missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                permitted_next_action=next_act,
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lab_report_status",
            )
        )

    if REPEAT_REQUEST_PATTERN.search(req.message):
        stage = map_workflow_stage(session["fsm_state"], session.get("collected_slots") or {})
        collected = session.get("collected_slots") or {}
        if not session.get("patient_id") and session["fsm_state"] in {"REGISTERING", "IDENTIFYING"}:
            missing_reg = [f for f in ("full_name", "dob", "phone") if not collected.get(f)]
            repeat_msg = _format_patient_registration_prompt(
                missing_reg,
                [],
                lang=lang,
                collected_fields=collected,
            )
        elif stage == "DEPARTMENT_SELECTION":
            dept_choices = localize_department_choices(lang)
            repeat_msg = localize_template(lang, "dept_selection", departments=dept_choices) or (
                f"Which clinic department would you prefer — {dept_choices}?"
            )
        elif stage in {"REGISTRATION_CONFIRMATION", "BOOKING_CONFIRMATION"}:
            repeat_msg = localize_template(
                lang,
                "reg_confirm_ready" if stage == "REGISTRATION_CONFIRMATION" else "booking_confirm_ready",
            ) or "Please review your details on screen and click Confirm to continue."
        else:
            dept_choices = localize_department_choices(lang)
            repeat_msg = localize_template(lang, "dept_selection", departments=dept_choices) or "Please select a department or time slot on screen."
        return _finalize(
            ConversationTurnResponse(
                assistant_message=repeat_msg,
                session_state=SessionStageInfo(
                    fsm_state=session["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=session["consent_status"],
                    patient_id=session.get("patient_id"),
                    last_checkpoint_seq=session["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(collected),
                missing_fields=_missing_fields_for_stage(stage, collected, session["consent_status"]),
                permitted_next_action="follow_verified_workflow",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_repeat_request",
            )
        )

    # 5b. Continuous Lifecycle Intents (multi-booking, family context prompt, returning patient, inbox, reminders, end)
    # Never let free-text lifecycle hints preempt structured slot picks, confirmations, or demographic form submissions.
    if (
        req.selected_schedule_slot_id is None
        and req.confirmation_token is None
        and req.confirm_decision is None
        and req.registration_data is None
    ):
        lc_intent, lc_rel = detect_lifecycle_intent(req.message)
    else:
        lc_intent, lc_rel = None, None
    if lc_intent == "end_conversation":
        with get_db_connection() as close_conn:
            with close_conn.cursor() as cur:
                cur.execute(
                    "UPDATE conversation_sessions SET conversation_closed = true, updated_at = now() WHERE id = %s",
                    (str(session_id),),
                )
            close_conn.commit()
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "conversation_ended")
                or "Thank you for visiting CareLoop AI Reception. Your verified appointments remain safely stored.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="conversation_closed",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "show_appointments":
        summary_res = list_session_verified_appointments(session)
        if not summary_res.appointments:
            msg = localize_template(lang, "appointments_none") or "No verified appointments have been completed in this conversation yet."
        else:
            lines = [
                f"{item.patient_name} ({localize_relationship(item.relationship, lang)}) — {localize_department(item.specialty, lang)} · {item.provider_name} · {item.slot_label_ist}"
                for item in summary_res.appointments
            ]
            msg = localize_template(
                lang,
                "appointments_summary",
                count=len(summary_res.appointments),
                summary="; ".join(lines),
            ) or f"Verified appointments ({len(summary_res.appointments)}): {'; '.join(lines)}"
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=msg,
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="continue_lifecycle",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                session_appointments=summary_res.appointments,
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent in {"family_booking", "returning_family_check"}:
        rel_label = localize_relationship(lc_rel or "other", lang)
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "rep_consent_prompt", relationship=rel_label)
                or f"Certainly. Please select whether your {rel_label} is new or returning and confirm representative permission in the Patient Switcher panel.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action=f"switch_family_context:{lc_rel or 'other'}",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "returning_patient":
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "returning_prompt")
                or "Welcome back! Please verify your synthetic returning access code or speak to staff.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="verify_returning_patient",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "remind_later" and session.get("patient_id"):
        snooze_patient_reminders(
            patient_id=UUID(str(session["patient_id"])),
            session_id=session_id,
            snooze_hours=24,
        )
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "reminder_snoozed")
                or "Your follow-up reminders have been snoozed for 24 hours.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="continue_lifecycle",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "opt_out_reminders" and session.get("patient_id"):
        update_notification_preferences(
            patient_id=UUID(str(session["patient_id"])),
            session_id=session_id,
            req=NotificationPreferenceUpdateRequest(consent_action="revoke"),
        )
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "reminder_opted_out")
                or "You have opted out of follow-up reminders.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="continue_lifecycle",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "followup_booking":
        fresh = _refresh_session_row(session_id)
        stage = map_workflow_stage(fresh["fsm_state"], fresh.get("collected_slots") or {})
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "followup_intro")
                or "Please review your follow-up inbox panel to book your recommended follow-up.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage=stage,  # type: ignore[arg-type]
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(fresh.get("collected_slots") or {}),
                missing_fields=[],
                permitted_next_action="open_followup_rebooking",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status="not_invoked_lifecycle_intent",
            )
        )

    if lc_intent == "book_another_self" and (session.get("patient_id") or session.get("caller_patient_id")):
        sw = switch_patient_context(
            session,
            SwitchPatientContextRequest(mode="self_new_booking", preferred_language=lang),
        )
        session = _refresh_session_row(session_id)
        named_dept = _normalize_department(req.message)
        if not named_dept:
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=sw.message,
                    session_state=SessionStageInfo(
                        fsm_state=session["fsm_state"],
                        workflow_stage="DEPARTMENT_SELECTION",
                        consent_status=session["consent_status"],
                        patient_id=session.get("patient_id"),
                        last_checkpoint_seq=session["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(session.get("collected_slots") or {}),
                    missing_fields=["specialty"],
                    permitted_next_action="select_department",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    active_context=sw.active_context,
                    nlu_status="not_invoked_lifecycle_intent",
                )
            )

    # 6. Local deterministic extraction + Privacy-Hardened Gemini NLU (NO DB lock held!)
    expected_seq = session["last_checkpoint_seq"]
    existing_slots = dict(session.get("collected_slots") or {})
    dmy_established = (
        bool(existing_slots.get("dob_format_established"))
        or session["fsm_state"] in {"REGISTERING", "CONFIRMING_REGISTRATION"}
        or req.registration_data is not None
        or bool(re.search(r"\bdd[-/.]mm[-/.]yyyy\b", req.message or "", re.IGNORECASE))
    )
    local_demo = extract_local_demographics(
        req.message,
        fsm_state=session["fsm_state"],
        assume_dmy=dmy_established,
    )
    local_proposal = _deterministic_fallback_extraction(
        req.message,
        session["fsm_state"],
        assume_dmy=dmy_established,
    )
    pre_validation_errors: List[str] = list(local_demo.validation_errors)
    dob_error_detail: Optional[str] = local_demo.dob_error_detail
    dob_suggestions: List[str] = list(local_demo.dob_suggestions)
    dob_raw_candidate: Optional[str] = local_demo.dob_raw_candidate

    if req.registration_data is not None:
        pre_validation_errors = []
        dob_error_detail = None
        if req.registration_data.full_name and req.registration_data.full_name.strip():
            local_proposal.extracted_fields.full_name = req.registration_data.full_name.strip()
        if req.registration_data.dob and req.registration_data.dob.strip():
            dob_parsed = parse_dob_indian(req.registration_data.dob.strip(), assume_dmy=True)
            if dob_parsed.iso_date:
                local_proposal.extracted_fields.dob = dob_parsed.iso_date
            elif dob_parsed.ambiguous:
                local_proposal.extracted_fields.dob = None
                dob_error_detail = dob_parsed.error_reason
                dob_suggestions = list(dob_parsed.suggestions)
                dob_raw_candidate = dob_parsed.raw_candidate
                pre_validation_errors.append("dob_ambiguous")
            else:
                local_proposal.extracted_fields.dob = None
                dob_error_detail = dob_parsed.error_reason or "invalid_calendar_date"
                dob_raw_candidate = dob_parsed.raw_candidate
                pre_validation_errors.append("dob")
        if req.registration_data.phone and req.registration_data.phone.strip():
            local_proposal.extracted_fields.phone = req.registration_data.phone.strip()
        if req.registration_data.email and req.registration_data.email.strip():
            local_proposal.extracted_fields.email = req.registration_data.email.strip()

    has_local_demographics = any(
        [
            local_proposal.extracted_fields.full_name,
            local_proposal.extracted_fields.dob,
            local_proposal.extracted_fields.phone,
            local_proposal.extracted_fields.email,
            bool(pre_validation_errors),
        ]
    )
    privacy_report = sanitize_administrative_text_for_gemini(req.message)

    is_routine_registration = req.registration_data is not None or (
        not session.get("patient_id")
        and session["fsm_state"] in {"REGISTERING", "IDENTIFYING"}
        and (has_local_demographics or not privacy_report.should_invoke_gemini)
    )
    is_deterministic_production_route = (
        nlu_callable in {extract_administrative_intent, route_administrative_nlu}
        and (
            req.selected_schedule_slot_id is not None
            or bool(GREETING_OR_HELP_PATTERN.match(req.message))
            or bool(
                local_proposal.intent == "book_appointment"
                and (
                    local_proposal.extracted_fields.specialty
                    or local_proposal.extracted_fields.preferred_date_text
                )
            )
        )
    )

    nlu_provider = "deterministic"
    nlu_model = "deterministic"

    if is_routine_registration:
        # Never send routine demographic collection turns to external AI NLU.
        proposal = local_proposal
        nlu_status = "not_invoked_local_registration"
    elif is_deterministic_production_route:
        # Fast deterministic routing avoids external AI latency when structured intent/department is already unambiguous.
        proposal = local_proposal
        nlu_status = "not_invoked_deterministic_route"
    elif not privacy_report.should_invoke_gemini:
        proposal = local_proposal
        nlu_status = (
            "not_invoked_privacy_guard"
            if privacy_report.secret_detected
            else "not_invoked_local_sanitized"
        )
    else:
        if nlu_callable is route_administrative_nlu:
            collected_names = [
                k
                for k in ("full_name", "dob", "phone", "specialty", "preferred_date_text", "reason")
                if (session.get("collected_slots") or {}).get(k)
            ]
            nlu_res = nlu_callable(
                user_text=privacy_report.sanitized_text,
                fsm_state=session["fsm_state"],
                collected_field_names=collected_names,
                language_code=lang,
            )
        else:
            nlu_res = nlu_callable(user_text=privacy_report.sanitized_text, fsm_state=session["fsm_state"])
        nlu_provider = str(getattr(nlu_res, "provider", "gemini") or "gemini")
        nlu_model = str(getattr(nlu_res, "model_used", "unknown") or "unknown")
        if nlu_res.ok and nlu_res.proposal is not None:
            proposal = nlu_res.proposal
            # Preserve locally extracted relative/ISO dates, specialties, or slot details redacted from external AI text.
            if not proposal.extracted_fields.specialty and local_proposal.extracted_fields.specialty:
                proposal.extracted_fields.specialty = local_proposal.extracted_fields.specialty
            if not proposal.extracted_fields.preferred_date_text and local_proposal.extracted_fields.preferred_date_text:
                proposal.extracted_fields.preferred_date_text = local_proposal.extracted_fields.preferred_date_text
            if not proposal.extracted_fields.reason and local_proposal.extracted_fields.reason:
                proposal.extracted_fields.reason = local_proposal.extracted_fields.reason
            nlu_status = "ok"
        else:
            proposal = local_proposal
            nlu_status = f"fallback:{nlu_res.status}"

    # 7. Revalidate session state under FOR UPDATE and apply deterministic transitions
    extracted = proposal.extracted_fields
    new_slots = dict(session.get("collected_slots") or {})
    progress_made = False

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, patient_id, consent_status, fsm_state, collected_slots,
                       pending_action, is_locked_clinical, last_checkpoint_seq
                FROM conversation_sessions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(session_id),),
            )
            fresh = cur.fetchone()
            if fresh is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
            if is_session_clinically_locked(fresh):
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session escalated during turn processing."},
                )
            if fresh["last_checkpoint_seq"] != expected_seq:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "concurrent_turn_conflict",
                        "message": "Another turn updated this session concurrently. Please retry.",
                    },
                )
            if fresh["consent_status"] != "granted":
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "consent_required", "message": "Consent must remain active."},
                )

            new_slots = dict(fresh["collected_slots"] or {})
            target_fsm = fresh["fsm_state"]
            if not fresh.get("patient_id") and target_fsm not in {"CONSENT", "ESCALATED", "HANDOFF"}:
                target_fsm = "REGISTERING"
            elif target_fsm in {"GREETING", "IDENTIFYING"} and fresh.get("patient_id"):
                target_fsm = "SLOT_SELECTION"

            # Merge validated fields incrementally (never overwrite an already-verified patient_id context or bypass VAE)
            validation_errors: List[str] = list(pre_validation_errors)
            if not fresh.get("patient_id"):
                if extracted.full_name:
                    try:
                        new_slots["full_name"] = normalize_full_name(extracted.full_name)
                        progress_made = True
                    except HTTPException:
                        if "full_name" not in validation_errors:
                            validation_errors.append("full_name")

                if extracted.dob:
                    try:
                        parsed_dob = date.fromisoformat(extracted.dob.strip())
                        validate_dob(parsed_dob)
                        new_slots["dob"] = parsed_dob.isoformat()
                        progress_made = True
                    except (ValueError, HTTPException):
                        if "dob" not in validation_errors:
                            validation_errors.append("dob")

                if extracted.phone:
                    try:
                        new_slots["phone"] = normalize_synthetic_phone(extracted.phone)
                        progress_made = True
                    except HTTPException:
                        if "phone" not in validation_errors:
                            validation_errors.append("phone")

                if extracted.email:
                    try:
                        norm_email = normalize_email(extracted.email)
                        if norm_email:
                            new_slots["email"] = norm_email
                            progress_made = True
                    except HTTPException:
                        if "email" not in validation_errors:
                            validation_errors.append("email")

            dept = _normalize_department(extracted.specialty)
            if dept:
                new_slots["specialty"] = dept
                progress_made = True

            resolved_dt = resolve_date_ist(extracted.preferred_date_text)
            if resolved_dt is not None:
                new_slots["preferred_date_ist"] = resolved_dt.isoformat()
                progress_made = True

            if extracted.reason and len(extracted.reason.strip()) >= 3:
                new_slots["reason"] = " ".join(extracted.reason.strip().split())[:300]
                progress_made = True

            if req.selected_schedule_slot_id and fresh.get("patient_id"):
                new_slots["schedule_slot_id"] = str(req.selected_schedule_slot_id)
                progress_made = True
            elif not fresh.get("patient_id") and "schedule_slot_id" in new_slots:
                new_slots.pop("schedule_slot_id", None)

            if req.followup_id and fresh.get("patient_id"):
                new_slots["followup_id"] = str(req.followup_id)
                progress_made = True

            # Normal missing-field collection resets unclear counter; only truly empty unclear turns increment
            if progress_made or validation_errors or proposal.intent not in {"clarify", "unknown"}:
                new_slots["unclear_clarification_count"] = 0
            else:
                new_slots["unclear_clarification_count"] = int(new_slots.get("unclear_clarification_count", 0)) + 1

            # Record DD-MM-YYYY format context once registration workflow prompts for or validates DOB
            pending_reg_missing = [f for f in ("full_name", "dob", "phone") if not new_slots.get(f)]
            if not fresh.get("patient_id") and target_fsm == "REGISTERING" and pending_reg_missing:
                if (
                    dmy_established
                    or "dob" in pending_reg_missing
                    and (
                        "dob" in validation_errors
                        or "dob_ambiguous" in validation_errors
                        or pending_reg_missing[0] == "dob"
                        or "full_name" not in pending_reg_missing
                    )
                ):
                    new_slots["dob_format_established"] = True

            # Invalidate any stale pending registration confirmation proposal/token when pending details change
            invalidated_stale_reg = (
                fresh["fsm_state"] == "CONFIRMING_REGISTRATION"
                and not fresh.get("patient_id")
                and (progress_made or bool(validation_errors))
            )
            if invalidated_stale_reg:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'rejected',
                        error_code = 'details_updated',
                        completed_at = now()
                    WHERE session_id = %s
                      AND action_type = 'register_patient'
                      AND status = 'pending'
                    """,
                    (str(session_id),),
                )

            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = %s,
                    collected_slots = %s::jsonb,
                    pending_action = CASE WHEN %s THEN NULL ELSE pending_action END,
                    updated_at = now()
                WHERE id = %s
                """,
                (target_fsm, json.dumps(new_slots), invalidated_stale_reg, str(session_id)),
            )
            step_ledger = append_ledger_event(
                conn,
                session_id=session_id,
                event_type="conversation_turn_checkpoint",
                input_channel=req.input_channel,
                transcript_sha256=sha256_text(req.message),
                nlu_intent_payload={
                    "intent": proposal.intent,
                    "nlu_status": nlu_status,
                    "provider": nlu_provider,
                    "model": nlu_model,
                },
                redacted_summary=f"Turn processed in {target_fsm} (progress={progress_made}, nlu={nlu_status}).",
            )
            conn.commit()

    # Check if genuinely ambiguous after 1 clarification -> Reception handoff
    unclear_cnt = int(new_slots.get("unclear_clarification_count", 0))
    if unclear_cnt >= 2:
        handoff_res = create_handoff_ticket(
            session_id=session_id,
            reason_code="repeated_failures",
            priority="normal",
            destination_queue=DestinationQueue.RECEPTION,
            summary="Administrative request remained unresolved after clarification.",
            redacted_context={"fsm_state": target_fsm, "nlu_status": nlu_status},
        )
        fresh = _refresh_session_row(session_id)
        return _finalize(
            ConversationTurnResponse(
                assistant_message=localize_template(lang, "unclear_handoff")
                or "Your request remained unclear after clarification, so I have created a reception handoff ticket.",
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="HANDOFF",
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(new_slots),
                missing_fields=[],
                permitted_next_action="await_reception_handoff",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                handoff_status=handoff_res,
                nlu_status=nlu_status,
            )
        )

    if isinstance(step_ledger, dict) and "seq" in step_ledger:
        fresh = {
            **session,
            "fsm_state": target_fsm,
            "collected_slots": new_slots,
            "last_checkpoint_seq": step_ledger["seq"],
        }
    else:
        fresh = _refresh_session_row(session_id)

    # 8. Deterministic stage progression: Registration Proposal vs Availability vs Booking Proposal
    if not fresh.get("patient_id"):
        missing_reg = [f for f in ("full_name", "dob", "phone") if not new_slots.get(f)]
        if not missing_reg and not validation_errors:
            reg_prop = propose_patient_registration(
                fresh,
                PatientRegisterProposeRequest(
                    session_id=session_id,
                    full_name=new_slots["full_name"],
                    dob=date.fromisoformat(new_slots["dob"]),
                    phone=new_slots["phone"],
                    email=new_slots.get("email"),
                    preferred_channel=req.input_channel,
                ),
            )
            fresh = _refresh_session_row(session_id)
            dob_disp = date.fromisoformat(new_slots["dob"]).strftime("%d-%m-%Y")
            reg_summary_dict = reg_prop.patient_summary.model_dump(mode="json")
            loc_reg_prompt = (
                localize_template(
                    lang,
                    "reg_confirm_prompt",
                    full_name=getattr(reg_prop.patient_summary, "full_name", None)
                    or reg_summary_dict.get("full_name")
                    or new_slots["full_name"],
                    dob_display=dob_disp,
                    phone=getattr(reg_prop.patient_summary, "phone_e164", None)
                    or reg_summary_dict.get("phone_e164")
                    or new_slots["phone"],
                )
                or reg_prop.confirmation_prompt
            )
            return _finalize(
                ConversationTurnResponse(
                    assistant_message=loc_reg_prompt,
                    session_state=SessionStageInfo(
                        fsm_state=fresh["fsm_state"],
                        workflow_stage="REGISTRATION_CONFIRMATION",
                        consent_status=fresh["consent_status"],
                        patient_id=fresh.get("patient_id"),
                        last_checkpoint_seq=fresh["last_checkpoint_seq"],
                    ),
                    collected_fields=_sanitize_collected_fields(new_slots),
                    missing_fields=["explicit_confirmation"],
                    pending_confirmation=PendingConfirmationPayload(
                        operation_id=reg_prop.operation_id,
                        action_type="register_patient",
                        confirmation_token=reg_prop.confirmation_token,
                        expires_at=reg_prop.expires_at,
                        summary=reg_prop.patient_summary.model_dump(mode="json"),
                        confirmation_prompt=loc_reg_prompt,
                    ),
                    permitted_next_action="confirm_registration",
                    safety_status=SafetyStatusSummary(
                        classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                        is_locked_clinical=False,
                    ),
                    nlu_status=nlu_status,
                )
            )

        friendly_prompt = _format_patient_registration_prompt(
            missing_reg,
            validation_errors,
            lang=lang,
            collected_fields=new_slots,
            dob_error_detail=dob_error_detail,
            dob_suggestions=dob_suggestions,
            dob_raw_candidate=dob_raw_candidate,
        )
        return _finalize(
            ConversationTurnResponse(
                assistant_message=friendly_prompt,
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="REGISTRATION",
                    consent_status=fresh["consent_status"],
                    patient_id=None,
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(new_slots),
                missing_fields=missing_reg,
                permitted_next_action="provide_registration_details",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status=nlu_status,
            )
        )

    # Registered patient -> Department & Slot Selection
    specialty = new_slots.get("specialty")
    if not specialty:
        dept_choices = localize_department_choices(lang)
        return _finalize(
            ConversationTurnResponse(
                assistant_message=(
                    localize_template(lang, "dept_selection", departments=dept_choices)
                    or f"Which clinic department would you like to book? Available departments: {dept_choices}."
                ),
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="DEPARTMENT_SELECTION",
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(new_slots),
                missing_fields=["specialty"],
                permitted_next_action="select_department",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status=nlu_status,
            )
        )

    date_filter = date.fromisoformat(new_slots["preferred_date_ist"]) if new_slots.get("preferred_date_ist") else None
    avail = list_available_slots(specialty=specialty, date_ist=date_filter, limit=10)
    slots_list: List[AvailableSlotItem] = avail.slots
    loc_dept = localize_department(specialty, lang)
    date_fallback_notice: Optional[str] = None
    if date_filter is not None and not slots_list and not new_slots.get("schedule_slot_id"):
        fallback_avail = list_available_slots(specialty=specialty, date_ist=None, limit=10)
        if fallback_avail.slots:
            slots_list = fallback_avail.slots
            requested_ddmmyyyy = date_filter.strftime("%d-%m-%Y")
            date_fallback_notice = (
                localize_template(
                    lang,
                    "slots_date_fallback",
                    count=len(slots_list),
                    specialty=loc_dept,
                    requested_date=requested_ddmmyyyy,
                )
                or f"No open {loc_dept} slots were available on {requested_ddmmyyyy}, so here are the next {len(slots_list)} upcoming {loc_dept} slots (times shown in Asia/Kolkata). Please select a slot to proceed."
            )

    if new_slots.get("schedule_slot_id"):
        reason_text = new_slots.get("reason") or "Routine outpatient visit"
        active_followup_uuid = (
            req.followup_id
            if req.followup_id is not None
            else (UUID(str(new_slots["followup_id"])) if new_slots.get("followup_id") else None)
        )
        try:
            book_prop = propose_booking(
                fresh,
                BookingProposeRequest(
                    session_id=session_id,
                    schedule_slot_id=UUID(new_slots["schedule_slot_id"]),
                    reason=reason_text,
                    followup_id=active_followup_uuid,
                ),
            )
        except HTTPException:
            # Clear rejected slot selection so session isn't stuck on an invalid/booked slot
            with get_db_connection() as clr_conn:
                with clr_conn.cursor() as cur:
                    cur.execute(
                        "UPDATE conversation_sessions SET collected_slots = collected_slots - 'schedule_slot_id', updated_at = now() WHERE id = %s",
                        (str(session_id),),
                    )
                clr_conn.commit()
            raise
        fresh = _refresh_session_row(session_id)
        slot_ist_disp = ""
        try:
            slot_ist_disp = book_prop.booking_summary.slot_start_utc.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")
        except Exception:
            slot_ist_disp = str(book_prop.booking_summary.slot_start_ist)
        book_summary_dict = book_prop.booking_summary.model_dump(mode="json")
        loc_book_prompt = (
            localize_template(
                lang,
                "booking_confirm_prompt",
                provider_name=getattr(book_prop.booking_summary, "provider_name", None)
                or book_summary_dict.get("provider_name")
                or "",
                department=localize_department(
                    getattr(book_prop.booking_summary, "specialty", None)
                    or book_summary_dict.get("specialty")
                    or specialty,
                    lang,
                ),
                clinic_name=getattr(book_prop.booking_summary, "clinic_name", None)
                or book_summary_dict.get("clinic_name")
                or "",
                slot_label=slot_ist_disp,
                reason=getattr(book_prop.booking_summary, "reason", None)
                or book_summary_dict.get("reason")
                or reason_text,
            )
            or book_prop.confirmation_prompt
        )
        return _finalize(
            ConversationTurnResponse(
                assistant_message=loc_book_prompt,
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="BOOKING_CONFIRMATION",
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(new_slots),
                missing_fields=["explicit_confirmation"],
                available_slots=slots_list,
                pending_confirmation=PendingConfirmationPayload(
                    operation_id=book_prop.operation_id,
                    action_type="book_appointment",
                    confirmation_token=book_prop.confirmation_token,
                    expires_at=book_prop.expires_at,
                    summary=book_prop.booking_summary.model_dump(mode="json"),
                    confirmation_prompt=loc_book_prompt,
                ),
                permitted_next_action="confirm_booking",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status=nlu_status,
            )
        )

    if not slots_list:
        return _finalize(
            ConversationTurnResponse(
                assistant_message=(
                    localize_template(lang, "slots_none", specialty=loc_dept)
                    or f"No open {loc_dept} slots were found for that date. Please choose another date or department."
                ),
                session_state=SessionStageInfo(
                    fsm_state=fresh["fsm_state"],
                    workflow_stage="SLOT_SELECTION",
                    consent_status=fresh["consent_status"],
                    patient_id=fresh.get("patient_id"),
                    last_checkpoint_seq=fresh["last_checkpoint_seq"],
                ),
                collected_fields=_sanitize_collected_fields(new_slots),
                missing_fields=["schedule_slot_id"],
                available_slots=[],
                permitted_next_action="select_different_date_or_department",
                safety_status=SafetyStatusSummary(
                    classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                    is_locked_clinical=False,
                ),
                nlu_status=nlu_status,
            )
        )

    return _finalize(
        ConversationTurnResponse(
            assistant_message=(
                date_fallback_notice
                or localize_template(lang, "slots_found", count=len(slots_list), specialty=loc_dept)
                or f"I found {len(slots_list)} open {loc_dept} slots (times shown in Asia/Kolkata). "
                "Please select a slot to proceed to confirmation."
            ),
            session_state=SessionStageInfo(
                fsm_state=fresh["fsm_state"],
                workflow_stage="SLOT_SELECTION",
                consent_status=fresh["consent_status"],
                patient_id=fresh.get("patient_id"),
                last_checkpoint_seq=fresh["last_checkpoint_seq"],
            ),
            collected_fields=_sanitize_collected_fields(new_slots),
            missing_fields=["schedule_slot_id"],
            available_slots=slots_list,
            permitted_next_action="select_schedule_slot",
            safety_status=SafetyStatusSummary(
                classification=ClinicalClassification.ADMINISTRATIVE_REQUEST,
                is_locked_clinical=False,
            ),
            nlu_status=nlu_status,
        )
    )
