"""Autonomous PostgreSQL recovery worker with atomic leases, fencing, and reconciliation."""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import psycopg
from fastapi import HTTPException

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.schemas.bookings import BookingOperationResponse
from app.schemas.safety import DestinationQueue
from app.services.availability_service import format_ist_range, is_within_clinic_hours
from app.services.clinical_safety import is_session_clinically_locked
from app.services.handoff_service import create_or_reuse_handoff_in_tx
from app.services.recovery_ledger import append_ledger_event, record_audit_event
from app.services.sla_service import evaluate_sla_overdue_sweep
from app.services.verified_actions import ActionStatus

logger = logging.getLogger("careloop.recovery_worker")

_ALLOWED_LOG_FIELDS = {
    "worker_id",
    "operation_id",
    "session_id",
    "lease_epoch",
    "recovery_attempts",
    "recovery_status",
    "action_status",
    "outcome",
    "failure_code",
    "delay_seconds",
    "duration_ms",
    "handoff_ticket_id",
    "reclaimed_expired_lease",
}


class SimulatedRecoveryFaultError(RuntimeError):
    """Test-only exception for simulating worker crashes and transient DB faults."""


@dataclass
class RecoveryWorkerHooks:
    """Internal test-only fault hooks for autonomous worker tests (never exposed via HTTP)."""

    fail_after_claim_before_work: bool = False
    fail_during_readback: bool = False
    fail_before_commit_booking: bool = False
    fail_after_commit_before_verify: bool = False
    fail_during_escalation: bool = False


@dataclass(frozen=True)
class RecoveryWorkerConfig:
    """Typed worker configuration sourced cleanly from Settings."""

    worker_id: str
    poll_seconds: float = 5.0
    lease_seconds: int = 30
    max_attempts: int = 3
    base_backoff_seconds: float = 5.0
    max_backoff_seconds: float = 60.0
    batch_size: int = 10
    use_jitter: bool = True

    @classmethod
    def from_settings(cls, worker_id: Optional[str] = None) -> "RecoveryWorkerConfig":
        s = get_settings()
        return cls(
            worker_id=worker_id or f"worker-{uuid4().hex[:8]}",
            poll_seconds=s.recovery_worker_poll_seconds,
            lease_seconds=s.recovery_worker_lease_seconds,
            max_attempts=s.recovery_worker_max_attempts,
            base_backoff_seconds=s.recovery_worker_base_backoff_seconds,
            max_backoff_seconds=s.recovery_worker_max_backoff_seconds,
            batch_size=s.recovery_worker_batch_size,
            use_jitter=True,
        )


@dataclass
class WorkerSweepResult:
    """Structured telemetry summary for one worker poll cycle."""

    claimed: int = 0
    recovered_verified: int = 0
    executed_and_verified: int = 0
    scheduled_retry: int = 0
    escalated: int = 0
    stale_fenced: int = 0
    reclaimed_expired_leases: int = 0
    errors: int = 0
    duration_ms: float = 0.0
    outcomes: Optional[List[Dict[str, Any]]] = None


def _log_worker_event(event: str, **fields: Any) -> None:
    """Emit structured, strictly PII/credential-redacted worker logs."""
    safe_payload = {
        k: (str(v) if isinstance(v, UUID) else v)
        for k, v in fields.items()
        if k in _ALLOWED_LOG_FIELDS and v is not None
    }
    safe_payload["event"] = event
    logger.info("recovery_worker_event %s", json.dumps(safe_payload, sort_keys=True))


def compute_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float = 5.0,
    max_seconds: float = 60.0,
    use_jitter: bool = True,
) -> float:
    """Compute bounded exponential backoff (base * 2^(attempt-1)) with optional jitter."""
    if base_seconds <= 0:
        return 0.0
    raw = min(max_seconds, base_seconds * (2 ** max(0, attempt - 1)))
    if not use_jitter:
        return round(raw, 2)
    jitter = random.uniform(0.0, 0.25 * raw)
    return round(min(max_seconds, raw + jitter), 2)


