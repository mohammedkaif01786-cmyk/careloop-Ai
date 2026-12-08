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

export type PatientRecoveryUiStage =
  | "verified"
  | "human_assistance"
  | "recovering"
  | "recovery_scheduled"
  | "verification_pending"
  | "processing"
  | "unresolved";

export function getRecoveryStatusCopy(
  stage: PatientRecoveryUiStage,
  locale: SpeechLocale = "en-IN",
): { title: string; label: string } {
  const table: Record<SpeechLocale, Record<PatientRecoveryUiStage, { title: string; label: string }>> = {
    "en-IN": {
      verified: { title: "Verified Appointment Receipt", label: "Verified Outcome (status=verified)" },
      human_assistance: { title: "Human Assistance Required", label: "Human Assistance Required (escalated)" },
      recovering: { title: "Recovering", label: "Recovering (checking database evidence)" },
      recovery_scheduled: { title: "Recovery Scheduled", label: "Recovery Scheduled (do not rebook)" },
      verification_pending: { title: "Verification Pending", label: "Verification Pending (post-commit check queued)" },
      processing: { title: "Processing", label: "Processing (durably accepted)" },
      unresolved: { title: "Unresolved Booking Operation", label: "Unresolved (not verified)" },
    },
    "hi-IN": {
      verified: { title: "सत्यापित अपॉइंटमेंट रसीद", label: "सत्यापित परिणाम (status=verified)" },
      human_assistance: { title: "मानव सहायता आवश्यक", label: "स्टाफ समीक्षा के लिए भेजा गया (escalated)" },
      recovering: { title: "पुनः प्रयास जारी है", label: "डेटाबेस सत्यापन प्रगति में है" },
      recovery_scheduled: { title: "रिकवरी शेड्यूल की गई", label: "रिकवरी निर्धारित (दोबारा बुक न करें)" },
      verification_pending: { title: "सत्यापन लंबित", label: "पोस्ट-कमिट सत्यापन लंबित" },
      processing: { title: "प्रक्रिया जारी है", label: "स्वीकृत अनुरोध संसाधित हो रहा है" },
      unresolved: { title: "अनसुलझा बुकिंग अनुरोध", label: "अनसुलझा (सत्यापित नहीं)" },
    },
    "kn-IN": {
      verified: { title: "ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರಶೀದಿ", label: "ಪರಿಶೀಲಿಸಿದ ಫಲಿತಾಂಶ (status=verified)" },
      human_assistance: { title: "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಅಗತ್ಯವಿದೆ", label: "ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲನೆಗೆ ಕಳುಹಿಸಲಾಗಿದೆ (escalated)" },
      recovering: { title: "ಮರುಪರಿಶೀಲನೆ ನಡೆಯುತ್ತಿದೆ", label: "ಡೇಟಾಬೇಸ್ ಪರಿಶೀಲನೆ ಪ್ರಗತಿಯಲ್ಲಿದೆ" },
      recovery_scheduled: { title: "ರಿಕವರಿ ನಿಗದಿಯಾಗಿದೆ", label: "ರಿಕವರಿ ನಿಗದಿಯಾಗಿದೆ (ಮತ್ತೆ ಬುಕ್ ಮಾಡಬೇಡಿ)" },
      verification_pending: { title: "ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ", label: "ಪೋಸ್ಟ್-ಕಮಿಟ್ ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ" },
      processing: { title: "ಪ್ರಕ್ರಿಯೆ ನಡೆಯುತ್ತಿದೆ", label: "ವಿನಂತಿ ಪ್ರಕ್ರಿಯೆಯಲ್ಲಿದೆ" },
      unresolved: { title: "ಪರಿಹರಿಸಲಾಗದ ಬುಕಿಂಗ್ ವಿನಂತಿ", label: "ಪರಿಹರಿಸಲಾಗಿಲ್ಲ (ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ)" },
    },
  };
  return table[locale]?.[stage] ?? table["en-IN"][stage];
}

export type PatientHandoffUiStatus = "open" | "acknowledged" | "in_progress" | "resolved" | "failed";

