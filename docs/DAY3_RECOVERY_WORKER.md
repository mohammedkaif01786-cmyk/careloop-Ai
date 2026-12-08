# CareLoop AI — Autonomous Recovery Worker Architecture (Day 3 Phase 1)

**Branch:** `day3-reliability-v2`
**Migration Applied:** `supabase/migrations/004_autonomous_recovery_worker.sql`
**Core Modules:** `backend/app/services/recovery_worker.py`, `backend/scripts/run_recovery_worker.py`

---

## 1. Architecture Choice & Justification

CareLoop AI implements the Autonomous Recovery Worker as an **independent lightweight Python process** (`backend/scripts/run_recovery_worker.py`) backed by `app/services/recovery_worker.py`, with an optional opt-in daemon thread (`RECOVERY_WORKER_EMBEDDED_ENABLED=false` by default) in `backend/app/main.py`:

- **No Duplicate Uvicorn Reload Loops**: Keeping `recovery_worker_embedded_enabled=False` by default guarantees Uvicorn `--reload` or multi-worker HTTP servers do not spawn competing poll loops accidentally.
- **Zero Paid Brokers**: Uses existing PostgreSQL row-level locking (`FOR UPDATE SKIP LOCKED`) and lease fencing rather than adding Redis/Celery infrastructure.
- **Zero Gemini Dependency**: Recovery operates strictly deterministically using persisted PostgreSQL payloads (`verified_actions`, `conversation_sessions`, `provider_schedules`, `appointments`, `handoff_tickets`).

---

## 2. Additive Persistence Schema (`004_autonomous_recovery_worker.sql`)

Uses `verified_actions.operation_id` as canonical identifier and adds backward-compatible metadata:
- **Eligibility & State**: `recovery_eligible`, `recovery_status` (`none`, `pending`, `scheduled`, `in_progress`, `recovered`, `escalated`, `ineligible`, `terminal_failed`), `terminal_recovery_state`, `recovery_completed_at`.
- **Retries & Backoff**: `recovery_attempts`, `next_recovery_at`, `last_recovery_attempt_at`, `last_failure_code`, `last_error`.
- **Leases & Fencing**: `worker_claim_token` (`uuid`), `lease_epoch` (`integer`), `locked_by_worker`, `locked_until`.
- **Escalation Linkage**: `requires_staff_escalation`, `escalation_reason`, `handoff_ticket_id`, plus `handoff_tickets.operation_id` (`idx_handoff_operation_id`) and partial worker index `idx_verified_actions_worker_eligible`.

---

## 3. Recovery Decision Engine (Case A / B / C / D)

1. **CASE A — Original Appointment Already Committed**:
   - Reads `appointments` by original `operation_id` and independently verifies `patient_id`, `provider_id`, `clinic_id`, `schedule_slot_id`, and `status = 'confirmed'`.
   - Promotes `verified_actions` to `status = 'verified'`, `recovery_status = 'recovered'`, updates `idempotency_keys`, appends `booking_reconciled_verified`, and **never** creates another appointment.
   - Works safely even when `is_locked_clinical = true`, preserving both the committed booking and `ESCALATED` lock.
2. **CASE B — Definitely Uncommitted Eligible Operation**:
   - Executes one atomic booking transaction using the original `operation_id` **only** if all preconditions hold atomically inside a `conversation_sessions -> verified_actions -> provider_schedules` lock chain:
     - `recovery_eligible = true`, `intent_persisted_at IS NOT NULL`, `confirmation_token_hash IS NOT NULL`, `idempotency_key IS NOT NULL`.
     - Explicit confirmation occurred before confirmation expiry (`intent_persisted_at <= normalized_payload.expires_at`).
     - `consent_status = 'granted'`, matching `patient_id`, `NOT is_locked_clinical`, `fsm_state <> 'ESCALATED'`.
     - No newer booking decision supersedes the operation.
     - Original `schedule_slot_id` remains unblocked, future, and within `Asia/Kolkata` clinic hours (never switches slots automatically).
   - Never mints replacement confirmation tokens. If preconditions fail, escalates cleanly instead of mutating.
3. **CASE C — Unknown Commit Outcome / Transient Outage**:
   - Preserves `unknown` state, avoids blind booking mutation, schedules bounded exponential backoff with jitter (`compute_backoff_seconds`), and escalates to durable `handoff_tickets` once `recovery_attempts >= recovery_worker_max_attempts`.
4. **CASE D — Initial Persistence Failure (`fail_before_intent_persist`)**:
   - Never sets `recovery_eligible = true` and never manufactures an operation claim.

---

## 4. Concurrency, Fencing, & Crash Protection

- **Atomic Claim**: Short claim transaction uses `FOR UPDATE SKIP LOCKED`, increments `lease_epoch`, writes fresh `worker_claim_token`, and sets `locked_until = now() + lease_seconds`, committing before work starts (no locks held during backoff or checks).
- **Expired Lease Reclaim**: Crashed workers leave `locked_until` to expire; subsequent sweeps reclaim the row, generate a new `worker_claim_token`, and increment `lease_epoch`.
- **Stale Worker Fencing (Before & After Reclaim)**: Every finalization (`mark_operation_verified_fenced`), retry schedule (`_schedule_retry_fenced`), escalation (`_escalate_operation_fenced`), and Case B booking (`_execute_case_b_atomic_booking`) enforces **not only** `worker_claim_token = %s AND lease_epoch = %s AND status <> 'verified'`, **but also** `locked_until IS NOT NULL AND locked_until >= now()`, preventing an expired worker from mutating state even before another worker reclaims the row. Manual reconciliation (`booking_service.reconcile_booking_operation`) also guards `status <> 'verified'` and clears lease fields atomically.

---

## 5. Durable Escalation & Patient Visibility

- Escalations inside `_escalate_operation_fenced` lock `conversation_sessions` -> `verified_actions`, create or reuse a single active `handoff_tickets` record (`reason_code` `recovery_unresolved` / `duplicate_conflict`, linked via `handoff_tickets.operation_id`), link `verified_actions.handoff_ticket_id`, and emit `booking_recovery_escalated` ledger events.
- If DB escalation persistence fails after retry exhaustion (`attempt >= max_attempts`), no fake ticket ID is saved; `recover_single_operation` releases the worker lease via `_schedule_retry_fenced` (`recovery_status='scheduled'`, `escalation_persistence_failed`) so the unresolved operation is immediately eligible for the next sweep rather than abandoned.
- Patient-facing status (`BookingOperationResponse` + `SessionStatusResponse.latest_recovery_operation` + localized EN/HI/KN labels + bounded visibility/expiry-aware polling in `PatientPortalPage.tsx`) truthfully distinguishes: `Processing`, `Verification Pending`, `Recovery Scheduled`, `Recovering`, `Verified Outcome`, `Human Assistance Required`, and `Unresolved`.
