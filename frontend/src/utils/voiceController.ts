/**
 * Browser Web Speech API (SpeechRecognition + speechSynthesis) and Voice 2.0 controller for CareLoop AI.
 *
 * Privacy Notice:
 * - Browser SpeechRecognition implementations (such as Chromium's Web Speech API) may send
 *   audio to external browser or OS speech-recognition services. Speech processing is NOT
 *   claimed to be completely local or private unless a verified local provider is active.
 * - CareLoop AI never persists raw audio streams and only sends patient-approved or
 *   explicitly consented editable text transcripts to /api/v1/conversation/turn.
 * - Recognized speech never grants consent automatically or executes registration / booking
 *   confirmation directly; protected writes require explicit confirmation with a single-use token.
 */

export type SpeechLocale = "en-IN" | "hi-IN" | "kn-IN";
export type VoiceMode = "manual" | "smart";
export type SilenceGracePreset = "fast" | "balanced" | "patient";

import { getUiCopy } from "./i18n.ts";

export const NO_TRANSCRIPT_WATCHDOG_MS = 10000;
export const GRACEFUL_STOP_TIMEOUT_MS = 1500;
export const PULSE_TARGET_SAMPLE_RATE = 16000;
export const PULSE_MAX_RECORD_MS = 12000;
export const PULSE_MIN_RECORD_MS = 250;
export const PULSE_UPLOAD_TIMEOUT_MS = 12000;
export const PULSE_SPEECH_RMS_THRESHOLD = 0.035;
export const PULSE_SILENCE_RMS_THRESHOLD = 0.02;
export const PULSE_SMART_SILENCE_MS = 1350;

export const SILENCE_GRACE_MS: Record<SilenceGracePreset, number> = {
  fast: 700,
  balanced: 1100,
  patient: 1850,
};

/**
 * Compute adaptive end-of-speech grace timeout:
 * - Short clear commands ("Yes", "Cardiology") dispatch quickly without sluggish pauses.
 * - Phone / DOB dictations allow slightly longer breathing room so slow speakers are never cut off.
 */
export function computeAdaptiveGraceMs(
  preset: SilenceGracePreset,
  text: string,
  expectedField?: string,
): number {
  const base = SILENCE_GRACE_MS[preset] ?? 1100;
  if (expectedField === "phone" || expectedField === "dob") {
    return Math.min(2500, base + 350);
  }
  const wordCount = text.trim().split(/\s+/).filter(Boolean).length;
  if (wordCount <= 3 && expectedField !== "full_name") {
    return Math.max(450, base - 300);
  }
  return base;
}

export type VoiceMachineState =
  | "IDLE"
  | "STARTING"
  | "LISTENING"
  | "HEARING_SPEECH"
  | "FINALIZING"
  | "PROCESSING"
  | "SPEAKING"
  | "WAITING_FOR_CONFIRMATION"
  | "RECOVERY_PENDING"
  | "ERROR"
  | "STOPPED";

export type VoiceStatusState =
  | "ready"
  | "listening"
  | "processing"
  | "speaking"
  | "mic_unavailable"
  | "permission_denied"
  | "recovery_pending";

export interface SpeechAlternativeLike {
  transcript?: string;
  confidence?: number;
}

export interface SpeechResultLike {
  isFinal?: boolean;
  length: number;
  [index: number]: SpeechAlternativeLike;
}

export interface SpeechRecognitionEventLike {
  resultIndex?: number;
  results: ArrayLike<SpeechResultLike>;
}

export interface SpeechRecognitionErrorEventLike {
  error?: string;
  message?: string;
}

export interface SpeechGrammarListLike {
  addFromString(string: string, weight?: number): void;
}

export interface SpeechRecognitionInstanceLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives?: number;
  grammars?: SpeechGrammarListLike;
  phrases?: unknown;
  processLocally?: boolean;
  onstart: (() => void) | null;
  onaudiostart?: (() => void) | null;
  onsoundstart?: (() => void) | null;
  onend: (() => void) | null;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onnomatch?: ((ev?: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: SpeechRecognitionErrorEventLike) => void) | null;
  onspeechstart?: (() => void) | null;
  onspeechend?: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

export type SpeechRecognitionCtor = (new () => SpeechRecognitionInstanceLike) & {
  available?: (options?: { langs?: string[]; processLocally?: boolean }) => Promise<string> | string;
};

export interface SpeechSynthesisVoiceLike {
  name: string;
  lang: string;
  default?: boolean;
  localService?: boolean;
}

export interface SpeechSynthesisUtteranceLike {
  text: string;
  lang: string;
  voice?: SpeechSynthesisVoiceLike | null;
  rate: number;
  pitch: number;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
}

export interface SpeechSynthesisLike {
  speaking?: boolean;
  pending?: boolean;
  cancel(): void;
  speak(utterance: SpeechSynthesisUtteranceLike): void;
  getVoices(): SpeechSynthesisVoiceLike[];
}

export interface BrowserSpeechEnv {
  SpeechRecognition?: SpeechRecognitionCtor;
  webkitSpeechRecognition?: SpeechRecognitionCtor;
  SpeechGrammarList?: new () => SpeechGrammarListLike;
  webkitSpeechGrammarList?: new () => SpeechGrammarListLike;
  SpeechRecognitionPhrase?: new (phrase: string, boost?: number) => unknown;
  speechSynthesis?: SpeechSynthesisLike;
  SpeechSynthesisUtterance?: new (text?: string) => SpeechSynthesisUtteranceLike;
  AudioContext?: new () => AudioContext;
  webkitAudioContext?: new () => AudioContext;
  navigator?: {
    userAgent?: string;
    maxTouchPoints?: number;
    mediaDevices?: {
      getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
    };
  };
}

export function isMobileSpeechEnvironment(
  env: BrowserSpeechEnv | undefined = typeof window !== "undefined"
    ? (window as unknown as BrowserSpeechEnv)
    : undefined,
): boolean {
  const nav =
    env?.navigator ??
    (typeof navigator !== "undefined" ? (navigator as BrowserSpeechEnv["navigator"]) : undefined);
  const ua = nav?.userAgent ?? "";
  if (!ua) return false;
  return /\b(Android|Mobile|iPhone|iPad|iPod|CriOS)\b/i.test(ua);
}

export function resolveBrowserRecognitionOptions(params: {
  isMobile?: boolean;
  continuous?: boolean;
  interimResults?: boolean;
} = {}): {
  continuous: boolean;
  interimResults: boolean;
  disableAudioMeterDuringRecognition: boolean;
} {
  const isMobile = Boolean(params.isMobile);
  return {
    continuous: isMobile ? false : (params.continuous ?? true),
    interimResults: params.interimResults ?? true,
    disableAudioMeterDuringRecognition: isMobile,
  };
}

export interface SpeechProviderCapabilities {
  recognitionSupported: boolean;
  providerLabel: string;
  continuousSupported: boolean;
  interimResultsSupported: boolean;
  grammarHintsSupported: boolean;
  phraseBiasingSupported: boolean;
  onDeviceStatus: "supported_probe" | "unsupported_api";
  ttsSupported: boolean;
  availableEnglishVoices: number;
  audioMeterSupported: boolean;
}

