# CareLoop AI — Frontdesk Alignment V2: Phase 7 Report
## Real Evidence-Based Operational Analytics

**Project**: CareLoop AI  
**Team**: Crimson Codex  
**Track**: Cassette Labs — CODERED '26  
**Branch**: `feature/frontdesk-alignment-v2`  
**Previous Checkpoint**: `e2885aa` (Phase 6: Advanced Staff Operations Console)  
**Target Environment**: Local isolated development + disposable local PostgreSQL 17.12 (`127.0.0.1:55432`, `careloop_frontdesk_v2_test`)  
**Remote Push / Cloud DB / Production Deployment**: **NONE** (preserved completely untouched)

---

## 1. Implemented Metrics (All 18 Core Metrics + Automation Effectiveness)

Every metric is derived strictly from verified PostgreSQL records and allowlisted structured operational events:

1. **Total Recorded Conversations** (`conversation_sessions` in authorized clinic scope & IST window).
2. **Total Protected Action Requests** (`COUNT(DISTINCT operation_id)` on `verified_actions`).
3. **Verified Successful Operations** (`COUNT(DISTINCT operation_id) WHERE status = 'verified'`).
4. **Failed & Rejected Operations** (`COUNT(DISTINCT operation_id) WHERE status IN ('failed', 'rejected')`).
5. **Pending & Uncertain Operations** (`COUNT(DISTINCT operation_id) WHERE status IN ('proposed', 'executing', 'uncertain')`, strictly excluded from verified success).
6. **Recovered Operations** (`COUNT(DISTINCT operation_id) WHERE recovery_status = 'recovered'`).
7. **Booking Requests & Verified Booking Conversion** (`action_type = 'book_appointment'`, verified / total unique booking requests).
8. **Verified Rescheduling & Cancellation** (`action_type IN ('reschedule_appointment', 'cancel_appointment') AND status = 'verified'` + `appointments.status` distribution).
9. **Handoff Request Volume & Status Distribution** (`handoff_tickets`).
10. **Staff Acknowledgement & Resolution Latency** (`AVG(acknowledged_at - created_at)` and `AVG(resolved_at - created_at)` with sample counts).
11. **Urgent Handoff SLA Breaches** (`priority IN ('urgent', 'stat') AND (sla_breached = true OR overdue unacknowledged)`).
12. **Callback Request Volume & Completion Rate** (`callback_requests`, completed / total).
13. **Expired Callback Windows** (`status IN ('requested', 'acknowledged', 'in_progress') AND preferred_window_end < now()`).
14. **Laboratory Report Status Distribution** (`lab_reports` grouped by `ordered`, `sample_collected`, `processing`, `ready`, `delayed`, `cancelled`).
15. **Hospital Knowledge Answer & Escalation Volume** (`operational_analytics_events` with `event_category = 'knowledge_query'` broken down by `answered`, `clarification_needed`, `unknown_escalated`, `clinical_safety_blocked`).
16. **Language Usage Distribution** (`en-IN`, `hi-IN`, `kn-IN` from `operational_analytics_events`).
17. **NLU Provider Usage & Fallback Frequency** (`openai`, `gemini`, `deterministic_fallback`, `internal`, etc., plus fallback rate).
18. **Measured Response Latency** (`AVG` and `P95` duration in milliseconds where measured, returning `null` / `"Insufficient data"` when sample count is 0).
19. **Server-Verified Automation Effectiveness (6-way classification)**: `verified_autonomous_completion`, `staff_assisted_completion`, `human_handoff`, `unresolved_request`, `abandoned_or_expired`, and `unclassified` (conversations without handoffs are never blindly assumed successful).

---

## 2. Exact Metric Definitions

All rates use `_safe_rate(numerator, denominator)` returning `null` (rendered as `"Insufficient data"`) whenever denominator = 0:

- **`verified_operation_success_rate`**: `COUNT(DISTINCT operation_id WHERE status='verified') / COUNT(DISTINCT operation_id)`.
- **`verified_booking_conversion_rate`**: `COUNT(DISTINCT operation_id WHERE action_type='book_appointment' AND status='verified') / COUNT(DISTINCT operation_id WHERE action_type='book_appointment')`.
- **`recovery_success_rate`**: `recovered / (recovered + escalated_or_failed)`.
- **`callback_completion_rate`**: `completed_callbacks / total_callbacks_in_window`.
- **`knowledge_answer_rate`**: `knowledge_answered / total_knowledge_queries`.
- **`nlu_fallback_rate`**: `nlu_fallback_events / total_nlu_inference_events`.
- **`verified_autonomous_rate`**: `conversations_with_verified_action_and_zero_handoff_or_callback / total_recorded_conversations`.
- **Time Boundaries**: Reporting window uses `Asia/Kolkata` (`YYYY-MM-DD 00:00:00+05:30` to `23:59:59.999999+05:30`, bounded to max 90 days), converted to UTC for indexed PostgreSQL timestamp queries.

