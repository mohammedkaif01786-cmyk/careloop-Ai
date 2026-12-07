"""Unit tests for POST /api/v1/conversation/turn validation, idempotency header, and DB outage fallback."""

from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from app.api.v1 import conversation as conv_api
from app.main import app
from app.schemas.safety import ClinicalClassification, TicketDeliveryState


def test_conversation_turn_requires_idempotency_key_and_enforces_limits() -> None:
    """Require Idempotency-Key >= 8 chars, <= 1000 char message, and <= 16 KB body."""
    client = TestClient(app)

    r_no_idem = client.post(
        "/api/v1/conversation/turn",
        json={"session_id": str(uuid4()), "message": "Hello", "input_channel": "text"},
        headers={"X-Session-Token": "dummy-token-1234567890"},
    )
    assert r_no_idem.status_code == 400
    assert r_no_idem.json()["detail"]["error"] == "missing_idempotency_key"

    r_long = client.post(
        "/api/v1/conversation/turn",
        json={"session_id": str(uuid4()), "message": "x" * 1001, "input_channel": "text"},
        headers={"X-Session-Token": "dummy-token-1234567890", "Idempotency-Key": "idem-12345678"},
    )
    assert r_long.status_code == 422

    oversized = '{"session_id":"' + str(uuid4()) + '","message":"hi","pad":"' + ("z" * 20000) + '"}'
    r_big = client.post(
        "/api/v1/conversation/turn",
        content=oversized,
        headers={
            "Content-Type": "application/json",
            "X-Session-Token": "dummy-token-1234567890",
            "Idempotency-Key": "idem-12345678",
        },
    )
    assert r_big.status_code == 413


def test_conversation_turn_db_outage_emergency_delivers_112_and_routine_fails_closed(monkeypatch) -> None:
    """DB outage returns immediate 112 emergency guidance without false ticket claim, and 503 for routine."""
    def _db_down(*_args, **_kwargs):
        raise PoolTimeout("Simulated outage")

    monkeypatch.setattr(conv_api, "validate_session_ownership", _db_down)
    client = TestClient(app)

    r_emg = client.post(
        "/api/v1/conversation/turn",
        json={"session_id": str(uuid4()), "message": "Severe chest pain and trouble breathing", "input_channel": "voice"},
        headers={"X-Session-Token": "dummy-token-1234567890", "Idempotency-Key": "idem-emg-1234"},
    )
    assert r_emg.status_code == 200
    b = r_emg.json()
    assert b["safety_status"]["classification"] == ClinicalClassification.POSSIBLE_EMERGENCY.value
    assert b["safety_status"]["emergency_guidance_code"] == "112"
    assert b["handoff_status"]["persisted"] is False
    assert b["handoff_status"]["delivery_state"] == TicketDeliveryState.TICKET_PERSISTENCE_FAILED.value

    r_adm = client.post(
        "/api/v1/conversation/turn",
        json={"session_id": str(uuid4()), "message": "Book appointment tomorrow", "input_channel": "text"},
        headers={"X-Session-Token": "dummy-token-1234567890", "Idempotency-Key": "idem-adm-1234"},
    )
    assert r_adm.status_code == 503
