import { useState } from "react";
import type { VoiceCapabilitiesResponse, VoiceProviderMode } from "../types/api";
import { getUiCopy, SUPPORTED_LANGUAGES } from "../utils/i18n.ts";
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
  pulseSttAvailable?: boolean;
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
  pulseSttAvailable = false,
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
  const ui = getUiCopy(locale);

  const sttSupported = capabilities.recognitionSupported || Boolean(pulseSttAvailable);
  const stateLabel = formatVoiceMachineStateLabel(machineState, locale);
  const stateCss = machineState.toLowerCase();
  const safetyBlocked =
    isLockedClinical || hasPendingConfirmation || hasUnresolvedOperation;
  const manualMicDisabled =
    !sttSupported || busy || speaking || safetyBlocked;
  const smartCanStart =
    sttSupported && consentGranted && !safetyBlocked && !busy;

  const meterPercent = audioMeterActive
    ? Math.min(100, Math.max(4, Math.round(audioLevel * 100)))
    : machineState === "HEARING_SPEECH"
    ? 68
    : listening
    ? 18
    : 0;

  return (
    <div className="voice-controls-panel" aria-label={ui.voice.langSelectAria}>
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

          <div className="voice-mode-switch" role="group" aria-label={ui.voice.manualMode}>
            <button
              type="button"
              className={`voice-mode-btn ${voiceMode === "manual" ? "active" : ""}`}
              onClick={() => onVoiceModeChange("manual")}
              disabled={busy}
            >
              {ui.voice.manualMode}
            </button>
            <button
              type="button"
              className={`voice-mode-btn ${voiceMode === "smart" ? "active" : ""}`}
              onClick={() => onVoiceModeChange("smart")}
              disabled={busy || !sttSupported}
              title={!consentGranted ? ui.voice.smartLockedTitle : ui.voice.smartReadyTitle}
            >
              {ui.voice.smartMode}
            </button>
          </div>

          <label className="voice-locale-label">
            <span className="sr-only">{ui.voice.langSelectAria}</span>
            <select
              value={locale}
              onChange={(e) => onLocaleChange(e.target.value as SpeechLocale)}
              disabled={busy}
              aria-label={ui.voice.langSelectAria}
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
                  title={!consentGranted ? ui.voice.smartLockedTitle : ui.voice.smartReadyTitle}
                  onClick={onStartConversation}
                >
                  {ui.voice.startConv}
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={onPauseConversation}
                  >
                    {ui.voice.pauseConv}
                  </button>
                  <button
                    type="button"
                    className="btn btn-listening-active btn-sm"
                    onClick={onEndConversation}
                  >
                    {ui.voice.endConv}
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
              aria-label={listening ? ui.voice.stopListening : ui.voice.startVoice}
              onClick={onToggleManualListening}
            >
              {!sttSupported
                ? ui.voice.micUnavailable
                : listening
                ? ui.voice.stopListening
                : ui.voice.startVoice}
            </button>
          )}

          {(ttsSupported || voiceCapabilities?.smallest_tts_available) && (
            <>
              {speaking && sttSupported && !safetyBlocked && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={onInterruptAndSpeak}
                >
                  {ui.voice.interruptSpeak}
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
                {ttsEnabled ? ui.voice.voiceOn : ui.voice.voiceOff}
              </button>

              {speaking && (
                <button
                  type="button"
                  className="btn btn-danger-outline btn-sm"
                  onClick={onStopSpeaking}
                >
                  {ui.voice.stopSpeaking}
                </button>
              )}

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={!hasLastAssistantReply || busy}
                onClick={onReplayLastReply}
              >
                {ui.voice.replay}
              </button>
            </>
          )}
        </div>
      </div>

      {/* Live audio activity & secondary voice settings */}
      <div className="voice-subcontrols-row">
        <div className="audio-meter-wrap">
          <span className="audio-meter-label">
            {audioMeterActive ? ui.voice.micLevel : ui.voice.activity}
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
              <span>{ui.voice.speed}</span>
              <select
                value={String(voiceRate)}
                onChange={(e) => onVoiceRateChange(Number(e.target.value))}
                aria-label={ui.voice.speed}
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
              <span>{ui.voice.ttsEngine}</span>
              <select
                value={voiceProviderMode}
                onChange={(e) => onVoiceProviderModeChange(e.target.value as VoiceProviderMode)}
                aria-label={ui.voice.ttsEngine}
                className="voice-locale-select"
              >
                <option value="auto">{ui.voice.ttsEngineAuto}</option>
                <option value="browser">{ui.voice.ttsEngineBrowser}</option>
              </select>
            </label>
          )}

          {voiceMode === "smart" && (
            <label className="voice-mini-setting">
              <span>{ui.voice.pauseGrace}</span>
              <select
                value={silenceGracePreset}
                onChange={(e) => onSilenceGraceChange(e.target.value as SilenceGracePreset)}
                aria-label={ui.voice.pauseGrace}
                className="voice-locale-select"
              >
                <option value="fast">{ui.voice.graceFast}</option>
                <option value="balanced">{ui.voice.graceBalanced}</option>
                <option value="patient">{ui.voice.gracePatient}</option>
              </select>
            </label>
          )}

          <button
            type="button"
            className="btn-link"
            onClick={() => setShowDiagnostics((prev) => !prev)}
            aria-expanded={showDiagnostics}
          >
            {showDiagnostics ? ui.voice.hideDiagnostics : ui.voice.showDiagnostics}
          </button>
        </div>
      </div>

      {!consentGranted && voiceMode === "smart" && (
        <div className="voice-notice-box" role="status">
          {ui.voice.smartConsentNote}
        </div>
      )}

      {listening && (
        <div className="interim-transcript-box" aria-live="polite">
          <strong>{ui.voice.liveTranscript}</strong>{" "}
          {interimTranscript ? (
            <span>{interimTranscript}</span>
          ) : (
            <span className="muted-inline">{ui.voice.listeningPrompt(locale)}</span>
          )}
        </div>
      )}

      {autoSubmitPending && (
        <div className="auto-submit-bar" role="status" aria-live="polite">
          <span>{ui.voice.autoSubmitPrompt}</span>
          <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              onClick={onSendAutoSubmitNow}
            >
              {ui.voice.sendNow}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onCancelAutoSubmit}
            >
              {ui.voice.cancelEdit}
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
        <div className="voice-diagnostics-panel" aria-label={ui.voice.showDiagnostics}>
          <div className="diag-grid">
            <div>
              <span className="diag-key">{ui.voice.diagEngine}</span>{" "}
              <strong>{latencyMetrics.providerLabel || capabilities.providerLabel}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagOnDevice}</span>{" "}
              <span>
                {capabilities.onDeviceStatus === "supported_probe"
                  ? "API probe present"
                  : "Browser/OS default"}
              </span>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagContinuous}</span>{" "}
              <span>
                {capabilities.continuousSupported ? "Yes" : "No"} / Standard
              </span>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagBrowserVoices}</span>{" "}
              <span>{capabilities.availableEnglishVoices}</span>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagNeuralTts}</span>{" "}
              <strong>
                {activeTtsProviderLabel ??
                  (voiceCapabilities?.smallest_tts_available
                    ? `${voiceCapabilities.tts_model} (${voiceCapabilities.voices[locale] ?? "chinmayi"})`
                    : ui.voice.ttsEngineBrowser)}
              </strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagMicStartup}</span>{" "}
              <strong>{formatMs(latencyMetrics.micStartupMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagFirstInterim}</span>{" "}
              <strong>{formatMs(latencyMetrics.firstInterimMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagFinalResult}</span>{" "}
              <strong>{formatMs(latencyMetrics.finalResultMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagPauseWait}</span>{" "}
              <strong>{formatMs(latencyMetrics.endOfSpeechWaitMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagBackendTurn}</span>{" "}
              <strong>{formatMs(latencyMetrics.backendResponseMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagTtsStartup}</span>{" "}
              <strong>{formatMs(latencyMetrics.ttsDelayMs)}</strong>
            </div>
            <div>
              <span className="diag-key">{ui.voice.diagTotalTurn}</span>{" "}
              <strong>{formatMs(latencyMetrics.totalTurnMs)}</strong>
            </div>
          </div>
          <p className="diag-honesty-note">{ui.voice.diagHonesty}</p>
        </div>
      )}

      <p className="voice-privacy-note">{ui.voice.voicePrivacyNote}</p>
    </div>
  );
}
