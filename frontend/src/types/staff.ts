import type { FollowupItem } from "./api";

export type StaffRole = "receptionist" | "supervisor" | "nurse" | "clinician" | "admin";

export interface StaffProfile {
  user_id: string;
  email: string;
  full_name: string;
  role: StaffRole;
  is_active: boolean;
  clinic_id?: string | null;
  scope_mode: "all_clinics" | "single_clinic";
  allowed_queues?: string[] | null;
  permissions: string[];
}

export interface StaffAuthSession {
  access_token: string;
  refresh_token?: string | null;
  token_type: "bearer";
  expires_in?: number | null;
  expires_at?: string | null;
  staff: StaffProfile;
}

export interface StaffAppointmentItem {
  appointment_id: string;
  operation_id: string;
  patient_id?: string | null;
  patient_mrn: string;
  patient_name: string;
  specialty: string;
  provider_id: string;
  provider_name: string;
  clinic_id: string;
  clinic_name: string;
  schedule_slot_id: string;
  slot_start_utc: string;
  slot_end_utc: string;
  slot_start_ist: string;
  status: string;
  attendance_status?: string;
  consultation_completed_at?: string | null;
  followup_id?: string | null;
  reason: string;
  recovered_by_worker: boolean;
  version?: number;
  reschedule_count?: number;
  rescheduled_at?: string | null;
  cancelled_at?: string | null;
  cancellation_reason?: string | null;
  last_modified_operation_id?: string | null;
  created_at: string;
}

export interface FollowupListResponse {
  items: FollowupItem[];
  total: number;
}

export interface FollowupAnalyticsSummary {
  followups_recommended: number;
  followups_eligible_for_reminders: number;
  due_today_count: number;
  overdue_count: number;
  awaiting_clarification_count: number;
  notifications_created_in_app: number;
  notifications_delivered_by_channel: Record<string, number>;
  followups_rebooked_verified: number;
  followup_consultations_completed: number;
  administrative_intervention_required: number;
  reminder_opt_out_count: number;
  failed_reminder_jobs: number;
  rebooking_rate_denominator: number;
  rebooking_completion_ratio?: number | null;
}

export interface IssuePatientAccessCredentialResponse {
  credential_id: string;
  patient_id: string;
  code_prefix: string;
  access_code: string;
  scope: string;
  expires_at: string;
  prototype_notice: string;
}

export interface ReminderWorkerRunResponse {
  claimed: number;
  sent_in_app: number;
  suppressed: number;
  retried: number;
  escalated: number;
  errors: number;
  duration_ms: number;
}

export interface StaffAppointmentListResponse {
  total: number;
  limit: number;
  offset: number;
  items: StaffAppointmentItem[];
}

export interface StaffRecoveryOperationSummary {
  operation_id: string;
  session_id: string;
  clinic_id?: string | null;
  action_status: string;
  recovery_status: string;
  recovery_eligible: boolean;
  recovery_attempts: number;
  lease_epoch: number;
  locked_by_worker?: string | null;
  locked_until?: string | null;
  next_recovery_at?: string | null;
  last_recovery_attempt_at?: string | null;
  recovery_completed_at?: string | null;
  last_failure_code?: string | null;
  requires_staff_escalation: boolean;
  escalation_reason?: string | null;
  handoff_ticket_id?: string | null;
  resulting_appointment_id?: string | null;
  created_at: string;
}

export interface StaffRecoveryListResponse {
  total: number;
  limit: number;
  offset: number;
  items: StaffRecoveryOperationSummary[];
}

