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

export interface ConversationTurnRequest {
  session_id: string;
  message: string;
  input_channel: "voice" | "text";
  preferred_language?: string;
  selected_schedule_slot_id?: string | null;
  confirmation_token?: string | null;
  confirm_decision?: "confirm" | "reject" | null;
  registration_data?: StructuredRegistrationInput | null;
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