def _read_committed_appointment(operation_id: UUID, normalized_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Independent DB read-back verifying whether operation_id already committed a matching appointment."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.id, a.operation_id, a.patient_id, a.provider_id, a.clinic_id,
                       a.schedule_slot_id, a.slot_start, a.slot_end, a.status,
                       p.full_name AS provider_name, c.name AS clinic_name
                FROM appointments a
                JOIN providers p ON p.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                WHERE a.operation_id = %s
                """,
                (str(operation_id),),
            )
            appt = cur.fetchone()

    if appt is None:
        return None
    matches = (
        str(appt["patient_id"]) == str(normalized_payload.get("patient_id"))
        and str(appt["provider_id"]) == str(normalized_payload.get("provider_id"))
        and str(appt["clinic_id"]) == str(normalized_payload.get("clinic_id"))
        and str(appt["schedule_slot_id"]) == str(normalized_payload.get("schedule_slot_id"))
        and appt["status"] == "confirmed"
    )
    return dict(appt) if matches else None


def _build_recovered_response(
    *,
    operation_id: UUID,
    appt_row: Dict[str, Any],
    normalized_payload: Dict[str, Any],
    attempts: int,
) -> BookingOperationResponse:
    slot_start_utc = appt_row["slot_start"].astimezone(timezone.utc)
    slot_end_utc = appt_row["slot_end"].astimezone(timezone.utc)
    slot_start_ist, _, label_ist = format_ist_range(slot_start_utc, slot_end_utc)
    provider_name = appt_row.get("provider_name") or normalized_payload.get("provider_name")
    clinic_name = appt_row.get("clinic_name") or normalized_payload.get("clinic_name")
    return BookingOperationResponse(
        operation_id=operation_id,
        status=ActionStatus.VERIFIED.value,
        verified_post_commit=True,
        appointment_id=appt_row["id"],
        schedule_slot_id=appt_row.get("schedule_slot_id") or normalized_payload.get("schedule_slot_id"),
        slot_start_utc=slot_start_utc,
        slot_start_ist=slot_start_ist,
        provider_name=provider_name,
        clinic_name=clinic_name,
        recovery_pending=False,
        recovery_status="recovered",
        recovery_attempts=attempts,
        requires_staff_escalation=False,
        message=(
            f"Appointment reconciled and verified (Reference {appt_row['id']}): "
            f"{provider_name} at {clinic_name} on {label_ist}."
        ),
    )


def claim_eligible_operations(config: RecoveryWorkerConfig) -> List[Dict[str, Any]]:
    """Atomically claim eligible operations using FOR UPDATE SKIP LOCKED and lease fencing tokens."""
    claims: List[Dict[str, Any]] = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, operation_id, session_id, action_type, normalized_payload,
                       status, confirmation_token_hash, idempotency_key, resulting_appointment_id,
                       intent_persisted_at, recovery_attempts, next_recovery_at, locked_by_worker,
                       locked_until, recovery_eligible, recovery_status, lease_epoch, created_at,
                       patient_context_id, target_patient_id, followup_id
                FROM verified_actions
                WHERE action_type = 'book_appointment'
                  AND (
                      (status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown')
                       AND recovery_eligible = true
                       AND recovery_status NOT IN ('recovered', 'escalated', 'ineligible', 'terminal_failed'))
                      OR (status IN ('committed_unverified', 'unknown')
                          AND recovery_status = 'none')
                  )
                  AND (next_recovery_at IS NULL OR next_recovery_at <= now())
                  AND (locked_until IS NULL OR locked_until <= now())
                ORDER BY next_recovery_at NULLS FIRST, created_at ASC
                LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (config.batch_size,),
            )
            rows = cur.fetchall()

            for row in rows:
                reclaimed = row.get("locked_until") is not None
                claim_token = uuid4()
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET worker_claim_token = %s,
                        lease_epoch = lease_epoch + 1,
                        locked_by_worker = %s,
                        locked_until = now() + (%s * interval '1 second'),
                        recovery_status = 'in_progress',
                        recovery_attempts = recovery_attempts + 1,
                        last_recovery_attempt_at = now()
                    WHERE id = %s
                    RETURNING id, operation_id, session_id, action_type, normalized_payload,
                              status, confirmation_token_hash, idempotency_key, resulting_appointment_id,
                              intent_persisted_at, recovery_attempts, next_recovery_at, locked_by_worker,
                              locked_until, recovery_eligible, recovery_status, worker_claim_token,
                              lease_epoch, created_at
                    """,
                    (str(claim_token), config.worker_id, config.lease_seconds, str(row["id"])),
                )
                claimed = dict(cur.fetchone())
                claimed["_reclaimed_expired_lease"] = reclaimed
                claims.append(claimed)

                record_audit_event(
                    conn,
                    actor_type="recovery_worker",
                    actor_id=config.worker_id,
                    entity_type="verified_action",
                    entity_id=str(claimed["operation_id"]),
                    action="recovery_operation_claimed",
                    metadata={
                        "lease_epoch": claimed["lease_epoch"],
                        "recovery_attempts": claimed["recovery_attempts"],
                        "reclaimed_expired_lease": reclaimed,
                    },
                )
                _log_worker_event(
                    "operation_claimed",
                    worker_id=config.worker_id,
                    operation_id=claimed["operation_id"],
                    session_id=claimed["session_id"],
                    lease_epoch=claimed["lease_epoch"],
                    recovery_attempts=claimed["recovery_attempts"],
                    reclaimed_expired_lease=reclaimed,
                )
        conn.commit()
    return claims


