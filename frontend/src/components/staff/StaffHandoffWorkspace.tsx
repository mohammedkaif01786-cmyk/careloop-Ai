import { useState } from "react";
import type {
  StaffHandoffDetailResponse,
  StaffHandoffTicketItem,
  StaffProfile,
  StaffWorkloadItem,
} from "../../types/staff";
import { formatIstTimestamp } from "../../utils/requestJourneyModel.ts";
import {
  formatSlaDeadlineCountdown,
  hasStaffPermission,
} from "../../utils/staffPermissions.ts";

interface StaffHandoffWorkspaceProps {
  staff: StaffProfile;
  items: StaffHandoffTicketItem[];
  selectedDetail: StaffHandoffDetailResponse | null;
  workloadStaff: StaffWorkloadItem[];
  busyAction: boolean;
  statusFilter: string;
  priorityFilter: string;
  overdueOnly: boolean;
  assignedToMe: boolean;
  search: string;
  sortBy: string;
  onFilterChange: (patch: Partial<{
    statusFilter: string;
    priorityFilter: string;
    overdueOnly: boolean;
    assignedToMe: boolean;
    search: string;
    sortBy: string;
  }>) => void;
  onSelectTicket: (ticketId: string) => void;
  onAcknowledge: (ticket: StaffHandoffTicketItem) => Promise<void>;
  onProgress: (ticket: StaffHandoffTicketItem, note: string) => Promise<void>;
  onReassign: (ticket: StaffHandoffTicketItem, targetStaffId: string, reason: string) => Promise<void>;
  onResolve: (ticket: StaffHandoffTicketItem, notes: string) => Promise<void>;
  onEscalate: (ticket: StaffHandoffTicketItem, reason: string, priority: "stat" | "urgent" | "normal") => Promise<void>;
}