export const CARE_LOOP_CONTEXT_PHRASES: readonly string[] = [
  "Primary Care",
  "Cardiology",
  "Pediatrics",
  "Urgent Care",
  "appointment",
  "date of birth",
  "phone number",
  "synthetic patient",
  "tomorrow",
  "today",
  "June",
  "December",
  "January",
  "February",
  "Dr. Elena Rostova",
  "morning",
  "afternoon",
];

export function buildCareLoopJsgfGrammar(): string {
  const escaped = CARE_LOOP_CONTEXT_PHRASES.map((p) => p.replace(/[;|/()]/g, " ").trim()).filter(
    Boolean,
  );
  return `#JSGF V1.0; grammar careloop; public <careloop> = ${escaped.join(" | ")} ;`;
}

export function probeSpeechCapabilities(
  env: BrowserSpeechEnv | undefined = typeof window !== "undefined"
    ? (window as unknown as BrowserSpeechEnv)
    : undefined,
): SpeechProviderCapabilities {
  const ctor = getSpeechRecognitionCtor(env);
  const recognitionSupported = Boolean(ctor);
  const providerLabel = env?.SpeechRecognition
    ? "Web SpeechRecognition"
    : env?.webkitSpeechRecognition
    ? "WebKit SpeechRecognition"
    : "Unavailable";

  const phraseBiasingSupported = Boolean(env?.SpeechRecognitionPhrase);
  const onDeviceProbeSupported = Boolean(ctor && typeof ctor.available === "function");

  const ttsSupported = isSpeechSynthesisSupported(env);
  let englishVoiceCount = 0;
  if (ttsSupported && env?.speechSynthesis) {
    try {
      englishVoiceCount = env.speechSynthesis
        .getVoices()
        .filter((v) => (v.lang || "").toLowerCase().startsWith("en")).length;
    } catch {
      englishVoiceCount = 0;
    }
  }

  const hasAudioCtx = Boolean(env?.AudioContext ?? env?.webkitAudioContext);
  const hasGetUserMedia = Boolean(
    env?.navigator?.mediaDevices && typeof env.navigator.mediaDevices.getUserMedia === "function",
  );

  const isMobile = isMobileSpeechEnvironment(env);

  return {
    recognitionSupported,
    providerLabel,
    continuousSupported: recognitionSupported && !isMobile,
    interimResultsSupported: recognitionSupported,
    grammarHintsSupported: false,
    phraseBiasingSupported,
    onDeviceStatus: onDeviceProbeSupported ? "supported_probe" : "unsupported_api",
    ttsSupported,
    availableEnglishVoices: englishVoiceCount,
    audioMeterSupported: hasAudioCtx && hasGetUserMedia,
  };
}

export function applyContextualPhraseHints(
  rec: SpeechRecognitionInstanceLike,
  env: BrowserSpeechEnv | undefined = typeof window !== "undefined"
    ? (window as unknown as BrowserSpeechEnv)
    : undefined,
  options: { enablePhraseBiasing?: boolean } = {},
): { grammarApplied: boolean; phrasesApplied: boolean } {
  let phrasesApplied = false;
  if (!env || !options.enablePhraseBiasing) {
    return { grammarApplied: false, phrasesApplied: false };
  }

  if (env.SpeechRecognitionPhrase && "phrases" in rec) {
    try {
      const PhraseCtor = env.SpeechRecognitionPhrase;
      rec.phrases = CARE_LOOP_CONTEXT_PHRASES.slice(0, 12).map((phrase) => new PhraseCtor(phrase, 3.0));
      phrasesApplied = true;
    } catch {
      phrasesApplied = false;
    }
  }

  return { grammarApplied: false, phrasesApplied };
}

export interface SpeechRecognitionProvider {
  readonly id: string;
  probeCapabilities(env?: BrowserSpeechEnv): SpeechProviderCapabilities;
  createRecognition(
    locale: SpeechLocale,
    options?: {
      continuous?: boolean;
      interimResults?: boolean;
      enablePhraseBiasing?: boolean;
      env?: BrowserSpeechEnv;
    },
  ): SpeechRecognitionInstanceLike | null;
}

export const WebSpeechRecognitionProvider: SpeechRecognitionProvider = {
  id: "browser-web-speech",
  probeCapabilities(env) {
    return probeSpeechCapabilities(env);
  },
  createRecognition(locale, options = {}) {
    const ctor = getSpeechRecognitionCtor(options.env);
    if (!ctor) return null;
    const rec = new ctor();
    rec.lang = locale;
    rec.interimResults = options.interimResults ?? true;
    rec.maxAlternatives = 1;
    try {
      rec.continuous = options.continuous ?? true;
    } catch {
      rec.continuous = false;
    }
    // Phrase biasing is disabled by default for maximum browser compatibility.
    if (options.enablePhraseBiasing) {
      applyContextualPhraseHints(rec, options.env, { enablePhraseBiasing: true });
    }
    return rec;
  },
};

export function getSpeechRecognitionCtor(
  env: BrowserSpeechEnv | undefined = typeof window !== "undefined"
    ? (window as unknown as BrowserSpeechEnv)
    : undefined,
): SpeechRecognitionCtor | null {
  if (!env) return null;
  return env.SpeechRecognition ?? env.webkitSpeechRecognition ?? null;
}

export function isSpeechSynthesisSupported(
  env: BrowserSpeechEnv | undefined = typeof window !== "undefined"
    ? (window as unknown as BrowserSpeechEnv)
    : undefined,
): boolean {
  return Boolean(env?.speechSynthesis && env?.SpeechSynthesisUtterance);
}

export function resolveEffectiveVoiceStatus(params: {
  hasUnresolvedOperation: boolean;
  processing: boolean;
  speaking: boolean;
  recognitionSupported: boolean;
  permissionDenied: boolean;
  listening: boolean;
}): VoiceStatusState {
  if (params.hasUnresolvedOperation) return "recovery_pending";
  if (params.processing) return "processing";
  if (params.speaking) return "speaking";
  if (!params.recognitionSupported) return "mic_unavailable";
  if (params.permissionDenied) return "permission_denied";
  if (params.listening) return "listening";
  return "ready";
}

export function formatVoiceStatusLabel(state: VoiceStatusState): string {
  switch (state) {
    case "ready":
      return "Ready";
    case "listening":
      return "Listening";
    case "processing":
      return "Processing";
    case "speaking":
      return "Speaking";
    case "mic_unavailable":
      return "Microphone unavailable";
    case "permission_denied":
      return "Permission denied";
    case "recovery_pending":
      return "Recovery pending";
  }
}

export function resolveEffectiveVoiceMachineState(params: {
  hasUnresolvedOperation: boolean;
  isLockedClinical: boolean;
  hasPendingConfirmation: boolean;
  processing: boolean;
  speaking: boolean;
  recognitionSupported: boolean;
  permissionDenied: boolean;
  machineState: VoiceMachineState;
}): VoiceMachineState {
  if (params.hasUnresolvedOperation) return "RECOVERY_PENDING";
  if (params.isLockedClinical || params.hasPendingConfirmation) {
    if (params.processing) return "PROCESSING";
    if (params.speaking) return "SPEAKING";
    return "WAITING_FOR_CONFIRMATION";
  }
  if (params.processing) return "PROCESSING";
  if (params.speaking) return "SPEAKING";
  if (!params.recognitionSupported || params.permissionDenied) return "ERROR";
  return params.machineState;
}