def mark_operation_verified_fenced(
    *,
    action_row: Dict[str, Any],
    appt_row: Dict[str, Any],
    worker_id: str,
    ledger_event_type: str = "booking_reconciled_verified",
) -> str:
    """Case A finalization: mark VERIFIED + recovered only when worker fence matches and status != verified."""
    operation_id = action_row["operation_id"]
    session_id = action_row["session_id"]
    claim_token = action_row["worker_claim_token"]
    lease_epoch = action_row["lease_epoch"]
    attempts = action_row["recovery_attempts"]
    np = action_row.get("normalized_payload") or {}
    resp_obj = _build_recovered_response(
        operation_id=operation_id,
        appt_row=appt_row,
        normalized_payload=np,
        attempts=attempts,
    )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verified_actions
                SET status = %s,
                    resulting_appointment_id = %s,
                    post_commit_verified_at = coalesce(post_commit_verified_at, now()),
                    executed_at = coalesce(executed_at, now()),
                    recovery_eligible = false,
                    recovery_status = 'recovered',
                    recovery_completed_at = now(),
                    terminal_recovery_state = 'recovered_verified',
                    requires_staff_escalation = false,
                    escalation_reason = NULL,
                    last_failure_code = NULL,
                    last_error = NULL,
                    locked_by_worker = NULL,
                    locked_until = NULL,
                    worker_claim_token = NULL
                WHERE id = %s
                  AND worker_claim_token = %s
                  AND lease_epoch = %s
                  AND locked_until IS NOT NULL
                  AND locked_until >= now()
                  AND status <> 'verified'
                RETURNING id
                """,
                (
                    ActionStatus.VERIFIED.value,
                    str(appt_row["id"]),
                    str(action_row["id"]),
                    str(claim_token),
                    lease_epoch,
                ),
            )
            if cur.fetchone() is None:
                conn.rollback()
                return "stale_fenced"

            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = CASE
                        WHEN is_locked_clinical OR fsm_state = 'ESCALATED' THEN 'ESCALATED'
                        WHEN patient_id IS NOT DISTINCT FROM %s THEN 'BOOKED'
                        ELSE fsm_state
                    END,
                    pending_action = CASE
                        WHEN patient_id IS NOT DISTINCT FROM %s THEN NULL
                        ELSE pending_action
                    END,
                    updated_at = now()
                WHERE id = %s
                """,
                (str(appt_row["patient_id"]), str(appt_row["patient_id"]), str(session_id)),
            )
            from app.services.booking_service import _finalize_followup_link_and_suppress_reminders_in_tx

            _finalize_followup_link_and_suppress_reminders_in_tx(
                cur,
                followup_id=action_row.get("followup_id") or np.get("followup_id"),
                appointment_id=appt_row["id"],
                operation_id=operation_id,
            )
            if action_row.get("idempotency_key"):
                cur.execute(
                    """
                    UPDATE idempotency_keys
                    SET response_status = 200,
                        response_body = %s::jsonb
                    WHERE key = %s
                    """,
                    (json.dumps(resp_obj.model_dump(mode="json")), action_row["idempotency_key"]),
                )

        append_ledger_event(
            conn,
            session_id=session_id,
            event_type=ledger_event_type,
            input_channel="system",
            redacted_summary=f"Autonomous recovery verified appointment {appt_row['id']} for operation {operation_id}.",
        )
        record_audit_event(
            conn,
            actor_type="recovery_worker",
            actor_id=worker_id,
            entity_type="appointment",
            entity_id=str(appt_row["id"]),
            action="worker_reconciled_verified",
            metadata={"operation_id": str(operation_id), "lease_epoch": lease_epoch, "attempts": attempts},
        )
        conn.commit()
    return "recovered_verified"


def _schedule_retry_fenced(
    *,
    action_row: Dict[str, Any],
    worker_id: str,
    delay_seconds: float,
    failure_code: str,
    error_message: str,
) -> str:
    """Schedule bounded next_recovery_at using fence check so stale workers cannot overwrite newer states."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE verified_actions
                SET recovery_status = 'scheduled',
                    next_recovery_at = now() + (%s * interval '1 second'),
                    last_failure_code = %s,
                    last_error = %s,
                    locked_by_worker = NULL,
                    locked_until = NULL,
                    worker_claim_token = NULL
                WHERE id = %s
                  AND worker_claim_token = %s
                  AND lease_epoch = %s
                  AND locked_until IS NOT NULL
                  AND locked_until >= now()
                  AND status <> 'verified'
                RETURNING id
                """,
                (
                    delay_seconds,
                    failure_code,
                    error_message[:300],
                    str(action_row["id"]),
                    str(action_row["worker_claim_token"]),
                    action_row["lease_epoch"],
                ),
            )
            if cur.fetchone() is None:
                conn.rollback()
                return "stale_fenced"
        record_audit_event(
            conn,
            actor_type="recovery_worker",
            actor_id=worker_id,
            entity_type="verified_action",
            entity_id=str(action_row["operation_id"]),
            action="recovery_retry_scheduled",
            metadata={"delay_seconds": delay_seconds, "failure_code": failure_code, "attempt": action_row["recovery_attempts"]},
        )
        conn.commit()
    return "scheduled_retry"


