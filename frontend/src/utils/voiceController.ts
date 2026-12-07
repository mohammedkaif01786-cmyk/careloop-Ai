/**
 * Browser Web Speech API (SpeechRecognition + speechSynthesis) helpers for CareLoop AI.
 *
 * Privacy Notice:
 * - Browser SpeechRecognition implementations (such as Chromium's Web Speech API) may send
 *   audio to external browser or OS speech-recognition services. Speech processing is NOT
 *   claimed to be completely local or private.
 * - CareLoop AI never persists raw audio streams and only sends patient-approved, editable
 *   text transcripts to /api/v1/conversation/turn.
 * - Recognized speech never triggers patient registration or appointment confirmation directly;
 *   all state-changing writes require explicit click confirmation with a single-use token.
 */

export type SpeechLocale = "en-IN" | "en-US";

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

export interface SpeechRecognitionInstanceLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives?: number;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: SpeechRecognitionErrorEventLike) => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

export type SpeechRecognitionCtor = new () => SpeechRecognitionInstanceLike;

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
  speechSynthesis?: SpeechSynthesisLike;
  SpeechSynthesisUtterance?: new (text?: string) => SpeechSynthesisUtteranceLike;
}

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
    default:
      return {
        permissionDenied: false,
        message: `Voice recognition stopped (${errorCode || "error"}). You can continue typing below.`,
      };
  }
}

export function pickPreferredEnglishVoice(
  voices: SpeechSynthesisVoiceLike[],
  locale: SpeechLocale,
): SpeechSynthesisVoiceLike | null {
  if (!voices || voices.length === 0) return null;
  const lowerLocale = locale.toLowerCase();

  const scoreVoice = (v: SpeechSynthesisVoiceLike): number => {
    const lang = (v.lang || "").toLowerCase();
    const name = (v.name || "").toLowerCase();
    let score = 0;
    if (lang === lowerLocale) score += 100;
    else if (lang.startsWith("en-in")) score += 70;
    else if (lang.startsWith("en-us") || lang.startsWith("en-gb")) score += 50;
    else if (lang.startsWith("en")) score += 30;
    else return -1;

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

/**
 * Strip technical identifiers (UUIDs, MRNs) and sensitive demographic details before TTS playback
 * while keeping emergency 112 guidance clear and intact.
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
  // Redact email addresses & phone numbers & ISO dates from spoken audio
  cleaned = cleaned.replace(/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, "your email");
  cleaned = cleaned.replace(/\+?\d[\d\s\-]{8,16}\d/g, "your phone number");
  cleaned = cleaned.replace(/\b\d{4}-\d{2}-\d{2}\b/g, "your date of birth");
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
    stopMicBeforeSpeak?: () => void;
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

  // Prevent acoustic feedback: stop mic capture and cancel previous utterance first.
  options.stopMicBeforeSpeak?.();
  env.speechSynthesis.cancel();

  const utterance = new env.SpeechSynthesisUtterance(spokenText);
  utterance.lang = locale;
  utterance.rate = 1.0;
  utterance.pitch = 1.0;

  const preferredVoice = pickPreferredEnglishVoice(env.speechSynthesis.getVoices(), locale);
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
