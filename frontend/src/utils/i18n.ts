import type { SpeechLocale } from "./voiceController.ts";

export interface LanguageMetadata {
  code: SpeechLocale;
  label: string;
  nativeLabel: string;
  dir: "ltr";
  tier: "primary";
}

/** Supported product languages: English (India), Hindi, and Kannada only. */
export const SUPPORTED_LANGUAGES: readonly LanguageMetadata[] = [
  { code: "en-IN", label: "English (India)", nativeLabel: "English", dir: "ltr", tier: "primary" },
  { code: "hi-IN", label: "Hindi (India)", nativeLabel: "हिन्दी", dir: "ltr", tier: "primary" },
  { code: "kn-IN", label: "Kannada (India)", nativeLabel: "ಕನ್ನಡ", dir: "ltr", tier: "primary" },
];

export function getLanguageMetadata(locale: SpeechLocale): LanguageMetadata {
  return SUPPORTED_LANGUAGES.find((l) => l.code === locale) ?? SUPPORTED_LANGUAGES[0];
}

export function getMissingNativeVoiceNotice(locale: SpeechLocale): string {
  switch (locale) {
    case "hi-IN":
      return "No native Hindi (hi-IN) TTS voice is installed in this browser. Showing localized Hindi text below instead of speaking in an unrelated English voice.";
    case "kn-IN":
      return "No native Kannada (kn-IN) TTS voice is installed in this browser. Showing localized Kannada text below instead of speaking in an unrelated English voice.";
    default:
      return "Speech synthesis voice unavailable in this browser; displaying text response below.";
  }
}

export function getLanguageSwitchNotice(locale: SpeechLocale): string {
  const meta = getLanguageMetadata(locale);
  return `Language switched to ${meta.label}. Conversation state and verified records are preserved.`;
}
