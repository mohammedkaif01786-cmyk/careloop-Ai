# CareLoop AI — Day 3 Fifteen-Pass Comprehensive Engineering Audit

**Branch:** `day3-reliability-v2`  
**Product Principle:** *NO PROMISE WITHOUT PROOF*  
**Team:** Crimson Codex · CODERED 2026 (Cassette Labs Track)

Every pass records actual code, DB, and test evidence inspected—without fabricating defects, hiding failures, or overstating external blockers.

---

## PASS 1 — Architecture & Integration
- **Scope Reviewed**: FastAPI routers (`api/v1/*.py`), services (`recovery_worker.py`, `booking_service.py`, `handoff_service.py`, `staff_handoff_service.py`, `sla_service.py`, `staff_analytics_service.py`, `staff_auth_service.py`), frontend (`PatientPortalPage.tsx`, `StaffDashboardPage.tsx`, `StageActionPanel.tsx`, `VerifiedAppointmentReceipt.tsx`, `RequestJourneyTimeline.tsx`, `requestJourneyModel.ts`).
- **Evidence Inspected**: Full backend service boundary review, `STAFF_DASHBOARD_API_CONTRACT.md`, TypeScript build (`63 modules`).
- **Confirmed Defect (Low/Medium — P2)**:
  1. Duplicated `formatIstDateAndTime` / `formatIstTimeOnly` logic across `StageActionPanel.tsx` and `VerifiedAppointmentReceipt.tsx` caused `TS2304: Cannot find name 'formatIstDateAndTime'` when refactoring.
- **Root Cause**: Formatting helpers were duplicated inline inside React components instead of shared utility module.
- **Correction Performed**: Centralized `formatIstTimeOnly`, `formatIstDateAndTime`, and `formatIstTimestamp` (`Asia/Kolkata` timezone + `DD-MM-YYYY`) inside [requestJourneyModel.ts](../frontend/src/utils/requestJourneyModel.ts) and imported them cleanly in both components.
- **Verification Evidence**: `tsc.cmd --noEmit` exit `0`, Vite build (`✓ 63 modules transformed`), `28/28` frontend tests pass.
- **Remaining Limitations**: None architectural; Uvicorn runs without embedded recovery worker by default (`RECOVERY_WORKER_EMBEDDED_ENABLED=false`) requiring standalone `run_recovery_worker.py`.

## PASS 2 — Git & Environment Safety
- **Scope Reviewed**: Branches, tags, working tree cleanliness, `.env` tracking, migrations `001`–`006`.
- **Evidence Inspected**: `git branch -a`, `git tag -l`, `git log`, root `.env` key check.
- **Confirmed Defects**: None (`0`).
- **Verification Evidence**: `main` (`4ef6b36`), `round2-mvp-candidate` (`4ef6b36`), `round2-mvp-polish` (`9cd4818`), `round2-mvp-polished-candidate` (`9cd4818`), and `day3-reliability` (`e4148fa`) preserved untouched. Migrations `004`, `005`, `006` are purely additive/grant-hardening. `.env` ignored by git.
- **Remaining Limitations**: Root `.env` lacks `SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_ROLE_KEY`.

## PASS 3 — Database Integrity
- **Scope Reviewed**: PostgreSQL schema, foreign keys, unique constraints, exclusion constraints, partial indexes, transactional locks.
- **Evidence Inspected**: `001`–`006` SQL migrations, `pg_tables`, `pg_policies`, `test_supabase_live.py`, `test_day1_verified_booking.py`.
- **Confirmed Defects**: None in Day 3 schema (`verified_actions`, `handoff_tickets`, `handoff_ownership_history`, `audit_events`, `staff_profiles` preserve canonical `operation_id`, `schedule_slot_id`, `uq_active_schedule_slot`, `uq_active_provider_slot`, `excl_patient_overlapping_appointment`, `idx_verified_actions_worker_eligible`).
- **Verification Evidence**: `test_live_migrations_tables_and_constraints_present` and `test_live_duplicate_booking_constraints_enforced_in_postgres` pass against live Supabase PostgreSQL.
- **Remaining Limitations**: Staff analytics date-range and audit queries run across remote pooler connections without partitioning (acceptable for hackathon volume).

