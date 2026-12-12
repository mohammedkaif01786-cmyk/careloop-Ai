import { API_BASE_URL, ApiClientError } from "./client";
import type { FollowupItem } from "../types/api";
import type {
  EvaluationReviewItem,
  EvaluationRunDetailResponse,
  EvaluationRunListResponse,
  FollowupAnalyticsSummary,
  FollowupListResponse,
  IntegrationStatusResponse,
  IssuePatientAccessCredentialResponse,
  KnowledgeRevisionItem,
  KnowledgeRevisionListResponse,
  MonitoredConversationDetailResponse,
  MonitoredConversationListResponse,
  OperationalAnalyticsResponse,
  ReminderWorkerRunResponse,
  StaffAnalyticsResponse,
  StaffAppointmentItem,
  StaffAppointmentListResponse,
  StaffAuditListResponse,
  StaffAuthSession,
  StaffCallbackDetailResponse,
  StaffCallbacksResponse,
  StaffDashboardSummaryResponse,
  StaffEmailNotificationsResponse,
  StaffHandoffDetailResponse,
  StaffHandoffListResponse,
  StaffHandoffTicketItem,
  StaffKnowledgeCatalogResponse,
  StaffLabReportDetailResponse,
  StaffLabReportsResponse,
  StaffProfile,
  StaffRecoveryDetailResponse,
  StaffRecoveryListResponse,
  StaffSlaSummaryResponse,
  StaffWorkloadResponse,
  UnifiedOperationsOverviewResponse,
  UnifiedWorkQueueResponse,
} from "../types/staff";

const STAFF_SESSION_KEY = "careloop_staff_session_v1";

export function loadStoredStaffSession(): StaffAuthSession | null {
  if (typeof window === "undefined" || !window.sessionStorage) return null;
  try {
    const raw = window.sessionStorage.getItem(STAFF_SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StaffAuthSession;
    return parsed && parsed.access_token ? parsed : null;
  } catch {
    return null;
  }
}

export function saveStoredStaffSession(session: StaffAuthSession): void {
  if (typeof window === "undefined" || !window.sessionStorage) return;
  try {
    window.sessionStorage.setItem(STAFF_SESSION_KEY, JSON.stringify(session));
  } catch {
    // Ignore storage quota errors
  }
}

export function clearStoredStaffSession(): void {
  if (typeof window === "undefined" || !window.sessionStorage) return;
  try {
    window.sessionStorage.removeItem(STAFF_SESSION_KEY);
  } catch {
    // Ignore
  }
}

async function staffRequest<T>(
  path: string,
  options: RequestInit & { token?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (options.token) {
    headers.Authorization = `Bearer ${options.token}`;
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
    });
  } catch (err) {
    throw new ApiClientError(
      err instanceof Error ? `Network error: ${err.message}` : "Network error contacting CareLoop API.",
      0,
      "network_error",
    );
  }

  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in (body as Record<string, unknown>)
        ? ((body as Record<string, unknown>).detail as Record<string, unknown>)
        : null;
    const code = detail && typeof detail.error === "string" ? detail.error : `http_${response.status}`;
    const msg =
      detail && typeof detail.message === "string"
        ? detail.message
        : `Staff request failed (HTTP ${response.status}).`;
    throw new ApiClientError(msg, response.status, code, null, detail);
  }
  return body as T;
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      sp.set(k, String(v));
    }
  });
  const q = sp.toString();
  return q ? `?${q}` : "";
}

