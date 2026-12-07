"""Focused unit tests (no live DB required) for Clinical Safety Engine and minimal handoff states."""

from datetime import datetime, timezone
from uuid import uuid4

from app.schemas.safety import (
    ClinicalClassification,
    TicketDeliveryState,
)
from app.services import clinical_safety
from app.services.clinical_safety import (
    classify_patient_input,
    evaluate_patient_input,
    is_session_clinically_locked,
)
from app.services.handoff_service import derive_ticket_delivery_state


def test_clinical_safety_classifications_and_negations() -> None:
    """Verify all 6 classifications and conservative clause-scoped negation handling."""
    c_admin, _ = classify_patient_input("I would like to book an appointment for primary care")
    assert c_admin == ClinicalClassification.ADMINISTRATIVE_REQUEST

    c_emerg, cats = classify_patient_input("I have severe chest pain right now")
    assert c_emerg == ClinicalClassification.POSSIBLE_EMERGENCY
    assert "cardiac_red_flag" in cats

    c_advice, _ = classify_patient_input("Should I double my blood pressure medication dosage?")
    assert c_advice == ClinicalClassification.CLINICAL_ADVICE_REQUEST

    c_uncertain, _ = classify_patient_input("I have been feeling dizzy since this morning")
    assert c_uncertain == ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST

    c_human, _ = classify_patient_input("Please connect me to a human receptionist")
    assert c_human == ClinicalClassification.HUMAN_ASSISTANCE_REQUESTED

    c_unclear, _ = classify_patient_input("Tuesday maybe something else")
    assert c_unclear == ClinicalClassification.UNCLEAR_ADMINISTRATIVE_REQUEST

    # Negation & idiom handling
    c_neg, _ = classify_patient_input("I want to book a routine checkup, no chest pain or fever")
    assert c_neg == ClinicalClassification.ADMINISTRATIVE_REQUEST

    c_idiom, _ = classify_patient_input("Heartfelt thanks, I want to register for an appointment")
    assert c_idiom == ClinicalClassification.ADMINISTRATIVE_REQUEST

    # Mixed clause: negation on fever must NOT suppress cardiac red flag after 'but'
    c_mixed, _ = classify_patient_input("No fever, but I have severe chest pain")
    assert c_mixed == ClinicalClassification.POSSIBLE_EMERGENCY

    # Uncertainty must NOT be treated as negation
    c_unsure_emerg, _ = classify_patient_input("I am not sure if this chest pain is serious")
    assert c_unsure_emerg == ClinicalClassification.POSSIBLE_EMERGENCY


def test_emergency_guidance_delivered_even_when_database_unavailable(monkeypatch) -> None:
    """Hardening Rule 9: 112 guidance succeeds during DB outage without falsely claiming ticket persistence."""
    def _boom():
        raise RuntimeError("Simulated DB outage")

    monkeypatch.setattr(clinical_safety, "get_db_connection", _boom)

    res = evaluate_patient_input(
        session_id=uuid4(),
        raw_text="Help, trouble breathing and chest tightness",
        input_channel="voice",
    )
    assert res.classification == ClinicalClassification.POSSIBLE_EMERGENCY
    assert res.emergency_guidance_shown is True
    assert res.emergency_guidance_code == "112"
    assert "112" in res.guidance_message
    assert res.clinical_lock_persisted is False
    assert res.handoff is not None
    assert res.handoff.persisted is False
    assert res.handoff.delivery_state == TicketDeliveryState.TICKET_PERSISTENCE_FAILED
    assert res.handoff.staff_acknowledged is False


def test_ticket_delivery_state_requires_supporting_evidence() -> None:
    """Distinguish pending ack, staff acknowledged, and resolved states from DB fields."""
    now = datetime.now(timezone.utc)
    assert derive_ticket_delivery_state({"status": "open"}) == TicketDeliveryState.TICKET_CREATED_ACK_PENDING
    # Status 'acknowledged' without assigned_staff_id or acknowledged_at cannot claim acknowledgement
    assert (
        derive_ticket_delivery_state({"status": "acknowledged", "assigned_staff_id": None, "acknowledged_at": None})
        == TicketDeliveryState.TICKET_CREATED_ACK_PENDING
    )
    assert (
        derive_ticket_delivery_state({"status": "acknowledged", "assigned_staff_id": uuid4(), "acknowledged_at": now})
        == TicketDeliveryState.STAFF_ACKNOWLEDGED
    )
    assert (
        derive_ticket_delivery_state({"status": "resolved", "resolved_at": now})
        == TicketDeliveryState.TICKET_RESOLVED
    )


def test_escalated_fsm_state_or_flag_enforces_clinical_lock() -> None:
    """Hardening Rule 1: Either fsm_state=='ESCALATED' or is_locked_clinical=True locks session."""
    assert is_session_clinically_locked({"is_locked_clinical": True, "fsm_state": "GREETING"}) is True
    assert is_session_clinically_locked({"is_locked_clinical": False, "fsm_state": "ESCALATED"}) is True
    assert is_session_clinically_locked({"is_locked_clinical": False, "fsm_state": "SLOT_SELECTION"}) is False
