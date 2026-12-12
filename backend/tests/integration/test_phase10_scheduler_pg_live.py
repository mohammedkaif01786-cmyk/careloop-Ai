"""Phase 10 Isolated PostgreSQL 17.12 Integration Tests: Bounded Cloud Scheduler & Advisory-Lock Concurrency."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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

from app.api.v1.internal_worker import WORKER_SWEEP_ADVISORY_LOCK_ID
from app.core import database as db_mod
from app.core.config import get_settings
from app.main import app

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def isolated_pg_phase10():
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
        include_015=True,
        seed=True,
    )
    os.environ["DATABASE_URL"] = dsn
    os.environ["EMAIL_ENABLED"] = "false"
    get_settings.cache_clear()
    db_mod.close_db_pool()
    db_mod.init_db_pool()
    with db_mod.get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)
    try:
        yield dsn
    finally:
        db_mod.close_db_pool()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
        stop_disposable_cluster()


def test_phase10_authenticated_sweep_and_advisory_lock_concurrency(isolated_pg_phase10, monkeypatch):
    valid_secret = "careloop-phase10-pg-cron-secret-2026"
    monkeypatch.setenv("WORKER_CRON_SECRET", valid_secret)
    monkeypatch.setenv("EMAIL_ENABLED", "false")
    get_settings.cache_clear()

    client = TestClient(app)

    # 1. Normal authenticated bounded sweep succeeds and updates health visibility
    r_ok = client.post(
        "/api/v1/internal/worker/sweep",
        json={"batch_size": 10, "trigger_source": "pg_cron_test"},
        headers={"X-CareLoop-Cron-Secret": valid_secret},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["status"] == "ok"
    assert body["skipped_concurrent_run"] is False
    assert body["trigger_source"] == "pg_cron_test"

    r_health = client.get(
        "/api/v1/internal/worker/health",
        headers={"X-CareLoop-Cron-Secret": valid_secret},
    )
    assert r_health.status_code == 200
    h = r_health.json()
    assert h["total_sweeps_completed"] >= 1
    assert h["last_completed_at_utc"] is not None

    # 2. Concurrent execution protection: hold advisory lock on another DB connection
    with db_mod.get_db_connection() as holder_conn:
        with holder_conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (WORKER_SWEEP_ADVISORY_LOCK_ID,))
            assert cur.fetchone()["acquired"] is True
        try:
            r_conc = client.post(
                "/api/v1/internal/worker/sweep",
                json={"batch_size": 10, "trigger_source": "pg_cron_overlap"},
                headers={"X-CareLoop-Cron-Secret": valid_secret},
            )
            assert r_conc.status_code == 200
            cbody = r_conc.json()
            assert cbody["status"] == "skipped_concurrent_run"
            assert cbody["skipped_concurrent_run"] is True
        finally:
            with holder_conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (WORKER_SWEEP_ADVISORY_LOCK_ID,))
            holder_conn.commit()
