"""Phase 10: Authenticated, Bounded Cloud Scheduler Worker Endpoint (`/api/v1/internal/worker/...`).

Security & Reliability Guarantees:
  - Fail-closed: returns 503 if `WORKER_CRON_SECRET` is not configured.
  - Rejects any credentials passed in URL query parameters (`400`).
  - Constant-time secret verification (`hmac.compare_digest`) via `X-CareLoop-Cron-Secret` header.
  - PostgreSQL session advisory lock (`pg_try_advisory_lock`) prevents overlapping concurrent sweeps.
  - Bounded `batch_size` (1..25) to fit safely within HTTP cron timeouts.
  - Strictly PII-free telemetry response & last-successful-run health visibility.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.services.recovery_worker import RecoveryWorkerConfig, run_recovery_sweep

router = APIRouter(prefix="/internal/worker", tags=["internal-worker"])

# Dedicated 64-bit PostgreSQL advisory lock key for CareLoop cloud scheduler sweeps
WORKER_SWEEP_ADVISORY_LOCK_ID = 842901

_LAST_RUN_STATE: Dict[str, Any] = {
    "last_started_at_utc": None,
    "last_completed_at_utc": None,
    "last_outcome": "never_run",
    "last_duration_ms": None,
    "total_sweeps_completed": 0,
    "total_concurrent_skips": 0,
}


class CloudWorkerSweepRequest(BaseModel):
    batch_size: int = Field(default=15, ge=1, le=25)
    trigger_source: str = Field(default="cloud_scheduler", min_length=2, max_length=48)


class CloudWorkerSweepResponse(BaseModel):
    status: str
    skipped_concurrent_run: bool = False
    trigger_source: str
    claimed: int = 0
    recovered_verified: int = 0
    scheduled_retry: int = 0
    escalated: int = 0
    errors: int = 0
    duration_ms: float = 0.0
    completed_at_utc: str


class CloudWorkerHealthResponse(BaseModel):
    configured: bool
    last_started_at_utc: Optional[str] = None
    last_completed_at_utc: Optional[str] = None
    last_outcome: str
    last_duration_ms: Optional[float] = None
    total_sweeps_completed: int
    total_concurrent_skips: int


def require_worker_cron_secret(
    request: Request,
    x_careloop_cron_secret: Optional[str] = Header(default=None, alias="X-CareLoop-Cron-Secret"),
) -> str:
    """Strictly authenticate cloud scheduler calls using constant-time header verification."""
    # Reject any secret/token leaked into URL query parameters
    forbidden_q = {"secret", "token", "cron_secret", "api_key", "key"}
    if any(k.lower() in forbidden_q for k in request.query_params.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "credentials_in_query_forbidden",
                "message": "Scheduler credentials must be sent only in the X-CareLoop-Cron-Secret header.",
            },
        )

    expected = get_settings().worker_cron_secret.strip()
    if len(expected) < 16:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "worker_scheduler_unconfigured",
                "message": "WORKER_CRON_SECRET is not configured on the server.",
            },
        )

    provided = (x_careloop_cron_secret or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": "invalid_scheduler_credentials",
                "message": "Valid X-CareLoop-Cron-Secret header is required.",
            },
        )
    return "authorized"


@router.post("/sweep", response_model=CloudWorkerSweepResponse)
def execute_bounded_worker_sweep(
    payload: CloudWorkerSweepRequest = CloudWorkerSweepRequest(),
    _auth: str = Depends(require_worker_cron_secret),
) -> CloudWorkerSweepResponse:
    """Execute one bounded, advisory-locked recovery, SLA, and email dispatch sweep."""
    started = datetime.now(timezone.utc)
    _LAST_RUN_STATE["last_started_at_utc"] = started.isoformat()

    with get_db_connection() as lock_conn:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (WORKER_SWEEP_ADVISORY_LOCK_ID,))
            lock_row = cur.fetchone()
            acquired = bool(lock_row and lock_row["acquired"])

        if not acquired:
            _LAST_RUN_STATE["total_concurrent_skips"] += 1
            now_iso = datetime.now(timezone.utc).isoformat()
            return CloudWorkerSweepResponse(
                status="skipped_concurrent_run",
                skipped_concurrent_run=True,
                trigger_source=payload.trigger_source,
                completed_at_utc=now_iso,
            )

        try:
            cfg = RecoveryWorkerConfig.from_settings(worker_id=f"cron-{payload.trigger_source[:16]}")
            bounded_cfg = RecoveryWorkerConfig(
                worker_id=cfg.worker_id,
                poll_seconds=cfg.poll_seconds,
                lease_seconds=cfg.lease_seconds,
                max_attempts=cfg.max_attempts,
                base_backoff_seconds=cfg.base_backoff_seconds,
                max_backoff_seconds=cfg.max_backoff_seconds,
                batch_size=min(payload.batch_size, 25),
                use_jitter=cfg.use_jitter,
            )
            res = run_recovery_sweep(config=bounded_cfg)
            completed_iso = datetime.now(timezone.utc).isoformat()
            _LAST_RUN_STATE["last_completed_at_utc"] = completed_iso
            _LAST_RUN_STATE["last_outcome"] = "ok" if res.errors == 0 else "completed_with_errors"
            _LAST_RUN_STATE["last_duration_ms"] = res.duration_ms
            _LAST_RUN_STATE["total_sweeps_completed"] += 1
            return CloudWorkerSweepResponse(
                status="ok" if res.errors == 0 else "completed_with_errors",
                skipped_concurrent_run=False,
                trigger_source=payload.trigger_source,
                claimed=res.claimed,
                recovered_verified=res.recovered_verified,
                scheduled_retry=res.scheduled_retry,
                escalated=res.escalated,
                errors=res.errors,
                duration_ms=res.duration_ms,
                completed_at_utc=completed_iso,
            )
        finally:
            try:
                lock_conn.rollback()
            except Exception:
                pass
            try:
                with lock_conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (WORKER_SWEEP_ADVISORY_LOCK_ID,))
                lock_conn.commit()
            except Exception:
                pass


@router.get("/health", response_model=CloudWorkerHealthResponse)
def get_worker_scheduler_health(
    _auth: str = Depends(require_worker_cron_secret),
) -> CloudWorkerHealthResponse:
    """Return PII-free cloud scheduler health & last-successful-run visibility."""
    return CloudWorkerHealthResponse(
        configured=True,
        last_started_at_utc=_LAST_RUN_STATE["last_started_at_utc"],
        last_completed_at_utc=_LAST_RUN_STATE["last_completed_at_utc"],
        last_outcome=_LAST_RUN_STATE["last_outcome"],
        last_duration_ms=_LAST_RUN_STATE["last_duration_ms"],
        total_sweeps_completed=_LAST_RUN_STATE["total_sweeps_completed"],
        total_concurrent_skips=_LAST_RUN_STATE["total_concurrent_skips"],
    )
