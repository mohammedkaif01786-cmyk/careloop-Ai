# CareLoop AI — Frontdesk Alignment V2: Phase 6 Report
## Advanced Staff Operations Console & Versioned Hospital Knowledge Management

**Project**: CareLoop AI  
**Team**: Crimson Codex  
**Track**: Cassette Labs — CODERED '26  
**Branch**: `feature/frontdesk-alignment-v2`  
**Previous Checkpoint**: `31cb6b0` (Phase 5: Intelligent Handoffs, Callbacks & After-Hours Assistance)  
**Target Environment**: Local isolated development + disposable local PostgreSQL 17.12 (`127.0.0.1:55432`, `careloop_frontdesk_v2_test`)  
**Remote Push / Cloud DB / Production Deployment**: **NONE** (strictly preserved untouched)

---

## 1. Executive Summary

Phase 6 transforms the existing CareLoop staff dashboard into a centralized, clinic-scoped **Hospital Operations Console** with live PostgreSQL-derived operational counts, privacy-redacted conversation monitoring, a unified priority work queue, and a versioned, audit-logged hospital knowledge management workflow (`draft -> edit -> explicit confirm publish -> archive -> rollback`).

All 25 Phase 6 acceptance scenarios and all prior Phase 3–5 PostgreSQL transaction suites (89 live PostgreSQL scenarios total), 77 backend unit tests, 39 frontend unit tests, TypeScript checks, Vite production build, and bundle secret scans (`DIST_SECRET_HITS=0`) passed with **0 failures** and **0 skipped tests**.

---

## 2. Database Migration (`012_staff_operations_and_knowledge_management.sql`)