## PASS 4 — Recovery Correctness
- **Scope Reviewed**: Case A (reconcile committed), Case B (uncommitted authorized retry), Case C (bounded backoff & escalation), Case D (pre-intent failure exclusion).
- **Evidence Inspected**: `recovery_worker.py` lines 135–1035, `test_day3_recovery_worker_unit.py`, `test_day3_recovery_worker_live.py`.
- **Confirmed Defect (Medium — P1)**: In `recover_single_operation`, when `attempt >= max_attempts` AND `_escalate_operation_fenced` failed (DB escalation outage), the row remained with active `locked_until` (`30s`) instead of explicitly scheduling an immediate clean escalation retry (`_schedule_retry_fenced`), delaying recovery on short-lived outages.
- **Root Cause**: `except Exception:` block after `_escalate_operation_fenced` logged `escalation_db_unavailable` and returned `"error"` without releasing `worker_claim_token`/`locked_until`.
- **Correction Performed**: Added `_schedule_retry_fenced(..., delay_seconds=min(2.0, base_backoff), failure_code="escalation_persistence_failed")` fallback inside `except Exception:` while still returning `"error"` so retry count/metrics and next-sweep reclamation stay immediate and intact.
- **Verification Evidence**: Added `escalation_persistence_failed` unit assertion in `test_day3_recovery_worker_unit.py` + verified `5/5` recovery worker tests pass (`test_day3_recovery_worker_unit.py` + `test_day3_recovery_worker_live.py`).
- **Remaining Limitations**: Requires `run_recovery_worker.py` (or `RECOVERY_WORKER_EMBEDDED_ENABLED=true`) running for autonomous execution.

## PASS 5 — Concurrency & Crash Resistance
- **Scope Reviewed**: `claim_eligible_operations` (`FOR UPDATE SKIP LOCKED`), claim/lease fencing across all 4 worker mutation paths, lock ordering, concurrent manual vs worker reconciliation, crash simulation hooks.
- **Evidence Inspected**: `recovery_worker.py` (`mark_operation_verified_fenced`, `_schedule_retry_fenced`, `_escalate_operation_fenced`, `_execute_case_b_atomic_booking`), `test_day3_recovery_worker_live.py`.
- **Confirmed Defect (High — P1)**: **Expired worker before reclaim vulnerability** — all four fenced mutation boundaries checked `worker_claim_token = %s AND lease_epoch = %s AND status <> 'verified'`, **without** checking `locked_until IS NOT NULL AND locked_until >= now()`. An expired worker paused longer than `lease_seconds` could mutate state **before** another worker reclaimed the operation.
- **Root Cause**: Fencing relied only on epoch increments written upon subsequent reclaim, omitting active lease expiry validation at the mutation boundary.
- **Correction Performed**: Enforced `locked_until IS NOT NULL AND locked_until >= now()` (`db_now` in row-locked `FOR UPDATE` guards) across all four mutation boundaries: `mark_operation_verified_fenced`, `_schedule_retry_fenced`, `_escalate_operation_fenced`, and `_execute_case_b_atomic_booking`.
- **Verification Evidence**: Added explicit pre-reclaim expired lease test in `test_day3_recovery_worker_live.py` confirming `_execute_case_b_atomic_booking` returns `"stale_fenced"` with `0` appointments created, followed by clean healthy worker commit (`1` appointment). Observed `5/5` pass (`53.83 s`).
- **Remaining Limitations**: PostgreSQL server clock (`now()`) is authoritative across workers.

## PASS 6 — Staff Authentication
- **Scope Reviewed**: `staff_auth.py`, `staff_auth_service.py`, `provision_staff.py`, `config.py`.
- **Evidence Inspected**: `.env` key check, live `test_live_supabase_jwks_reachable`, `test_day3_staff_auth_unit.py`, `test_day3_staff_operations_live.py`.
- **Confirmed Defects / Status**:
  1. JWKS (`ES256`/`RS256` asymmetric validation, `alg=none`/`HS256` rejection, `iss`/`aud`/`exp`/`sub` checks, `kid` miss refresh, and live DB `staff_profiles` lookup) is implemented and verified against mocked/test ES256 keypairs and live JWKS endpoint.
  2. **BLOCKED (External Env Config — P0 external blocker for real GoTrue flow)**: `SUPABASE_ANON_KEY` (and `SUPABASE_SERVICE_ROLE_KEY`) are unset in root `.env`. Real Supabase Auth login (`POST /api/v1/staff/auth/login`), refresh, logout, and CLI user provisioning (`provision_staff.py`) cannot be end-to-end verified until configured externally; `/auth/login` truthfully returns `503 supabase_auth_not_configured`.
