"""Local unit tests (no live DB required) for security primitives, normalization, and clinic hours."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.security import (
    canonical_request_hash,
    generate_session_token,
    hash_token,
    verify_token_hash,
)
from app.main import app
from app.services.availability_service import is_within_clinic_hours
from app.services.patient_service import (
    normalize_email,
    normalize_full_name,
    normalize_synthetic_phone,
    validate_dob,
)


def test_session_token_generation_and_constant_time_hashing() -> None:
    """Session tokens have high entropy and verify only against their matching SHA-256 hash."""
    t1 = generate_session_token()
    t2 = generate_session_token()
    assert t1 != t2
    assert len(t1) >= 40
    h1 = hash_token(t1)
    assert h1 != t1
    assert verify_token_hash(t1, h1) is True
    assert verify_token_hash(t2, h1) is False


def test_canonical_request_hash_is_order_independent() -> None:
    """Canonical payload hashing detects any altered field regardless of key order."""
    h1 = canonical_request_hash({"a": 1, "b": "confirm"})
    h2 = canonical_request_hash({"b": "confirm", "a": 1})
    h3 = canonical_request_hash({"a": 1, "b": "reject"})
    assert h1 == h2
    assert h1 != h3


def test_patient_normalization_and_validation_rules() -> None:
    """Verify strict name, DOB, synthetic phone, and email validation."""
    assert normalize_full_name("  Aarav   Sharma  ") == "Aarav Sharma"
    with pytest.raises(HTTPException):
        normalize_full_name("12345")

    assert validate_dob(date(1992, 5, 14)) == date(1992, 5, 14)
    with pytest.raises(HTTPException):
        validate_dob(date(2099, 1, 1))
    with pytest.raises(HTTPException):
        validate_dob(date(1850, 1, 1))

    assert normalize_synthetic_phone("555-019-9001") == "+15550199001"
    assert normalize_synthetic_phone("+91 98000 12345") == "+919800012345"
    with pytest.raises(HTTPException):
        normalize_synthetic_phone("bad-phone")

    assert normalize_email("  TEST@Synthetic.Local ") == "test@synthetic.local"
    with pytest.raises(HTTPException):
        normalize_email("not-an-email")


def test_clinic_operating_hours_checked_in_asia_kolkata() -> None:
    """Clinic hours check converts UTC timestamps to Asia/Kolkata accurately."""
    hours = {"mon": ["08:00", "18:00"], "sun": None}
    # 2026-12-07 is Monday. 09:00 UTC = 14:30 IST (inside 08:00-18:00 IST)
    s_ok = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    e_ok = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
    assert is_within_clinic_hours(s_ok, e_ok, "Asia/Kolkata", hours) is True

    # 13:00 UTC = 18:30 IST (outside 08:00-18:00 IST)
    s_late = datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)
    e_late = datetime(2026, 12, 7, 13, 30, tzinfo=timezone.utc)
    assert is_within_clinic_hours(s_late, e_late, "Asia/Kolkata", hours) is False

    # Sunday closed
    s_sun = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)
    e_sun = datetime(2026, 12, 13, 9, 30, tzinfo=timezone.utc)
    assert s_sun.astimezone(ZoneInfo("Asia/Kolkata")).weekday() == 6
    assert is_within_clinic_hours(s_sun, e_sun, "Asia/Kolkata", hours) is False


def test_request_size_limit_rejects_oversized_payloads() -> None:
    """Enforce 16 KB abuse limit on intake endpoints."""
    client = TestClient(app)
    oversized = '{"channel":"voice","pad":"' + ("x" * 20000) + '"}'
    resp = client.post(
        "/api/v1/sessions",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
