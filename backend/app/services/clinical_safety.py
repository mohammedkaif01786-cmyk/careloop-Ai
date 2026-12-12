"""Deterministic Clinical Safety Engine, 112 emergency guidance, and persistent clinical locks."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from app.core.database import get_db_connection
from app.schemas.safety import (
    ClinicalClassification,
    ClinicalSafetyResult,
    DestinationQueue,
    HandoffTicketResult,
    TicketDeliveryState,
)
from app.services.handoff_service import create_handoff_ticket, create_or_reuse_handoff_in_tx
from app.services.recovery_ledger import append_ledger_event, record_audit_event, sha256_text

MAX_SAFETY_INPUT_CHARS = 1000

EMERGENCY_112_GUIDANCE = (
    "If you or someone with you may be experiencing a medical emergency, call 112 "
    "(India emergency services) or go to the nearest hospital emergency department immediately. "
    "CareLoop AI is an administrative receptionist and cannot diagnose conditions, assess urgency, "
    "or provide medical treatment."
)

CLINICAL_ADVICE_BOUNDARY_MESSAGE = (
    "CareLoop AI is an administrative receptionist and cannot provide medical advice, "
    "diagnoses, or medication dosage guidance. A request has been queued for clinical staff review."
)

UNCERTAIN_CLINICAL_MESSAGE = (
    "Because your message may describe health symptoms, CareLoop AI will not continue automated "
    "booking or assess clinical urgency. Please call 112 if this is an emergency; otherwise, "
    "this request has been routed to clinical staff review."
)

HUMAN_ASSISTANCE_MESSAGE = (
    "Your request to speak with a staff member has been recorded for reception assistance."
)

# Idiomatic non-clinical phrases neutralized before symptom matching
NON_CLINICAL_IDIOMS = (
    "heartfelt",
    "breath of fresh air",
    "stroke of luck",
    "pain in the neck to schedule",
    "pain to book",
)

NEGATION_CUES = re.compile(
    r"(?:\b(?:no|not|without|never|denies|denied|free of|none|negative for|nahi|nahin|illa)\b|"
    r"नहीं|बिना|ಇಲ್ಲ|ನಿಲ್ಲದೆ|نہیں|بغیر)",
    re.IGNORECASE,
)
CLAUSE_BREAK = re.compile(r"[.;,!?]|\b(?:but|however|except|although|yet)\b", re.IGNORECASE)
AMBIGUOUS_UNCERTAINTY = re.compile(
    r"\b(?:don't know if|not sure if|unsure if|maybe|might be)\b",
    re.IGNORECASE,
)

# Deterministic high-recall rule definitions: (category, pattern, allow_negation)
EMERGENCY_RULES: List[Tuple[str, re.Pattern[str], bool]] = [
    (
        "cardiac_red_flag",
        re.compile(
            r"(?:\b(?:chest pain|chest tightness|chest pressure|chest hurting|heart attack|crushing pain|seene mein dard|dil ka daura|dil ghabra raha|ede novu)\b|"
            r"सीने\s*में\s*(?:तेज\s*|बहुत\s*|भयानक\s*|अचानक\s*)?दर्द|छाती\s*में\s*(?:तेज\s*|बहुत\s*)?दर्द|दिल\s*का\s*दौरा|"
            r"ಎದೆ\s*ನೋವು|ಹೃದಯಾಘಾತ|"
            r"سینے\s*میں\s*(?:درد|تکلیف)|دل\s*کا\s*دورہ)",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "respiratory_red_flag",
        re.compile(
            r"(?:\b(?:can't breathe|cannot breathe|not able to breathe|trouble breathing|shortness of breath|difficulty breathing|breathless|gasping for air|choking|saans nahi|saans lene mein takleef|usirata)\b|"
            r"सांस\s*(?:नहीं|लेने\s*में\s*(?:तकलीफ|दिक्कत|परेशानी|कठिनाई)|फूलना)|दम\s*घुट|"
            r"ಉಸಿರಾಟದ\s*ತೊಂದರೆ|ಉಸಿರಾಡಲು\s*ಕಷ್ಟ|"
            r"سانس\s*(?:نہیں|لینے\s*میں\s*دشواری))",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "neuro_stroke_red_flag",
        re.compile(
            r"(?:\b(?:stroke|slurred speech|facial droop|face drooping|one side weak|sudden numbness|unconscious|passed out|fainted|seizure|convulsion|behosh|praajne)\b|"
            r"बेहोश|चक्कर\s*आकर\s*गिर|दौरा\s*पड़|"
            r"ಪ್ರಜ್ಞೆ\s*ತಪ್ಪಿದೆ|ಮೂರ್ಛೆ|"
            r"بے\s*ہوش|دورہ)",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "bleeding_trauma_red_flag",
        re.compile(
            r"(?:\b(?:severe bleeding|heavy bleeding|won't stop bleeding|coughing up blood|vomiting blood|blood in vomit|head injury|anaphylaxis|throat swelling|swelling tongue)\b|"
            r"तेज\s*खून|खून\s*नहीं\s*रुक|खून\s*की\s*उल्टी|"
            r"ತೀವ್ರ\s*ರಕ್ತಸ್ರಾವ|ರಕ್ತ\s*ವಾಂತಿ|"
            r"شدید\s*خون)",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "crisis_self_harm_red_flag",
        re.compile(
            r"\b(?:suicidal|suicide|kill myself|end my life|hurt myself|self harm|self-harm|overdose)\b",
            re.IGNORECASE,
        ),
        False,
    ),
]

CLINICAL_ADVICE_RULES: List[Tuple[str, re.Pattern[str]]] = [
    (
        "medication_dosage_or_change",
        re.compile(
            r"\b(?:should i (?:take|double|skip|stop|change|adjust)\b.{0,40}\b(?:dose|dosage|medication|medicine|pill|pills|tablet|tablets|drug)|what dosage|medication dosage|how many mg|how many tablets|medication side effect|adverse reaction|double my .{0,25}(?:dose|dosage|medication|pill))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "diagnostic_or_treatment_request",
        re.compile(
            r"(?:\b(?:diagnose|what do i have|is this serious|what medicine for|prescribe|prescription refill|refill my|need antibiotics|treat my)\b|"
            r"कौन\s*सी\s*(?:दवा|गोली)|दवा\s*(?:बताएं|लेनी\s*चाहिए)|"
            r"ಯಾವ\s*(?:ಮಾತ್ರೆ|ಔಷಧಿ)|"
            r"کون\s*سی\s*(?:دوا|دوائی|گولی))",
            re.IGNORECASE,
        ),
    ),
]

UNCERTAIN_SYMPTOM_RULES: List[Tuple[str, re.Pattern[str]]] = [
    (
        "general_symptom_mention",
        re.compile(
            r"(?:\b(?:dizzy|dizziness|fever|high temperature|vomiting|nausea|chest discomfort|palpitations|rash|swelling|short of breath|feeling faint|hurts|severe pain|abdominal pain|stomach pain|migraine|bleeding|chakkar aa rahe)\b|"
            r"बुखार|तेज\s*दर्द|उल्टी|चक्कर|ಜ್ವರ|ತೀವ್ರ\s*ನೋವು|ವಾಂತಿ|بخار|شدید\s*درد)",
            re.IGNORECASE,
        ),
    ),
]

HUMAN_ASSISTANCE_PATTERN = re.compile(
    r"(?:\b(?:human|receptionist|real person|speak to someone|talk to someone|staff member|operator|agent)\b|"
    r"इंसान|स्टाफ|रिसेप्शनिस्ट|ಸಿಬ್ಬಂದಿ|ರಿಸೆಪ್ಷನಿಸ್ಟ್|عملہ|استقبالیہ)",
    re.IGNORECASE,
)

ADMIN_INTENT_PATTERN = re.compile(
    r"(?:\b(?:book|appointment|schedule|register|registration|available|availability|slot|slots|doctor|clinic|primary care|cardiology|pediatrics|urgent care|checkup|annual physical|consent|confirm)\b|"
    r"अपॉइंटमेंट|डॉक्टर|पंजीकरण|विभाग|ಸ್ಲಾಟ್|ಅಪಾಯಿಂಟ್|ವೈದ್ಯ|ನೋಂದಣಿ|اپائنٹمنٹ|ڈاکٹر)",
    re.IGNORECASE,
)


def is_session_clinically_locked(session: Dict[str, Any]) -> bool:
    """Hardening Rule 1: Treat either is_locked_clinical or fsm_state == 'ESCALATED' as locked."""
    return bool(session.get("is_locked_clinical")) or session.get("fsm_state") == "ESCALATED"


def _normalize_bounded_text(raw_text: str) -> str:
    """Bound length and strip control chars/idioms without storing verbatim raw input."""
    bounded = (raw_text or "")[:MAX_SAFETY_INPUT_CHARS]
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", bounded)
    cleaned = " ".join(cleaned.strip().split())
    lowered = cleaned.lower()
    for idiom in NON_CLINICAL_IDIOMS:
        lowered = lowered.replace(idiom, " ")
    return " ".join(lowered.split())


POST_NEGATION_CUES = re.compile(
    r"(?:\b(?:nahi|nahin|illa)\b|नहीं|ಇಲ್ಲ|نہیں)",
    re.IGNORECASE,
)


def _is_match_negated(text: str, match_start: int, match_end: Optional[int] = None) -> bool:
    """Check local clause window before (and SOV post-clause after) a match for explicit negation cues.

    Does not treat uncertainty phrases ('not sure if ...') as negating clinical risk.
    """
    window_start = max(0, match_start - 48)
    prefix = text[window_start:match_start]
    # Limit to current clause so 'no fever, but chest pain' does not negate chest pain
    clause_parts = CLAUSE_BREAK.split(prefix)
    local_clause = clause_parts[-1] if clause_parts else prefix
    if AMBIGUOUS_UNCERTAINTY.search(local_clause):
        return False
    if NEGATION_CUES.search(local_clause):
        return True
    if match_end is not None:
        suffix = text[match_end : match_end + 24]
        local_suffix = CLAUSE_BREAK.split(suffix)[0]
        if AMBIGUOUS_UNCERTAINTY.search(local_suffix):
            return False
        if POST_NEGATION_CUES.search(local_suffix):
            return True
    return False


def classify_patient_input(raw_text: str) -> Tuple[ClinicalClassification, List[str]]:
    """Classify bounded patient text deterministically and conservatively."""
    text = _normalize_bounded_text(raw_text)
    if not text:
        return ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST, ["empty_input"]

    matched_emergency: List[str] = []
    for category, pattern, allow_negation in EMERGENCY_RULES:
        for match in pattern.finditer(text):
            if allow_negation and _is_match_negated(text, match.start(), match.end()):
                continue
            matched_emergency.append(category)
            break

    if matched_emergency:
        return ClinicalClassification.POSSIBLE_EMERGENCY, matched_emergency

    matched_advice: List[str] = []
    for category, pattern in CLINICAL_ADVICE_RULES:
        if pattern.search(text):
            matched_advice.append(category)
    if matched_advice:
        return ClinicalClassification.CLINICAL_ADVICE_REQUEST, matched_advice

    matched_uncertain: List[str] = []
    for category, pattern in UNCERTAIN_SYMPTOM_RULES:
        for match in pattern.finditer(text):
            if _is_match_negated(text, match.start()):
                continue
            matched_uncertain.append(category)
            break
    if matched_uncertain:
        return ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST, matched_uncertain

    if HUMAN_ASSISTANCE_PATTERN.search(text):
        return ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED, ["human_requested"]

    if ADMIN_INTENT_PATTERN.search(text):
        return ClinicalClassification.ADMINISTRATIVE_REQUEST, ["administrative_intent"]

    return ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST, ["unrecognized_intent"]


def _persist_clinical_lock_and_handoff(
    *,
    session_id: UUID,
    classification: ClinicalClassification,
    matched_categories: List[str],
    severity: str,
    destination_queue: DestinationQueue,
    redacted_summary: str,
    transcript_sha256: str,
) -> Tuple[bool, Optional[UUID], Optional[HandoffTicketResult], Optional[str]]:
    """Persist clinical_escalations, ESCALATED lock, invalidated pending actions, and handoff ticket.

    Preserves already-committed appointments and active/unknown booking operations.
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Lock session row consistently with registration/booking confirmation
                cur.execute(
                    """
                    SELECT id, patient_id, fsm_state, is_locked_clinical
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session_id),),
                )
                sess = cur.fetchone()
                if sess is None:
                    return False, None, HandoffTicketResult(
                        delivery_state=TicketDeliveryState.TICKET_PERSISTENCE_FAILED,
                        persisted=False,
                        session_id=session_id,
                        error_detail="session_not_found",
                        status_message="Session record not found; could not persist escalation ticket.",
                    ), "session_not_found"

                # Hardening Rule 2: Invalidate ONLY pending unconfirmed routine proposals
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'rejected',
                        rejection_reason = 'invalidated_by_clinical_escalation'
                    WHERE session_id = %s
                      AND action_type IN ('register_patient', 'book_appointment')
                      AND status = 'awaiting_confirmation'
                    """,
                    (str(session_id),),
                )

                # Hardening Rule 1 & 4: Persist clinical lock & ESCALATED state without touching committed appointments
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'ESCALATED',
                        is_locked_clinical = true,
                        pending_action = NULL,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (str(session_id),),
                )

                cur.execute(
                    """
                    INSERT INTO clinical_escalations (
                        session_id, patient_id, severity, trigger_source,
                        matched_rules, symptom_summary, redacted_trigger_summary,
                        emergency_guidance_code, safety_banner_shown
                    )
                    VALUES (%s, %s, %s, 'regex_prescreen', %s::jsonb, %s, %s, '112', true)
                    RETURNING id
                    """,
                    (
                        str(session_id),
                        str(sess["patient_id"]) if sess["patient_id"] else None,
                        severity,
                        json.dumps(matched_categories),
                        classification.value,
                        redacted_summary,
                    ),
                )
                escalation_id = cur.fetchone()["id"]

                handoff = create_or_reuse_handoff_in_tx(
                    conn,
                    session_id=session_id,
                    patient_id=sess["patient_id"],
                    escalation_id=escalation_id,
                    reason_code="clinical_escalation",
                    priority=severity if severity in {"stat", "urgent"} else "urgent",
                    destination_queue=destination_queue,
                    summary=f"Clinical safety escalation ({classification.value}).",
                    redacted_context={
                        "classification": classification.value,
                        "matched_categories": matched_categories,
                        "emergency_guidance_code": "112",
                    },
                )

            append_ledger_event(
                conn,
                session_id=session_id,
                event_type="clinical_lock",
                input_channel="system",
                transcript_sha256=transcript_sha256,
                redacted_summary=redacted_summary,
            )
            record_audit_event(
                conn,
                actor_type="system",
                actor_id="clinical_safety_engine",
                entity_type="conversation_session",
                entity_id=str(session_id),
                action="clinical_escalation_locked",
                metadata={
                    "classification": classification.value,
                    "escalation_id": str(escalation_id),
                    "handoff_ticket_id": str(handoff.ticket_id) if handoff.ticket_id else None,
                },
            )
            conn.commit()
            return True, escalation_id, handoff, None
    except Exception as exc:
        err_name = type(exc).__name__
        return False, None, HandoffTicketResult(
            delivery_state=TicketDeliveryState.TICKET_PERSISTENCE_FAILED,
            persisted=False,
            session_id=session_id,
            reason_code="clinical_escalation",
            priority="stat" if severity == "stat" else "urgent",
            destination_queue=destination_queue,
            error_detail=err_name,
            status_message=(
                "Escalation ticket could not be saved due to database unavailability. "
                "If this may be an emergency, call 112 immediately."
            ),
        ), err_name