export function formatVoiceMachineStateLabel(
  state: VoiceMachineState,
  locale: SpeechLocale = "en-IN",
): string {
  const states = getUiCopy(locale).voice.states;
  if (states && state in states) {
    return states[state];
  }
  switch (state) {
    case "IDLE":
      return "Idle";
    case "STARTING":
      return "Starting Mic";
    case "LISTENING":
      return "Listening";
    case "HEARING_SPEECH":
      return "Hearing Speech";
    case "FINALIZING":
      return "Finalizing Turn";
    case "PROCESSING":
      return "Processing";
    case "SPEAKING":
      return "Speaking";
    case "WAITING_FOR_CONFIRMATION":
      return "Waiting for Click Confirmation";
    case "RECOVERY_PENDING":
      return "Recovery Pending";
    case "ERROR":
      return "Voice Error";
    case "STOPPED":
      return "Paused / Stopped";
  }
}

export interface VoiceLatencySnapshot {
  micStartupMs: number | null;
  firstInterimMs: number | null;
  finalResultMs: number | null;
  endOfSpeechWaitMs: number | null;
  backendResponseMs: number | null;
  ttsDelayMs: number | null;
  totalTurnMs: number | null;
  providerLabel: string;
}

export class VoiceLatencyTracker {
  private readonly nowFn: () => number;
  private providerLabel = "Web SpeechRecognition";
  private micClickAt: number | null = null;
  private micStartedAt: number | null = null;
  private speechAnchorAt: number | null = null;
  private firstInterimAt: number | null = null;
  private finalResultAt: number | null = null;
  private turnSubmitAt: number | null = null;
  private backendResponseAt: number | null = null;
  private ttsStartAt: number | null = null;

  private micStartupMs: number | null = null;
  private firstInterimMs: number | null = null;
  private finalResultMs: number | null = null;
  private endOfSpeechWaitMs: number | null = null;
  private backendResponseMs: number | null = null;
  private ttsDelayMs: number | null = null;
  private totalTurnMs: number | null = null;

  constructor(nowFn: () => number = () => performance.now(), providerLabel = "Web SpeechRecognition") {
    this.nowFn = nowFn;
    this.providerLabel = providerLabel;
  }

  setProviderLabel(label: string): void {
    this.providerLabel = label;
  }

  markMicRequested(): void {
    const t = this.nowFn();
    this.micClickAt = t;
    this.micStartedAt = null;
    this.speechAnchorAt = t;
    this.firstInterimAt = null;
    this.finalResultAt = null;
  }

  markMicStarted(): void {
    const t = this.nowFn();
    this.micStartedAt = t;
    this.speechAnchorAt = t;
    if (this.micClickAt !== null) {
      this.micStartupMs = Math.max(0, Math.round(t - this.micClickAt));
    }
  }

  markUtteranceBoundary(): void {
    const t = this.nowFn();
    this.speechAnchorAt = t;
    this.firstInterimAt = null;
    this.finalResultAt = null;
  }

  markFirstInterim(): void {
    if (this.firstInterimAt !== null) return;
    const t = this.nowFn();
    this.firstInterimAt = t;
    const base = this.speechAnchorAt ?? this.micStartedAt ?? this.micClickAt;
    if (base !== null) {
      this.firstInterimMs = Math.max(0, Math.round(t - base));
    }
  }

  markFinalResult(): void {
    const t = this.nowFn();
    this.finalResultAt = t;
    const base = this.firstInterimAt ?? this.speechAnchorAt ?? this.micStartedAt ?? this.micClickAt;
    if (base !== null) {
      this.finalResultMs = Math.max(0, Math.round(t - base));
    }
  }

  markTurnSubmitted(): void {
    const t = this.nowFn();
    this.turnSubmitAt = t;
    this.backendResponseAt = null;
    this.ttsStartAt = null;
    if (this.finalResultAt !== null) {
      this.endOfSpeechWaitMs = Math.max(0, Math.round(t - this.finalResultAt));
    }
  }

  markBackendResponded(): void {
    const t = this.nowFn();
    this.backendResponseAt = t;
    if (this.turnSubmitAt !== null) {
      this.backendResponseMs = Math.max(0, Math.round(t - this.turnSubmitAt));
    }
    const turnAnchor = this.finalResultAt ?? this.turnSubmitAt;
    if (turnAnchor !== null) {
      this.totalTurnMs = Math.max(0, Math.round(t - turnAnchor));
    }
  }

  markTtsStarted(): void {
    if (this.backendResponseAt === null || this.ttsStartAt !== null) return;
    const t = this.nowFn();
    this.ttsStartAt = t;
    this.ttsDelayMs = Math.max(0, Math.round(t - this.backendResponseAt));
    const turnAnchor = this.finalResultAt ?? this.turnSubmitAt;
    if (turnAnchor !== null) {
      this.totalTurnMs = Math.max(0, Math.round(t - turnAnchor));
    }
  }

  getSnapshot(): VoiceLatencySnapshot {
    return {
      micStartupMs: this.micStartupMs,
      firstInterimMs: this.firstInterimMs,
      finalResultMs: this.finalResultMs,
      endOfSpeechWaitMs: this.endOfSpeechWaitMs,
      backendResponseMs: this.backendResponseMs,
      ttsDelayMs: this.ttsDelayMs,
      totalTurnMs: this.totalTurnMs,
      providerLabel: this.providerLabel,
    };
  }
}

export interface RecoveryDecision {
  shouldRetry: boolean;
  delayMs: number;
  permissionDenied: boolean;
  disablePhraseBiasing?: boolean;
  message: string;
}

export const MAX_SMART_RECOVERY_RETRIES = 2;

export function classifyRecognitionRecovery(
  errorCode: string | undefined,
  attemptCount: number,
  mode: VoiceMode,
  options: { phraseFallbackUsed?: boolean } = {},
): RecoveryDecision {
  const mapped = mapRecognitionError(errorCode);
  const normalized = (errorCode ?? "").toLowerCase();

  if (mapped.permissionDenied || normalized === "audio-capture") {
    return {
      shouldRetry: false,
      delayMs: 0,
      permissionDenied: mapped.permissionDenied,
      message: mapped.message,
    };
  }

  if (normalized === "phrases-not-supported") {
    if (!options.phraseFallbackUsed) {
      return {
        shouldRetry: true,
        delayMs: 80,
        permissionDenied: false,
        disablePhraseBiasing: true,
        message: "Switched to standard browser voice recognition for compatibility.",
      };
    }
    return {
      shouldRetry: false,
      delayMs: 0,
      permissionDenied: false,
      disablePhraseBiasing: true,
      message:
        "Browser speech model rejected phrase biasing. You can continue with standard voice or type below.",
    };
  }

  if (mode === "smart" && attemptCount < MAX_SMART_RECOVERY_RETRIES) {
    if (normalized === "no-speech" || normalized === "no-match" || normalized === "nomatch") {
      return {
        shouldRetry: true,
        delayMs: attemptCount === 0 ? 300 : 800,
        permissionDenied: false,
        message: "Waiting for speech… Restarting microphone automatically.",
      };
    }
    if (normalized === "network") {
      return {
        shouldRetry: true,
        delayMs: attemptCount === 0 ? 500 : 1200,
        permissionDenied: false,
        message: "Browser speech service paused. Reconnecting once…",
      };
    }
  }

  return {
    shouldRetry: false,
    delayMs: 0,
    permissionDenied: false,
    message: mapped.message,
  };
}

