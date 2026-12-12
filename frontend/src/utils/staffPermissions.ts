import type { StaffProfile } from "../types/staff";

export type StaffDashboardTabId =
  | "overview"
  | "conversations"
  | "appointments"
  | "followups"
  | "recoveries"
  | "handoffs"
  | "callbacks"
  | "sla"
  | "workload"
  | "analytics"
  | "quality_evaluation"
  | "audit"
  | "lab_reports"
  | "notifications"
  | "knowledge";

export interface StaffTabDefinition {
  id: StaffDashboardTabId;
  label: string;
  requiredPermission?: string;
}

export const STAFF_DASHBOARD_TABS: readonly StaffTabDefinition[] = [
  { id: "overview", label: "Overview" },
  { id: "conversations", label: "Conversations", requiredPermission: "view_conversations_metadata" },
  { id: "appointments", label: "Appointments", requiredPermission: "view_appointments" },
  { id: "followups", label: "Follow-Ups & Reminders", requiredPermission: "view_followups" },
  { id: "recoveries", label: "Recovery Monitor", requiredPermission: "view_recoveries" },
  { id: "handoffs", label: "Handoff Queue", requiredPermission: "view_handoffs" },
  { id: "callbacks", label: "Callbacks", requiredPermission: "view_handoffs" },
  { id: "sla", label: "SLA Tracker" },
  { id: "workload", label: "Staff Workload", requiredPermission: "view_own_workload" },
  { id: "analytics", label: "Analytics", requiredPermission: "view_analytics" },
  {
    id: "quality_evaluation",
    label: "Quality Evaluation",
    requiredPermission: "view_quality_evaluation",
  },
  { id: "audit", label: "Audit Timeline", requiredPermission: "view_audit_history" },
  { id: "lab_reports", label: "Laboratory Reports", requiredPermission: "view_lab_reports" },
  { id: "notifications", label: "Notifications", requiredPermission: "view_operations_overview" },
  { id: "knowledge", label: "Knowledge Base" },
];

export function hasStaffPermission(
  staff: StaffProfile | null | undefined,
  permission: string,
): boolean {
  if (!staff || !Array.isArray(staff.permissions)) return false;
  return staff.permissions.includes(permission);
}

export function getVisibleStaffTabs(staff: StaffProfile | null | undefined): StaffTabDefinition[] {
  if (!staff) return [];
  return STAFF_DASHBOARD_TABS.filter(
    (tab) => !tab.requiredPermission || hasStaffPermission(staff, tab.requiredPermission),
  );
}

export function formatSlaDeadlineCountdown(
  deadlineIso: string | null | undefined,
  nowMs: number = Date.now(),
): { text: string; overdue: boolean } {
  if (!deadlineIso) return { text: "—", overdue: false };
  const targetMs = new Date(deadlineIso).getTime();
  if (Number.isNaN(targetMs)) return { text: "—", overdue: false };
  const diffSec = Math.round((targetMs - nowMs) / 1000);
  const absSec = Math.abs(diffSec);
  const mins = Math.floor(absSec / 60);
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  const span = hrs > 0 ? `${hrs}h ${remMins}m` : `${mins}m ${absSec % 60}s`;
  if (diffSec < 0) {
    return { text: `Overdue by ${span}`, overdue: true };
  }
  return { text: `${span} remaining`, overdue: false };
}

export function formatNullSafeMetricPercent(rate?: number | null): string {
  if (rate === null || rate === undefined || Number.isNaN(rate)) {
    return "Insufficient data";
  }
  return `${(rate * 100).toFixed(1)}%`;
}

export function formatNullSafeDurationSeconds(sec?: number | null): string {
  if (sec === null || sec === undefined || Number.isNaN(sec)) {
    return "Insufficient data";
  }
  if (sec < 60) return `${sec.toFixed(1)} s`;
  return `${(sec / 60).toFixed(1)} min`;
}