export function StaffHandoffWorkspace({
  staff,
  items,
  selectedDetail,
  workloadStaff,
  busyAction,
  statusFilter,
  priorityFilter,
  overdueOnly,
  assignedToMe,
  search,
  sortBy,
  onFilterChange,
  onSelectTicket,
  onAcknowledge,
  onProgress,
  onReassign,
  onResolve,
  onEscalate,
}: StaffHandoffWorkspaceProps) {
  const [progressNote, setProgressNote] = useState("");
  const [resolutionNotes, setResolutionNotes] = useState("");
  const [reassignTargetId, setReassignTargetId] = useState("");
  const [reassignReason, setReassignReason] = useState("");
  const [escalateReason, setEscalateReason] = useState("");
  const [escalatePriority, setEscalatePriority] = useState<"stat" | "urgent" | "normal">("urgent");

  const canReassign = hasStaffPermission(staff, "reassign_handoff");
  const canEscalateAny = hasStaffPermission(staff, "escalate_any_handoff");
  const selected = selectedDetail?.ticket ?? null;
  const isOwner = Boolean(selected && selected.assigned_staff_id === staff.user_id);

  return (
    <div className="handoff-workspace-grid">
      <div className="handoff-list-col">
        <div className="filter-bar">
          <input
            type="search"
            value={search}
            placeholder="Search MRN, summary, ticket ID…"
            aria-label="Search handoff queue"
            onChange={(e) => onFilterChange({ search: e.target.value })}
          />
          <select
            value={statusFilter}
            aria-label="Filter by status"
            onChange={(e) => onFilterChange({ statusFilter: e.target.value })}
          >
            <option value="">All Statuses</option>
            <option value="open">Pending (Open)</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="in_progress">In Progress</option>
            <option value="resolved">Resolved</option>
          </select>
          <select
            value={priorityFilter}
            aria-label="Filter by priority"
            onChange={(e) => onFilterChange({ priorityFilter: e.target.value })}
          >
            <option value="">All Priorities</option>
            <option value="stat">STAT</option>
            <option value="urgent">Urgent</option>
            <option value="normal">Normal</option>
          </select>
          <select
            value={sortBy}
            aria-label="Sort handoffs"
            onChange={(e) => onFilterChange({ sortBy: e.target.value })}
          >
            <option value="smart">Smart Prioritization</option>
            <option value="sla_due_at">SLA Deadline</option>
            <option value="priority">Priority Level</option>
            <option value="created_at">Newest First</option>
          </select>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={overdueOnly}
              onChange={(e) => onFilterChange({ overdueOnly: e.target.checked })}
            />
            <span>Overdue only</span>
          </label>
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={assignedToMe}
              onChange={(e) => onFilterChange({ assignedToMe: e.target.checked })}
            />
            <span>Mine</span>
          </label>
        </div>

        {items.length === 0 ? (
          <div className="empty-box">No handoff requests match your current filters and scope.</div>
        ) : (
          <div className="ticket-cards">
            {items.map((t) => {
              const countdown = formatSlaDeadlineCountdown(
                t.status === "open" ? t.ack_sla_due_at ?? t.sla_due_at : t.resolution_sla_due_at ?? t.sla_due_at,
              );
              const isSelected = selected?.ticket_id === t.ticket_id;
              return (
                <button
                  key={t.ticket_id}
                  type="button"
                  className={`ticket-card ${isSelected ? "selected" : ""} ${
                    t.ack_overdue || t.resolution_overdue || t.sla_breached ? "overdue" : ""
                  }`}
                  onClick={() => onSelectTicket(t.ticket_id)}
                >
                  <div className="ticket-card-top">
                    <span className={`prio-pill prio-${t.priority}`}>{t.priority.toUpperCase()}</span>
                    <span className="status-badge">{t.status.replace("_", " ")}</span>
                    <span className="queue-tag">{t.destination_queue}</span>
                    {t.clinical_escalation_active && (
                      <span className="clinical-pill">Clinical Lock</span>
                    )}
                  </div>
                  <div className="ticket-summary">{t.summary}</div>
                  <div className="highlight-tags">
                    {t.highlight_reasons.slice(0, 4).map((hr) => (
                      <span key={hr} className="why-tag">
                        {hr}
                      </span>
                    ))}
                  </div>
                  <div className="ticket-meta-row">
                    <span>
                      Owner: <strong>{t.assigned_staff_name ?? "Unassigned"}</strong>
                    </span>
                    <span className={countdown.overdue ? "text-danger" : ""}>
                      {t.status === "resolved" ? "Closed" : countdown.text}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      <div className="handoff-detail-col">
        {!selected ? (
          <div className="empty-box">
            Select a handoff ticket on the left to view ownership accountability, SLA deadlines,
            related recovery operations, and take authorized action.
          </div>
        ) : (
          <div className="detail-panel-inner">
            <div className="panel-header-row">
              <div>
                <h3 className="section-heading">Ticket {selected.ticket_id.slice(0, 8)}…</h3>
                <p className="muted-caption">
                  Reason: <strong>{selected.reason_code}</strong> · Queue: {selected.destination_queue} ·
                  v{selected.version}
                </p>
              </div>
              <span className={`prio-pill prio-${selected.priority}`}>
                {selected.priority.toUpperCase()} · Score {selected.priority_score}
              </span>
            </div>

            <p>{selected.summary}</p>

            <dl className="summary-grid">
              <div className="summary-row">
                <dt>Status / Owner</dt>
                <dd>
                  {selected.status} · {selected.assigned_staff_name ?? "Unassigned"}
                </dd>
              </div>
              <div className="summary-row">
                <dt>Created</dt>
                <dd>{formatIstTimestamp(selected.created_at) ?? selected.created_at}</dd>
              </div>
              <div className="summary-row">
                <dt>Ack SLA / Res SLA</dt>
                <dd>
                  {formatIstTimestamp(selected.ack_sla_due_at) ?? "—"} /{" "}
                  {formatIstTimestamp(selected.resolution_sla_due_at) ?? "—"}
                </dd>
              </div>
              {selected.operation_id && (
                <div className="summary-row">
                  <dt>Linked Operation</dt>
                  <dd>
                    <code>{selected.operation_id}</code>
                  </dd>
                </div>
              )}
              {selected.escalation_reason && (
                <div className="summary-row">
                  <dt>Escalation Reason</dt>
                  <dd>{selected.escalation_reason}</dd>
                </div>
              )}
              {selected.resolution_notes && (
                <div className="summary-row">
                  <dt>Resolution Reason</dt>
                  <dd>{selected.resolution_notes}</dd>
                </div>
              )}
            </dl>

            {/* Authorized Handoff Action Controls */}
            {selected.status !== "resolved" && (
              <div className="staff-actions-box">
                {selected.status === "open" && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busyAction}
                    onClick={() => onAcknowledge(selected)}
                  >
                    {busyAction ? "Saving…" : "Acknowledge & Claim Ownership"}
                  </button>
                )}

                {(selected.status === "acknowledged" || selected.status === "in_progress") &&
                  (isOwner || canReassign) && (
                    <div className="inline-action-form">
                      <input
                        type="text"
                        value={progressNote}
                        placeholder="Update administrative handling progress (>= 3 chars)…"
                        onChange={(e) => setProgressNote(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={busyAction || progressNote.trim().length < 3}
                        onClick={async () => {
                          await onProgress(selected, progressNote.trim());
                          setProgressNote("");
                        }}
                      >
                        Mark In Progress
                      </button>
                    </div>
                  )}

                {(selected.status === "acknowledged" || selected.status === "in_progress") &&
                  (isOwner || canEscalateAny) && (
                    <div className="inline-action-form">
                      <input
                        type="text"
                        value={resolutionNotes}
                        placeholder="Meaningful resolution notes (>= 5 chars)…"
                        onChange={(e) => setResolutionNotes(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={busyAction || resolutionNotes.trim().length < 5}
                        onClick={async () => {
                          await onResolve(selected, resolutionNotes.trim());
                          setResolutionNotes("");
                        }}
                      >
                        Resolve Request
                      </button>
                    </div>
                  )}

                {canReassign && (
                  <div className="inline-action-form">
                    <select
                      value={reassignTargetId}
                      aria-label="Reassign to staff member"
                      onChange={(e) => setReassignTargetId(e.target.value)}
                    >
                      <option value="">Reassign to active staff…</option>
                      {workloadStaff
                        .filter((m) => m.is_active)
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.full_name} ({m.role})
                          </option>
                        ))}
                    </select>
                    <input
                      type="text"
                      value={reassignReason}
                      placeholder="Reassignment reason (>= 5 chars)…"
                      onChange={(e) => setReassignReason(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={busyAction || !reassignTargetId || reassignReason.trim().length < 5}
                      onClick={async () => {
                        await onReassign(selected, reassignTargetId, reassignReason.trim());
                        setReassignReason("");
                      }}
                    >
                      Reassign
                    </button>
                  </div>
                )}

                {(isOwner || canEscalateAny || selected.status === "open") && (
                  <div className="inline-action-form">
                    <select
                      value={escalatePriority}
                      aria-label="Escalation priority"
                      onChange={(e) =>
                        setEscalatePriority(e.target.value as "stat" | "urgent" | "normal")
                      }
                    >
                      <option value="urgent">Urgent</option>
                      <option value="stat">STAT</option>
                      <option value="normal">Normal</option>
                    </select>
                    <input
                      type="text"
                      value={escalateReason}
                      placeholder="Escalation reason (>= 5 chars)…"
                      onChange={(e) => setEscalateReason(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-danger-outline btn-sm"
                      disabled={busyAction || escalateReason.trim().length < 5}
                      onClick={async () => {
                        await onEscalate(selected, escalateReason.trim(), escalatePriority);
                        setEscalateReason("");
                      }}
                    >
                      Escalate
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Accountable Ownership Timeline (Never erases prior history) */}
            <div className="ownership-timeline-box">
              <h4 className="sub-heading">Handoff Accountability Timeline</h4>
              <ol className="timeline-list">
                {(selectedDetail?.ownership_history ?? []).map((ev) => (
                  <li key={ev.id} className="timeline-item status-completed">
                    <span className="timeline-dot" aria-hidden="true" />
                    <div className="timeline-body">
                      <div className="timeline-head">
                        <span className="timeline-title">
                          {ev.action} ({ev.previous_status ?? "new"} → {ev.new_status})
                        </span>
                        <span className="timeline-pill pill-handoff">{ev.actor_type}</span>
                      </div>
                      {ev.reason && <p className="timeline-detail">{ev.reason}</p>}
                      <div className="timeline-meta">
                        <span>{formatIstTimestamp(ev.created_at) ?? ev.created_at}</span>
                        <span>Actor: <code>{ev.actor_id.slice(0, 12)}</code></span>
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
