import { useState } from "react";
import type { VoiceCapabilitiesResponse, VoiceProviderMode } from "../types/api";
import { SUPPORTED_LANGUAGES } from "../utils/i18n.ts";
import {
  formatVoiceMachineStateLabel,
  type SilenceGracePreset,
  type SpeechLocale,
  type SpeechProviderCapabilities,
  type VoiceLatencySnapshot,
  type VoiceMachineState,
  type VoiceMode,
} from "../utils/voiceController.ts";

interface VoiceControlsBarProps {
  machineState: VoiceMachineState;
  voiceMode: VoiceMode;
  onVoiceModeChange: (mode: VoiceMode) => void;
  smartConversationActive: boolean;
  consentGranted: boolean;
  isLockedClinical: boolean;
  hasPendingConfirmation: boolean;
  hasUnresolvedOperation: boolean;
  locale: SpeechLocale;
  onLocaleChange: (locale: SpeechLocale) => void;
  voiceRate: number;
  onVoiceRateChange: (rate: number) => void;
  silenceGracePreset: SilenceGracePreset;
  onSilenceGraceChange: (preset: SilenceGracePreset) => void;
  capabilities: SpeechProviderCapabilities;
  ttsSupported: boolean;
  listening: boolean;
  speaking: boolean;
  ttsEnabled: boolean;
  busy: boolean;
  hasLastAssistantReply: boolean;
  interimTranscript: string;
  autoSubmitPending: boolean;
  audioLevel: number;
  audioMeterActive: boolean;
  voiceNotice: string | null;
  latencyMetrics: VoiceLatencySnapshot;
  voiceCapabilities?: VoiceCapabilitiesResponse | null;
  voiceProviderMode?: VoiceProviderMode;
  onVoiceProviderModeChange?: (mode: VoiceProviderMode) => void;
  activeTtsProviderLabel?: string | null;
  onStartConversation: () => void;
  onPauseConversation: () => void;
  onEndConversation: () => void;
  onToggleManualListening: () => void;
  onInterruptAndSpeak: () => void;
  onCancelAutoSubmit: () => void;
  onSendAutoSubmitNow: () => void;
  onToggleTts: () => void;
  onStopSpeaking: () => void;
  onReplayLastReply: () => void;
}

function formatMs(val: number | null): string {
  return val === null ? "—" : `${val} ms`;
}

