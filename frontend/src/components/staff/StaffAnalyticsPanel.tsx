import type { OperationalAnalyticsResponse, StaffAnalyticsResponse } from "../../types/staff";
import {
  formatNullSafeDurationSeconds,
  formatNullSafeMetricPercent,
} from "../../utils/staffPermissions.ts";

interface StaffAnalyticsPanelProps {
  analytics: StaffAnalyticsResponse | null;
  operational?: OperationalAnalyticsResponse | null;
  loading: boolean;
  dateFrom: string;
  dateTo: string;
  includeTestFixtures: boolean;
  languageFilter?: string;
  providerFilter?: string;
  onDateFromChange: (val: string) => void;
  onDateToChange: (val: string) => void;
  onToggleTestFixtures: (val: boolean) => void;
  onLanguageFilterChange?: (val: string) => void;
  onProviderFilterChange?: (val: string) => void;
  onApplyFilters: () => void;
}

function formatMs(val?: number | null): string {
  if (val === null || val === undefined || Number.isNaN(val)) {
    return "Insufficient data";
  }
  return `${Math.round(val)} ms`;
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
  operational,
  loading,
  dateFrom,
  dateTo,
  includeTestFixtures,
  languageFilter = "",
  providerFilter = "",
  onDateFromChange,
  onDateToChange,
  onToggleTestFixtures,
  onLanguageFilterChange,
  onProviderFilterChange,
  onApplyFilters,
}: StaffAnalyticsPanelProps) {
  const op = operational ?? null;
  const trends = op?.daily_operation_trends ?? [];
  const maxTrend = trends.reduce((acc, d) => Math.max(acc, d.total_unique_operations, d.verified_operations), 0);

  const apptOutcomeEntries = Object.entries(op?.appointment_outcome_distribution ?? {});
  const handoffEntries = Object.entries(op?.handoff_status_distribution ?? {});
  const callbackEntries = Object.entries(op?.callback_status_distribution ?? {});
  const labEntries = Object.entries(op?.lab_report_status_distribution ?? {});
  const langEntries = Object.entries(op?.language_usage_distribution ?? {});
  const kbEntries: Array<[string, number]> = op && op.knowledge_query_volume > 0
    ? [
        ["Grounded Answered", op.knowledge_answered_count],
        ["Clarification Requested", op.knowledge_clarification_count],
        ["Unknown Escalated", op.knowledge_escalated_count],
        ["Clinical Safety Blocked", op.knowledge_safety_blocked_count],
      ]
    : [];
  const autoEntries: Array<[string, number]> = op && op.automation_effectiveness.total_classified_conversations > 0
    ? [
        ["Verified Autonomous", op.automation_effectiveness.verified_autonomous_completion],
        ["Staff-Assisted Completion", op.automation_effectiveness.staff_assisted_completion],
        ["Open Human Handoff", op.automation_effectiveness.human_handoff],
        ["Unresolved Request", op.automation_effectiveness.unresolved_request],
        ["Abandoned / Expired", op.automation_effectiveness.abandoned_or_expired],
        ["Unclassified (Active)", op.automation_effectiveness.unclassified],
      ]
    : [];

  return (
    <div className="staff-section-stack">
      <div className="collected-box">
        <span className="kv-chip">
          Window: <strong>{op ? `${op.date_from_ist} to ${op.date_to_ist} (Asia/Kolkata)` : "Asia/Kolkata"}</strong>
        </span>
        <span className="kv-chip">
          Data Provenance: <strong>Synthetic Demo &amp; Test Records Only (Zero Fabricated Metrics)</strong>
        </span>
        {op?.contains_demo_scenarios && (
          <span className="kv-chip">Includes Reproducible Demo Scenarios</span>
        )}
      </div>

      <div className="filter-bar">
        <label className="field-label compact-field">
          From (IST Date)
          <input type="date" value={dateFrom} onChange={(e) => onDateFromChange(e.target.value)} />
        </label>
        <label className="field-label compact-field">
          To (IST Date)
          <input type="date" value={dateTo} onChange={(e) => onDateToChange(e.target.value)} />
        </label>
        {onLanguageFilterChange && (
          <select
            value={languageFilter}
            onChange={(e) => onLanguageFilterChange(e.target.value)}
            aria-label="Filter analytics by language"
          >
            <option value="">All Languages</option>
            <option value="en-IN">English (en-IN)</option>
            <option value="hi-IN">Hindi (hi-IN)</option>
            <option value="kn-IN">Kannada (kn-IN)</option>
          </select>
        )}
        {onProviderFilterChange && (
          <select
            value={providerFilter}
            onChange={(e) => onProviderFilterChange(e.target.value)}
            aria-label="Filter analytics by provider"
          >
            <option value="">All Providers</option>
            <option value="openai">OpenAI</option>
            <option value="gemini">Gemini</option>
            <option value="deterministic_fallback">Deterministic Fallback</option>
            <option value="internal">Internal</option>
          </select>
        )}
        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={includeTestFixtures}
            onChange={(e) => onToggleTestFixtures(e.target.checked)}
          />
          <span>Include synthetic demo/test records</span>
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

      {!op && !analytics ? (
        <p className="muted-copy">Loading database-derived operational analytics…</p>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Recorded Conversations</span>
              <strong className="kpi-value">{op?.total_recorded_conversations ?? "—"}</strong>
              <small className="kpi-note">
                Autonomous Verified: {formatNullSafeMetricPercent(op?.automation_effectiveness.verified_autonomous_rate)}
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Unique Protected Ops</span>
              <strong className="kpi-value">{op?.total_protected_action_requests ?? "—"}</strong>
              <small className="kpi-note">
                {op?.verified_successful_operations ?? 0} verified · {op?.pending_and_uncertain_operations ?? 0} pending · {op?.failed_and_rejected_operations ?? 0} failed/rejected
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Booking Conversion</span>
              <strong className="kpi-value">
                {formatNullSafeMetricPercent(op?.verified_booking_conversion_rate)}
              </strong>
              <small className="kpi-note">
                {op?.verified_bookings ?? analytics?.verified_bookings ?? 0} verified / {op?.booking_requests ?? 0} requests · {op?.verified_reschedules ?? 0} resched · {op?.verified_cancellations ?? 0} cancel
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Recovery Success Rate</span>
              <strong className="kpi-value">
                {formatNullSafeMetricPercent(op?.recovery_success_rate ?? analytics?.recovery_success_rate)}
              </strong>
              <small className="kpi-note">
                {op?.recovered_operations ?? analytics?.successfully_recovered_operations ?? 0} recovered
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Handoff Ack / Resolution</span>
              <strong className="kpi-value">
                {formatNullSafeDurationSeconds(op?.avg_handoff_ack_seconds ?? analytics?.avg_acknowledgement_duration_seconds)}
              </strong>
              <small className="kpi-note">
                Res: {formatNullSafeDurationSeconds(op?.avg_handoff_resolution_seconds ?? analytics?.avg_resolution_duration_seconds)} · Urgent SLA breaches: {op?.urgent_handoff_sla_breaches ?? 0}
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Callback Completion</span>
              <strong className="kpi-value">
                {formatNullSafeMetricPercent(op?.callback_completion_rate)}
              </strong>
              <small className="kpi-note">
                {op?.callback_completed_count ?? 0}/{op?.callback_request_volume ?? 0} · Expired windows: {op?.expired_callback_windows ?? 0}
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Knowledge Grounded Rate</span>
              <strong className="kpi-value">
                {formatNullSafeMetricPercent(op?.knowledge_answer_rate)}
              </strong>
              <small className="kpi-note">
                {op?.knowledge_answered_count ?? 0}/{op?.knowledge_query_volume ?? 0} queries
              </small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Measured Latency (Avg / P95)</span>
              <strong className="kpi-value">{formatMs(op?.overall_avg_response_latency_ms)}</strong>
              <small className="kpi-note">
                P95: {formatMs(op?.overall_p95_response_latency_ms)} ({op?.latency_sample_count ?? 0} samples)
              </small>
            </div>
          </div>

          <div className="analytics-card">
            <h3 className="sub-heading">Daily Unique &amp; Verified Protected Operations (Asia/Kolkata)</h3>
            {trends.length === 0 ? (
              <p className="muted-copy">Insufficient operation volume for daily trend chart in selected window.</p>
            ) : (
              <div className="spark-chart" role="img" aria-label="Daily verified operations bar chart">
                <svg viewBox={`0 0 ${Math.max(320, trends.length * 68)} 135`} className="daily-svg">
                  {trends.map((d, idx) => {
                    const totH = maxTrend > 0 ? Math.max(6, Math.round((d.total_unique_operations / maxTrend) * 82)) : 6;
                    const verH = maxTrend > 0 ? Math.max(4, Math.round((d.verified_operations / maxTrend) * 82)) : 4;
                    const x = idx * 68 + 14;
                    return (
                      <g key={d.date_ist}>
                        <rect x={x} y={96 - totH} width={18} height={totH} rx={3} fill="#94a3b8" />
                        <rect x={x + 20} y={96 - verH} width={18} height={verH} rx={3} fill="#0f766e" />
                        <text x={x + 19} y={Math.min(96 - totH, 96 - verH) - 5} textAnchor="middle" fontSize="10" fill="#0f2942">
                          {d.verified_operations}/{d.total_unique_operations}
                        </text>
                        <text x={x + 19} y={116} textAnchor="middle" fontSize="10" fill="#475569">
                          {d.date_ist.slice(5)}
                        </text>
                      </g>
                    );
                  })}
                </svg>
              </div>
            )}
          </div>

          <div className="analytics-grid">
            <HorizontalBarGroup
              title="Automation Effectiveness (Server-Verified)"
              entries={autoEntries}
              emptyLabel="No recorded conversations in selected window."
            />
            <HorizontalBarGroup
              title="Appointment Outcome Distribution"
              entries={apptOutcomeEntries}
              emptyLabel="No appointments recorded in selected window."
            />
            <HorizontalBarGroup
              title="Handoff Lifecycle Distribution"
              entries={handoffEntries}
              emptyLabel="No handoff tickets recorded in selected window."
            />
            <HorizontalBarGroup
              title="Callback Lifecycle Distribution"
              entries={callbackEntries}
              emptyLabel="No callback requests recorded in selected window."
            />
            <HorizontalBarGroup
              title="Laboratory Report Status Distribution"
              entries={labEntries}
              emptyLabel="No synthetic laboratory reports recorded in selected window."
            />
            <HorizontalBarGroup
              title="Language Usage Distribution"
              entries={langEntries}
              emptyLabel="No language-tagged operational events recorded in selected window."
            />
            <HorizontalBarGroup
              title="Hospital Knowledge Outcomes"
              entries={kbEntries}
              emptyLabel="No hospital knowledge queries recorded in selected window."
            />
          </div>

          <div className="analytics-card">
            <h3 className="sub-heading">Measured Provider Usage &amp; Latency</h3>
            {!op || op.provider_performance.length === 0 ? (
              <p className="muted-copy">No provider telemetry recorded in selected window.</p>
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Provider</th>
                      <th>Total Events</th>
                      <th>Success</th>
                      <th>Fallback / Error</th>
                      <th>Avg Latency</th>
                      <th>P95 Latency</th>
                      <th>Samples</th>
                    </tr>
                  </thead>
                  <tbody>
                    {op.provider_performance.map((p) => (
                      <tr key={p.provider_id}>
                        <td><code>{p.provider_id}</code></td>
                        <td>{p.total_events}</td>
                        <td>{p.success_events}</td>
                        <td>{p.fallback_or_error_events}</td>
                        <td>{formatMs(p.avg_latency_ms)}</td>
                        <td>{formatMs(p.p95_latency_ms)}</td>
                        <td>{p.latency_sample_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <details className="analytics-definitions">
            <summary>Metric Definitions, Sample Counts &amp; Unsupported Metrics Disclosure</summary>
            {op && (
              <>
                <p className="muted-caption">{op.automation_effectiveness.methodology_note}</p>
                <ul>
                  {op.metric_definitions.map((m) => (
                    <li key={m.metric_key}>
                      <strong>{m.label}</strong> (n={m.sample_count}) — Num: {m.numerator} · Denom:{" "}
                      {m.denominator} · Window: {m.time_boundary} ({m.inclusion_criteria})
                    </li>
                  ))}
                </ul>
                <strong>Explicitly Unsupported / Unmeasured Metrics (Not Fabricated):</strong>
                <ul>
                  {op.unsupported_metrics.map((u) => (
                    <li key={u} className="muted-caption">{u}</li>
                  ))}
                </ul>
              </>
            )}
          </details>
        </>
      )}
    </div>
  );
}
