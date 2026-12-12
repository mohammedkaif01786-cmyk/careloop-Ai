import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError } from "../api/client";
import {
  clearStoredStaffSession,
  loadStoredStaffSession,
  saveStoredStaffSession,
  staffApi,
} from "../api/staffClient";
import { StaffAnalyticsPanel } from "../components/staff/StaffAnalyticsPanel";
import { StaffHandoffWorkspace } from "../components/staff/StaffHandoffWorkspace";
import { StaffQualityEvaluationPanel } from "../components/staff/StaffQualityEvaluationPanel";
import type {
  EvaluationRunDetailResponse,
  EvaluationRunListResponse,
  FollowupAnalyticsSummary,
  IntegrationStatusResponse,
  IssuePatientAccessCredentialResponse,
  KnowledgeRevisionListResponse,
  MonitoredConversationDetailResponse,
  MonitoredConversationListResponse,
  OperationalAnalyticsResponse,
  StaffAnalyticsResponse,
  StaffAppointmentItem,
  StaffAuditListResponse,
  StaffAuthSession,
  StaffCallbackDetailResponse,
  StaffCallbacksResponse,
  StaffDashboardSummaryResponse,
  StaffEmailNotificationsResponse,
  StaffHandoffDetailResponse,
  StaffHandoffTicketItem,
  StaffKnowledgeCatalogResponse,
  StaffLabReportDetailResponse,
  StaffLabReportsResponse,
  StaffRecoveryDetailResponse,
  StaffRecoveryListResponse,
  StaffSlaSummaryResponse,
  StaffWorkloadResponse,
  UnifiedOperationsOverviewResponse,
  UnifiedWorkQueueResponse,
} from "../types/staff";
import type { FollowupItem } from "../types/api";
import { formatIstTimestamp } from "../utils/requestJourneyModel.ts";
import {
  formatSlaDeadlineCountdown,
  getVisibleStaffTabs,
  hasStaffPermission,
  type StaffDashboardTabId,
} from "../utils/staffPermissions.ts";
import { formatDateDDMMYYYY } from "../utils/voiceSpeechNormalizer.ts";

