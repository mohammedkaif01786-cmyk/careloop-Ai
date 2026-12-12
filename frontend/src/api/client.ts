import type {
  ActivePatientContextSummary,
  AfterHoursStatusResponse,
  AppointmentLookupResponse,
  AppointmentModificationOperationResponse,
  AppointmentModificationProposeResponse,
  BookingOperationResponse,
  CallbackClinicsResponse,
  CallbackOperationResponse,
  CallbackProposeResponse,
  CallbackRequestItem,
  DepartmentQueueKey,
  PatientCallbacksResponse,
  ReplacementSlotsResponse,
  ConversationAppointmentSummaryResponse,
  ConversationTurnRequest,
  ConversationTurnResponse,
  EmergencyGuidanceAlert,
  FollowupItem,
  FollowupRebookStartResponse,
  HealthStatus,
  KnowledgeCategoriesResponse,
  KnowledgeQueryResponse,
  NotificationInboxResponse,
  NotificationPreferenceResponse,
  PatientLabReportsResponse,
  PatientNotificationItem,
  SessionCreateRequest,
  SessionCreateResponse,
  SessionRecoverResponse,
  SessionStatusResponse,
  SwitchPatientContextRequest,
  SwitchPatientContextResponse,
  VerifyReturningPatientResponse,
  VoiceCapabilitiesResponse,
  VoiceSttResponse,
} from "../types/api";

const ENV_BASE = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE_URL?.trim();
const IS_LOCAL_HOST =
  typeof window === "undefined" ||
  window.location.hostname === "127.0.0.1" ||
  window.location.hostname === "localhost";

export const API_BASE_URL = (
  ENV_BASE && ENV_BASE.length > 0
    ? ENV_BASE
    : IS_LOCAL_HOST
    ? "http://127.0.0.1:8000/api/v1"
    : "/api/v1"
).replace(/\/+$/, "");

export class ApiClientError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly emergencyGuidance: EmergencyGuidanceAlert | null;
  readonly rawDetail: unknown;

  constructor(
    message: string,
    status: number,
    errorCode: string,
    emergencyGuidance: EmergencyGuidanceAlert | null = null,
    rawDetail: unknown = null,
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.errorCode = errorCode;
    this.emergencyGuidance = emergencyGuidance;
    this.rawDetail = rawDetail;
  }
}

function extractEmergencyFromDetail(detail: unknown): EmergencyGuidanceAlert | null {
  if (!detail || typeof detail !== "object") return null;
  const record = detail as Record<string, unknown>;
  if (record.emergency_guidance_shown === true || record.emergency_guidance_code) {
    return {
      code: String(record.emergency_guidance_code ?? "112"),
      message: String(
        record.emergency_guidance ??
          "Possible medical emergency detected. Call 112 immediately or go to the nearest emergency department.",
      ),
      scopeNotice: typeof record.scope_notice === "string" ? record.scope_notice : undefined,
    };
  }
  return null;
}

function formatHttpErrorMessage(status: number, detail: unknown): { code: string; message: string } {
  if (detail && typeof detail === "object") {
    const obj = detail as Record<string, unknown>;
    const code = typeof obj.error === "string" ? obj.error : `http_${status}`;
    if (typeof obj.message === "string") {
      return { code, message: obj.message };
    }
    if (Array.isArray(obj)) {
      const joined = obj
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as Record<string, unknown>).msg)
            : JSON.stringify(item),
        )
        .join("; ");
      return { code: "validation_error", message: joined || `Validation error (${status})` };
    }
  }
  if (typeof detail === "string" && detail.trim()) {
    return { code: `http_${status}`, message: detail };
  }

  switch (status) {
    case 400:
      return { code: "bad_request", message: "Request rejected (missing Idempotency-Key or invalid parameters)." };
    case 401:
      return {
        code: "unauthorized",
        message: "Session credentials are invalid or expired. Please start a new session or provide your token.",
      };
    case 409:
      return {
        code: "conflict",
        message: "Session state conflict or modified Idempotency-Key reuse detected. Recovering latest state is recommended.",
      };
    case 410:
      return {
        code: "confirmation_expired",
        message: "This confirmation token has expired. Please select a slot again to create a fresh proposal.",
      };
    case 413:
      return { code: "payload_too_large", message: "Request exceeds the 16 KB security limit." };
    case 422:
      return {
        code: "validation_error",
        message: "Input validation failed (check message length <= 1000 characters and field formats).",
      };
    case 503:
      return {
        code: "service_unavailable",
        message: "Hospital database temporarily unavailable; request safely failed closed.",
      };
    default:
      return { code: `http_${status}`, message: `Unexpected server error (HTTP ${status}).` };
  }
}

