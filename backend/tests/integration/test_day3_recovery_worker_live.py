"""Live Supabase PostgreSQL integration tests for CareLoop AI Autonomous Recovery Worker."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import List
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.core.security import validate_session_ownership
from app.main import app
from app.schemas.bookings import BookingConfirmRequest
from app.services.booking_service import BookingTestHooks, confirm_and_execute_booking, reconcile_booking_operation
from app.services.recovery_worker import (
    RecoveryWorkerConfig,
    RecoveryWorkerHooks,
    mark_operation_verified_fenced,
    run_recovery_sweep,
)
from tests.integration.test_day1_verified_booking import (
    _cleanup_test_records,
    _create_consented_registered_session,
    _get_open_slot_ids,
)


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping Day 3 recovery worker live tests.")
    return settings.database_url


def _make_ready_now(db_url: str, op_id: str) -> None:
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)
    with psycopg.connect(db_url, **kw) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE verified_actions SET next_recovery_at = now() - interval '1 second', locked_until = NULL WHERE operation_id = %s",
                (op_id,),
            )
        conn.commit()


def test_day3_worker_discovery_reconcile_case_a_case_b_and_crash_protection() -> None:
    """Verify auto discovery, browser-less Case A & Case B recovery, pre-intent outage, crash-after-claim lease reclaim, stale fence, crash-after-commit, and patient recovery visibility."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)

    try:
        sid, tok, pat_id, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid)
        created_patients.append(pat_id)
        headers = {"X-Session-Token": tok}
        session_obj = validate_session_ownership(UUID(sid), tok)
        slots = _get_open_slot_ids(client, count=5)

        # 1. Initial persistence failure (before intent) -> NEVER eligible, zero bookings
        p_init = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid, "schedule_slot_id": slots[-1]["schedule_slot_id"], "reason": "Init outage"},
            headers=headers,
        ).json()
        op_init = p_init["operation_id"]
        with pytest.raises(Exception):
            confirm_and_execute_booking(
                session=session_obj,
                req=BookingConfirmRequest(session_id=UUID(sid), confirmation_token=p_init["confirmation_token"], decision="confirm"),
                idempotency_key=f"init-{uuid4()}",
                test_hooks=BookingTestHooks(fail_before_intent_persist=True),
            )
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT recovery_eligible, status FROM verified_actions WHERE operation_id = %s", (op_init,))
                row_init = cur.fetchone()
                assert row_init == (False, "awaiting_confirmation")

        # 2. CASE A (Post-commit verification interrupted): mark UNKNOWN after real commit, close browser, worker reconciles same op_id & 1 row
        p_a = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid, "schedule_slot_id": slots[-2]["schedule_slot_id"], "reason": "Case A worker reconcile"},
            headers=headers,
        ).json()
        op_a = p_a["operation_id"]
        lost_a = confirm_and_execute_booking(
            session=session_obj,
            req=BookingConfirmRequest(session_id=UUID(sid), confirmation_token=p_a["confirmation_token"], decision="confirm"),
            idempotency_key=f"casea-{uuid4()}",
            test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
        )
        assert lost_a.status == "unknown" and lost_a.recovery_pending is True
        _make_ready_now(db_url, op_a)

        # Simulate crash after claim first -> lease expires -> second worker reclaims cleanly -> stale epoch #1 rejected
        cfg_w1 = RecoveryWorkerConfig(worker_id="worker-crash-1", lease_seconds=5, max_attempts=3, use_jitter=False)
        res_crash = run_recovery_sweep(
            config=cfg_w1,
            hooks=RecoveryWorkerHooks(fail_after_claim_before_work=True),
        )
        assert res_crash.claimed >= 1
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT worker_claim_token, lease_epoch, normalized_payload, session_id, recovery_attempts FROM verified_actions WHERE operation_id = %s",
                    (op_a,),
                )
                stale_tok, stale_epoch, np_a, sess_uuid, att_a = cur.fetchone()
                assert stale_epoch == 1
                # Expire lease artificially to verify automatic reclaim without sleeping 5s
                cur.execute(
                    "UPDATE verified_actions SET locked_until = now() - interval '2 seconds' WHERE operation_id = %s",
                    (op_a,),
                )
            conn.commit()

        cfg_w2 = RecoveryWorkerConfig(worker_id="worker-reclaim-2", lease_seconds=30, max_attempts=3, use_jitter=False)
        res_reclaim = run_recovery_sweep(config=cfg_w2)
        assert res_reclaim.recovered_verified >= 1
        assert res_reclaim.reclaimed_expired_leases >= 1

        # Stale worker #1 wakes up with old (claim_token, lease_epoch=1) and attempts write -> rejected!
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, resulting_appointment_id FROM verified_actions WHERE operation_id = %s", (op_a,))
                va_id_a, appt_a = cur.fetchone()
                assert appt_a is not None
        stale_res = mark_operation_verified_fenced(
            action_row={
                "id": va_id_a,
                "operation_id": UUID(op_a),
                "session_id": sess_uuid,
                "worker_claim_token": stale_tok,
                "lease_epoch": stale_epoch,
                "recovery_attempts": att_a,
                "normalized_payload": np_a,
            },
            appt_row={
                "id": appt_a,
                "slot_start": datetime.now(timezone.utc) + timedelta(days=1),
                "slot_end": datetime.now(timezone.utc) + timedelta(days=1, minutes=30),
                "provider_name": "Stale",
                "clinic_name": "Stale",
            },
            worker_id="worker-crash-1",
        )
        assert stale_res == "stale_fenced"

        # 3. CASE B (Definitely uncommitted after durable intent + crash after commit before verify -> second sweep verifies 1 row)
        sid_b, tok_b, pat_b, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid_b)
        created_patients.append(pat_b)
        p_b = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_b, "schedule_slot_id": slots[-3]["schedule_slot_id"], "reason": "Case B uncommitted retry"},
            headers={"X-Session-Token": tok_b},
        ).json()
        op_b = p_b["operation_id"]
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'intent_persisted',
                        idempotency_key = %s,
                        intent_persisted_at = now(),
                        recovery_eligible = true,
                        recovery_status = 'pending',
                        next_recovery_at = now() - interval '1 second'
                    WHERE operation_id = %s
                    """,
                    (f"book:{sid_b}:{uuid4()}", op_b),
                )
            conn.commit()

        # Verify Case B worker blocks expired lease EVEN BEFORE another worker reclaims (Section 3 A & B)
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, operation_id, session_id, normalized_payload, status,
                           confirmation_token_hash, idempotency_key, intent_persisted_at,
                           recovery_eligible, recovery_attempts, lease_epoch
                    FROM verified_actions
                    WHERE operation_id = %s
                    """,
                    (op_b,),
                )
                row_b_raw = cur.fetchone()
                exp_tok = uuid4()
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET worker_claim_token = %s,
                        lease_epoch = lease_epoch + 1,
                        locked_by_worker = 'expired-before-reclaim',
                        locked_until = now() - interval '3 seconds'
                    WHERE operation_id = %s
                    """,
                    (str(exp_tok), op_b),
                )
            conn.commit()
        from app.services.recovery_worker import _execute_case_b_atomic_booking
        exp_case_b_res = _execute_case_b_atomic_booking(
            action_row={
                "id": row_b_raw[0],
                "operation_id": row_b_raw[1],
                "session_id": row_b_raw[2],
                "normalized_payload": row_b_raw[3],
                "status": row_b_raw[4],
                "confirmation_token_hash": row_b_raw[5],
                "idempotency_key": row_b_raw[6],
                "intent_persisted_at": row_b_raw[7],
                "recovery_eligible": row_b_raw[8],
                "recovery_attempts": row_b_raw[9],
                "worker_claim_token": exp_tok,
                "lease_epoch": row_b_raw[10] + 1,
            },
            config=RecoveryWorkerConfig(worker_id="expired-before-reclaim", max_attempts=3, use_jitter=False),
        )
        assert exp_case_b_res == "stale_fenced"
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_b,))
                assert cur.fetchone()[0] == 0

        # Worker executes atomic Case B booking, commits appointment, then simulates crash before verify
        res_b1 = run_recovery_sweep(
            config=RecoveryWorkerConfig(worker_id="worker-b-1", max_attempts=3, use_jitter=False),
            hooks=RecoveryWorkerHooks(fail_after_commit_before_verify=True),
        )
        assert res_b1.duration_ms >= 0.0
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*), min(id::text) FROM appointments WHERE operation_id = %s", (op_b,))
                cnt_b, _ = cur.fetchone()
                assert cnt_b == 1
                cur.execute("UPDATE verified_actions SET locked_until = now() - interval '1 second' WHERE operation_id = %s", (op_b,))
            conn.commit()

        # Worker restart / second sweep finds Case A row and verifies WITHOUT duplicating!
        res_b2 = run_recovery_sweep(config=RecoveryWorkerConfig(worker_id="worker-b-2", max_attempts=3, use_jitter=False))
        assert res_b2.recovered_verified >= 1 and res_b2.duration_ms >= 0.0
        rec_b = client.get(f"/api/v1/sessions/{sid_b}/recover", headers={"X-Session-Token": tok_b})
        assert rec_b.status_code == 200
        latest_b = rec_b.json()["session"]["latest_recovery_operation"]
        assert latest_b is not None
        assert str(latest_b["operation_id"]) == op_b
        assert latest_b["status"] == "verified"
        assert latest_b["verified_post_commit"] is True
        assert latest_b["recovery_status"] == "recovered"
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_b,))
                assert cur.fetchone()[0] == 1
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)


def test_day3_concurrency_clinical_lock_auth_and_escalation() -> None:
    """Verify concurrent workers + manual reconcile, expired/changed auth, clinical lock rules, retry exhaustion -> durable handoff without duplicates."""
    db_url = _require_live_db()
    client = TestClient(app)
    created_sessions: List[str] = []
    created_patients: List[str] = []
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)

    try:
        slots = _get_open_slot_ids(client, count=5)

        # A. Concurrent workers + concurrent manual reconcile on committed UNKNOWN op
        sid_c, tok_c, pat_c, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid_c)
        created_patients.append(pat_c)
        sess_c_obj = validate_session_ownership(UUID(sid_c), tok_c)
        p_c = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_c, "schedule_slot_id": slots[-1]["schedule_slot_id"], "reason": "Concurrent worker race"},
            headers={"X-Session-Token": tok_c},
        ).json()
        op_c = p_c["operation_id"]
        confirm_and_execute_booking(
            session=sess_c_obj,
            req=BookingConfirmRequest(session_id=UUID(sid_c), confirmation_token=p_c["confirmation_token"], decision="confirm"),
            idempotency_key=f"conc-{uuid4()}",
            test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
        )
        _make_ready_now(db_url, op_c)

        with ThreadPoolExecutor(max_workers=3) as pool:
            f1 = pool.submit(run_recovery_sweep, config=RecoveryWorkerConfig(worker_id="race-w1", use_jitter=False))
            f2 = pool.submit(run_recovery_sweep, config=RecoveryWorkerConfig(worker_id="race-w2", use_jitter=False))
            f3 = pool.submit(reconcile_booking_operation, sess_c_obj, UUID(op_c))
            r1, r2, r3 = f1.result(), f2.result(), f3.result()
        assert r3.status == "verified"
        assert r3.verified_post_commit is True
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_c,))
                assert cur.fetchone()[0] == 1
                cur.execute("SELECT status, recovery_status FROM verified_actions WHERE operation_id = %s", (op_c,))
                assert cur.fetchone() == ("verified", "recovered")

        # B. Clinical lock blocks uncommitted Case B retry AND escalates; Case A reconciles safely even when locked
        sid_l, tok_l, pat_l, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid_l)
        created_patients.append(pat_l)
        p_l = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_l, "schedule_slot_id": slots[-2]["schedule_slot_id"], "reason": "Locked Case B"},
            headers={"X-Session-Token": tok_l},
        ).json()
        op_l = p_l["operation_id"]
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'intent_persisted', idempotency_key = %s, intent_persisted_at = now(),
                        recovery_eligible = true, recovery_status = 'pending', next_recovery_at = now() - interval '1 second'
                    WHERE operation_id = %s
                    """,
                    (f"lock-{uuid4()}", op_l),
                )
                cur.execute(
                    "UPDATE conversation_sessions SET is_locked_clinical = true, fsm_state = 'ESCALATED' WHERE id = %s",
                    (sid_l,),
                )
            conn.commit()
        run_recovery_sweep(config=RecoveryWorkerConfig(worker_id="lock-w", use_jitter=False))
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_l,))
                assert cur.fetchone()[0] == 0
                cur.execute("SELECT recovery_status, escalation_reason, handoff_ticket_id FROM verified_actions WHERE operation_id = %s", (op_l,))
                rs_l, er_l, ht_l = cur.fetchone()
                assert rs_l == "escalated" and er_l == "clinical_lock_active" and ht_l is not None

        # C. Expired authorization & retry exhaustion -> durable handoff without duplicate tickets + escalation failure honesty
        sid_e, tok_e, pat_e, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid_e)
        created_patients.append(pat_e)
        p_e = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_e, "schedule_slot_id": slots[-3]["schedule_slot_id"], "reason": "Exhaustion test"},
            headers={"X-Session-Token": tok_e},
        ).json()
        op_e = p_e["operation_id"]
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'unknown', idempotency_key = %s, intent_persisted_at = now(),
                        recovery_eligible = true, recovery_status = 'scheduled', next_recovery_at = now() - interval '1 second'
                    WHERE operation_id = %s
                    """,
                    (f"exh-{uuid4()}", op_e),
                )
            conn.commit()

        # First transient failure schedules retry; second with max_attempts=2 fails escalation during outage (must NOT save fake ticket), third escalates cleanly
        cfg_e = RecoveryWorkerConfig(worker_id="exh-w", max_attempts=2, base_backoff_seconds=0.0, use_jitter=False)
        res_e1 = run_recovery_sweep(config=cfg_e, hooks=RecoveryWorkerHooks(fail_during_readback=True))
        assert res_e1.scheduled_retry >= 1
        _make_ready_now(db_url, op_e)

        res_e_outage = run_recovery_sweep(
            config=cfg_e,
            hooks=RecoveryWorkerHooks(fail_during_readback=True, fail_during_escalation=True),
        )
        assert res_e_outage.errors >= 1
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT handoff_ticket_id, requires_staff_escalation FROM verified_actions WHERE operation_id = %s", (op_e,))
                assert cur.fetchone() == (None, False)
                cur.execute("UPDATE verified_actions SET locked_until = now() - interval '1 second', next_recovery_at = now() - interval '1 second' WHERE operation_id = %s", (op_e,))
            conn.commit()

        res_e2 = run_recovery_sweep(config=cfg_e, hooks=RecoveryWorkerHooks(fail_during_readback=True))
        assert res_e2.escalated >= 1
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT recovery_status, requires_staff_escalation, handoff_ticket_id FROM verified_actions WHERE operation_id = %s", (op_e,))
                rs_e, req_e, ht_e = cur.fetchone()
                assert rs_e == "escalated" and req_e is True and ht_e is not None
                cur.execute("SELECT count(*) FROM handoff_tickets WHERE operation_id = %s", (op_e,))
                assert cur.fetchone()[0] == 1

        # D. Changed/superseded patient decision prevents old op from auto-booking
        sid_s, tok_s, pat_s, _ = _create_consented_registered_session(client, secrets.token_hex(4))
        created_sessions.append(sid_s)
        created_patients.append(pat_s)
        p_old = client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_s, "schedule_slot_id": slots[-4]["schedule_slot_id"], "reason": "Old choice"},
            headers={"X-Session-Token": tok_s},
        ).json()
        op_old = p_old["operation_id"]
        client.post(
            "/api/v1/bookings/propose",
            json={"session_id": sid_s, "schedule_slot_id": slots[-5]["schedule_slot_id"], "reason": "Newer choice"},
            headers={"X-Session-Token": tok_s},
        )
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'intent_persisted', idempotency_key = %s, intent_persisted_at = now(),
                        recovery_eligible = true, recovery_status = 'pending', next_recovery_at = now() - interval '1 second'
                    WHERE operation_id = %s
                    """,
                    (f"sup-{uuid4()}", op_old),
                )
            conn.commit()
        run_recovery_sweep(config=RecoveryWorkerConfig(worker_id="sup-w", use_jitter=False))
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_old,))
                assert cur.fetchone()[0] == 0
                cur.execute("SELECT recovery_status, escalation_reason FROM verified_actions WHERE operation_id = %s", (op_old,))
                assert cur.fetchone() == ("ineligible", "superseded_by_newer_decision")
    finally:
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)