---

## 3. Data Sources & Event Tracking Architecture

- **Authoritative Transactional Tables Reused**: `conversation_sessions`, `verified_actions`, `appointments`, `handoff_tickets`, `callback_requests`, `lab_reports`.
- **Privacy-Preserving Structured Events (`operational_analytics_events`)**:
  - Recorded server-side via [`record_operational_event`](file:///c:/Users/moham/CareLoop-AI/backend/app/services/operational_analytics_service.py) (including automatic instrumentation in [`hospital_knowledge_service.py`](file:///c:/Users/moham/CareLoop-AI/backend/app/services/hospital_knowledge_service.py)).
  - Strictly allowlisted columns: `dedup_key`, `event_category`, `clinic_id`, `session_ref`, `operation_id`, `department`, `language_code`, `provider_id`, `outcome`, `duration_ms`, `is_synthetic`, `is_demo_scenario`, `created_at`.
  - Zero arbitrary free-text columns; `validate_operational_event` rejects phone numbers, emails, and Bearer/JWT tokens (`422`).
  - `ON CONFLICT (dedup_key) DO NOTHING` prevents duplicate event inflation.

---

## 4. Database Migration Summary (`013_operational_analytics.sql`)

Additive migration [`supabase/migrations/013_operational_analytics.sql`](file:///c:/Users/moham/CareLoop-AI/supabase/migrations/013_operational_analytics.sql) (applied ONLY to the isolated disposable PostgreSQL 17.12 database and verified idempotently):
- Creates `public.operational_analytics_events` with CHECK constraints for `event_category`, `session_ref`, `department`, `language_code`, `provider_id`, `outcome`, `duration_ms` (`0..600000`), and `is_synthetic = true`.
- Adds `UNIQUE (dedup_key)` and 4 clinic/category/language/time indexes.
- Enables RLS with supervisor/admin clinic-scoped SELECT policy and executes `REVOKE ALL ON TABLE public.operational_analytics_events FROM anon, authenticated`.
- Documents 90-day synthetic demo retention policy.

---

## 5. Staff Analytics API

- **New Endpoint**: `GET /api/v1/staff/analytics/operational` ([`backend/app/api/v1/staff.py`](file:///c:/Users/moham/CareLoop-AI/backend/app/api/v1/staff.py)), protected by `require_staff_permission("view_analytics")` (Supervisor & Admin only; Receptionists receive `403`; cross-clinic requests receive `403`).
- **Query Filters**: `date_from_ist`, `date_to_ist`, `clinic_id`, `department`, `language_code`, `provider_id`, `include_demo_scenarios`.
- **Backward Compatibility**: Existing Day 3 `GET /api/v1/staff/analytics` endpoint preserved intact.

---

## 6. Dashboard UI Features

Upgraded [`frontend/src/components/staff/StaffAnalyticsPanel.tsx`](file:///c:/Users/moham/CareLoop-AI/frontend/src/components/staff/StaffAnalyticsPanel.tsx) & [`frontend/src/pages/StaffDashboardPage.tsx`](file:///c:/Users/moham/CareLoop-AI/frontend/src/pages/StaffDashboardPage.tsx) using lightweight zero-dependency SVG & horizontal bar charts:
- Synthetic data provenance banner & IST date range/language/provider/demo-record filters.
- 8 KPI summary cards with null-safe `"Insufficient data"` formatting.
- Dual-bar SVG Daily Unique & Verified Protected Operations trend chart (`Asia/Kolkata`).
- 7 distribution bar groups: Server-Verified Automation Effectiveness, Appointment Outcomes, Handoff Lifecycle, Callback Lifecycle, Laboratory Report Statuses, Language Usage, and Hospital Knowledge Outcomes.
- Measured Provider Usage & Latency table (Avg & P95 ms + sample counts).
- Accessible `<details>` disclosure for exact Metric Definitions, sample counts, and Unsupported Metrics.

---

## 7. Privacy & Authorization

- Zero raw transcripts, raw audio, patient names, phone numbers, access codes, passwords, or tokens stored in analytics tables.
- Backend enforces `view_analytics` RBAC (`403` for receptionists) and strict `single_clinic` isolation (`403` on cross-clinic `clinic_id` requests).
- RLS enabled and direct `anon`/`authenticated` privileges revoked on `operational_analytics_events` (verified live in PostgreSQL).

---

## 8. Actual Test Results (Observed)

| Suite | Target | Result |
|---|---|---|
| Backend Unit Suite | `DATABASE_URL="" pytest tests/unit -q` | **80 passed, 0 failed, 0 skipped** (93.23s) |
| Frontend Unit Suite | `node --experimental-strip-types --test tests/*.test.ts` | **39 passed, 0 failed, 0 skipped** (309ms) |
| Isolated PostgreSQL 17.12 Integration (Phases 3–7) | `pytest test_phase3..test_phase7 -v` on `127.0.0.1:55432` | **8 passed (114 scenarios: 22 P3 + 20 P4 + 22 P5 + 25 P6 + 25 P7), 0 failed, 0 skipped** (40.68s) |
| TypeScript Check | `npx.cmd tsc --noEmit` | **PASS** (0 errors) |
| Vite Production Build | `npm.cmd run build` | **PASS** (1.79s) |
| Frontend Bundle Secret Scan | `Select-String dist/assets/*` | **`DIST_SECRET_HITS=0`** |

---

## 9. Sample Measured Synthetic Results (From `run_phase7_demo_scenarios.py` on Isolated PG 17.12)

Observed directly from `test_phase7_operational_analytics_25_scenarios`:
- `total_recorded_conversations` (clinic-scoped): `4` (`5` admin-scoped including `1` expired/abandoned session)
- `total_protected_action_requests`: `8` unique operations (`6` verified, `1` rejected, `1` executing/pending, `1` recovered -> `verified_operation_success_rate = 0.75`, `recovery_success_rate = 1.0`)
- `booking_requests`: `4`, `verified_bookings`: `2` -> `verified_booking_conversion_rate = 0.50`, `verified_reschedules = 1`, `verified_cancellations = 1`
- `handoff_request_volume`: `2`, `avg_handoff_ack_seconds = 120.0s`, `avg_handoff_resolution_seconds = 300.0s`, `urgent_handoff_sla_breaches = 1`
- `callback_request_volume`: `2`, `callback_completed_count = 1` -> `callback_completion_rate = 0.50`, `expired_callback_windows = 1`
- `lab_report_total`: `3` (`ready: 1`, `processing: 1`, `delayed: 1`)
- `knowledge_query_volume`: `3` (`answered: 2`, `unknown_escalated: 1`)
- `nlu_fallback_count`: `1 / 3` (`0.3333`), `openai avg_latency_ms = 210.0 ms`, `gemini dedup verified = 1`

---

## 10. Explicitly Unsupported / Unavailable Metrics (Not Fabricated)

- Hospital cost savings / ROI (not measured in synthetic prototype).
- Receptionist FTE workload reduction (not measured in synthetic prototype).
- Patient satisfaction / CSAT / NPS scores (no survey instrument implemented).
- Live telephony PSTN call drop rate (no telephony trunk connected).
- Hospital HIS / EHR write latency (no external hospital HIS integrated).

---

## 11. Manual Demonstration Procedure (Isolated Local DB Only)

1. Ensure the isolated PostgreSQL 17.12 test server is running via `backend/scripts/local_test_postgres.py`.
2. Execute `pytest tests/integration/test_phase7_analytics_pg_live.py -v` (or call `run_synthetic_analytics_demo(test_dsn, clinic_id, patient_id, staff_id)` from [`backend/scripts/run_phase7_demo_scenarios.py`](file:///c:/Users/moham/CareLoop-AI/backend/scripts/run_phase7_demo_scenarios.py)) against `127.0.0.1:55432/careloop_frontdesk_v2_test`.
3. Sign in to the Staff Dashboard as a **Supervisor** or **Admin** and open the **Analytics** tab to inspect live DB-derived KPIs, SVG trends, distributions, provider latencies, and metric definitions.

---

## 12. Local Checkpoint & Restrictions Confirmed

- Committed locally on `feature/frontdesk-alignment-v2` (`feat(analytics): add evidence-based operational analytics dashboard`).
- No Git push, no Render deployment, no existing local dev or cloud Supabase DB changes, no root `.env` changes, and no Phase 8 implementation.
