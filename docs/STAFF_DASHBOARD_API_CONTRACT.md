# CareLoop AI — Staff Dashboard Backend API Contract (Execution 2 Foundation)

**Purpose:** Canonical contract between Day 3 Phase 1 persistent recovery state (`verified_actions`, `handoff_tickets`, `clinical_escalations`, `recovery_ledger_events`, `audit_events`) and Execution 2 Staff Dashboard API routes (`/api/v1/staff/...`).

> [!IMPORTANT]
> **Security Boundary**: Zero unauthenticated staff endpoints are exposed in Phase 1. All `/api/v1/staff/...` routes implemented in Execution 2 **must** validate Supabase Auth JWTs via `effective_jwks_url` (`Authorization: Bearer <jwt>`), verify active membership in `staff_profiles`, and **never** accept patient `X-Session-Token` credentials.

---

## 1. Proposed Protected Endpoints (`/api/v1/staff`)

| Method & Path | Required Role | Purpose |
|---|---|---|
| `GET /api/v1/staff/me` | Active Staff | Verified staff profile (`user_id`, `role`, `display_name`, `is_active`). |
| `GET /api/v1/staff/dashboard/summary` | Active Staff | Counts by category: verified bookings, pending/scheduled/in-progress recoveries, recovered totals, escalated/unresolved ops, open/acknowledged/SLA-breached handoffs, attempt histogram, failure/escalation breakdowns, recent worker sweeps. |
| `GET /api/v1/staff/appointments` | Active Staff | Filterable verified appointments (`appointment_id`, `operation_id`, `patient_mrn`, `specialty`, `slot_start_ist`, `status`, `recovered_by_worker`). |
| `GET /api/v1/staff/recoveries` | Active Staff | List `verified_actions` filtered by `recovery_status` (`pending`, `scheduled`, `in_progress`, `recovered`, `escalated`, `ineligible`, `terminal_failed`), with `operation_id`, `appointment_id`, `recovery_attempts`, `last_failure_code`, `escalation_reason`, `handoff_ticket_id`, `lease_epoch`, timestamps. |
| `GET /api/v1/staff/recoveries/{operation_id}` | Active Staff | Full recovery timeline combining `verified_actions` + matching `appointments` + `audit_events` + `recovery_ledger_events` (redacted summaries only). |
| `GET /api/v1/staff/handoffs` | Active Staff | Accountable queue ordered by priority (`stat` -> `urgent` -> `normal`) and `sla_due_at`, including `operation_id`, `escalation_id`, `assigned_staff_id`, `sla_breached`, `overdue_escalation_level`. |
| `POST /api/v1/staff/handoffs/{ticket_id}/acknowledge` | Active Staff | Atomic transition `open` -> `acknowledged` setting `assigned_staff_id = auth.uid()` and `acknowledged_at = now()`. |
| `POST /api/v1/staff/handoffs/{ticket_id}/assign` | Supervisor / Coordinator | Transfer or claim `assigned_staff_id` atomically with `audit_events` record. |
| `POST /api/v1/staff/handoffs/{ticket_id}/resolve` | Assigned Staff / Supervisor | Requires non-empty `resolution_notes`; transitions -> `resolved`, sets `resolved_at = now()`, logs audit & ledger event. |
| `POST /api/v1/staff/handoffs/{ticket_id}/escalate` | Active Staff | Increments `overdue_escalation_level`, sets `escalated_to_staff_id` & `escalated_overdue_at`, updates priority if needed. |

---

## 2. Canonical Response & Data Models

### `StaffRecoveryOperationSummary`
Reuses persisted columns on `verified_actions` + `appointments`:
- `operation_id: UUID`
- `session_id: UUID`
- `action_status: ActionStatus` (`proposed` .. `failed`)
- `recovery_status: Literal["none", "pending", "scheduled", "in_progress", "recovered", "escalated", "ineligible", "terminal_failed"]`
- `recovery_eligible: bool`
- `recovery_attempts: int`
- `lease_epoch: int`
- `locked_by_worker: Optional[str]`
- `locked_until: Optional[datetime]` (UTC)
- `next_recovery_at: Optional[datetime]` (UTC)
- `last_recovery_attempt_at: Optional[datetime]` (UTC)
- `recovery_completed_at: Optional[datetime]` (UTC)
- `last_failure_code: Optional[str]`
- `requires_staff_escalation: bool`
- `escalation_reason: Optional[str]`
- `handoff_ticket_id: Optional[UUID]`
- `resulting_appointment_id: Optional[UUID]`

### `StaffHandoffTicketItem`
Reuses `handoff_tickets`:
- `ticket_id: UUID`, `session_id: UUID`, `operation_id: Optional[UUID]`, `escalation_id: Optional[UUID]`
- `reason_code: Literal["clinical_escalation", "repeated_failures", "user_requested", "duplicate_conflict", "recovery_unresolved"]`
- `priority: Literal["stat", "urgent", "normal"]`
- `status: Literal["open", "acknowledged", "in_progress", "resolved"]`
- `delivery_state: TicketDeliveryState` (never reports `staff_acknowledged` unless `assigned_staff_id` + `acknowledged_at` exist in DB)
- `assigned_staff_id: Optional[UUID]`, `sla_due_at: datetime`, `sla_breached: bool`, `overdue_escalation_level: int`
- `acknowledged_at: Optional[datetime]`, `resolved_at: Optional[datetime]`, `resolution_notes: Optional[str]`, `created_at: datetime`

### Concurrency & Accountability Constraints Already Enforced in Schema
- `chk_handoff_owner_when_active`: `status = 'open' OR assigned_staff_id IS NOT NULL`
- `chk_handoff_resolution_notes`: `status <> 'resolved' OR (resolved_at IS NOT NULL AND length(btrim(coalesce(resolution_notes, ''))) > 0)`
- Concurrency rule for Execution 2: Lock ticket rows with `SELECT ... FROM handoff_tickets WHERE id = %s FOR UPDATE` and validate state transitions + `staff_profiles.is_active = true` inside one transaction with `audit_events` (`actor_type = 'staff'`).
