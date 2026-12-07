# CareLoop AI — Day 3 Handover

Day 2 delivers the complete verified patient portal, Voice Assistant 2.0, context-aware numerical/Indian date normalization, multilingual (`en-IN`, `hi-IN`, `kn-IN`, `ur-IN` RTL) voice & clinical safety gate, and PostgreSQL Verified Action Engine.

**Do not rebuild Day 1 or Day 2 intake/booking components.** Day 3 builds operational staffing & autonomous recovery around the existing tables (`handoff_tickets`, `verified_actions`, `recovery_ledger_events`, `conversation_sessions`).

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
   - Periodic non-blocking sweep for `verified_actions` stuck in `committed_unverified` / `unknown` / `executing` past safe timeout thresholds.
   - Bounded retry/reconciliation scheduling with idempotency, Recovery Ledger event logging, and escalation on unrecoverable failures (zero blind rebooking).
4. **Concurrency & Failure Tests**:
   - Multi-staff concurrent acknowledgement races (`FOR UPDATE SKIP LOCKED` / atomic state transitions).
   - Worker crash/restart recovery tests against live Supabase PostgreSQL.