export function getHandoffStatusCopy(
  statusVal: string | null | undefined,
  persisted: boolean,
  locale: SpeechLocale = "en-IN",
): { label: string; summary: string } {
  const key: PatientHandoffUiStatus = !persisted
    ? "failed"
    : statusVal === "resolved" || statusVal === "in_progress" || statusVal === "acknowledged"
    ? statusVal
    : "open";
  const table: Record<SpeechLocale, Record<PatientHandoffUiStatus, { label: string; summary: string }>> = {
    "en-IN": {
      open: {
        label: "Ticket Created — Awaiting Staff Acknowledgement",
        summary: "Your request is saved in the human assistance queue. Staff acknowledgement is pending.",
      },
      acknowledged: {
        label: "Staff Acknowledged",
        summary: "An authorized staff member has acknowledged and claimed your request.",
      },
      in_progress: {
        label: "Staff Handling In Progress",
        summary: "An authorized staff member is actively handling your request.",
      },
      resolved: {
        label: "Handoff Resolved",
        summary: "Human assistance follow-up for this request has been marked resolved.",
      },
      failed: {
        label: "Ticket Persistence Failed — Call 112 For Emergencies",
        summary: "Could not save handoff ticket. Do not assume staff were notified.",
      },
    },
    "hi-IN": {
      open: {
        label: "टिकट बनाया गया — स्टाफ स्वीकृति लंबित",
        summary: "आपका अनुरोध सहायता कतार में सहेजा गया है। स्टाफ द्वारा स्वीकृति लंबित है।",
      },
      acknowledged: {
        label: "स्टाफ द्वारा स्वीकार किया गया",
        summary: "एक अधिकृत स्टाफ सदस्य ने आपका अनुरोध स्वीकार कर लिया है।",
      },
      in_progress: {
        label: "स्टाफ सहायता जारी है",
        summary: "एक अधिकृत स्टाफ सदस्य सक्रिय रूप से आपके अनुरोध पर कार्य कर रहा है।",
      },
      resolved: {
        label: "हैंडऑफ़ पूर्ण",
        summary: "इस अनुरोध के लिए मानव सहायता प्रक्रिया पूरी कर ली गई है।",
      },
      failed: {
        label: "टिकट सहेजा नहीं जा सका — आपातकाल में 112 पर कॉल करें",
        summary: "हैंडऑफ़ सहेजा नहीं जा सका। कृपया सीधे संपर्क करें।",
      },
    },
    "kn-IN": {
      open: {
        label: "ಟಿಕೆಟ್ ರಚಿಸಲಾಗಿದೆ — ಸಿಬ್ಬಂದಿ ಅನುಮೋದನೆ ಬಾಕಿ ಇದೆ",
        summary: "ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಸಹಾಯ ಸಾಲಿನಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ. ಸಿಬ್ಬಂದಿ ಅನುಮೋದನೆ ಬಾಕಿ ಇದೆ.",
      },
      acknowledged: {
        label: "ಸಿಬ್ಬಂದಿ ಸ್ವೀಕರಿಸಿದ್ದಾರೆ",
        summary: "ಅಧಿಕೃತ ಸಿಬ್ಬಂದಿಯೊಬ್ಬರು ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಸ್ವೀಕರಿಸಿದ್ದಾರೆ.",
      },
      in_progress: {
        label: "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಪ್ರಗತಿಯಲ್ಲಿದೆ",
        summary: "ಅಧಿಕೃತ ಸಿಬ್ಬಂದಿ ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಸಕ್ರಿಯವಾಗಿ ನಿರ್ವಹಿಸುತ್ತಿದ್ದಾರೆ.",
      },
      resolved: {
        label: "ಹ್ಯಾಂಡ್‌ಆಫ್ ಪರಿಹರಿಸಲಾಗಿದೆ",
        summary: "ಈ ವಿನಂತಿಗೆ ಮಾನವ ಸಹಾಯ ಪ್ರಕ್ರಿಯೆ ಪೂರ್ಣಗೊಂಡಿದೆ.",
      },
      failed: {
        label: "ಟಿಕೆಟ್ ಉಳಿಸಲು ವಿಫಲವಾಗಿದೆ — ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ",
        summary: "ಹ್ಯಾಂಡ್‌ಆಫ್ ಉಳಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ನೇರವಾಗಿ ಸಂಪರ್ಕಿಸಿ.",
      },
    },
  };
  return table[locale]?.[key] ?? table["en-IN"][key];
}
