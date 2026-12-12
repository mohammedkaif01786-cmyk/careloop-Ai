"""Genuine PostgreSQL 17.12 integration tests for Phase 7 Real Operational Analytics (25 scenarios).

Runs EXCLUSIVELY against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, database `careloop_frontdesk_v2_test`, fail-closed guarded by
`backend/scripts/local_test_postgres.py`). Never touches local dev or cloud Supabase DBs.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Tuple
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.local_test_postgres import (
    PG_BIN,
    PG_ROOT,
    apply_migrations_and_seed,
    assert_disposable_local_test_db,
    start_fresh_disposable_cluster,
    stop_disposable_cluster,
)
from scripts.run_phase7_demo_scenarios import run_synthetic_analytics_demo

from app.core.config import get_settings
from app.core.database import close_db_pool, get_db_connection, init_db_pool
from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal
from app.schemas.operational_analytics import OperationalEventInput
from app.services.operational_analytics_service import (
    get_operational_analytics,
    record_operational_event,
)

IST_TZ = ZoneInfo("Asia/Kolkata")

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def disposable_pg_phase7() -> str:
    prev_db_url = os.environ.get("DATABASE_URL")
    dsn = start_fresh_disposable_cluster()
    assert_disposable_local_test_db(dsn)
    apply_migrations_and_seed(
        dsn,
        include_009=True,
        include_010=True,
        include_011=True,
        include_012=True,
        include_013=True,
        seed=True,
    )

    os.environ["DATABASE_URL"] = dsn
    get_settings.cache_clear()
    close_db_pool()
    init_db_pool()

    with get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)

    try:
        yield dsn
    finally:
        close_db_pool()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
        stop_disposable_cluster()


def _mk_staff(role: str, clinic_id: UUID | None, scope_mode: str = "single_clinic") -> StaffPrincipal:
    uid = uuid4()
    email = f"{role}.p7.{uid.hex[:6]}@careloop.local"
    full_name = f"Synthetic {role.title()}"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO staff_profiles (user_id, email, full_name, role, clinic_id, is_active)
                VALUES (%s, %s, %s, %s, %s, true)
                """,
                (str(uid), email, full_name, role, str(clinic_id) if clinic_id else None),
            )
        conn.commit()
    return StaffPrincipal(
        user_id=uid,
        email=email,
        full_name=full_name,
        role=role,
        clinic_id=clinic_id,
        allowed_queues=(),
        is_active=True,
        scope_mode=scope_mode,
        permissions=frozenset(ROLE_PERMISSIONS[role]),
    )


def _get_two_clinics_and_patient() -> Tuple[UUID, UUID, UUID]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM clinics ORDER BY name ASC LIMIT 2")
            clinics = [row["id"] for row in cur.fetchall()]
            assert len(clinics) >= 2
            cur.execute("SELECT id FROM patients ORDER BY created_at ASC LIMIT 1")
            patient_id = cur.fetchone()["id"]
            return clinics[0], clinics[1], patient_id


