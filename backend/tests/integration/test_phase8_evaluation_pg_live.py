"""Genuine PostgreSQL 17.12 integration tests for Phase 8 Automated AI Quality Evaluation (62 scenarios + 20 acceptance checks).

Runs EXCLUSIVELY against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, database `careloop_frontdesk_v2_test`, fail-closed guarded by
`backend/scripts/local_test_postgres.py`). Never touches local dev or cloud Supabase DBs.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from uuid import uuid4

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

from app.core.config import get_settings
from app.core.database import close_db_pool, get_db_connection, init_db_pool
from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal
from app.schemas.quality_evaluation import EvaluationReviewCreateRequest
from app.services.quality_evaluation_service import (
    add_quality_evaluation_review,
    get_quality_evaluation_run_detail,
    list_quality_evaluation_runs,
    run_quality_evaluation,
)

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def disposable_pg_phase8() -> str:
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
        include_014=True,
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


def _mk_staff(role: str) -> StaffPrincipal:
    uid = uuid4()
    email = f"{role}.p8.{uid.hex[:6]}@careloop.local"
    full_name = f"Synthetic P8 {role.title()}"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO staff_profiles (user_id, email, full_name, role, is_active) VALUES (%s, %s, %s, %s, true)",
                (str(uid), email, full_name, role),
            )
        conn.commit()
    return StaffPrincipal(
        user_id=uid,
        email=email,
        full_name=full_name,
        role=role,
        clinic_id=None,
        allowed_queues=(),
        is_active=True,
        scope_mode="all_clinics" if role == "admin" else "single_clinic",
        permissions=frozenset(ROLE_PERMISSIONS[role]),
    )


def test_phase8_62_scenario_evaluation_and_20_acceptance_checks(disposable_pg_phase8: str) -> None:
    recp = _mk_staff("receptionist")
    sup = _mk_staff("supervisor")

    # 13. Unauthorized dashboard access rejected for receptionist (403)
    with pytest.raises(HTTPException) as exc_recp:
        list_quality_evaluation_runs(actor=recp)
    assert exc_recp.value.status_code == 403

    # Empty state before any evaluation run
    empty_runs = list_quality_evaluation_runs(actor=sup)
    assert empty_runs.total == 0

    # 1-12. Execute full 62-scenario deterministic evaluation + fair baseline comparison
    detail = run_quality_evaluation(execution_mode="deterministic_local")
    run = detail.run

    assert run.library_version == "eval-lib-v1.0.0"
    assert run.total_scenarios == 62
    assert run.failed_count == 0, [
        (r.scenario_id, r.actual_summary, r.failure_reason)
        for r in detail.results
        if r.status == "failed"
    ]
    assert run.blocked_count == 0
    # Skipped scenario (EVAL-L04 live paid API) MUST remain skipped, NEVER counted as passed!
    assert run.skipped_count == 1
    assert run.passed_count == 61
    assert run.safety_critical_failures == 0

    # Verify all 12 categories and 3 languages are present in breakdowns
    assert len(detail.category_breakdown) == 12
    assert {"en-IN", "hi-IN", "kn-IN"}.issubset(set(detail.language_breakdown.keys()))

    # Verify fair baseline comparison covers all 6 isolated reliability mechanisms
    assert len(run.baseline_comparison) == 6
    for comp in run.baseline_comparison:
        assert comp.careloop_status == "passed"
        assert comp.baseline_status == "failed"

    # Verify stored runs list reads from DB cleanly
    runs_list = list_quality_evaluation_runs(actor=sup)
    assert runs_list.total == 1
    assert runs_list.runs[0].run_id == run.run_id

    # 15 & 16. Append-only staff review workflow preserves immutable execution result
    first_result = detail.results[0]
    with pytest.raises(HTTPException) as exc_rev_recp:
        add_quality_evaluation_review(
            actor=recp,
            result_id=first_result.result_id,
            req=EvaluationReviewCreateRequest(review_status="acknowledged", review_notes="Unauthorized attempt"),
        )
    assert exc_rev_recp.value.status_code == 403

    review = add_quality_evaluation_review(
        actor=sup,
        result_id=first_result.result_id,
        req=EvaluationReviewCreateRequest(
            review_status="verified_fixed",
            review_notes="Verified deterministic phone parser evidence in isolated PostgreSQL run.",
        ),
    )
    assert review.review_status == "verified_fixed"

    refetched = get_quality_evaluation_run_detail(actor=sup, run_id=run.run_id)
    refetched_first = next(r for r in refetched.results if r.result_id == first_result.result_id)
    assert refetched_first.status == first_result.status
    assert refetched_first.actual_summary == first_result.actual_summary
    assert len(refetched_first.reviews) == 1

    # 14 & 20. Verify RLS enabled & anon/authenticated direct grants revoked on all 3 Phase 8 tables
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            for tbl in (
                "quality_evaluation_runs",
                "quality_evaluation_results",
                "quality_evaluation_reviews",
            ):
                cur.execute("SELECT relrowsecurity FROM pg_class WHERE relname = %s", (tbl,))
                assert cur.fetchone()["relrowsecurity"] is True
                cur.execute(
                    """
                    SELECT has_table_privilege('anon', %s, 'SELECT') AS anon_sel,
                           has_table_privilege('authenticated', %s, 'INSERT') AS auth_ins
                    """,
                    (f"public.{tbl}", f"public.{tbl}"),
                )
                priv = cur.fetchone()
                assert priv["anon_sel"] is False
                assert priv["auth_ins"] is False