export function extractTranscriptParts(ev: SpeechRecognitionEventLike): {
  finalText: string;
  interimText: string;
} {
  const finalParts: string[] = [];
  const interimParts: string[] = [];
  const startIdx = typeof ev.resultIndex === "number" ? ev.resultIndex : 0;

  for (let i = startIdx; i < ev.results.length; i += 1) {
    const res = ev.results[i];
    const transcript = res?.[0]?.transcript?.trim() ?? "";
    if (!transcript) continue;
    if (res.isFinal) {
      finalParts.push(transcript);
    } else {
      interimParts.push(transcript);
    }
  }
  return {
    finalText: finalParts.join(" ").trim(),
    interimText: interimParts.join(" ").trim(),
  };
}

export interface TranscriptUpdateResult {
  draftText: string;
  interimText: string;
  hasNewFinal: boolean;
  hasAnySpeechInEvent: boolean;
}

/**
 * Tracks speech recognition interim and finalized results per mic session.
 *
 * Keys finalized segments by SpeechRecognitionResultList index so repeated or
 * cumulative onresult callbacks overwrite the same slot instead of appending
 * duplicates, while preserving intentionally repeated words and manual edits.
 */
export class VoiceTranscriptTracker {
  private baseDraft: string;
  private readonly maxLength: number;
  private readonly finalByIndex = new Map<number, string>();
  private committedResultCount = 0;
  private highestObservedResultCount = 0;
  private lastComposedDraft: string;

  constructor(initialDraft = "", maxLength = 1000) {
    this.baseDraft = initialDraft;
    this.maxLength = maxLength;
    this.lastComposedDraft = initialDraft.slice(0, maxLength);
  }

  applyManualEdit(nextDraft: string): void {
    this.baseDraft = nextDraft;
    this.finalByIndex.clear();
    this.committedResultCount = this.highestObservedResultCount;
    this.lastComposedDraft = nextDraft.slice(0, this.maxLength);
  }

  rebaseCleanDraft(nextDraft: string): void {
    this.baseDraft = nextDraft;
    this.finalByIndex.clear();
    this.committedResultCount = this.highestObservedResultCount;
    this.lastComposedDraft = nextDraft.slice(0, this.maxLength);
  }

  applyRecognitionEvent(ev: SpeechRecognitionEventLike): TranscriptUpdateResult {
    const totalResults = ev.results?.length ?? 0;
    if (totalResults > this.highestObservedResultCount) {
      this.highestObservedResultCount = totalResults;
    }

    const interimParts: string[] = [];
    let hasNewFinal = false;
    let hasAnySpeechInEvent = false;

    const startIdx = Math.max(0, this.committedResultCount);
    for (let i = startIdx; i < totalResults; i += 1) {
      const res = ev.results[i];
      const transcript = res?.[0]?.transcript?.trim() ?? "";
      if (!transcript) {
        continue;
      }
      hasAnySpeechInEvent = true;
      if (res.isFinal) {
        if (this.finalByIndex.get(i) !== transcript) {
          this.finalByIndex.set(i, transcript);
          hasNewFinal = true;
        }
      } else {
        interimParts.push(transcript);
      }
    }

    const finalOrdered = Array.from(this.finalByIndex.entries())
      .sort(([a], [b]) => a - b)
      .map(([, text]) => text)
      .join(" ")
      .trim();

    const baseTrimmed = this.baseDraft.trim();
    const composed = finalOrdered
      ? baseTrimmed
        ? `${baseTrimmed} ${finalOrdered}`
        : finalOrdered
      : this.baseDraft;

    this.lastComposedDraft = composed.slice(0, this.maxLength);

    return {
      draftText: this.lastComposedDraft,
      interimText: interimParts.join(" ").trim(),
      hasNewFinal,
      hasAnySpeechInEvent,
    };
  }

  getDraftText(): string {
    return this.lastComposedDraft;
  }
}

export function clearRecognitionHandlers(rec: SpeechRecognitionInstanceLike | null): void {
  if (!rec) return;
  rec.onstart = null;
  rec.onaudiostart = null;
  rec.onsoundstart = null;
  rec.onresult = null;
  rec.onnomatch = null;
  rec.onerror = null;
  rec.onend = null;
  rec.onspeechstart = null;
  rec.onspeechend = null;
}

export function detachAndAbortRecognition(rec: SpeechRecognitionInstanceLike | null): void {
  if (!rec) return;
  clearRecognitionHandlers(rec);
  try {
    rec.abort();
  } catch {
    // Ignore browser abort errors
  }
}

export function stopRecognitionGracefully(
  rec: SpeechRecognitionInstanceLike | null,
  onTimeout: () => void,
  timeoutMs = GRACEFUL_STOP_TIMEOUT_MS,
): number | null {
  if (!rec) return null;
  try {
    rec.stop();
  } catch {
    detachAndAbortRecognition(rec);
    onTimeout();
    return null;
  }
  if (typeof window === "undefined") return null;
  return window.setTimeout(() => {
    onTimeout();
  }, timeoutMs);
}

export function mapRecognitionError(errorCode?: string): {
  permissionDenied: boolean;
  message: string;
} {
  switch ((errorCode ?? "").toLowerCase()) {
    case "not-allowed":
    case "service-not-allowed":
      return {
        permissionDenied: true,
        message:
          "Microphone permission was denied. Enable microphone access in browser site settings or type your message below.",
      };
    case "no-speech":
      return {
        permissionDenied: false,
        message: "No speech detected. Click Start Voice to try again, or type below.",
      };
    case "no-match":
    case "nomatch":
      return {
        permissionDenied: false,
        message: "Speech was unclear to browser recognition. Please repeat clearly or type below.",
      };
    case "audio-capture":
      return {
        permissionDenied: false,
        message: "No working microphone input device was detected. Please use text input below.",
      };
    case "network":
      return {
        permissionDenied: false,
        message:
          "Browser speech recognition encountered a network error. Please use text input below.",
      };
    case "aborted":
      return {
        permissionDenied: false,
        message: "Voice listening stopped.",
      };
    case "phrases-not-supported":
      return {
        permissionDenied: false,
        message:
          "Browser speech model rejected phrase biasing. Switched to standard voice recognition.",
      };
    default:
      return {
        permissionDenied: false,
        message: `Voice recognition stopped (${errorCode || "error"}). You can continue typing below.`,
      };
  }
}

export function pickPreferredVoiceForLanguage(
  voices: SpeechSynthesisVoiceLike[],
  locale: SpeechLocale,
): SpeechSynthesisVoiceLike | null {
  if (!voices || voices.length === 0) return null;
  const lowerLocale = locale.toLowerCase();
  const baseLang = lowerLocale.split("-")[0];

  const scoreVoice = (v: SpeechSynthesisVoiceLike): number => {
    const lang = (v.lang || "").toLowerCase();
    const name = (v.name || "").toLowerCase();
    let score = 0;

    if (baseLang === "en") {
      if (lang === lowerLocale) score += 100;
      else if (lang.startsWith("en-in")) score += 70;
      else if (lang.startsWith("en-us") || lang.startsWith("en-gb")) score += 50;
      else if (lang.startsWith("en")) score += 30;
      else return -1;
    } else {
      // Strictly require matching non-English language family (never fall back to English voice!)
      if (lang === lowerLocale) score += 100;
      else if (lang.startsWith(baseLang)) score += 75;
      else return -1;
    }

    if (name.includes("natural") || name.includes("google") || name.includes("neural")) score += 15;
    if (v.localService) score += 5;
    if (v.default) score += 2;
    return score;
  };

  let best: SpeechSynthesisVoiceLike | null = null;
  let bestScore = -1;
  for (const voice of voices) {
    const s = scoreVoice(voice);
    if (s > bestScore) {
      bestScore = s;
      best = voice;
    }
  }
  return best;
}

