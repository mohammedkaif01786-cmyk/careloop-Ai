# CareLoop AI — Staff Operations & Accountable Handoff Guide (Day 3 Execution 2/3)

**Branch:** `day3-reliability-v2`
**Backend Modules:** `backend/app/core/staff_auth.py`, `backend/app/api/v1/staff.py`, `backend/app/services/staff_auth_service.py`, `backend/app/services/staff_handoff_service.py`, `backend/app/services/staff_analytics_service.py`, `backend/app/services/sla_service.py`, `backend/scripts/provision_staff.py`
**Migrations Applied:** `supabase/migrations/005_staff_operations_and_sla.sql`, `supabase/migrations/006_harden_data_api_grants.sql`

---

## 1. Authentication & Security Architecture

- **Asymmetric JWKS Verification (`staff_auth.py`)**:
  - Live Supabase Auth JWKS verified (`https://<project>.supabase.co/auth/v1/.well-known/jwks.json`) returning EC P-256 (`ES256`) public signing keys.
  - Uses `PyJWKClient(cache_jwk_set=True, lifespan=300)` with automatic single-retry JWKS refresh on key rotation (`kid` miss).
  - Enforces permitted algorithms (`ES256`, `RS256` by default; `alg=none` and `HS256` downgrade attacks rejected when JWKS is active), `issuer` (`https://<project>/auth/v1`), `audience` (`authenticated`), `exp`, and UUID `sub`.
  - **Zero Stale Privilege Caching**: Every request executes a primary-key PostgreSQL lookup on `staff_profiles` (`is_active = true`, `deactivated_at IS NULL`, DB `role`, `clinic_id`, `allowed_queues`). Deactivated staff accounts lose API access immediately even with an unexpired token.
- **Direct DB / Data API Protection (`005` & `006` migrations)**:
  - RLS is enabled across all `14` public tables (`13` policies). `anon` holds `SELECT`-only access exclusively on public directory tables (`clinics`, `providers`, `provider_schedules`); `authenticated` holds `SELECT`-only access (no `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, or `TRIGGER`) guarded by `is_active_staff()`, while FastAPI enforces authoritative clinic/queue RBAC.

---

## 2. Secure Staff Account Provisioning

Provision synthetic **Receptionist** and **Supervisor** accounts using `backend/scripts/provision_staff.py` (reads `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` server-side and prompts via `getpass` or `CARELOOP_STAFF_PASSWORD` — never hardcodes or prints passwords/keys):
```powershell
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe scripts\provision_staff.py --email receptionist.demo@careloop.local --full-name "Maya Reception" --role receptionist
.\.venv\Scripts\python.exe scripts\provision_staff.py --email supervisor.demo@careloop.local --full-name "Arjun Supervisor" --role supervisor
```
*(Verified live via `verify_phase1_supabase_auth.py` and headless Chrome Playwright `/staff` sign-in across Receptionist & Supervisor accounts; physical demo operators should set their own password interactively via `provision_staff.py`.)*

---

## 3. Permission Matrix & Scope Rules

| Capability | `receptionist` / `nurse` / `clinician` | `supervisor` / `admin` |
|---|---|---|
| View appointments (`GET /staff/appointments*`) | Scoped clinic(s) | Scoped clinic(s) / all |
| View handoff queue & details | Scoped clinic + `allowed_queues` | All clinic queues |
| Claim & acknowledge (`POST /handoffs/{id}/acknowledge`) | Yes (atomic) | Yes (atomic) |
| Update owned handling progress (`/progress`) | Assigned owner only | Any in clinic scope |
| Resolve ticket (`/resolve`) | Assigned owner only (requires >= 5 char reason) | Any in clinic scope |
| Escalate ticket (`/escalate`) | Owned/unassigned only | Any in clinic scope |
| Reassign ownership (`/reassign`) | **Denied (`403`)** | **Yes** |
| View recoveries, workload all-staff, analytics, audit | **Denied (`403`)** (`view_own_workload` returns own row) | **Yes** |
| Activate / deactivate staff accounts | **Denied (`403`)** | **Yes** (except self-deactivation) |

> **Hospital Scope Limitation**: Records carry `clinic_id` linking to `clinics`. Staff with a non-null `staff_profiles.clinic_id` are strictly isolated (`403 Forbidden` cross-clinic IDOR); staff with `clinic_id = NULL` can inspect all seeded demo clinics.

---

## 4. Accountable Human Handoff Lifecycle & Concurrency

- **State Machine**: `open (PENDING)` → `acknowledged` → `in_progress` → `resolved` (invalid jumps such as `open -> resolved` return `409 Conflict`).
- **Atomic Claims & Optimistic Fencing**: `SELECT ... FROM handoff_tickets WHERE id = %s FOR UPDATE` prevents two staff claiming one ticket concurrently (second receives `409 already_claimed`); optional `expected_version` rejects stale dashboard mutations (`409 stale_handoff_version`).
- **Idempotency & Non-Destructive History**: Re-acknowledging or re-resolving an identically resolved ticket by its owner is idempotent (`200`) with zero duplicate audit rows; `handoff_ownership_history` preserves every prior owner and timestamp even after supervisor reassignment.
- **Outcome Separation**: Resolving a handoff ticket never marks an `appointments` row verified; Verified Action Engine (`recovery_worker.py`) verifies appointments independently without erasing staff handoff history.

---

## 5. Administrative SLA Policy, Prioritization & Analytics

- **Dual Deadlines (Anchored strictly to `handoff_tickets.created_at` in UTC)**:
  - `stat`: Ack `2 min`, Resolution `15 min`
  - `urgent`: Ack `10 min`, Resolution `45 min`
  - `normal`: Ack `30 min`, Resolution `180 min`
- **Automatic Overdue Sweep (`sla_service.evaluate_sla_overdue_sweep`)**: Triggered on recovery worker sweeps (`sla_sweep_enabled=true`), flags `ack_overdue` (`level 0 -> 1`) and `resolution_overdue` (`level < 2`) idempotently via `FOR UPDATE SKIP LOCKED`, upgrades `normal -> urgent`, and logs audit events without browser activity or duplicate alerts. *(Demonstration policies only; emergency `112` guidance remains immediate and independent.)*
- **Deterministic Operational Prioritization**: Transparent additive score (`Clinical lock +200`, `Priority +10..100`, `Ack overdue +80`, `Resolution overdue +60`, `Recovery unresolved +25`, `Unclaimed +15`, `Age`) returning `highlight_reasons`. Never performs AI triage/diagnosis.
- **Null-Safe Metrics**: `recovery_success_rate` (`recovered / (recovered + escalated + terminal_failed)`) and duration averages return `null` when denominators equal `0`.

---

## 6. Day 3.6 Follow-Up Command Centre & Synthetic Access Passes

- **Follow-Ups & Reminders Tab (`GET /staff/followups`, `/staff/followups/analytics`)**:
  - **Receptionist**: Allowed to record consultation completion (`record_consultation_completion`), issue synthetic returning passes (`issue_synthetic_access_code`), record clinician-provenance follow-ups (`record_followup_provenance`), and assist rebooking (`assist_followup_rebooking`).
  - **Supervisor-Only (`403` for Receptionist)**: Amend follow-up dates/statuses (`amend_followup`), revoke access passes (`revoke_access_credentials`), manage interventions (`manage_followup_intervention`), and trigger synthetic demo reminders (`trigger_demo_reminders`).
