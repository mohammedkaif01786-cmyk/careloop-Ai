# CareLoop AI — Day 3 Handover

The polished Round 2 baseline (`round2-mvp-polished-candidate` on branch `round2-mvp-polish`) delivers the complete verified patient portal, responsive Voice Assistant 2.0 (adaptive end-of-speech grace + **Send Now** + extended diagnostics), deterministic fast-path routing, context-aware numerical/`DD-MM-YYYY` normalization, three-language support (**English `en-IN`**, **Hindi `hi-IN`**, **Kannada `kn-IN`** with safe `ur-IN` fallback), clinical `112` safety gate, and PostgreSQL Verified Action Engine.

**Do not rebuild Day 1 or Day 2 intake/booking components.** Day 3 operationalizes staffing & autonomous recovery around existing tables (`handoff_tickets`, `verified_actions`, `recovery_ledger_events`, `conversation_sessions`), continuing from the additive draft in branch `day3-reliability` (`e4148fa`, containing `supabase/migrations/004_autonomous_recovery_worker.sql` and `backend/scripts/apply_migration.py`).

---

## Remaining Day 3 Scope

1. **Authenticated Staff Dashboard & Supabase Auth JWKS**:
   - Verify Supabase Auth JWTs via JWKS (`Authorization: Bearer <jwt>`) for staff endpoints (`/api/v1/staff/...`).
   - Enforce staff role authorization cleanly (never reuse patient `X-Session-Token` for staff actions).
2. **Accountable Handoff Ownership & Lifecycle**:
   - List active `handoff_tickets` ordered by priority (`stat`, `urgent`, `normal`) and queue (`Emergency assistance`, `Clinical staff`, `Reception`).
   - Implement **Staff Acknowledgement** (`ticket_created_staff_acknowledgement_pending` -> `staff_acknowledged` with `acknowledged_by_staff_id`, `acknowledged_at`).
   - Implement **Staff Resolution** (`staff_acknowledged` -> `ticket_resolved` with resolution summary and Recovery Ledger audit trail).
   - Implement **SLA & Overdue Escalation** tracking (`sla_due_at`, overdue highlighting/escalation without fake auto-dismissal).
3. **Autonomous Background Recovery Worker**:
   - Periodic non-blocking sweep for `verified_actions` stuck in `committed_unverified` / `unknown` / `executing` using atomic `worker_claim_token` / `lease_epoch` claims from `004_autonomous_recovery_worker.sql`.
   - Bounded retry/reconciliation scheduling with idempotency, Recovery Ledger event logging, and escalation on unrecoverable failures (zero blind rebooking).
4. **Concurrency & Failure Tests + Pluggable NLU Credits**:
   - Multi-staff concurrent acknowledgement races (`FOR UPDATE SKIP LOCKED` / atomic state transitions) and worker crash/restart tests against live Supabase PostgreSQL.
   - Optional post-MVP adapter wiring under `AdministrativeNLUProvider` (e.g., AI Grants India / Agnes AI / Adaption Labs credits) keeping regex PII sanitization, deterministic fallback, and FastAPI DB authority untouched.
