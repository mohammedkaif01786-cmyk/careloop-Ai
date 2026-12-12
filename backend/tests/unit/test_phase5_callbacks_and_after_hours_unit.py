"""Phase 5 Frontdesk Alignment V2 — Department routing, after-hours clock & callback unit tests."""

from __future__ import annotations

from datetime import datetime, timezone

from app.services.callback_and_routing_service import (
    ALLOWED_CALLBACK_TRANSITIONS,
    evaluate_clinic_operating_status,
    is_callback_request_intent,
    route_administrative_department,
)


def test_phase5_department_routing_and_ambiguous_clarification() -> None:
    """Scenarios 1-2, 21: Deterministic EN/HI/KN department routing & unknown department clarification."""
    assert route_administrative_department("I need someone from billing to contact me")[0] == "billing_insurance"
    assert route_administrative_department("Ask diagnostics to call me in the afternoon")[0] == "diagnostics"
    assert route_administrative_department("Can someone help me with my appointment later?")[0] == "appointment_assistance"
    assert route_administrative_department("Connect me to reception front desk")[0] == "reception"
    assert route_administrative_department("बिलिंग से कॉल चाहिए")[0] == "billing_insurance"
    assert route_administrative_department("ಲ್ಯಾಬ್ ವರದಿ ಬಗ್ಗೆ ಕರೆ ಮಾಡಿ")[0] == "diagnostics"

    # Unknown / ambiguous callback request asks clarification instead of guessing
    dept, _q, needs_clar = route_administrative_department("Please call me back tomorrow")
    assert dept is None and needs_clar is True
    assert is_callback_request_intent("Please call me back tomorrow") is True


def test_phase5_after_hours_ist_injectable_clock_and_urgent_safety() -> None:
    """Scenarios 17, 18, 21: Injectable IST clock detects open/closed hours, next eligible window & urgent 112 notice."""
    central_id = "2c8d45f2-e33c-55db-8d2d-3d950e7f6f3b"

    # Wednesday 11:00 AM IST (05:30 UTC) -> Central Clinic OPEN
    open_utc = datetime(2026, 12, 16, 5, 30, tzinfo=timezone.utc)
    st_open = evaluate_clinic_operating_status(central_id, now_utc=open_utc, preferred_language="en-IN")
    assert st_open.is_open is True

    # Sunday 10:00 PM IST (16:30 UTC) -> Central Clinic CLOSED -> next window Monday 08:00-09:00 IST!
    closed_utc = datetime(2026, 12, 13, 16, 30, tzinfo=timezone.utc)
    st_closed_en = evaluate_clinic_operating_status(central_id, now_utc=closed_utc, preferred_language="en-IN")
    assert st_closed_en.is_open is False
    assert "closed" in st_closed_en.notice.lower()
    assert "not staffed after hours" in st_closed_en.notice.lower()
    assert "112" in st_closed_en.urgent_safety_notice
    assert "do not wait" in st_closed_en.urgent_safety_notice.lower()
    assert "14-12-2026" in st_closed_en.next_callback_window_label_ist or "08:00 AM" in st_closed_en.next_callback_window_label_ist

    # Hindi & Kannada after-hours notices
    st_hi = evaluate_clinic_operating_status(central_id, now_utc=closed_utc, preferred_language="hi-IN")
    assert "112" in st_hi.urgent_safety_notice and "बंद" in st_hi.notice
    st_kn = evaluate_clinic_operating_status(central_id, now_utc=closed_utc, preferred_language="kn-IN")
    assert "112" in st_kn.urgent_safety_notice and "ಮುಚ್ಚಿದೆ" in st_kn.notice


def test_phase5_callback_transition_matrix() -> None:
    """Verify valid & terminal callback lifecycle transitions."""
    assert "acknowledged" in ALLOWED_CALLBACK_TRANSITIONS["requested"]
    assert "completed" in ALLOWED_CALLBACK_TRANSITIONS["in_progress"]
    assert "unable_to_reach" in ALLOWED_CALLBACK_TRANSITIONS["in_progress"]
    assert ALLOWED_CALLBACK_TRANSITIONS["completed"] == frozenset()
    assert ALLOWED_CALLBACK_TRANSITIONS["cancelled"] == frozenset()