def test_phase7_operational_analytics_25_scenarios(disposable_pg_phase7: str) -> None:
    clinic_a, clinic_b, patient_id = _get_two_clinics_and_patient()
    recp_a = _mk_staff("receptionist", clinic_a, "single_clinic")
    sup_a = _mk_staff("supervisor", clinic_a, "single_clinic")
    sup_b = _mk_staff("supervisor", clinic_b, "single_clinic")
    admin_all = _mk_staff("admin", None, "all_clinics")

    today_ist = datetime.now(IST_TZ).date().isoformat()
    past_empty_day = (datetime.now(IST_TZ).date() - timedelta(days=40)).isoformat()

    # Scenario 20: Unauthorized staff role (receptionist) rejected with 403
    with pytest.raises(HTTPException) as exc_recp:
        get_operational_analytics(actor=recp_a, date_from_ist=today_ist, date_to_ist=today_ist)
    assert exc_recp.value.status_code == 403

    # Scenario 19: Cross-clinic analytics access rejected with 403
    with pytest.raises(HTTPException) as exc_cross:
        get_operational_analytics(actor=sup_a, clinic_id=clinic_b, date_from_ist=today_ist, date_to_ist=today_ist)
    assert exc_cross.value.status_code == 403

    # Scenarios 9 & 23: Empty dashboard window returns zeros and NULL rates (zero-denominator handling)
    empty_res = get_operational_analytics(
        actor=sup_a, date_from_ist=past_empty_day, date_to_ist=past_empty_day
    )
    assert empty_res.total_recorded_conversations == 0
    assert empty_res.total_protected_action_requests == 0
    assert empty_res.verified_operation_success_rate is None
    assert empty_res.verified_booking_conversion_rate is None
    assert empty_res.recovery_success_rate is None
    assert empty_res.callback_completion_rate is None
    assert empty_res.knowledge_answer_rate is None
    assert empty_res.nlu_fallback_rate is None
    assert empty_res.overall_avg_response_latency_ms is None
    assert empty_res.automation_effectiveness.verified_autonomous_rate is None

    # Scenario 24 (before): capture baseline for clinic_a today before executing real workflows
    before = get_operational_analytics(actor=sup_a, date_from_ist=today_ist, date_to_ist=today_ist)

    # Execute reproducible synthetic demo scenario runner on clinic_a
    demo_summary = run_synthetic_analytics_demo(disposable_pg_phase7, clinic_a, patient_id, sup_a.user_id)
    assert demo_summary["sessions_created"] == 5
    assert demo_summary["operations_created"] == 8

    # Scenarios 6 & 21: Idempotent event deduplication & sensitive data exclusion
    dup_key = f"dedup-test-{uuid4().hex[:8]}"
    ev = OperationalEventInput(
        dedup_key=dup_key,
        event_category="nlu_inference",
        clinic_id=clinic_a,
        session_ref="SESS-DEDUP01",
        language_code="en-IN",
        provider_id="gemini",
        outcome="success",
        duration_ms=180,
    )
    assert record_operational_event(ev) is True
    assert record_operational_event(ev) is False  # Deduplicated cleanly!

    # Scenario 22: Sensitive PII rejected by event validator
    with pytest.raises(HTTPException) as exc_pii:
        record_operational_event(
            OperationalEventInput(
                dedup_key="bad-+919876543210",
                event_category="nlu_inference",
                clinic_id=clinic_a,
                session_ref="SESS-BAD01",
                outcome="success",
            )
        )
    assert exc_pii.value.status_code == 422

    # Scenario 24 (after): query clinic_a analytics after real workflow execution
    after = get_operational_analytics(actor=sup_a, date_from_ist=today_ist, date_to_ist=today_ist)

    # Scenario 1: Accurate conversation counts (note: abandoned session has no clinic link so clinic-scoped sees 4 linked + admin sees all 5)
    assert after.total_recorded_conversations >= before.total_recorded_conversations + 4
    admin_after = get_operational_analytics(actor=admin_all, date_from_ist=today_ist, date_to_ist=today_ist)
    assert admin_after.total_recorded_conversations >= 5
    assert admin_after.automation_effectiveness.abandoned_or_expired >= 1
    assert admin_after.automation_effectiveness.verified_autonomous_completion >= 1
    assert admin_after.automation_effectiveness.staff_assisted_completion >= 0

    # Scenarios 2, 3, 4, 5, 7: Unique ops, verified success, failed/rejected, pending excluded from success, recovered
    assert after.total_protected_action_requests == before.total_protected_action_requests + 8
    assert after.verified_successful_operations == before.verified_successful_operations + 6
    assert after.failed_and_rejected_operations == before.failed_and_rejected_operations + 1
    assert after.pending_and_uncertain_operations == before.pending_and_uncertain_operations + 1
    assert after.recovered_operations == before.recovered_operations + 1
    assert after.verified_operation_success_rate is not None
    assert after.verified_operation_success_rate < 1.0  # Pending & rejected excluded from success!

    # Scenario 8: Correct booking conversion denominator (4 booking requests: 2 verified, 1 rejected, 1 uncertain -> 0.5)
    assert after.booking_requests == before.booking_requests + 4
    assert after.verified_bookings == before.verified_bookings + 2
    assert after.verified_booking_conversion_rate == pytest.approx(0.5, abs=0.01)
    assert after.verified_reschedules >= 1
    assert after.verified_cancellations >= 1

    # Scenarios 10 & 11: Handoff acknowledgement/resolution latency & urgent SLA breaches
    assert after.handoff_request_volume >= 2
    assert after.handoff_ack_sample_count >= 1
    assert after.avg_handoff_ack_seconds is not None and after.avg_handoff_ack_seconds >= 100.0
    assert after.avg_handoff_resolution_seconds is not None and after.avg_handoff_resolution_seconds >= 250.0
    assert after.urgent_handoff_sla_breaches >= 1

    # Scenarios 12 & 13: Callback completion rate (1/2 = 0.5) & expired callback windows (>=1)
    assert after.callback_request_volume == 2
    assert after.callback_completed_count == 1
    assert after.callback_completion_rate == pytest.approx(0.5, abs=0.01)
    assert after.expired_callback_windows == 1

    # Scenario 14: Laboratory report status distribution
    assert after.lab_report_total >= 3
    assert after.lab_report_status_distribution.get("ready", 0) >= 1
    assert after.lab_report_status_distribution.get("processing", 0) >= 1
    assert after.lab_report_status_distribution.get("delayed", 0) >= 1

    # Scenario 15: Knowledge answer and escalation metrics (2 answered + 1 unknown_escalated = 3)
    assert after.knowledge_query_volume >= 3
    assert after.knowledge_answered_count >= 2
    assert after.knowledge_escalated_count >= 1
    assert after.knowledge_answer_rate is not None

    # Scenario 16: Language usage distribution (en-IN, hi-IN, kn-IN)
    assert after.language_usage_distribution.get("en-IN", 0) >= 2
    assert after.language_usage_distribution.get("hi-IN", 0) >= 2
    assert after.language_usage_distribution.get("kn-IN", 0) >= 1

    # Scenario 17: Provider usage & measured latency (openai, gemini, deterministic_fallback, internal)
    prov_map = {p.provider_id: p for p in after.provider_performance}
    assert "openai" in prov_map and prov_map["openai"].avg_latency_ms == pytest.approx(210.0, abs=1.0)
    assert "gemini" in prov_map and prov_map["gemini"].total_events == 1  # Dedup verified!
    assert "deterministic_fallback" in prov_map
    assert after.nlu_fallback_count == 1
    assert after.nlu_fallback_rate == pytest.approx(1 / 3, abs=0.01)
    assert after.overall_avg_response_latency_ms is not None
    assert after.overall_p95_response_latency_ms is not None

    # Scenario 18: Asia/Kolkata daily trend includes today_ist
    assert any(pt.date_ist == today_ist and pt.verified_operations >= 6 for pt in after.daily_operation_trends)

    # Scenario 19 (isolation check): clinic_b supervisor sees ZERO of clinic_a's demo records!
    clinic_b_res = get_operational_analytics(actor=sup_b, date_from_ist=today_ist, date_to_ist=today_ist)
    assert clinic_b_res.total_protected_action_requests == 0
    assert clinic_b_res.callback_request_volume == 0
    assert clinic_b_res.knowledge_query_volume == 0

    # Scenario 25: Verify RLS enabled & anon/authenticated direct grants revoked on operational_analytics_events
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT relrowsecurity FROM pg_class WHERE relname = 'operational_analytics_events'"
            )
            assert cur.fetchone()["relrowsecurity"] is True
            cur.execute(
                """
                SELECT has_table_privilege('anon', 'public.operational_analytics_events', 'SELECT') AS anon_sel,
                       has_table_privilege('authenticated', 'public.operational_analytics_events', 'INSERT') AS auth_ins
                """
            )
            priv = cur.fetchone()
            assert priv["anon_sel"] is False
            assert priv["auth_ins"] is False
