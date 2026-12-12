"""Phase 10 Unit Tests: Cloud Scheduler Endpoint Fail-Closed Authentication & Query-Param Guard."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app


def test_phase10_worker_cron_auth_fail_closed_and_query_rejection(monkeypatch):
    client = TestClient(app)

    # 1. Fail-closed 503 when WORKER_CRON_SECRET is unset
    monkeypatch.setenv("WORKER_CRON_SECRET", "")
    get_settings.cache_clear()
    r_unconf = client.post("/api/v1/internal/worker/sweep", headers={"X-CareLoop-Cron-Secret": "anything"})
    assert r_unconf.status_code == 503

    # 2. Configure valid 32-char secret
    valid_secret = "careloop-phase10-synthetic-cron-secret-9999"
    monkeypatch.setenv("WORKER_CRON_SECRET", valid_secret)
    get_settings.cache_clear()

    # Missing header -> 401
    r_missing = client.post("/api/v1/internal/worker/sweep")
    assert r_missing.status_code == 401

    # Wrong secret -> 401
    r_wrong = client.post("/api/v1/internal/worker/sweep", headers={"X-CareLoop-Cron-Secret": "wrong-secret"})
    assert r_wrong.status_code == 401

    # Secret passed in URL query string -> 400 forbidden
    r_query = client.post(
        f"/api/v1/internal/worker/sweep?secret={valid_secret}",
        headers={"X-CareLoop-Cron-Secret": valid_secret},
    )
    assert r_query.status_code == 400
    assert r_query.json()["detail"]["error"] == "credentials_in_query_forbidden"

    # Health endpoint also protected -> 401 without header, 200 with valid header
    assert client.get("/api/v1/internal/worker/health").status_code == 401
    r_health = client.get("/api/v1/internal/worker/health", headers={"X-CareLoop-Cron-Secret": valid_secret})
    assert r_health.status_code == 200
    assert r_health.json()["configured"] is True

    monkeypatch.delenv("WORKER_CRON_SECRET", raising=False)
    get_settings.cache_clear()
