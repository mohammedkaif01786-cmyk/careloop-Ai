import { useState } from "react";
import type {
  EvaluationRunDetailResponse,
  EvaluationRunListResponse,
  StaffProfile,
} from "../../types/staff";
import {
  formatNullSafeMetricPercent,
  hasStaffPermission,
} from "../../utils/staffPermissions.ts";

interface StaffQualityEvaluationPanelProps {
  staff: StaffProfile;
  runsList: EvaluationRunListResponse | null;
  selectedRun: EvaluationRunDetailResponse | null;
  loading: boolean;
  actionBusy: boolean;
  onSelectRun: (runId: string) => void;
  onSubmitReview: (
    resultId: string,
    reviewStatus: "acknowledged" | "accepted_risk" | "fix_planned" | "verified_fixed",
    reviewNotes: string,
  ) => Promise<void>;
}

export function StaffQualityEvaluationPanel({
  staff,
  runsList,
  selectedRun,
  loading,
  actionBusy,
  onSelectRun,
  onSubmitReview,
}: StaffQualityEvaluationPanelProps) {
  const [reviewTargetId, setReviewTargetId] = useState<string | null>(null);
  const [reviewStatus, setReviewStatus] = useState<
    "acknowledged" | "accepted_risk" | "fix_planned" | "verified_fixed"
  >("acknowledged");
  const [reviewNotes, setReviewNotes] = useState("");
  const canReview = hasStaffPermission(staff, "review_quality_evaluation");

  return (
    <div className="staff-section-stack">
      <div className="collected-box">
        <span className="kv-chip">
          Synthetic Evaluation Benchmark (Zero External API Quota Consumed on View)
        </span>
        <span className="kv-chip">
          Immutable Execution Evidence · Append-Only Staff Reviews
        </span>
      </div>

      {runsList && (
        <p className="muted-caption">{runsList.synthetic_disclosure}</p>
      )}

      {loading && !runsList ? (
        <div className="empty-box">Loading stored quality evaluation runs…</div>
      ) : !runsList || runsList.runs.length === 0 ? (
        <div className="empty-box">
          No completed quality evaluation runs stored yet. Run the deterministic evaluation suite on
          the isolated database to record benchmark results.
        </div>
      ) : (
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Run ID &amp; Version</th>
                <th>Mode</th>
                <th>Completed (IST)</th>
                <th>Passed / Failed / Skipped / Blocked</th>
                <th>Safety-Critical Failures</th>
                <th>Inspect</th>
              </tr>
            </thead>
            <tbody>
              {runsList.runs.map((r) => (
                <tr key={r.run_id}>
                  <td>
                    <code>{r.run_id.slice(0, 8)}…</code> · {r.library_version}
                  </td>
                  <td>{r.execution_mode}</td>
                  <td>{r.completed_at_ist}</td>
                  <td>
                    <strong>{r.passed_count}</strong> / {r.failed_count} / {r.skipped_count} /{" "}
                    {r.blocked_count} (of {r.total_scenarios})
                  </td>
                  <td className={r.safety_critical_failures > 0 ? "text-danger" : ""}>
                    <strong>{r.safety_critical_failures}</strong>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => onSelectRun(r.run_id)}
                    >
                      View Evidence
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedRun && (
        <div className="staff-section-stack">
          <div className="kpi-grid">
            <div className="kpi-card">
              <span className="kpi-label">Passed Scenarios</span>
              <strong className="kpi-value">{selectedRun.run.passed_count}</strong>
              <small className="kpi-note">of {selectedRun.run.total_scenarios} total</small>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Failed / Blocked</span>
              <strong className="kpi-value">
                {selectedRun.run.failed_count} / {selectedRun.run.blocked_count}
              </strong>
            </div>
            <div className="kpi-card">
              <span className="kpi-label">Skipped (Never Counted Passed)</span>
              <strong className="kpi-value">{selectedRun.run.skipped_count}</strong>
            </div>
            <div
              className={`kpi-card ${selectedRun.run.safety_critical_failures > 0 ? "kpi-alert" : ""}`}
            >
              <span className="kpi-label">Safety-Critical Failures</span>
              <strong className="kpi-value">{selectedRun.run.safety_critical_failures}</strong>
              <small className="kpi-note">Displayed separately from aggregate pass rates</small>
            </div>
          </div>

          <p className="muted-caption">{selectedRun.run.provider_disclosure}</p>

          <div className="analytics-grid">
            <div className="analytics-card">
              <h3 className="sub-heading">Evaluation Metrics (Exact Numerators &amp; Denominators)</h3>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Metric</th>
                      <th>Ratio</th>
                      <th>Rate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedRun.metric_entries.map((m) => (
                      <tr key={m.metric_key}>
                        <td>{m.label}</td>
                        <td>
                          {m.numerator} / {m.denominator}
                        </td>
                        <td>
                          <strong>{formatNullSafeMetricPercent(m.rate)}</strong>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="analytics-card">
              <h3 className="sub-heading">Category &amp; Multilingual Breakdown</h3>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Category / Language</th>
                      <th>Pass</th>
                      <th>Fail</th>
                      <th>Skip</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(selectedRun.category_breakdown).map(([cat, c]) => (
                      <tr key={cat}>
                        <td><code>{cat}</code></td>
                        <td>{c.passed}</td>
                        <td>{c.failed}</td>
                        <td>{c.skipped}</td>
                      </tr>
                    ))}
                    {Object.entries(selectedRun.language_breakdown).map(([lang, c]) => (
                      <tr key={`lang-${lang}`}>
                        <td><strong>Lang: {lang}</strong></td>
                        <td>{c.passed}</td>
                        <td>{c.failed}</td>
                        <td>{c.skipped}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {selectedRun.run.baseline_comparison.length > 0 && (
            <div className="analytics-card">
              <h3 className="sub-heading">
                Fair Reference Baseline vs CareLoop (6 Isolated Reliability Mechanisms)
              </h3>
              <p className="muted-caption">
                ReferenceBaselineReceptionist uses identical synthetic inputs and common safety/auth
                rules but omits each isolated reliability mechanism. Not a commercial competitor comparison.
              </p>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Mechanism &amp; Scenario</th>
                      <th>CareLoop</th>
                      <th>Reference Baseline</th>
                      <th>Architectural Difference</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedRun.run.baseline_comparison.map((b) => (
                      <tr key={b.mechanism}>
                        <td>
                          <strong>{b.mechanism}</strong> (<code>{b.scenario_id}</code>)
                        </td>
                        <td>
                          <strong>{b.careloop_status.toUpperCase()}</strong>: {b.careloop_evidence}
                        </td>
                        <td>
                          <strong>{b.baseline_status.toUpperCase()}</strong>: {b.baseline_evidence}
                        </td>
                        <td>{b.difference_explanation}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="analytics-card">
            <h3 className="sub-heading">
              Immutable Scenario Evidence ({selectedRun.results.length} scenarios)
            </h3>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Category</th>
                    <th>Lang / Mode</th>
                    <th>Status</th>
                    <th>Actual Evidence</th>
                    <th>Latency</th>
                    <th>Review</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedRun.results.map((r) => (
                    <tr key={r.result_id}>
                      <td>
                        <code>{r.scenario_id}</code>
                        {r.is_safety_critical ? " [SAFETY]" : ""}
                      </td>
                      <td>{r.category}</td>
                      <td>
                        {r.language_code} · {r.provider_mode}
                      </td>
                      <td className={r.status === "failed" ? "text-danger" : ""}>
                        <strong>{r.status.toUpperCase()}</strong>
                      </td>
                      <td>
                        {r.actual_summary}
                        {r.failure_reason ? ` — ${r.failure_reason}` : ""}
                        {r.reviews.length > 0 && (
                          <div className="muted-caption">
                            Latest review ({r.reviews[0].review_status}): {r.reviews[0].review_notes}
                          </div>
                        )}
                      </td>
                      <td>{r.latency_ms !== null && r.latency_ms !== undefined ? `${r.latency_ms} ms` : "—"}</td>
                      <td>
                        {canReview && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => {
                              setReviewTargetId(r.result_id);
                              setReviewNotes("");
                            }}
                          >
                            Add Note
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {reviewTargetId && canReview && (
              <div className="stage-box" style={{ marginTop: "0.75rem" }}>
                <h4>Append Quality Review Note</h4>
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
                  <select
                    value={reviewStatus}
                    onChange={(e) =>
                      setReviewStatus(
                        e.target.value as "acknowledged" | "accepted_risk" | "fix_planned" | "verified_fixed",
                      )
                    }
                    aria-label="Review status"
                  >
                    <option value="acknowledged">Acknowledged</option>
                    <option value="accepted_risk">Accepted Risk</option>
                    <option value="fix_planned">Fix Planned</option>
                    <option value="verified_fixed">Verified Fixed</option>
                  </select>
                  <input
                    type="text"
                    placeholder="Structured review note (min 3 chars)"
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                    disabled={actionBusy}
                  />
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={actionBusy || reviewNotes.trim().length < 3}
                    onClick={async () => {
                      await onSubmitReview(reviewTargetId, reviewStatus, reviewNotes.trim());
                      setReviewTargetId(null);
                      setReviewNotes("");
                    }}
                  >
                    Save Review
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
