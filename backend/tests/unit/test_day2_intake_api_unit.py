"""HTTP-level unit tests (no live DB) for intake safety endpoint DB-outage fallback and limits."""

from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from app.api.v1 import intake as intake_api
from app.main import app
from app.schemas.safety import ClinicalClassification, TicketDeliveryState


def test_http_intake_emergency_guidance_during_db_outage_without_false_ticket_claim(monkeypatch) -> None:
    """Task 7 (#12): Emergency on POST /api/v1/intake/evaluate delivers 112 guidance during DB outage."""
    def _db_down(*_args, **_kwargs):
        raise PoolTimeout("Simulated Supabase connection pool outage")

    monkeypatch.setattr(intake_api, "validate_session_ownership", _db_down)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/intake/evaluate",
        json={"session_id": str(uuid4()), "message": "Help, severe chest pain and can't breathe", "input_channel": "voice"},
        headers={"X-Session-Token": "dummy-token-during-outage-123456"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] is None
    assert body["safety_classification"] == ClinicalClassification.POSSIBLE_EMERGENCY.value
    assert body["emergency_guidance"]["shown"] is True
    assert body["emergency_guidance"]["code"] == "112"
    assert "112" in body["assistant_message"]
    assert body["clinical_lock_status"]["persisted"] is False
    assert body["handoff_ticket"]["persisted"] is False
    assert body["handoff_ticket"]["delivery_state"] == TicketDeliveryState.TICKET_PERSISTENCE_FAILED.value
    assert body["handoff_ticket"]["staff_acknowledged"] is False
    assert body["ready_for_nlu"] is False


def test_http_intake_routine_request_fails_closed_during_db_outage(monkeypatch) -> None:
    """Routine administrative request during DB outage fails closed (503) instead of proceeding."""
    def _db_down(*_args, **_kwargs):
        raise PoolTimeout("Simulated Supabase outage")

    monkeypatch.setattr(intake_api, "validate_session_ownership", _db_down)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/intake/evaluate",
        json={"session_id": str(uuid4()), "message": "I want to book an appointment", "input_channel": "text"},
        headers={"X-Session-Token": "dummy-token-during-outage-123456"},
    )
    assert resp.status_code == 503


def test_http_intake_enforces_input_length_and_size_limits() -> None:
    """Enforce bounded input (max 1000 chars) and 16 KB body limit on intake endpoint."""
    client = TestClient(app)
    too_long_msg = "a" * 1001
    r1 = client.post(
        "/api/v1/intake/evaluate",
        json={"session_id": str(uuid4()), "message": too_long_msg, "input_channel": "text"},
        headers={"X-Session-Token": "dummy-token-1234567890"},
    )
    assert r1.status_code == 422

    oversized_body = '{"session_id":"' + str(uuid4()) + '","message":"hi","pad":"' + ("x" * 20000) + '"}'
    r2 = client.post(
        "/api/v1/intake/evaluate",
        content=oversized_body,
        headers={"Content-Type": "application/json", "X-Session-Token": "dummy-token-1234567890"},
    )
    assert r2.status_code == 413
