"""Genuine live Gemini API test gated behind Clinical Safety Engine."""

import pytest

from app.core.config import get_settings
from app.schemas.safety import ClinicalClassification
from app.services.clinical_safety import classify_patient_input
from app.services.gemini_nlu import extract_administrative_intent


def test_live_gemini_structured_booking_extraction_after_safety_gate() -> None:
    """Execute one genuine Gemini API call on a synthetic administrative request."""
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.is_gemini_configured:
        pytest.skip("GEMINI_API_KEY not configured; skipping live Gemini API test.")

    user_msg = "I want to book an appointment tomorrow."
    safety_class, _ = classify_patient_input(user_msg)
    assert safety_class == ClinicalClassification.ADMINISTRATIVE_REQUEST

    res = extract_administrative_intent(user_text=user_msg, fsm_state="GREETING")
    assert res.ok is True, f"Expected live Gemini success, got status={res.status} detail={res.error_detail}"
    assert res.status == "ok"
    assert res.proposal is not None
    assert res.proposal.intent == "book_appointment"
    assert res.proposal.clarification_required is True
    assert res.proposal.extracted_fields.preferred_date_text is not None
    assert "tomorrow" in res.proposal.extracted_fields.preferred_date_text.lower()
