export type WorkflowStage =
  | "GREETING"
  | "CONSENT"
  | "REGISTRATION"
  | "REGISTRATION_CONFIRMATION"
  | "DEPARTMENT_SELECTION"
  | "SLOT_SELECTION"
  | "BOOKING_CONFIRMATION"
  | "VERIFIED_BOOKING"
  | "ESCALATED"
  | "HANDOFF";

export type ClinicalClassification =
  | "administrative_request"
  | "possible_emergency"
  | "clinical_advice_request"
  | "uncertain_clinical_request"
  | "human_assistance_requested"
  | "unclear_administrative_request";

export type TicketDeliveryState =
  | "not_requested"
  | "ticket_created_staff_acknowledgement_pending"
  | "staff_acknowledged"
  | "ticket_resolved"
  | "ticket_persistence_failed";

export interface HealthStatus {
  status: string;
  environment: string;
  db_ok: boolean;
  db_detail: string;
  gemini_configured: boolean;
}

export interface SessionCreateRequest {
  channel: "voice" | "text";
}

export interface SessionCreateResponse {
  session_id: string;
  session_token: string;
  fsm_state: string;
  consent_status: string;
  expires_at: string;
}

export interface ClinicalSafetyStatusSummary {
  is_locked_clinical: boolean;
  emergency_guidance_code?: string | null;
  guidance_message?: string | null;
  latest_escalation_id?: string | null;
  active_handoff_ticket_id?: string | null;
  handoff_delivery_state?: string | null;
  handoff_ticket_status?: string | null;
  destination_queue?: string | null;
}

export interface SessionStatusResponse {
  session_id: string;
  patient_id?: string | null;
  consent_status: string;
  consent_granted_at?: string | null;
  fsm_state: string;
  collected_slots: Record<string, unknown>;
  pending_action?: Record<string, unknown> | null;
  failure_count: number;
  is_locked_clinical: boolean;
  last_checkpoint_seq: number;
  expires_at: string;
  clinical_safety?: ClinicalSafetyStatusSummary | null;
  latest_recovery_operation?: BookingOperationResponse | null;
}

export interface LedgerEventSummary {
  seq: number;
  event_type: string;
  input_channel: string;
  redacted_summary?: string | null;
  error_code?: string | null;
  created_at: string;
}

export interface SessionRecoverResponse {
  session: SessionStatusResponse;
  recent_events: LedgerEventSummary[];
  available_slots?: AvailableSlotItem[];
}

export interface AvailableSlotItem {
  schedule_slot_id: string;
  provider_id: string;
  provider_name: string;
  specialty: string;
  clinic_id: string;
  clinic_name: string;
  clinic_timezone: string;
  slot_start_utc: string;
  slot_end_utc: string;
  slot_start_ist: string;
  slot_end_ist: string;
  display_label_ist: string;
}

export type FamilyRelationship =
  | "self"
  | "mother"
  | "father"
  | "spouse"
  | "brother"
  | "sister"
  | "child"
  | "other";

export interface ActivePatientContextSummary {
  context_id: string;
  session_id: string;
  patient_id?: string | null;
  caller_patient_id?: string | null;
  relationship: FamilyRelationship;
  patient_mode: "new" | "returning" | "authorized_family";
  authorization_status:
    | "pending"
    | "authorized_self"
    | "authorized_representative"
    | "authorized_guardian"
    | "authorized_returning"
    | "revoked"
    | "declined";
  representative_consent_given: boolean;
  minor_guardian_confirmed: boolean;
  display_name?: string | null;
  mrn?: string | null;
  active_request_label?: string | null;
  active_followup_id?: string | null;
}

export interface ConversationAppointmentSummaryItem {
  appointment_id: string;
  operation_id: string;
  patient_id: string;
  patient_name: string;
  relationship: FamilyRelationship;
  provider_id: string;
  provider_name: string;
  specialty: string;
  clinic_id: string;
  clinic_name: string;
  slot_start_utc: string;
  slot_end_utc: string;
  slot_start_ist: string;
  slot_label_ist: string;
  status: string;
  attendance_status: string;
  followup_id?: string | null;
  verified_post_commit: boolean;
}