Additive, non-destructive migration [`supabase/migrations/012_staff_operations_and_knowledge_management.sql`](file:///c:/Users/moham/CareLoop-AI/supabase/migrations/012_staff_operations_and_knowledge_management.sql) (applied ONLY to the isolated disposable PostgreSQL 17.12 test database and verified for idempotent repeatability):

- **`public.hospital_knowledge_entries`**:
  - Stores versioned hospital policy/FAQ revisions (`entry_key`, `clinic_id`, `clinic_name`, `department`, `category`, `version_number`, `status` in `draft | published | archived | rejected`, `answers_json`, `aliases_json`, `source_reference`, `escalation_destination`, `review_notes`, `created_by_staff_id`, `published_by_staff_id`, `published_at`, `archived_at`, `row_version`, `is_synthetic CHECK (is_synthetic = true)`).
  - `uq_kb_entry_key_version` enforces unique `(entry_key, version_number)`.
  - Partial unique index `uq_kb_single_published_per_key ON (entry_key) WHERE status = 'published'` guarantees at the database level that **at most one revision per `entry_key` can be `published` concurrently**.
- **`public.hospital_knowledge_audit_events`**:
  - Immutable audit trail recording every `draft_created`, `draft_edited`, `published`, `archived`, and `rolled_back` transition with `actor_staff_id`, `previous_status`, `new_status`, and `notes`.
- **Security**:
  - Row Level Security (RLS) enabled on both tables.
  - `REVOKE ALL ON TABLE ... FROM anon, authenticated` verified live via `has_table_privilege`.

---

## 3. Unified Operations Overview

- **Endpoint**: `GET /api/v1/staff/operations/overview` (gated by `view_operations_overview`).
- **Implementation**: [`get_unified_operations_overview`](file:///c:/Users/moham/CareLoop-AI/backend/app/services/staff_ops_service.py) queries live PostgreSQL tables within the staff member's authorized clinic scope (`single_clinic` or `all_clinics`):
  - Today's appointments & upcoming appointments (`appointments`, Asia/Kolkata day boundary).
  - Pending handoffs, unassigned handoffs, overdue urgent handoffs (`handoff_tickets`).
  - Pending callbacks & expired callback windows (`callback_requests`).
  - Pending laboratory reports (`lab_reports`).
- **Honesty**: Zero fabricated statistics; explicitly reports `refresh_mode = "manual_or_periodic_poll"` and IST snapshot timestamp.

---

## 4. Authorized Conversation Monitoring (Redacted Metadata Only)

- **Endpoints**:
  - `GET /api/v1/staff/conversations` (`view_conversations_metadata`)
  - `GET /api/v1/staff/conversations/{session_id}` (`view_conversations_metadata`)
- **Privacy & Redaction**:
  - Derives clinic association from linked `appointments`, `handoff_tickets`, and `callback_requests` with strict cross-clinic `403` enforcement.
  - Returns minimized operational metadata only: `conversation_reference`, `clinic_name`, `preferred_language`, `fsm_state`, `is_locked_clinical`, `last_activity_ist`, `pending_action_type`, `handoff_status`, `latest_operation_id`, `recovery_status`, and redacted `recovery_ledger_events` summaries.
  - `_redact_sensitive_text` strips phone numbers, emails, synthetic access codes, and Bearer tokens (`[REDACTED]`). Raw transcripts, raw audio, tokens, passwords, and PII are never exposed.
  - Explicitly labeled **Manual / 30s Periodic Poll (Not Real-Time Streaming)** in both API and UI.

---

## 5. Unified Priority Work Queue

- **Endpoint**: `GET /api/v1/staff/operations/work-queue` (`view_handoffs`).
- Combines open `handoff_tickets` and open `callback_requests` in authorized clinic scope with filters for `department_queue`, `priority`, and `assigned_filter` (`assigned` / `unassigned`).
- Preserves distinct timing semantics (`timing_kind`: `urgent_handoff_sla` vs `callback_window_expiry`) and redacts sensitive contact tokens from queue summaries.

---

## 6. Versioned Hospital Knowledge Management & Runtime Safety

- **Endpoints**:
  - `GET /api/v1/staff/knowledge/revisions` (`view_knowledge`)
  - `POST /api/v1/staff/knowledge/drafts` (`edit_knowledge_draft`)
  - `PATCH /api/v1/staff/knowledge/drafts/{revision_id}` (`edit_knowledge_draft`)
  - `POST /api/v1/staff/knowledge/revisions/{revision_id}/publish` (`publish_knowledge`, requires `confirm_publish: true` + `expected_row_version`)
  - `POST /api/v1/staff/knowledge/revisions/{revision_id}/archive` (`archive_knowledge`, requires `expected_row_version`)
  - `POST /api/v1/staff/knowledge/entries/{entry_key}/rollback/{target_version}` (`publish_knowledge`, requires `confirm_publish: true`)
- **Safety & Integrity Controls**:
  - `validate_kb_content_safety` blocks prompt injection (`ignore previous instructions`, `system prompt`), executable scripts (`<script>`, `javascript:`), SQL keywords, clinical safety overrides (`disable clinical safety`, `do not call 112`), and medical dosage/fasting directives (`422`).
  - Published/archived revisions are immutable (`409` on edit attempts).
  - `publish_kb_revision` atomically archives any previously published revision for the same `entry_key` and publishes the target draft under row-level locking + `uq_kb_single_published_per_key`.
  - **Patient Runtime Integration** ([`hospital_knowledge_service.py`](file:///c:/Users/moham/CareLoop-AI/backend/app/services/hospital_knowledge_service.py)): `_build_entry_response` queries `get_published_kb_override(entry["entry_id"])` (returning `None` immediately when DB pool is uninitialized in offline unit tests). Patients receive **only** `published` revisions (`db-vN`); drafts and archived revisions are never served to patients. Clinical safety emergency priority (`112`, `clinical_safety_blocked`) remains strictly ahead of KB retrieval.

---

## 7. Least-Privilege Staff RBAC

- Updated [`backend/app/core/staff_auth.py`](file:///c:/Users/moham/CareLoop-AI/backend/app/core/staff_auth.py):
  - **Receptionist**: `view_operations_overview`, `view_conversations_metadata`, `view_knowledge` (read-only). Denied `edit_knowledge_draft`, `publish_knowledge`, `archive_knowledge` (`403`).
  - **Supervisor & Admin**: Full `edit_knowledge_draft`, `publish_knowledge`, `archive_knowledge` within authorized clinic scope.
- Updated [`frontend/src/utils/staffPermissions.ts`](file:///c:/Users/moham/CareLoop-AI/frontend/src/utils/staffPermissions.ts) and [`frontend/src/pages/StaffDashboardPage.tsx`](file:///c:/Users/moham/CareLoop-AI/frontend/src/pages/StaffDashboardPage.tsx):
  - Added `Conversations` tab (`view_conversations_metadata`).
  - Gated draft creation, Review & Publish / Confirm Publish, Archive, and Rollback UI controls with `hasStaffPermission`.

---

## 8. Files Created & Modified

- **Migration**: `supabase/migrations/012_staff_operations_and_knowledge_management.sql`
- **Backend**:
  - `backend/app/core/staff_auth.py`
  - `backend/app/schemas/staff_ops.py`
  - `backend/app/services/staff_ops_service.py`
  - `backend/app/services/hospital_knowledge_service.py`
  - `backend/app/api/v1/staff.py`
  - `backend/scripts/local_test_postgres.py`
- **Frontend**:
  - `frontend/src/types/staff.ts`
  - `frontend/src/api/staffClient.ts`
  - `frontend/src/utils/staffPermissions.ts`
  - `frontend/src/pages/StaffDashboardPage.tsx`
- **Tests**:
  - `backend/tests/unit/test_phase6_staff_ops_unit.py`
  - `backend/tests/integration/test_phase6_staff_ops_pg_live.py`
  - `frontend/tests/day3_dashboard_and_journey.test.ts`
- **Documentation**: `docs/FRONTDESK_V2_PHASE6_REPORT.md`

---

## 9. Verification Evidence (Actual Observed Results)

| Suite | Command / Target | Result |
|---|---|---|
| Backend Unit Suite | `DATABASE_URL="" pytest tests/unit -q` | **77 passed, 0 failed, 0 skipped** (93.12s) |
| Frontend Unit Suite | `node --experimental-strip-types --test tests/*.test.ts` | **39 passed, 0 failed, 0 skipped** (307ms) |
| Isolated PostgreSQL 17.12 Integration (Phases 3–6) | `pytest test_phase3..test_phase6 -v` on `127.0.0.1:55432` (`careloop_frontdesk_v2_test`) | **7 passed (89 scenarios: 22 P3 + 20 P4 + 22 P5 + 25 P6), 0 failed, 0 skipped** (28.74s) |
| TypeScript Check | `npx.cmd tsc --noEmit` | **PASS** (0 errors) |
| Vite Production Build | `npm.cmd run build` | **PASS** (1.67s) |
| Frontend Bundle Secret Scan | `Select-String dist/assets/*` | **`DIST_SECRET_HITS=0`** |

---

## 10. Scope Boundaries & Remaining Limitations

- **Not Implemented (Deferred)**: Phase 7 historical operational analytics and Phase 8 automated AI evaluation suite were intentionally excluded per plan.
- **No Cloud / Production Changes**: Migration `012` has NOT been applied to the original local development Supabase database or the cloud demo database (`yoiuazoqofwsgnfieefr`). Root `.env`, frozen Round 2 branch/tag (`release/codered-round2`, `codered26-round2-mvp`), `hotfix/mobile-stt`, and Render deployment remain untouched.
- **Refresh Model**: Conversation monitoring and operations overview use honest manual / 30-second periodic polling rather than WebSocket/SSE streaming.
- **Physical Acceptance**: Manual browser walkthrough on deployed/physical devices remains pending until future release approval.