def _escalate_operation_fenced(
    *,
    action_row: Dict[str, Any],
    worker_id: str,
    escalation_reason: str,
    failure_code: str,
    target_action_status: Optional[str] = None,
    target_recovery_status: str = "escalated",
    handoff_reason_code: str = "recovery_unresolved",
    hooks: Optional[RecoveryWorkerHooks] = None,
) -> str:
    """Persist durable handoff escalation + terminal recovery metadata under lease fence."""
    if hooks and hooks.fail_during_escalation:
        raise SimulatedRecoveryFaultError("Simulated database outage during worker escalation.")

    operation_id = action_row["operation_id"]
    session_id = action_row["session_id"]
    attempts = action_row["recovery_attempts"]

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, patient_id, fsm_state, is_locked_clinical
                FROM conversation_sessions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(session_id),),
            )
            sess = cur.fetchone()
            if sess is None:
                conn.rollback()
                return "stale_fenced"

            cur.execute(
                """
                SELECT id, status, worker_claim_token, lease_epoch, locked_until, now() AS db_now
                FROM verified_actions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(action_row["id"]),),
            )
            locked_va = cur.fetchone()
            if (
                locked_va is None
                or locked_va["status"] == ActionStatus.VERIFIED.value
                or str(locked_va["worker_claim_token"]) != str(action_row["worker_claim_token"])
                or locked_va["lease_epoch"] != action_row["lease_epoch"]
                or locked_va["locked_until"] is None
                or locked_va["locked_until"] < locked_va["db_now"]
            ):
                conn.rollback()
                return "stale_fenced"

            ticket_res = create_or_reuse_handoff_in_tx(
                conn,
                session_id=session_id,
                patient_id=sess["patient_id"],
                escalation_id=None,
                reason_code=handoff_reason_code,
                priority="stat" if is_session_clinically_locked(sess) else "urgent",
                destination_queue=(
                    DestinationQueue.EMERGENCY_ASSISTANCE
                    if is_session_clinically_locked(sess)
                    else DestinationQueue.RECEPTION
                ),
                summary=f"Autonomous recovery halted for operation {operation_id}: {escalation_reason}.",
                redacted_context={
                    "operation_id": str(operation_id),
                    "escalation_reason": escalation_reason,
                    "failure_code": failure_code,
                    "recovery_attempts": attempts,
                },
                operation_id=operation_id,
            )

            next_status = target_action_status or locked_va["status"]
            cur.execute(
                """
                UPDATE verified_actions
                SET status = %s,
                    recovery_eligible = false,
                    recovery_status = %s,
                    requires_staff_escalation = true,
                    escalation_reason = %s,
                    handoff_ticket_id = %s,
                    terminal_recovery_state = %s,
                    recovery_completed_at = now(),
                    last_failure_code = %s,
                    last_error = %s,
                    locked_by_worker = NULL,
                    locked_until = NULL,
                    worker_claim_token = NULL
                WHERE id = %s
                """,
                (
                    next_status,
                    target_recovery_status,
                    escalation_reason,
                    str(ticket_res.ticket_id) if ticket_res.ticket_id else None,
                    f"{target_recovery_status}:{escalation_reason}",
                    failure_code,
                    escalation_reason,
                    str(action_row["id"]),
                ),
            )

            np = action_row.get("normalized_payload") or {}
            target_pid = action_row.get("target_patient_id") or np.get("patient_id")
            if (
                not is_session_clinically_locked(sess)
                and sess["fsm_state"] not in {"ESCALATED", "BOOKED"}
                and (not target_pid or str(sess.get("patient_id")) == str(target_pid))
            ):
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'HANDOFF', pending_action = NULL, updated_at = now()
                    WHERE id = %s
                    """,
                    (str(session_id),),
                )

            if action_row.get("idempotency_key"):
                esc_resp = BookingOperationResponse(
                    operation_id=operation_id,
                    status=next_status,  # type: ignore[arg-type]
                    verified_post_commit=False,
                    recovery_pending=False,
                    recovery_status=target_recovery_status,
                    recovery_attempts=attempts,
                    requires_staff_escalation=True,
                    handoff_ticket_id=ticket_res.ticket_id,
                    escalation_reason=escalation_reason,
                    message=(
                        f"Autonomous recovery stopped ({escalation_reason}). "
                        f"Handoff ticket {ticket_res.ticket_id} requires staff review."
                    ),
                )
                cur.execute(
                    """
                    UPDATE idempotency_keys
                    SET response_status = 200,
                        response_body = %s::jsonb
                    WHERE key = %s
                    """,
                    (json.dumps(esc_resp.model_dump(mode="json")), action_row["idempotency_key"]),
                )

        append_ledger_event(
            conn,
            session_id=session_id,
            event_type="booking_recovery_escalated",
            input_channel="system",
            error_code=failure_code,
            redacted_summary=(
                f"Operation {operation_id} escalated to handoff ticket {ticket_res.ticket_id} ({escalation_reason})."
            ),
        )
        record_audit_event(
            conn,
            actor_type="recovery_worker",
            actor_id=worker_id,
            entity_type="verified_action",
            entity_id=str(operation_id),
            action="worker_recovery_escalated",
            metadata={
                "escalation_reason": escalation_reason,
                "failure_code": failure_code,
                "handoff_ticket_id": str(ticket_res.ticket_id) if ticket_res.ticket_id else None,
            },
        )
        conn.commit()
    _log_worker_event(
        "operation_escalated",
        worker_id=worker_id,
        operation_id=operation_id,
        session_id=session_id,
        lease_epoch=action_row["lease_epoch"],
        recovery_attempts=attempts,
        recovery_status=target_recovery_status,
        failure_code=failure_code,
        handoff_ticket_id=ticket_res.ticket_id,
    )
    return "escalated"