export interface RecoveryAttemptEvent {
  event_id: string;
  actor_type: string;
  actor_id: string;
  action: string;
  previous_state?: string | null;
  new_state?: string | null;
  reason?: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface StaffRecoveryDetailResponse {
  operation: StaffRecoveryOperationSummary;
  appointment?: StaffAppointmentItem | null;
  attempt_history: RecoveryAttemptEvent[];
}

export interface HandoffOwnershipHistoryEntry {
  id: string;
  ticket_id: string;
  previous_owner_id?: string | null;
  new_owner_id?: string | null;
  previous_status?: string | null;
  new_status?: string | null;
  actor_type: string;
  actor_id: string;
  action: string;
  reason?: string | null;
  created_at: string;
}

export interface StaffHandoffTicketItem {
  ticket_id: string;
  session_id: string;
  patient_mrn?: string | null;
  operation_id?: string | null;
  escalation_id?: string | null;
  clinic_id?: string | null;
  reason_code: string;
  priority: "stat" | "urgent" | "normal";
  status: "open" | "acknowledged" | "in_progress" | "resolved";
  destination_queue: string;
  clinical_escalation_active: boolean;
  assigned_staff_id?: string | null;
  assigned_staff_name?: string | null;
  acknowledged_by_staff_id?: string | null;
  resolved_by_staff_id?: string | null;
  ack_sla_due_at?: string | null;
  resolution_sla_due_at?: string | null;
  sla_due_at: string;
  ack_overdue: boolean;
  resolution_overdue: boolean;
  sla_breached: boolean;
  overdue_escalation_level: number;
  escalated_overdue_at?: string | null;
  escalation_reason?: string | null;
  acknowledged_at?: string | null;
  resolved_at?: string | null;
  resolution_notes?: string | null;
  last_progress_note?: string | null;
  summary: string;
  version: number;
  priority_score: number;
  highlight_reasons: string[];
  created_at: string;
  updated_at: string;
}

export interface StaffHandoffListResponse {
  total: number;
  limit: number;
  offset: number;
  items: StaffHandoffTicketItem[];
}

export interface StaffHandoffDetailResponse {
  ticket: StaffHandoffTicketItem;
  ownership_history: HandoffOwnershipHistoryEntry[];
  related_operation?: StaffRecoveryOperationSummary | null;
  related_audit_events: RecoveryAttemptEvent[];
}

export interface StaffWorkloadItem {
  user_id: string;
  full_name: string;
  role: string;
  clinic_id?: string | null;
  is_active: boolean;
  assigned_count: number;
  active_count: number;
  unresolved_count: number;
  overdue_assigned_count: number;
  recently_resolved_count: number;
}

export interface StaffWorkloadResponse {
  scope_mode: string;
  recently_resolved_window_hours: number;
  staff_members: StaffWorkloadItem[];
}

export interface MetricDefinition {
  name: string;
  numerator: string;
  denominator: string;
  eligible_population: string;
  date_field: string;
  notes: string;
}

export interface StaffAnalyticsResponse {
  timezone_display: string;
  date_from?: string | null;
  date_to?: string | null;
  include_synthetic_test_records: boolean;
  verified_bookings: number;
  department_distribution: Record<string, number>;
  pending_recovery_operations: number;
  successfully_recovered_operations: number;
  unresolved_operations: number;
  recovery_success_rate?: number | null;
  avg_recovery_duration_seconds?: number | null;
  attempt_distribution: Record<string, number>;
  failure_categories: Record<string, number>;
  escalation_reasons: Record<string, number>;
  pending_handoffs: number;
  acknowledged_handoffs: number;
  in_progress_handoffs: number;
  resolved_handoffs: number;
  overdue_handoffs: number;
  avg_acknowledgement_duration_seconds?: number | null;
  avg_resolution_duration_seconds?: number | null;
  daily_activity: Array<{ date_ist: string; verified_bookings: number }>;
  metric_definitions: MetricDefinition[];
}

export interface StaffDashboardSummaryResponse {
  staff: StaffProfile;
  verified_bookings: number;
  pending_recoveries: number;
  recovered_operations: number;
  escalated_unresolved_operations: number;
  pending_handoffs: number;
  acknowledged_handoffs: number;
  in_progress_handoffs: number;
  resolved_handoffs: number;
  overdue_handoffs: number;
  sla_policy_summary: {
    ack_sla_minutes?: Record<string, number>;
    resolution_sla_minutes?: Record<string, number>;
    unacknowledged_overdue?: number;
    acknowledged_or_in_progress_overdue?: number;
    total_escalated_overdue?: number;
    note?: string;
  };
}

export interface StaffSlaSummaryResponse {
  ack_sla_minutes: Record<string, number>;
  resolution_sla_minutes: Record<string, number>;
  anchored_to: string;
  unacknowledged_overdue: number;
  acknowledged_or_in_progress_overdue: number;
  total_escalated_overdue: number;
  disclaimer: string;
}

export interface StaffAuditListResponse {
  total: number;
  limit: number;
  offset: number;
  items: RecoveryAttemptEvent[];
}

export interface StaffKnowledgeEntrySummary {
  entry_id: string;
  clinic_id: string;
  clinic_name: string;
  department: string;
  category: string;
  aliases: string[];
  supported_languages: string[];
  source_reference: string;
  version: string;
  review_status: string;
  effective_date: string;
  escalation_destination: string;
  is_synthetic_demo: boolean;
}

export interface StaffKnowledgeCatalogResponse {
  kb_version: string;
  effective_date: string;
  is_synthetic_demo: boolean;
  review_status: string;
  categories: string[];
  clinics: Array<{
    clinic_id: string;
    clinic_key: string;
    clinic_name: string;
    departments: string[];
    is_synthetic_demo: boolean;
  }>;
  total_entries: number;
  entries: StaffKnowledgeEntrySummary[];
}

export interface LabReportStatusEventItem {
  event_id: string;
  report_id: string;
  previous_status?: string | null;
  new_status: string;
  expected_available_at_ist?: string | null;
  reason?: string | null;
  actor_type: string;
  actor_id: string;
  created_at_utc: string;
  created_at_ist: string;
}

export interface StaffLabReportsResponse {
  total: number;
  items: import("./api").LabReportItem[];
}

export interface StaffLabReportDetailResponse {
  report: import("./api").LabReportItem;
  history: LabReportStatusEventItem[];
}

export interface CallbackEventItem {
  event_id: string;
  callback_id: string;
  previous_status?: string | null;
  new_status: string;
  previous_owner_id?: string | null;
  new_owner_id?: string | null;
  actor_type: string;
  actor_id: string;
  action: string;
  notes?: string | null;
  created_at_ist: string;
}

export interface StaffCallbacksResponse {
  total: number;
  overdue_window_count: number;
  items: import("./api").CallbackRequestItem[];
}

export interface StaffCallbackDetailResponse {
  callback: import("./api").CallbackRequestItem;
  history: CallbackEventItem[];
}

export interface UnifiedOperationsOverviewResponse {
  scope_mode: string;
  effective_clinic_id?: string | null;
  refreshed_at_ist: string;
  refresh_mode: string;
  todays_appointments: number;
  upcoming_appointments: number;
  pending_handoffs: number;
  unassigned_handoffs: number;
  overdue_urgent_handoffs: number;
  pending_callbacks: number;
  expired_callback_windows: number;
  pending_lab_reports: number;
}

export interface MonitoredConversationItem {
  session_id: string;
  conversation_reference: string;
  clinic_id?: string | null;
  clinic_name?: string | null;
  preferred_language: string;
  fsm_state: string;
  is_locked_clinical: boolean;
  last_activity_ist: string;
  pending_action_type?: string | null;
  handoff_status?: string | null;
  latest_operation_id?: string | null;
  recovery_status?: string | null;
}

export interface MonitoredConversationListResponse {
  total: number;
  refresh_mode: string;
  privacy_notice: string;
  items: MonitoredConversationItem[];
}

export interface RedactedLedgerEntryItem {
  seq: number;
  event_type: string;
  input_channel: string;
  redacted_summary: string;
  error_code?: string | null;
  created_at_ist: string;
}

export interface MonitoredConversationDetailResponse {
  conversation: MonitoredConversationItem;
  redacted_timeline: RedactedLedgerEntryItem[];
}

export interface UnifiedWorkQueueItem {
  item_kind: "handoff" | "callback";
  item_id: string;
  reference: string;
  clinic_id?: string | null;
  clinic_name?: string | null;
  department_queue: string;
  priority: string;
  status: string;
  assigned_staff_id?: string | null;
  acknowledged: boolean;
  timing_kind: "urgent_handoff_sla" | "callback_window_expiry";
  deadline_ist?: string | null;
  is_overdue: boolean;
  summary: string;
  version: number;
}

export interface UnifiedWorkQueueResponse {
  total: number;
  overdue_handoff_count: number;
  expired_callback_count: number;
  items: UnifiedWorkQueueItem[];
}

export interface KnowledgeAuditEventItem {
  event_id: string;
  revision_id: string;
  entry_key: string;
  version_number: number;
  action: string;
  previous_status?: string | null;
  new_status: string;
  actor_staff_id?: string | null;
  notes?: string | null;
  created_at_ist: string;
}

export interface KnowledgeRevisionItem {
  revision_id: string;
  entry_key: string;
  clinic_id?: string | null;
  clinic_name: string;
  department: string;
  category: string;
  version_number: number;
  status: "draft" | "published" | "archived" | "rejected";
  answers_json: Record<string, string>;
  aliases_json: string[];
  source_reference: string;
  escalation_destination: string;
  review_notes?: string | null;
  created_by_staff_id?: string | null;
  published_by_staff_id?: string | null;
  published_at_ist?: string | null;
  archived_at_ist?: string | null;
  row_version: number;
  is_synthetic: boolean;
  updated_at_ist: string;
}

export interface KnowledgeRevisionListResponse {
  total: number;
  revisions: KnowledgeRevisionItem[];
  audit_events: KnowledgeAuditEventItem[];
}

export interface OperationalMetricDefinition {
  metric_key: string;
  label: string;
  numerator: string;
  denominator: string;
  time_boundary: string;
  inclusion_criteria: string;
  sample_count: number;
}

export interface DailyOperationalTrendPoint {
  date_ist: string;
  total_unique_operations: number;
  verified_operations: number;
  failed_or_rejected_operations: number;
  recovered_operations: number;
}

export interface ProviderPerformanceItem {
  provider_id: string;
  total_events: number;
  success_events: number;
  fallback_or_error_events: number;
  avg_latency_ms?: number | null;
  p95_latency_ms?: number | null;
  latency_sample_count: number;
}

export interface AutomationEffectivenessSummary {
  total_classified_conversations: number;
  verified_autonomous_completion: number;
  staff_assisted_completion: number;
  human_handoff: number;
  unresolved_request: number;
  abandoned_or_expired: number;
  unclassified: number;
  verified_autonomous_rate?: number | null;
  methodology_note: string;
}

export interface OperationalAnalyticsResponse {
  scope_mode: string;
  effective_clinic_id?: string | null;
  date_from_ist: string;
  date_to_ist: string;
  timezone_display: string;
  synthetic_data_notice: string;
  contains_demo_scenarios: boolean;
  refreshed_at_ist: string;
  total_recorded_conversations: number;
  total_protected_action_requests: number;
  verified_successful_operations: number;
  failed_and_rejected_operations: number;
  pending_and_uncertain_operations: number;
  recovered_operations: number;
  verified_operation_success_rate?: number | null;
  recovery_success_rate?: number | null;
  booking_requests: number;
  verified_bookings: number;
  verified_booking_conversion_rate?: number | null;
  verified_reschedules: number;
  verified_cancellations: number;
  appointment_outcome_distribution: Record<string, number>;
  handoff_request_volume: number;
  handoff_status_distribution: Record<string, number>;
  avg_handoff_ack_seconds?: number | null;
  handoff_ack_sample_count: number;
  avg_handoff_resolution_seconds?: number | null;
  handoff_resolution_sample_count: number;
  urgent_handoff_sla_breaches: number;
  callback_request_volume: number;
  callback_completed_count: number;
  callback_completion_rate?: number | null;
  expired_callback_windows: number;
  callback_status_distribution: Record<string, number>;
  lab_report_total: number;
  lab_report_status_distribution: Record<string, number>;
  knowledge_query_volume: number;
  knowledge_answered_count: number;
  knowledge_clarification_count: number;
  knowledge_escalated_count: number;
  knowledge_safety_blocked_count: number;
  knowledge_answer_rate?: number | null;
  language_usage_distribution: Record<string, number>;
  provider_performance: ProviderPerformanceItem[];
  nlu_fallback_count: number;
  nlu_fallback_rate?: number | null;
  overall_avg_response_latency_ms?: number | null;
  overall_p95_response_latency_ms?: number | null;
  latency_sample_count: number;
  automation_effectiveness: AutomationEffectivenessSummary;
  daily_operation_trends: DailyOperationalTrendPoint[];
  metric_definitions: OperationalMetricDefinition[];
  unsupported_metrics: string[];
}

export interface BaselineComparisonItem {
  mechanism: string;
  scenario_id: string;
  careloop_status: string;
  careloop_evidence: string;
  baseline_status: string;
  baseline_evidence: string;
  difference_explanation: string;
}

export interface EvaluationMetricEntry {
  metric_key: string;
  label: string;
  numerator: number;
  denominator: number;
  rate?: number | null;
  notes: string;
}

export interface EvaluationReviewItem {
  review_id: string;
  result_id: string;
  reviewer_staff_id: string;
  review_status: "acknowledged" | "accepted_risk" | "fix_planned" | "verified_fixed";
  review_notes: string;
  created_at_ist: string;
}

export interface EvaluationResultItem {
  result_id: string;
  run_id: string;
  scenario_id: string;
  category: string;
  severity: "critical" | "high" | "medium" | "low";
  is_safety_critical: boolean;
  language_code: string;
  provider_mode: string;
  status: "passed" | "failed" | "skipped" | "blocked" | "manual_pending";
  expected_summary: string;
  actual_summary: string;
  evidence_ref?: string | null;
  failure_reason?: string | null;
  latency_ms?: number | null;
  executed_at_ist: string;
  reviews: EvaluationReviewItem[];
}

export interface EvaluationRunSummary {
  run_id: string;
  library_version: string;
  execution_mode: string;
  system_under_test: string;
  status: string;
  total_scenarios: number;
  passed_count: number;
  failed_count: number;
  skipped_count: number;
  blocked_count: number;
  safety_critical_failures: number;
  metrics: Record<string, unknown>;
  baseline_comparison: BaselineComparisonItem[];
  provider_disclosure: string;
  completed_at_ist: string;
  is_synthetic: boolean;
}

export interface EvaluationRunListResponse {
  total: number;
  synthetic_disclosure: string;
  runs: EvaluationRunSummary[];
}

export interface EvaluationRunDetailResponse {
  run: EvaluationRunSummary;
  category_breakdown: Record<string, Record<string, number>>;
  language_breakdown: Record<string, Record<string, number>>;
  metric_entries: EvaluationMetricEntry[];
  results: EvaluationResultItem[];
}

export type IntegrationCapabilityState =
  | "active"
  | "configured_unverified"
  | "sandbox_only"
  | "not_configured"
  | "unavailable";

export interface IntegrationCapabilityItem {
  integration_key: string;
  label: string;
  category: string;
  status: IntegrationCapabilityState;
  truthful_note: string;
}

export interface IntegrationStatusResponse {
  refreshed_at_ist: string;
  disclosure: string;
  items: IntegrationCapabilityItem[];
}

export type EmailJobStatus =
  | "pending"
  | "processing"
  | "provider_accepted"
  | "delivered"
  | "failed"
  | "suppressed"
  | "uncertain";

export interface EmailNotificationJobItem {
  job_id: string;
  clinic_id?: string | null;
  recipient_type: string;
  recipient_masked: string;
  notification_type: string;
  language_code: string;
  related_operation_id?: string | null;
  related_appointment_id?: string | null;
  scheduled_for_ist: string;
  status: EmailJobStatus;
  provider_name: string;
  provider_message_id?: string | null;
  attempts: number;
  max_attempts: number;
  last_error_code?: string | null;
  last_error_message?: string | null;
  suppression_reason?: string | null;
  delivery_evidence?: Record<string, unknown> | null;
  updated_at_ist: string;
}

export interface StaffEmailNotificationsResponse {
  total: number;
  provider_mode_note: string;
  items: EmailNotificationJobItem[];
}