- **Verification Evidence**: Live JWKS reachable (`200`, EC P-256 `ES256` present); `test_day3_staff_auth_unit.py` + `test_day3_staff_operations_live.py` pass using cryptographic test ES256 keypairs; **no mock auth bypass exists in app routes**.
- **Remaining Limitations**: Genuine GoTrue password login -> live JWT verification remains `BLOCKED` pending `SUPABASE_ANON_KEY` / `SUPABASE_SERVICE_ROLE_KEY`.

## PASS 7 — Authorization & Data Isolation
- **Scope Reviewed**: FastAPI RBAC (`ROLE_PERMISSIONS`), `enforce_clinic_scope`, `enforce_queue_scope`, patient session isolation, PostgreSQL RLS + role privileges.
- **Evidence Inspected**: `verify_rls_and_perf.py` querying `pg_tables`, `pg_policies`, and `information_schema.role_table_grants`.
- **Confirmed Defect (High — P1 Security)**: Direct Data API table grants still left `DELETE, INSERT, UPDATE, TRUNCATE, REFERENCES, TRIGGER` on `clinics`, `providers`, `provider_schedules` for `anon` and `authenticated`, and `TRUNCATE, REFERENCES, TRIGGER` on all operational tables (`appointments`, `patients`, `staff_profiles`, `audit_events`, etc.) for `authenticated` (`TRUNCATE` bypasses PostgreSQL RLS policies).
- **Root Cause**: Early Day 1 migrations granted broad schema defaults and `005` revoked privileges selectively without stripping `TRUNCATE`/writes from schedule catalog tables.
- **Correction Performed**: Created and applied [006_harden_data_api_grants.sql](../supabase/migrations/006_harden_data_api_grants.sql) revoking `INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER` from `anon` and `authenticated` across all public tables.
- **Verification Evidence**: Re-ran `verify_rls_and_perf.py` post-migration: all `14` public tables have `rls=True`; `anon` holds ONLY `SELECT` on `clinics`, `providers`, `provider_schedules`; `authenticated` holds ONLY `SELECT` on the `14` tables.
- **Remaining Limitations**: PostgreSQL `staff_*_select` RLS policies allow `SELECT` for `public.is_active_staff()`, while fine-grained `clinic_id` and `allowed_queues` IDOR isolation is enforced at FastAPI rather than row-level SQL claims.

## PASS 8 — Accountable Handoff
- **Scope Reviewed**: `staff_handoff_service.py`, `handoff_service.py`, `handoff_ownership_history`, optimistic `version` fencing.
- **Evidence Inspected**: Code audit + `test_day3_staff_operations_live.py`.
- **Confirmed Defects**: None.
- **Verification Evidence**: Enforces `open -> acknowledged -> in_progress -> resolved`, `FOR UPDATE` single-winner claim locking (`200`/`409`), `expected_version` stale update `409`, supervisor-only reassignment preserving all prior owners in `handoff_ownership_history`, mandatory `>= 5` char resolution notes, booking/handoff outcome separation, and redaction of internal notes in patient polling.
- **Remaining Limitations**: Queue routing remains demonstration-scoped; no real external hospital ticketing webhook exists.

