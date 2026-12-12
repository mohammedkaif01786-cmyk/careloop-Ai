# CareLoop AI — Frontdesk Alignment V2: Phase 3 Verification Report (Database Verification Complete)

- **Project**: CareLoop AI (Team Crimson Codex — CODERED '26, Cassette Labs Track)
- **Active Branch**: `feature/frontdesk-alignment-v2`
- **Previous Phase 3 Candidate Commit**: `510a56e`
- **Preserved Checkpoints**: `hotfix/mobile-stt` (`d0cf857`), `release/codered-round2` (`51c8893`), frozen tag `codered26-round2-mvp` (`51c8893`)
- **Database Verification Status**: **COMPLETE (22/22 Genuine PostgreSQL 17.12 Scenarios PASSED)** on isolated disposable cluster `careloop_frontdesk_v2_test` (`127.0.0.1:55432`). Neither existing database (local dev or cloud demo `yoiuazoqofwsgnfieefr`) was modified.

---

## 1. Disposable Database Setup & Target Verification

- **Official Distribution Verified**: Extracted `postgresql-17.12-4-windows-x64-binaries.zip` (386,261,230 bytes) into isolated `%LOCALAPPDATA%\CareLoop\postgresql-test-server\pgsql`. Authenticode signature verified `Valid` (`CN=EnterpriseDB Corporation`); `postgres (PostgreSQL) 17.12`. Existing `%LOCALAPPDATA%\Programs\PostgreSQL\17` runtime untouched.
- **Isolated Cluster**: Initialized in separate `%LOCALAPPDATA%\CareLoop\postgresql-test-data` with ephemeral `scram-sha-256` credentials, `listen_addresses = '127.0.0.1'`, `port = 55432`, database `careloop_frontdesk_v2_test`.
- **Reusable Manager & Fail-Closed Guard**: Implemented in `backend/scripts/local_test_postgres.py` (uses `DEVNULL` for `pg_ctl` pipes on Windows + `pg_isready` readiness check + bounded timeouts). `assert_disposable_local_test_db` verifies loopback host, port `55432`, `current_database() == 'careloop_frontdesk_v2_test'`, exact isolated `data_directory`, and rejects any Supabase/cloud target.
- **Local PG vs. Hosted Supabase Differences**: Disposable cluster creates minimal `anon` and `authenticated` roles plus `auth.uid()` stub so migrations `003`, `005`, `006`, `007`, `008`, and `009` execute verbatim.
- **Migration 001–009 & Seed Verification (`local_test_postgres.py verify`)**: **PASS** (`clinics=2`, `schedules=640`, `seeded_appointments=5`, `seeded_appointments_v1=5`, `009` re-applied idempotently, `rls_enabled_on_mod_events=true`, `anon_select_denied=true`, `authenticated_insert_denied=true`).
- **Existing Environments Preserved**: Root `.env` untouched (`2026-12-09T00:23:18.7593592+05:30`); zero contact with local dev DB or cloud demo DB.

---

## 2. Final Migration SQL Summary (`supabase/migrations/009_appointment_modifications.sql`)

- **Status**: Staged in repository only — **NOT applied** to any existing database.
- **Idempotent & Fail-Closed**: Scoped strictly to `n.nspname = 'public'` and exact target tables; aborts with `RAISE EXCEPTION` if expected baseline constraints are missing, while skipping cleanly if `009` was already applied.
- **Schema Extensions**:
  1. `public.appointments.status` CHECK expanded to `('confirmed', 'checked_in', 'completed', 'cancelled')` — setting `'cancelled'` releases the slot in `002` partial unique/exclusion indexes (`WHERE status IN ('confirmed', 'checked_in')`) while preserving the row.
  2. Additive columns on `public.appointments`: `version integer NOT NULL DEFAULT 1`, `last_modified_operation_id uuid`, `rescheduled_from_slot_id uuid`, `rescheduled_at timestamptz`, `reschedule_count integer NOT NULL DEFAULT 0`, `cancelled_at timestamptz`, `cancellation_reason text`. Original `appointments.operation_id` remains immutable.
  3. `public.verified_actions.action_type` CHECK expanded to include `'reschedule_appointment'` and `'cancel_appointment'`, plus additive `target_appointment_id uuid`.
  4. `public.conversation_sessions.fsm_state` CHECK expanded to include `'CONFIRMING_RESCHEDULE'` and `'CONFIRMING_CANCELLATION'`.
  5. New immutable table `public.appointment_modification_events` (`operation_id UNIQUE`, `appointment_id`, `patient_id`, `action_type`, `before_version`, `after_version`, `before_status`, `after_status`, `before/after` slot/provider/clinic/time, `reason`, `performed_by_session_id`, `created_at`) with RLS enabled, `staff_appt_mod_events_select` policy, and `REVOKE ALL FROM anon, authenticated`.

---

## 3. Implementation Details & Files Modified

### Backend
- `supabase/migrations/009_appointment_modifications.sql` (new) — Hardened additive migration.
- `backend/app/schemas/bookings.py` — Added `EligibleAppointmentItem`, `AppointmentLookupResponse`, `ReplacementSlotsResponse`, `RescheduleProposeRequest`, `CancelProposeRequest`, `AppointmentModificationSummary`, `AppointmentModificationProposeResponse`, `AppointmentModificationConfirmRequest`, `AppointmentModificationOperationResponse`.
- `backend/app/services/appointment_modification_service.py` (new) — Authorized appointment lookup, same-doctor preferred replacement availability, grounded policy eligibility (`>= 60 min` notice, `<= 3` reschedules, blocks `completed`/`cancelled`/`checked_in`), durable proposal staging, atomic single-transaction rescheduling & cancellation, immutable `appointment_modification_events` logging, follow-up & reminder sync on cancellation, independent post-commit read-back, and historical operation recovery.
- `backend/app/api/v1/bookings.py` — Added `GET /bookings/appointments`, `GET /bookings/appointments/{id}/replacement-slots`, `POST /bookings/reschedule/propose`, `POST /bookings/reschedule/confirm`, `POST /bookings/cancel/propose`, `POST /bookings/cancel/confirm`, and `GET /bookings/modifications/{operation_id}`.
- `backend/app/services/conversation_service.py` — Added natural reschedule/cancel intent guidance (enforcing verified identity first), mapped `CONFIRMING_RESCHEDULE`/`CONFIRMING_CANCELLATION`, and blocked spoken/typed `"yes"` without explicit `confirmation_token`.
- `backend/app/schemas/staff.py` — Added optional modification visibility fields (`version`, `reschedule_count`, `rescheduled_at`, `cancelled_at`, `cancellation_reason`, `last_modified_operation_id`) to `StaffAppointmentItem`.
- `backend/tests/unit/test_phase3_appointment_modifications_unit.py` (new) — Phase 3 unit & mocked-transaction acceptance tests.

### Frontend
- `frontend/src/types/api.ts`, `frontend/src/types/staff.ts`, `frontend/src/api/client.ts` — Added typed clients for lookup, replacement slots, reschedule/cancel propose & confirm, and reconciliation.
- `frontend/src/components/AppointmentManagementCard.tsx` (new) — Compact, mobile-responsive **My Appointments** card with Reschedule (same-doctor preferred + opt-in alternative doctor, side-by-side original vs. replacement review) and Cancel (optional reason + exact appointment review) flows, explicit confirmation buttons, and automatic stale-proposal invalidation on session/patient/context switch.
- `frontend/src/pages/PatientPortalPage.tsx` — Mounted `AppointmentManagementCard` for verified patients.

---

## 4. Transaction & Locking Architecture

- **Atomic Single-Transaction Rescheduling**: Updates the existing `appointments` row in place (never two independent cancel-and-book requests); inserts immutable before/after row into `appointment_modification_events` in the same transaction. If replacement slot fails or conflicts, the entire transaction rolls back and the original appointment remains untouched.
- **Consistent Deterministic Lock Order**: `conversation_sessions` (`FOR UPDATE`) -> `verified_actions` (`FOR UPDATE`) -> `appointments` (`FOR UPDATE`) -> `provider_schedules` (`WHERE id = ANY(...) ORDER BY id ASC FOR UPDATE`).
- **Conflict & Deadlock Handling**: Explicitly catches PostgreSQL `UniqueViolation`, `ExclusionViolation`, `DeadlockDetected`, and `SerializationFailure`, preserving the original appointment and returning HTTP `409` with clear retry guidance. (Note: Consistent locking reduces deadlocks significantly but does not claim to eliminate every cross-service serialization conflict; explicit conflict handling covers remaining cases.)

---

## 5. Authorization Checks

- Requires valid `X-Session-Token` ownership, unlocked clinical state, active `consent_status == 'granted'`, verified `patient_id`, and active authorized `session_patient_contexts` (`authorized_self`, `authorized_representative`, `authorized_guardian`, `authorized_returning`).
- Rejects unverified callers (`403 patient_verification_required`), revoked/declined family contexts (`403 patient_context_unauthorized`), cross-patient appointment access (`403 appointment_unauthorized`), stale `expected_version` (`409 stale_appointment_version`), expired tokens (`410 confirmation_expired`), and spoken/typed `"yes"` without explicit button `confirmation_token`.

---

## 6. Recovery Semantics

- **Immutable History Verification**: `reconcile_modification_operation` verifies committed modifications against `appointment_modification_events WHERE operation_id = %s` FIRST rather than relying solely on `appointments.last_modified_operation_id`.
- **Earlier Op After Later Modification**: Proven in unit tests — when Operation 1 (reschedule, v1 -> v2) loses its response and Operation 2 (cancellation, v2 -> v3) commits afterward, reconciling Operation 1 verifies Operation 1 from immutable event history without replaying Operation 1 or recreating the cancelled appointment.
- **Follow-Up & Reminder Consistency**: Cancelling a linked appointment reverts `patient_followups.status` from `'appointment_booked'` back to `'due'`/`'scheduled'` and suppresses stale `'scheduled'`/`'in_progress'` reminders with `suppression_reason = 'linked_appointment_cancelled'`, without deleting clinician provenance or altering `patient_notification_preferences`.

---

## 7. Genuine Database & Complete Regression Test Results

| Suite / Check | Status | Counts / Notes |
|---|---|---|
| Backend Unit Suite (`DATABASE_URL=""`) | **PASS** | **68 passed, 0 failed, 0 skipped** (up from 64) |
| Frontend Unit Suite (`node --experimental-strip-types --test`) | **PASS** | **39 passed, 0 failed, 0 skipped** |
| TypeScript (`npx.cmd tsc --noEmit` & `tsc -b`) | **PASS** | 0 errors |
| Vite Production Build (`npm.cmd run build`) | **PASS** | Built cleanly (`dist/assets/index-COncpm5P.js`, 973ms) |
| Frontend Production Bundle Secret Scan | **PASS** | `DIST_SECRET_HITS=0` |
| Desktop Browser QA (Playwright + Stateless Mock) | **PASS** | `continuous=True, meter_active=True, transcript_editable=True, zero_errors=True` |
| Simulated Android Mobile QA (Playwright + Stateless Mock) | **PASS** | `continuous=False, zero_mic_contention=True, watchdog_fallback_to_pulse=True, stt_200=True, editable_before_send=True, zero_errors=True` |
| **Live Disposable PostgreSQL 17.12 Transaction Tests (22 scenarios)** | **PASS** | **3 multi-scenario tests / 22 scenarios passed, 0 failed, 0 skipped** (`6.78s`, `test_phase3_modifications_pg_live.py`, real concurrent connections via `ThreadPoolExecutor`) |
| **Physical Device Voice Testing** | **PENDING** | User hardware acceptance pending |

---

## 8. Compatibility & Rollback Findings

- **Old Application Code vs. Expanded `009` Schema**:
  - `appointments.status = 'cancelled'`: Existing `002` partial unique indexes (`WHERE status IN ('confirmed', 'checked_in')`) and availability queries (`LEFT JOIN appointments ... AND a.status IN ('confirmed', 'checked_in')`) already treat `'cancelled'` as a free slot. However, old `StaffAppointmentItem` / frontend views that only styled `'confirmed' | 'checked_in' | 'completed'` will still render `'cancelled'` as plain text (no crash, since `status` is `str`), whereas old `conversation_service.py` if rolled back while a session is in `'CONFIRMING_RESCHEDULE'` or `'CONFIRMING_CANCELLATION'` would fall back to `map_workflow_stage -> "GREETING"` until the session expires or resets.
  - **Safe Non-Destructive Rollback Strategy**: Before rolling back backend code to `fe5f5e6` on a database where `009` was applied, reset any active `CONFIRMING_RESCHEDULE`/`CONFIRMING_CANCELLATION` sessions to `'BOOKED'` (`pending_action = NULL`) and reject their pending `verified_actions`. Do **not** drop `009` columns or `appointment_modification_events` once cancelled/rescheduled rows exist, preserving full audit history.

---

## 9. Remaining Limitations & Readiness for Phase 4

- **Live PostgreSQL 17.12 Concurrency, Recovery & RLS Acceptance**: **COMPLETE (22/22 PASSED)** on isolated disposable `careloop_frontdesk_v2_test`.
- **Cloud Database Migration**: `009_appointment_modifications.sql` has **NOT** been applied to local dev DB or cloud demo DB (`yoiuazoqofwsgnfieefr`) — requires separate explicit approval before production/cloud rollout.
- **Physical Mobile & Desktop Microphone Testing**: Remains **PENDING**.
- **Readiness for Phase 4**: Phase 3 database verification is complete and committed locally on `feature/frontdesk-alignment-v2` (not pushed, not deployed). Ready for Phase 4 upon approval.
