# CareLoop AI — Frontdesk Alignment V2: Phase 5 Completion Report

- **Project**: CareLoop AI (Team Crimson Codex — CODERED '26, Cassette Labs Track)
- **Active Branch**: `feature/frontdesk-alignment-v2`
- **Previous Verified Commit**: `bd2d8d4`
- **Preserved Checkpoints**: `hotfix/mobile-stt` (`d0cf857`), `release/codered-round2` (`51c8893`), frozen tag `codered26-round2-mvp` (`51c8893`)
- **Scope**: Phase 5 — Department-Routed Handoffs, Verified Callbacks & After-Hours Assistance (Phase 6 not started; zero cloud DB migration).

---

## 1. Implemented Capabilities

1. **Deterministic Department-Specific Administrative Routing**: Routes requests deterministically to `reception`, `appointment_assistance`, `billing_insurance`, `diagnostics`, or `clinical_assistance` (asking clarification when ambiguous; never diagnosing symptoms or inferring medical specialties from symptoms).
2. **Verified Callback Requests**: Collects clinic, department queue, reason, synthetic contact phone, explicit `callback_consent_given`, preferred language (`en-IN`/`hi-IN`/`kn-IN`), and validated `Asia/Kolkata` callback window; creates a durable `verified_actions` operation ID, requires explicit button confirmation, enforces `Idempotency-Key` duplicate prevention, independently reads back persistence, supports lost-response reconciliation, and clearly states no live telephone call has been placed.
3. **Accountable Callback Lifecycle & Ownership**: Supports `requested`, `assigned`, `acknowledged`, `in_progress`, `completed`, `unable_to_reach`, and `cancelled`, with strict transition validation, optimistic `version` concurrency protection, supervisor-only takeover (`reassign_handoff`), mandatory staff-recorded `outcome_notes` on completion, immutable `callback_request_events` timeline, and authorized patient cancellation with explicit confirmation.
4. **After-Hours Assistance (Browser-Based, Injectable IST Clock)**: Evaluates `CareLoop Central` and `CareLoop Northside` operating schedules in `Asia/Kolkata`, continues answering approved policy questions when closed, computes the next eligible IST callback window, explicitly states queues are not staffed after hours, and always displays India `112` urgent safety guidance (never tells urgent patients to wait).

---

## 2. Reused Architecture

- Reused `verified_actions`, `idempotency_keys`, `recovery_ledger_events`, `audit_events`, `handoff_tickets` SLA infrastructure, `DestinationQueue` (additively extended), `staff_auth.py` RBAC & `enforce_clinic_scope`, `patient_service.normalize_synthetic_phone`, and `availability_service.IST_TZ`.

---

## 3. Migration & API Changes

### Additive Migration (`supabase/migrations/011_handoff_callback_management.sql` — Isolated Disposable DB Only)
- Expanded `public.verified_actions.action_type` CHECK (preserving all existing values) to include `'request_callback'` and `'cancel_callback'`.
- Added additive `department_queue` and `preferred_language` columns on `public.handoff_tickets`.
- Created `public.callback_requests` (with `callback_consent_given = true`, `is_synthetic = true`, `preferred_window_end > preferred_window_start`, and `outcome_notes` required on `completed` CHECK constraints) and immutable `public.callback_request_events`.
- Enabled RLS and revoked all privileges from `anon` and `authenticated`.

### API Endpoints
- **Patient / Public** (`backend/app/api/v1/callbacks.py`):
  - `GET /api/v1/callbacks/after-hours-status`
  - `GET /api/v1/callbacks`, `POST /api/v1/callbacks/propose`, `POST /api/v1/callbacks/confirm`, `GET /api/v1/callbacks/operations/{operation_id}`, `POST /api/v1/callbacks/{callback_id}/cancel`
- **Staff Callback Board** (`backend/app/api/v1/staff.py`):
  - `GET /api/v1/staff/callbacks`, `GET /api/v1/staff/callbacks/{callback_id}`, `PATCH /api/v1/staff/callbacks/{callback_id}`

### Frontend UI
- `frontend/src/components/CallbackAndSupportCard.tsx` mounted in `PatientPortalPage.tsx` (Request Human Assistance, Request Callback, My Callback Requests, after-hours IST banner, EN/HI/KN).
- `Callbacks` tab added to `StaffDashboardPage.tsx` & `staffPermissions.ts` (`view_handoffs`), displaying department queue & priority filters, overdue callback window counts (explicitly distinguished from urgent handoff SLAs), owner/acknowledgement/completion controls, and immutable timeline.

---

## 4. Authorization, Ownership & SLA Behavior

- Patient callback listing & cancellation strictly verify session/patient ownership and active family context authorization (cross-session/cross-patient access returns `403`).
- Staff Callback Board enforces clinic isolation (`enforce_clinic_scope`), optimistic `version` concurrency (concurrent claims result in exactly 1 winner and `409 stale_callback_version`), and supervisor-only reassignment.
- Callback window expiry (`is_window_overdue`) is explicitly tracked separately from existing urgent handoff SLA deadlines (`ack_sla_due_at` / `resolution_sla_due_at`).
- Clinical safety (`112`) always preempts callback routing without delay or confirmation gates.

---

## 5. Actual Automated Test & Build Results

| Suite / Check | Result | Counts / Details |
|---|---|---|
| Isolated PostgreSQL 17.12 Integration (Phase 3 + 4 + 5) | **PASS** | **6/6 passed (64 scenarios total: 22 Phase 3 + 20 Phase 4 + 22 Phase 5), 0 failed, 0 skipped** (`23.49s`, `careloop_frontdesk_v2_test` on `127.0.0.1:55432`) |
| Backend Unit Suite (`DATABASE_URL=""`) | **PASS** | **74 passed, 0 failed, 0 skipped** (71 existing + 3 new Phase 5) |
| Frontend Unit Suite (`node --experimental-strip-types --test`) | **PASS** | **39 passed, 0 failed, 0 skipped** |
| TypeScript (`npx.cmd tsc --noEmit` & `tsc -b`) | **PASS** | 0 errors |
| Vite Production Build (`npm.cmd run build`) | **PASS** | Built cleanly |
| Production Bundle Secret Scan | **PASS** | `DIST_SECRET_HITS=0` |

---

## 6. Manual Demonstration Steps

1. Open Patient Portal -> **Human Assistance, Callbacks & After-Hours Support** -> click **Request Callback** to view the Asia/Kolkata clinic operating status and next eligible IST window.
2. Select a clinic, department queue (e.g., `Billing & Insurance`), synthetic phone, reason, check consent, click **Review Callback Request**, then **Confirm Callback Request** — confirm verified `SYN-CB-...` reference and no-live-call disclaimer.
3. Click **My Callback Requests** to view status or cancel with explicit confirmation.
4. Type `"I have severe chest pain, please call me back tomorrow"` — confirm India `112` emergency guidance and clinical lock preempt callback routing.
5. Sign in to Staff Dashboard (`/staff`) -> **Callbacks** tab — filter by department/priority, acknowledge, record outcome notes, complete, and inspect the immutable callback timeline.

---

## 7. Remaining Limitations & Local Git Checkpoint

- **No Real Telephony/SMS/Email**: Browser-based callback queue & after-hours assistance only.
- **Cloud / Existing Databases**: Migration `011_handoff_callback_management.sql` has **NOT** been applied to local dev DB or cloud demo DB (`yoiuazoqofwsgnfieefr`). Root `.env` untouched (`2026-12-09T00:23:18.7593592+05:30`).
- **Physical Device Voice Acceptance**: Remains **PENDING**.
- **Local Commit**: Committed locally on `feature/frontdesk-alignment-v2` with `feat(frontdesk): add accountable callbacks and after-hours assistance` (not pushed, not deployed; stopped before Phase 6).
