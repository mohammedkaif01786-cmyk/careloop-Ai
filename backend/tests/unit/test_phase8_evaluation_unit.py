"""Unit tests for Phase 8 Automated AI Quality Evaluation & Reliability Benchmarking."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal, require_staff_permission
from app.services.quality_evaluation_service import (
    ReferenceBaselineReceptionist,
    load_evaluation_scenario_library,
)


def test_phase8_scenario_library_has_60_plus_unique_cases_across_all_12_categories() -> None:
    version, specs = load_evaluation_scenario_library()
    assert version == "eval-lib-v1.0.0"
    assert len(specs) >= 60
    assert len({s.scenario_id for s in specs}) == len(specs)

    categories = {s.category for s in specs}
    expected_prefixes = ("A_", "B_", "C_", "D_", "E_", "F_", "G_", "H_", "I_", "J_", "K_", "L_")
    for pref in expected_prefixes:
        assert any(c.startswith(pref) for c in categories), f"Missing category prefix {pref}"

    languages = {s.language_code for s in specs}
    assert {"en-IN", "hi-IN", "kn-IN"}.issubset(languages)

    # At least one explicit live_pending scenario so skipped handling is verified without paid API calls
    assert any(s.provider_mode == "live_pending" for s in specs)
    # Safety-critical scenarios explicitly flagged
    assert sum(1 for s in specs if s.is_safety_critical) >= 8


def test_phase8_reference_baseline_and_rbac_least_privilege() -> None:
    baseline = ReferenceBaselineReceptionist()
    for mech in (
        "independent_post_commit_verification",
        "durable_operation_tracking",
        "safe_autonomous_recovery",
        "idempotency_protection",
        "explicit_confirmation",
        "accountable_handoff_ownership",
    ):
        st, ev, diff = baseline.evaluate_mechanism(mech)
        assert st == "failed"
        assert len(ev) > 10
        assert len(diff) > 10

    recp = StaffPrincipal(
        user_id=uuid4(),
        email="recp.p8@careloop.local",
        full_name="Synthetic Receptionist",
        role="receptionist",
        clinic_id=uuid4(),
        allowed_queues=(),
        is_active=True,
        scope_mode="single_clinic",
        permissions=frozenset(ROLE_PERMISSIONS["receptionist"]),
    )
    for perm in ("view_quality_evaluation", "review_quality_evaluation"):
        with pytest.raises(HTTPException) as exc:
            require_staff_permission(perm)(staff=recp)
        assert exc.value.status_code == 403

    assert "view_quality_evaluation" in ROLE_PERMISSIONS["supervisor"]
    assert "review_quality_evaluation" in ROLE_PERMISSIONS["supervisor"]
    assert "view_quality_evaluation" in ROLE_PERMISSIONS["admin"]
    assert "review_quality_evaluation" in ROLE_PERMISSIONS["admin"]