async function parseJsonSafe(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function buildRequestJsonHeaders(init: RequestInit): Headers {
  const headers = new Headers(init.headers);
  if (typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
): Promise<{ status: number; data: T }> {
  const headers = buildRequestJsonHeaders(init);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers,
    });
  } catch (err) {
    throw new ApiClientError(
      err instanceof Error
        ? `Network error contacting CareLoop API: ${err.message}`
        : "Network error contacting CareLoop API.",
      0,
      "network_error",
    );
  }

  const body = await parseJsonSafe(response);
  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in (body as Record<string, unknown>)
        ? (body as Record<string, unknown>).detail
        : body;
    const emergency = extractEmergencyFromDetail(detail);
    const parsed = formatHttpErrorMessage(response.status, detail);
    throw new ApiClientError(parsed.message, response.status, parsed.code, emergency, detail);
  }

  return { status: response.status, data: body as T };
}

export const careloopApi = {
  async getHealth(): Promise<HealthStatus> {
    const { data } = await requestJson<HealthStatus>("/health", { method: "GET" });
    return data;
  },

  async createSession(channel: SessionCreateRequest["channel"] = "text"): Promise<SessionCreateResponse> {
    const { data } = await requestJson<SessionCreateResponse>("/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channel }),
    });
    return data;
  },

  async getSessionStatus(sessionId: string, sessionToken: string): Promise<SessionStatusResponse> {
    const { data } = await requestJson<SessionStatusResponse>(`/sessions/${sessionId}`, {
      method: "GET",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async recoverSession(sessionId: string, sessionToken: string): Promise<SessionRecoverResponse> {
    const { data } = await requestJson<SessionRecoverResponse>(`/sessions/${sessionId}/recover`, {
      method: "GET",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async sendConversationTurn(
    payload: ConversationTurnRequest,
    sessionToken: string,
    idempotencyKey: string,
  ): Promise<{ httpStatus: number; data: ConversationTurnResponse }> {
    const { status, data } = await requestJson<ConversationTurnResponse>("/conversation/turn", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": sessionToken,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify(payload),
    });
    return { httpStatus: status, data };
  },

  async getBookingOperationStatus(
    operationId: string,
    sessionId: string,
    sessionToken: string,
  ): Promise<BookingOperationResponse> {
    const query = new URLSearchParams({ session_id: sessionId });
    const { data } = await requestJson<BookingOperationResponse>(
      `/bookings/operations/${operationId}?${query.toString()}`,
      {
        method: "GET",
        headers: { "X-Session-Token": sessionToken },
      },
    );
    return data;
  },

  async getVoiceCapabilities(): Promise<VoiceCapabilitiesResponse> {
    const { data } = await requestJson<VoiceCapabilitiesResponse>("/voice/capabilities", {
      method: "GET",
    });
    return data;
  },

  async synthesizeSpeechAudio(
    params: { session_id: string; text: string; locale: string; speed: number },
    sessionToken: string,
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; voiceId: string | null }> {
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/voice/tts`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Session-Token": sessionToken,
        },
        body: JSON.stringify(params),
        signal,
      });
    } catch (err) {
      throw new ApiClientError(
        err instanceof Error ? err.message : "Voice synthesis network error.",
        0,
        "network_error",
      );
    }
    if (!response.ok) {
      const body = await parseJsonSafe(response);
      const detail =
        body && typeof body === "object" && "detail" in (body as Record<string, unknown>)
          ? (body as Record<string, unknown>).detail
          : body;
      const parsed = formatHttpErrorMessage(response.status, detail);
      throw new ApiClientError(parsed.message, response.status, parsed.code, undefined, detail);
    }
    const blob = await response.blob();
    return { blob, voiceId: response.headers.get("X-Voice-Id") };
  },

  async transcribePulseAudio(
    params: { session_id: string; locale: string; audioBlob: Blob },
    sessionToken: string,
    signal?: AbortSignal,
  ): Promise<VoiceSttResponse> {
    const query = new URLSearchParams({
      session_id: params.session_id,
      locale: params.locale,
    });
    const res = await fetch(`${API_BASE_URL}/voice/stt?${query.toString()}`, {
      method: "POST",
      headers: {
        "X-Session-Token": sessionToken,
        "Content-Type": params.audioBlob.type || "audio/wav",
      },
      body: params.audioBlob,
      signal,
    });
    const body = await parseJsonSafe(res);
    if (!res.ok) {
      const detail =
        body && typeof body === "object" && "detail" in (body as Record<string, unknown>)
          ? (body as Record<string, unknown>).detail
          : body;
      const parsed = formatHttpErrorMessage(res.status, detail);
      throw new ApiClientError(parsed.message, res.status, parsed.code, undefined, detail);
    }
    return body as VoiceSttResponse;
  },

  async getActiveContext(
    sessionId: string,
    sessionToken: string,
  ): Promise<ActivePatientContextSummary> {
    const { data } = await requestJson<ActivePatientContextSummary>(
      `/sessions/${sessionId}/contexts/active`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async switchPatientContext(
    sessionId: string,
    payload: SwitchPatientContextRequest,
    sessionToken: string,
  ): Promise<SwitchPatientContextResponse> {
    const { data } = await requestJson<SwitchPatientContextResponse>(
      `/sessions/${sessionId}/contexts/switch`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Session-Token": sessionToken,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async verifyReturningPatient(
    sessionId: string,
    payload: {
      access_code: string;
      relationship?: string;
      representative_consent_given?: boolean;
      minor_guardian_confirmed?: boolean;
    },
    sessionToken: string,
  ): Promise<VerifyReturningPatientResponse> {
    const { data } = await requestJson<VerifyReturningPatientResponse>(
      `/sessions/${sessionId}/returning/verify`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Session-Token": sessionToken,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async getSessionAppointments(
    sessionId: string,
    sessionToken: string,
  ): Promise<ConversationAppointmentSummaryResponse> {
    const { data } = await requestJson<ConversationAppointmentSummaryResponse>(
      `/sessions/${sessionId}/appointments`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async endConversation(sessionId: string, sessionToken: string): Promise<{ closed: boolean }> {
    const { data } = await requestJson<{ closed: boolean }>(`/sessions/${sessionId}/end`, {
      method: "POST",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async getNotificationInbox(
    sessionId: string,
    sessionToken: string,
  ): Promise<NotificationInboxResponse> {
    const { data } = await requestJson<NotificationInboxResponse>(
      `/sessions/${sessionId}/notifications`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async markNotificationRead(
    sessionId: string,
    notificationId: string,
    sessionToken: string,
  ): Promise<PatientNotificationItem> {
    const { data } = await requestJson<PatientNotificationItem>(
      `/sessions/${sessionId}/notifications/${notificationId}/read`,
      { method: "POST", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async updateNotificationPreferences(
    sessionId: string,
    payload: {
      consent_action: "grant" | "decline" | "revoke";
      preferred_channel?: string;
      browser_push_opt_in?: boolean;
    },
    sessionToken: string,
  ): Promise<NotificationPreferenceResponse> {
    const { data } = await requestJson<NotificationPreferenceResponse>(
      `/sessions/${sessionId}/notifications/preferences`,
      {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-Session-Token": sessionToken,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async updateEmailPreferences(
    sessionId: string,
    payload: {
      email?: string | null;
      appointment_email_opt_in?: boolean;
      followup_email_opt_in?: boolean;
      representative_contact_email?: string | null;
      withdraw_all_email_consent?: boolean;
    },
    sessionToken: string,
  ): Promise<{
    patient_id: string;
    email_masked?: string | null;
    appointment_email_opt_in: boolean;
    followup_email_opt_in: boolean;
    representative_email_masked?: string | null;
    suppressed_pending_jobs: number;
  }> {
    const { data } = await requestJson<{
      patient_id: string;
      email_masked?: string | null;
      appointment_email_opt_in: boolean;
      followup_email_opt_in: boolean;
      representative_email_masked?: string | null;
      suppressed_pending_jobs: number;
    }>(`/sessions/${sessionId}/email-preferences`, {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": sessionToken,
      },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async snoozeReminders(
    sessionId: string,
    snoozeHours: number,
    sessionToken: string,
  ): Promise<NotificationPreferenceResponse> {
    const { data } = await requestJson<NotificationPreferenceResponse>(
      `/sessions/${sessionId}/notifications/snooze`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Session-Token": sessionToken,
        },
        body: JSON.stringify({ snooze_hours: snoozeHours }),
      },
    );
    return data;
  },

  async startFollowupRebooking(
    sessionId: string,
    followupId: string,
    sessionToken: string,
  ): Promise<FollowupRebookStartResponse> {
    const { data } = await requestJson<FollowupRebookStartResponse>(
      `/sessions/${sessionId}/followups/${followupId}/rebook`,
      { method: "POST", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async reportConditionalFollowupReady(
    sessionId: string,
    followupId: string,
    sessionToken: string,
  ): Promise<FollowupItem> {
    const { data } = await requestJson<FollowupItem>(
      `/sessions/${sessionId}/followups/${followupId}/ready`,
      { method: "POST", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async getKnowledgeCategories(): Promise<KnowledgeCategoriesResponse> {
    const { data } = await requestJson<KnowledgeCategoriesResponse>("/knowledge/categories", {
      method: "GET",
    });
    return data;
  },

  async queryHospitalKnowledge(payload: {
    query: string;
    clinic_id?: string | null;
    preferred_language?: string;
  }): Promise<KnowledgeQueryResponse> {
    const { data } = await requestJson<KnowledgeQueryResponse>("/knowledge/query", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return data;
  },

  async listAuthorizedAppointments(
    sessionId: string,
    sessionToken: string,
  ): Promise<AppointmentLookupResponse> {
    const { data } = await requestJson<AppointmentLookupResponse>(
      `/bookings/appointments?session_id=${encodeURIComponent(sessionId)}`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async listReplacementSlots(
    sessionId: string,
    appointmentId: string,
    sessionToken: string,
    allowAlternativeProvider = false,
  ): Promise<ReplacementSlotsResponse> {
    const q = new URLSearchParams({
      session_id: sessionId,
      allow_alternative_provider: String(allowAlternativeProvider),
    });
    const { data } = await requestJson<ReplacementSlotsResponse>(
      `/bookings/appointments/${encodeURIComponent(appointmentId)}/replacement-slots?${q.toString()}`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async proposeReschedule(
    payload: {
      session_id: string;
      appointment_id: string;
      replacement_schedule_slot_id: string;
      expected_version: number;
      allow_alternative_provider?: boolean;
      reason?: string | null;
    },
    sessionToken: string,
  ): Promise<AppointmentModificationProposeResponse> {
    const { data } = await requestJson<AppointmentModificationProposeResponse>(
      "/bookings/reschedule/propose",
      {
        method: "POST",
        headers: { "X-Session-Token": sessionToken },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async confirmReschedule(
    payload: {
      session_id: string;
      confirmation_token: string;
      decision: "confirm" | "reject";
    },
    sessionToken: string,
    idempotencyKey: string,
  ): Promise<AppointmentModificationOperationResponse> {
    const { data } = await requestJson<AppointmentModificationOperationResponse>(
      "/bookings/reschedule/confirm",
      {
        method: "POST",
        headers: {
          "X-Session-Token": sessionToken,
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async proposeCancellation(
    payload: {
      session_id: string;
      appointment_id: string;
      expected_version: number;
      cancellation_reason?: string | null;
    },
    sessionToken: string,
  ): Promise<AppointmentModificationProposeResponse> {
    const { data } = await requestJson<AppointmentModificationProposeResponse>(
      "/bookings/cancel/propose",
      {
        method: "POST",
        headers: { "X-Session-Token": sessionToken },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async confirmCancellation(
    payload: {
      session_id: string;
      confirmation_token: string;
      decision: "confirm" | "reject";
    },
    sessionToken: string,
    idempotencyKey: string,
  ): Promise<AppointmentModificationOperationResponse> {
    const { data } = await requestJson<AppointmentModificationOperationResponse>(
      "/bookings/cancel/confirm",
      {
        method: "POST",
        headers: {
          "X-Session-Token": sessionToken,
          "Idempotency-Key": idempotencyKey,
        },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },

  async reconcileModification(
    sessionId: string,
    operationId: string,
    sessionToken: string,
  ): Promise<AppointmentModificationOperationResponse> {
    const { data } = await requestJson<AppointmentModificationOperationResponse>(
      `/bookings/modifications/${encodeURIComponent(operationId)}?session_id=${encodeURIComponent(sessionId)}`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async listMyLabReports(
    sessionId: string,
    sessionToken: string,
    preferredLanguage = "en-IN",
  ): Promise<PatientLabReportsResponse> {
    const q = new URLSearchParams({
      session_id: sessionId,
      preferred_language: preferredLanguage,
    });
    const { data } = await requestJson<PatientLabReportsResponse>(`/lab-reports?${q.toString()}`, {
      method: "GET",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async listCallbackClinics(): Promise<CallbackClinicsResponse> {
    const { data } = await requestJson<CallbackClinicsResponse>("/callbacks/clinics", {
      method: "GET",
    });
    return data;
  },

  async getAfterHoursStatus(
    clinicId: string,
    preferredLanguage = "en-IN",
  ): Promise<AfterHoursStatusResponse> {
    const q = new URLSearchParams({ clinic_id: clinicId, preferred_language: preferredLanguage });
    const { data } = await requestJson<AfterHoursStatusResponse>(
      `/callbacks/after-hours-status?${q.toString()}`,
      { method: "GET" },
    );
    return data;
  },

  async listMyCallbacks(sessionId: string, sessionToken: string): Promise<PatientCallbacksResponse> {
    const { data } = await requestJson<PatientCallbacksResponse>(
      `/callbacks?session_id=${encodeURIComponent(sessionId)}`,
      { method: "GET", headers: { "X-Session-Token": sessionToken } },
    );
    return data;
  },

  async proposeCallback(
    payload: {
      session_id: string;
      clinic_id: string;
      department_queue: DepartmentQueueKey;
      reason: string;
      contact_phone: string;
      callback_consent_given: boolean;
      preferred_window_start: string;
      preferred_window_end: string;
      preferred_language?: string;
      priority?: "normal" | "urgent";
    },
    sessionToken: string,
  ): Promise<CallbackProposeResponse> {
    const { data } = await requestJson<CallbackProposeResponse>("/callbacks/propose", {
      method: "POST",
      headers: { "X-Session-Token": sessionToken },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async confirmCallback(
    payload: {
      session_id: string;
      confirmation_token: string;
      decision: "confirm" | "reject";
    },
    sessionToken: string,
    idempotencyKey: string,
  ): Promise<CallbackOperationResponse> {
    const { data } = await requestJson<CallbackOperationResponse>("/callbacks/confirm", {
      method: "POST",
      headers: {
        "X-Session-Token": sessionToken,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify(payload),
    });
    return data;
  },

  async cancelCallback(
    callbackId: string,
    payload: { session_id: string; reason?: string; confirm_cancel: boolean },
    sessionToken: string,
  ): Promise<CallbackRequestItem> {
    const { data } = await requestJson<CallbackRequestItem>(
      `/callbacks/${encodeURIComponent(callbackId)}/cancel`,
      {
        method: "POST",
        headers: { "X-Session-Token": sessionToken },
        body: JSON.stringify(payload),
      },
    );
    return data;
  },
};
