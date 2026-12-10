import { useState } from "react";
import type { SessionRecoverResponse, SessionStatusResponse } from "../types/api";
import { getUiCopy } from "../utils/i18n.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";

interface RecoveryAndSessionDrawerProps {
  sessionId: string | null;
  expiresAt: string | null;
  sessionStatus: SessionStatusResponse | null;
  recoveryData: SessionRecoverResponse | null;
  operationIdInput: string;
  onOperationIdChange: (val: string) => void;
  hasUnresolvedOperation?: boolean;
  busy: boolean;
  locale?: SpeechLocale;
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
  locale = "en-IN",
  onRefreshStatus,
  onRecoverSession,
  onResumeManual,
  onCheckOperation,
  onResetSession,
}: RecoveryAndSessionDrawerProps) {
  const [showResumeForm, setShowResumeForm] = useState(false);
  const [manualId, setManualId] = useState("");
  const [manualToken, setManualToken] = useState("");
  const ui = getUiCopy(locale);

  const friendlyState = sessionStatus?.fsm_state
    ? ui.journey.stageNames[
        sessionStatus.fsm_state as keyof typeof ui.journey.stageNames
      ] ?? ui.session.activeFallback
    : ui.session.activeFallback;

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualId.trim() || !manualToken.trim()) return;
    await onResumeManual(manualId.trim(), manualToken.trim());
    setManualToken("");
    setShowResumeForm(false);
  };

  return (
    <aside className="card session-panel" aria-label={ui.session.heading}>
      <div className="panel-header-row">
        <h2 className="section-heading">{ui.session.heading}</h2>
        <button
          type="button"
          className="btn-link"
          onClick={() => setShowResumeForm((prev) => !prev)}
        >
          {showResumeForm ? ui.session.closeResumeBtn : ui.session.resumeBtn}
        </button>
      </div>

      {showResumeForm && (
        <form onSubmit={handleManualSubmit} className="resume-form">
          <label className="field-label">
            {ui.session.existingIdLabel}
            <input
              type="text"
              value={manualId}
              onChange={(e) => setManualId(e.target.value)}
              placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
              required
            />
          </label>
          <label className="field-label">
            {ui.session.tokenLabel}
            <input
              type="password"
              value={manualToken}
              onChange={(e) => setManualToken(e.target.value)}
              placeholder={ui.session.tokenPlaceholder}
              required
            />
          </label>
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
            {ui.session.authRecoverBtn}
          </button>
        </form>
      )}

      {sessionId ? (
        <>
          <dl className="summary-grid">
            <div className="summary-row">
              <dt>{ui.session.sessionIdLabel}</dt>
              <dd>
                <code>{sessionId.slice(0, 8)}…</code>
              </dd>
            </div>
            <div className="summary-row">
              <dt>{ui.session.stateLabel}</dt>
              <dd>{friendlyState}</dd>
            </div>
            <div className="summary-row">
              <dt>{ui.session.lastUpdateLabel}</dt>
              <dd>#{sessionStatus?.last_checkpoint_seq ?? 0}</dd>
            </div>
            <div className="summary-row">
              <dt>{ui.session.expiresLabel}</dt>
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
              {ui.session.syncBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy}
              onClick={onRecoverSession}
            >
              {ui.session.loadLedgerBtn}
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={busy || hasUnresolvedOperation}
              title={
                hasUnresolvedOperation ? ui.session.clearBlockedTitle : ui.session.clearTitle
              }
              onClick={onResetSession}
            >
              {ui.session.clearBtn}
            </button>
          </div>

          {hasUnresolvedOperation && (
            <p className="unresolved-note" role="status">
              {ui.session.unresolvedNote}
            </p>
          )}

          <div className="op-lookup">
            <label className="field-label">
              {ui.session.lookupLabel}
              <div className="inline-input">
                <input
                  type="text"
                  value={operationIdInput}
                  onChange={(e) => onOperationIdChange(e.target.value)}
                  placeholder={ui.session.lookupPlaceholder}
                  disabled={busy}
                />
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy || !operationIdInput.trim()}
                  onClick={() => onCheckOperation(operationIdInput.trim())}
                >
                  {ui.session.checkBtn}
                </button>
              </div>
            </label>
          </div>
        </>
      ) : (
        <p className="muted-copy">{ui.session.noActiveSession}</p>
      )}

      {recoveryData && recoveryData.recent_events.length > 0 && (
        <details className="tech-details">
          <summary>{ui.session.recentUpdatesTitle}</summary>
          <div className="ledger-list">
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
        </details>
      )}

      <p className="storage-disclaimer">{ui.session.storageDisclaimer}</p>
    </aside>
  );
}