export function pickPreferredEnglishVoice(
  voices: SpeechSynthesisVoiceLike[],
  locale: SpeechLocale,
): SpeechSynthesisVoiceLike | null {
  return pickPreferredVoiceForLanguage(voices, locale);
}

/**
 * Strip technical identifiers (UUIDs, MRNs, access codes, tokens) and sensitive demographic details
 * before TTS playback or Replay while keeping emergency 112 guidance clear and intact.
 */
export function sanitizeTextForSpeech(text: string): string {
  if (!text || !text.trim()) return "";

  let cleaned = text.trim();
  // Remove UUIDs (operation_id / appointment_id / session_id)
  cleaned = cleaned.replace(
    /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi,
    "reference code",
  );
  // Remove synthetic MRN identifiers (SYN-XXXXXXXX)
  cleaned = cleaned.replace(/\bSYN-[A-Z0-9]{4,}\b/g, "your synthetic record");
  // Remove returning patient access codes (e.g. CL-XXXX-XXXX, ACC-XXXXXXXX, ACCESS-XXXX)
  cleaned = cleaned.replace(/\b(?:CL|ACC|ACCESS)-[A-Z0-9-]{4,}\b/gi, "your access code");
  // Remove Bearer/JWT or long opaque session tokens
  cleaned = cleaned.replace(/\bBearer\s+[A-Za-z0-9._-]{12,}\b/gi, "session credential");
  cleaned = cleaned.replace(/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g, "session credential");
  // Redact email addresses, phone numbers (without mangling DD-MM-YYYY appointment timestamps), ISO dates, and explicit DOB dates
  cleaned = cleaned.replace(/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, "your email");
  cleaned = cleaned.replace(/\+?\d[\d\s\-]{8,16}\d/g, (match) => {
    if (/^\d{1,2}[-/]\d{1,2}[-/](?:19|20)\d{2}\b/.test(match)) {
      return match;
    }
    const digitCount = match.replace(/\D/g, "").length;
    return digitCount >= 10 ? "your phone number" : match;
  });
  cleaned = cleaned.replace(/\b\d{4}-\d{2}-\d{2}\b/g, "your date of birth");
  cleaned = cleaned.replace(
    /\b(?:dob|date\s+of\s+birth|birth\s+date|born(?:\s+on)?)\s*[:=-]?\s*(?:0?[1-9]|[12]\d|3[01])[-/](?:0?[1-9]|1[0-2])[-/](?:19|20)\d{2}\b/gi,
    "your date of birth",
  );
  // Clean up redundant whitespace or parenthetical "(Reference reference code)"
  cleaned = cleaned.replace(/\(Reference\s+reference code\)/gi, "");
  return cleaned.replace(/\s+/g, " ").trim();
}

export interface SpeakCallbacks {
  onStart?: () => void;
  onEnd?: () => void;
  onError?: () => void;
}

/**
 * Speak an assistant response safely via speechSynthesis:
 * - Cancels any active/queued speech before speaking.
 * - Stops active microphone recognition via stopMicBeforeSpeak to avoid feedback loops.
 * - Sanitizes technical UUIDs and demographics from spoken text.
 */
export function speakSanitizedResponse(
  rawText: string,
  locale: SpeechLocale,
  options: {
    env?: BrowserSpeechEnv;
    rate?: number;
    stopMicBeforeSpeak?: () => void;
    onNativeVoiceUnavailable?: () => void;
    callbacks?: SpeakCallbacks;
  } = {},
): boolean {
  const env =
    options.env ??
    (typeof window !== "undefined" ? (window as unknown as BrowserSpeechEnv) : undefined);
  if (!isSpeechSynthesisSupported(env) || !env?.speechSynthesis || !env?.SpeechSynthesisUtterance) {
    return false;
  }

  const spokenText = sanitizeTextForSpeech(rawText);
  if (!spokenText) return false;

  const voices = env.speechSynthesis.getVoices();
  const preferredVoice = pickPreferredVoiceForLanguage(voices, locale);
  if (!locale.startsWith("en") && !preferredVoice) {
    // Never silently pretend an unrelated English voice speaks Hindi/Kannada/Urdu.
    options.onNativeVoiceUnavailable?.();
    return false;
  }

  // Prevent acoustic feedback: stop mic capture and cancel previous utterance first.
  options.stopMicBeforeSpeak?.();
  env.speechSynthesis.cancel();

  const utterance = new env.SpeechSynthesisUtterance(spokenText);
  utterance.lang = locale;
  const clampedRate =
    typeof options.rate === "number" && Number.isFinite(options.rate)
      ? Math.min(1.4, Math.max(0.75, options.rate))
      : 1.05;
  utterance.rate = clampedRate;
  utterance.pitch = 1.0;

  if (preferredVoice) {
    utterance.voice = preferredVoice;
  }

  utterance.onstart = () => {
    options.callbacks?.onStart?.();
  };
  utterance.onend = () => {
    options.callbacks?.onEnd?.();
  };
  utterance.onerror = () => {
    options.callbacks?.onEnd?.();
    options.callbacks?.onError?.();
  };

  env.speechSynthesis.speak(utterance);
  return true;
}

/**
 * Optional live microphone RMS volume monitor via Web Audio API.
 * Fails softly if AudioContext or getUserMedia is unavailable or blocked,
 * without interfering with SpeechRecognition.
 */
export class MicAudioLevelMonitor {
  private stream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private rafId: number | null = null;
  private active = false;
  private lastEmitAt = 0;

  async start(onLevel: (level: number) => void, onUnsupported?: () => void): Promise<boolean> {
    this.stop();
    if (
      typeof window === "undefined" ||
      !navigator?.mediaDevices?.getUserMedia ||
      !(window.AudioContext || (window as unknown as BrowserSpeechEnv).webkitAudioContext)
    ) {
      onUnsupported?.();
      return false;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const Ctor =
        window.AudioContext || (window as unknown as BrowserSpeechEnv).webkitAudioContext!;
      const ctx = new Ctor();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      this.stream = stream;
      this.audioCtx = ctx;
      this.analyser = analyser;
      this.active = true;

      const data = new Uint8Array(analyser.frequencyBinCount);
      const sampleLoop = (ts: number) => {
        if (!this.active || !this.analyser) return;
        if (ts - this.lastEmitAt >= 65) {
          this.lastEmitAt = ts;
          this.analyser.getByteTimeDomainData(data);
          let sumSq = 0;
          for (let i = 0; i < data.length; i += 1) {
            const centered = (data[i] - 128) / 128;
            sumSq += centered * centered;
          }
          const rms = Math.sqrt(sumSq / data.length);
          const scaled = Math.min(1, Math.max(0, rms * 4.5));
          onLevel(Number(scaled.toFixed(2)));
        }
        this.rafId = window.requestAnimationFrame(sampleLoop);
      };
      this.rafId = window.requestAnimationFrame(sampleLoop);
      return true;
    } catch {
      this.stop();
      onUnsupported?.();
      return false;
    }
  }