## PASS 9 — SLA Escalation
- **Scope Reviewed**: `sla_service.py`, integration inside `recovery_worker.run_recovery_sweep`.
- **Evidence Inspected**: `sla_service.py` lines 22–202, `test_day3_staff_operations_live.py` lines 278–290.
- **Confirmed Defects**: None.
- **Verification Evidence**: Anchored in UTC to `handoff_tickets.created_at` (`stat`: `2/15 min`, `urgent`: `10/45 min`, `normal`: `30/180 min`); displays `Asia/Kolkata` countdowns in UI; `FOR UPDATE SKIP LOCKED` + `overdue_escalation_level` prevents duplicate escalations (`sla_2.unack_escalated == 0`); emergency `112` flow executes independently.
- **Remaining Limitations**: SLA targets are administrative demonstration policies, explicitly not clinical response guarantees.

## PASS 10 — Analytics & Operational Intelligence
- **Scope Reviewed**: `staff_analytics_service.py`, `StaffAnalyticsPanel.tsx`, metric definitions, test fixture exclusion.
- **Evidence Inspected**: `staff_analytics_service.py` lines 392–587, `test_day3_staff_operations_live.py` lines 302–327.
- **Confirmed Defect (Medium — P2)**: `include_synthetic_test_records=false` filtered `p.full_name NOT LIKE 'Test Synth %%'` on `appointments`, **but did not filter `Test Synth %` fixtures on `verified_actions` or `handoff_tickets`**, risking metric skew if orphaned test sessions remained.
- **Root Cause**: Exclusion predicate was added only to `appt_clauses`.
- **Correction Performed**: Added matching `NOT EXISTS (... LIKE 'Test Synth %%')` filters to `va_clauses` and `ht_clauses` in `staff_analytics_service.py`.
- **Verification Evidence**: Confirmed empty-scope analytics returns `recovery_success_rate: null` and duration averages `null` (not fake `0%`).
- **Remaining Limitations**: `Test Synth %` naming convention identifies fixtures; seeded demo records (`Arjun Demo`, etc.) intentionally appear when present.

## PASS 11 — Clinical Safety
- **Scope Reviewed**: `clinical_safety.py`, `intake.py`, `conversation_service.py`, `booking_service.py`, `recovery_worker.py`.
- **Evidence Inspected**: Day 2–3 clinical safety unit & integration suites (`test_day2_clinical_safety_live.py`, `test_day2_intake_api_live.py`).
- **Confirmed Defects**: None (`0`).
- **Verification Evidence**: Pre-screens raw utterances before normalization or NLU; locks sessions (`is_locked_clinical=true`) immediately with Indian `112` guidance; preserves previously committed appointments; allows read-only reconciliation while blocking any new mutations (patient or background worker).
- **Remaining Limitations**: Deterministic keyword/post-clause negation rules cannot detect all clinical presentations; hospital governance review mandatory prior to clinical deployment.

## PASS 12 — Multilingual Conversation & Voice
- **Scope Reviewed**: `en-IN`, `hi-IN`, `kn-IN` support, `ur-IN` removal/fallback, `voiceSpeechNormalizer.ts`, `voiceController.ts`, `demographic_parser.py`, `i18n.ts`.
- **Evidence Inspected**: Frontend test suite (`28` tests), `test_day2_multilingual_unit.py`, `test_day2_multilingual_live.py`.
- **Confirmed Defects**: None (`0`).
- **Verification Evidence**: Spoken digit runs, `double`/`triple`, Devanagari/Kannada numerals, `DD-MM-YYYY` date rendering, runtime native TTS voice checking, `phrases-not-supported` guard, and mid-session language switching all verified programmatically in automated suites.
- **Remaining Limitations**: Physical browser mic/speaker, native OS voice output, and noise tolerance remain **`PENDING`** manual hardware testing.

## PASS 13 — Security & Privacy
- **Scope Reviewed**: Frontend Vite bundle, unauthenticated `/staff` UI text, PII in worker/app logs, pre-Gemini redaction, session cleanup on logout.
- **Evidence Inspected**: `StaffDashboardPage.tsx`, bundle scan (`Select-String` on `frontend/dist/assets/*`), `test_day2_privacy_hardening_unit.py`, `test_day3_recovery_worker_unit.py`.
- **Confirmed Defect (Low/Medium — P2)**: Initial `StaffDashboardPage.tsx` login policy notice exposed internal script path (`backend/scripts/provision_staff.py`) and backend env var names (`SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`) in the public JS bundle (`dist/assets/*.js`).
- **Root Cause**: Developer setup guidance was rendered verbatim in unauthenticated UI JSX.
- **Correction Performed**: Replaced line 341–347 notice in `StaffDashboardPage.tsx` with generic operational policy copy.
- **Verification Evidence**: Final Vite bundle scan (`AIza|postgres://|service_role|SUPABASE_SERVICE_ROLE`) returned **`SECRET SCAN CLEAN`** (`0` matches); `staffClient` & `StaffDashboardPage` abort inflight fetches and purge `sessionStorage` + state via epoch bump on logout.
- **Remaining Limitations**: Demonstration credentials reside in browser `sessionStorage` (use `HttpOnly; Secure; SameSite` cookies in production).

