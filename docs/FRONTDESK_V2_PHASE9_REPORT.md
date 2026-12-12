# CareLoop AI — Revised Phase 9 Report
## Real Brevo Transactional Email & External Integration Readiness

- **Branch:** `feature/frontdesk-alignment-v2`
- **Base Commit:** `eca81b4` (Phase 8 Quality Evaluation)
- **Database Verification Target:** Isolated disposable local PostgreSQL 17.12 (`127.0.0.1:55432`, `careloop_frontdesk_v2_test`, fail-closed guarded by `backend/scripts/local_test_postgres.py`)
- **Preserved Untouched:** Original local development database, Cloud Demo Supabase (`yoiuazoqofwsgnfieefr`), root `.env`, frozen Round 2 release branch/tag (`release/codered-round2`, `codered26-round2-mvp`), `hotfix/mobile-stt`, and Render deployment.

---

## 1. Real Brevo Transactional Email Architecture

### Provider Adapter (`backend/app/integrations/brevo_email_adapter.py`)
- Implements provider-independent `EmailProviderAdapter` protocol with `BrevoEmailAdapter` targeting `POST https://api.brevo.com/v3/smtp/email` via the existing `httpx` dependency.
- Server-side configuration via `backend/app/core/config.py` and `.env.example` placeholders (root `.env` untouched):
  - `EMAIL_PROVIDER`, `EMAIL_ENABLED` (default `false`), `BREVO_API_KEY`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME`, `EMAIL_TEST_MODE` (default `true`), `EMAIL_ALLOWED_RECIPIENTS`, `EMAIL_TIMEOUT_MS`, `PORTAL_BASE_URL`.
- **Truthful Delivery Semantics:**
  - HTTP `200`/`201`/`202` maps to `provider_accepted` (recording Brevo's `messageId`) and is **never** marked confirmed `delivered`.
  - Network/read timeouts map to `uncertain` so the worker reconciles safely without blindly duplicating sends.
  - HTTP `429`/`5xx` maps to retryable `failed` with bounded backoff; `4xx` maps to non-retryable `failed`.
  - `EMAIL_ENABLED=false` or `EMAIL_TEST_MODE=true` with a non-allowlisted address returns `suppressed` without making any outbound HTTP call.

### Durable PostgreSQL Queue & Consent Re-Validation (`supabase/migrations/015_email_notifications.sql` & `backend/app/services/email_notification_service.py`)
- Additive migration `015_email_notifications.sql` (applied ONLY to isolated disposable PostgreSQL 17.12):
  - Extends `patient_notification_preferences` with `appointment_email_opt_in`, `followup_email_opt_in`, `email_verified`, and `representative_contact_email`.
  - Creates `public.email_notification_jobs` (with unique `idempotency_key` and CHECK-constrained statuses `pending`, `processing`, `provider_accepted`, `delivered`, `failed`, `suppressed`, `uncertain`) and `public.email_notification_attempts`.
  - Enables Row Level Security (`ENABLE ROW LEVEL SECURITY`) and revokes all grants from `anon` and `authenticated`.
- **Patient Email Preferences API:** `PATCH /api/v1/sessions/{session_id}/email-preferences` requires an authenticated, consented patient session (`403` otherwise), validates email format (`422` on invalid), supports separate appointment vs. follow-up opt-ins, optional representative contact email, and immediate consent withdrawal that suppresses all pending/uncertain email jobs.
- **Live Consent Re-Validation:** `dispatch_due_email_jobs()` re-checks live patient consent right before calling the provider; if consent was revoked after enqueueing, the job transitions to `suppressed` without sending.
- **Transactional Isolation:** Email dispatch failures or HTTP 500s never roll back or alter a verified appointment record.
- **Obsolete Job Suppression:** Rescheduling or cancelling suppresses stale `appointment_reminder` jobs; follow-up rebooking suppresses stale `revisit_reminder_*` jobs.

### Privacy-Minimized Multilingual Templates (`backend/app/services/email_templates.py`)
- Supports **English (`en-IN`)**, **Hindi (`hi-IN`)**, and **Kannada (`kn-IN`)** across all 7 patient transactional events (`booking_confirmed`, `booking_rescheduled`, `booking_cancelled`, `appointment_reminder`, `revisit_reminder_3d/1d/due`, `lab_report_ready`, `callback_update`) and 4 staff operational alerts (`staff_urgent_handoff`, `staff_callback_assigned`, `staff_sla_overdue`, `staff_supervisor_escalation`).
- Strictly excludes diagnoses, symptoms, laboratory measurements, passwords, and access tokens; directs recipients to the authenticated CareLoop portal link.

### Staff Notifications Console (`GET /api/v1/staff/notifications` & `frontend/src/pages/StaffDashboardPage.tsx`)
- Clinic-scoped (`403` on cross-clinic access), permission-gated (`view_operations_overview`), and strictly returns masked recipients (`aa***@domain`), notification type, related operation/appointment ID, scheduled IST timestamp, provider status, attempt count, suppression/error reason, and Brevo `messageId` evidence.

---

## 2. External Integration Readiness (Modular Adapters)

- **Telephony (`backend/app/integrations/telephony_adapter.py`):** `TelephonyAdapter` & `SandboxTelephonyAdapter` (synthetic call lifecycle only; preserves India `112` clinical safety and explicit confirmation boundaries; does not place real telephone calls).
- **SMS / Generic Sandbox (`backend/app/integrations/notification_adapter.py`):** `NotificationAdapter` & `SandboxNotificationAdapter`.
- **HIS / LIS Boundary (`backend/app/integrations/his_adapter.py`):** `HospitalSystemAdapter` & `CareLoopPostgresHISAdapter` (`hl7_fhir_conformance_tested=False`).
- **External Event Security Guard (`backend/app/integrations/external_event_guard.py`):** Fail-closed HMAC-SHA256 verification, `±300s` replay window, deduplication, and `reconciliation_pending` on timeout.
- **Truthful Integration Status (`GET /api/v1/staff/integrations/status`):** Reports actual capability states (`active`, `configured_unverified`, `sandbox_only`, `not_configured`, `unavailable`) with zero secret exposure.

---

## 3. Observed Automated Verification Results

| Verification Suite | Command / Scope | Observed Result |
|---|---|---|
| Backend Unit Tests | `pytest backend/tests/unit -q` (offline) | **89 passed**, 0 failed |
| Frontend Regression Tests | `node --experimental-strip-types --test ...` | **39 passed**, 0 failed |
| TypeScript Check | `npx.cmd tsc --noEmit` | **PASS** |
| Production Bundle Build | `npm.cmd run build` | **PASS** |
| Frontend Bundle Secret Scan | `dist/assets/*` (`xkeysib-`, `sk-proj-`, `AIzaSy`, `service_role`, `postgresql://`) | **PASS** (`DIST_SECRET_HITS=0`) |
| Isolated PostgreSQL 17.12 Integration (Phase 9) | `test_phase9_email_pg_live.py` (all 12 email scenarios, migration `015`, RLS/grants) | **1 passed** (12/12 scenarios) |
| Isolated PostgreSQL 17.12 Regression (Phases 3–8) | `test_phase3..8_*_pg_live.py` | **9 passed**, 0 failed |

---

## 4. Honest Pending Items (Not Yet Executed)

- **Live Brevo Credentialed Email Send:** Intentionally deferred (`EMAIL_ENABLED=false` by default). Live inbox delivery verification requires configuring `BREVO_API_KEY`, a verified sender domain/address, and an allowlisted test recipient in `EMAIL_ALLOWED_RECIPIENTS` (see `docs/EMAIL_SETUP_GUIDE.md`).
- **Cloud Database Migration `015`:** Not yet applied to the hosted Supabase project (`yoiuazoqofwsgnfieefr`); verified only on isolated local PostgreSQL 17.12.
- **Real PSTN Telephony, Live SMS, and Production HL7/FHIR HIS/LIS:** Remain `sandbox_only` / unconfigured.
