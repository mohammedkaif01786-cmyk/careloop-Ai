"""Unit tests for Phase 7 Operational Analytics (safe denominators, IST boundaries, PII rejection, RBAC)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal, require_staff_permission
from app.schemas.operational_analytics import OperationalEventInput
from app.services.operational_analytics_service import (
    _safe_rate,
    parse_ist_date_range,
    validate_operational_event,
)


def test_phase7_zero_denominator_returns_none_not_zero() -> None:
    assert _safe_rate(0, 0) is None
    assert _safe_rate(3, 0) is None
    assert _safe_rate(3, 4) == 0.75


def test_phase7_ist_date_range_boundaries_and_bounds_enforcement() -> None:
    d_from, d_to, start_utc, end_utc = parse_ist_date_range("2026-12-10", "2026-12-12")
    assert d_from == "2026-12-10"
    assert d_to == "2026-12-12"
    # 2026-12-10 00:00:00 IST == 2026-12-09 18:30:00 UTC
    assert start_utc.isoformat() == "2026-12-09T18:30:00+00:00"
    # 2026-12-12 23:59:59.999999 IST == 2026-12-12 18:29:59.999999 UTC
    assert end_utc.strftime("%Y-%m-%d %H:%M:%S") == "2026-12-12 18:29:59"

    # Reversed dates rejected (422)
    with pytest.raises(HTTPException) as exc_rev:
        parse_ist_date_range("2026-12-15", "2026-12-10")
    assert exc_rev.value.status_code == 422

    # Window > 90 days rejected (422)
    with pytest.raises(HTTPException) as exc_big:
        parse_ist_date_range("2026-01-01", "2026-12-12")
    assert exc_big.value.status_code == 422


def test_phase7_analytics_event_validation_rejects_pii_and_tokens() -> None:
    # Safe allowlisted event passes
    validate_operational_event(
        OperationalEventInput(
            dedup_key="evt-safe-1234",
            event_category="knowledge_query",
            session_ref="SESS-ABCD1234",
            department="Reception",
            language_code="en-IN",
            provider_id="internal",
            outcome="answered",
            duration_ms=12,
        )
    )

    # Phone number in dedup_key rejected
    with pytest.raises(HTTPException) as exc_phone:
        validate_operational_event(
            OperationalEventInput(
                dedup_key="evt-+919876543210",
                event_category="knowledge_query",
                session_ref="SESS-ABCD1234",
                outcome="answered",
            )
        )
    assert exc_phone.value.status_code == 422

    # Email in dedup_key rejected
    with pytest.raises(HTTPException) as exc_email:
        validate_operational_event(
            OperationalEventInput(
                dedup_key="evt-user@example.com",
                event_category="nlu_inference",
                session_ref="SESS-ABCD1234",
                outcome="success",
            )
        )
    assert exc_email.value.status_code == 422

    # Receptionist denied view_analytics (403)
    recp = StaffPrincipal(
        user_id=uuid4(),
        email="recp.p7@careloop.local",
        full_name="Synthetic Receptionist",
        role="receptionist",
        clinic_id=uuid4(),
        allowed_queues=(),
        is_active=True,
        scope_mode="single_clinic",
        permissions=frozenset(ROLE_PERMISSIONS["receptionist"]),
    )
    checker = require_staff_permission("view_analytics")
    with pytest.raises(HTTPException) as exc_rbac:
        checker(staff=recp)
    assert exc_rbac.value.status_code == 403