## PASS 14 — UI/UX, Accessibility & Performance
- **Scope Reviewed**: CSS breakpoints (`360px`/`768px`/`1280px`/`1440px`), `:focus-visible`, `prefers-reduced-motion`, UUID wrapping, cold/warm API timings, synthetic recovery duration.
- **Evidence Inspected**: `frontend/src/index.css`, `verify_rls_and_perf.py`, Chrome DevTools MCP probe.
- **Confirmed Defect 1 (Low/Medium — P2 CSS)**: `index.css` lacked a `<520px` mobile breakpoint (`360px`) for single-column `.journey-steps`, `.staff-header-bar`, `.receipt-header` wrapping, `overflow-wrap: anywhere` on UUID `<code>`/`.summary-row dd`, and explicit `:focus-visible` outlines.
- **Correction Performed**: Added `@media (max-width: 520px)`, `:focus-visible`, and `overflow-wrap: anywhere` rules in [index.css](../frontend/src/index.css).
- **Confirmed Blocker (External Tooling)**: Live Chrome DevTools Day 3 browser visual inspection **failed to connect** (`DevToolsActivePort` missing / remote debugging not active on host), and Playwright is not installed locally.
- **Measured Performance (After Final Edits, via `TestClient(app)` against live `aws-0-ap-south-1` Supabase PostgreSQL)**:
  - `/api/v1/health` COLD: `715.9 ms` | WARM (`n=5`): `[169.2, 194.2, 157.5, 246.9, 227.8]` (avg `199.1 ms`).
  - `/api/v1/availability` WARM (`n=3`): `[220.2, 188.0, 255.7]` (avg `221.3 ms`).
  - `/api/v1/bookings/propose`: `885.9 ms` | `confirm_and_execute`: `1903.4 ms` | `/sessions/{id}/recover`: `714.5 ms`.
  - **Synthetic Case A Recovery Sweep (`recovered=1`)**: `1341.8 ms`.
  - **Honesty Note**: Multi-query endpoints still span `0.7–2.9 s` (historical tail up to `7.3 s` under heavy cold connect/pool WAN spikes) due to remote `aws-0-ap-south-1` TLS RTT (`~170 ms` per DB round trip); never falsely claim sub-100 ms remote API latency.

## PASS 15 — Critical CODERED Evaluation & Demo Failure Risks
- **Product Differentiation**: Clear *"No promise without proof"* engineering story—every confirmed appointment has an independent post-commit PostgreSQL verification + printable receipt + request journey timeline, background recovery handles lost ACKs without duplicates, and human handoffs are ownership-tracked with dual SLAs.
- **Top Live Demo Failure Risks**:
  1. Unconfigured `SUPABASE_ANON_KEY` blocks live `/staff` login (`503 supabase_auth_not_configured`).
  2. Physical Chrome microphone, native OS HI/KN TTS voices, and network Web Speech interruptions remain **untested on physical hardware**.
  3. Remote Supabase free-tier pooler WAN RTT produces `1–3 s` multi-query turn latency.
  4. Gemini upstream free-tier `429` quota exhaustion triggers deterministic fallback (safe functionally, but less conversational).
- **Remediation Before Judging**: Configure `SUPABASE_ANON_KEY` + provision 1 Supervisor + 1 Receptionist demo account, rehearse `docs/MANUAL_VOICE_ACCEPTANCE.md` on the exact demo laptop, and keep `run_recovery_worker.py` running in Terminal 2 alongside FastAPI + Vite.
