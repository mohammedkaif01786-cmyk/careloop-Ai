import { useState } from "react";
import type { SessionRecoverResponse, SessionStatusResponse } from "../types/api";

interface RecoveryAndSessionDrawerProps {
  sessionId: string | null;
  expiresAt: string | null;
  sessionStatus: SessionStatusResponse | null;
  recoveryData: SessionRecoverResponse | null;
  operationIdInput: string;
  onOperationIdChange: (val: string) => void;
  hasUnresolvedOperation?: boolean;
  busy: boolean;
  onRefreshStatus: () => Promise<void>;
  onRecoverSession: () => Promise<void>;
  onResumeManual: (sessionId: string, sessionToken: string) => Promise<void>;
  onCheckOperation: (operationId: string) => Promise<void>;
  onResetSession: () => void;
}

export function RecoveryAndSessionDrawer({
  sessionId,
  expiresAt,
  sessionStatus,
  recoveryData,
  operationIdInput,
  onOperationIdChange,
  hasUnresolvedOperation = false,
  busy,
  onRefreshStatus,
  onRecoverSession,
  onResumeManual,
  onCheckOperation,
  onResetSession,
}: RecoveryAndSessionDrawerProps) {
  const [showResumeForm, setShowResumeForm] = useState(false);
  const [manualId, setManualId] = useState("");
  const [manualToken, setManualToken] = useState("");

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualId.trim() || !manualToken.trim()) return;
    await onResumeManual(manualId.trim(), manualToken.trim());
    setManualToken("");
    setShowResumeForm(false);
  };

  return (
    <aside className="card session-panel" aria-label="Session and recovery">
      <div className="panel-header-row">
        <h2 className="section-heading">Session &amp; Recovery Ledger</h2>
        <button
          type="button"
          className="btn-link"
          onClick={() => setShowResumeForm((prev) => !prev)}
        >
          {showResumeForm ? "Close Resume" : "Resume Session ID"}
        </button>
      </div>

      {showResumeForm && (
        <form onSubmit={handleManualSubmit} className="resume-form">
          <label className="field-label">
            Existing Session ID (UUID)
            <input
              type="text"
              value={manualId}
              onChange={(e) => setManualId(e.target.value)}
              placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
              required
            />
          </label>
          <label className="field-label">
            X-Session-Token
            <input
              type="password"
              value={manualToken}
              onChange={(e) => setManualToken(e.target.value)}
              placeholder="Paste session token"
              required
            />
          </label>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
            Authenticate &amp; Recover
          </button>
        </form>
      )}

      {sessionId ? (
        <>
          <dl className="summary-grid">
            <div className="summary-row">
              <dt>Session ID</dt>
              <dd>
                <code>{sessionId}</code>
              </dd>
            </div>
            <div className="summary-row">
              <dt>FSM State</dt>
              <dd>{sessionStatus?.fsm_state ?? "ACTIVE"}</dd>
            </div>
            <div className="summary-row">
              <dt>Checkpoint Seq</dt>
              <dd>{sessionStatus?.last_checkpoint_seq ?? 0}</dd>
            </div>
            <div className="summary-row">
              <dt>Expires At</dt>
              <dd>{expiresAt ? new Date(expiresAt).toLocaleString() : "—"}</dd>
            </div>
          </dl>

          <div className="button-row compact">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy}
              onClick={onRefreshStatus}
            >
              Sync Session
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy}
              onClick={onRecoverSession}
            >
              Load Ledger
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={busy || hasUnresolvedOperation}
              title={
                hasUnresolvedOperation
                  ? "Reconcile the pending booking operation before clearing this session"
                  : "Clear session credentials stored in this browser tab"
              }
              onClick={onResetSession}
            >
              Clear Tab Session
            </button>
          </div>

          {hasUnresolvedOperation && (
            <p className="unresolved-note" role="status">
              Unresolved booking outcome pending reconciliation. Check operation status above before
              starting a new booking or clearing this session.
            </p>
          )}

          <div className="op-lookup">
            <label className="field-label">
              Reconcile Booking Operation ID
              <div className="inline-input">
                <input
                  type="text"
                  value={operationIdInput}
                  onChange={(e) => onOperationIdChange(e.target.value)}
                  placeholder="Operation UUID"
                  disabled={busy}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy || !operationIdInput.trim()}
                  onClick={() => onCheckOperation(operationIdInput.trim())}
                >
                  Check
                </button>
              </div>
            </label>
          </div>
        </>
      ) : (
        <p className="muted-copy">
          No active session in this browser tab. Start a new session or enter an existing Session ID
          and X-Session-Token.
        </p>
      )}

      {recoveryData && recoveryData.recent_events.length > 0 && (
        <div className="ledger-list">
          <h3 className="sub-heading">Recent Redacted Checkpoints</h3>
          <ul>
            {recoveryData.recent_events.slice(0, 6).map((evt) => (
              <li key={evt.seq}>
                <span className="ledger-seq">#{evt.seq}</span>{" "}
                <strong>{evt.event_type}</strong>
                {evt.redacted_summary ? ` — ${evt.redacted_summary}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="storage-disclaimer">
        Demo credential storage: active session credentials are stored in browser{" "}
        <code>sessionStorage</code> for tab refresh recovery only (cleared when the tab closes).
      </p>
    </aside>
  );
}