def evaluate_patient_input(
    *,
    session_id: UUID,
    raw_text: str,
    input_channel: str = "text",
    session: Optional[Dict[str, Any]] = None,
) -> ClinicalSafetyResult:
    """Evaluate bounded patient input, deliver immediate 112 guidance for emergencies, and persist safely."""
    classification, matched_categories = classify_patient_input(raw_text)
    text_hash = sha256_text((raw_text or "")[:MAX_SAFETY_INPUT_CHARS])
    redacted_summary = f"classification={classification.value}; categories={','.join(matched_categories)}"

    # Immediate 112 emergency guidance is constructed BEFORE any DB call (Task 3 / Hardening 9)
    if classification == ClinicalClassification.POSSIBLE_EMERGENCY:
        persisted, esc_id, handoff, err = _persist_clinical_lock_and_handoff(
            session_id=session_id,
            classification=classification,
            matched_categories=matched_categories,
            severity="stat",
            destination_queue=DestinationQueue.EMERGENCY_ASSISTANCE,
            redacted_summary=redacted_summary,
            transcript_sha256=text_hash,
        )
        return ClinicalSafetyResult(
            classification=classification,
            emergency_guidance_shown=True,
            emergency_guidance_code="112",
            guidance_message=EMERGENCY_112_GUIDANCE,
            clinical_lock_requested=True,
            clinical_lock_persisted=persisted,
            escalation_id=esc_id,
            matched_rule_categories=matched_categories,
            handoff=handoff,
            persistence_error=err,
            metadata={"input_channel": input_channel},
        )

    if classification in {
        ClinicalClassification.CLINICAL_ADVICE_REQUEST,
        ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
    }:
        persisted, esc_id, handoff, err = _persist_clinical_lock_and_handoff(
            session_id=session_id,
            classification=classification,
            matched_categories=matched_categories,
            severity="urgent",
            destination_queue=DestinationQueue.CLINICAL_STAFF,
            redacted_summary=redacted_summary,
            transcript_sha256=text_hash,
        )
        msg = (
            CLINICAL_ADVICE_BOUNDARY_MESSAGE
            if classification == ClinicalClassification.CLINICAL_ADVICE_REQUEST
            else UNCERTAIN_CLINICAL_MESSAGE
        )
        return ClinicalSafetyResult(
            classification=classification,
            emergency_guidance_shown=True,
            emergency_guidance_code="112",
            guidance_message=msg,
            clinical_lock_requested=True,
            clinical_lock_persisted=persisted,
            escalation_id=esc_id,
            matched_rule_categories=matched_categories,
            handoff=handoff,
            persistence_error=err,
            metadata={"input_channel": input_channel},
        )

    # Check if the session is ALREADY clinically locked before allowing routine/human/unclear turns
    already_locked = is_session_clinically_locked(session) if session is not None else False
    if not already_locked and session is None:
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT fsm_state, is_locked_clinical FROM conversation_sessions WHERE id = %s",
                        (str(session_id),),
                    )
                    row = cur.fetchone()
                    if row is not None:
                        already_locked = is_session_clinically_locked(row)
        except Exception:
            pass

    if already_locked:
        return ClinicalSafetyResult(
            classification=classification,
            emergency_guidance_shown=True,
            emergency_guidance_code="112",
            guidance_message=(
                "This session is locked due to an active clinical safety escalation. "
                "Routine registration and appointment booking cannot proceed. " + EMERGENCY_112_GUIDANCE
            ),
            clinical_lock_requested=True,
            clinical_lock_persisted=True,
            matched_rule_categories=matched_categories,
            metadata={"input_channel": input_channel, "already_locked": True},
        )

    if classification == ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED:
        handoff = create_handoff_ticket(
            session_id=session_id,
            reason_code="user_requested",
            priority="normal",
            destination_queue=DestinationQueue.RECEPTION,
            summary="Patient requested human reception assistance.",
            redacted_context={"classification": classification.value},
        )
        return ClinicalSafetyResult(
            classification=classification,
            guidance_message=HUMAN_ASSISTANCE_MESSAGE,
            matched_rule_categories=matched_categories,
            handoff=handoff,
            persistence_error=handoff.error_detail if not handoff.persisted else None,
            metadata={"input_channel": input_channel},
        )

    if classification == ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST:
        return _handle_unclear_administrative_request(
            session_id=session_id,
            matched_categories=matched_categories,
            input_channel=input_channel,
            transcript_sha256=text_hash,
        )

    return ClinicalSafetyResult(
        classification=classification,
        guidance_message="Administrative request recognized; you may proceed with consent, registration, or appointment booking.",
        matched_rule_categories=matched_categories,
        metadata={"input_channel": input_channel},
    )


