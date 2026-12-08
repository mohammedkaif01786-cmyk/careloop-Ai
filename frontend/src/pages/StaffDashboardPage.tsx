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
import type {
  StaffAnalyticsResponse,
  StaffAppointmentItem,
  StaffAuditListResponse,
  StaffAuthSession,
  StaffDashboardSummaryResponse,
  StaffHandoffDetailResponse,
  StaffHandoffTicketItem,
  StaffRecoveryDetailResponse,
  StaffRecoveryListResponse,
  StaffSlaSummaryResponse,
  StaffWorkloadResponse,
} from "../types/staff";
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
  const [analyticsFrom, setAnalyticsFrom] = useState("");
  const [analyticsTo, setAnalyticsTo] = useState("");
  const [analyticsIncludeTest, setAnalyticsIncludeTest] = useState(false);
  const [auditList, setAuditList] = useState<StaffAuditListResponse | null>(null);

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
        const res = await staffApi.getSummary(token);
        if (reqId !== loadSeqRef.current) return;
        setSummary(res);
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
        const res = await staffApi.getAnalytics(token, {
          date_from: analyticsFrom ? `${analyticsFrom}T00:00:00Z` : undefined,
          date_to: analyticsTo ? `${analyticsTo}T23:59:59Z` : undefined,
          include_synthetic_test_records: analyticsIncludeTest,
        });
        if (reqId !== loadSeqRef.current) return;
        setAnalytics(res);
      } else if (activeTab === "audit" && hasStaffPermission(freshMe, "view_audit_history")) {
        const res = await staffApi.getAudit(token, { limit: 60 });
        if (reqId !== loadSeqRef.current) return;
        setAuditList(res);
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
    analyticsTo,
    apptSearch,
    apptSpecialty,
    handleAuthFailure,
    handoffFilters,
    recoveryStatusFilter,
    staffUserId,
    token,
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
            <div className="kpi-grid">
              <div className="kpi-card">
                <span className="kpi-label">Verified Appointments</span>
                <strong className="kpi-value">{summary?.verified_bookings ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Pending Recoveries</span>
                <strong className="kpi-value">{summary?.pending_recoveries ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Recovered by Worker</span>
                <strong className="kpi-value">{summary?.recovered_operations ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Unresolved Escalated Ops</span>
                <strong className="kpi-value">{summary?.escalated_unresolved_operations ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Pending Handoffs</span>
                <strong className="kpi-value">{summary?.pending_handoffs ?? "—"}</strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Acknowledged / Active</span>
                <strong className="kpi-value">
                  {summary ? summary.acknowledged_handoffs + summary.in_progress_handoffs : "—"}
                </strong>
              </div>
              <div className="kpi-card">
                <span className="kpi-label">Resolved Handoffs</span>
                <strong className="kpi-value">{summary?.resolved_handoffs ?? "—"}</strong>
              </div>
              <div className="kpi-card kpi-alert">
                <span className="kpi-label">Overdue Requests</span>
                <strong className="kpi-value">{summary?.overdue_handoffs ?? "—"}</strong>
              </div>
            </div>
            <p className="muted-caption">
              Verified booking states, recovery states, and handoff resolution states are tracked
              independently in PostgreSQL. {summary?.sla_policy_summary.note ?? ""}
            </p>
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
                    onClick={() => setSelectedAppt(null)}
                  >
                    Close
                  </button>
                </div>
                <p className="muted-caption">
                  Clinic: {selectedAppt.clinic_name} · Operation: <code>{selectedAppt.operation_id}</code> ·
                  Time: {formatIstTimestamp(selectedAppt.slot_start_ist)} · Reason: {selectedAppt.reason}
                </p>
              </div>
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
            loading={loading}
            dateFrom={analyticsFrom}
            dateTo={analyticsTo}
            includeTestFixtures={analyticsIncludeTest}
            onDateFromChange={setAnalyticsFrom}
            onDateToChange={setAnalyticsTo}
            onToggleTestFixtures={setAnalyticsIncludeTest}
            onApplyFilters={() => void refreshActiveTab()}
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
      </section>
    </div>
  );
}