export function StaffDashboardPage() {
  const [authSession, setAuthSession] = useState<StaffAuthSession | null>(() =>
    loadStoredStaffSession(),
  );
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<StaffDashboardTabId>("overview");
  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [noticeBanner, setNoticeBanner] = useState<string | null>(null);
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string | null>(null);
  const [nowTickMs, setNowTickMs] = useState(() => Date.now());

  // Tab states
  const [summary, setSummary] = useState<StaffDashboardSummaryResponse | null>(null);
  const [appointments, setAppointments] = useState<StaffAppointmentItem[]>([]);
  const [apptTotal, setApptTotal] = useState(0);
  const [apptSearch, setApptSearch] = useState("");
  const [apptSpecialty, setApptSpecialty] = useState("");
  const [selectedAppt, setSelectedAppt] = useState<StaffAppointmentItem | null>(null);

  const [recoveries, setRecoveries] = useState<StaffRecoveryListResponse | null>(null);
  const [recoveryStatusFilter, setRecoveryStatusFilter] = useState("");
  const [selectedRecovery, setSelectedRecovery] = useState<StaffRecoveryDetailResponse | null>(null);

  const [handoffs, setHandoffs] = useState<StaffHandoffTicketItem[]>([]);
  const [selectedHandoff, setSelectedHandoff] = useState<StaffHandoffDetailResponse | null>(null);
  const [handoffFilters, setHandoffFilters] = useState({
    statusFilter: "",
    priorityFilter: "",
    overdueOnly: false,
    assignedToMe: false,
    search: "",
    sortBy: "smart",
  });

  const [slaSummary, setSlaSummary] = useState<StaffSlaSummaryResponse | null>(null);
  const [workload, setWorkload] = useState<StaffWorkloadResponse | null>(null);
  const [analytics, setAnalytics] = useState<StaffAnalyticsResponse | null>(null);
  const [operationalAnalytics, setOperationalAnalytics] =
    useState<OperationalAnalyticsResponse | null>(null);
  const [analyticsFrom, setAnalyticsFrom] = useState("");
  const [analyticsTo, setAnalyticsTo] = useState("");
  const [analyticsIncludeTest, setAnalyticsIncludeTest] = useState(true);
  const [analyticsLangFilter, setAnalyticsLangFilter] = useState("");
  const [analyticsProvFilter, setAnalyticsProvFilter] = useState("");
  const [auditList, setAuditList] = useState<StaffAuditListResponse | null>(null);
  const [knowledgeCatalog, setKnowledgeCatalog] =
    useState<StaffKnowledgeCatalogResponse | null>(null);
  const [labReports, setLabReports] = useState<StaffLabReportsResponse | null>(null);
  const [labStatusFilter, setLabStatusFilter] = useState("");
  const [selectedLabReport, setSelectedLabReport] =
    useState<StaffLabReportDetailResponse | null>(null);
  const [labDelayReason, setLabDelayReason] = useState("");
  const [callbacksBoard, setCallbacksBoard] = useState<StaffCallbacksResponse | null>(null);
  const [cbQueueFilter, setCbQueueFilter] = useState("");
  const [cbPriorityFilter, setCbPriorityFilter] = useState("");
  const [selectedCallback, setSelectedCallback] = useState<StaffCallbackDetailResponse | null>(null);
  const [cbOutcomeNotes, setCbOutcomeNotes] = useState("");

  // Phase 6 — Unified Operations Overview, Priority Work Queue, Conversation Monitoring & Versioned KB
  const [opsOverview, setOpsOverview] = useState<UnifiedOperationsOverviewResponse | null>(null);
  const [workQueue, setWorkQueue] = useState<UnifiedWorkQueueResponse | null>(null);
  const [wqDeptFilter, setWqDeptFilter] = useState("");
  const [wqPriorityFilter, setWqPriorityFilter] = useState("");
  const [wqAssignFilter, setWqAssignFilter] = useState<"" | "assigned" | "unassigned">("");
  const [conversationsList, setConversationsList] =
    useState<MonitoredConversationListResponse | null>(null);
  const [convStateFilter, setConvStateFilter] = useState("");
  const [convLangFilter, setConvLangFilter] = useState("");
  const [selectedConversation, setSelectedConversation] =
    useState<MonitoredConversationDetailResponse | null>(null);
  const [kbRevisions, setKbRevisions] = useState<KnowledgeRevisionListResponse | null>(null);
  const [kbDraftKey, setKbDraftKey] = useState("KB-VISIT-HOURS-GENERAL");
  const [kbDraftDept, setKbDraftDept] = useState("Reception");
  const [kbDraftCat, setKbDraftCat] = useState("visiting_hours");
  const [kbDraftTitle, setKbDraftTitle] = useState("");
  const [kbDraftEn, setKbDraftEn] = useState("");
  const [kbDraftSummary, setKbDraftSummary] = useState("");
  const [kbPublishConfirmId, setKbPublishConfirmId] = useState<string | null>(null);
  const [evalRunsList, setEvalRunsList] = useState<EvaluationRunListResponse | null>(null);
  const [selectedEvalRun, setSelectedEvalRun] = useState<EvaluationRunDetailResponse | null>(null);
  const [integrationsStatus, setIntegrationsStatus] = useState<IntegrationStatusResponse | null>(null);
  const [emailNotifications, setEmailNotifications] =
    useState<StaffEmailNotificationsResponse | null>(null);
  const [notifStatusFilter, setNotifStatusFilter] = useState("");

  const [followupList, setFollowupList] = useState<FollowupItem[]>([]);
  const [followupAnalytics, setFollowupAnalytics] = useState<FollowupAnalyticsSummary | null>(null);
  const [followupBucket, setFollowupBucket] = useState("");
  const [issuedCredential, setIssuedCredential] =
    useState<IssuePatientAccessCredentialResponse | null>(null);
  const [completeNote, setCompleteNote] = useState("");
  const [followupProvenance, setFollowupProvenance] = useState("");
  const [followupType, setFollowupType] = useState<
    "specific_date" | "after_days" | "after_weeks" | "after_months" | "conditional"
  >("after_days");
  const [followupInterval, setFollowupInterval] = useState("7");
  const [followupSpecificDate, setFollowupSpecificDate] = useState("");
  const [followupConditionLabel, setFollowupConditionLabel] = useState("");
  const [followupEnableReminders, setFollowupEnableReminders] = useState(true);
  const [followupAllowAltProvider, setFollowupAllowAltProvider] = useState(false);

  const [amendFollowupTarget, setAmendFollowupTarget] = useState<FollowupItem | null>(null);
  const [amendDateIst, setAmendDateIst] = useState("");
  const [amendStatus, setAmendStatus] = useState("");
  const [amendAllowAlt, setAmendAllowAlt] = useState(false);
  const [amendReason, setAmendReason] = useState("");

  const loadSeqRef = useRef(0);
  const staff = authSession?.staff ?? null;
  const staffUserId = staff?.user_id ?? null;
  const token = authSession?.access_token ?? null;
  const visibleTabs = getVisibleStaffTabs(staff);

  const handleAuthFailure = useCallback((err: unknown): boolean => {
    if (err instanceof ApiClientError && (err.status === 401 || err.errorCode === "staff_account_disabled")) {
      clearStoredStaffSession();
      setAuthSession(null);
      setAuthError(err.message);
      return true;
    }
    return false;
  }, []);

  const refreshActiveTab = useCallback(async () => {
    if (!token || !staffUserId) return;
    const reqId = ++loadSeqRef.current;
    setLoading(true);
    setErrorBanner(null);
    try {
      // Verify current DB staff profile & revocation status cleanly without object-identity churn
      const freshMe = await staffApi.getMe(token);
      if (reqId !== loadSeqRef.current) return;
      setAuthSession((prev) => {
        if (!prev) return null;
        if (JSON.stringify(prev.staff) === JSON.stringify(freshMe)) {
          return prev;
        }
        const next = { ...prev, staff: freshMe };
        saveStoredStaffSession(next);
        return next;
      });

      if (activeTab === "overview") {
        const [res, opsRes, wqRes, intRes] = await Promise.all([
          staffApi.getSummary(token),
          hasStaffPermission(freshMe, "view_operations_overview")
            ? staffApi.getOperationsOverview(token)
            : Promise.resolve(null),
          hasStaffPermission(freshMe, "view_handoffs")
            ? staffApi.getUnifiedWorkQueue(token, {
                department_queue: wqDeptFilter || undefined,
                priority: wqPriorityFilter || undefined,
                assigned_filter: wqAssignFilter || undefined,
              })
            : Promise.resolve(null),
          hasStaffPermission(freshMe, "view_operations_overview")
            ? staffApi.getIntegrationsStatus(token)
            : Promise.resolve(null),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setSummary(res);
        if (opsRes) setOpsOverview(opsRes);
        if (wqRes) setWorkQueue(wqRes);
        if (intRes) setIntegrationsStatus(intRes);
      } else if (
        activeTab === "conversations" &&
        hasStaffPermission(freshMe, "view_conversations_metadata")
      ) {
        const convRes = await staffApi.listConversations(token, { limit: 40 });
        if (reqId !== loadSeqRef.current) return;
        setConversationsList(convRes);
      } else if (activeTab === "appointments") {
        const res = await staffApi.getAppointments(token, {
          search: apptSearch || undefined,
          specialty: apptSpecialty || undefined,
          limit: 50,
        });
        if (reqId !== loadSeqRef.current) return;
        setAppointments(res.items);
        setApptTotal(res.total);
      } else if (activeTab === "recoveries" && hasStaffPermission(freshMe, "view_recoveries")) {
        const res = await staffApi.getRecoveries(token, {
          recovery_status: recoveryStatusFilter || undefined,
          limit: 50,
        });
        if (reqId !== loadSeqRef.current) return;
        setRecoveries(res);
      } else if (activeTab === "handoffs" && hasStaffPermission(freshMe, "view_handoffs")) {
        const [htRes, wlRes] = await Promise.all([
          staffApi.getHandoffs(token, {
            status: handoffFilters.statusFilter || undefined,
            priority: handoffFilters.priorityFilter || undefined,
            overdue_only: handoffFilters.overdueOnly,
            assigned_to_me: handoffFilters.assignedToMe,
            search: handoffFilters.search || undefined,
            sort_by: handoffFilters.sortBy,
            limit: 50,
          }),
          hasStaffPermission(freshMe, "reassign_handoff")
            ? staffApi.getWorkload(token)
            : Promise.resolve(null),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setHandoffs(htRes.items);
        if (wlRes) setWorkload(wlRes);
      } else if (activeTab === "sla") {
        const [slaRes, htRes] = await Promise.all([
          staffApi.getSlaSummary(token),
          staffApi.getHandoffs(token, { sort_by: "sla_due_at", limit: 50 }),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setSlaSummary(slaRes);
        setHandoffs(htRes.items);
      } else if (activeTab === "workload") {
        const res = await staffApi.getWorkload(token);
        if (reqId !== loadSeqRef.current) return;
        setWorkload(res);
      } else if (activeTab === "analytics" && hasStaffPermission(freshMe, "view_analytics")) {
        const [res, opRes] = await Promise.all([
          staffApi.getAnalytics(token, {
            date_from: analyticsFrom ? `${analyticsFrom}T00:00:00Z` : undefined,
            date_to: analyticsTo ? `${analyticsTo}T23:59:59Z` : undefined,
            include_synthetic_test_records: analyticsIncludeTest,
          }),
          staffApi.getOperationalAnalytics(token, {
            date_from_ist: analyticsFrom || undefined,
            date_to_ist: analyticsTo || undefined,
            language_code: analyticsLangFilter || undefined,
            provider_id: analyticsProvFilter || undefined,
            include_demo_scenarios: analyticsIncludeTest,
          }),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setAnalytics(res);
        setOperationalAnalytics(opRes);
      } else if (
        activeTab === "quality_evaluation" &&
        hasStaffPermission(freshMe, "view_quality_evaluation")
      ) {
        const runsRes = await staffApi.listQualityEvaluationRuns(token, 20);
        if (reqId !== loadSeqRef.current) return;
        setEvalRunsList(runsRes);
        if (runsRes.runs.length > 0 && !selectedEvalRun) {
          const det = await staffApi.getQualityEvaluationRunDetail(token, runsRes.runs[0].run_id);
          if (reqId === loadSeqRef.current) setSelectedEvalRun(det);
        }
      } else if (activeTab === "audit" && hasStaffPermission(freshMe, "view_audit_history")) {
        const res = await staffApi.getAudit(token, { limit: 60 });
        if (reqId !== loadSeqRef.current) return;
        setAuditList(res);
      } else if (activeTab === "followups" && hasStaffPermission(freshMe, "view_followups")) {
        const [fRes, fAnalytics] = await Promise.all([
          staffApi.listFollowups(token, followupBucket || undefined),
          staffApi.getFollowupAnalytics(token),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setFollowupList(fRes.items);
        setFollowupAnalytics(fAnalytics);
      } else if (activeTab === "knowledge" && hasStaffPermission(freshMe, "view_knowledge")) {
        const [kbRes, revRes] = await Promise.all([
          staffApi.listKnowledgeCatalog(token),
          staffApi.listKnowledgeRevisions(token),
        ]);
        if (reqId !== loadSeqRef.current) return;
        setKnowledgeCatalog(kbRes);
        setKbRevisions(revRes);
      } else if (activeTab === "lab_reports" && hasStaffPermission(freshMe, "view_lab_reports")) {
        const labRes = await staffApi.listLabReports(token, {
          status: labStatusFilter || undefined,
          limit: 50,
        });
        if (reqId !== loadSeqRef.current) return;
        setLabReports(labRes);
      } else if (activeTab === "callbacks" && hasStaffPermission(freshMe, "view_handoffs")) {
        const cbRes = await staffApi.listCallbacks(token, {
          department_queue: cbQueueFilter || undefined,
          priority: cbPriorityFilter || undefined,
          limit: 50,
        });
        if (reqId !== loadSeqRef.current) return;
        setCallbacksBoard(cbRes);
      } else if (
        activeTab === "notifications" &&
        hasStaffPermission(freshMe, "view_operations_overview")
      ) {
        const notifRes = await staffApi.listEmailNotifications(token, {
          status: notifStatusFilter || undefined,
          limit: 50,
        });
        if (reqId !== loadSeqRef.current) return;
        setEmailNotifications(notifRes);
      }
      setLastRefreshedAt(new Date().toISOString());
    } catch (err) {
      if (reqId !== loadSeqRef.current) return;
      if (!handleAuthFailure(err)) {
        setErrorBanner(err instanceof Error ? err.message : "Failed to load staff operations data.");
      }
    } finally {
      if (reqId === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [
    activeTab,
    analyticsFrom,
    analyticsIncludeTest,
    analyticsLangFilter,
    analyticsProvFilter,
    analyticsTo,
    apptSearch,
    apptSpecialty,
    convLangFilter,
    convStateFilter,
    followupBucket,
    handleAuthFailure,
    handoffFilters,
    notifStatusFilter,
    recoveryStatusFilter,
    staffUserId,
    token,
    wqAssignFilter,
    wqDeptFilter,
    wqPriorityFilter,
  ]);

  useEffect(() => {
    if (!token) return;
    void refreshActiveTab();
  }, [token, activeTab, refreshActiveTab]);

  // Live SLA countdown tick & visibility-paused periodic refresh (30s)
  useEffect(() => {
    if (!token) return;
    const tickTimer = window.setInterval(() => setNowTickMs(Date.now()), 15000);
    const pollTimer = window.setInterval(() => {
      if (typeof document === "undefined" || !document.hidden) {
        void refreshActiveTab();
      }
    }, 30000);
    return () => {
      window.clearInterval(tickTimer);
      window.clearInterval(pollTimer);
    };
  }, [refreshActiveTab, token]);

  const handleLoginSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password || authLoading) return;
    setAuthLoading(true);
    setAuthError(null);
    try {
      const session = await staffApi.login(email.trim(), password);
      saveStoredStaffSession(session);
      setAuthSession(session);
      setPassword("");
      setActiveTab("overview");
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Staff sign-in failed.");
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = async () => {
    if (token) {
      try {
        await staffApi.logout(token, "local");
      } catch {
        // Always clear local credentials on logout click
      }
    }
    clearStoredStaffSession();
    setAuthSession(null);
    setSummary(null);
    setHandoffs([]);
    setSelectedHandoff(null);
  };

  const handleRefreshToken = async () => {
    if (!authSession?.refresh_token) return;
    setAuthLoading(true);
    try {
      const refreshed = await staffApi.refresh(authSession.refresh_token);
      saveStoredStaffSession(refreshed);
      setAuthSession(refreshed);
      setNoticeBanner("Staff authentication session refreshed cleanly.");
    } catch (err) {
      handleAuthFailure(err);
    } finally {
      setAuthLoading(false);
    }
  };

  const runHandoffMutation = async (fn: () => Promise<StaffHandoffTicketItem>, successText: string) => {
    if (!token || actionBusy) return;
    setActionBusy(true);
    setErrorBanner(null);
    setNoticeBanner(null);
    try {
      const updated = await fn();
      setNoticeBanner(successText);
      const detail = await staffApi.getHandoffDetail(token, updated.ticket_id);
      setSelectedHandoff(detail);
      await refreshActiveTab();
    } catch (err) {
      if (!handleAuthFailure(err)) {
        setErrorBanner(err instanceof Error ? err.message : "Handoff update failed.");
        if (err instanceof ApiClientError && err.status === 409 && selectedHandoff) {
          // Automatically refresh stale ticket details on 409 concurrency conflict
          try {
            const latest = await staffApi.getHandoffDetail(token, selectedHandoff.ticket.ticket_id);
            setSelectedHandoff(latest);
          } catch {
            // Ignore secondary lookup error
          }
        }
      }
    } finally {
      setActionBusy(false);
    }
  };

  if (!authSession || !staff) {
    return (
      <div className="staff-login-wrap">
        <section className="card staff-login-card" aria-label="Staff Dashboard Authentication">
          <h1 className="page-title">CareLoop Staff Command Centre</h1>
          <p className="muted-copy">
            Authorized Receptionists &amp; Supervisors only. Authenticates strictly against
            Supabase Auth JWKS + PostgreSQL <code>staff_profiles</code> membership.
          </p>

          {authError && (
            <div className="error-banner" role="alert">
              {authError}
            </div>
          )}

          <form onSubmit={handleLoginSubmit} className="staff-login-form">
            <label className="field-label">
              Staff Email
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="receptionist.demo@careloop.local"
                autoComplete="username"
                required
              />
            </label>
            <label className="field-label">
              Password
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter provisioned staff password"
                autoComplete="current-password"
                required
              />
            </label>
            <button type="submit" className="btn btn-primary" disabled={authLoading}>
              {authLoading ? "Verifying Credentials…" : "Sign In to Staff Dashboard"}
            </button>
          </form>

          <div className="info-note-box">
            <strong>Account Provisioning Policy:</strong> CareLoop does not use hardcoded
            passwords or mock logins. Staff accounts are provisioned server-side by an
            administrator with Supabase Auth enabled on the backend.
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="staff-dashboard-stack">
      <header className="card staff-header-bar">
        <div>
          <h1 className="page-title">Hospital Operations Command Centre</h1>
          <p className="muted-caption">
            Signed in as <strong>{staff.full_name}</strong> ({staff.role} · Scope:{" "}
            {staff.scope_mode === "single_clinic" ? `Clinic ${staff.clinic_id?.slice(0, 8)}…` : "All Seeded Clinics"})
            {lastRefreshedAt ? ` · Updated ${formatIstTimestamp(lastRefreshedAt)}` : ""}
          </p>
        </div>
        <div className="button-row compact">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={loading}
            onClick={() => void refreshActiveTab()}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
          {authSession.refresh_token && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={authLoading}
              onClick={() => void handleRefreshToken()}
            >
              Renew Session
            </button>
          )}
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            onClick={() => void handleLogout()}
          >
            Sign Out
          </button>
        </div>
      </header>

      <nav className="staff-tab-nav" aria-label="Staff operations views">
        {visibleTabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className={`tab-btn ${activeTab === tab.id ? "active" : ""}`}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {errorBanner && (
        <div className="error-banner" role="alert">
          {errorBanner}
        </div>
      )}
      {noticeBanner && (
        <div className="notice-banner" role="status">
          {noticeBanner}
        </div>
      )}

      <section className="card staff-tab-body">
        {activeTab === "overview" && (
          <div className="staff-section-stack">
            <div className="collected-box">
              <span className="kv-chip">
                Scope: <strong>{opsOverview?.scope_mode ?? staff.scope_mode}</strong>
              </span>
              <span className="kv-chip">
                Refresh Mode: <strong>Manual / 30s Periodic Poll</strong>
              </span>
              {opsOverview?.refreshed_at_ist && (
                <span className="kv-chip">
                  Snapshot (IST): <strong>{opsOverview.refreshed_at_ist}</strong>
                </span>
              )}
            </div>
            <div className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-label">Today&apos;s Appointments</span>
                <strong className="kpi-value">{opsOverview?.todays_appointments ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Upcoming Appointments</span>
                <strong className="kpi-value">{opsOverview?.upcoming_appointments ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Pending Handoffs</span>
                <strong className="kpi-value">
                  {opsOverview?.pending_handoffs ?? summary?.pending_handoffs ?? "—"}
                </strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Unassigned Handoffs</span>
                <strong className="kpi-value">{opsOverview?.unassigned_handoffs ?? "—"}</strong>
              </div>
              <div className="kpi-card kpi-alert">
                <span className="kpi-label">Overdue Urgent Handoffs</span>
                <strong className="kpi-value">{opsOverview?.overdue_urgent_handoffs ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Pending Callbacks</span>
                <strong className="kpi-value">{opsOverview?.pending_callbacks ?? "—"}</strong>
              </div>
              <div className="kpi-card kpi-alert">
                <span className="kpi-label">Expired Callback Windows</span>
                <strong className="kpi-value">{opsOverview?.expired_callback_windows ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Pending Lab Reports</span>
                <strong className="kpi-value">{opsOverview?.pending_lab_reports ?? "—"}</strong>
              </div>
            </div>

            {hasStaffPermission(staff, "view_handoffs") && (
              <div className="stage-box">
                <h3>Unified Priority Work Queue ({workQueue?.total ?? 0})</h3>
                <p className="muted-caption">
                  Combines open handoffs and callbacks in your authorized clinic scope while
                  keeping Urgent Handoff SLA timers distinct from Callback Window Expiry.
                </p>
                <div
                  className="filter-row"
                  style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.6rem" }}
                >
                  <select
                    value={wqDeptFilter}
                    onChange={(e) => setWqDeptFilter(e.target.value)}
                    aria-label="Filter unified queue by department"
                  >
                    <option value="">All Departments</option>
                    <option value="reception">Reception</option>
                    <option value="appointment_assistance">Appointment Assistance</option>
                    <option value="billing_insurance">Billing &amp; Insurance</option>
                    <option value="diagnostics">Diagnostics</option>
                    <option value="clinical_assistance">Clinical Assistance</option>
                  </select>
                  <select
                    value={wqPriorityFilter}
                    onChange={(e) => setWqPriorityFilter(e.target.value)}
                    aria-label="Filter unified queue by priority"
                  >
                    <option value="">All Priorities</option>
                    <option value="urgent">Urgent</option>
                    <option value="high">High</option>
                    <option value="normal">Normal</option>
                  </select>
                  <select
                    value={wqAssignFilter}
                    onChange={(e) =>
                      setWqAssignFilter(e.target.value as "" | "assigned" | "unassigned")
                    }
                    aria-label="Filter unified queue by assignment"
                  >
                    <option value="">All Assignments</option>
                    <option value="unassigned">Unassigned Only</option>
                    <option value="assigned">Assigned Only</option>
                  </select>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => void refreshActiveTab()}
                  >
                    Refresh Queue
                  </button>
                </div>

                {!workQueue || workQueue.items.length === 0 ? (
                  <div className="empty-box">
                    No open handoffs or callbacks match the selected filters.
                  </div>
                ) : (
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Type &amp; Ref</th>
                          <th>Department</th>
                          <th>Priority / Status</th>
                          <th>Owner</th>
                          <th>Timing Metric</th>
                          <th>Summary</th>
                        </tr>
                      </thead>
                      <tbody>
                        {workQueue.items.map((item) => (
                          <tr key={`${item.item_kind}-${item.item_id}`}>
                            <td>
                              <strong>{item.item_kind.toUpperCase()}</strong>{" "}
                              <code>{item.reference}</code>
                            </td>
                            <td>{item.department_queue.replace(/_/g, " ")}</td>
                            <td>
                              {item.priority} · {item.status}
                            </td>
                            <td>
                              {item.assigned_staff_id
                                ? `${item.assigned_staff_id.slice(0, 8)}…`
                                : "Unassigned"}
                            </td>
                            <td className={item.is_overdue ? "text-danger" : ""}>
                              {item.timing_kind === "urgent_handoff_sla"
                                ? "Handoff SLA"
                                : "Callback Window"}
                              {item.deadline_ist ? `: ${item.deadline_ist}` : ""}
                              {item.is_overdue ? " (OVERDUE)" : ""}
                            </td>
                            <td>{item.summary}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {integrationsStatus && (
              <div className="stage-box">
                <h3>External Integration Readiness &amp; Capability Status</h3>
                <p className="muted-caption">{integrationsStatus.disclosure}</p>
                <div className="table-scroll">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Capability</th>
                        <th>Category</th>
                        <th>Truthful Status</th>
                        <th>Notes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {integrationsStatus.items.map((item) => (
                        <tr key={item.integration_key}>
                          <td><strong>{item.label}</strong></td>
                          <td><code>{item.category}</code></td>
                          <td>
                            <strong>{item.status.replace(/_/g, " ").toUpperCase()}</strong>
                          </td>
                          <td>{item.truthful_note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <p className="muted-caption">
              All operational counts are queried directly from PostgreSQL in your authorized clinic
              scope. Verified bookings ({summary?.verified_bookings ?? 0}), pending recoveries (
              {summary?.pending_recoveries ?? 0}), and handoff states remain independent.
            </p>
          </div>
        )}

        {activeTab === "conversations" && (
          <div className="staff-section-stack">
            <div className="collected-box">
              <span className="kv-chip">
                Mode: <strong>Manual / Periodic Poll (Not Real-Time Streaming)</strong>
              </span>
              <span className="kv-chip">
                Privacy: <strong>Redacted Metadata Only (Zero Transcripts / Audio / PII)</strong>
              </span>
            </div>
            <div
              className="filter-row"
              style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}
            >
              <select
                value={convStateFilter}
                onChange={(e) => setConvStateFilter(e.target.value)}
                aria-label="Filter conversations by workflow state"
              >
                <option value="">All Workflow States</option>
                <option value="GREETING">GREETING</option>
                <option value="CONSENT_PENDING">CONSENT_PENDING</option>
                <option value="INTAKE">INTAKE</option>
                <option value="BOOKING_CONFIRMATION">BOOKING_CONFIRMATION</option>
                <option value="VERIFIED">VERIFIED</option>
                <option value="HANDOFF">HANDOFF</option>
                <option value="CLINICAL_LOCK">CLINICAL_LOCK</option>
              </select>
              <select
                value={convLangFilter}
                onChange={(e) => setConvLangFilter(e.target.value)}
                aria-label="Filter conversations by language"
              >
                <option value="">All Languages</option>
                <option value="en-IN">en-IN</option>
                <option value="hi-IN">hi-IN</option>
                <option value="kn-IN">kn-IN</option>
              </select>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void refreshActiveTab()}
              >
                Refresh Conversations
              </button>
            </div>

            {!conversationsList || conversationsList.items.length === 0 ? (
              <div className="empty-box">
                No monitored conversations found in your authorized clinic scope.
              </div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Reference</th>
                      <th>Clinic</th>
                      <th>Language</th>
                      <th>Workflow State</th>
                      <th>Pending / Handoff</th>
                      <th>Latest Op / Recovery</th>
                      <th>Last Activity (IST)</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {conversationsList.items
                      .filter(
                        (c) =>
                          (!convStateFilter || c.fsm_state === convStateFilter) &&
                          (!convLangFilter || c.preferred_language === convLangFilter),
                      )
                      .map((c) => (
                        <tr key={c.session_id}>
                          <td><code>{c.conversation_reference}</code></td>
                          <td>{c.clinic_name ?? "Unscoped"}</td>
                          <td>{c.preferred_language}</td>
                          <td>
                            <strong>{c.fsm_state}</strong>
                            {c.is_locked_clinical ? " (Clinical Lock)" : ""}
                          </td>
                          <td>
                            {c.pending_action_type ?? "None"}
                            {c.handoff_status ? ` · Handoff: ${c.handoff_status}` : ""}
                          </td>
                          <td>
                            {c.latest_operation_id
                              ? `${c.latest_operation_id.slice(0, 8)}…`
                              : "—"}
                            {c.recovery_status ? ` (${c.recovery_status})` : ""}
                          </td>
                          <td>{c.last_activity_ist}</td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={async () => {
                                if (!token) return;
                                const det = await staffApi.getConversationDetail(token, c.session_id);
                                setSelectedConversation(det);
                              }}
                            >
                              Inspect
                            </button>
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            )}

            {selectedConversation && (
              <div className="stage-box">
                <h3>
                  Conversation {selectedConversation.conversation.conversation_reference} (
                  {selectedConversation.conversation.fsm_state})
                </h3>
                <strong>
                  Redacted Ledger Timeline ({selectedConversation.redacted_timeline.length})
                </strong>
                {selectedConversation.redacted_timeline.length === 0 ? (
                  <p className="muted-caption">No ledger records for this session.</p>
                ) : (
                  <ul>
                    {selectedConversation.redacted_timeline.map((ev) => (
                      <li key={ev.seq} className="muted-caption">
                        #{ev.seq} · {ev.event_type} ({ev.input_channel}) ·{" "}
                        {ev.redacted_summary || "Metadata event"} · {ev.created_at_ist}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        )}

        {activeTab === "appointments" && (
          <div className="staff-section-stack">
            <div className="filter-bar">
              <input
                type="search"
                value={apptSearch}
                placeholder="Search MRN, synthetic name, reference…"
                onChange={(e) => setApptSearch(e.target.value)}
              />
              <select
                value={apptSpecialty}
                aria-label="Filter specialty"
                onChange={(e) => setApptSpecialty(e.target.value)}
              >
                <option value="">All Departments</option>
                <option value="Primary Care">Primary Care</option>
                <option value="Cardiology">Cardiology</option>
                <option value="Pediatrics">Pediatrics</option>
                <option value="Urgent Care">Urgent Care</option>
              </select>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void refreshActiveTab()}
              >
                Search ({apptTotal})
              </button>
            </div>

            {appointments.length === 0 ? (
              <div className="empty-box">No verified appointments match the selected filters.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Patient MRN</th>
                      <th>Patient</th>
                      <th>Doctor &amp; Dept</th>
                      <th>Date (DD-MM-YYYY)</th>
                      <th>Status</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {appointments.map((a) => (
                      <tr key={a.appointment_id}>
                        <td><code>{a.patient_mrn}</code></td>
                        <td>{a.patient_name}</td>
                        <td>{a.provider_name} · {a.specialty}</td>
                        <td>{formatDateDDMMYYYY(a.slot_start_ist)}</td>
                        <td>
                          {a.status} {a.recovered_by_worker ? "· Recovered" : ""}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => setSelectedAppt(a)}
                          >
                            View
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {selectedAppt && (
              <div className="stage-box receipt-verified">
                <div className="panel-header-row">
                  <strong>Appointment {selectedAppt.appointment_id}</strong>
                  <button
                    type="button"
                    className="btn-link"
                    onClick={() => {
                      setSelectedAppt(null);
                      setIssuedCredential(null);
                    }}
                  >
                    Close
                  </button>
                </div>
                <p className="muted-caption">
                  Clinic: {selectedAppt.clinic_name} · Operation: <code>{selectedAppt.operation_id}</code> ·
                  Time: {formatIstTimestamp(selectedAppt.slot_start_ist)} · Attendance:{" "}
                  <strong>{selectedAppt.attendance_status ?? selectedAppt.status}</strong> · Reason:{" "}
                  {selectedAppt.reason}
                </p>

                <div className="lifecycle-action-row" style={{ marginTop: "0.75rem" }}>
                  {hasStaffPermission(staff, "record_consultation_completion") &&
                    selectedAppt.attendance_status !== "consultation_completed" && (
                      <div className="inline-form-stack">
                        <input
                          type="text"
                          value={completeNote}
                          onChange={(e) => setCompleteNote(e.target.value)}
                          placeholder="Consultation completion note (optional)"
                        />
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={actionBusy}
                          onClick={async () => {
                            if (!token || actionBusy) return;
                            setActionBusy(true);
                            setErrorBanner(null);
                            try {
                              await staffApi.completeConsultation(
                                token,
                                selectedAppt.appointment_id,
                                completeNote.trim() || undefined,
                              );
                              setCompleteNote("");
                              setSelectedAppt((prev) =>
                                prev
                                  ? {
                                      ...prev,
                                      attendance_status: "consultation_completed",
                                      status: "completed",
                                    }
                                  : null,
                              );
                              setNoticeBanner("Consultation marked completed.");
                              await refreshActiveTab();
                            } catch (err) {
                              if (!handleAuthFailure(err)) {
                                setErrorBanner(
                                  err instanceof Error ? err.message : "Failed to complete consultation.",
                                );
                              }
                            } finally {
                              setActionBusy(false);
                            }
                          }}
                        >
                          Mark Consultation Completed
                        </button>
                      </div>
                    )}

                  {hasStaffPermission(staff, "issue_synthetic_access_code") && selectedAppt.patient_id && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={actionBusy}
                      onClick={async () => {
                        if (!token || !selectedAppt.patient_id || actionBusy) return;
                        setActionBusy(true);
                        setErrorBanner(null);
                        try {
                          const cred = await staffApi.issuePatientAccessCredential(
                            token,
                            selectedAppt.patient_id,
                            { scope: "returning_and_representative", expires_days: 90 },
                          );
                          setIssuedCredential(cred);
                          setNoticeBanner("One-time synthetic returning-patient access pass issued.");
                        } catch (err) {
                          if (!handleAuthFailure(err)) {
                            setErrorBanner(
                              err instanceof Error ? err.message : "Failed to issue access pass.",
                            );
                          }
                        } finally {
                          setActionBusy(false);
                        }
                      }}
                    >
                      Issue Returning Pass
                    </button>
                  )}
                </div>

                {issuedCredential && (
                  <div className="access-code-box" style={{ marginTop: "0.75rem" }}>
                    <strong>One-Time Synthetic Access Pass ({issuedCredential.scope})</strong>
                    <div className="access-code-display">{issuedCredential.access_code}</div>
                    <p className="muted-caption">{issuedCredential.prototype_notice}</p>
                  </div>
                )}

                {hasStaffPermission(staff, "record_followup_provenance") &&
                  (selectedAppt.attendance_status === "consultation_completed" ||
                    selectedAppt.status === "completed") && (
                    <form
                      className="inline-form-stack"
                      style={{ marginTop: "0.85rem", borderTop: "1px solid var(--border)", paddingTop: "0.75rem" }}
                      onSubmit={async (e) => {
                        e.preventDefault();
                        if (!token || actionBusy || !followupProvenance.trim()) return;
                        setActionBusy(true);
                        setErrorBanner(null);
                        try {
                          const created = await staffApi.createFollowup(token, {
                            source_appointment_id: selectedAppt.appointment_id,
                            clinician_instruction_provenance: followupProvenance.trim(),
                            instruction_type: followupType,
                            interval_value:
                              followupType === "after_days" ||
                              followupType === "after_weeks" ||
                              followupType === "after_months"
                                ? Number(followupInterval || "7")
                                : undefined,
                            specific_date_ist:
                              followupType === "specific_date" ? followupSpecificDate.trim() : undefined,
                            condition_label:
                              followupType === "conditional" ? followupConditionLabel.trim() : undefined,
                            condition_code:
                              followupType === "conditional" ? "custom_clinician_condition" : undefined,
                            enable_reminders: followupEnableReminders,
                            allow_alternative_provider: followupAllowAltProvider,
                          });
                          setFollowupProvenance("");
                          setNoticeBanner(
                            `Follow-up recorded (${created.status}${
                              created.recommended_date_display ? ` · ${created.recommended_date_display}` : ""
                            }).`,
                          );
                          await refreshActiveTab();
                        } catch (err) {
                          if (!handleAuthFailure(err)) {
                            setErrorBanner(
                              err instanceof Error ? err.message : "Failed to record follow-up.",
                            );
                          }
                        } finally {
                          setActionBusy(false);
                        }
                      }}
                    >
                      <strong>Record Clinician-Ordered Follow-Up</strong>
                      <input
                        type="text"
                        required
                        value={followupProvenance}
                        onChange={(e) => setFollowupProvenance(e.target.value)}
                        placeholder="Clinician instruction provenance (e.g. Dr. Nair OPD note: recheck BP in 7 days)"
                      />
                      <div className="filter-bar">
                        <select
                          value={followupType}
                          onChange={(e) =>
                            setFollowupType(e.target.value as typeof followupType)
                          }
                        >
                          <option value="after_days">After N Days</option>
                          <option value="after_weeks">After N Weeks</option>
                          <option value="after_months">After N Months</option>
                          <option value="specific_date">Specific Date (IST)</option>
                          <option value="conditional">Conditional (After Lab/Test)</option>
                        </select>
                        {(followupType === "after_days" ||
                          followupType === "after_weeks" ||
                          followupType === "after_months") && (
                          <input
                            type="number"
                            min={1}
                            max={365}
                            value={followupInterval}
                            onChange={(e) => setFollowupInterval(e.target.value)}
                            aria-label="Follow-up interval value"
                          />
                        )}
                        {followupType === "specific_date" && (
                          <input
                            type="date"
                            required
                            value={followupSpecificDate}
                            onChange={(e) => setFollowupSpecificDate(e.target.value)}
                            aria-label="Follow-up specific date"
                          />
                        )}
                        {followupType === "conditional" && (
                          <input
                            type="text"
                            required
                            value={followupConditionLabel}
                            onChange={(e) => setFollowupConditionLabel(e.target.value)}
                            placeholder="Condition (e.g. After blood test results are ready)"
                          />
                        )}
                      </div>
                      <label className="checkbox-row">
                        <input
                          type="checkbox"
                          checked={followupEnableReminders}
                          onChange={(e) => setFollowupEnableReminders(e.target.checked)}
                        />
                        <span>Schedule automatic reminders (requires patient reminder consent)</span>
                      </label>
                      <label className="checkbox-row">
                        <input
                          type="checkbox"
                          checked={followupAllowAltProvider}
                          onChange={(e) => setFollowupAllowAltProvider(e.target.checked)}
                        />
                        <span>Allow alternative same-department doctor if preferred clinician is unavailable</span>
                      </label>
                      <button type="submit" className="btn btn-primary btn-sm" disabled={actionBusy}>
                        Save Follow-Up Instruction
                      </button>
                    </form>
                  )}
              </div>
            )}
          </div>
        )}

        {activeTab === "followups" && (
          <div className="staff-section-stack">
            {followupAnalytics && (
              <div className="staff-kpi-grid">
                <div className="kpi-card">
                  <span>Recommended</span>
                  <strong>{followupAnalytics.followups_recommended}</strong>
                </div>
                <div className="kpi-card">
                  <span>Due Today</span>
                  <strong>{followupAnalytics.due_today_count}</strong>
                </div>
                <div className="kpi-card">
                  <span>Overdue</span>
                  <strong className={followupAnalytics.overdue_count > 0 ? "text-danger" : ""}>
                    {followupAnalytics.overdue_count}
                  </strong>
                </div>
                <div className="kpi-card">
                  <span>Awaiting Clarification</span>
                  <strong>{followupAnalytics.awaiting_clarification_count}</strong>
                </div>
                <div className="kpi-card">
                  <span>In-App Sent</span>
                  <strong>{followupAnalytics.notifications_created_in_app}</strong>
                </div>
                <div className="kpi-card">
                  <span>Rebooked (Verified)</span>
                  <strong>{followupAnalytics.followups_rebooked_verified}</strong>
                </div>
                <div className="kpi-card">
                  <span>Opt-Outs</span>
                  <strong>{followupAnalytics.reminder_opt_out_count}</strong>
                </div>
                <div className="kpi-card">
                  <span>Needs Intervention</span>
                  <strong
                    className={
                      followupAnalytics.administrative_intervention_required > 0 ? "text-danger" : ""
                    }
                  >
                    {followupAnalytics.administrative_intervention_required}
                  </strong>
                </div>
              </div>
            )}

            <div className="filter-bar">
              <select
                value={followupBucket}
                aria-label="Filter follow-up bucket"
                onChange={(e) => setFollowupBucket(e.target.value)}
              >
                <option value="">All Follow-Ups</option>
                <option value="due_today">Due Today</option>
                <option value="upcoming">Upcoming Scheduled</option>
                <option value="awaiting_clarification">Awaiting Clarification</option>
                <option value="overdue">Overdue</option>
                <option value="intervention_needed">Intervention Needed</option>
                <option value="rebooked">Rebooked</option>
                <option value="completed">Completed</option>
                <option value="opted_out">Opted Out of Reminders</option>
              </select>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void refreshActiveTab()}
              >
                Filter Follow-Ups
              </button>
            </div>

            {followupList.length === 0 ? (
              <div className="empty-box">No follow-up records found for this filter.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Patient</th>
                      <th>Department / Doctor</th>
                      <th>Recommended Date</th>
                      <th>Status</th>
                      <th>Reminders</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {followupList.map((f) => (
                      <tr key={f.id}>
                        <td>
                          <strong>{f.patient_name}</strong>
                          <div className="muted-caption">{f.patient_mrn ?? "—"}</div>
                        </td>
                        <td>
                          {f.specialty} · {f.provider_name}
                          <div className="muted-caption">{f.clinician_instruction_provenance}</div>
                        </td>
                        <td>{f.recommended_date_display ?? f.condition_label ?? "Conditional"}</td>
                        <td>
                          <span className="pill-badge">{f.status}</span>
                          {f.requires_staff_intervention && (
                            <div className="text-danger">{f.intervention_reason ?? "Intervention needed"}</div>
                          )}
                        </td>
                        <td>
                          Consent: {f.reminder_consent_status}
                          <div className="muted-caption">
                            Pending: {f.pending_reminder_jobs} · Sent: {f.sent_notifications}
                          </div>
                        </td>
                        <td>
                          <div className="lifecycle-action-row">
                            {hasStaffPermission(staff, "trigger_demo_reminders") &&
                              !f.linked_appointment_id &&
                              f.status !== "withdrawn" &&
                              f.status !== "cancelled" && (
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  disabled={actionBusy}
                                  onClick={async () => {
                                    if (!token || actionBusy) return;
                                    setActionBusy(true);
                                    setErrorBanner(null);
                                    try {
                                      const run = await staffApi.triggerDemoReminders(token, {
                                        followup_id: f.id,
                                        reminder_type: "due_date",
                                        run_worker_now: true,
                                      });
                                      setNoticeBanner(
                                        `Reminder worker executed: claimed=${run.claimed}, sent_in_app=${run.sent_in_app}, suppressed=${run.suppressed}, retried=${run.retried}, escalated=${run.escalated}.`,
                                      );
                                      await refreshActiveTab();
                                    } catch (err) {
                                      if (!handleAuthFailure(err)) {
                                        setErrorBanner(
                                          err instanceof Error ? err.message : "Failed to trigger reminders.",
                                        );
                                      }
                                    } finally {
                                      setActionBusy(false);
                                    }
                                  }}
                                >
                                  Trigger Due Reminder
                                </button>
                              )}
                            {hasStaffPermission(staff, "amend_followup") && (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                onClick={() => {
                                  setAmendFollowupTarget(f);
                                  setAmendDateIst(f.recommended_date_ist ?? "");
                                  setAmendStatus(f.status);
                                  setAmendAllowAlt(f.allow_alternative_provider);
                                  setAmendReason("");
                                }}
                              >
                                Amend
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {amendFollowupTarget && hasStaffPermission(staff, "amend_followup") && (
              <form
                className="stage-box"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!token || actionBusy || !amendReason.trim()) return;
                  setActionBusy(true);
                  setErrorBanner(null);
                  try {
                    await staffApi.amendFollowup(token, amendFollowupTarget.id, {
                      recommended_date_ist: amendDateIst.trim() || undefined,
                      status: amendStatus || undefined,
                      allow_alternative_provider: amendAllowAlt,
                      amendment_reason: amendReason.trim(),
                    });
                    setAmendFollowupTarget(null);
                    setAmendReason("");
                    setNoticeBanner("Follow-up amended and reminders synchronized.");
                    await refreshActiveTab();
                  } catch (err) {
                    if (!handleAuthFailure(err)) {
                      setErrorBanner(err instanceof Error ? err.message : "Amendment failed.");
                    }
                  } finally {
                    setActionBusy(false);
                  }
                }}
              >
                <div className="panel-header-row">
                  <strong>Amend Follow-Up for {amendFollowupTarget.patient_name}</strong>
                  <button
                    type="button"
                    className="btn-link"
                    onClick={() => setAmendFollowupTarget(null)}
                  >
                    Close
                  </button>
                </div>
                <div className="inline-form-stack">
                  <input
                    type="date"
                    value={amendDateIst}
                    onChange={(e) => setAmendDateIst(e.target.value)}
                    aria-label="Amended follow-up date"
                  />
                  <select value={amendStatus} onChange={(e) => setAmendStatus(e.target.value)}>
                    <option value="scheduled">scheduled</option>
                    <option value="due">due</option>
                    <option value="awaiting_clarification">awaiting_clarification</option>
                    <option value="overdue">overdue</option>
                    <option value="withdrawn">withdrawn</option>
                    <option value="cancelled">cancelled</option>
                  </select>
                  <label className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={amendAllowAlt}
                      onChange={(e) => setAmendAllowAlt(e.target.checked)}
                    />
                    <span>Allow alternative provider</span>
                  </label>
                  <input
                    type="text"
                    required
                    value={amendReason}
                    onChange={(e) => setAmendReason(e.target.value)}
                    placeholder="Audit reason for amendment (required)"
                  />
                  <button type="submit" className="btn btn-primary btn-sm" disabled={actionBusy}>
                    Save Amendment
                  </button>
                </div>
              </form>
            )}
          </div>
        )}

        {activeTab === "recoveries" && (
          <div className="staff-section-stack">
            <div className="filter-bar">
              <select
                value={recoveryStatusFilter}
                aria-label="Filter recovery state"
                onChange={(e) => setRecoveryStatusFilter(e.target.value)}
              >
                <option value="">All Recovery States</option>
                <option value="scheduled">Scheduled</option>
                <option value="in_progress">In Progress</option>
                <option value="recovered">Recovered</option>
                <option value="escalated">Escalated</option>
                <option value="terminal_failed">Terminal Failed</option>
              </select>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => void refreshActiveTab()}
              >
                Filter Recoveries
              </button>
            </div>

            {!recoveries || recoveries.items.length === 0 ? (
              <div className="empty-box">No autonomous recovery operations found for this filter.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Operation ID</th>
                      <th>Action / Recovery</th>
                      <th>Attempts</th>
                      <th>Failure Code</th>
                      <th>Escalation Reason</th>
                      <th>Timeline</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recoveries.items.map((op) => (
                      <tr key={op.operation_id}>
                        <td><code>{op.operation_id.slice(0, 8)}…</code></td>
                        <td>{op.action_status} / <strong>{op.recovery_status}</strong></td>
                        <td>{op.recovery_attempts} (epoch {op.lease_epoch})</td>
                        <td>{op.last_failure_code ?? "—"}</td>
                        <td>{op.escalation_reason ?? "—"}</td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={async () => {
                              if (!token) return;
                              const det = await staffApi.getRecoveryDetail(token, op.operation_id);
                              setSelectedRecovery(det);
                            }}
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {selectedRecovery && (
              <div className="ownership-timeline-box">
                <div className="panel-header-row">
                  <h3 className="sub-heading">
                    Recovery Attempt Timeline ({selectedRecovery.operation.operation_id})
                  </h3>
                  <button
                    type="button"
                    className="btn-link"
                    onClick={() => setSelectedRecovery(null)}
                  >
                    Close
                  </button>
                </div>
                {selectedRecovery.attempt_history.length === 0 ? (
                  <p className="muted-copy">No recorded worker events for this operation.</p>
                ) : (
                  <ol className="timeline-list">
                    {selectedRecovery.attempt_history.map((ev) => (
                      <li key={ev.event_id} className="timeline-item status-completed">
                        <span className="timeline-dot" aria-hidden="true" />
                        <div className="timeline-body">
                          <div className="timeline-head">
                            <span className="timeline-title">{ev.action}</span>
                            <span className="timeline-pill pill-recovery">{ev.actor_type}</span>
                          </div>
                          {ev.reason && <p className="timeline-detail">{ev.reason}</p>}
                          <div className="timeline-meta">
                            <span>{formatIstTimestamp(ev.created_at) ?? ev.created_at}</span>
                            <span>Actor: {ev.actor_id}</span>
                          </div>
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </div>
        )}

        {activeTab === "handoffs" && (
          <StaffHandoffWorkspace
            staff={staff}
            items={handoffs}
            selectedDetail={selectedHandoff}
            workloadStaff={workload?.staff_members ?? []}
            busyAction={actionBusy}
            statusFilter={handoffFilters.statusFilter}
            priorityFilter={handoffFilters.priorityFilter}
            overdueOnly={handoffFilters.overdueOnly}
            assignedToMe={handoffFilters.assignedToMe}
            search={handoffFilters.search}
            sortBy={handoffFilters.sortBy}
            onFilterChange={(patch) => setHandoffFilters((prev) => ({ ...prev, ...patch }))}
            onSelectTicket={async (tid) => {
              if (!token) return;
              const det = await staffApi.getHandoffDetail(token, tid);
              setSelectedHandoff(det);
            }}
            onAcknowledge={(t) =>
              runHandoffMutation(
                () => staffApi.acknowledgeHandoff(token!, t.ticket_id, { expected_version: t.version }),
                `Ticket ${t.ticket_id.slice(0, 8)}… acknowledged and claimed.`,
              )
            }
            onProgress={(t, note) =>
              runHandoffMutation(
                () =>
                  staffApi.updateHandoffProgress(token!, t.ticket_id, {
                    progress_note: note,
                    expected_version: t.version,
                  }),
                `Ticket ${t.ticket_id.slice(0, 8)}… marked in progress.`,
              )
            }
            onReassign={(t, targetId, reason) =>
              runHandoffMutation(
                () =>
                  staffApi.reassignHandoff(token!, t.ticket_id, {
                    target_staff_id: targetId,
                    reason,
                    expected_version: t.version,
                  }),
                `Ticket ${t.ticket_id.slice(0, 8)}… reassigned cleanly.`,
              )
            }
            onResolve={(t, notes) =>
              runHandoffMutation(
                () =>
                  staffApi.resolveHandoff(token!, t.ticket_id, {
                    resolution_notes: notes,
                    expected_version: t.version,
                  }),
                `Ticket ${t.ticket_id.slice(0, 8)}… resolved.`,
              )
            }
            onEscalate={(t, reason, prio) =>
              runHandoffMutation(
                () =>
                  staffApi.escalateHandoff(token!, t.ticket_id, {
                    reason,
                    priority: prio,
                    expected_version: t.version,
                  }),
                `Ticket ${t.ticket_id.slice(0, 8)}… escalated.`,
              )
            }
          />
        )}

        {activeTab === "sla" && (
          <div className="staff-section-stack">
            <div className="kpi-grid">
              <div className="kpi-card kpi-alert">
                <span className="kpi-label">Unacknowledged Overdue</span>
                <strong className="kpi-value">{slaSummary?.unacknowledged_overdue ?? "—"}</strong>
              </div>
              <div className="kpi-card kpi-alert">
                <span className="kpi-label">Active Unresolved Overdue</span>
                <strong className="kpi-value">
                  {slaSummary?.acknowledged_or_in_progress_overdue ?? "—"}
                </strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Escalated Overdue Total</span>
                <strong className="kpi-value">{slaSummary?.total_escalated_overdue ?? "—"}</strong>
              </div>
            </div>
            <p className="muted-caption">{slaSummary?.disclaimer ?? ""}</p>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Ticket</th>
                    <th>Priority / Status</th>
                    <th>Owner</th>
                    <th>Ack Deadline</th>
                    <th>Resolution Deadline</th>
                  </tr>
                </thead>
                <tbody>
                  {handoffs
                    .filter((t) => t.status !== "resolved")
                    .map((t) => {
                      const ackCd = formatSlaDeadlineCountdown(t.ack_sla_due_at, nowTickMs);
                      const resCd = formatSlaDeadlineCountdown(t.resolution_sla_due_at, nowTickMs);
                      return (
                        <tr key={t.ticket_id}>
                          <td><code>{t.ticket_id.slice(0, 8)}…</code></td>
                          <td>{t.priority} · {t.status}</td>
                          <td>{t.assigned_staff_name ?? "Unassigned"}</td>
                          <td className={ackCd.overdue && t.status === "open" ? "text-danger" : ""}>
                            {t.status === "open" ? ackCd.text : "Acknowledged"}
                          </td>
                          <td className={resCd.overdue ? "text-danger" : ""}>{resCd.text}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab === "workload" && (
          <div className="staff-section-stack">
            {!workload || workload.staff_members.length === 0 ? (
              <div className="empty-box">No staff workload records available in your scope.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Staff Member</th>
                      <th>Role</th>
                      <th>Status</th>
                      <th>Assigned</th>
                      <th>In Progress</th>
                      <th>Unresolved</th>
                      <th>Overdue</th>
                      <th>Resolved (24h)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {workload.staff_members.map((m) => (
                      <tr key={m.user_id}>
                        <td><strong>{m.full_name}</strong></td>
                        <td>{m.role}</td>
                        <td>{m.is_active ? "Active" : "Disabled"}</td>
                        <td>{m.assigned_count}</td>
                        <td>{m.active_count}</td>
                        <td>{m.unresolved_count}</td>
                        <td className={m.overdue_assigned_count > 0 ? "text-danger" : ""}>
                          {m.overdue_assigned_count}
                        </td>
                        <td>{m.recently_resolved_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === "analytics" && (
          <StaffAnalyticsPanel
            analytics={analytics}
            operational={operationalAnalytics}
            loading={loading}
            dateFrom={analyticsFrom}
            dateTo={analyticsTo}
            includeTestFixtures={analyticsIncludeTest}
            languageFilter={analyticsLangFilter}
            providerFilter={analyticsProvFilter}
            onDateFromChange={setAnalyticsFrom}
            onDateToChange={setAnalyticsTo}
            onToggleTestFixtures={setAnalyticsIncludeTest}
            onLanguageFilterChange={setAnalyticsLangFilter}
            onProviderFilterChange={setAnalyticsProvFilter}
            onApplyFilters={() => void refreshActiveTab()}
          />
        )}

        {activeTab === "quality_evaluation" && (
          <StaffQualityEvaluationPanel
            staff={staff}
            runsList={evalRunsList}
            selectedRun={selectedEvalRun}
            loading={loading}
            actionBusy={actionBusy}
            onSelectRun={async (runId) => {
              if (!token) return;
              const det = await staffApi.getQualityEvaluationRunDetail(token, runId);
              setSelectedEvalRun(det);
            }}
            onSubmitReview={async (resultId, revStatus, notes) => {
              if (!token || !selectedEvalRun) return;
              setActionBusy(true);
              setErrorBanner(null);
              try {
                await staffApi.addQualityEvaluationReview(token, resultId, {
                  review_status: revStatus,
                  review_notes: notes,
                });
                const refreshed = await staffApi.getQualityEvaluationRunDetail(
                  token,
                  selectedEvalRun.run.run_id,
                );
                setSelectedEvalRun(refreshed);
                setNoticeBanner("Quality review note appended.");
              } catch (err) {
                setErrorBanner(err instanceof ApiClientError ? err.message : "Failed to save review.");
              } finally {
                setActionBusy(false);
              }
            }}
          />
        )}

        {activeTab === "audit" && (
          <div className="staff-section-stack">
            {!auditList || auditList.items.length === 0 ? (
              <div className="empty-box">No accountability audit records found.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Timestamp (IST)</th>
                      <th>Actor</th>
                      <th>Action</th>
                      <th>Transition</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {auditList.items.map((ev) => (
                      <tr key={ev.event_id}>
                        <td>{formatIstTimestamp(ev.created_at) ?? ev.created_at}</td>
                        <td>{ev.actor_type} ({ev.actor_id.slice(0, 10)})</td>
                        <td><strong>{ev.action}</strong></td>
                        <td>
                          {ev.previous_state || ev.new_state
                            ? `${ev.previous_state ?? "—"} → ${ev.new_state ?? "—"}`
                            : "—"}
                        </td>
                        <td>{ev.reason ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === "callbacks" && (
          <div className="staff-section-stack">
            <div className="filter-row" style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
              <select value={cbQueueFilter} onChange={(e) => setCbQueueFilter(e.target.value)} aria-label="Filter callbacks by department queue">
                <option value="">All Department Queues</option>
                <option value="reception">Reception</option>
                <option value="appointment_assistance">Appointment Assistance</option>
                <option value="billing_insurance">Billing &amp; Insurance</option>
                <option value="diagnostics">Diagnostics</option>
                <option value="clinical_assistance">Clinical Assistance</option>
              </select>
              <select value={cbPriorityFilter} onChange={(e) => setCbPriorityFilter(e.target.value)} aria-label="Filter callbacks by priority">
                <option value="">All Priorities</option>
                <option value="urgent">Urgent</option>
                <option value="normal">Normal</option>
              </select>
              <button type="button" className="btn btn-secondary" onClick={() => void refreshActiveTab()}>
                Apply Filter
              </button>
              {callbacksBoard && (
                <span className="kv-chip">
                  Overdue Callback Windows (distinct from Handoff SLA):{" "}
                  <strong>{callbacksBoard.overdue_window_count}</strong>
                </span>
              )}
            </div>

            {!callbacksBoard || callbacksBoard.items.length === 0 ? (
              <div className="empty-box">No synthetic callback requests found in your authorized clinic scope.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Reference</th>
                      <th>Queue</th>
                      <th>Priority</th>
                      <th>Preferred Window (IST)</th>
                      <th>Status</th>
                      <th>Owner</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {callbacksBoard.items.map((cb) => (
                      <tr key={cb.callback_id}>
                        <td><code>{cb.callback_reference}</code></td>
                        <td>{cb.department_queue.replace("_", " ")}</td>
                        <td><strong>{cb.priority.toUpperCase()}</strong></td>
                        <td>
                          {cb.preferred_window_label_ist}
                          {cb.is_window_overdue ? " (Window Expired)" : ""}
                        </td>
                        <td><strong>{cb.status}</strong></td>
                        <td>{cb.assigned_staff_id ? cb.assigned_staff_id.slice(0, 8) : "Unassigned"}</td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={actionBusy}
                            onClick={async () => {
                              if (!token) return;
                              const det = await staffApi.getCallbackDetail(token, cb.callback_id);
                              setSelectedCallback(det);
                              setCbOutcomeNotes(det.callback.outcome_notes ?? "");
                            }}
                          >
                            Manage
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {selectedCallback && (
              <div className="stage-box" style={{ marginTop: "0.75rem" }}>
                <h3>
                  {selectedCallback.callback.callback_reference} — {selectedCallback.callback.department_queue} ({selectedCallback.callback.status})
                </h3>
                <p className="muted-caption">
                  Reason: {selectedCallback.callback.reason} · Contact: {selectedCallback.callback.contact_phone_e164} · Window: {selectedCallback.callback.preferred_window_label_ist}
                </p>
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.6rem", alignItems: "center" }}>
                  <input
                    type="text"
                    placeholder="Staff outcome notes (required to complete)"
                    value={cbOutcomeNotes}
                    onChange={(e) => setCbOutcomeNotes(e.target.value)}
                    disabled={actionBusy}
                  />
                  {(["acknowledged", "in_progress", "unable_to_reach", "completed", "cancelled"] as const).map((nextSt) => (
                    <button
                      key={nextSt}
                      type="button"
                      className="btn btn-secondary"
                      disabled={actionBusy || selectedCallback.callback.status === nextSt}
                      onClick={async () => {
                        if (!token) return;
                        setActionBusy(true);
                        setErrorBanner(null);
                        try {
                          const updated = await staffApi.updateCallback(
                            token,
                            selectedCallback.callback.callback_id,
                            {
                              new_status: nextSt,
                              outcome_notes: cbOutcomeNotes.trim() || null,
                              expected_version: selectedCallback.callback.version,
                            },
                          );
                          setSelectedCallback(updated);
                          setNoticeBanner(`Callback ${updated.callback.callback_reference} updated to ${updated.callback.status}.`);
                          void refreshActiveTab();
                        } catch (err) {
                          setErrorBanner(err instanceof ApiClientError ? err.message : "Callback update failed.");
                        } finally {
                          setActionBusy(false);
                        }
                      }}
                    >
                      Mark {nextSt.replace(/_/g, " ")}
                    </button>
                  ))}
                </div>
                <strong>Immutable Callback Timeline ({selectedCallback.history.length})</strong>
                <ul>
                  {selectedCallback.history.map((ev) => (
                    <li key={ev.event_id} className="muted-caption">
                      {ev.created_at_ist}: {ev.previous_status ?? "created"} → <strong>{ev.new_status}</strong> ({ev.actor_type}
                      {ev.notes ? ` — ${ev.notes}` : ""})
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {activeTab === "lab_reports" && (
          <div className="staff-section-stack">
            <div className="filter-row" style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
              <select
                value={labStatusFilter}
                onChange={(e) => setLabStatusFilter(e.target.value)}
                aria-label="Filter laboratory reports by status"
              >
                <option value="">All Statuses</option>
                <option value="ordered">Ordered</option>
                <option value="sample_collected">Sample Collected</option>
                <option value="processing">Processing</option>
                <option value="ready">Ready</option>
                <option value="delayed">Delayed</option>
                <option value="cancelled">Cancelled</option>
              </select>
              <button type="button" className="btn btn-secondary" onClick={() => void refreshActiveTab()}>
                Apply Filter
              </button>
              <span className="kv-chip">Synthetic Demo Lab Statuses Only (Zero Clinical Values)</span>
            </div>

            {!labReports || labReports.items.length === 0 ? (
              <div className="empty-box">No synthetic laboratory reports found in your authorized clinic scope.</div>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Reference</th>
                      <th>Patient</th>
                      <th>Test</th>
                      <th>Clinic</th>
                      <th>Status</th>
                      <th>Expected / Ready (IST)</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {labReports.items.map((rep) => (
                      <tr key={rep.report_id}>
                        <td><code>{rep.report_reference}</code></td>
                        <td>{rep.patient_name ?? rep.patient_id.slice(0, 8)}</td>
                        <td><strong>{rep.test_name}</strong></td>
                        <td>{rep.clinic_name}</td>
                        <td><strong>{rep.status}</strong></td>
                        <td>
                          {rep.status === "ready"
                            ? rep.ready_at_ist ?? "—"
                            : rep.expected_available_at_ist ?? "Unavailable"}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={actionBusy}
                            onClick={async () => {
                              if (!token) return;
                              const det = await staffApi.getLabReportDetail(token, rep.report_id);
                              setSelectedLabReport(det);
                              setLabDelayReason(det.report.delay_reason ?? "");
                            }}
                          >
                            Inspect / Update
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {selectedLabReport && (
              <div className="stage-box" style={{ marginTop: "0.75rem" }}>
                <h3>
                  {selectedLabReport.report.test_name} ({selectedLabReport.report.report_reference}) —{" "}
                  {selectedLabReport.report.status}
                </h3>
                {hasStaffPermission(staff, "update_lab_report_status") && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.6rem", alignItems: "center" }}>
                    <input
                      type="text"
                      placeholder="Delay reason (required if marking delayed)"
                      value={labDelayReason}
                      onChange={(e) => setLabDelayReason(e.target.value)}
                      disabled={actionBusy}
                    />
                    {(["sample_collected", "processing", "ready", "delayed", "cancelled"] as const).map((nextSt) => (
                      <button
                        key={nextSt}
                        type="button"
                        className="btn btn-secondary"
                        disabled={actionBusy || selectedLabReport.report.status === nextSt}
                        onClick={async () => {
                          if (!token) return;
                          setActionBusy(true);
                          setErrorBanner(null);
                          try {
                            const updated = await staffApi.updateLabReportStatus(
                              token,
                              selectedLabReport.report.report_id,
                              {
                                new_status: nextSt,
                                reason: labDelayReason.trim() || null,
                                expected_version: selectedLabReport.report.version,
                              },
                            );
                            setSelectedLabReport(updated);
                            setNoticeBanner(`Report ${updated.report.report_reference} updated to ${updated.report.status}.`);
                            void refreshActiveTab();
                          } catch (err) {
                            setErrorBanner(err instanceof ApiClientError ? err.message : "Status update failed.");
                          } finally {
                            setActionBusy(false);
                          }
                        }}
                      >
                        Mark {nextSt.replace("_", " ")}
                      </button>
                    ))}
                  </div>
                )}
                <strong>Immutable Status Audit History ({selectedLabReport.history.length})</strong>
                <ul>
                  {selectedLabReport.history.map((ev) => (
                    <li key={ev.event_id} className="muted-caption">
                      {ev.created_at_ist}: {ev.previous_status ?? "created"} → <strong>{ev.new_status}</strong> ({ev.actor_type}
                      {ev.reason ? ` — ${ev.reason}` : ""})
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {activeTab === "notifications" && (
          <div className="staff-panel">
            <div className="staff-panel-header">
              <div>
                <h3>Transactional Email Notifications</h3>
                <p className="muted-caption">
                  {emailNotifications?.provider_mode_note ??
                    "Clinic-scoped masked transactional email queue. Provider acceptance is never classified as confirmed inbox delivery."}
                </p>
              </div>
              <div className="staff-inline-controls">
                <label className="staff-filter-label">
                  Status:
                  <select
                    value={notifStatusFilter}
                    onChange={(e) => setNotifStatusFilter(e.target.value)}
                  >
                    <option value="">All statuses</option>
                    <option value="pending">Pending</option>
                    <option value="provider_accepted">Provider Accepted</option>
                    <option value="delivered">Delivered</option>
                    <option value="failed">Failed</option>
                    <option value="suppressed">Suppressed</option>
                    <option value="uncertain">Uncertain</option>
                  </select>
                </label>
              </div>
            </div>

            {!emailNotifications || emailNotifications.items.length === 0 ? (
              <p className="muted-caption">
                No email notification jobs recorded for the selected clinic and filter.
              </p>
            ) : (
              <div className="staff-table-wrap">
                <table className="staff-table">
                  <thead>
                    <tr>
                      <th>Notification Type</th>
                      <th>Recipient (Masked)</th>
                      <th>Operation / Appt</th>
                      <th>Scheduled (IST)</th>
                      <th>Provider Status</th>
                      <th>Retries</th>
                      <th>Failure / Suppression</th>
                      <th>Delivery Evidence</th>
                    </tr>
                  </thead>
                  <tbody>
                    {emailNotifications.items.map((job) => (
                      <tr key={job.job_id}>
                        <td>
                          <strong>{job.notification_type}</strong>
                          <div className="muted-caption">
                            {job.recipient_type} • {job.language_code}
                          </div>
                        </td>
                        <td>
                          <code>{job.recipient_masked}</code>
                        </td>
                        <td className="muted-caption">
                          {job.related_operation_id
                            ? `Op ${job.related_operation_id.slice(0, 8)}`
                            : job.related_appointment_id
                              ? `Appt ${job.related_appointment_id.slice(0, 8)}`
                              : "—"}
                        </td>
                        <td className="muted-caption">{job.scheduled_for_ist}</td>
                        <td>
                          <span className={`badge badge-${job.status}`}>{job.status}</span>
                          <div className="muted-caption">{job.provider_name}</div>
                        </td>
                        <td>
                          {job.attempts} / {job.max_attempts}
                        </td>
                        <td className="muted-caption">
                          {job.suppression_reason ??
                            job.last_error_code ??
                            job.last_error_message ??
                            "—"}
                        </td>
                        <td className="muted-caption">
                          {job.provider_message_id ? (
                            <code>{job.provider_message_id}</code>
                          ) : (
                            "—"
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === "knowledge" && (
          <div className="staff-section-stack">
            {!knowledgeCatalog ? (
              <div className="empty-box">Loading hospital knowledge base catalog...</div>
            ) : (
              <>
                <div className="collected-box">
                  <span className="kv-chip">
                    Version: <strong>{knowledgeCatalog.kb_version}</strong>
                  </span>
                  <span className="kv-chip">
                    Effective: <strong>{knowledgeCatalog.effective_date}</strong>
                  </span>
                  <span className="kv-chip">
                    Status: <strong>{knowledgeCatalog.review_status}</strong>
                  </span>
                  <span className="kv-chip">
                    Entries: <strong>{knowledgeCatalog.total_entries}</strong>
                  </span>
                  <span className="kv-chip">Read-Only Synthetic Demo Policy Catalog</span>
                </div>
                <div className="table-scroll">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Entry ID</th>
                        <th>Clinic</th>
                        <th>Department</th>
                        <th>Category</th>
                        <th>Languages</th>
                        <th>Source Ref</th>
                        <th>Escalation</th>
                      </tr>
                    </thead>
                    <tbody>
                      {knowledgeCatalog.entries.map((entry) => (
                        <tr key={entry.entry_id}>
                          <td><strong>{entry.entry_id}</strong></td>
                          <td>{entry.clinic_name}</td>
                          <td>{entry.department}</td>
                          <td>{entry.category}</td>
                          <td>{entry.supported_languages.join(", ")}</td>
                          <td>{entry.source_reference} ({entry.version})</td>
                          <td>{entry.escalation_destination}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="stage-box" style={{ marginTop: "0.75rem" }}>
                  <h3>Versioned Hospital Knowledge Management ({kbRevisions?.total ?? 0} revisions)</h3>
                  <p className="muted-caption">
                    Patients only receive <strong>published</strong> revisions. Drafts and archived
                    revisions are never served to patients.
                    {!hasStaffPermission(staff, "publish_knowledge")
                      ? " (Read-only view for your role — Supervisor/Admin required to draft or publish.)"
                      : ""}
                  </p>

                  {hasStaffPermission(staff, "edit_knowledge_draft") && (
                    <div
                      style={{
                        display: "grid",
                        gap: "0.45rem",
                        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                        marginBottom: "0.75rem",
                      }}
                    >
                      <input
                        type="text"
                        placeholder="Entry Key (e.g. KB-VISIT-HOURS-GENERAL)"
                        value={kbDraftKey}
                        onChange={(e) => setKbDraftKey(e.target.value)}
                        disabled={actionBusy}
                      />
                      <input
                        type="text"
                        placeholder="Department"
                        value={kbDraftDept}
                        onChange={(e) => setKbDraftDept(e.target.value)}
                        disabled={actionBusy}
                      />
                      <select
                        value={kbDraftCat}
                        onChange={(e) => setKbDraftCat(e.target.value)}
                        disabled={actionBusy}
                        aria-label="Knowledge category"
                      >
                        <option value="visiting_hours">visiting_hours</option>
                        <option value="directions">directions</option>
                        <option value="billing">billing</option>
                        <option value="insurance">insurance</option>
                        <option value="sample_collection">sample_collection</option>
                        <option value="policies">policies</option>
                      </select>
                      <input
                        type="text"
                        placeholder="Source Reference (e.g. SOP-VISIT-2026)"
                        value={kbDraftTitle}
                        onChange={(e) => setKbDraftTitle(e.target.value)}
                        disabled={actionBusy}
                      />
                      <input
                        type="text"
                        placeholder="Approved English Answer (en-IN)"
                        value={kbDraftEn}
                        onChange={(e) => setKbDraftEn(e.target.value)}
                        disabled={actionBusy}
                      />
                      <input
                        type="text"
                        placeholder="Review Notes"
                        value={kbDraftSummary}
                        onChange={(e) => setKbDraftSummary(e.target.value)}
                        disabled={actionBusy}
                      />
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={actionBusy || !kbDraftKey.trim() || !kbDraftTitle.trim() || !kbDraftEn.trim()}
                        onClick={async () => {
                          if (!token) return;
                          setActionBusy(true);
                          setErrorBanner(null);
                          try {
                            const created = await staffApi.createKnowledgeDraft(token, {
                              entry_key: kbDraftKey.trim(),
                              clinic_id: staff.clinic_id ?? null,
                              clinic_name:
                                knowledgeCatalog?.clinics.find(
                                  (c) => c.clinic_id === staff.clinic_id,
                                )?.clinic_name ?? "CareLoop Demo Clinic",
                              department: kbDraftDept.trim() || "Reception",
                              category: kbDraftCat,
                              answers_json: { "en-IN": kbDraftEn.trim() },
                              source_reference: kbDraftTitle.trim(),
                              review_notes: kbDraftSummary.trim() || "Created draft via console",
                            });
                            setNoticeBanner(
                              `Draft ${created.entry_key} v${created.version_number} saved.`,
                            );
                            setKbDraftTitle("");
                            setKbDraftEn("");
                            setKbDraftSummary("");
                            void refreshActiveTab();
                          } catch (err) {
                            setErrorBanner(
                              err instanceof ApiClientError ? err.message : "Failed to save draft.",
                            );
                          } finally {
                            setActionBusy(false);
                          }
                        }}
                      >
                        Save Draft Revision
                      </button>
                    </div>
                  )}

                  {kbRevisions && kbRevisions.revisions.length > 0 && (
                    <div className="table-scroll">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Entry Key</th>
                            <th>Ver</th>
                            <th>Status</th>
                            <th>Source Ref</th>
                            <th>Updated (IST)</th>
                            <th>Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {kbRevisions.revisions.map((rev) => (
                            <tr key={rev.revision_id}>
                              <td><code>{rev.entry_key}</code></td>
                              <td>v{rev.version_number}</td>
                              <td><strong>{rev.status.toUpperCase()}</strong></td>
                              <td>{rev.source_reference}</td>
                              <td>{rev.updated_at_ist}</td>
                              <td style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                                {rev.status === "draft" &&
                                  hasStaffPermission(staff, "publish_knowledge") &&
                                  (kbPublishConfirmId === rev.revision_id ? (
                                    <button
                                      type="button"
                                      className="btn btn-primary btn-sm"
                                      disabled={actionBusy}
                                      onClick={async () => {
                                        if (!token) return;
                                        setActionBusy(true);
                                        setErrorBanner(null);
                                        try {
                                          await staffApi.publishKnowledgeRevision(
                                            token,
                                            rev.revision_id,
                                            {
                                              confirm_publish: true,
                                              expected_row_version: rev.row_version,
                                            },
                                          );
                                          setKbPublishConfirmId(null);
                                          setNoticeBanner(
                                            `Published ${rev.entry_key} v${rev.version_number}.`,
                                          );
                                          void refreshActiveTab();
                                        } catch (err) {
                                          setErrorBanner(
                                            err instanceof ApiClientError
                                              ? err.message
                                              : "Publish failed.",
                                          );
                                        } finally {
                                          setActionBusy(false);
                                        }
                                      }}
                                    >
                                      Confirm Publish
                                    </button>
                                  ) : (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={actionBusy}
                                      onClick={() => setKbPublishConfirmId(rev.revision_id)}
                                    >
                                      Review &amp; Publish
                                    </button>
                                  ))}
                                {rev.status !== "archived" &&
                                  hasStaffPermission(staff, "archive_knowledge") && (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={actionBusy}
                                      onClick={async () => {
                                        if (!token) return;
                                        setActionBusy(true);
                                        setErrorBanner(null);
                                        try {
                                          await staffApi.archiveKnowledgeRevision(
                                            token,
                                            rev.revision_id,
                                            {
                                              reason: "Archived via staff console",
                                              expected_row_version: rev.row_version,
                                            },
                                          );
                                          setNoticeBanner(
                                            `Archived ${rev.entry_key} v${rev.version_number}.`,
                                          );
                                          void refreshActiveTab();
                                        } catch (err) {
                                          setErrorBanner(
                                            err instanceof ApiClientError
                                              ? err.message
                                              : "Archive failed.",
                                          );
                                        } finally {
                                          setActionBusy(false);
                                        }
                                      }}
                                    >
                                      Archive
                                    </button>
                                  )}
                                {rev.status === "archived" &&
                                  hasStaffPermission(staff, "publish_knowledge") && (
                                    <button
                                      type="button"
                                      className="btn btn-secondary btn-sm"
                                      disabled={actionBusy}
                                      onClick={async () => {
                                        if (!token) return;
                                        setActionBusy(true);
                                        setErrorBanner(null);
                                        try {
                                          const rolled = await staffApi.rollbackKnowledgeEntry(
                                            token,
                                            rev.entry_key,
                                            rev.version_number,
                                            {
                                              confirm_publish: true,
                                              expected_row_version: rev.row_version,
                                            },
                                          );
                                          setNoticeBanner(
                                            `Rolled back ${rev.entry_key} to v${rev.version_number} (published as v${rolled.version_number}).`,
                                          );
                                          void refreshActiveTab();
                                        } catch (err) {
                                          setErrorBanner(
                                            err instanceof ApiClientError
                                              ? err.message
                                              : "Rollback failed.",
                                          );
                                        } finally {
                                          setActionBusy(false);
                                        }
                                      }}
                                    >
                                      Rollback to v{rev.version_number}
                                    </button>
                                  )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {kbRevisions && kbRevisions.audit_events.length > 0 && (
                    <div style={{ marginTop: "0.6rem" }}>
                      <strong>Immutable Knowledge Audit Trail ({kbRevisions.audit_events.length})</strong>
                      <ul>
                        {kbRevisions.audit_events.slice(0, 10).map((ev) => (
                          <li key={ev.event_id} className="muted-caption">
                            {ev.created_at_ist}: <strong>{ev.action}</strong> on{" "}
                            <code>{ev.entry_key}</code> v{ev.version_number} ({ev.previous_status ?? "new"} →{" "}
                            {ev.new_status}){ev.notes ? ` — ${ev.notes}` : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