def _has_valid_durable_authorization(action_row: Dict[str, Any]) -> tuple[bool, str]:
    """Check Case B preconditions for definitely-uncommitted retry without minting tokens."""
    if not action_row.get("recovery_eligible"):
        return False, "operation_not_recovery_eligible"
    if action_row.get("intent_persisted_at") is None:
        return False, "missing_persisted_intent"
    if not action_row.get("confirmation_token_hash"):
        return False, "missing_confirmation_token_hash"
    if not action_row.get("idempotency_key"):
        return False, "missing_idempotency_key"
    np = action_row.get("normalized_payload") or {}
    required = ("patient_id", "provider_id", "clinic_id", "schedule_slot_id", "specialty", "slot_start_utc", "slot_end_utc", "reason", "expires_at")
    if any(not np.get(k) for k in required):
        return False, "incomplete_normalized_payload"
    try:
        token_exp = datetime.fromisoformat(str(np["expires_at"]))
        if token_exp.tzinfo is None:
            token_exp = token_exp.replace(tzinfo=timezone.utc)
        intent_ts = action_row["intent_persisted_at"]
        if intent_ts.tzinfo is None:
            intent_ts = intent_ts.replace(tzinfo=timezone.utc)
        if intent_ts > token_exp:
            return False, "authorization_expired_before_confirm"
    except Exception:
        return False, "invalid_authorization_expiry"
    return True, "ok"