export function VoiceControlsBar({
  machineState,
  voiceMode,
  onVoiceModeChange,
  smartConversationActive,
  consentGranted,
  isLockedClinical,
  hasPendingConfirmation,
  hasUnresolvedOperation,
  locale,
  onLocaleChange,
  voiceRate,
  onVoiceRateChange,
  silenceGracePreset,
  onSilenceGraceChange,
  capabilities,
  ttsSupported,
  listening,
  speaking,
  ttsEnabled,
  busy,
  hasLastAssistantReply,
  interimTranscript,
  autoSubmitPending,
  audioLevel,
  audioMeterActive,
  voiceNotice,
  latencyMetrics,
  voiceCapabilities,
  voiceProviderMode = "auto",
  onVoiceProviderModeChange,
  activeTtsProviderLabel,
  onStartConversation,
  onPauseConversation,
  onEndConversation,
  onToggleManualListening,
  onInterruptAndSpeak,
  onCancelAutoSubmit,
  onSendAutoSubmitNow,
  onToggleTts,
  onStopSpeaking,
  onReplayLastReply,
}: VoiceControlsBarProps) {
  const [showDiagnostics, setShowDiagnostics] = useState(false);

  const stateLabel = formatVoiceMachineStateLabel(machineState);
  const stateCss = machineState.toLowerCase();
  const safetyBlocked =
    isLockedClinical || hasPendingConfirmation || hasUnresolvedOperation;
  const manualMicDisabled =
    !capabilities.recognitionSupported || busy || speaking || safetyBlocked;
  const smartCanStart =
    capabilities.recognitionSupported && consentGranted && !safetyBlocked && !busy;

  const meterPercent = audioMeterActive
    ? Math.min(100, Math.max(4, Math.round(audioLevel * 100)))
    : machineState === "HEARING_SPEECH"
    ? 68
    : listening
    ? 18
    : 0;

  return (
    <div className="voice-controls-panel" aria-label="Voice Assistant 2.0 reception controls">
      <div className="voice-top-row">
        <div className="voice-status-group">
          <span
            className={`voice-status-badge state-${stateCss}`}
            role="status"
            aria-live="polite"
          >
            <span className="voice-dot" aria-hidden="true" />
            {stateLabel}
          </span>

          <div className="voice-mode-switch" role="group" aria-label="Voice interaction mode">
            <button
              type="button"
              className={`voice-mode-btn ${voiceMode === "manual" ? "active" : ""}`}
              onClick={() => onVoiceModeChange("manual")}
              disabled={busy}
            >
              Manual Voice
            </button>
            <button
              type="button"
              className={`voice-mode-btn ${voiceMode === "smart" ? "active" : ""}`}
              onClick={() => onVoiceModeChange("smart")}
              disabled={busy || !capabilities.recognitionSupported}
              title={
                !consentGranted
                  ? "Grant synthetic intake consent before starting hands-free Smart Conversation Mode"
                  : "Automatic hands-free receptionist turn-taking after consent"
              }
            >
              Smart Conversation
            </button>
          </div>

          <label className="voice-locale-label">
            <span className="sr-only">Speech recognition language</span>
            <select
              value={locale}
              onChange={(e) => onLocaleChange(e.target.value as SpeechLocale)}
              disabled={busy}
              aria-label="Speech recognition language"
              className="voice-locale-select"
            >
              {SUPPORTED_LANGUAGES.map((lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.nativeLabel} · {lang.code}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="voice-action-buttons">
          {voiceMode === "smart" ? (
            <>
              {!smartConversationActive ? (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={!smartCanStart}
                  title={
                    !consentGranted
                      ? "Grant consent first before activating Smart Conversation Mode"
                      : safetyBlocked
                      ? "Complete confirmation, safety lock, or recovery before resuming conversation"
                      : "Start hands-free voice conversation"
                  }
                  onClick={onStartConversation}
                >
                  Start Conversation
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={onPauseConversation}
                  >
                    Pause Conversation
                  </button>
                  <button
                    type="button"
                    className="btn btn-listening-active btn-sm"
                    onClick={onEndConversation}
                  >
                    End Conversation
                  </button>
                </>
              )}
            </>
          ) : (
            <button
              type="button"
              className={`btn btn-sm ${
                listening ? "btn-listening-active" : "btn-primary"
              }`}
              disabled={manualMicDisabled}
              aria-pressed={listening}
              aria-label={listening ? "Stop voice listening" : "Start voice listening"}
              onClick={onToggleManualListening}
            >
              {!capabilities.recognitionSupported
                ? "Mic Unavailable"
                : listening
                ? "Stop Listening"
                : "Start Voice"}
            </button>
          )}

          {ttsSupported && (
            <>
              {speaking && capabilities.recognitionSupported && !safetyBlocked && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={onInterruptAndSpeak}
                  title="Stop spoken response and switch to microphone input"
                >
                  Interrupt &amp; Speak
                </button>
              )}

              <button
                type="button"
                className={`btn btn-sm ${
                  ttsEnabled ? "btn-secondary" : "btn-danger-outline"
                }`}
                aria-pressed={ttsEnabled}
                onClick={onToggleTts}
              >
                {ttsEnabled ? "Voice Replies: On" : "Voice Replies: Off"}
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

      {/* Live audio activity & secondary voice settings */}
      <div className="voice-subcontrols-row">
        <div className="audio-meter-wrap" title={audioMeterActive ? "Live microphone RMS input level" : "Speech recognition activity indicator"}>
          <span className="audio-meter-label">
            {audioMeterActive ? "Mic Level" : "Activity"}
          </span>
          <div className="audio-meter-track" aria-hidden="true">
            <div
              className={`audio-meter-fill ${listening ? "active" : ""}`}
              style={{ width: `${meterPercent}%` }}
            />
          </div>
        </div>

        <div className="voice-tuning-group">
          {(ttsSupported || voiceCapabilities?.smallest_tts_available) && (
            <label className="voice-mini-setting">
              <span>Speed:</span>
              <select
                value={String(voiceRate)}
                onChange={(e) => onVoiceRateChange(Number(e.target.value))}
                aria-label="Speech reply speed"
                className="voice-locale-select"
              >
                <option value="0.9">0.9x</option>
                <option value="1">1.0x</option>
                <option value="1.05">1.05x</option>
                <option value="1.15">1.15x</option>
                <option value="1.25">1.25x</option>
              </select>
            </label>
          )}

          {voiceCapabilities?.smallest_configured && onVoiceProviderModeChange && (
            <label className="voice-mini-setting">
              <span>TTS Engine:</span>
              <select
                value={voiceProviderMode}
                onChange={(e) => onVoiceProviderModeChange(e.target.value as VoiceProviderMode)}
                aria-label="Voice synthesis engine"
                className="voice-locale-select"
              >
                <option value="auto">Smallest.ai + Browser Fallback</option>
                <option value="browser">Browser Speech Only</option>
              </select>
            </label>
          )}

          {voiceMode === "smart" && (
            <label className="voice-mini-setting">
              <span>Pause Grace:</span>
              <select
                value={silenceGracePreset}
                onChange={(e) => onSilenceGraceChange(e.target.value as SilenceGracePreset)}
                aria-label="End of speech pause window"
                className="voice-locale-select"
              >
                <option value="fast">Fast (0.9s)</option>
                <option value="balanced">Balanced (1.25s)</option>
                <option value="patient">Patient (2.0s)</option>
              </select>
            </label>
          )}

          <button
            type="button"
            className="btn-link"
            onClick={() => setShowDiagnostics((prev) => !prev)}
            aria-expanded={showDiagnostics}
          >
            {showDiagnostics ? "Hide Voice Diagnostics" : "Voice Diagnostics"}
          </button>
        </div>
      </div>

      {!consentGranted && voiceMode === "smart" && (
        <div className="voice-notice-box" role="status">
          Smart Conversation Mode activates only after you explicitly grant synthetic data consent
          above. You can still type or use Manual Voice Mode.
        </div>
      )}

      {listening && (
        <div className="interim-transcript-box" aria-live="polite">
          <strong>Live Transcript:</strong>{" "}
          {interimTranscript ? (
            <span>{interimTranscript}</span>
          ) : (
            <span className="muted-inline">
              Listening in {locale} ({capabilities.continuousSupported ? "continuous" : "turn"} mode)…
              Speak clearly; edit text below anytime.
            </span>
          )}
        </div>
      )}

      {autoSubmitPending && (
        <div className="auto-submit-bar" role="status" aria-live="polite">
          <span>
            Finalizing your spoken message shortly — review or edit below, send now, or cancel to keep editing.
          </span>
          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={onSendAutoSubmitNow}
            >
              Send Now
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onCancelAutoSubmit}
            >
              Cancel Auto-Send &amp; Edit
            </button>
          </div>
        </div>
      )}

      {voiceNotice && (
        <div className="voice-notice-box" role="status">
          {voiceNotice}
        </div>
      )}

      {showDiagnostics && (
        <div className="voice-diagnostics-panel" aria-label="Speech engine latency and capability diagnostics">
          <div className="diag-grid">
            <div>
              <span className="diag-key">Engine:</span>{" "}
              <strong>{capabilities.providerLabel}</strong>
            </div>
            <div>
              <span className="diag-key">On-Device Probe:</span>{" "}
              <span>
                {capabilities.onDeviceStatus === "supported_probe"
                  ? "API probe present"
                  : "Browser cloud/OS default"}
              </span>
            </div>
            <div>
              <span className="diag-key">Continuous / Phrase Hints:</span>{" "}
              <span>
                {capabilities.continuousSupported ? "Yes" : "No"} /{" "}
                {capabilities.phraseBiasingSupported
                  ? "Disabled (Standard compatibility)"
                  : "Standard mode"}
              </span>
            </div>
            <div>
              <span className="diag-key">English Voices:</span>{" "}
              <span>{capabilities.availableEnglishVoices}</span>
            </div>
            <div>
              <span className="diag-key">Neural TTS:</span>{" "}
              <strong>
                {activeTtsProviderLabel ??
                  (voiceCapabilities?.smallest_tts_available
                    ? `${voiceCapabilities.tts_model} (${voiceCapabilities.voices[locale] ?? "chinmayi"})`
                    : "Browser fallback")}
              </strong>
            </div>
            <div>
              <span className="diag-key">Mic Startup:</span>{" "}
              <strong>{formatMs(latencyMetrics.micStartupMs)}</strong>
            </div>
            <div>
              <span className="diag-key">First Interim:</span>{" "}
              <strong>{formatMs(latencyMetrics.firstInterimMs)}</strong>
            </div>
            <div>
              <span className="diag-key">Final Result:</span>{" "}
              <strong>{formatMs(latencyMetrics.finalResultMs)}</strong>
            </div>
            <div>
              <span className="diag-key">End-of-Speech Wait:</span>{" "}
              <strong>{formatMs(latencyMetrics.endOfSpeechWaitMs)}</strong>
            </div>
            <div>
              <span className="diag-key">Backend Turn:</span>{" "}
              <strong>{formatMs(latencyMetrics.backendResponseMs)}</strong>
            </div>
            <div>
              <span className="diag-key">TTS Startup:</span>{" "}
              <strong>{formatMs(latencyMetrics.ttsDelayMs)}</strong>
            </div>
            <div>
              <span className="diag-key">Total Turn:</span>{" "}
              <strong>{formatMs(latencyMetrics.totalTurnMs)}</strong>
            </div>
          </div>
          <p className="diag-honesty-note">
            Measurements use high-resolution <code>performance.now()</code> in this browser session.
            Unobserved steps show &ldquo;&mdash;&rdquo;. Web Speech recognition speed depends on your
            browser/OS speech service.
          </p>
        </div>
      )}

      <p className="voice-privacy-note">
        Voice Privacy Notice: Browser speech recognition may route audio through an external
        browser/OS speech service (not guaranteed local). CareLoop AI stores zero raw audio, allows
        manual review/editing, and never confirms registration or appointments from speech alone.
      </p>
    </div>
  );
}
