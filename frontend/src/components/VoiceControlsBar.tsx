import {
  formatVoiceStatusLabel,
  type SpeechLocale,
  type VoiceStatusState,
} from "../utils/voiceController.ts";

interface VoiceControlsBarProps {
  voiceStatus: VoiceStatusState;
  locale: SpeechLocale;
  onLocaleChange: (locale: SpeechLocale) => void;
  recognitionSupported: boolean;
  ttsSupported: boolean;
  listening: boolean;
  speaking: boolean;
  ttsEnabled: boolean;
  busy: boolean;
  hasUnresolvedOperation: boolean;
  hasLastAssistantReply: boolean;
  interimTranscript: string;
  voiceNotice: string | null;
  onToggleListening: () => void;
  onToggleTts: () => void;
  onStopSpeaking: () => void;
  onReplayLastReply: () => void;
}

export function VoiceControlsBar({
  voiceStatus,
  locale,
  onLocaleChange,
  recognitionSupported,
  ttsSupported,
  listening,
  speaking,
  ttsEnabled,
  busy,
  hasUnresolvedOperation,
  hasLastAssistantReply,
  interimTranscript,
  voiceNotice,
  onToggleListening,
  onToggleTts,
  onStopSpeaking,
  onReplayLastReply,
}: VoiceControlsBarProps) {
  const statusLabel = formatVoiceStatusLabel(voiceStatus);
  const micDisabled =
    !recognitionSupported || busy || speaking || hasUnresolvedOperation;

  return (
    <div className="voice-controls-panel" aria-label="Voice reception controls">
      <div className="voice-top-row">
        <div className="voice-status-group">
          <span
            className={`voice-status-badge state-${voiceStatus}`}
            role="status"
            aria-live="polite"
          >
            <span className="voice-dot" aria-hidden="true" />
            Voice: {statusLabel}
          </span>

          <label className="voice-locale-label">
            <span className="sr-only">Speech recognition language</span>
            <select
              value={locale}
              onChange={(e) => onLocaleChange(e.target.value as SpeechLocale)}
              disabled={listening || busy}
              aria-label="Speech recognition language"
              className="voice-locale-select"
            >
              <option value="en-IN">English (India · en-IN)</option>
              <option value="en-US">English (US · en-US)</option>
            </select>
          </label>
        </div>

        <div className="voice-action-buttons">
          <button
            type="button"
            className={`btn btn-sm ${
              listening ? "btn-listening-active" : "btn-primary"
            }`}
            disabled={micDisabled}
            aria-pressed={listening}
            aria-label={listening ? "Stop voice listening" : "Start voice listening"}
            title={
              !recognitionSupported
                ? "Browser speech recognition is unavailable; use text input below"
                : speaking
                ? "Microphone paused during spoken playback to prevent feedback"
                : hasUnresolvedOperation
                ? "Reconcile pending booking before capturing new voice input"
                : listening
                ? "Stop listening"
                : "Start English voice input (transcript is editable before sending)"
            }
            onClick={onToggleListening}
          >
            {!recognitionSupported
              ? "Mic Unavailable"
              : listening
              ? "Stop Listening"
              : "Start Voice"}
          </button>

          {ttsSupported && (
            <>
              <button
                type="button"
                className={`btn btn-sm ${
                  ttsEnabled ? "btn-secondary" : "btn-danger-outline"
                }`}
                aria-pressed={ttsEnabled}
                onClick={onToggleTts}
              >
                {ttsEnabled ? "Spoken Replies: On" : "Spoken Replies: Off"}
              </button>

              {speaking && (
                <button
                  type="button"
                  className="btn btn-danger-outline btn-sm"
                  onClick={onStopSpeaking}
                >
                  Stop Speaking
                </button>
              )}

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!hasLastAssistantReply || busy}
                onClick={onReplayLastReply}
              >
                Replay
              </button>
            </>
          )}
        </div>
      </div>

      {listening && (
        <div className="interim-transcript-box" aria-live="polite">
          <strong>Live Transcript:</strong>{" "}
          {interimTranscript ? (
            <span>{interimTranscript}</span>
          ) : (
            <span className="muted-inline">
              Listening in {locale}… Speak clearly. You can edit the captured text below before
              clicking Send.
            </span>
          )}
        </div>
      )}

      {voiceNotice && (
        <div className="voice-notice-box" role="status">
          {voiceNotice}
        </div>
      )}

      <p className="voice-privacy-note">
        Voice Privacy Notice: Browser speech recognition may route audio through an external
        browser/OS speech service (not guaranteed purely local). CareLoop AI stores zero raw audio,
        lets you edit transcripts before sending, and never triggers confirmations from speech alone.
      </p>
    </div>
  );
}
