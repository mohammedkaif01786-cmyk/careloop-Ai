# CareLoop AI — Phase 9.5 Live Brevo Email Acceptance & Final Reliability Audit

- **Project:** CareLoop AI (Team Crimson Codex — CODERED '26, Cassette Labs Track)
- **Active Branch:** `feature/frontdesk-alignment-v2`
- **Previous Checkpoint:** `1489238` (Revised Phase 9)
- **Isolated Database Target:** Local PostgreSQL 17.12 (`127.0.0.1:55432`, `careloop_frontdesk_v2_test`, migrations `001`–`015`, fail-closed guarded by `backend/scripts/local_test_postgres.py`)
- **Preserved Untouched:** Root `.env`, original local development database, Cloud Demo Supabase (`yoiuazoqofwsgnfieefr`), frozen Round 2 branch/tag (`release/codered-round2`, `codered26-round2-mvp`), `hotfix/mobile-stt`, and Render deployments.

---

## 1. Owner-Confirmed Live Brevo Acceptance Results

Live acceptance testing was executed by the project owner using a restricted Brevo transactional API key stored strictly outside Git (`%LOCALAPPDATA%\CareLoop\brevo-test.env`), with `EMAIL_ENABLED=true`, `EMAIL_TEST_MODE=true`, and team-owned allowlisted Gmail recipient (`bh***@gmail.com`).

### Stage 1 — Single Verified Booking Confirmation (`phase95_stage1_evidence.json`)
- **Dispatch Summary:** `1 claimed`, **`1 provider_accepted`**, `0 suppressed`, `0 failed`, `0 uncertain`.
- **Appointment Reference:** `APT-5FA59FA6` (owner confirmed actual Gmail inbox receipt).
- **Provider Evidence:**
  - `booking_confirmed` (`53dfb9df-84ce-4106-8bac-ac4c6e2dcf27`): `status = provider_accepted`, `provider_message_id = <202612121127.65356193950@smtp-relay.mailin.fr>`.
  - Future `appointment_reminder` (`3b9888d1-7997-47c3-bbb5-e8fdb85ad53e`): remained `pending` (`attempts = 0`).

### Stage 2 — Full 8-Scenario Application Suite & Staff Notifications (`phase95_stage2_evidence.json`)
- **Final Dispatch Sweep:** `8 claimed`, **`6 provider_accepted`**, `2 suppressed`, `0 failed`, `0 uncertain`.
- **Cumulative Dashboard Total (15 jobs across all 3 sweeps):**
  - **9 `provider_accepted`** (all 9 confirmed received in owner's Gmail inbox; 9 distinct Brevo `<...@smtp-relay.mailin.fr>` message IDs):
    1. `booking_confirmed` (`APT-DA15CDB6`) — `<202612121131.59891022735@smtp-relay.mailin.fr>`
    2. `booking_rescheduled` (`APT-DA15CDB6`) — `<202612121131.38577367636@smtp-relay.mailin.fr>`
    3. `appointment_reminder` (`APT-DA15CDB6`, rescheduled v2, accelerated prior to cancel) — `<202612121131.49596383062@smtp-relay.mailin.fr>`
    4. `booking_cancelled` (`APT-DA15CDB6`) — `<202612121131.67232576050@smtp-relay.mailin.fr>`
    5. `booking_confirmed` (`APT-99EC0C84`, follow-up source consultation) — `<202612121131.85973740595@smtp-relay.mailin.fr>`
    6. `revisit_reminder_3d` (accelerated due) — `<202612121131.29467910233@smtp-relay.mailin.fr>`
    7. `lab_report_ready` — `<202612121131.50835419063@smtp-relay.mailin.fr>`
    8. `staff_urgent_handoff` (authorized clinic supervisor `bh***@gmail.com`) — `<202612121131.47815074116@smtp-relay.mailin.fr>`
    9. `staff_callback_assigned` (`bh***@gmail.com`) — `<202612121131.40014859026@smtp-relay.mailin.fr>`
  - **3 `suppressed`:**
    1. Obsolete v1 `appointment_reminder` (`40115db2-...`) for `APT-DA15CDB6` — suppressed automatically on reschedule (`suppression_reason = appointment_rescheduled`, `attempts = 0`).
    2. `staff_urgent_handoff` for `ad***@careloop.local` — blocked by test allowlist (`suppression_reason = recipient_not_allowlisted`).
    3. `staff_urgent_handoff` for `re***@careloop.local` — blocked by test allowlist (`suppression_reason = recipient_not_allowlisted`).
  - **3 `pending` (future scheduled timestamps preserved intact, `attempts = 0`):**
    1. `appointment_reminder` for `APT-99EC0C84` — `14-12-2026 01:30 PM IST`
    2. `revisit_reminder_1d` — `18-12-2026 09:00 AM IST`
    3. `revisit_reminder_due` — `19-12-2026 09:00 AM IST`
- **Truthful Delivery State:** Every accepted job remains strictly `provider_accepted` (never falsely upgraded to `delivered` without Brevo delivery webhook evidence).

---

## 2. Forensic Reliability Audit & Hardening Implemented

### Cancellation & Reminder Ordering Audit (`APT-DA15CDB6`)
- **Finding:** Both `appointment_reminder` (`54d256f5-...`) and `booking_cancelled` (`0b42b3b9-...`) were accepted for `APT-DA15CDB6` because the Stage 2 acceptance harness intentionally accelerated the rescheduled v2 `appointment_reminder` (`scheduled_for = now() - 1m`) and dispatched it **before** executing Scenario 3 (`cancel_appointment`) while the appointment was still `confirmed`.
- **Concurrent-Race Hardening Added (`backend/app/services/email_notification_service.py`):** Even if a worker claims a due reminder concurrently as an appointment is cancelled or a follow-up is closed, `dispatch_due_email_jobs()` now re-checks live `appointments.status` and `patient_followups.status` right before calling the provider. If `appointments.status != 'confirmed'`, the job is suppressed (`appointment_no_longer_confirmed`) and never sent. Verified in PostgreSQL 17.12 integration tests.

### Crash-After-Commit Recovery (`reconcile_missing_transactional_emails`)
- **Gap Identified:** Because workflow email enqueueing runs post-commit (so email errors never roll back verified bookings), a process crash between `fin_conn.commit()` and `enqueue_patient_email_job()` could leave a verified operation without an email job.
- **Fix Implemented:** Added `reconcile_missing_transactional_emails()` in `email_notification_service.py` and wired it into `recovery_worker.py`'s `run_recovery_sweep()` ahead of `dispatch_due_email_jobs()`. It scans recently verified `book_appointment` / `reschedule_appointment` / `cancel_appointment` operations (24h window) missing a corresponding `email_notification_jobs` row and idempotently enqueues them using the same deterministic `idempotency_key` (`email:{ntype}:{operation_id}`). Verified in PostgreSQL 17.12 integration tests (including zero-duplication on repeat sweeps).

### Staff SLA Overdue & Supervisor Escalation Wiring (`backend/app/services/sla_service.py`)
- **Gap Identified:** `evaluate_sla_overdue_sweep()` escalated overdue handoff tickets in PostgreSQL but did not yet enqueue `staff_sla_overdue` (Level 1) or `staff_supervisor_escalation` (Level 2) emails.
- **Fix Implemented:** Wired best-effort post-commit `enqueue_clinic_staff_alert_emails` for clinic supervisors/admins with deterministic idempotency keys (`email:{ntype}:{ticket_id}:lvl{new_level}`).

### Duplicate Protection & Authorization Checks
- **Duplicate Confirmation:** Repeating `confirm_and_execute_booking` with the same `Idempotency-Key` returns the cached response and creates zero duplicate email jobs (enforced by both `idempotency_keys` and unique `email_notification_jobs.idempotency_key`).
- **Recipient Ownership, Consent Withdrawal, Family Auth & Clinic Isolation:** Verified across unit and PostgreSQL 17.12 integration suites (`403` for unconsented sessions, `403` for cross-clinic staff notification queries or staff alerts, immediate suppression on `withdraw_all_email_consent=true`, `family_representative` routing when booking for dependents, RLS enabled & `anon`/`authenticated` grants revoked on `email_notification_jobs` and `email_notification_attempts`).

---

## 3. Professional Responsive Multilingual Email Design

Upgraded `backend/app/services/email_templates.py`:
- Mobile-responsive 600px card layout with CareLoop AI clinical teal branding (amber accent for staff operational alerts), accessible typography, structured reference/clinic/IST-slot summary card, high-contrast CTA button, explicit privacy-minimization notice, and localized **"Manage Notification Preferences / Unsubscribe"** link (`{portal_url}/?tab=preferences#email-preferences`) backed by `PATCH /api/v1/sessions/{session_id}/email-preferences`.
- Full **English (`en-IN`)**, **Hindi (`hi-IN`)**, and **Kannada (`kn-IN`)** localization.
- **Trusted Portal URL Enforcement (`resolve_trusted_portal_url`):** Requires `https://` in hosted/production environments and permits `http://localhost` / `http://127.0.0.1` only when `APP_ENV=development`, rejecting `javascript:` or untrusted schemes.

---

## 4. Final Automated Regression Results (Mocked Brevo Only — Zero Live Emails)

| Verification Suite | Scope | Observed Result |
|---|---|---|
| Backend Unit Tests | `pytest backend/tests/unit -q` (offline) | **90 passed**, 0 failed |
| Frontend Regression Tests | `node --experimental-strip-types --test ...` | **39 passed**, 0 failed |
| TypeScript Check | `npx.cmd tsc --noEmit` | **PASS** |
| Production Bundle Build | `npm.cmd run build` | **PASS** |
| Frontend Secret Scan | `dist/assets/*` (`xkeysib-`, `sk-proj-`, `AIzaSy`, `service_role`, `postgresql://`) | **PASS** (`DIST_SECRET_HITS=0`) |
| Isolated PostgreSQL 17.12 (Phase 9 + 9.5) | `test_phase9_email_pg_live.py` (12 core + concurrent-cancel guard + crash recovery) | **1 passed**, 0 failed |
| Isolated PostgreSQL 17.12 (Phases 3–8) | `test_phase3..8_*_pg_live.py` | **9 passed**, 0 failed |

---

## 5. Remaining Limitations & Deployment Prerequisites

- **Delivery Webhooks (`provider_accepted` → `delivered`):** Brevo delivery/bounce webhooks are not yet wired; accepted emails remain honestly marked `provider_accepted` with Brevo `messageId`.
- **Hosted Cloud Database & Scheduler:** Migration `015_email_notifications.sql` and the cloud scheduler (`docs/CLOUD_SCHEDULER_PLAN.md`) are prepared but intentionally not activated on the hosted Supabase/Render deployment yet.
- **Render Production Cutover Prerequisites:**
  1. Apply migration `015_email_notifications.sql` to the target Supabase database.
  2. Configure server-side `EMAIL_PROVIDER=brevo`, `EMAIL_ENABLED=true`, `BREVO_API_KEY`, `EMAIL_FROM_ADDRESS`, `PORTAL_BASE_URL=https://careloop-ai-frontend.onrender.com`, and `EMAIL_TEST_MODE` / `EMAIL_ALLOWED_RECIPIENTS` on the Render backend service.
  3. Activate the cloud scheduler defined in `docs/CLOUD_SCHEDULER_PLAN.md` so reminders and recovery sweeps run without requiring a developer laptop.
