"""Phase 5 Frontdesk Alignment V2 — Department routing, after-hours clock & callback unit tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.services import callback_and_routing_service
from app.services.callback_and_routing_service import (
    ALLOWED_CALLBACK_TRANSITIONS,
    evaluate_clinic_operating_status,
    is_callback_request_intent,
    list_callback_clinics,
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
    central_id = "ff562e53-cbfe-52b8-abc3-e0df289e6855"
    northside_id = "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e"

    # Wednesday 11:00 AM IST (05:30 UTC) -> Central Clinic OPEN
    open_utc = datetime(2026, 12, 16, 5, 30, tzinfo=timezone.utc)
    st_open = evaluate_clinic_operating_status(central_id, now_utc=open_utc, preferred_language="en-IN")
    assert st_open.is_open is True

    # Sunday 10:00 AM IST (04:30 UTC) -> Central CLOSED, Northside OPEN (09:00-17:00 IST)
    sun_morning_utc = datetime(2026, 12, 13, 4, 30, tzinfo=timezone.utc)
    st_cent_sun = evaluate_clinic_operating_status(central_id, now_utc=sun_morning_utc, preferred_language="en-IN")
    st_north_sun = evaluate_clinic_operating_status(northside_id, now_utc=sun_morning_utc, preferred_language="en-IN")
    assert st_cent_sun.is_open is False
    assert "14 Dec 2026" in st_cent_sun.next_callback_window_label_ist
    assert st_north_sun.is_open is True
    assert "13 Dec 2026" in st_north_sun.next_callback_window_label_ist

    # Midnight IST rollover: Saturday 23:45 IST (18:15 UTC) -> Northside next window Sunday 09:00-10:00 IST, Central Monday 08:00-09:00 IST
    sat_late_utc = datetime(2026, 12, 12, 18, 15, tzinfo=timezone.utc)
    st_north_mid = evaluate_clinic_operating_status(northside_id, now_utc=sat_late_utc, preferred_language="en-IN")
    st_cent_mid = evaluate_clinic_operating_status(central_id, now_utc=sat_late_utc, preferred_language="en-IN")
    assert "13 Dec 2026" in st_north_mid.next_callback_window_label_ist and "09:00 AM" in st_north_mid.next_callback_window_label_ist
    assert "14 Dec 2026" in st_cent_mid.next_callback_window_label_ist and "08:00 AM" in st_cent_mid.next_callback_window_label_ist

    # Unknown / stale hardcoded UUID must return 404 clinic_not_found (never silently substitute)
    with pytest.raises(HTTPException) as exc_stale:
        evaluate_clinic_operating_status("a6f74011-a2b1-5fa5-8fc7-e428060354a3", now_utc=open_utc)
    assert exc_stale.value.status_code == 404
    assert exc_stale.value.detail["error"] == "clinic_not_found"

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


def test_bug003_db_driven_clinic_discovery_arbitrary_uuid_malformed_hours_and_db_unavailable(monkeypatch) -> None:
    """Prove clinic discovery & operating status are genuinely DB-driven with arbitrary UUIDs and fail closed."""
    custom_id = uuid4()
    rows_state: list[dict] = [
        {
            "id": custom_id,
            "name": "Arbitrary Synthetic Clinic",
            "timezone": "Asia/Kolkata",
            "hours_json": {
                "mon": ["10:00", "16:00"],
                "tue": ["10:00", "16:00"],
                "wed": ["10:00", "16:00"],
                "thu": ["10:00", "16:00"],
                "fri": ["10:00", "16:00"],
                "sat": None,
                "sun": None,
            },
        }
    ]
    fail_db = {"enabled": False}

    class _FakeCur:
        def __init__(self):
            self._rows = []

        def execute(self, sql: str, params=None):
            if "WHERE id = %s" in sql and params:
                self._rows = [r for r in rows_state if str(r["id"]) == str(params[0])]
            else:
                self._rows = list(rows_state)

        def fetchall(self):
            return list(self._rows)

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCur()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db():
        if fail_db["enabled"]:
            raise HTTPException(status_code=503, detail={"error": "db_unavailable"})
        yield _FakeConn()

    monkeypatch.setenv("DATABASE_URL", "postgresql://test-only")
    monkeypatch.setattr(callback_and_routing_service, "get_db_connection", _fake_db)

    # 1. Authoritative clinic discovery returns arbitrary DB clinic
    listed = list_callback_clinics()
    assert len(listed.clinics) == 1
    assert listed.clinics[0].clinic_id == custom_id
    assert listed.clinics[0].name == "Arbitrary Synthetic Clinic"

    # 2. Operating status works for arbitrary non-seed UUID using DB hours_json (10:00-16:00 IST)
    mon_11am_ist = datetime(2026, 12, 14, 5, 30, tzinfo=timezone.utc)
    st = evaluate_clinic_operating_status(str(custom_id), now_utc=mon_11am_ist)
    assert st.clinic_id == str(custom_id)
    assert st.clinic_name == "Arbitrary Synthetic Clinic"
    assert st.is_open is True

    # 3. Unknown clinic UUID returns 404 clinic_not_found
    with pytest.raises(HTTPException) as exc_404:
        evaluate_clinic_operating_status(str(uuid4()), now_utc=mon_11am_ist)
    assert exc_404.value.status_code == 404

    # 4. Malformed hours_json fails closed with 503 clinic_hours_unavailable
    rows_state[0]["hours_json"] = {"mon": ["18:00", "08:00"]}
    with pytest.raises(HTTPException) as exc_bad_hrs:
        evaluate_clinic_operating_status(str(custom_id), now_utc=mon_11am_ist)
    assert exc_bad_hrs.value.status_code == 503
    assert exc_bad_hrs.value.detail["error"] == "clinic_hours_unavailable"

    # 5. Empty clinic table returns empty list cleanly and 404 on default after-hours lookup
    rows_state.clear()
    assert list_callback_clinics().clinics == []
    with pytest.raises(HTTPException) as exc_empty:
        evaluate_clinic_operating_status(None, now_utc=mon_11am_ist)
    assert exc_empty.value.status_code == 404

    # 6. Database unavailable fails closed with 503 (never silently substitutes fallback data)
    fail_db["enabled"] = True
    with pytest.raises(HTTPException) as exc_503_list:
        list_callback_clinics()
    assert exc_503_list.value.status_code == 503
    with pytest.raises(HTTPException) as exc_503_hrs:
        evaluate_clinic_operating_status(str(custom_id), now_utc=mon_11am_ist)
    assert exc_503_hrs.value.status_code == 503

    # 7. Production/Render environment with empty DATABASE_URL MUST fail closed (never enable offline fallback!)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(HTTPException) as exc_prod_fail_closed:
        evaluate_clinic_operating_status("ff562e53-cbfe-52b8-abc3-e0df289e6855", now_utc=mon_11am_ist)
    assert exc_prod_fail_closed.value.status_code == 503


def test_phase5_callback_transition_matrix() -> None:
    """Verify valid & terminal callback lifecycle transitions."""
    assert "acknowledged" in ALLOWED_CALLBACK_TRANSITIONS["requested"]
    assert "completed" in ALLOWED_CALLBACK_TRANSITIONS["in_progress"]
    assert "unable_to_reach" in ALLOWED_CALLBACK_TRANSITIONS["in_progress"]
    assert ALLOWED_CALLBACK_TRANSITIONS["completed"] == frozenset()
    assert ALLOWED_CALLBACK_TRANSITIONS["cancelled"] == frozenset()