def _execute_case_b_atomic_booking(
    *,
    action_row: Dict[str, Any],
    config: RecoveryWorkerConfig,
    hooks: Optional[RecoveryWorkerHooks] = None,
) -> str:
    """Case B: Re-verify session, consent, clinical lock, slot eligibility, and commit once using same operation_id."""
    operation_id = action_row["operation_id"]
    session_id = action_row["session_id"]
    np = action_row["normalized_payload"]
    claim_token = action_row["worker_claim_token"]
    lease_epoch = action_row["lease_epoch"]

    auth_ok, auth_err = _has_valid_durable_authorization(action_row)
    if not auth_ok:
        return _escalate_operation_fenced(
            action_row=action_row,
            worker_id=config.worker_id,
            escalation_reason=auth_err,
            failure_code=auth_err,
            target_action_status=ActionStatus.FAILED.value,
            hooks=hooks,
        )

    committed = False
    try:
        with get_db_connection() as tx_conn:
            with tx_conn.cursor() as cur:
                # Deterministic lock ordering: session -> verified_action -> provider_schedule
                cur.execute(
                    """
                    SELECT id, patient_id, consent_status, is_locked_clinical, fsm_state
                    FROM conversation_sessions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(session_id),),
                )
                sess_row = cur.fetchone()
                if sess_row is None:
                    tx_conn.rollback()
                    return "stale_fenced"
                if is_session_clinically_locked(sess_row):
                    tx_conn.rollback()
                    return _escalate_operation_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        escalation_reason="clinical_lock_active",
                        failure_code="clinical_lock_active",
                        target_action_status=ActionStatus.FAILED.value,
                        hooks=hooks,
                    )
                if sess_row["consent_status"] != "granted":
                    tx_conn.rollback()
                    return _escalate_operation_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        escalation_reason="consent_or_patient_mismatch",
                        failure_code="consent_or_patient_mismatch",
                        target_action_status=ActionStatus.FAILED.value,
                        hooks=hooks,
                    )
                patient_authorized = str(sess_row.get("patient_id")) == str(np["patient_id"])
                if not patient_authorized:
                    # Allow authorized multi-patient context inside same session ONLY if not revoked/declined
                    cur.execute(
                        """
                        SELECT authorization_status
                        FROM session_patient_contexts
                        WHERE session_id = %s AND patient_id = %s
                          AND authorization_status IN (
                              'authorized_self', 'authorized_representative',
                              'authorized_guardian', 'authorized_returning'
                          )
                        ORDER BY updated_at DESC
                        LIMIT 1
                        """,
                        (str(session_id), str(np["patient_id"])),
                    )
                    patient_authorized = cur.fetchone() is not None
                if action_row.get("patient_context_id"):
                    cur.execute(
                        "SELECT authorization_status FROM session_patient_contexts WHERE id = %s",
                        (str(action_row["patient_context_id"]),),
                    )
                    op_ctx = cur.fetchone()
                    if op_ctx and op_ctx["authorization_status"] in {"revoked", "declined"}:
                        patient_authorized = False
                if not patient_authorized:
                    tx_conn.rollback()
                    return _escalate_operation_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        escalation_reason="consent_or_patient_mismatch",
                        failure_code="consent_or_patient_mismatch",
                        target_action_status=ActionStatus.FAILED.value,
                        hooks=hooks,
                    )

                # Fence check on verified_actions (claim token, epoch, and active unexpired lease)
                cur.execute(
                    """
                    SELECT id, status, worker_claim_token, lease_epoch, locked_until, now() AS db_now, created_at
                    FROM verified_actions
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (str(action_row["id"]),),
                )
                locked_va = cur.fetchone()
                if (
                    locked_va is None
                    or locked_va["status"] == ActionStatus.VERIFIED.value
                    or str(locked_va["worker_claim_token"]) != str(claim_token)
                    or locked_va["lease_epoch"] != lease_epoch
                    or locked_va["locked_until"] is None
                    or locked_va["locked_until"] < locked_va["db_now"]
                ):
                    tx_conn.rollback()
                    return "stale_fenced"

                # Check no newer patient decision invalidated/superseded this operation
                cur.execute(
                    """
                    SELECT id FROM verified_actions
                    WHERE session_id = %s
                      AND action_type = 'book_appointment'
                      AND created_at > %s
                      AND status IN ('verified', 'awaiting_confirmation', 'intent_persisted')
                    LIMIT 1
                    """,
                    (str(session_id), locked_va["created_at"]),
                )
                if cur.fetchone() is not None:
                    tx_conn.rollback()
                    return _escalate_operation_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        escalation_reason="superseded_by_newer_decision",
                        failure_code="superseded_by_newer_decision",
                        target_action_status=ActionStatus.FAILED.value,
                        target_recovery_status="ineligible",
                        hooks=hooks,
                    )

                # Re-validate authoritative slot row without ever auto-switching slots
                cur.execute(
                    """
                    SELECT ps.id, ps.slot_start, ps.slot_end, ps.is_blocked,
                           p.id AS provider_id, p.is_active AS provider_active,
                           c.id AS clinic_id, c.timezone AS clinic_timezone, c.hours_json
                    FROM provider_schedules ps
                    JOIN providers p ON p.id = ps.provider_id
                    JOIN clinics c ON c.id = p.clinic_id
                    WHERE ps.id = %s
                    FOR UPDATE OF ps
                    """,
                    (np["schedule_slot_id"],),
                )
                slot_row = cur.fetchone()
                if (
                    slot_row is None
                    or slot_row["is_blocked"]
                    or not slot_row["provider_active"]
                    or slot_row["slot_start"] <= datetime.now(timezone.utc)
                    or not is_within_clinic_hours(
                        slot_row["slot_start"],
                        slot_row["slot_end"],
                        slot_row["clinic_timezone"],
                        slot_row["hours_json"],
                    )
                ):
                    tx_conn.rollback()
                    return _escalate_operation_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        escalation_reason="original_slot_unavailable",
                        failure_code="slot_unavailable",
                        target_action_status=ActionStatus.FAILED.value,
                        handoff_reason_code="duplicate_conflict",
                        hooks=hooks,
                    )

                if hooks and hooks.fail_before_commit_booking:
                    raise SimulatedRecoveryFaultError("Simulated transient failure before Case B commit.")

                cur.execute(
                    """
                    INSERT INTO appointments (
                        operation_id, patient_id, provider_id, clinic_id,
                        schedule_slot_id, specialty, slot_start, slot_end,
                        reason, status, source_session_id, source_context_id, followup_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'confirmed', %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        str(operation_id),
                        np["patient_id"],
                        np["provider_id"],
                        np["clinic_id"],
                        np["schedule_slot_id"],
                        np["specialty"],
                        np["slot_start_utc"],
                        np["slot_end_utc"],
                        np["reason"],
                        str(session_id),
                        np.get("patient_context_id") or (str(action_row["patient_context_id"]) if action_row.get("patient_context_id") else None),
                        np.get("followup_id") or (str(action_row["followup_id"]) if action_row.get("followup_id") else None),
                    ),
                )
                appt_id = cur.fetchone()["id"]
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = %s,
                        resulting_appointment_id = %s,
                        execution_started_at = coalesce(execution_started_at, now()),
                        executed_at = now()
                    WHERE id = %s
                    """,
                    (ActionStatus.COMMITTED_UNVERIFIED.value, str(appt_id), str(action_row["id"])),
                )
                record_audit_event(
                    tx_conn,
                    actor_type="recovery_worker",
                    actor_id=config.worker_id,
                    entity_type="appointment",
                    entity_id=str(appt_id),
                    action="worker_committed_unverified",
                    metadata={"operation_id": str(operation_id), "lease_epoch": lease_epoch},
                )
            tx_conn.commit()
            committed = True

            if hooks and hooks.fail_after_commit_before_verify:
                raise SimulatedRecoveryFaultError("Simulated worker crash after Case B commit before verify.")
    except (psycopg.errors.UniqueViolation, psycopg.errors.ExclusionViolation) as exc:
        return _escalate_operation_fenced(
            action_row=action_row,
            worker_id=config.worker_id,
            escalation_reason="slot_or_patient_overlap_conflict",
            failure_code=type(exc).__name__,
            target_action_status=ActionStatus.FAILED.value,
            handoff_reason_code="duplicate_conflict",
            hooks=hooks,
        )
    except (psycopg.OperationalError, psycopg.InterfaceError, TimeoutError, SimulatedRecoveryFaultError) as exc:
        if committed:
            raise
        raise

    # Step E: Independent post-commit read-back verification before declaring VERIFIED
    verified_appt = _read_committed_appointment(operation_id, np)
    if verified_appt is None:
        raise SimulatedRecoveryFaultError("Case B post-commit readback mismatch.")
    return mark_operation_verified_fenced(
        action_row=action_row,
        appt_row=verified_appt,
        worker_id=config.worker_id,
        ledger_event_type="booking_recovered_verified",
    )