  stop(): void {
    this.active = false;
    if (this.rafId !== null && typeof window !== "undefined") {
      window.cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.stream) {
      try {
        this.stream.getTracks().forEach((track) => track.stop());
      } catch {
        // Ignore cleanup errors
      }
      this.stream = null;
    }
    if (this.audioCtx) {
      try {
        void this.audioCtx.close();
      } catch {
        // Ignore close errors
      }
      this.audioCtx = null;
    }
    this.analyser = null;
  }
}

/**
 * Clean single-active-stream audio playback manager for backend neural TTS (Smallest.ai).
 * Supports immediate stop/interrupt, AbortController fetch cancellation, object-URL cleanup,
 * and clean fallback callback when upstream audio fails or drops mid-stream.
 */
export class SmallestAudioTtsPlayer {
  private controller: AbortController | null = null;
  private audioEl: HTMLAudioElement | null = null;
  private objectUrl: string | null = null;
  private playEpoch = 0;

  stop(): void {
    this.playEpoch += 1;
    if (this.controller) {
      try {
        this.controller.abort();
      } catch {
        // Ignore abort errors
      }
      this.controller = null;
    }
    if (this.audioEl) {
      try {
        this.audioEl.onended = null;
        this.audioEl.onerror = null;
        this.audioEl.pause();
        this.audioEl.src = "";
      } catch {
        // Ignore cleanup errors
      }
      this.audioEl = null;
    }
    if (this.objectUrl && typeof URL !== "undefined") {
      try {
        URL.revokeObjectURL(this.objectUrl);
      } catch {
        // Ignore revoke errors
      }
      this.objectUrl = null;
    }
  }

  async playFromFetcher(
    fetcher: (signal: AbortSignal) => Promise<{ blob: Blob; voiceId: string | null }>,
    callbacks: {
      stopMicBeforeSpeak?: () => void;
      onStart?: (voiceId: string | null) => void;
      onEnd?: () => void;
      onFallback?: () => void;
    } = {},
  ): Promise<boolean> {
    this.stop();
    if (typeof window === "undefined" || typeof Audio === "undefined" || typeof URL === "undefined") {
      callbacks.onFallback?.();
      return false;
    }
    const epoch = this.playEpoch;
    const controller = new AbortController();
    this.controller = controller;
    let startedPlayback = false;

    try {
      const { blob, voiceId } = await fetcher(controller.signal);
      if (epoch !== this.playEpoch || controller.signal.aborted) {
        return false;
      }
      if (!blob || blob.size < 64) {
        this.stop();
        callbacks.onFallback?.();
        return false;
      }
      callbacks.stopMicBeforeSpeak?.();
      if (typeof window.speechSynthesis !== "undefined") {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore
        }
      }
      const url = URL.createObjectURL(blob);
      this.objectUrl = url;
      const audio = new Audio(url);
      this.audioEl = audio;

      await new Promise<void>((resolve, reject) => {
        audio.onended = () => resolve();
        audio.onerror = () => reject(new Error("audio_playback_error"));
        const p = audio.play();
        if (p && typeof p.then === "function") {
          p.then(() => {
            if (epoch === this.playEpoch) {
              startedPlayback = true;
              callbacks.onStart?.(voiceId);
            }
          }).catch(reject);
        } else {
          startedPlayback = true;
          callbacks.onStart?.(voiceId);
        }
      });

      if (epoch === this.playEpoch) {
        this.stop();
        callbacks.onEnd?.();
      }
      return true;
    } catch {
      const aborted = controller.signal.aborted || epoch !== this.playEpoch;
      this.stop();
      if (aborted) {
        return false;
      }
      // Do NOT replay entire clip from browser TTS if partial audio already started playing cleanly
      if (!startedPlayback) {
        callbacks.onFallback?.();
      } else {
        callbacks.onEnd?.();
      }
      return false;
    }
  }
}

/**
 * Resample mono Float32 PCM audio from sourceRate to 16 kHz via linear interpolation
 * and cap sample count cleanly so Pulse STT uploads stay compact and under 2 MB.
 */
export function resampleFloat32To16k(
  samples: Float32Array,
  sourceRate: number,
  targetRate = PULSE_TARGET_SAMPLE_RATE,
): Float32Array {
  if (!samples.length || sourceRate <= 0) {
    return new Float32Array(0);
  }
  if (sourceRate === targetRate) {
    return samples;
  }
  const ratio = sourceRate / targetRate;
  const outLength = Math.max(1, Math.floor(samples.length / ratio));
  const out = new Float32Array(outLength);
  for (let i = 0; i < outLength; i += 1) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = samples[idx] ?? 0;
    const s1 = samples[Math.min(samples.length - 1, idx + 1)] ?? s0;
    out[i] = s0 + (s1 - s0) * frac;
  }
  return out;
}

export function mergeFloat32Chunks(chunks: Float32Array[], maxSamples: number): Float32Array {
  let total = 0;
  for (const c of chunks) {
    total += c.length;
  }
  const capped = Math.min(total, maxSamples);
  const out = new Float32Array(capped);
  let offset = 0;
  for (const c of chunks) {
    if (offset >= capped) break;
    const copyLen = Math.min(c.length, capped - offset);
    out.set(c.subarray(0, copyLen), offset);
    offset += copyLen;
  }
  return out;
}

export function canUsePulseSttFallback(params: {
  consentGranted: boolean;
  hasSession: boolean;
  smallestSttAvailable: boolean;
  supportedLanguages?: string[];
  locale: SpeechLocale;
}): boolean {
  if (!params.consentGranted || !params.hasSession || !params.smallestSttAvailable) {
    return false;
  }
  const supported = params.supportedLanguages?.length
    ? params.supportedLanguages
    : ["en-IN", "hi-IN", "kn-IN"];
  return supported.includes(params.locale);
}

/**
 * Ephemeral, bounded WebAudio PCM-16 WAV recorder for Smallest.ai Pulse STT fallback.
 * Never persists raw audio to disk/storage and immediately releases all tracks on stop/abort.
 */
export class PulsePcmAudioRecorder {
  private stream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private processor: ScriptProcessorNode | null = null;
  private muteGain: GainNode | null = null;
  private chunks: Float32Array[] = [];
  private sampleRate = 48000;
  private collectedSourceSamples = 0;
  private maxTimerId: number | null = null;
  private active = false;
  private lastLevelEmitAt = 0;
  private speechDetected = false;
  private lastSpeechAt = 0;

  async start(options: {
    autoStopOnSilence?: boolean;
    silenceGraceMs?: number;
    maxDurationMs?: number;
    onLevel?: (level: number) => void;
    onSpeechDetected?: () => void;
    onAutoFinish?: (wavBlob: Blob | null) => void;
    onError?: (code: string) => void;
  } = {}): Promise<boolean> {
    this.abort();
    if (
      typeof window === "undefined" ||
      !navigator?.mediaDevices?.getUserMedia ||
      !(window.AudioContext || (window as unknown as BrowserSpeechEnv).webkitAudioContext)
    ) {
      options.onError?.("mic-unavailable");
      return false;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });
      const Ctor =
        window.AudioContext || (window as unknown as BrowserSpeechEnv).webkitAudioContext!;
      const ctx = new Ctor();
      if (ctx.state === "suspended") {
        await ctx.resume();
      }
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      const muteGain = ctx.createGain();
      muteGain.gain.value = 0;