export const staffApi = {
  login(email: string, password: string): Promise<StaffAuthSession> {
    return staffRequest<StaffAuthSession>("/staff/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  refresh(refreshToken: string): Promise<StaffAuthSession> {
    return staffRequest<StaffAuthSession>("/staff/auth/refresh", {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  },

  logout(token: string, scope: "local" | "global" = "local"): Promise<{ logged_out: boolean }> {
    return staffRequest<{ logged_out: boolean }>("/staff/auth/logout", {
      method: "POST",
      token,
      body: JSON.stringify({ scope }),
    });
  },

  getMe(token: string): Promise<StaffProfile> {
    return staffRequest<StaffProfile>("/staff/me", { method: "GET", token });
  },

  getSummary(token: string): Promise<StaffDashboardSummaryResponse> {
    return staffRequest<StaffDashboardSummaryResponse>("/staff/dashboard/summary", { method: "GET", token });
  },

  getAppointments(
    token: string,
    params: {
      specialty?: string;
      status?: string;
      date_from?: string;
      date_to?: string;
      search?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<StaffAppointmentListResponse> {
    return staffRequest<StaffAppointmentListResponse>(
      `/staff/appointments${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getAppointmentDetail(token: string, appointmentId: string): Promise<StaffAppointmentItem> {
    return staffRequest<StaffAppointmentItem>(`/staff/appointments/${appointmentId}`, {
      method: "GET",
      token,
    });
  },

  getRecoveries(
    token: string,
    params: { recovery_status?: string; search?: string; limit?: number; offset?: number } = {},
  ): Promise<StaffRecoveryListResponse> {
    return staffRequest<StaffRecoveryListResponse>(
      `/staff/recoveries${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getRecoveryDetail(token: string, operationId: string): Promise<StaffRecoveryDetailResponse> {
    return staffRequest<StaffRecoveryDetailResponse>(`/staff/recoveries/${operationId}`, {
      method: "GET",
      token,
    });
  },

  getHandoffs(
    token: string,
    params: {
      status?: string;
      priority?: string;
      queue?: string;
      assigned_to_me?: boolean;
      overdue_only?: boolean;
      search?: string;
      sort_by?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<StaffHandoffListResponse> {
    return staffRequest<StaffHandoffListResponse>(
      `/staff/handoffs${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getHandoffDetail(token: string, ticketId: string): Promise<StaffHandoffDetailResponse> {
    return staffRequest<StaffHandoffDetailResponse>(`/staff/handoffs/${ticketId}`, {
      method: "GET",
      token,
    });
  },

  acknowledgeHandoff(
    token: string,
    ticketId: string,
    payload: { expected_version?: number; note?: string } = {},
  ): Promise<StaffHandoffTicketItem> {
    return staffRequest<StaffHandoffTicketItem>(`/staff/handoffs/${ticketId}/acknowledge`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  updateHandoffProgress(
    token: string,
    ticketId: string,
    payload: { progress_note: string; expected_version?: number },
  ): Promise<StaffHandoffTicketItem> {
    return staffRequest<StaffHandoffTicketItem>(`/staff/handoffs/${ticketId}/progress`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  reassignHandoff(
    token: string,
    ticketId: string,
    payload: { target_staff_id: string; reason: string; expected_version?: number },
  ): Promise<StaffHandoffTicketItem> {
    return staffRequest<StaffHandoffTicketItem>(`/staff/handoffs/${ticketId}/reassign`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  resolveHandoff(
    token: string,
    ticketId: string,
    payload: { resolution_notes: string; expected_version?: number },
  ): Promise<StaffHandoffTicketItem> {
    return staffRequest<StaffHandoffTicketItem>(`/staff/handoffs/${ticketId}/resolve`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  escalateHandoff(
    token: string,
    ticketId: string,
    payload: { reason: string; priority: "stat" | "urgent" | "normal"; expected_version?: number },
  ): Promise<StaffHandoffTicketItem> {
    return staffRequest<StaffHandoffTicketItem>(`/staff/handoffs/${ticketId}/escalate`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  getSlaSummary(token: string): Promise<StaffSlaSummaryResponse> {
    return staffRequest<StaffSlaSummaryResponse>("/staff/sla/summary", { method: "GET", token });
  },

  getWorkload(token: string): Promise<StaffWorkloadResponse> {
    return staffRequest<StaffWorkloadResponse>("/staff/workload", { method: "GET", token });
  },

  getAnalytics(
    token: string,
    params: { date_from?: string; date_to?: string; include_synthetic_test_records?: boolean } = {},
  ): Promise<StaffAnalyticsResponse> {
    return staffRequest<StaffAnalyticsResponse>(
      `/staff/analytics${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getAudit(
    token: string,
    params: { entity_type?: string; action?: string; limit?: number; offset?: number } = {},
  ): Promise<StaffAuditListResponse> {
    return staffRequest<StaffAuditListResponse>(
      `/staff/audit${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  completeConsultation(
    token: string,
    appointmentId: string,
    note?: string,
  ): Promise<Record<string, unknown>> {
    return staffRequest<Record<string, unknown>>(
      `/staff/appointments/${appointmentId}/complete-consultation`,
      {
        method: "POST",
        token,
        body: JSON.stringify({ attendance_status: "consultation_completed", note }),
      },
    );
  },

  issuePatientAccessCredential(
    token: string,
    patientId: string,
    payload: { scope?: "self_only" | "returning_and_representative" | "guardian"; expires_days?: number } = {},
  ): Promise<IssuePatientAccessCredentialResponse> {
    return staffRequest<IssuePatientAccessCredentialResponse>(
      `/staff/patients/${patientId}/access-credentials`,
      {
        method: "POST",
        token,
        body: JSON.stringify(payload),
      },
    );
  },

  listFollowups(token: string, bucket?: string): Promise<FollowupListResponse> {
    return staffRequest<FollowupListResponse>(
      `/staff/followups${buildQuery({ bucket })}`,
      { method: "GET", token },
    );
  },

  getFollowupAnalytics(token: string): Promise<FollowupAnalyticsSummary> {
    return staffRequest<FollowupAnalyticsSummary>("/staff/followups/analytics", {
      method: "GET",
      token,
    });
  },

  createFollowup(
    token: string,
    payload: {
      source_appointment_id: string;
      clinician_instruction_provenance: string;
      instruction_type: "specific_date" | "after_days" | "after_weeks" | "after_months" | "conditional";
      specific_date_ist?: string;
      interval_value?: number;
      condition_code?: string;
      condition_label?: string;
      enable_reminders?: boolean;
      allow_alternative_provider?: boolean;
    },
  ): Promise<FollowupItem> {
    return staffRequest<FollowupItem>("/staff/followups", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  amendFollowup(
    token: string,
    followupId: string,
    payload: {
      recommended_date_ist?: string;
      status?: string;
      allow_alternative_provider?: boolean;
      amendment_reason: string;
    },
  ): Promise<FollowupItem> {
    return staffRequest<FollowupItem>(`/staff/followups/${followupId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    });
  },

  triggerDemoReminders(
    token: string,
    payload: { followup_id: string; reminder_type?: "3_days_before" | "1_day_before" | "due_date"; run_worker_now?: boolean },
  ): Promise<ReminderWorkerRunResponse> {
    return staffRequest<ReminderWorkerRunResponse>("/staff/followups/demo-trigger-reminders", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  listKnowledgeCatalog(token: string): Promise<StaffKnowledgeCatalogResponse> {
    return staffRequest<StaffKnowledgeCatalogResponse>("/staff/knowledge", {
      method: "GET",
      token,
    });
  },

  listLabReports(
    token: string,
    params: { status?: string; limit?: number } = {},
  ): Promise<StaffLabReportsResponse> {
    return staffRequest<StaffLabReportsResponse>(`/staff/lab-reports${buildQuery(params)}`, {
      method: "GET",
      token,
    });
  },

  getLabReportDetail(token: string, reportId: string): Promise<StaffLabReportDetailResponse> {
    return staffRequest<StaffLabReportDetailResponse>(`/staff/lab-reports/${reportId}`, {
      method: "GET",
      token,
    });
  },

  updateLabReportStatus(
    token: string,
    reportId: string,
    payload: {
      new_status: string;
      expected_available_at?: string | null;
      reason?: string | null;
      expected_version?: number;
    },
  ): Promise<StaffLabReportDetailResponse> {
    return staffRequest<StaffLabReportDetailResponse>(`/staff/lab-reports/${reportId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    });
  },

  listCallbacks(
    token: string,
    params: { department_queue?: string; status?: string; priority?: string; limit?: number } = {},
  ): Promise<StaffCallbacksResponse> {
    return staffRequest<StaffCallbacksResponse>(`/staff/callbacks${buildQuery(params)}`, {
      method: "GET",
      token,
    });
  },

  getCallbackDetail(token: string, callbackId: string): Promise<StaffCallbackDetailResponse> {
    return staffRequest<StaffCallbackDetailResponse>(`/staff/callbacks/${callbackId}`, {
      method: "GET",
      token,
    });
  },

  updateCallback(
    token: string,
    callbackId: string,
    payload: { new_status: string; outcome_notes?: string | null; expected_version: number },
  ): Promise<StaffCallbackDetailResponse> {
    return staffRequest<StaffCallbackDetailResponse>(`/staff/callbacks/${callbackId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    });
  },

  getOperationsOverview(
    token: string,
    params: { clinic_id?: string } = {},
  ): Promise<UnifiedOperationsOverviewResponse> {
    return staffRequest<UnifiedOperationsOverviewResponse>(
      `/staff/operations/overview${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getUnifiedWorkQueue(
    token: string,
    params: {
      clinic_id?: string;
      department_queue?: string;
      priority?: string;
      assigned_filter?: string;
    } = {},
  ): Promise<UnifiedWorkQueueResponse> {
    return staffRequest<UnifiedWorkQueueResponse>(
      `/staff/operations/work-queue${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  listConversations(
    token: string,
    params: { clinic_id?: string; limit?: number } = {},
  ): Promise<MonitoredConversationListResponse> {
    return staffRequest<MonitoredConversationListResponse>(
      `/staff/conversations${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  getConversationDetail(
    token: string,
    sessionId: string,
  ): Promise<MonitoredConversationDetailResponse> {
    return staffRequest<MonitoredConversationDetailResponse>(
      `/staff/conversations/${sessionId}`,
      { method: "GET", token },
    );
  },

  listKnowledgeRevisions(
    token: string,
    params: { entry_key?: string; status?: string } = {},
  ): Promise<KnowledgeRevisionListResponse> {
    return staffRequest<KnowledgeRevisionListResponse>(
      `/staff/knowledge/revisions${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  createKnowledgeDraft(
    token: string,
    payload: {
      entry_key: string;
      clinic_id?: string | null;
      clinic_name: string;
      department: string;
      category: string;
      answers_json: Record<string, string>;
      aliases_json?: string[];
      source_reference: string;
      escalation_destination?: string;
      review_notes?: string | null;
    },
  ): Promise<KnowledgeRevisionItem> {
    return staffRequest<KnowledgeRevisionItem>("/staff/knowledge/drafts", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    });
  },

  updateKnowledgeDraft(
    token: string,
    revisionId: string,
    payload: {
      answers_json: Record<string, string>;
      aliases_json?: string[];
      review_notes?: string | null;
      expected_row_version: number;
    },
  ): Promise<KnowledgeRevisionItem> {
    return staffRequest<KnowledgeRevisionItem>(`/staff/knowledge/drafts/${revisionId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    });
  },

  publishKnowledgeRevision(
    token: string,
    revisionId: string,
    payload: { confirm_publish: boolean; expected_row_version: number; review_notes?: string | null },
  ): Promise<KnowledgeRevisionItem> {
    return staffRequest<KnowledgeRevisionItem>(
      `/staff/knowledge/revisions/${revisionId}/publish`,
      {
        method: "POST",
        token,
        body: JSON.stringify(payload),
      },
    );
  },

  archiveKnowledgeRevision(
    token: string,
    revisionId: string,
    payload: { reason?: string | null; expected_row_version: number },
  ): Promise<KnowledgeRevisionItem> {
    return staffRequest<KnowledgeRevisionItem>(
      `/staff/knowledge/revisions/${revisionId}/archive`,
      {
        method: "POST",
        token,
        body: JSON.stringify(payload),
      },
    );
  },

  rollbackKnowledgeEntry(
    token: string,
    entryKey: string,
    targetVersion: number,
    payload: { confirm_publish: boolean; expected_row_version: number; review_notes?: string | null },
  ): Promise<KnowledgeRevisionItem> {
    return staffRequest<KnowledgeRevisionItem>(
      `/staff/knowledge/entries/${encodeURIComponent(entryKey)}/rollback/${targetVersion}`,
      {
        method: "POST",
        token,
        body: JSON.stringify(payload),
      },
    );
  },
  getOperationalAnalytics(
    token: string,
    params: {
      date_from_ist?: string;
      date_to_ist?: string;
      clinic_id?: string;
      department?: string;
      language_code?: string;
      provider_id?: string;
      include_demo_scenarios?: boolean;
    } = {},
  ): Promise<OperationalAnalyticsResponse> {
    return staffRequest<OperationalAnalyticsResponse>(
      `/staff/analytics/operational${buildQuery(params)}`,
      { method: "GET", token },
    );
  },

  listQualityEvaluationRuns(token: string, limit: number = 20): Promise<EvaluationRunListResponse> {
    return staffRequest<EvaluationRunListResponse>(
      `/staff/quality-evaluation/runs${buildQuery({ limit })}`,
      { method: "GET", token },
    );
  },

  getQualityEvaluationRunDetail(token: string, runId: string): Promise<EvaluationRunDetailResponse> {
    return staffRequest<EvaluationRunDetailResponse>(`/staff/quality-evaluation/runs/${runId}`, {
      method: "GET",
      token,
    });
  },

  addQualityEvaluationReview(
    token: string,
    resultId: string,
    payload: {
      review_status: "acknowledged" | "accepted_risk" | "fix_planned" | "verified_fixed";
      review_notes: string;
    },
  ): Promise<EvaluationReviewItem> {
    return staffRequest<EvaluationReviewItem>(
      `/staff/quality-evaluation/results/${resultId}/reviews`,
      {
        method: "POST",
        token,
        body: JSON.stringify(payload),
      },
    );
  },

  getIntegrationsStatus(token: string): Promise<IntegrationStatusResponse> {
    return staffRequest<IntegrationStatusResponse>("/staff/integrations/status", {
      method: "GET",
      token,
    });
  },

  listEmailNotifications(
    token: string,
    params: { status?: string; limit?: number } = {},
  ): Promise<StaffEmailNotificationsResponse> {
    return staffRequest<StaffEmailNotificationsResponse>(
      `/staff/notifications${buildQuery(params)}`,
      { method: "GET", token },
    );
  },
};