def recover_single_operation(
    action_row: Dict[str, Any],
    *,
    config: RecoveryWorkerConfig,
    hooks: Optional[RecoveryWorkerHooks] = None,
) -> str:
    """Process one atomically claimed operation cleanly through Case A / B / C."""
    operation_id = action_row["operation_id"]
    attempt = int(action_row.get("recovery_attempts") or 1)
    np = action_row.get("normalized_payload") or {}

    try:
        if hooks and hooks.fail_after_claim_before_work:
            raise SimulatedRecoveryFaultError("Simulated crash right after atomic worker claim.")
        if hooks and hooks.fail_during_readback:
            raise SimulatedRecoveryFaultError("Simulated transient DB outage during readback.")

        # Always reconcile against PostgreSQL appointments FIRST
        committed_appt = _read_committed_appointment(operation_id, np)
        if committed_appt is not None:
            outcome = mark_operation_verified_fenced(
                action_row=action_row,
                appt_row=committed_appt,
                worker_id=config.worker_id,
            )
            _log_worker_event(
                "reconciliation_completed",
                worker_id=config.worker_id,
                operation_id=operation_id,
                session_id=action_row["session_id"],
                lease_epoch=action_row["lease_epoch"],
                recovery_attempts=attempt,
                outcome=outcome,
            )
            return outcome

        # No appointment row exists in DB
        if action_row["status"] == ActionStatus.COMMITTED_UNVERIFIED.value:
            # Unexpected state (claimed committed_unverified but 0 DB rows): treat conservatively via retry/escalation
            raise SimulatedRecoveryFaultError("committed_unverified_missing_appointment_row")

        return _execute_case_b_atomic_booking(action_row=action_row, config=config, hooks=hooks)

    except (psycopg.OperationalError, psycopg.InterfaceError, TimeoutError, SimulatedRecoveryFaultError, HTTPException) as exc:
        failure_code = type(exc).__name__
        if hooks and hooks.fail_after_claim_before_work and "after atomic worker claim" in str(exc):
            # Crash simulation: leave lease active until expiry so lease reclaim test can prove recovery
            _log_worker_event(
                "worker_crash_simulated_after_claim",
                worker_id=config.worker_id,
                operation_id=operation_id,
                lease_epoch=action_row["lease_epoch"],
                failure_code=failure_code,
            )
            return "crashed_after_claim"

        if hooks and hooks.fail_after_commit_before_verify and "after Case B commit" in str(exc):
            _log_worker_event(
                "worker_crash_simulated_after_commit",
                worker_id=config.worker_id,
                operation_id=operation_id,
                lease_epoch=action_row["lease_epoch"],
                failure_code=failure_code,
            )
            return "crashed_after_commit"

        if attempt >= config.max_attempts:
            try:
                return _escalate_operation_fenced(
                    action_row=action_row,
                    worker_id=config.worker_id,
                    escalation_reason="recovery_attempts_exhausted",
                    failure_code=failure_code,
                    target_action_status=ActionStatus.UNKNOWN.value,
                    hooks=hooks,
                )
            except Exception:
                _log_worker_event(
                    "escalation_db_unavailable",
                    worker_id=config.worker_id,
                    operation_id=operation_id,
                    failure_code="escalation_persistence_failed",
                )
                try:
                    _schedule_retry_fenced(
                        action_row=action_row,
                        worker_id=config.worker_id,
                        delay_seconds=min(2.0, float(config.base_backoff_seconds)),
                        failure_code="escalation_persistence_failed",
                        error_message="Handoff escalation persistence failed; retrying safely without abandoning operation.",
                    )
                except Exception:
                    pass
                return "error"

        delay = compute_backoff_seconds(
            attempt,
            base_seconds=config.base_backoff_seconds,
            max_seconds=config.max_backoff_seconds,
            use_jitter=config.use_jitter,
        )
        try:
            sched_outcome = _schedule_retry_fenced(
                action_row=action_row,
                worker_id=config.worker_id,
                delay_seconds=delay,
                failure_code=failure_code,
                error_message=str(exc),
            )
            _log_worker_event(
                "retry_scheduled",
                worker_id=config.worker_id,
                operation_id=operation_id,
                lease_epoch=action_row["lease_epoch"],
                recovery_attempts=attempt,
                delay_seconds=delay,
                failure_code=failure_code,
                outcome=sched_outcome,
            )
            return sched_outcome
        except Exception:
            return "error"


