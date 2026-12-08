import type { StaffAnalyticsResponse } from "../../types/staff";
import {
  formatNullSafeDurationSeconds,
  formatNullSafeMetricPercent,
} from "../../utils/staffPermissions.ts";

interface StaffAnalyticsPanelProps {
  analytics: StaffAnalyticsResponse | null;
  loading: boolean;
  dateFrom: string;
  dateTo: string;
  includeTestFixtures: boolean;
  onDateFromChange: (val: string) => void;
  onDateToChange: (val: string) => void;
  onToggleTestFixtures: (val: boolean) => void;
  onApplyFilters: () => void;
}

function HorizontalBarGroup({
  title,
  entries,
  emptyLabel,
}: {
  title: string;
  entries: Array<[string, number]>;
  emptyLabel: string;
}) {
  const maxVal = entries.reduce((acc, [, v]) => Math.max(acc, v), 0);
  return (
    <div className="analytics-card">
      <h3 className="sub-heading">{title}</h3>
      {entries.length === 0 ? (
        <p className="muted-copy">{emptyLabel}</p>
      ) : (
        <div className="bar-list">
          {entries.map(([label, count]) => {
            const pct = maxVal > 0 ? Math.max(4, Math.round((count / maxVal) * 100)) : 0;
            return (
              <div key={label} className="bar-row">
                <div className="bar-labels">
                  <span>{label}</span>
                  <strong>{count}</strong>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <div className="bar-fill" style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function StaffAnalyticsPanel({
  analytics,
  loading,
  dateFrom,
  dateTo,
  includeTestFixtures,
  onDateFromChange,
  onDateToChange,
  onToggleTestFixtures,
  onApplyFilters,
}: StaffAnalyticsPanelProps) {
  const deptEntries = Object.entries(analytics?.department_distribution ?? {});
  const failureEntries = Object.entries(analytics?.failure_categories ?? {});
  const attemptEntries = Object.entries(analytics?.attempt_distribution ?? {}).map(
    ([att, cnt]): [string, number] => [`Attempt(s): ${att}`, cnt],
  );
  const escEntries = Object.entries(analytics?.escalation_reasons ?? {});
  const handoffEntries: Array<[string, number]> = analytics
    ? [
        ["Pending (Open)", analytics.pending_handoffs],
        ["Acknowledged", analytics.acknowledged_handoffs],
        ["In Progress", analytics.in_progress_handoffs],
        ["Resolved", analytics.resolved_handoffs],
        ["Overdue", analytics.overdue_handoffs],
      ]
    : [];
  const daily = [...(analytics?.daily_activity ?? [])].reverse();
  const maxDaily = daily.reduce((acc, d) => Math.max(acc, d.verified_bookings), 0);

  return (
    <div className="staff-section-stack">
      <div className="filter-bar">
        <label className="field-label compact-field">
          From (UTC ISO / Date)
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => onDateFromChange(e.target.value)}
          />
        </label>
        <label className="field-label compact-field">
          To (UTC ISO / Date)
          <input
            type="date"
            value={dateTo}
            onChange={(e) => onDateToChange(e.target.value)}
          />
        </label>
        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={includeTestFixtures}
            onChange={(e) => onToggleTestFixtures(e.target.checked)}
          />
          <span>Include synthetic test fixtures</span>
        </label>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={loading}
          onClick={onApplyFilters}
        >
          {loading ? "Loading…" : "Apply Filters"}
        </button>
      </div>

      {!analytics ? (
        <p className="muted-copy">Loading database-derived operational analytics…</p>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Verified Bookings</span>
              <strong className="kpi-value">{analytics.verified_bookings}</strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Recovery Success Rate</span>
              <strong className="kpi-value">
                {formatNullSafeMetricPercent(analytics.recovery_success_rate)}
              </strong>
              <small className="kpi-note">
                {analytics.successfully_recovered_operations} recovered /{" "}
                {analytics.successfully_recovered_operations + analytics.unresolved_operations}{" "}
                completed
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Avg Recovery Duration</span>
              <strong className="kpi-value">
                {formatNullSafeDurationSeconds(analytics.avg_recovery_duration_seconds)}
              </strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Avg Acknowledgement Time</span>
              <strong className="kpi-value">
                {formatNullSafeDurationSeconds(analytics.avg_acknowledgement_duration_seconds)}
              </strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Avg Resolution Time</span>
              <strong className="kpi-value">
                {formatNullSafeDurationSeconds(analytics.avg_resolution_duration_seconds)}
              </strong>
            </div>
          </div>

          <div className="analytics-grid">
            <HorizontalBarGroup
              title="Bookings by Department"
              entries={deptEntries}
              emptyLabel="No verified bookings in selected period."
            />
            <HorizontalBarGroup
              title="Handoff Lifecycle & Overdue"
              entries={handoffEntries}
              emptyLabel="No handoff records in selected period."
            />
            <HorizontalBarGroup
              title="Failure Categories & Attempts"
              entries={[...failureEntries, ...attemptEntries]}
              emptyLabel="No failure categories or recovery attempts recorded."
            />
            <HorizontalBarGroup
              title="Escalation Reasons"
              entries={escEntries}
              emptyLabel="No recovery escalations recorded."
            />
          </div>

          <div className="analytics-card">
            <h3 className="sub-heading">Daily Verified Bookings ({analytics.timezone_display})</h3>
            {daily.length === 0 ? (
              <p className="muted-copy">Insufficient booking volume for daily trend chart.</p>
            ) : (
              <div className="spark-chart" role="img" aria-label="Daily verified bookings bar chart">
                <svg viewBox={`0 0 ${Math.max(300, daily.length * 64)} 130`} className="daily-svg">
                  {daily.map((d, idx) => {
                    const barH = maxDaily > 0 ? Math.max(8, Math.round((d.verified_bookings / maxDaily) * 82)) : 8;
                    const x = idx * 64 + 16;
                    const y = 94 - barH;
                    return (
                      <g key={d.date_ist}>
                        <rect x={x} y={y} width={34} height={barH} rx={4} fill="#0f766e" />
                        <text x={x + 17} y={y - 5} textAnchor="middle" fontSize="11" fill="#0f2942">
                          {d.verified_bookings}
                        </text>
                        <text x={x + 17} y={114} textAnchor="middle" fontSize="10" fill="#475569">
                          {d.date_ist.slice(5)}
                        </text>
                      </g>
                    );
                  })}
                </svg>
              </div>
            )}
          </div>

          <details className="analytics-definitions">
            <summary>Metric Definitions (Numerators, Denominators &amp; Date Policies)</summary>
            <ul>
              {analytics.metric_definitions.map((m) => (
                <li key={m.name}>
                  <strong>{m.name}</strong> — Num: {m.numerator} · Denom: {m.denominator} · Field:{" "}
                  <code>{m.date_field}</code> ({m.notes})
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
    </div>
  );
}