      this.stream = stream;
      this.audioCtx = ctx;
      this.processor = processor;
      this.muteGain = muteGain;
      this.sampleRate = ctx.sampleRate || 48000;
      this.chunks = [];
      this.collectedSourceSamples = 0;
      this.active = true;
      this.speechDetected = false;
      this.lastSpeechAt = performance.now();

      const maxDurationMs = Math.min(PULSE_MAX_RECORD_MS, options.maxDurationMs ?? PULSE_MAX_RECORD_MS);
      const maxSourceSamples = Math.floor((this.sampleRate * maxDurationMs) / 1000);
      const silenceWaitMs = options.silenceGraceMs ?? PULSE_SMART_SILENCE_MS;

      processor.onaudioprocess = (ev) => {
        if (!this.active) return;
        const input = ev.inputBuffer.getChannelData(0);
        if (!input || input.length === 0) return;

        let sumSq = 0;
        for (let i = 0; i < input.length; i += 1) {
          sumSq += input[i] * input[i];
        }
        const rms = Math.sqrt(sumSq / input.length);
        const now = performance.now();
        if (now - this.lastLevelEmitAt >= 65) {
          this.lastLevelEmitAt = now;
          options.onLevel?.(Number(Math.min(1, Math.max(0, rms * 4.5)).toFixed(2)));
        }

        if (rms >= PULSE_SPEECH_RMS_THRESHOLD) {
          if (!this.speechDetected) {
            this.speechDetected = true;
            options.onSpeechDetected?.();
          }
          this.lastSpeechAt = now;
        } else if (
          options.autoStopOnSilence &&
          this.speechDetected &&
          rms < PULSE_SILENCE_RMS_THRESHOLD &&
          now - this.lastSpeechAt >= silenceWaitMs
        ) {
          const blob = this.stopAndBuildWav();
          options.onAutoFinish?.(blob);
          return;
        }

        const remaining = maxSourceSamples - this.collectedSourceSamples;
        if (remaining > 0) {
          const slice = input.subarray(0, Math.min(input.length, remaining));
          this.chunks.push(new Float32Array(slice));
          this.collectedSourceSamples += slice.length;
        }
        if (this.collectedSourceSamples >= maxSourceSamples) {
          const blob = this.stopAndBuildWav();
          options.onAutoFinish?.(blob);
        }
      };

      source.connect(processor);
      processor.connect(muteGain);
      muteGain.connect(ctx.destination);

      this.maxTimerId = window.setTimeout(() => {
        if (this.active) {
          const blob = this.stopAndBuildWav();
          options.onAutoFinish?.(blob);
        }
      }, maxDurationMs + 150);

      return true;
    } catch (err) {
      const msg = err instanceof Error ? err.name : "";
      this.abort();
      options.onError?.(msg === "NotAllowedError" ? "not-allowed" : "audio-capture");
      return false;
    }
  }

  stopAndBuildWav(): Blob | null {
    if (!this.active && this.chunks.length === 0) {
      this.cleanupHardware();
      return null;
    }
    this.active = false;
    const capturedChunks = this.chunks;
    const sourceRate = this.sampleRate;
    const totalSamples = this.collectedSourceSamples;
    this.chunks = [];
    this.collectedSourceSamples = 0;
    this.cleanupHardware();

    const durationMs = (totalSamples / Math.max(1, sourceRate)) * 1000;
    if (durationMs < PULSE_MIN_RECORD_MS || capturedChunks.length === 0) {
      return null;
    }
    const max16k = Math.floor((PULSE_TARGET_SAMPLE_RATE * PULSE_MAX_RECORD_MS) / 1000);
    const merged = mergeFloat32Chunks(capturedChunks, totalSamples);
    const resampled = resampleFloat32To16k(merged, sourceRate, PULSE_TARGET_SAMPLE_RATE);
    const bounded = resampled.length > max16k ? resampled.subarray(0, max16k) : resampled;
    const wavBytes = encodePcm16WavBytes(bounded, PULSE_TARGET_SAMPLE_RATE);
    return new Blob([wavBytes.buffer as ArrayBuffer], { type: "audio/wav" });
  }

  abort(): void {
    this.active = false;
    this.chunks = [];
    this.collectedSourceSamples = 0;
    this.cleanupHardware();
  }

  private cleanupHardware(): void {
    if (this.maxTimerId !== null && typeof window !== "undefined") {
      window.clearTimeout(this.maxTimerId);
      this.maxTimerId = null;
    }
    if (this.processor) {
      try {
        this.processor.onaudioprocess = null;
        this.processor.disconnect();
      } catch {
        // Ignore cleanup errors
      }
      this.processor = null;
    }
    if (this.muteGain) {
      try {
        this.muteGain.disconnect();
      } catch {
        // Ignore cleanup errors
      }
      this.muteGain = null;
    }
    if (this.stream) {
      try {
        this.stream.getTracks().forEach((track) => track.stop());
      } catch {
        // Ignore cleanup errors
      }
      this.stream = null;
    }
    if (this.audioCtx) {
      try {
        void this.audioCtx.close();
      } catch {
        // Ignore close errors
      }
      this.audioCtx = null;
    }
  }
}

/**
 * Encode Float32 mono PCM microphone samples into a standard 16-bit PCM RIFF/WAV byte buffer
 * suitable for Smallest.ai Pulse STT uploads without storing files locally.
 */
export function encodePcm16WavBytes(samples: Float32Array, sampleRate = 16000): Uint8Array {
  const byteLength = 44 + samples.length * 2;
  const buf = new ArrayBuffer(byteLength);
  const view = new DataView(buf);
  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i += 1) {
      view.setUint8(offset + i, s.charCodeAt(i));
    }
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return new Uint8Array(buf);
}

export type VerifiedActionKind =
  | "reschedule_appointment"
  | "cancel_appointment"
  | "confirm_callback"
  | "cancel_callback"
  | "returning_patient_verified"
  | "context_switch"
  | "followup_rebooking";

export interface VerifiedAnnouncementRequest {
  /** Unique idempotency/event key (e.g. "reschedule:<operation_id>") preventing duplicate speech & transcript entries. */
  key: string;
  /** Visible transcript message shown in the conversation log. */
  transcriptText: string;
  /** Safe spoken summary (defaults to transcriptText when omitted, always sanitized before TTS/Replay). */
  spokenText?: string;
  /** Must be true — unverified, pending, or failed outcomes are never announced as verified. */
  verified: boolean;
  /** Restored/historical recovery messages must never be spoken automatically. */
  historical?: boolean;
  /** Session generation captured before the async action started. */
  sessionGeneration: number;
  /** Optional active patient context ID captured before the async action started. */
  contextId?: string | null;
}

export type VerifiedAnnouncementDecision =
  | { accepted: true; key: string; transcriptText: string; spokenText: string }
  | {
      accepted: false;
      reason:
        | "unverified"
        | "historical"
        | "empty_text"
        | "stale_session"
        | "stale_context"
        | "duplicate";
    };

