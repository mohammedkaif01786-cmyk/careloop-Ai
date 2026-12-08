# CareLoop AI — Staff Dashboard Backend API Contract (Implemented Execution 2/3)

**Router Module:** `backend/app/api/v1/staff.py` (`prefix="/api/v1/staff"`)
**Schemas Module:** `backend/app/schemas/staff.py`
**Operations Guide:** [STAFF_OPERATIONS_GUIDE.md](./STAFF_OPERATIONS_GUIDE.md)

> [!IMPORTANT]
> Every protected endpoint requires `Authorization: Bearer <supabase_access_token>` verified via JWKS (`ES256`/`RS256`, cached `PyJWKClient` 300s) **plus** live per-request PostgreSQL `staff_profiles` active check & clinic/queue authorization.

---

## 1. Implemented Endpoints (`/api/v1/staff`)

| Method & Path | Auth / Permission | Query / Body Parameters | Response Schema |
|---|---|---|---|
| `POST /staff/auth/login` | Public (Supabase Auth GoTrue) | `{ email, password }` | `StaffAuthSessionResponse` |
| `POST /staff/auth/refresh` | Public (Supabase Refresh Token) | `{ refresh_token }` | `StaffAuthSessionResponse` |
| `POST /staff/auth/logout` | `require_staff_member` | `{ scope: "local" \| "global" }` | `{ logged_out, scope }` |
| `GET /staff/me` | `require_staff_member` | — | `StaffProfileResponse` |
| `POST /staff/accounts/{user_id}/status` | `manage_staff_status` (Supervisor) | `{ is_active, reason }` | `StaffProfileResponse` |
| `GET /staff/dashboard/summary` | `require_staff_member` | — | `StaffDashboardSummaryResponse` |
| `GET /staff/appointments` | `view_appointments` | `specialty`, `status`, `date_from`, `date_to`, `search`, `limit`, `offset` | `StaffAppointmentListResponse` |
| `GET /staff/appointments/{appointment_id}` | `view_appointments` + clinic scope | — | `StaffAppointmentItem` |
| `GET /staff/recoveries` | `view_recoveries` (Supervisor) | `recovery_status`, `search`, `limit`, `offset` | `StaffRecoveryListResponse` |
| `GET /staff/recoveries/{operation_id}` | `view_recoveries` + clinic scope | — | `StaffRecoveryDetailResponse` |
| `GET /staff/handoffs` | `view_handoffs` + queue/clinic scope | `status`, `priority`, `queue`, `assigned_to_me`, `overdue_only`, `search`, `sort_by` (`smart\|sla_due_at\|created_at\|priority`), `limit`, `offset` | `StaffHandoffListResponse` |
| `GET /staff/handoffs/{ticket_id}` | `view_handoffs` + queue/clinic scope | — | `StaffHandoffDetailResponse` |
| `POST /staff/handoffs/{ticket_id}/acknowledge` | `claim_acknowledge_handoff` | `{ expected_version?, note? }` | `StaffHandoffTicketItem` |
| `POST /staff/handoffs/{ticket_id}/progress` | `manage_owned_handoff` | `{ progress_note, expected_version? }` | `StaffHandoffTicketItem` |
| `POST /staff/handoffs/{ticket_id}/reassign` | `reassign_handoff` (Supervisor) | `{ target_staff_id, reason, expected_version? }` | `StaffHandoffTicketItem` |
| `POST /staff/handoffs/{ticket_id}/resolve` | `resolve_owned_handoff` | `{ resolution_notes, expected_version? }` | `StaffHandoffTicketItem` |
| `POST /staff/handoffs/{ticket_id}/escalate` | `escalate_owned_handoff` | `{ reason, priority, expected_version? }` | `StaffHandoffTicketItem` |
| `GET /staff/sla/summary` | `require_staff_member` | — | `StaffSlaSummaryResponse` |
| `GET /staff/workload` | `view_own_workload` (own vs all clinic) | — | `StaffWorkloadResponse` |
| `GET /staff/analytics` | `view_analytics` (Supervisor) | `date_from`, `date_to`, `include_synthetic_test_records` | `StaffAnalyticsResponse` |
| `GET /staff/audit` | `view_audit_history` (Supervisor) | `entity_type`, `action`, `limit`, `offset` | `StaffAuditListResponse` |

---

## 2. Exact Frontend JSON Response Shapes

- **`StaffProfileResponse`**: `{ user_id, email, full_name, role, is_active, clinic_id, scope_mode, allowed_queues, permissions[] }`
- **`StaffDashboardSummaryResponse`**: `{ staff, verified_bookings, pending_recoveries, recovered_operations, escalated_unresolved_operations, pending_handoffs, acknowledged_handoffs, in_progress_handoffs, resolved_handoffs, overdue_handoffs, sla_policy_summary }`
- **`StaffHandoffTicketItem`**: includes `ticket_id`, `session_id`, `patient_mrn`, `operation_id`, `clinic_id`, `reason_code`, `priority`, `status` (`open|acknowledged|in_progress|resolved`), `destination_queue`, `clinical_escalation_active`, `assigned_staff_id`, `assigned_staff_name`, `acknowledged_by_staff_id`, `resolved_by_staff_id`, `ack_sla_due_at`, `resolution_sla_due_at`, `sla_due_at`, `ack_overdue`, `resolution_overdue`, `sla_breached`, `overdue_escalation_level`, `escalation_reason`, `acknowledged_at`, `resolved_at`, `resolution_notes`, `last_progress_note`, `summary`, `version`, `priority_score`, `highlight_reasons[]`, `created_at`, `updated_at`.
- **`StaffHandoffDetailResponse`**: `{ ticket, ownership_history[], related_operation, related_audit_events[] }`.
- **`StaffAnalyticsResponse`**: includes `verified_bookings`, `department_distribution`, `pending_recovery_operations`, `successfully_recovered_operations`, `unresolved_operations`, `recovery_success_rate` (`null` if empty denominator), `avg_recovery_duration_seconds`, `attempt_distribution`, `failure_categories`, `escalation_reasons`, `pending_handoffs`, `acknowledged_handoffs`, `in_progress_handoffs`, `resolved_handoffs`, `overdue_handoffs`, `avg_acknowledgement_duration_seconds`, `avg_resolution_duration_seconds`, `daily_activity[]`, and `metric_definitions[]`.
- **Error Semantics**: `401` (missing/expired/invalid/alg-downgrade/bad-claim JWT), `403` (not staff / deactivated / missing role permission / cross-clinic IDOR / unauthorized queue), `404` (record not found), `409` (already claimed / invalid transition / stale `expected_version`), `422` (short resolution note/reason), `503` (`SUPABASE_ANON_KEY` unconfigured for `/auth/login`).