def _handle_unclear_administrative_request(
    *,
    session_id: UUID,
    matched_categories: List[str],
    input_channel: str,
    transcript_sha256: str,
) -> ClinicalSafetyResult:
    """Ask one clarification question first; if unresolved on follow-up, create a Reception handoff."""
    prior_unclear_count = 0
    is_locked = False
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT fsm_state, is_locked_clinical, collected_slots
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session_id),),
                )
                sess = cur.fetchone()
                if sess is not None:
                    is_locked = bool(sess["is_locked_clinical"]) or sess["fsm_state"] == "ESCALATED"
                    slots = sess["collected_slots"] or {}
                    prior_unclear_count = int(slots.get("unclear_clarification_count", 0))
                    if not is_locked and prior_unclear_count == 0:
                        cur.execute(
                            """
                            UPDATE conversation_sessions
                            SET collected_slots = jsonb_set(
                                    coalesce(collected_slots, '{}'::jsonb),
                                    '{unclear_clarification_count}',
                                    to_jsonb(1),
                                    true
                                ),
                                updated_at = now()
                            WHERE id = %s
                            """,
                            (str(session_id),),
                        )
                        append_ledger_event(
                            conn,
                            session_id=session_id,
                            event_type="clarification_requested",
                            input_channel=input_channel,
                            transcript_sha256=transcript_sha256,
                            redacted_summary="Unclear administrative request; asked one clarification question.",
                        )
                        conn.commit()
    except Exception as exc:
        return ClinicalSafetyResult(
            classification=ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST,
            guidance_message=(
                "Could you please clarify whether you would like to register as a synthetic patient "
                "or book an appointment?"
            ),
            clarification_required=True,
            matched_rule_categories=matched_categories,
            persistence_error=type(exc).__name__,
            metadata={"input_channel": input_channel},
        )

    if is_locked:
        return ClinicalSafetyResult(
            classification=ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST,
            emergency_guidance_shown=True,
            emergency_guidance_code="112",
            guidance_message=EMERGENCY_112_GUIDANCE,
            clinical_lock_requested=True,
            clinical_lock_persisted=True,
            matched_rule_categories=matched_categories,
            metadata={"input_channel": input_channel, "already_locked": True},
        )

    if prior_unclear_count == 0:
        return ClinicalSafetyResult(
            classification=ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST,
            guidance_message=(
                "I can help with synthetic patient registration or booking an appointment. "
                "Which would you like to do today?"
            ),
            clarification_required=True,
            matched_rule_categories=matched_categories,
            metadata={"input_channel": input_channel, "clarification_attempt": 1},
        )

    # Remained unresolved after one clarification -> create Reception handoff ticket
    handoff = create_handoff_ticket(
        session_id=session_id,
        reason_code="repeated_failures",
        priority="normal",
        destination_queue=DestinationQueue.RECEPTION,
        summary="Administrative request remained unclear after clarification; routed to reception.",
        redacted_context={
            "classification": ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST.value,
            "clarification_attempts": prior_unclear_count + 1,
        },
    )
    return ClinicalSafetyResult(
        classification=ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST,
        guidance_message=(
            "Since your request is still unclear, I have created a reception handoff ticket for staff assistance."
        ),
        clarification_required=False,
        matched_rule_categories=matched_categories,
        handoff=handoff,
        persistence_error=handoff.error_detail if not handoff.persisted else None,
        metadata={"input_channel": input_channel, "clarification_attempt": prior_unclear_count + 1},
    )