def run_recovery_sweep(
    *,
    config: Optional[RecoveryWorkerConfig] = None,
    hooks: Optional[RecoveryWorkerHooks] = None,
) -> WorkerSweepResult:
    """Discover eligible operations, claim atomically, reconcile/recover, and return metrics."""
    cfg = config or RecoveryWorkerConfig.from_settings()
    t0 = time.perf_counter()
    summary = WorkerSweepResult(outcomes=[])
    try:
        claimed_rows = claim_eligible_operations(cfg)
    except Exception as exc:
        summary.errors += 1
        summary.duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        _log_worker_event("sweep_claim_error", worker_id=cfg.worker_id, failure_code=type(exc).__name__)
        return summary

    summary.claimed = len(claimed_rows)
    for row in claimed_rows:
        if row.get("_reclaimed_expired_lease"):
            summary.reclaimed_expired_leases += 1
        outcome = recover_single_operation(row, config=cfg, hooks=hooks)
        summary.outcomes.append({"operation_id": str(row["operation_id"]), "outcome": outcome})
        if outcome == "recovered_verified":
            summary.recovered_verified += 1
        elif outcome == "scheduled_retry":
            summary.scheduled_retry += 1
        elif outcome == "escalated":
            summary.escalated += 1
        elif outcome == "stale_fenced":
            summary.stale_fenced += 1
        elif outcome == "error":
            summary.errors += 1

    if get_settings().sla_sweep_enabled:
        try:
            sla_res = evaluate_sla_overdue_sweep(actor_id=cfg.worker_id, batch_size=cfg.batch_size)
            if sla_res.unack_escalated or sla_res.resolution_escalated:
                _log_worker_event(
                    "sla_overdue_sweep",
                    worker_id=cfg.worker_id,
                    outcome=f"unack={sla_res.unack_escalated},res={sla_res.resolution_escalated}",
                )
        except Exception as exc:
            _log_worker_event("sla_sweep_error", worker_id=cfg.worker_id, failure_code=type(exc).__name__)

    # Phase 9.5: Crash-recover missing transactional emails, then dispatch due email jobs
    try:
        from app.services.email_notification_service import (
            dispatch_due_email_jobs,
            reconcile_missing_transactional_emails,
        )

        rec_emails = reconcile_missing_transactional_emails(limit=cfg.batch_size)
        if rec_emails > 0:
            _log_worker_event(
                "email_reconcile_sweep",
                worker_id=cfg.worker_id,
                outcome=f"reconciled={rec_emails}",
            )

        email_res = dispatch_due_email_jobs(limit=cfg.batch_size)
        if email_res.claimed > 0:
            _log_worker_event(
                "email_dispatch_sweep",
                worker_id=cfg.worker_id,
                outcome=(
                    f"claimed={email_res.claimed},accepted={email_res.provider_accepted},"
                    f"suppressed={email_res.suppressed},failed={email_res.failed},uncertain={email_res.uncertain}"
                ),
            )
    except Exception as exc:
        _log_worker_event("email_dispatch_error", worker_id=cfg.worker_id, failure_code=type(exc).__name__)

    summary.duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    return summary


class ManagedRecoveryWorker:
    """Safely managed daemon thread worker supporting clean startup and graceful shutdown."""

    def __init__(self, config: Optional[RecoveryWorkerConfig] = None) -> None:
        self.config = config or RecoveryWorkerConfig.from_settings()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"careloop-{self.config.worker_id}",
            daemon=True,
        )
        self._thread.start()
        _log_worker_event("worker_started", worker_id=self.config.worker_id)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            run_recovery_sweep(config=self.config)
            self._stop_event.wait(timeout=self.config.poll_seconds)

    def stop(self, timeout_seconds: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_seconds)
            self._thread = None
        _log_worker_event("worker_stopped", worker_id=self.config.worker_id)
