"""Day 3.6 Backend Unit Tests: Calendar Math, Follow-Up Date Rules, Access Codes, Privacy Payloads & Lifecycle Intent."""

from __future__ import annotations

from datetime import date, datetime, timezone
import pytest
from fastapi import HTTPException

from app.core.staff_auth import RECEPTIONIST_PERMISSIONS, SUPERVISOR_PERMISSIONS
from app.services.followup_service import add_calendar_months, calculate_followup_date_ist
from app.services.localization import detect_lifecycle_intent, localize_relationship
from app.services.notification_service import build_privacy_preserving_notification_copy
from app.services.patient_context_service import _normalize_access_code, _safe_preserved_slots


def test_add_calendar_months_handles_month_end_and_leap_years() -> None:
    assert add_calendar_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_calendar_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_calendar_months(date(2026, 11, 30), 2) == date(2027, 1, 30)
    assert add_calendar_months(date(2026, 3, 31), 1) == date(2026, 4, 30)


def test_calculate_followup_date_ist_respects_timezone_and_conditional_guards() -> None:
    # 2026-12-10 20:00 UTC is 2026-12-11 01:30 IST
    consult_utc = datetime(2026, 12, 10, 20, 0, 0, tzinfo=timezone.utc)

    rec_days, _ = calculate_followup_date_ist(
        consultation_completed_utc=consult_utc,
        instruction_type="after_days",
        interval_value=7,
    )
    assert rec_days == date(2026, 12, 18)

    rec_weeks, _ = calculate_followup_date_ist(
        consultation_completed_utc=consult_utc,
        instruction_type="after_weeks",
        interval_value=2,
    )
    assert rec_weeks == date(2026, 12, 25)

    rec_cond, status_cond = calculate_followup_date_ist(
        consultation_completed_utc=consult_utc,
        instruction_type="conditional",
    )
    assert rec_cond is None
    assert status_cond == "awaiting_clarification"

    with pytest.raises(HTTPException) as exc:
        calculate_followup_date_ist(
            consultation_completed_utc=consult_utc,
            instruction_type="specific_date",
            specific_date_ist=date(2026, 12, 10),
        )
    assert exc.value.status_code == 422
    assert exc.value.detail["error"] == "followup_date_before_consultation"


def test_privacy_preserving_notification_copy_contains_no_clinical_data() -> None:
    payload = build_privacy_preserving_notification_copy(date(2026, 12, 18))
    assert "18-12-2026" in payload["body_en"]
    assert "18-12-2026" in payload["body_hi"]
    assert "18-12-2026" in payload["body_kn"]
    combined = " ".join(str(v).lower() for v in payload.values())
    for forbidden in ("diagnosis", "prescription", "medication", "blood pressure", "insulin"):
        assert forbidden not in combined


def test_access_code_normalization_and_draft_isolation_strip_pii() -> None:
    assert _normalize_access_code(" cl-ab12 - cd34 ef56-7890 ") == "CLAB12CD34EF567890"
    isolated = _safe_preserved_slots(
        {
            "full_name": "Previous Patient",
            "dob": "2003-04-08",
            "phone": "+919900007722",
            "specialty": "Cardiology",
            "consent_version": "v1",
            "dob_format_established": True,
        }
    )
    assert isolated == {"consent_version": "v1", "dob_format_established": True}


def test_multilingual_lifecycle_intent_detection_and_relationship_localization() -> None:
    assert detect_lifecycle_intent("Book for my mother") == ("family_booking", "mother")
    assert detect_lifecycle_intent("मेरी माँ के लिए अपॉइंटमेंट बुक करें") == ("family_booking", "mother")
    assert detect_lifecycle_intent("ನನ್ನ ತಾಯಿಗಾಗಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಿ") == ("family_booking", "mother")
    assert detect_lifecycle_intent("I visited this hospital before")[0] == "returning_patient"
    assert detect_lifecycle_intent("Show me the appointments I just booked")[0] == "show_appointments"
    assert detect_lifecycle_intent("Doctor asked me to come back for a follow-up")[0] == "followup_booking"
    assert detect_lifecycle_intent("Stop sending reminders")[0] == "opt_out_reminders"
    assert detect_lifecycle_intent("Remind me later")[0] == "remind_later"
    assert detect_lifecycle_intent("Thank you, that's all")[0] == "end_conversation"

    assert localize_relationship("mother", "hi") != "mother"
    assert localize_relationship("mother", "kn") != "mother"


def test_day36_staff_rbac_separation() -> None:
    for recp_perm in (
        "view_followups",
        "record_consultation_completion",
        "record_followup_provenance",
        "issue_synthetic_access_code",
        "assist_followup_rebooking",
    ):
        assert recp_perm in RECEPTIONIST_PERMISSIONS

    for sup_only in (
        "amend_followup",
        "manage_followup_intervention",
        "trigger_demo_reminders",
        "revoke_access_credentials",
    ):
        assert sup_only not in RECEPTIONIST_PERMISSIONS
        assert sup_only in SUPERVISOR_PERMISSIONS