export interface ConversationAppointmentSummaryResponse {
  session_id: string;
  active_patient_id?: string | null;
  caller_patient_id?: string | null;
  total_verified: number;
  appointments: ConversationAppointmentSummaryItem[];
}

export interface SwitchPatientContextRequest {
  mode: "self_new_booking" | "new_family_member" | "returning_patient";
  relationship: FamilyRelationship;
  representative_consent_given?: boolean | null;
  minor_guardian_confirmed?: boolean | null;
  access_code?: string | null;
  preferred_language?: string;
}

export interface SwitchPatientContextResponse {
  active_context: ActivePatientContextSummary;
  fsm_state: string;
  workflow_stage: WorkflowStage;
  collected_fields: Record<string, unknown>;
  pending_confirmation_cleared: boolean;
  message: string;
}

export interface NotificationPreferenceResponse {
  patient_id: string;
  reminder_consent_status: string;
  consent_recorded_at?: string | null;
  consent_revoked_at?: string | null;
  preferred_channel: string;
  browser_push_opt_in: boolean;
  sms_opt_in: boolean;
  whatsapp_opt_in: boolean;
  email_opt_in: boolean;
  snoozed_until?: string | null;
  channel_availability_note?: string;
}

export interface FollowupItem {
  id: string;
  patient_id: string;
  patient_name: string;
  patient_mrn?: string | null;
  source_appointment_id: string;
  source_consultation_completed_at: string;
  provider_id: string;
  provider_name: string;
  clinic_id: string;
  clinic_name: string;
  specialty: string;
  recorded_by_staff_id: string;
  clinician_instruction_provenance: string;
  instruction_type: "specific_date" | "after_days" | "after_weeks" | "after_months" | "conditional";
  interval_value?: number | null;
  condition_code?: string | null;
  condition_label?: string | null;
  patient_reported_ready: boolean;
  patient_reported_ready_at?: string | null;
  recommended_date_ist?: string | null;
  recommended_date_display?: string | null;
  window_start_ist?: string | null;
  window_end_ist?: string | null;
  status:
    | "awaiting_clarification"
    | "scheduled"
    | "due"
    | "booking_in_progress"
    | "appointment_booked"
    | "completed"
    | "overdue"
    | "withdrawn"
    | "cancelled";
  linked_appointment_id?: string | null;
  linked_operation_id?: string | null;
  requires_staff_intervention: boolean;
  intervention_reason?: string | null;
  preferred_doctor_unavailable: boolean;
  allow_alternative_provider: boolean;
  reminder_consent_status: string;
  pending_reminder_jobs: number;
  sent_notifications: number;
  amended_count: number;
  amendment_reason?: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PatientNotificationItem {
  id: string;
  followup_id: string;
  patient_id: string;
  channel: string;
  delivery_status: string;
  title_en: string;
  title_hi: string;
  title_kn: string;
  body_en: string;
  body_hi: string;
  body_kn: string;
  recommended_date_ist?: string | null;
  recommended_date_display?: string | null;
  followup_status?: string | null;
  specialty?: string | null;
  provider_name?: string | null;
  is_read: boolean;
  read_at?: string | null;
  created_at: string;
}

export interface NotificationInboxResponse {
  patient_id: string;
  unread_count: number;
  notifications: PatientNotificationItem[];
  preferences: NotificationPreferenceResponse;
  followups: FollowupItem[];
}

export interface VerifyReturningPatientResponse {
  verified: boolean;
  active_context: ActivePatientContextSummary;
  fsm_state: string;
  workflow_stage: WorkflowStage;
  appointments: ConversationAppointmentSummaryItem[];
  followups: FollowupItem[];
  message: string;
}

export interface FollowupRebookStartResponse {
  followup: FollowupItem;
  same_doctor_available: boolean;
  slots: AvailableSlotItem[];
  alternative_slots: AvailableSlotItem[];
  availability_notice: string;
  requires_staff_assistance: boolean;
}

export interface BookingOperationResponse {
  operation_id: string;
  status:
    | "proposed"
    | "awaiting_confirmation"
    | "intent_persisted"
    | "executing"
    | "committed_unverified"
    | "verified"
    | "unknown"
    | "rejected"
    | "failed";
  verified_post_commit: boolean;
  appointment_id?: string | null;
  schedule_slot_id?: string | null;
  slot_start_utc?: string | null;
  slot_start_ist?: string | null;
  provider_name?: string | null;
  clinic_name?: string | null;
  recovery_pending: boolean;
  recovery_status?: string | null;
  recovery_attempts?: number;
  next_recovery_at?: string | null;
  requires_staff_escalation?: boolean;
  handoff_ticket_id?: string | null;
  escalation_reason?: string | null;
  message: string;
}

export interface HandoffTicketResult {
  delivery_state: TicketDeliveryState;
  persisted: boolean;
  reused_existing: boolean;
  ticket_id?: string | null;
  session_id: string;
  reason_code?: string | null;
  priority?: "stat" | "urgent" | "normal" | null;
  destination_queue?: string | null;
  ticket_status?: "open" | "acknowledged" | "in_progress" | "resolved" | null;
  sla_due_at?: string | null;
  acknowledged_at?: string | null;
  resolved_at?: string | null;
  staff_acknowledged: boolean;
  error_detail?: string | null;
  status_message: string;
}

export interface SessionStageInfo {
  fsm_state: string;
  workflow_stage: WorkflowStage;
  consent_status: string;
  patient_id?: string | null;
  last_checkpoint_seq: number;
}

export interface PendingConfirmationPayload {
  operation_id: string;
  action_type: "register_patient" | "book_appointment";
  confirmation_token?: string | null;
  expires_at?: string | null;
  summary: Record<string, unknown>;
  confirmation_prompt?: string | null;
}

export interface SafetyStatusSummary {
  classification: ClinicalClassification;
  is_locked_clinical: boolean;
  emergency_guidance_shown: boolean;
  emergency_guidance_code?: string | null;
  guidance_message?: string | null;
}

export interface StructuredRegistrationInput {
  full_name?: string | null;
  dob?: string | null;
  phone?: string | null;
  email?: string | null;
}

export interface KnowledgeClinicSummary {
  clinic_id: string;
  clinic_key: string;
  clinic_name: string;
  departments: string[];
  is_synthetic_demo: boolean;
}

export interface KnowledgeAnswerMetadata {
  status:
    | "answered"
    | "clarification_needed"
    | "clinical_prep_escalated"
    | "patient_specific_restricted"
    | "unknown_escalated"
    | "clinical_safety_blocked";
  entry_id?: string | null;
  clinic_id?: string | null;
  clinic_name?: string | null;
  department?: string | null;
  category?: string | null;
  source_reference?: string | null;
  version: string;
  review_status: string;
  effective_date?: string | null;
  escalation_destination?: string | null;
  is_synthetic_demo: boolean;
  translation_fallback_used: boolean;
  answered_language: string;
  clarification_options?: string[];
}

export interface KnowledgeCategoriesResponse {
  kb_version: string;
  effective_date: string;
  is_synthetic_demo: boolean;
  synthetic_demo_notice: string;
  categories: string[];
  clinics: KnowledgeClinicSummary[];
}

export interface KnowledgeQueryResponse {
  answer: string;
  metadata: KnowledgeAnswerMetadata;
  safety_blocked: boolean;
  emergency_guidance_code?: string | null;
}

export interface EligibleAppointmentItem {
  appointment_id: string;
  operation_id: string;
  patient_id: string;
  clinic_id: string;
  clinic_name: string;
  provider_id: string;
  provider_name: string;
  specialty: string;
  schedule_slot_id: string;
  slot_start_utc: string;
  slot_end_utc: string;
  slot_start_ist: string;
  slot_end_ist: string;
  display_label_ist: string;
  status: string;
  version: number;
  reschedule_count: number;
  rescheduled_at?: string | null;
  cancelled_at?: string | null;
  cancellation_reason?: string | null;
  last_modified_operation_id?: string | null;
  can_reschedule: boolean;
  can_cancel: boolean;
  ineligible_reason?: string | null;
}

export interface AppointmentLookupResponse {
  patient_id: string;
  total: number;
  eligible_count: number;
  policy_notice: string;
  appointments: EligibleAppointmentItem[];
}

export interface ReplacementSlotsResponse {
  appointment_id: string;
  preferred_provider_id: string;
  preferred_provider_name: string;
  specialty: string;
  same_doctor_only: boolean;
  policy_notice: string;
  slots: AvailableSlotItem[];
}

export interface AppointmentModificationSummary {
  action_type: "reschedule_appointment" | "cancel_appointment";
  appointment_id: string;
  patient_id: string;
  expected_version: number;
  original_clinic_name: string;
  original_provider_name: string;
  original_specialty: string;
  original_slot_id: string;
  original_slot_label_ist: string;
  replacement_clinic_name?: string | null;
  replacement_provider_name?: string | null;
  replacement_specialty?: string | null;
  replacement_slot_id?: string | null;
  replacement_slot_label_ist?: string | null;
  reason?: string | null;
  policy_notice: string;
}

export interface AppointmentModificationProposeResponse {
  operation_id: string;
  action_type: "reschedule_appointment" | "cancel_appointment";
  status: "awaiting_confirmation";
  confirmation_token: string;
  expires_at: string;
  summary: AppointmentModificationSummary;
  confirmation_prompt: string;
}

export interface AppointmentModificationOperationResponse {
  operation_id: string;
  action_type: "reschedule_appointment" | "cancel_appointment";
  status: string;
  verified_post_commit: boolean;
  appointment_id?: string | null;
  patient_id?: string | null;
  before_version?: number | null;
  after_version?: number | null;
  before_status?: string | null;
  after_status?: string | null;
  before_slot_label_ist?: string | null;
  after_slot_label_ist?: string | null;
  provider_name?: string | null;
  clinic_name?: string | null;
  cancellation_reason?: string | null;
  recovery_pending: boolean;
  reconciled: boolean;
  message: string;
}

export type LabReportStatus =
  | "ordered"
  | "sample_collected"
  | "processing"
  | "ready"
  | "delayed"
  | "cancelled";

export interface LabReportItem {
  report_id: string;
  report_reference: string;
  patient_id: string;
  patient_name?: string | null;
  patient_mrn?: string | null;
  clinic_id: string;
  clinic_name: string;
  test_name: string;
  collected_at_utc?: string | null;
  collected_at_ist?: string | null;
  status: LabReportStatus;
  expected_available_at_utc?: string | null;
  expected_available_at_ist?: string | null;
  ready_at_utc?: string | null;
  ready_at_ist?: string | null;
  delay_reason?: string | null;
  collection_instructions: string;
  updated_by_staff_id?: string | null;
  version: number;
  is_synthetic: boolean;
  updated_at_utc: string;
  updated_at_ist: string;
}

export interface PatientLabReportsResponse {
  patient_id: string;
  total: number;
  synthetic_demo_notice: string;
  reports: LabReportItem[];
}

export type DepartmentQueueKey =
  | "reception"
  | "appointment_assistance"
  | "billing_insurance"
  | "diagnostics"
  | "clinical_assistance";

export type CallbackStatus =
  | "requested"
  | "assigned"
  | "acknowledged"
  | "in_progress"
  | "completed"
  | "unable_to_reach"
  | "cancelled";

export interface CallbackClinicItem {
  clinic_id: string;
  name: string;
  timezone: string;
}

export interface CallbackClinicsResponse {
  clinics: CallbackClinicItem[];
  is_synthetic_demo: boolean;
}

export interface AfterHoursStatusResponse {
  clinic_id: string;
  clinic_name: string;
  current_time_ist: string;
  is_open: boolean;
  notice: string;
  next_callback_window_start_utc: string;
  next_callback_window_end_utc: string;
  next_callback_window_label_ist: string;
  urgent_safety_notice: string;
  is_synthetic_demo: boolean;
}

export interface CallbackRequestItem {
  callback_id: string;
  callback_reference: string;
  operation_id: string;
  session_id: string;
  patient_id?: string | null;
  patient_name?: string | null;
  clinic_id: string;
  clinic_name: string;
  department_queue: DepartmentQueueKey;
  priority: "normal" | "urgent";
  preferred_language: string;
  reason: string;
  contact_phone_e164: string;
  preferred_window_start_utc: string;
  preferred_window_end_utc: string;
  preferred_window_label_ist: string;
  status: CallbackStatus;
  assigned_staff_id?: string | null;
  acknowledged_at_ist?: string | null;
  completed_at_ist?: string | null;
  cancelled_at_ist?: string | null;
  outcome_notes?: string | null;
  is_window_overdue: boolean;
  version: number;
  is_synthetic: boolean;
  created_at_ist: string;
}

export interface CallbackProposeResponse {
  operation_id: string;
  status: "awaiting_confirmation";
  confirmation_token: string;
  expires_at: string;
  summary: {
    clinic_id: string;
    clinic_name: string;
    department_queue: DepartmentQueueKey;
    reason: string;
    contact_phone_e164: string;
    preferred_language: string;
    preferred_window_label_ist: string;
    priority: "normal" | "urgent";
    disclaimer: string;
  };
  confirmation_prompt: string;
}

export interface CallbackOperationResponse {
  operation_id: string;
  status: string;
  verified_post_commit: boolean;
  callback?: CallbackRequestItem | null;
  recovery_pending: boolean;
  reconciled: boolean;
  message: string;
}

export interface PatientCallbacksResponse {
  total: number;
  disclaimer: string;
  callbacks: CallbackRequestItem[];
}

export interface ConversationTurnRequest {
  session_id: string;
  message: string;
  input_channel: "voice" | "text";
  preferred_language?: string;
  selected_schedule_slot_id?: string | null;
  confirmation_token?: string | null;
  confirm_decision?: "confirm" | "reject" | null;
  registration_data?: StructuredRegistrationInput | null;
  followup_id?: string | null;
  clinic_id?: string | null;
}

export interface ConversationTurnResponse {
  assistant_message: string;
  session_state: SessionStageInfo;
  collected_fields: Record<string, unknown>;
  missing_fields: string[];
  available_slots: AvailableSlotItem[];
  pending_confirmation?: PendingConfirmationPayload | null;
  permitted_next_action: string;
  safety_status: SafetyStatusSummary;
  handoff_status?: HandoffTicketResult | null;
  booking_verification_status?: BookingOperationResponse | null;
  recovery_pending: boolean;
  nlu_status: string;
  response_language?: string;
  active_context?: ActivePatientContextSummary | null;
  session_appointments?: ConversationAppointmentSummaryItem[];
  synthetic_access_code?: string | null;
  knowledge_answer?: KnowledgeAnswerMetadata | null;
}

export interface EmergencyGuidanceAlert {
  code: string;
  message: string;
  scopeNotice?: string;
}

export interface ChatTranscriptEntry {
  id: string;
  role: "patient" | "assistant" | "system";
  text: string;
  timestamp: string;
  httpStatus?: number;
  workflowStage?: WorkflowStage;
  nluStatus?: string;
}

export type VoiceProviderMode = "auto" | "browser";

export interface VoiceCapabilitiesResponse {
  smallest_configured: boolean;
  smallest_tts_available: boolean;
  smallest_stt_available: boolean;
  tts_model: string;
  stt_model: string;
  supported_languages: string[];
  voices: Record<string, string>;
  stt_requires_consent: boolean;
  fallback_provider: string;
  cooldown_active: boolean;
}

export interface VoiceSttResponse {
  transcript: string;
  language: string;
  provider: string;
  model: string;
  latency_ms: number;
  safety_classification: string;
  requires_emergency_112: boolean;
}