/**
 * Guards verified receptionist announcements so each verified backend action is appended
 * and spoken at most once per session generation, rejecting stale, historical, or unverified replies.
 */
export class VerifiedAnnouncementGuard {
  private currentSessionGen = 0;
  private currentContextId: string | null = null;
  private announcedKeys = new Set<string>();

  syncSession(sessionGeneration: number, contextId?: string | null): void {
    if (sessionGeneration !== this.currentSessionGen) {
      this.currentSessionGen = sessionGeneration;
      this.announcedKeys.clear();
    }
    if (contextId !== undefined) {
      this.currentContextId = contextId ?? null;
    }
  }

  reset(nextSessionGeneration: number): void {
    this.currentSessionGen = nextSessionGeneration;
    this.currentContextId = null;
    this.announcedKeys.clear();
  }

  tryAccept(req: VerifiedAnnouncementRequest): VerifiedAnnouncementDecision {
    if (!req.verified) {
      return { accepted: false, reason: "unverified" };
    }
    if (req.historical) {
      return { accepted: false, reason: "historical" };
    }
    if (req.sessionGeneration !== this.currentSessionGen) {
      return { accepted: false, reason: "stale_session" };
    }
    if (
      req.contextId !== undefined &&
      this.currentContextId !== null &&
      req.contextId !== this.currentContextId
    ) {
      return { accepted: false, reason: "stale_context" };
    }
    const cleanTranscript = (req.transcriptText || "").trim();
    const rawSpoken = (req.spokenText ?? cleanTranscript).trim();
    const sanitizedSpoken = sanitizeTextForSpeech(rawSpoken);
    if (!cleanTranscript || !sanitizedSpoken) {
      return { accepted: false, reason: "empty_text" };
    }
    const normKey = req.key.trim();
    if (!normKey || this.announcedKeys.has(normKey)) {
      return { accepted: false, reason: "duplicate" };
    }
    this.announcedKeys.add(normKey);
    return {
      accepted: true,
      key: normKey,
      transcriptText: cleanTranscript,
      spokenText: sanitizedSpoken,
    };
  }
}

/**
 * Construct explicit, privacy-safe spoken confirmation summaries for verified backend actions
 * rather than blindly speaking arbitrary identifiers, access codes, or PII.
 */
export function buildSafeVerifiedAnnouncementText(params: {
  kind: VerifiedActionKind;
  locale?: SpeechLocale;
  providerName?: string | null;
  slotLabel?: string | null;
  clinicName?: string | null;
  fallbackMessage?: string | null;
}): string {
  const locale = params.locale ?? "en-IN";
  const provider = params.providerName?.trim();
  const slot = params.slotLabel?.trim();
  const clinic = params.clinicName?.trim();

  switch (params.kind) {
    case "reschedule_appointment": {
      if (locale === "hi-IN") {
        const parts = ["आपका अपॉइंटमेंट सफलतापूर्वक पुनर्निर्धारित और सत्यापित हो गया है"];
        if (provider) parts.push(`${provider} के साथ`);
        if (slot) parts.push(`${slot} के लिए`);
        return sanitizeTextForSpeech(`${parts.join(" ")}।`);
      }
      if (locale === "kn-IN") {
        const parts = ["ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಯಶಸ್ವಿಯಾಗಿ ಮರುನಿಗದಿ ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ"];
        if (provider) parts.push(`${provider} ಅವರೊಂದಿಗೆ`);
        if (slot) parts.push(`${slot} ಸಮಯಕ್ಕೆ`);
        return sanitizeTextForSpeech(`${parts.join(" ")}.`);
      }
      const parts = ["Your appointment has been rescheduled and verified"];
      if (provider) parts.push(`with ${provider}`);
      if (slot) parts.push(`for ${slot}`);
      return sanitizeTextForSpeech(`${parts.join(" ")}.`);
    }
    case "cancel_appointment": {
      if (locale === "hi-IN") {
        return sanitizeTextForSpeech(
          provider
            ? `${provider} के साथ आपका अपॉइंटमेंट रद्द और सत्यापित कर दिया गया है। पिछला स्लॉट खाली कर दिया गया है।`
            : "आपका अपॉइंटमेंट रद्द और सत्यापित कर दिया गया है। पिछला स्लॉट खाली कर दिया गया है।",
        );
      }
      if (locale === "kn-IN") {
        return sanitizeTextForSpeech(
          provider
            ? `${provider} ಅವರೊಂದಿಗಿನ ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದು ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ. ಹಿಂದಿನ ಸ್ಲಾಟ್ ಬಿಡುಗಡೆ ಮಾಡಲಾಗಿದೆ.`
            : "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದು ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ. ಹಿಂದಿನ ಸ್ಲಾಟ್ ಬಿಡುಗಡೆ ಮಾಡಲಾಗಿದೆ.",
        );
      }
      const parts = ["Your appointment has been cancelled and verified"];
      if (provider) parts.push(`with ${provider}`);
      return sanitizeTextForSpeech(`${parts.join(" ")}. Your previous time slot has been released.`);
    }
    case "confirm_callback": {
      if (locale === "hi-IN") {
        return sanitizeTextForSpeech(
          clinic
            ? `${clinic} के लिए आपका कॉलबैक अनुरोध पुष्टि और दर्ज कर लिया गया है।`
            : "आपका कॉलबैक अनुरोध पुष्टि और अस्पताल स्टाफ के लिए दर्ज कर लिया गया है।",
        );
      }
      if (locale === "kn-IN") {
        return sanitizeTextForSpeech(
          clinic
            ? `${clinic} ಗಾಗಿ ನಿಮ್ಮ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ದೃಢೀಕರಿಸಲಾಗಿದೆ ಮತ್ತು ದಾಖಲಿಸಲಾಗಿದೆ.`
            : "ನಿಮ್ಮ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ದೃಢೀಕರಿಸಲಾಗಿದೆ ಮತ್ತು ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಗೆ ಕಳುಹಿಸಲಾಗಿದೆ.",
        );
      }
      const parts = ["Your callback request has been confirmed and queued for hospital staff"];
      if (clinic) parts.push(`at ${clinic}`);
      return sanitizeTextForSpeech(`${parts.join(" ")}.`);
    }
    case "cancel_callback":
      if (locale === "hi-IN") return "आपका कॉलबैक अनुरोध रद्द कर दिया गया है।";
      if (locale === "kn-IN") return "ನಿಮ್ಮ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ.";
      return "Your callback request has been cancelled.";
    case "returning_patient_verified":
    case "context_switch":
    case "followup_rebooking":
      return sanitizeTextForSpeech(params.fallbackMessage || "");
  }
}

/**
 * Centralized dispatcher connecting VerifiedAnnouncementGuard to transcript append,
 * speech playback, and safe hands-free microphone resumption.
 */
export function dispatchVerifiedAssistantAnnouncement(params: {
  guard: VerifiedAnnouncementGuard;
  request: VerifiedAnnouncementRequest;
  appendTranscript: (text: string) => void;
  speak: (text: string, options?: { onFinished?: () => void }) => void;
  onAfterSpeak?: () => void;
}): VerifiedAnnouncementDecision {
  const decision = params.guard.tryAccept(params.request);
  if (!decision.accepted) {
    return decision;
  }
  params.appendTranscript(decision.transcriptText);
  params.speak(decision.spokenText, {
    onFinished: params.onAfterSpeak,
  });
  return decision;
}
