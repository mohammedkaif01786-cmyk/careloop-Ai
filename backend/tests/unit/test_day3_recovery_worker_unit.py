"""Unit tests for CareLoop AI Autonomous Recovery Worker logic, fencing, backoff, and PII redaction."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.services import recovery_worker
from app.services.recovery_worker import (
    ManagedRecoveryWorker,
    RecoveryWorkerConfig,
    RecoveryWorkerHooks,
    _has_valid_durable_authorization,
    _log_worker_event,
    compute_backoff_seconds,
    recover_single_operation,
)


def test_backoff_and_redacted_logging(caplog) -> None:
    """Verify bounded exponential backoff with jitter and strict PII redaction in worker logs."""
    assert compute_backoff_seconds(1, base_seconds=5.0, max_seconds=60.0, use_jitter=False) == 5.0
    assert compute_backoff_seconds(2, base_seconds=5.0, max_seconds=60.0, use_jitter=False) == 10.0
    assert compute_backoff_seconds(5, base_seconds=5.0, max_seconds=30.0, use_jitter=False) == 30.0
    jittered = compute_backoff_seconds(2, base_seconds=5.0, max_seconds=60.0, use_jitter=True)
    assert 10.0 <= jittered <= 12.5

    caplog.set_level(logging.INFO, logger="careloop.recovery_worker")
    _log_worker_event(
        "operation_claimed",
        worker_id="worker-unit",
        operation_id=uuid4(),
        lease_epoch=2,
        full_name="Arjun Secret Name",
        phone="9900007721",
        session_token="tok_secret_123",
    )
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "Arjun Secret Name" not in joined
    assert "9900007721" not in joined
    assert "tok_secret_123" not in joined
    assert "worker-unit" in joined


def test_durable_authorization_validation_checks() -> None:
    """Case B authorization checks reject missing intent, expired tokens, or incomplete payloads."""
    now = datetime.now(timezone.utc)
    base_payload = {
        "patient_id": str(uuid4()),
        "provider_id": str(uuid4()),
        "clinic_id": str(uuid4()),
        "schedule_slot_id": str(uuid4()),
        "specialty": "Cardiology",
        "slot_start_utc": now.isoformat(),
        "slot_end_utc": (now + timedelta(minutes=30)).isoformat(),
        "reason": "Follow up",
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
    }
    valid_row = {
        "recovery_eligible": True,
        "intent_persisted_at": now,
        "confirmation_token_hash": "hash_abc",
        "idempotency_key": "book:sess:key",
        "normalized_payload": base_payload,
    }
    assert _has_valid_durable_authorization(valid_row) == (True, "ok")

    assert _has_valid_durable_authorization({**valid_row, "recovery_eligible": False})[0] is False
    assert _has_valid_durable_authorization({**valid_row, "intent_persisted_at": None})[0] is False
    assert _has_valid_durable_authorization({**valid_row, "confirmation_token_hash": None})[0] is False
    assert _has_valid_durable_authorization(
        {**valid_row, "intent_persisted_at": now + timedelta(minutes=20)}
    ) == (False, "authorization_expired_before_confirm")


def test_recover_single_operation_case_a_retry_and_stale_fence(monkeypatch) -> None:
    """Verify Case A verification, retry scheduling, exhaustion escalation, and crash hooks without DB."""
    op_id = uuid4()
    sess_id = uuid4()
    action = {
        "id": uuid4(),
        "operation_id": op_id,
        "session_id": sess_id,
        "status": "unknown",
        "worker_claim_token": uuid4(),
        "lease_epoch": 1,
        "recovery_attempts": 1,
        "normalized_payload": {"patient_id": str(uuid4())},
    }
    cfg = RecoveryWorkerConfig(
        worker_id="worker-unit",
        max_attempts=2,
        base_backoff_seconds=2.0,
        max_backoff_seconds=10.0,
        use_jitter=False,
    )

    # 1. Case A committed appointment -> delegates to fenced verify and returns outcome
    monkeypatch.setattr(
        recovery_worker,
        "_read_committed_appointment",
        lambda _op, _np: {"id": uuid4(), "status": "confirmed"},
    )
    monkeypatch.setattr(recovery_worker, "mark_operation_verified_fenced", lambda **_kw: "stale_fenced")
    assert recover_single_operation(action, config=cfg) == "stale_fenced"

    # 2. Transient readback failure on attempt 1 (< max_attempts=2) -> schedules retry
    monkeypatch.setattr(recovery_worker, "_schedule_retry_fenced", lambda **_kw: "scheduled_retry")
    assert (
        recover_single_operation(
            action,
            config=cfg,
            hooks=RecoveryWorkerHooks(fail_during_readback=True),
        )
        == "scheduled_retry"
    )

    # 3. Exhausted attempts (attempt 2 >= max_attempts=2) -> triggers durable escalation
    monkeypatch.setattr(recovery_worker, "_escalate_operation_fenced", lambda **_kw: "escalated")
    assert (
        recover_single_operation(
            {**action, "recovery_attempts": 2},
            config=cfg,
            hooks=RecoveryWorkerHooks(fail_during_readback=True),
        )
        == "escalated"
    )

    # 3b. Escalation persistence outage reschedules instead of abandoning unresolved op
    scheduled_fallback = []
    monkeypatch.setattr(recovery_worker, "_escalate_operation_fenced", lambda **_kw: (_ for _ in ()).throw(RuntimeError("handoff db down")))
    monkeypatch.setattr(recovery_worker, "_schedule_retry_fenced", lambda **kw: scheduled_fallback.append(kw["failure_code"]) or "scheduled_retry")
    assert (
        recover_single_operation(
            {**action, "recovery_attempts": 2},
            config=cfg,
            hooks=RecoveryWorkerHooks(fail_during_readback=True),
        )
        == "error"
    )
    assert scheduled_fallback == ["escalation_persistence_failed"]

    # 4. Graceful worker start/stop shuts down cleanly
    monkeypatch.setattr(recovery_worker, "run_recovery_sweep", lambda **_kw: recovery_worker.WorkerSweepResult())
    mgr = ManagedRecoveryWorker(RecoveryWorkerConfig(worker_id="mgr-test", poll_seconds=0.05))
    mgr.start()
    mgr.stop(timeout_seconds=2.0)
    assert mgr._thread is None
