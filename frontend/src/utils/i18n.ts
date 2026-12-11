import type { WorkflowStage } from "../types/api.ts";
import type { SpeechLocale, VoiceMachineState } from "./voiceController.ts";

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

export type CanonicalDepartment = "Primary Care" | "Cardiology" | "Pediatrics" | "Urgent Care";

export function getLanguageMetadata(locale: SpeechLocale): LanguageMetadata {
  return SUPPORTED_LANGUAGES.find((l) => l.code === locale) ?? SUPPORTED_LANGUAGES[0];
}

export function getMissingNativeVoiceNotice(locale: SpeechLocale): string {
  switch (locale) {
    case "hi-IN":
      return "इस ब्राउज़र में हिन्दी (hi-IN) आवाज़ उपलब्ध नहीं है। अंग्रेजी आवाज़ के बजाय नीचे हिन्दी पाठ दिखाया जा रहा है।";
    case "kn-IN":
      return "ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಕನ್ನಡ (kn-IN) ಧ್ವನಿ ಲಭ್ಯವಿಲ್ಲ. ಇಂಗ್ಲಿಷ್ ಧ್ವನಿಯ ಬದಲು ಕೆಳಗೆ ಕನ್ನಡ ಪಠ್ಯವನ್ನು ತೋರಿಸಲಾಗುತ್ತಿದೆ.";
    default:
      return "Speech synthesis voice unavailable in this browser; displaying text response below.";
  }
}

export function getLanguageSwitchNotice(locale: SpeechLocale): string {
  switch (locale) {
    case "hi-IN":
      return "भाषा हिन्दी में बदल दी गई है। आपकी बातचीत और दर्ज विवरण सुरक्षित हैं।";
    case "kn-IN":
      return "ಭಾಷೆಯನ್ನು ಕನ್ನಡಕ್ಕೆ ಬದಲಾಯಿಸಲಾಗಿದೆ. ನಿಮ್ಮ ಸಂಭಾಷಣೆ ಮತ್ತು ದಾಖಲಾದ ವಿವರಗಳು ಸುರಕ್ಷಿತವಾಗಿವೆ.";
    default:
      return "Language switched to English (India). Conversation state and verified records are preserved.";
  }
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
      verified: { title: "सत्यापित अपॉइंटमेंट रसीद", label: "सत्यापित परिणाम (पुष्ट)" },
      human_assistance: { title: "मानव सहायता आवश्यक", label: "स्टाफ समीक्षा के लिए भेजा गया" },
      recovering: { title: "सत्यापन जारी है", label: "डेटाबेस सत्यापन प्रगति में है" },
      recovery_scheduled: { title: "रिकवरी निर्धारित", label: "पृष्ठभूमि में जांच जारी है (दोबारा बुक न करें)" },
      verification_pending: { title: "सत्यापन लंबित", label: "अंतिम सत्यापन प्रतीक्षित है" },
      processing: { title: "प्रक्रिया जारी है", label: "अनुरोध संसाधित हो रहा है" },
      unresolved: { title: "अनसुलझा बुकिंग अनुरोध", label: "अभी सत्यापित नहीं" },
    },
    "kn-IN": {
      verified: { title: "ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರಶೀದಿ", label: "ಪರಿಶೀಲಿಸಿದ ಫಲಿತಾಂಶ (ದೃಢೀಕೃತ)" },
      human_assistance: { title: "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಅಗತ್ಯವಿದೆ", label: "ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲನೆಗೆ ಕಳುಹಿಸಲಾಗಿದೆ" },
      recovering: { title: "ಮರುಪರಿಶೀಲನೆ ನಡೆಯುತ್ತಿದೆ", label: "ಡೇಟಾಬೇಸ್ ಪರಿಶೀಲನೆ ಪ್ರಗತಿಯಲ್ಲಿದೆ" },
      recovery_scheduled: { title: "ರಿಕವರಿ ನಿಗದಿಯಾಗಿದೆ", label: "ಹಿನ್ನೆಲೆಯಲ್ಲಿ ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ (ಮತ್ತೆ ಬುಕ್ ಮಾಡಬೇಡಿ)" },
      verification_pending: { title: "ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ", label: "ಅಂತಿಮ ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ" },
      processing: { title: "ಪ್ರಕ್ರಿಯೆ ನಡೆಯುತ್ತಿದೆ", label: "ವಿನಂತಿ ಪ್ರಕ್ರಿಯೆಯಲ್ಲಿದೆ" },
      unresolved: { title: "ಪರಿಹರಿಸಲಾಗದ ಬುಕಿಂಗ್ ವಿನಂತಿ", label: "ಇನ್ನೂ ಪರಿಶೀಲಿಸಲಾಗಿಲ್ಲ" },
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
        label: "अनुरोध दर्ज — स्टाफ स्वीकृति लंबित",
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
        label: "सहायता अनुरोध पूर्ण",
        summary: "इस अनुरोध के लिए मानवीय सहायता प्रक्रिया पूरी कर ली गई है।",
      },
      failed: {
        label: "अनुरोध सहेजा नहीं जा सका — आपातकाल में 112 पर कॉल करें",
        summary: "अनुरोध सहेजा नहीं जा सका। कृपया सीधे संपर्क करें।",
      },
    },
    "kn-IN": {
      open: {
        label: "ವಿನಂತಿ ದಾಖಲಾಗಿದೆ — ಸಿಬ್ಬಂದಿ ಅನುಮೋದನೆ ಬಾಕಿ ಇದೆ",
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
        label: "ಸಹಾಯ ಪ್ರಕ್ರಿಯೆ ಪೂರ್ಣಗೊಂಡಿದೆ",
        summary: "ಈ ವಿನಂತಿಗೆ ಮಾನವ ಸಹಾಯ ಪ್ರಕ್ರಿಯೆ ಪೂರ್ಣಗೊಂಡಿದೆ.",
      },
      failed: {
        label: "ವಿನಂತಿ ಉಳಿಸಲು ವಿಫಲವಾಗಿದೆ — ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ",
        summary: "ವಿನಂತಿಯನ್ನು ಉಳಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ನೇರವಾಗಿ ಸಂಪರ್ಕಿಸಿ.",
      },
    },
  };
  return table[locale]?.[key] ?? table["en-IN"][key];
}

export function localizeDepartmentName(
  canonical: string | null | undefined,
  locale: SpeechLocale = "en-IN",
): string {
  if (!canonical) return "—";
  const map: Record<SpeechLocale, Record<string, string>> = {
    "en-IN": {
      "Primary Care": "Primary Care",
      Cardiology: "Cardiology",
      Pediatrics: "Pediatrics",
      "Urgent Care": "Urgent Care",
      "Outpatient Clinic": "Outpatient Clinic",
    },
    "hi-IN": {
      "Primary Care": "प्राथमिक चिकित्सा",
      Cardiology: "हृदय रोग विभाग",
      Pediatrics: "बाल रोग विभाग",
      "Urgent Care": "तुरंत देखभाल",
      "Outpatient Clinic": "बाह्य रोगी क्लिनिक",
    },
    "kn-IN": {
      "Primary Care": "ಪ್ರಾಥಮಿಕ ಆರೈಕೆ",
      Cardiology: "ಹೃದಯ ರೋಗ ವಿಭಾಗ",
      Pediatrics: "ಮಕ್ಕಳ ವಿಭಾಗ",
      "Urgent Care": "ತುರ್ತು ಚಿಕಿತ್ಸೆ",
      "Outpatient Clinic": "ಹೊರರೋಗಿ ಚಿಕಿತ್ಸಾಲಯ",
    },
  };
  return map[locale]?.[canonical] ?? canonical;
}

export function localizeHandoffQueueName(
  queue: string | null | undefined,
  locale: SpeechLocale = "en-IN",
): string {
  const key = (queue ?? "Reception").toLowerCase();
  if (locale === "hi-IN") {
    if (key.includes("emergency")) return "आपातकालीन सहायता";
    if (key.includes("clinical")) return "क्लिनिकल स्टाफ";
    return "रिसेप्शन डेस्क";
  }
  if (locale === "kn-IN") {
    if (key.includes("emergency")) return "ತುರ್ತು ಸಹಾಯ";
    if (key.includes("clinical")) return "ಕ್ಲಿನಿಕಲ್ ಸಿಬ್ಬಂದಿ";
    return "ರಿಸೆಪ್ಷನ್ ಡೆಸ್ಕ್";
  }
  return queue ?? "Reception";
}

export interface PatientPortalUiCopy {
  nav: {
    brandSubtitle: string;
    patientPortal: string;
    staffDashboard: string;
    apiReady: string;
    apiDegraded: string;
    apiChecking: string;
    backendOffline: string;
  };
  hero: {
    demoBadge: string;
    demoBody: string;
    heading: string;
    subtitle: string;
    quickBook: string;
    quickRegister: string;
    quickResume: string;
    quickHandoff: string;
    quickBookMsg: string;
    quickRegisterMsg: string;
    quickHandoffMsg: string;
  };
  journey: {
    heading: string;
    stepLabel: string;
    consentLabel: string;
    consentValues: Record<string, string>;
    lockActive: string;
    handoffQueued: string;
    steps: Array<{ key: string; label: string }>;
    stageNames: Record<WorkflowStage | "NOT_STARTED", string>;
    timelineHeading: string;
    timelineSubtitle: string;
    checkpointPrefix: string;
    tracks: { booking: string; recovery: string; handoff: string };
    refLabel: string;
  };
  actions: {
    emptyTitle: string;
    emptyBody: string;
    currentStepPrefix: string;
    lockTitle: string;
    lockBody: string;
    unresolvedTitle: string;
    unresolvedBody: string;
    consentIntro: string;
    consentDeclinedNote: string;
    grantConsentBtn: string;
    declineConsentBtn: string;
    grantConsentMsg: string;
    declineConsentMsg: string;
    regIntroPrefix: string;
    stillNeededLabel: string;
    noneLabel: string;
    fullNameLabel: string;
    fullNamePlaceholder: string;
    dobLabel: string;
    dobPlaceholder: string;
    phoneLabel: string;
    phonePlaceholder: string;
    emailLabel: string;
    emailPlaceholder: string;
    submitRegBtn: string;
    fieldLabels: Record<string, string>;
    confirmRegTitle: string;
    confirmBookTitle: string;
    patientLabel: string;
    patientNameLabel: string;
    dobSummaryLabel: string;
    phoneSummaryLabel: string;
    emailSummaryLabel: string;
    doctorLabel: string;
    departmentLabel: string;
    clinicLabel: string;
    dateTimeLabel: string;
    visitReasonSummaryLabel: string;
    confirmingBtn: string;
    confirmRegBtn: string;
    confirmBookBtn: string;
    editDetailsBtn: string;
    confirmActionMsg: string;
    editActionMsg: string;
    recoveredConfirmTitle: string;
    recoveredConfirmBody: string;
    checkOpStatusBtn: string;
    browseSlotsAgainBtn: string;
    browseSlotsMsgPrefix: string;
    technicalDetailsSummary: string;
    operationIdLabel: string;
    expiresLabel: string;
    preferredDateLabel: string;
    preferredDatePlaceholder: string;
    defaultPreferredDate: string;
    visitReasonInputLabel: string;
    defaultVisitReason: string;
    deptGroupAria: string;
    availableSlotsHeading: (count: number) => string;
    selectSlotBtn: string;
    handoffTitle: string;
    handoffDeliveryStateLabel: string;
    handoffQueueLabel: string;
    handoffDemoNote: string;
    handoffTicketLabel: string;
    selectDeptTurnMessage: (deptLabel: string, canonical: string, dateText: string, reason: string) => string;
    selectSlotTurnMessage: (slotLabel: string) => string;
  };
  receipt: {
    verifiedSeal: string;
    pendingSeal: string;
    verifiedSubtitle: string;
    reconciledSubtitle: string;
    pendingSubtitle: string;
    rejectedSubtitle: string;
    appointmentRef: string;
    patient: string;
    doctor: string;
    department: string;
    clinic: string;
    date: string;
    timeIst: string;
    status: string;
    nextRecoveryCheck: string;
    handoffTicket: string;
    operationId: string;
    reconcileBtn: string;
    copyRefBtn: string;
    copiedRefBtn: string;
    printBtn: string;
  };
  emergency: {
    codePrefix: string;
    lockPill: string;
    title: string;
    handoffStatus: string;
    queueLabel: string;
    queueDemoNote: string;
    ticketRef: string;
    unacknowledgedWarning: string;
    disclaimer: string;
  };
  session: {
    heading: string;
    resumeBtn: string;
    closeResumeBtn: string;
    existingIdLabel: string;
    tokenLabel: string;
    tokenPlaceholder: string;
    authRecoverBtn: string;
    sessionIdLabel: string;
    stateLabel: string;
    lastUpdateLabel: string;
    expiresLabel: string;
    syncBtn: string;
    loadLedgerBtn: string;
    clearBtn: string;
    clearBlockedTitle: string;
    clearTitle: string;
    unresolvedNote: string;
    lookupLabel: string;
    lookupPlaceholder: string;
    checkBtn: string;
    noActiveSession: string;
    recentUpdatesTitle: string;
    storageDisclaimer: string;
    activeFallback: string;
  };
  chat: {
    heading: string;
    readyText: string;
    processingText: string;
    emptyPrompt: string;
    patientAuthor: string;
    assistantAuthor: string;
    systemAuthor: string;
    inputPlaceholder: string;
    inputAria: string;
    micBtn: string;
    stopMicBtn: string;
    micUnavailable: string;
    sendBtn: string;
    sendingBtn: string;
    charCountSuffix: string;
    channelVoice: string;
    channelText: string;
    voiceReviewHint: string;
    textOnlyHint: string;
    requestNoticeTitle: string;
    retrySameBtn: string;
    advancedDiagnosticsTitle: string;
    advancedDiagnosticsEmpty: string;
    diagLastHttp: string;
    diagWorkflowEnum: string;
    diagEngineRoute: string;
    diagPendingOp: string;
  };
  voice: {
    manualMode: string;
    smartMode: string;
    smartLockedTitle: string;
    smartReadyTitle: string;
    langSelectAria: string;
    startConv: string;
    pauseConv: string;
    endConv: string;
    startVoice: string;
    stopListening: string;
    micUnavailable: string;
    interruptSpeak: string;
    voiceOn: string;
    voiceOff: string;
    stopSpeaking: string;
    replay: string;
    micLevel: string;
    activity: string;
    speed: string;
    ttsEngine: string;
    ttsEngineAuto: string;
    ttsEngineBrowser: string;
    pauseGrace: string;
    graceFast: string;
    graceBalanced: string;
    gracePatient: string;
    showDiagnostics: string;
    hideDiagnostics: string;
    smartConsentNote: string;
    liveTranscript: string;
    listeningPrompt: (loc: string) => string;
    autoSubmitPrompt: string;
    sendNow: string;
    cancelEdit: string;
    voicePrivacyNote: string;
    diagEngine: string;
    diagOnDevice: string;
    diagContinuous: string;
    diagBrowserVoices: string;
    diagNeuralTts: string;
    diagMicStartup: string;
    diagFirstInterim: string;
    diagFinalResult: string;
    diagPauseWait: string;
    diagBackendTurn: string;
    diagTtsStartup: string;
    diagTotalTurn: string;
    diagHonesty: string;
    states: Record<VoiceMachineState, string>;
  };
  notices: {
    sessionStarted: string;
    sessionResumed: string;
    manualRecovered: (stateName: string) => string;
    tabHiddenPaused: string;
    clearBlocked: string;
    smallAiFallback: string;
    statusUpdated: (statusLabel: string) => string;
    speechTooShort: string;
    invalidDateClarify: string;
    compactConfirmPrompt: (raw: string, suggestion: string) => string;
    compactAmbiguousPrompt: (raw: string, options: string) => string;
    incompletePhone: (count: number) => string;
    excessPhone: (count: number) => string;
    uncertainPhone: string;
    recognizedPrefix: (raw: string) => string;
    phoneFormHint: string;
    noTranscriptDetected: string;
    speechNoMatch: string;
    pulseSwitchedFallback: string;
    pulseRecordingActive: string;
    pulseTranscribing: string;
    pulseConsentRequired: string;
    pulseErrorFallback: string;
  };
  lifecycle: {
    currentlyBookingFor: string;
    relationshipLabel: string;
    authorizationLabel: string;
    separateProfileNote: string;
    unregisteredLabel: string;
    switchPatientBtn: string;
    closeSwitcherBtn: string;
    newPatientModeBtn: string;
    returningPatientModeBtn: string;
    familyMemberModeBtn: string;
    bookAnotherSelfBtn: string;
    accessCodeLabel: string;
    accessCodePlaceholder: string;
    verifyReturningBtn: string;
    returningPrivacyNote: string;
    selectRelationshipLabel: string;
    repConsentLabel: string;
    guardianConsentLabel: string;
    startFamilyNewBtn: string;
    startFamilyReturningBtn: string;
    postBookingTitle: string;
    postBookingSubtitle: string;
    bookFollowupBtn: string;
    viewAppointmentsBtn: string;
    speakStaffBtn: string;
    endConversationBtn: string;
    endConversationMsg: string;
    verifiedAppointmentsTitle: string;
    verifiedAppointmentsEmpty: string;
    inboxTitle: string;
    unreadLabel: (count: number) => string;
    reminderConsentTitle: string;
    reminderConsentStatusLabel: string;
    grantRemindersBtn: string;
    declineRemindersBtn: string;
    revokeRemindersBtn: string;
    snooze24hBtn: string;
    inAppChannelNote: string;
    recommendedDateLabel: string;
    followupStatusLabel: string;
    bookFollowupActionBtn: string;
    notifyReadyBtn: string;
    markReadBtn: string;
    noNotificationsYet: string;
    syntheticPassBannerTitle: string;
    syntheticPassBannerNote: string;
    relationships: Record<string, string>;
    authStatuses: Record<string, string>;
    followupStatuses: Record<string, string>;
    reminderConsents: Record<string, string>;
  };
}

const EN_UI: PatientPortalUiCopy = {
  nav: {
    brandSubtitle: "Healthcare starts with a conversation · Verified outcomes",
    patientPortal: "Patient Portal",
    staffDashboard: "Staff Dashboard",
    apiReady: "Reception Online",
    apiDegraded: "Service Degraded",
    apiChecking: "Connecting...",
    backendOffline: "Offline",
  },
  hero: {
    demoBadge: "Demo Prototype Only:",
    demoBody:
      "Please enter fictional demo details only (no real medical records). CareLoop AI helps with administrative registration and appointment booking — not medical diagnosis.",
    heading: "Autonomous Patient Reception & Verified Booking",
    subtitle:
      "Give consent, share your demo details in your preferred language, choose an available clinic time (IST), and confirm your appointment safely.",
    quickBook: "Book Appointment",
    quickRegister: "New Patient Registration",
    quickResume: "Resume Session",
    quickHandoff: "Human Assistance",
    quickBookMsg: "I want to book an appointment",
    quickRegisterMsg: "I want to register as a new patient",
    quickHandoffMsg: "Connect me to a human receptionist",
  },
  journey: {
    heading: "Patient Journey",
    stepLabel: "Current step",
    consentLabel: "Consent",
    consentValues: { pending: "Pending", granted: "Granted", declined: "Declined" },
    lockActive: "Clinical Safety Lock Active",
    handoffQueued: "Human Assistance Queued",
    steps: [
      { key: "CONSENT", label: "Consent" },
      { key: "REGISTRATION", label: "Registration" },
      { key: "DEPARTMENT_SELECTION", label: "Department" },
      { key: "SLOT_SELECTION", label: "Time Slot" },
      { key: "VERIFIED_BOOKING", label: "Verified Booking" },
    ],
    stageNames: {
      NOT_STARTED: "Ready to Begin",
      GREETING: "Welcome",
      CONSENT: "Consent",
      REGISTRATION: "Registration",
      REGISTRATION_CONFIRMATION: "Review & Confirm Details",
      DEPARTMENT_SELECTION: "Choose Department",
      SLOT_SELECTION: "Choose Appointment Time",
      BOOKING_CONFIRMATION: "Confirm Appointment",
      VERIFIED_BOOKING: "Appointment Confirmed",
      ESCALATED: "Medical Safety Priority",
      HANDOFF: "Reception Staff Support",
    },
    timelineHeading: "Appointment Request Progress",
    timelineSubtitle: "Verified step-by-step updates saved safely for your visit",
    checkpointPrefix: "Step",
    tracks: { booking: "Booking", recovery: "Verification", handoff: "Assistance" },
    refLabel: "Ref",
  },
  actions: {
    emptyTitle: "Guided Reception Controls",
    emptyBody:
      "Start a conversation or choose one of the quick buttons above to give consent, register demo details, and view available appointment times.",
    currentStepPrefix: "Current Step",
    lockTitle: "Clinical Safety Lock Active:",
    lockBody:
      "Routine registration and new appointment bookings are paused for safety. Any previously confirmed appointment remains preserved below.",
    unresolvedTitle: "Verification In Progress:",
    unresolvedBody:
      "Please check your existing appointment confirmation status below before starting another booking.",
    consentIntro:
      "Before saving demo registration details or searching appointment times, please confirm your consent.",
    consentDeclinedNote:
      "Consent was declined. Registration and booking remain paused until you choose to continue.",
    grantConsentBtn: "I Agree & Continue",
    declineConsentBtn: "Decline",
    grantConsentMsg: "Yes, I consent",
    declineConsentMsg: "Decline consent",
    regIntroPrefix: "Share your demo details in chat, by voice, or using the boxes below. Still needed:",
    stillNeededLabel: "Still needed",
    noneLabel: "All set",
    fullNameLabel: "Full Name",
    fullNamePlaceholder: "e.g. Aarav Demo",
    dobLabel: "Date of Birth (DD-MM-YYYY)",
    dobPlaceholder: "e.g. 08-04-2003",
    phoneLabel: "Mobile Number (10 digits or +91)",
    phonePlaceholder: "9900007722",
    emailLabel: "Email Address (Optional)",
    emailPlaceholder: "aarav.demo@example.invalid",
    submitRegBtn: "Review Details",
    fieldLabels: {
      full_name: "Full Name",
      dob: "Date of Birth",
      phone: "Mobile Number",
      email: "Email Address",
      consent: "Consent",
      consent_version: "Consent Version",
      specialty: "Department",
      preferred_date_ist: "Preferred Date",
      schedule_slot_id: "Appointment Time",
      reason: "Visit Reason",
      explicit_confirmation: "Confirmation",
    },
    confirmRegTitle: "Review & Confirm Patient Details",
    confirmBookTitle: "Review & Confirm Appointment",
    patientLabel: "Patient",
    patientNameLabel: "Patient Name",
    dobSummaryLabel: "Date of Birth",
    phoneSummaryLabel: "Mobile Number",
    emailSummaryLabel: "Email Address",
    doctorLabel: "Doctor",
    departmentLabel: "Department",
    clinicLabel: "Clinic",
    dateTimeLabel: "Date & Time (IST)",
    visitReasonSummaryLabel: "Visit Reason",
    confirmingBtn: "Confirming...",
    confirmRegBtn: "Confirm",
    confirmBookBtn: "Confirm Appointment",
    editDetailsBtn: "Edit Details",
    confirmActionMsg: "Confirm",
    editActionMsg: "Reject and edit details",
    recoveredConfirmTitle: "Pending Confirmation Restored",
    recoveredConfirmBody:
      "For security, one-time confirmation controls are not preserved across browser reloads. Check status or choose an appointment time again.",
    checkOpStatusBtn: "Check Appointment Status",
    browseSlotsAgainBtn: "View Times Again",
    browseSlotsMsgPrefix: "Show available slots for",
    technicalDetailsSummary: "Technical details",
    operationIdLabel: "Request Reference",
    expiresLabel: "Confirmation Expires",
    preferredDateLabel: "Preferred Date (DD-MM-YYYY or tomorrow)",
    preferredDatePlaceholder: "tomorrow or DD-MM-YYYY",
    defaultPreferredDate: "tomorrow",
    visitReasonInputLabel: "Reason for Visit",
    defaultVisitReason: "Routine consultation",
    deptGroupAria: "Hospital departments",
    availableSlotsHeading: (count) => `Available Times (${count} open · Asia/Kolkata)`,
    selectSlotBtn: "Select This Time",
    handoffTitle: "Reception Staff Assistance",
    handoffDeliveryStateLabel: "Status",
    handoffQueueLabel: "Support Desk",
    handoffDemoNote: "(demo desk label)",
    handoffTicketLabel: "Support Reference",
    selectDeptTurnMessage: (_label, canonical, dateText, reason) =>
      `I would like ${canonical}${dateText ? ` on ${dateText}` : ""} for ${reason}`,
    selectSlotTurnMessage: (slotLabel) => `Select appointment time ${slotLabel}`,
  },
  receipt: {
    verifiedSeal: "VERIFIED",
    pendingSeal: "PENDING",
    verifiedSubtitle: "Your appointment is confirmed and verified.",
    reconciledSubtitle: "Your existing appointment is confirmed and verified.",
    pendingSubtitle: "Your request is saved; verification is in progress.",
    rejectedSubtitle: "This appointment was not confirmed.",
    appointmentRef: "Appointment Reference",
    patient: "Patient",
    doctor: "Doctor",
    department: "Department",
    clinic: "Clinic",
    date: "Appointment Date",
    timeIst: "Time (IST)",
    status: "Status",
    nextRecoveryCheck: "Next Check",
    handoffTicket: "Assistance Reference",
    operationId: "Request ID",
    reconcileBtn: "Refresh Status",
    copyRefBtn: "Copy Reference",
    copiedRefBtn: "Copied",
    printBtn: "Print Receipt",
  },
  emergency: {
    codePrefix: "EMERGENCY",
    lockPill: "Automated Booking Paused (Safety)",
    title: "Immediate Medical Attention Guidance",
    handoffStatus: "Assistance Status",
    queueLabel: "Support Desk",
    queueDemoNote: "(demo label — not live hospital dispatch)",
    ticketRef: "Support Reference",
    unacknowledgedWarning: "No live hospital staff acknowledgement has been received. Dial 112 directly for emergencies.",
    disclaimer: "CareLoop AI is a demonstration reception assistant, not a medical diagnosis or emergency dispatch service.",
  },
  session: {
    heading: "Session & Saved Progress",
    resumeBtn: "Resume Saved Session",
    closeResumeBtn: "Close",
    existingIdLabel: "Session ID",
    tokenLabel: "Session Access Key",
    tokenPlaceholder: "Paste session access key",
    authRecoverBtn: "Resume Session",
    sessionIdLabel: "Session Reference",
    stateLabel: "Progress",
    lastUpdateLabel: "Saved Step",
    expiresLabel: "Valid Until",
    syncBtn: "Refresh",
    loadLedgerBtn: "Load History",
    clearBtn: "Start New Session",
    clearBlockedTitle: "Check pending appointment verification before starting a new session",
    clearTitle: "Clear this tab and start fresh",
    unresolvedNote: "An appointment verification check is still open. Refresh status above before starting over.",
    lookupLabel: "Check Appointment Request ID",
    lookupPlaceholder: "Request reference ID",
    checkBtn: "Check",
    noActiveSession: "No active session in this tab. Send a message or start a new session to begin.",
    recentUpdatesTitle: "Recent Saved Updates",
    storageDisclaimer: "Demo session progress is saved only in this browser tab until you close it.",
    activeFallback: "Active",
  },
  chat: {
    heading: "Reception Conversation",
    readyText: "Ready to help",
    processingText: "Replying...",
    emptyPrompt: "Type your message below (for example: \"I want to book a Cardiology appointment tomorrow\") or click a quick button above.",
    patientAuthor: "You",
    assistantAuthor: "CareLoop Reception",
    systemAuthor: "Notice",
    inputPlaceholder: "Type or speak your message here (review before sending)...",
    inputAria: "Patient message input",
    micBtn: "Speak",
    stopMicBtn: "Stop Mic",
    micUnavailable: "Mic Unavailable",
    sendBtn: "Send",
    sendingBtn: "Sending...",
    charCountSuffix: "/1000",
    channelVoice: "Voice",
    channelText: "Text",
    voiceReviewHint: "Review or edit before sending",
    textOnlyHint: "Voice input unavailable in this browser — type your message",
    requestNoticeTitle: "Notice:",
    retrySameBtn: "Try Again",
    advancedDiagnosticsTitle: "Advanced Diagnostics",
    advancedDiagnosticsEmpty: "No technical turn metadata recorded yet.",
    diagLastHttp: "Last HTTP Status",
    diagWorkflowEnum: "Internal State",
    diagEngineRoute: "Processing Route",
    diagPendingOp: "Operation Reference",
  },
  voice: {
    manualMode: "Manual Voice",
    smartMode: "Hands-Free",
    smartLockedTitle: "Grant consent first before enabling Hands-Free mode",
    smartReadyTitle: "Hands-free conversational turn-taking after consent",
    langSelectAria: "Preferred language",
    startConv: "Start Voice Chat",
    pauseConv: "Pause",
    endConv: "End",
    startVoice: "Speak",
    stopListening: "Stop Listening",
    micUnavailable: "Mic Unavailable",
    interruptSpeak: "Interrupt & Speak",
    voiceOn: "Voice Replies: On",
    voiceOff: "Voice Replies: Off",
    stopSpeaking: "Stop Audio",
    replay: "Replay",
    micLevel: "Mic Level",
    activity: "Activity",
    speed: "Speed:",
    ttsEngine: "Voice:",
    ttsEngineAuto: "Neural + Browser",
    ttsEngineBrowser: "Browser Only",
    pauseGrace: "Pause:",
    graceFast: "Fast",
    graceBalanced: "Balanced",
    gracePatient: "Patient",
    showDiagnostics: "Voice Diagnostics",
    hideDiagnostics: "Hide Diagnostics",
    smartConsentNote: "Hands-free voice activates after you confirm consent above. You can still type or tap Speak.",
    liveTranscript: "Hearing:",
    listeningPrompt: (loc) => `Listening (${loc})… Speak clearly; you can review text below.`,
    autoSubmitPrompt: "Sending your spoken message shortly — edit below, send now, or cancel.",
    sendNow: "Send Now",
    cancelEdit: "Edit Instead",
    voicePrivacyNote: "Voice privacy: Browser speech may use OS/browser services. No raw audio is saved, and protected confirmations always require button tap.",
    diagEngine: "Recognition:",
    diagOnDevice: "On-Device:",
    diagContinuous: "Continuous / Hints:",
    diagBrowserVoices: "Voices Available:",
    diagNeuralTts: "TTS Voice:",
    diagMicStartup: "Mic Startup:",
    diagFirstInterim: "First Interim:",
    diagFinalResult: "Final Result:",
    diagPauseWait: "Pause Wait:",
    diagBackendTurn: "Reply Time:",
    diagTtsStartup: "Voice Startup:",
    diagTotalTurn: "Total Turn:",
    diagHonesty: "Measured with browser performance.now(); dashes indicate unmeasured steps.",
    states: {
      IDLE: "Ready",
      STARTING: "Starting mic...",
      LISTENING: "Listening",
      HEARING_SPEECH: "Hearing speech...",
      FINALIZING: "Preparing...",
      PROCESSING: "Replying...",
      SPEAKING: "Speaking...",
      WAITING_FOR_CONFIRMATION: "Waiting for Click Confirmation",
      RECOVERY_PENDING: "Checking appointment...",
      ERROR: "Voice unavailable",
      STOPPED: "Paused / Stopped",
    },
  },
  notices: {
    sessionStarted: "Reception session ready.",
    sessionResumed: "Saved session restored.",
    manualRecovered: (stateName) => `Restored saved session (${stateName}).`,
    tabHiddenPaused: "Voice listening paused while the tab was inactive.",
    clearBlocked: "Please refresh the pending appointment status before starting a new session.",
    smallAiFallback: "Switched smoothly to browser voice playback.",
    statusUpdated: (statusLabel) => `Appointment status updated: ${statusLabel}.`,
    speechTooShort: "Speech was unclear or too short. Please repeat or type below.",
    invalidDateClarify: "That date could not be verified. Please enter DD-MM-YYYY (e.g. 08-04-2003).",
    compactConfirmPrompt: (raw, suggestion) =>
      `Heard "${raw}". Did you mean ${suggestion}? Please confirm or edit as DD-MM-YYYY below before sending.`,
    compactAmbiguousPrompt: (raw, options) =>
      `"${raw}" could match more than one date (${options}). Please edit as DD-MM-YYYY below before sending.`,
    incompletePhone: (count) => `Heard ${count} digits; please enter the complete 10-digit mobile number.`,
    excessPhone: (count) => `Heard ${count} digits, which is more than 10 digits. Please edit below.`,
    uncertainPhone: "Converted spoken number words for review — please check the mobile digits below.",
    recognizedPrefix: (raw) => `Heard "${raw}" — formatted for review.`,
    phoneFormHint: " You can also enter your 10-digit number in the Mobile Number field above.",
    noTranscriptDetected:
      "Browser recognition heard no text on this device. Tap Speak to try again or type your message below.",
    speechNoMatch: "Speech was unclear to browser recognition. Please repeat clearly or type below.",
    pulseSwitchedFallback:
      "Switched to Smallest.ai Pulse backup recognition (no audio saved). Speak clearly, then tap Stop Listening.",
    pulseRecordingActive:
      "Listening with Smallest.ai Pulse backup (no audio saved). Tap Stop Listening when done.",
    pulseTranscribing: "Transcribing speech via Smallest.ai Pulse… Please review text before sending.",
    pulseConsentRequired:
      "Browser speech returned no text. Grant consent above to enable encrypted Smallest.ai Pulse backup, or type below.",
    pulseErrorFallback:
      "Backup voice transcription could not complete right now. Please type below or tap Speak again.",
  },
  lifecycle: {
    currentlyBookingFor: "Currently assisting",
    relationshipLabel: "Relationship",
    authorizationLabel: "Authorization",
    separateProfileNote: "Separate patient profile active",
    unregisteredLabel: "New Intake (Not Yet Registered)",
    switchPatientBtn: "Switch Patient / Returning",
    closeSwitcherBtn: "Hide Switcher",
    newPatientModeBtn: "I am a New Patient",
    returningPatientModeBtn: "Returning Patient (Access Code)",
    familyMemberModeBtn: "Book for Family Member",
    bookAnotherSelfBtn: "Book Another for Myself",
    accessCodeLabel: "Synthetic Returning Access Code",
    accessCodePlaceholder: "e.g. CL-XXXX-XXXX-XXXX-XXXX",
    verifyReturningBtn: "Verify Returning Access",
    returningPrivacyNote: "For privacy, returning records require your synthetic access code — phone or name lookup alone is disabled.",
    selectRelationshipLabel: "Relationship to Caller",
    repConsentLabel: "I confirm I have this family member's permission to register or manage their appointment.",
    guardianConsentLabel: "I confirm parent or guardian authorization for this child's synthetic appointment.",
    startFamilyNewBtn: "Register Family Member (New Profile)",
    startFamilyReturningBtn: "Verify Family Member Access Code",
    postBookingTitle: "Is there anything else I can help you with?",
    postBookingSubtitle: "Choose how you would like to continue your visit smoothly:",
    bookFollowupBtn: "Book Recommended Follow-Up",
    viewAppointmentsBtn: "View Verified Appointments",
    speakStaffBtn: "Speak to Hospital Staff",
    endConversationBtn: "End Conversation",
    endConversationMsg: "Thank you, that is all",
    verifiedAppointmentsTitle: "Verified Appointments in This Conversation",
    verifiedAppointmentsEmpty: "No verified appointments recorded yet in this conversation.",
    inboxTitle: "Follow-Up & Reminder Inbox",
    unreadLabel: (count) => `${count} unread`,
    reminderConsentTitle: "Follow-Up Reminder Consent",
    reminderConsentStatusLabel: "Status",
    grantRemindersBtn: "Enable In-App Reminders",
    declineRemindersBtn: "No Reminders",
    revokeRemindersBtn: "Opt Out of Reminders",
    snooze24hBtn: "Remind Me Later (24h)",
    inAppChannelNote: "Genuine persistent in-app reminders active here. External SMS/WhatsApp dispatch is not active in prototype mode.",
    recommendedDateLabel: "Recommended Date",
    followupStatusLabel: "Follow-Up Status",
    bookFollowupActionBtn: "Book Recommended Follow-Up",
    notifyReadyBtn: "Notify Reception I Am Ready",
    markReadBtn: "Mark Read",
    noNotificationsYet: "No in-app notifications yet.",
    syntheticPassBannerTitle: "Save Your Synthetic Returning Access Code",
    syntheticPassBannerNote: "Keep this synthetic demo code to verify returning check-in or authorized family bookings later:",
    relationships: {
      self: "Self",
      mother: "Mother",
      father: "Father",
      spouse: "Spouse",
      brother: "Brother",
      sister: "Sister",
      child: "Child",
      other: "Family Member",
    },
    authStatuses: {
      pending: "Verification Pending",
      authorized_self: "Authorized Patient",
      authorized_representative: "Authorized Family Representative",
      authorized_guardian: "Authorized Parent / Guardian",
      authorized_returning: "Verified Returning Patient",
      revoked: "Authorization Revoked",
      declined: "Permission Declined",
    },
    followupStatuses: {
      awaiting_clarification: "Awaiting Clarification / Readiness",
      scheduled: "Scheduled",
      due: "Due Now",
      booking_in_progress: "Booking In Progress",
      appointment_booked: "Follow-Up Booked",
      completed: "Consultation Completed",
      overdue: "Overdue — Review Recommended",
      withdrawn: "Withdrawn",
      cancelled: "Cancelled",
    },
    reminderConsents: {
      not_requested: "Not Set",
      granted: "Enabled (In-App)",
      declined: "Declined",
      revoked: "Opted Out",
    },
  },
};

const HI_UI: PatientPortalUiCopy = {
  nav: {
    brandSubtitle: "बातचीत से स्वास्थ्य सेवा की शुरुआत · सत्यापित अपॉइंटमेंट",
    patientPortal: "रोगी पोर्टल",
    staffDashboard: "स्टाफ डैशबोर्ड",
    apiReady: "रिसेप्शन उपलब्ध",
    apiDegraded: "सेवा धीमी है",
    apiChecking: "जुड़ रहा है...",
    backendOffline: "ऑफ़लाइन",
  },
  hero: {
    demoBadge: "केवल डेमो प्रणाली:",
    demoBody:
      "कृपया केवल काल्पनिक डेमो विवरण दर्ज करें (वास्तविक मेडिकल रिकॉर्ड नहीं)। CareLoop AI पंजीकरण और अपॉइंटमेंट सहायता के लिए है — चिकित्सा निदान के लिए नहीं।",
    heading: "स्वचालित रोगी रिसेप्शन और सत्यापित बुकिंग",
    subtitle:
      "सहमति दें, अपनी भाषा में पंजीकरण विवरण बताएं, उपलब्ध समय (IST) चुनें, और सुरक्षित रूप से अपना अपॉइंटमेंट पक्का करें।",
    quickBook: "अपॉइंटमेंट बुक करें",
    quickRegister: "नया मरीज़ पंजीकरण",
    quickResume: "पिछला सत्र जारी रखें",
    quickHandoff: "स्टाफ सहायता",
    quickBookMsg: "मुझे अपॉइंटमेंट बुक करना है",
    quickRegisterMsg: "नया मरीज़ पंजीकरण",
    quickHandoffMsg: "मुझे स्टाफ या रिसेप्शनिस्ट से बात करनी है",
  },
  journey: {
    heading: "आपकी यात्रा की स्थिति",
    stepLabel: "वर्तमान चरण",
    consentLabel: "सहमति",
    consentValues: { pending: "लंबित", granted: "स्वीकृत", declined: "अस्वीकृत" },
    lockActive: "सुरक्षा लॉक सक्रिय",
    handoffQueued: "स्टाफ सहायता कतार में",
    steps: [
      { key: "CONSENT", label: "सहमति" },
      { key: "REGISTRATION", label: "पंजीकरण" },
      { key: "DEPARTMENT_SELECTION", label: "विभाग" },
      { key: "SLOT_SELECTION", label: "समय चयन" },
      { key: "VERIFIED_BOOKING", label: "सत्यापित बुकिंग" },
    ],
    stageNames: {
      NOT_STARTED: "शुरू करने के लिए तैयार",
      GREETING: "स्वागत",
      CONSENT: "सहमति",
      REGISTRATION: "पंजीकरण",
      REGISTRATION_CONFIRMATION: "विवरण जांचें और पुष्टि करें",
      DEPARTMENT_SELECTION: "विभाग चुनें",
      SLOT_SELECTION: "समय चुनें",
      BOOKING_CONFIRMATION: "अपॉइंटमेंट पुष्टि करें",
      VERIFIED_BOOKING: "अपॉइंटमेंट पक्का हुआ",
      ESCALATED: "चिकित्सा सुरक्षा प्राथमिकता",
      HANDOFF: "रिसेप्शन स्टाफ सहायता",
    },
    timelineHeading: "अपॉइंटमेंट अनुरोध की प्रगति",
    timelineSubtitle: "आपकी विज़िट के लिए सुरक्षित रूप से सहेजे गए सत्यापित चरण",
    checkpointPrefix: "चरण",
    tracks: { booking: "बुकिंग", recovery: "सत्यापन", handoff: "सहायता" },
    refLabel: "संदर्भ",
  },
  actions: {
    emptyTitle: "सहायक नियंत्रण",
    emptyBody:
      "सहमति देने, डेमो विवरण दर्ज करने और उपलब्ध अपॉइंटमेंट समय देखने के लिए बातचीत शुरू करें या ऊपर दिए बटन चुनें।",
    currentStepPrefix: "वर्तमान चरण",
    lockTitle: "सुरक्षा रोक सक्रिय:",
    lockBody:
      "सुरक्षा के लिए नया पंजीकरण और बुकिंग रोक दी गई है। पहले से पक्का किया गया कोई भी अपॉइंटमेंट सुरक्षित है।",
    unresolvedTitle: "सत्यापन जारी है:",
    unresolvedBody:
      "नई बुकिंग शुरू करने से पहले कृपया नीचे अपने मौजूदा अपॉइंटमेंट की स्थिति जांचें।",
    consentIntro:
      "पंजीकरण विवरण सहेजने या अपॉइंटमेंट समय देखने से पहले, कृपया अपनी सहमति दें।",
    consentDeclinedNote:
      "सहमति अस्वीकार की गई है। जब तक आप सहमत नहीं होते, पंजीकरण या बुकिंग आगे नहीं बढ़ेगी।",
    grantConsentBtn: "मैं सहमत हूँ",
    declineConsentBtn: "अस्वीकार करें",
    grantConsentMsg: "हाँ, मैं सहमत हूँ",
    declineConsentMsg: "नहीं, मैं सहमत नहीं हूँ",
    regIntroPrefix: "नीचे विवरण भरें या चैट/आवाज़ से बताएं। अभी आवश्यक:",
    stillNeededLabel: "बाकी विवरण",
    noneLabel: "पूर्ण",
    fullNameLabel: "पूरा नाम",
    fullNamePlaceholder: "जैसे: आरव शर्मा",
    dobLabel: "जन्म तिथि (DD-MM-YYYY)",
    dobPlaceholder: "जैसे: 08-04-2003",
    phoneLabel: "मोबाइल नंबर (10 अंक या +91)",
    phonePlaceholder: "9900007722",
    emailLabel: "ईमेल (वैकल्पिक)",
    emailPlaceholder: "aarav.demo@example.invalid",
    submitRegBtn: "विवरण जांचें",
    fieldLabels: {
      full_name: "पूरा नाम",
      dob: "जन्म तिथि",
      phone: "मोबाइल नंबर",
      email: "ईमेल",
      consent: "सहमति",
      consent_version: "सहमति संस्करण",
      specialty: "विभाग",
      preferred_date_ist: "पसंदीदा तिथि",
      schedule_slot_id: "अपॉइंटमेंट समय",
      reason: "आने का कारण",
      explicit_confirmation: "पुष्टि",
    },
    confirmRegTitle: "रोगी विवरण की समीक्षा और पुष्टि करें",
    confirmBookTitle: "अपॉइंटमेंट की समीक्षा और पुष्टि करें",
    patientLabel: "रोगी",
    patientNameLabel: "रोगी का नाम",
    dobSummaryLabel: "जन्म तिथि",
    phoneSummaryLabel: "मोबाइल नंबर",
    emailSummaryLabel: "ईमेल",
    doctorLabel: "डॉक्टर",
    departmentLabel: "विभाग",
    clinicLabel: "क्लिनिक",
    dateTimeLabel: "तिथि और समय (IST)",
    visitReasonSummaryLabel: "आने का कारण",
    confirmingBtn: "पुष्टि हो रही है...",
    confirmRegBtn: "पुष्टि करें",
    confirmBookBtn: "पुष्टि करें",
    editDetailsBtn: "रद्द करें",
    confirmActionMsg: "पुष्टि करें",
    editActionMsg: "रद्द करें और विवरण बदलें",
    recoveredConfirmTitle: "लंबित पुष्टि बहाल",
    recoveredConfirmBody:
      "सुरक्षा के लिए ब्राउज़र रीलोड के बाद पुष्टि टोकन दोबारा नहीं रखा जाता। कृपया स्थिति जांचें या समय दोबारा चुनें।",
    checkOpStatusBtn: "अपॉइंटमेंट स्थिति जांचें",
    browseSlotsAgainBtn: "उपलब्ध समय देखें",
    browseSlotsMsgPrefix: "उपलब्ध समय दिखाएं:",
    technicalDetailsSummary: "तकनीकी विवरण",
    operationIdLabel: "अनुरोध संदर्भ",
    expiresLabel: "पुष्टि समाप्ति",
    preferredDateLabel: "पसंदीदा तिथि (DD-MM-YYYY या कल)",
    preferredDatePlaceholder: "कल या DD-MM-YYYY",
    defaultPreferredDate: "कल",
    visitReasonInputLabel: "अपॉइंटमेंट का कारण",
    defaultVisitReason: "नियमित परामर्श",
    deptGroupAria: "अस्पताल के विभाग",
    availableSlotsHeading: (count) => `उपलब्ध समय (${count} स्लॉट · IST)`,
    selectSlotBtn: "यह समय चुनें",
    handoffTitle: "रिसेप्शन स्टाफ सहायता",
    handoffDeliveryStateLabel: "स्थिति",
    handoffQueueLabel: "सहायता डेस्क",
    handoffDemoNote: "(डेमो स्तर)",
    handoffTicketLabel: "सहायता संदर्भ",
    selectDeptTurnMessage: (label, _canonical, dateText, reason) =>
      `मुझे ${label} विभाग में${dateText ? ` ${dateText}` : ""} ${reason} के लिए अपॉइंटमेंट चाहिए`,
    selectSlotTurnMessage: (slotLabel) => `मैंने समय चुना: ${slotLabel}`,
  },
  receipt: {
    verifiedSeal: "सत्यापित",
    pendingSeal: "लंबित",
    verifiedSubtitle: "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है।",
    reconciledSubtitle: "आपका पहले से दर्ज अपॉइंटमेंट सत्यापित हो गया है।",
    pendingSubtitle: "आपका अनुरोध सहेजा गया है; सत्यापन प्रक्रिया जारी है।",
    rejectedSubtitle: "यह अपॉइंटमेंट पक्का नहीं किया गया।",
    appointmentRef: "अपॉइंटमेंट संदर्भ",
    patient: "रोगी",
    doctor: "डॉक्टर",
    department: "विभाग",
    clinic: "क्लिनिक",
    date: "अपॉइंटमेंट तिथि",
    timeIst: "समय (IST)",
    status: "स्थिति",
    nextRecoveryCheck: "अगली जांच",
    handoffTicket: "सहायता संदर्भ",
    operationId: "अनुरोध आईडी",
    reconcileBtn: "स्थिति जांचें",
    copyRefBtn: "संदर्भ कॉपी करें",
    copiedRefBtn: "कॉपी हो गया",
    printBtn: "रसीद प्रिंट करें",
  },
  emergency: {
    codePrefix: "आपातकाल",
    lockPill: "सुरक्षा के लिए बुकिंग रोकी गई",
    title: "तत्काल चिकित्सा सहायता निर्देश",
    handoffStatus: "सहायता स्थिति",
    queueLabel: "सहायता डेस्क",
    queueDemoNote: "(डेमो स्तर — लाइव अस्पताल निगरानी नहीं)",
    ticketRef: "सहायता संदर्भ",
    unacknowledgedWarning: "अभी किसी अस्पताल स्टाफ से लाइव स्वीकृति नहीं मिली है। आपातकाल में सीधे 112 पर कॉल करें।",
    disclaimer: "CareLoop AI केवल एक डेमो रिसेप्शन सहायक है, चिकित्सा निदान या आपातकालीन सेवा नहीं।",
  },
  session: {
    heading: "सत्र और सहेजी गई प्रगति",
    resumeBtn: "सत्र फिर से खोलें",
    closeResumeBtn: "बंद करें",
    existingIdLabel: "सत्र आईडी",
    tokenLabel: "सत्र कुंजी",
    tokenPlaceholder: "सत्र कुंजी दर्ज करें",
    authRecoverBtn: "सत्र बहाल करें",
    sessionIdLabel: "सत्र संदर्भ",
    stateLabel: "प्रगति",
    lastUpdateLabel: "सहेजा गया चरण",
    expiresLabel: "वैध समय",
    syncBtn: "ताज़ा करें",
    loadLedgerBtn: "इतिहास देखें",
    clearBtn: "नया सत्र शुरू करें",
    clearBlockedTitle: "नया सत्र शुरू करने से पहले लंबित अपॉइंटमेंट की स्थिति जांचें",
    clearTitle: "इस टैब का सत्र साफ़ करें",
    unresolvedNote: "एक अपॉइंटमेंट सत्यापन लंबित है। नया सत्र शुरू करने से पहले ऊपर स्थिति जांचें।",
    lookupLabel: "अपॉइंटमेंट अनुरोध आईडी जांचें",
    lookupPlaceholder: "अनुरोध आईडी",
    checkBtn: "जांचें",
    noActiveSession: "इस टैब में कोई सक्रिय सत्र नहीं है। शुरू करने के लिए संदेश भेजें।",
    recentUpdatesTitle: "हाल की सहेजी गई गतिविधि",
    storageDisclaimer: "डेमो सत्र विवरण केवल इस ब्राउज़र टैब के बंद होने तक सहेजा जाता है।",
    activeFallback: "सक्रिय",
  },
  chat: {
    heading: "रिसेप्शन बातचीत",
    readyText: "सहायता के लिए तैयार",
    processingText: "उत्तर तैयार हो रहा है...",
    emptyPrompt: "नीचे संदेश लिखें (जैसे: \"मुझे हृदय रोग विभाग में कल का अपॉइंटमेंट चाहिए\") या ऊपर दिए त्वरित बटन चुनें।",
    patientAuthor: "आप",
    assistantAuthor: "CareLoop रिसेप्शन",
    systemAuthor: "सूचना",
    inputPlaceholder: "अपना संदेश यहाँ लिखें या बोलकर दर्ज करें (भेजने से पहले जांचें)...",
    inputAria: "रोगी संदेश इनपुट",
    micBtn: "बोलें",
    stopMicBtn: "माइक रोकें",
    micUnavailable: "माइक उपलब्ध नहीं",
    sendBtn: "भेजें",
    sendingBtn: "भेजा जा रहा है...",
    charCountSuffix: "/1000",
    channelVoice: "आवाज़",
    channelText: "लिखा हुआ",
    voiceReviewHint: "भेजने से पहले बोलकर लिखा संदेश जांचें",
    textOnlyHint: "इस ब्राउज़र में वॉइस इनपुट उपलब्ध नहीं है — लिखकर भेजें",
    requestNoticeTitle: "सूचना:",
    retrySameBtn: "फिर प्रयास करें",
    advancedDiagnosticsTitle: "उन्नत तकनीकी विवरण",
    advancedDiagnosticsEmpty: "अभी कोई तकनीकी विवरण दर्ज नहीं है।",
    diagLastHttp: "अंतिम HTTP स्थिति",
    diagWorkflowEnum: "आंतरिक चरण",
    diagEngineRoute: "प्रोसेसिंग मार्ग",
    diagPendingOp: "ऑपरेशन संदर्भ",
  },
  voice: {
    manualMode: "मैनुअल आवाज़",
    smartMode: "हैंड्स-फ़्री बातचीत",
    smartLockedTitle: "हैंड्स-फ़्री मोड से पहले ऊपर सहमति दें",
    smartReadyTitle: "सहमति के बाद स्वचालित आवाज़ बातचीत",
    langSelectAria: "पसंदीदा भाषा",
    startConv: "वॉइस चैट शुरू करें",
    pauseConv: "रोकें",
    endConv: "समाप्त करें",
    startVoice: "बोलें",
    stopListening: "सुनना बंद करें",
    micUnavailable: "माइक उपलब्ध नहीं",
    interruptSpeak: "रोककर बोलें",
    voiceOn: "बोलकर उत्तर: चालू",
    voiceOff: "बोलकर उत्तर: बंद",
    stopSpeaking: "आवाज़ रोकें",
    replay: "दोबारा सुनें",
    micLevel: "माइक स्तर",
    activity: "गतिविधि",
    speed: "गति:",
    ttsEngine: "आवाज़:",
    ttsEngineAuto: "न्यूरल + ब्राउज़र",
    ttsEngineBrowser: "केवल ब्राउज़र",
    pauseGrace: "विराम:",
    graceFast: "तेज़",
    graceBalanced: "संतुलित",
    gracePatient: "धीमा",
    showDiagnostics: "वॉइस डायग्नोस्टिक्स",
    hideDiagnostics: "डायग्नोस्टिक्स छिपाएं",
    smartConsentNote: "ऊपर सहमति देने के बाद ही हैंड्स-फ़्री वॉइस सक्रिय होगा। तब तक आप लिखकर या 'बोलें' बटन से बात कर सकते हैं।",
    liveTranscript: "सुना गया:",
    listeningPrompt: (loc) => `${loc} में सुन रहा हूँ… स्पष्ट बोलें; नीचे पाठ संपादित किया जा सकता है।`,
    autoSubmitPrompt: "आपका बोला हुआ संदेश भेजा जा रहा है — नीचे जांचें, अभी भेजें, या रद्द करें।",
    sendNow: "अभी भेजें",
    cancelEdit: "बदलकर लिखें",
    voicePrivacyNote: "आवाज़ गोपनीयता: ब्राउज़र वॉइस सेवा ऑडियो प्रोसेसिंग का उपयोग कर सकती है। कोई ऑडियो रिकॉर्ड नहीं रखा जाता और पुष्टि केवल बटन दबाकर ही होती है।",
    diagEngine: "स्पीच इंजन:",
    diagOnDevice: "ऑन-डिवाइस:",
    diagContinuous: "कंटिन्यूअस / हिंट्स:",
    diagBrowserVoices: "ब्राउज़र आवाज़ें:",
    diagNeuralTts: "TTS आवाज़:",
    diagMicStartup: "माइक स्टार्ट:",
    diagFirstInterim: "पहला इंटरिम:",
    diagFinalResult: "अंतिम परिणाम:",
    diagPauseWait: "विराम प्रतीक्षा:",
    diagBackendTurn: "सर्वर समय:",
    diagTtsStartup: "आवाज़ स्टार्ट:",
    diagTotalTurn: "कुल समय:",
    diagHonesty: "ब्राउज़र performance.now() से मापा गया; '—' का अर्थ वह चरण अभी नहीं हुआ।",
    states: {
      IDLE: "तैयार",
      STARTING: "माइक शुरू हो रहा है...",
      LISTENING: "सुन रहा हूँ",
      HEARING_SPEECH: "आवाज़ मिल रही है...",
      FINALIZING: "तैयार कर रहा हूँ...",
      PROCESSING: "उत्तर आ रहा है...",
      SPEAKING: "बोल रहा हूँ...",
      WAITING_FOR_CONFIRMATION: "बटन पुष्टि प्रतीक्षित",
      RECOVERY_PENDING: "स्थिति जांची जा रही है...",
      ERROR: "वॉइस अनुपलब्ध",
      STOPPED: "रुका हुआ",
    },
  },
  notices: {
    sessionStarted: "नया रिसेप्शन सत्र शुरू हो गया।",
    sessionResumed: "सहेजा गया सत्र बहाल किया गया।",
    manualRecovered: (stateName) => `सहेजा गया सत्र बहाल हुआ (${stateName})।`,
    tabHiddenPaused: "टैब निष्क्रिय होने पर वॉइस सुनना रोक दिया गया।",
    clearBlocked: "नया सत्र शुरू करने से पहले कृपया लंबित अपॉइंटमेंट की स्थिति जांचें।",
    smallAiFallback: "ब्राउज़र आवाज़ पर स्विच किया गया।",
    statusUpdated: (statusLabel) => `अपॉइंटमेंट स्थिति अपडेट हुई: ${statusLabel}।`,
    speechTooShort: "आवाज़ स्पष्ट नहीं थी या बहुत छोटी थी। कृपया फिर बोलें या नीचे लिखें।",
    invalidDateClarify: "यह जन्म तिथि मान्य नहीं है। कृपया DD-MM-YYYY में लिखें (जैसे: 08-04-2003)।",
    compactConfirmPrompt: (raw, suggestion) =>
      `मुझे "${raw}" सुनाई दिया — क्या आपका आशय ${suggestion} से है? भेजने से पहले कृपया नीचे DD-MM-YYYY में जांचें या सुधारें।`,
    compactAmbiguousPrompt: (raw, options) =>
      `"${raw}" एक से अधिक तिथियों (${options}) से मेल खा सकता है। भेजने से पहले कृपया नीचे DD-MM-YYYY में लिखें।`,
    incompletePhone: (count) => `केवल ${count} अंक मिले; कृपया पूरा 10-अंकों का मोबाइल नंबर बताएं या लिखें।`,
    excessPhone: (count) => `${count} अंक मिले, जो 10 अंकों से अधिक हैं। कृपया नीचे सुधारें।`,
    uncertainPhone: "बोले गए अंक बदले गए हैं — कृपया भेजने से पहले नीचे मोबाइल नंबर जांचें।",
    recognizedPrefix: (raw) => `"${raw}" को जांच के लिए व्यवस्थित किया गया।`,
    phoneFormHint: " आप ऊपर मोबाइल नंबर बॉक्स में भी सीधे 10 अंक लिख सकते हैं।",
    noTranscriptDetected:
      "इस डिवाइस पर ब्राउज़र वॉइस पहचान से कोई पाठ नहीं मिला। कृपया फिर से बोलें या नीचे लिखें।",
    speechNoMatch: "आवाज़ स्पष्ट नहीं समझी जा सकी। कृपया साफ़ बोलें या नीचे लिखें।",
    pulseSwitchedFallback:
      "Smallest.ai Pulse बैकअप वॉइस पहचान चालू की गई (ऑडियो सेव नहीं होता)। बोलने के बाद 'सुनना बंद करें' दबाएं।",
    pulseRecordingActive:
      "Smallest.ai Pulse बैकअप से सुन रहा हूँ (ऑडियो सेव नहीं होता)। बोलने के बाद बंद करें दबाएं।",
    pulseTranscribing: "Smallest.ai Pulse से आवाज़ को पाठ में बदला जा रहा है… भेजने से पहले जांचें।",
    pulseConsentRequired:
      "ब्राउज़र वॉइस से पाठ नहीं मिला। बैकअप वॉइस पहचान के लिए पहले ऊपर सहमति दें या नीचे लिखें।",
    pulseErrorFallback:
      "बैकअप वॉइस पहचान अभी पूरा नहीं हो सकी। कृपया नीचे लिखें या फिर से प्रयास करें।",
  },
  lifecycle: {
    currentlyBookingFor: "वर्तमान मरीज़",
    relationshipLabel: "संबंध",
    authorizationLabel: "अनुमति स्थिति",
    separateProfileNote: "अलग रोगी प्रोफ़ाइल सक्रिय",
    unregisteredLabel: "नया पंजीकरण (प्रतीक्षित)",
    switchPatientBtn: "मरीज़ बदलें / पुनः प्रवेश",
    closeSwitcherBtn: "पैनल बंद करें",
    newPatientModeBtn: "मैं नया मरीज़ हूँ",
    returningPatientModeBtn: "पुनः आने वाला मरीज़ (कोड)",
    familyMemberModeBtn: "परिवार के सदस्य के लिए बुक करें",
    bookAnotherSelfBtn: "अपने लिए एक और अपॉइंटमेंट",
    accessCodeLabel: "सिंथेटिक रिटर्निंग एक्सेस कोड",
    accessCodePlaceholder: "जैसे: CL-XXXX-XXXX-XXXX-XXXX",
    verifyReturningBtn: "एक्सेस कोड सत्यापित करें",
    returningPrivacyNote: "गोपनीयता के लिए केवल नाम या मोबाइल से पुराने रिकॉर्ड नहीं दिखाए जाते; कृपया अपना सिंथेटिक एक्सेस कोड दर्ज करें।",
    selectRelationshipLabel: "आपसे संबंध",
    repConsentLabel: "मैं पुष्टि करता/करती हूँ कि मेरे पास इस परिवार के सदस्य की ओर से पंजीकरण और बुकिंग की अनुमति है।",
    guardianConsentLabel: "मैं इस बच्चे के अपॉइंटमेंट के लिए माता-पिता या अभिभावक अनुमति की पुष्टि करता/करती हूँ।",
    startFamilyNewBtn: "परिवार के सदस्य का नया पंजीकरण शुरू करें",
    startFamilyReturningBtn: "परिवार के सदस्य का कोड सत्यापित करें",
    postBookingTitle: "क्या मैं आपकी कोई और सहायता कर सकती हूँ?",
    postBookingSubtitle: "आगे बढ़ने के लिए नीचे दिया कोई विकल्प चुनें:",
    bookFollowupBtn: "फॉलो-अप अपॉइंटमेंट बुक करें",
    viewAppointmentsBtn: "सत्यापित अपॉइंटमेंट देखें",
    speakStaffBtn: "अस्पताल स्टाफ से बात करें",
    endConversationBtn: "बातचीत समाप्त करें",
    endConversationMsg: "धन्यवाद, बस इतना ही",
    verifiedAppointmentsTitle: "इस सत्र के सत्यापित अपॉइंटमेंट",
    verifiedAppointmentsEmpty: "अभी तक कोई सत्यापित अपॉइंटमेंट दर्ज नहीं हुआ है।",
    inboxTitle: "फॉलो-अप और रिमाइंडर इनबॉक्स",
    unreadLabel: (count) => `${count} अपठित`,
    reminderConsentTitle: "रिमाइंडर सहमति और प्राथमिकताएं",
    reminderConsentStatusLabel: "स्थिति",
    grantRemindersBtn: "इन-ऐप रिमाइंडर चालू करें",
    declineRemindersBtn: "रिमाइंडर नहीं चाहिए",
    revokeRemindersBtn: "रिमाइंडर बंद करें",
    snooze24hBtn: "बाद में याद दिलाएं (24 घंटे)",
    inAppChannelNote: "यहाँ वास्तविक इन-ऐप रिमाइंडर सक्रिय हैं। प्रोटोटाइप मोड में बाहरी SMS/WhatsApp नहीं भेजे जाते।",
    recommendedDateLabel: "अनुशंसित तिथि",
    followupStatusLabel: "फॉलो-अप स्थिति",
    bookFollowupActionBtn: "सुझाया गया फॉलो-अप बुक करें",
    notifyReadyBtn: "मैं तैयार हूँ — रिसेप्शन को बताएं",
    markReadBtn: "पढ़ा हुआ चिह्नित करें",
    noNotificationsYet: "अभी कोई इन-ऐप सूचना नहीं है।",
    syntheticPassBannerTitle: "अपना सिंथेटिक रिटर्निंग एक्सेस कोड सुरक्षित रखें",
    syntheticPassBannerNote: "भविष्य में पुनः प्रवेश या परिवार बुकिंग सत्यापित करने के लिए इस कोड को सहेजें:",
    relationships: {
      self: "स्वयं",
      mother: "माता जी",
      father: "पिता जी",
      spouse: "जीवनसाथी",
      brother: "भाई",
      sister: "बहन",
      child: "बच्चा",
      other: "परिवार के सदस्य",
    },
    authStatuses: {
      pending: "सत्यापन लंबित",
      authorized_self: "अधिकृत मरीज़",
      authorized_representative: "अधिकृत पारिवारिक प्रतिनिधि",
      authorized_guardian: "अधिकृत अभिभावक",
      authorized_returning: "सत्यापित पुनः आने वाले मरीज़",
      revoked: "अनुमति रद्द",
      declined: "अनुमति अस्वीकार",
    },
    followupStatuses: {
      awaiting_clarification: "स्पष्टीकरण / तैयारी प्रतीक्षित",
      scheduled: "निर्धारित",
      due: "अभी देय",
      booking_in_progress: "बुकिंग प्रगति पर",
      appointment_booked: "फॉलो-अप बुक हो गया",
      completed: "परामर्श पूर्ण",
      overdue: "समय समाप्त — कृपया जांचें",
      withdrawn: "वापस लिया गया",
      cancelled: "रद्द",
    },
    reminderConsents: {
      not_requested: "सेट नहीं",
      granted: "सक्रिय (इन-ऐप)",
      declined: "अस्वीकार",
      revoked: "बंद",
    },
  },
};

const KN_UI: PatientPortalUiCopy = {
  nav: {
    brandSubtitle: "ಸಂಭಾಷಣೆಯೊಂದಿಗೆ ಆರೋಗ್ಯ ಸೇವೆ · ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್",
    patientPortal: "ರೋಗಿ ಪೋರ್ಟಲ್",
    staffDashboard: "ಸಿಬ್ಬಂದಿ ಡ್ಯಾಶ್‌ಬೋರ್ಡ್",
    apiReady: "ರಿಸೆಪ್ಷನ್ ಸಿದ್ಧ",
    apiDegraded: "ಸೇವೆ ನಿಧಾನವಾಗಿದೆ",
    apiChecking: "ಸಂಪರ್ಕಿಸಲಾಗುತ್ತಿದೆ...",
    backendOffline: "ಆಫ್‌ಲೈನ್",
  },
  hero: {
    demoBadge: "ಪ್ರದರ್ಶನ ವ್ಯವಸ್ಥೆ ಮಾತ್ರ:",
    demoBody:
      "ದಯವಿಟ್ಟು ಕಾಲ್ಪನಿಕ ಡೆಮೊ ವಿವರಗಳನ್ನು ಮಾತ್ರ ನಮೂದಿಸಿ (ನಿಜವಾದ ವೈದ್ಯಕೀಯ ದಾಖಲೆಗಳಲ್ಲ). CareLoop AI ನೋಂದಣಿ ಮತ್ತು ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸಹಾಯಕ್ಕೆ ಮಾತ್ರ — ವೈದ್ಯಕೀಯ ರೋಗನಿರ್ಣಯಕ್ಕಲ್ಲ.",
    heading: "ಸ್ವಯಂಚಾಲಿತ ರೋಗಿ ಸ್ವಾಗತ ಮತ್ತು ಪರಿಶೀಲಿಸಿದ ಬುಕಿಂಗ್",
    subtitle:
      "ಸಮ್ಮತಿ ನೀಡಿ, ನಿಮ್ಮ ಭಾಷೆಯಲ್ಲಿ ವಿವರಗಳನ್ನು ಹಂಚಿಕೊಳ್ಳಿ, ಲಭ್ಯವಿರುವ ಸಮಯವನ್ನು (IST) ಆರಿಸಿ ಮತ್ತು ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಅನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ದೃಢೀಕರಿಸಿ.",
    quickBook: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಿ",
    quickRegister: "ಹೊಸ ರೋಗಿ ನೋಂದಣಿ",
    quickResume: "ಹಿಂದಿನ ಸೆಷನ್ ಮುಂದುವರಿಸಿ",
    quickHandoff: "ಸಿಬ್ಬಂದಿ ಸಹಾಯ",
    quickBookMsg: "ನನಗೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಬೇಕು",
    quickRegisterMsg: "ಹೊಸ ರೋಗಿ ನೋಂದಣಿ",
    quickHandoffMsg: "ನನಗೆ ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿಯ ಸಹಾಯ ಬೇಕು",
  },
  journey: {
    heading: "ನಿಮ್ಮ ಪ್ರಯಾಣದ ಸ್ಥಿತಿ",
    stepLabel: "ಪ್ರಸ್ತುತ ಹಂತ",
    consentLabel: "ಸಮ್ಮತಿ",
    consentValues: { pending: "ಬಾಕಿ ಇದೆ", granted: "ನೀಡಲಾಗಿದೆ", declined: "ನಿರಾಕರಿಸಲಾಗಿದೆ" },
    lockActive: "ಸುರಕ್ಷತಾ ಲಾಕ್ ಸಕ್ರಿಯ",
    handoffQueued: "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಸಾಲಿನಲ್ಲಿದೆ",
    steps: [
      { key: "CONSENT", label: "ಸಮ್ಮತಿ" },
      { key: "REGISTRATION", label: "ನೋಂದಣಿ" },
      { key: "DEPARTMENT_SELECTION", label: "ವಿಭಾಗ" },
      { key: "SLOT_SELECTION", label: "ಸಮಯ ಆಯ್ಕೆ" },
      { key: "VERIFIED_BOOKING", label: "ದೃಢೀಕೃತ ಬುಕಿಂಗ್" },
    ],
    stageNames: {
      NOT_STARTED: "ಪ್ರಾರಂಭಿಸಲು ಸಿದ್ಧ",
      GREETING: "ಸ್ವಾಗತ",
      CONSENT: "ಸಮ್ಮತಿ",
      REGISTRATION: "ನೋಂದಣಿ",
      REGISTRATION_CONFIRMATION: "ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ದೃಢೀಕರಿಸಿ",
      DEPARTMENT_SELECTION: "ವಿಭಾಗವನ್ನು ಆಯ್ಕೆಮಾಡಿ",
      SLOT_SELECTION: "ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಿ",
      BOOKING_CONFIRMATION: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಿ",
      VERIFIED_BOOKING: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲಾಗಿದೆ",
      ESCALATED: "ವೈದ್ಯಕೀಯ ಸುರಕ್ಷತಾ ಆದ್ಯತೆ",
      HANDOFF: "ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿ ಸಹಾಯ",
    },
    timelineHeading: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿನಂತಿಯ ಪ್ರಗತಿ",
    timelineSubtitle: "ನಿಮ್ಮ ಭೇಟಿಗಾಗಿ ಸುರಕ್ಷಿತವಾಗಿ ಉಳಿಸಲಾದ ಪರಿಶೀಲಿತ ಹಂತಗಳು",
    checkpointPrefix: "ಹಂತ",
    tracks: { booking: "ಬುಕಿಂಗ್", recovery: "ಪರಿಶೀಲನೆ", handoff: "ಸಹಾಯ" },
    refLabel: "ಉಲ್ಲೇಖ",
  },
  actions: {
    emptyTitle: "ಮಾರ್ಗದರ್ಶಿ ನಿಯಂತ್ರಣಗಳು",
    emptyBody:
      "ಸಮ್ಮತಿ ನೀಡಲು, ಡೆಮೊ ವಿವರಗಳನ್ನು ನಮೂದಿಸಲು ಮತ್ತು ಲಭ್ಯವಿರುವ ಸಮಯವನ್ನು ನೋಡಲು ಸಂಭಾಷಣೆ ಪ್ರಾರಂಭಿಸಿ ಅಥವಾ ಮೇಲಿನ ಬಟನ್‌ಗಳನ್ನು ಬಳಸಿ.",
    currentStepPrefix: "ಪ್ರಸ್ತುತ ಹಂತ",
    lockTitle: "ಸುರಕ್ಷತಾ ತಡೆ ಸಕ್ರಿಯವಾಗಿದೆ:",
    lockBody:
      "ಸುರಕ್ಷತೆಗಾಗಿ ಹೊಸ ನೋಂದಣಿ ಮತ್ತು ಬುಕಿಂಗ್ ತಾತ್ಕಾಲಿಕವಾಗಿ ನಿಲ್ಲಿಸಲಾಗಿದೆ. ಈಗಾಗಲೇ ದೃಢೀಕರಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸುರಕ್ಷಿತವಾಗಿದೆ.",
    unresolvedTitle: "ಪರಿಶೀಲನೆ ಪ್ರಗತಿಯಲ್ಲಿದೆ:",
    unresolvedBody:
      "ಹೊಸ ಬುಕಿಂಗ್ ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಕೆಳಗಿನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
    consentIntro:
      "ಡೆಮೊ ವಿವರಗಳನ್ನು ಉಳಿಸುವ ಮೊದಲು ಅಥವಾ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸಮಯವನ್ನು ಹುಡುಕುವ ಮೊದಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ ಸಮ್ಮತಿಯನ್ನು ದೃಢೀಕರಿಸಿ.",
    consentDeclinedNote:
      "ಸಮ್ಮತಿಯನ್ನು ನಿರಾಕರಿಸಲಾಗಿದೆ. ನೀವು ಒಪ್ಪುವವರೆಗೆ ನೋಂದಣಿ ಮತ್ತು ಬುಕಿಂಗ್ ಮುಂದುವರಿಯುವುದಿಲ್ಲ.",
    grantConsentBtn: "ನಾನು ಒಪ್ಪುತ್ತೇನೆ",
    declineConsentBtn: "ನಿರಾಕರಿಸಿ",
    grantConsentMsg: "ಹೌದು, ನಾನು ಒಪ್ಪುತ್ತೇನೆ",
    declineConsentMsg: "ಇಲ್ಲ, ನಾನು ಒಪ್ಪುವುದಿಲ್ಲ",
    regIntroPrefix: "ಚಾಟ್, ಧ್ವನಿ ಅಥವಾ ಕೆಳಗಿನ ಬಾಕ್ಸ್ ಮೂಲಕ ವಿವರ ನೀಡಿ. ಇನ್ನೂ ಅಗತ್ಯವಿರುವವು:",
    stillNeededLabel: "ಬಾಕಿ ವಿವರಗಳು",
    noneLabel: "ಪೂರ್ಣ",
    fullNameLabel: "ಪೂರ್ಣ ಹೆಸರು",
    fullNamePlaceholder: "ಉದಾ: ಅರ್ಜುನ್ ರಾವ್",
    dobLabel: "ಹುಟ್ಟಿದ ದಿನಾಂಕ (DD-MM-YYYY)",
    dobPlaceholder: "ಉದಾ: 08-04-2003",
    phoneLabel: "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ (10 ಅಂಕೆ ಅಥವಾ +91)",
    phonePlaceholder: "9900007722",
    emailLabel: "ಇಮೇಲ್ (ಐಚ್ಛಿಕ)",
    emailPlaceholder: "aarav.demo@example.invalid",
    submitRegBtn: "ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ",
    fieldLabels: {
      full_name: "ಪೂರ್ಣ ಹೆಸರು",
      dob: "ಹುಟ್ಟಿದ ದಿನಾಂಕ",
      phone: "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ",
      email: "ಇಮೇಲ್",
      consent: "ಸಮ್ಮತಿ",
      consent_version: "ಸಮ್ಮತಿ ಆವೃತ್ತಿ",
      specialty: "ವಿಭಾಗ",
      preferred_date_ist: "ಆದ್ಯತೆಯ ದಿನಾಂಕ",
      schedule_slot_id: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸಮಯ",
      reason: "ಭೇಟಿಯ ಕಾರಣ",
      explicit_confirmation: "ದೃಢೀಕರಣ",
    },
    confirmRegTitle: "ರೋಗಿಯ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ದೃಢೀಕರಿಸಿ",
    confirmBookTitle: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ದೃಢೀಕರಿಸಿ",
    patientLabel: "ರೋಗಿ",
    patientNameLabel: "ರೋಗಿಯ ಹೆಸರು",
    dobSummaryLabel: "ಹುಟ್ಟಿದ ದಿನಾಂಕ",
    phoneSummaryLabel: "ಮೊಬೈಲ್ ಸಂಖ್ಯೆ",
    emailSummaryLabel: "ಇಮೇಲ್",
    doctorLabel: "ವೈದ್ಯರು",
    departmentLabel: "ವಿಭಾಗ",
    clinicLabel: "ಕ್ಲಿನಿಕ್",
    dateTimeLabel: "ದಿನಾಂಕ ಮತ್ತು ಸಮಯ (IST)",
    visitReasonSummaryLabel: "ಭೇಟಿಯ ಕಾರಣ",
    confirmingBtn: "ದೃಢೀಕರಿಸಲಾಗುತ್ತಿದೆ...",
    confirmRegBtn: "ದೃಢೀಕರಿಸಿ",
    confirmBookBtn: "ದೃಢೀಕರಿಸಿ",
    editDetailsBtn: "ರದ್ದುಮಾಡಿ",
    confirmActionMsg: "ದೃಢೀಕರಿಸಿ",
    editActionMsg: "ರದ್ದುಮಾಡಿ ಮತ್ತು ವಿವರಗಳನ್ನು ಬದಲಾಯಿಸಿ",
    recoveredConfirmTitle: "ಬಾಕಿ ದೃಢೀಕರಣ ಮರುಸ್ಥಾಪನೆ",
    recoveredConfirmBody:
      "ಸುರಕ್ಷತೆಗಾಗಿ ಬ್ರೌಸರ್ ರೀಲೋಡ್ ಆದಾಗ ದೃಢೀಕರಣ ಟೋಕನ್ ಉಳಿಸಲಾಗುವುದಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ ಅಥವಾ ಸಮಯವನ್ನು ಮತ್ತೆ ಆಯ್ಕೆಮಾಡಿ.",
    checkOpStatusBtn: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಿ",
    browseSlotsAgainBtn: "ಸಮಯಗಳನ್ನು ಮತ್ತೆ ನೋಡಿ",
    browseSlotsMsgPrefix: "ಲಭ್ಯವಿರುವ ಸಮಯಗಳನ್ನು ತೋರಿಸಿ:",
    technicalDetailsSummary: "ತಾಂತ್ರಿಕ ವಿವರಗಳು",
    operationIdLabel: "ವಿನಂತಿ ಉಲ್ಲೇಖ",
    expiresLabel: "ದೃಢೀಕರಣ ಅವಧಿ",
    preferredDateLabel: "ಆದ್ಯತೆಯ ದಿನಾಂಕ (DD-MM-YYYY ಅಥವಾ ನಾಳೆ)",
    preferredDatePlaceholder: "ನಾಳೆ ಅಥವಾ DD-MM-YYYY",
    defaultPreferredDate: "ನಾಳೆ",
    visitReasonInputLabel: "ಭೇಟಿಯ ಕಾರಣ",
    defaultVisitReason: "ಸಾಮಾನ್ಯ ತಪಾಸಣೆ",
    deptGroupAria: "ಆಸ್ಪತ್ರೆಯ ವಿಭಾಗಗಳು",
    availableSlotsHeading: (count) => `ಲಭ್ಯವಿರುವ ಸಮಯಗಳು (${count} ಸ್ಲಾಟ್‌ಗಳು · IST)`,
    selectSlotBtn: "ಈ ಸಮಯವನ್ನು ಆರಿಸಿ",
    handoffTitle: "ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿ ಸಹಾಯ",
    handoffDeliveryStateLabel: "ಸ್ಥಿತಿ",
    handoffQueueLabel: "ಸಹಾಯ ವಿಭಾಗ",
    handoffDemoNote: "(ಡೆಮೊ ವಿಭಾಗ)",
    handoffTicketLabel: "ಸಹಾಯ ಉಲ್ಲೇಖ",
    selectDeptTurnMessage: (label, _canonical, dateText, reason) =>
      `ನನಗೆ ${label} ವಿಭಾಗದಲ್ಲಿ${dateText ? ` ${dateText}` : ""} ${reason} ಗಾಗಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು`,
    selectSlotTurnMessage: (slotLabel) => `ನಾನು ಆಯ್ಕೆ ಮಾಡಿದ ಸಮಯ: ${slotLabel}`,
  },
  receipt: {
    verifiedSeal: "ಪರಿಶೀಲಿಸಲಾಗಿದೆ",
    pendingSeal: "ಬಾಕಿ ಇದೆ",
    verifiedSubtitle: "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ.",
    reconciledSubtitle: "ನಿಮ್ಮ ಹಿಂದಿನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ.",
    pendingSubtitle: "ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಉಳಿಸಲಾಗಿದೆ; ಪರಿಶೀಲನೆ ನಡೆಯುತ್ತಿದೆ.",
    rejectedSubtitle: "ಈ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲಾಗಿಲ್ಲ.",
    appointmentRef: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಉಲ್ಲೇಖ",
    patient: "ರೋಗಿ",
    doctor: "ವೈದ್ಯರು",
    department: "ವಿಭಾಗ",
    clinic: "ಕ್ಲಿನಿಕ್",
    date: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದಿನಾಂಕ",
    timeIst: "ಸಮಯ (IST)",
    status: "ಸ್ಥಿತಿ",
    nextRecoveryCheck: "ಮುಂದಿನ ಪರಿಶೀಲನೆ",
    handoffTicket: "ಸಹಾಯ ಉಲ್ಲೇಖ",
    operationId: "ವಿನಂತಿ ಐಡಿ",
    reconcileBtn: "ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಿ",
    copyRefBtn: "ಉಲ್ಲೇಖ ಕಾಪಿ ಮಾಡಿ",
    copiedRefBtn: "ಕಾಪಿ ಆಗಿದೆ",
    printBtn: "ರಶೀದಿ ಪ್ರಿಂಟ್ ಮಾಡಿ",
  },
  emergency: {
    codePrefix: "ತುರ್ತು",
    lockPill: "ಸುರಕ್ಷತೆಗಾಗಿ ಬುಕಿಂಗ್ ನಿಲ್ಲಿಸಲಾಗಿದೆ",
    title: "ತಕ್ಷಣದ ವೈದ್ಯಕೀಯ ಸಹಾಯ ಮಾರ್ಗದರ್ಶನ",
    handoffStatus: "ಸಹಾಯ ಸ್ಥಿತಿ",
    queueLabel: "ಸಹಾಯ ವಿಭಾಗ",
    queueDemoNote: "(ಡೆಮೊ ವಿಭಾಗ — ನೇರ ಆಸ್ಪತ್ರೆ ಮೇಲ್ವಿಚಾರಣೆ ಅಲ್ಲ)",
    ticketRef: "ಸಹಾಯ ಉಲ್ಲೇಖ",
    unacknowledgedWarning: "ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಯಿಂದ ನೇರ ಅನುಮೋದನೆ ಇನ್ನೂ ಬಂದಿಲ್ಲ. ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ ನೇರವಾಗಿ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
    disclaimer: "CareLoop AI ಕೇವಲ ಪ್ರದರ್ಶನ ರಿಸೆಪ್ಷನ್ ಸಹಾಯಕವಾಗಿದೆ, ವೈದ್ಯಕೀಯ ರೋಗನಿರ್ಣಯ ಅಥವಾ ತುರ್ತು ಸೇವೆಯಲ್ಲ.",
  },
  session: {
    heading: "ಸೆಷನ್ ಮತ್ತು ಉಳಿಸಿದ ಪ್ರಗತಿ",
    resumeBtn: "ಹಿಂದಿನ ಸೆಷನ್ ತೆರೆಯಿರಿ",
    closeResumeBtn: "ಮುಚ್ಚಿ",
    existingIdLabel: "ಸೆಷನ್ ಐಡಿ",
    tokenLabel: "ಸೆಷನ್ ಕೀ",
    tokenPlaceholder: "ಸೆಷನ್ ಕೀ ನಮೂದಿಸಿ",
    authRecoverBtn: "ಸೆಷನ್ ಮರುಸ್ಥಾಪಿಸಿ",
    sessionIdLabel: "ಸೆಷನ್ ಉಲ್ಲೇಖ",
    stateLabel: "ಪ್ರಗತಿ",
    lastUpdateLabel: "ಉಳಿಸಿದ ಹಂತ",
    expiresLabel: "ಅವಧಿ",
    syncBtn: "ನವೀಕರಿಸಿ",
    loadLedgerBtn: "ಇತಿಹಾಸ ನೋಡಿ",
    clearBtn: "ಹೊಸ ಸೆಷನ್ ಪ್ರಾರಂಭಿಸಿ",
    clearBlockedTitle: "ಹೊಸ ಸೆಷನ್ ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು ಬಾಕಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ",
    clearTitle: "ಈ ಟ್ಯಾಬ್‌ನ ಸೆಷನ್ ತೆರವುಗೊಳಿಸಿ",
    unresolvedNote: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ. ಹೊಸದಾಗಿ ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು ಮೇಲೆ ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಿ.",
    lookupLabel: "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿನಂತಿ ಐಡಿ ಪರಿಶೀಲಿಸಿ",
    lookupPlaceholder: "ವಿನಂತಿ ಐಡಿ",
    checkBtn: "ಪರಿಶೀಲಿಸಿ",
    noActiveSession: "ಈ ಟ್ಯಾಬ್‌ನಲ್ಲಿ ಸಕ್ರಿಯ ಸೆಷನ್ ಇಲ್ಲ. ಪ್ರಾರಂಭಿಸಲು ಸಂದೇಶ ಕಳುಹಿಸಿ.",
    recentUpdatesTitle: "ಇತ್ತೀಚಿನ ಉಳಿಸಿದ ಚಟುವಟಿಕೆ",
    storageDisclaimer: "ಡೆಮೊ ಸೆಷನ್ ವಿವರಗಳನ್ನು ಈ ಬ್ರೌಸರ್ ಟ್ಯಾಬ್ ಮುಚ್ಚುವವರೆಗೆ ಮಾತ್ರ ಉಳಿಸಲಾಗುತ್ತದೆ.",
    activeFallback: "ಸಕ್ರಿಯ",
  },
  chat: {
    heading: "ರಿಸೆಪ್ಷನ್ ಸಂಭಾಷಣೆ",
    readyText: "ಸಹಾಯಕ್ಕೆ ಸಿದ್ಧ",
    processingText: "ಉತ್ತರ ಸಿದ್ಧವಾಗುತ್ತಿದೆ...",
    emptyPrompt: "ಕೆಳಗೆ ಸಂದೇಶ ಟೈಪ್ ಮಾಡಿ (ಉದಾ: \"ನನಗೆ ನಾಳೆ ಹೃದಯ ರೋಗ ವಿಭಾಗದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು\") ಅಥವಾ ಮೇಲಿನ ಬಟನ್ ಕ್ಲಿಕ್ ಮಾಡಿ.",
    patientAuthor: "ನೀವು",
    assistantAuthor: "CareLoop ರಿಸೆಪ್ಷನ್",
    systemAuthor: "ಸೂಚನೆ",
    inputPlaceholder: "ನಿಮ್ಮ ಸಂದೇಶವನ್ನು ಇಲ್ಲಿ ಟೈಪ್ ಮಾಡಿ ಅಥವಾ ಮಾತನಾಡಿ (ಕಳುಹಿಸುವ ಮೊದಲು ಪರಿಶೀಲಿಸಿ)...",
    inputAria: "ರೋಗಿಯ ಸಂದೇಶ",
    micBtn: "ಮಾತನಾಡಿ",
    stopMicBtn: "ಮೈಕ್ ನಿಲ್ಲಿಸಿ",
    micUnavailable: "ಮೈಕ್ ಲಭ್ಯವಿಲ್ಲ",
    sendBtn: "ಕಳುಹಿಸಿ",
    sendingBtn: "ಕಳುಹಿಸಲಾಗುತ್ತಿದೆ...",
    charCountSuffix: "/1000",
    channelVoice: "ಧ್ವನಿ",
    channelText: "ಪಠ್ಯ",
    voiceReviewHint: "ಕಳುಹಿಸುವ ಮೊದಲು ಪಠ್ಯವನ್ನು ಪರಿಶೀಲಿಸಿ ಅಥವಾ ತಿದ್ದಿ",
    textOnlyHint: "ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಧ್ವನಿ ಇನ್‌ಪುಟ್ ಲಭ್ಯವಿಲ್ಲ — ಟೈಪ್ ಮಾಡಿ ಕಳುಹಿಸಿ",
    requestNoticeTitle: "ಸೂಚನೆ:",
    retrySameBtn: "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ",
    advancedDiagnosticsTitle: "ಸುಧಾರಿತ ತಾಂತ್ರಿಕ ವಿವರಗಳು",
    advancedDiagnosticsEmpty: "ಇನ್ನೂ ಯಾವುದೇ ತಾಂತ್ರಿಕ ವಿವರ ದಾಖಲಾಗಿಲ್ಲ.",
    diagLastHttp: "ಕೊನೆಯ HTTP ಸ್ಥಿತಿ",
    diagWorkflowEnum: "ಆಂತರಿಕ ಹಂತ",
    diagEngineRoute: "ಪ್ರಕ್ರಿಯೆ ಮಾರ್ಗ",
    diagPendingOp: "ಆಪರೇಷನ್ ಉಲ್ಲೇಖ",
  },
  voice: {
    manualMode: "ಮ್ಯಾನುಯಲ್ ಧ್ವನಿ",
    smartMode: "ಹ್ಯಾಂಡ್ಸ್-ಫ್ರೀ ಸಂಭಾಷಣೆ",
    smartLockedTitle: "ಹ್ಯಾಂಡ್ಸ್-ಫ್ರೀ ಮೋಡ್‌ಗೆ ಮೊದಲು ಮೇಲೆ ಸಮ್ಮತಿ ನೀಡಿ",
    smartReadyTitle: "ಸಮ್ಮತಿಯ ನಂತರ ಸ್ವಯಂಚಾಲಿತ ಧ್ವನಿ ಸಂಭಾಷಣೆ",
    langSelectAria: "ಆದ್ಯತೆಯ ಭಾಷೆ",
    startConv: "ಧ್ವನಿ ಚಾಟ್ ಪ್ರಾರಂಭಿಸಿ",
    pauseConv: "ವಿರಾಮ",
    endConv: "ಮುಗಿಸಿ",
    startVoice: "ಮಾತನಾಡಿ",
    stopListening: "ಕೇಳುವುದನ್ನು ನಿಲ್ಲಿಸಿ",
    micUnavailable: "ಮೈಕ್ ಲಭ್ಯವಿಲ್ಲ",
    interruptSpeak: "ನಿಲ್ಲಿಸಿ ಮಾತನಾಡಿ",
    voiceOn: "ಧ್ವನಿ ಉತ್ತರ: ಆನ್",
    voiceOff: "ಧ್ವನಿ ಉತ್ತರ: ಆಫ್",
    stopSpeaking: "ಧ್ವನಿ ನಿಲ್ಲಿಸಿ",
    replay: "ಮತ್ತೆ ಕೇಳಿ",
    micLevel: "ಮೈಕ್ ಮಟ್ಟ",
    activity: "ಚಟುವಟಿಕೆ",
    speed: "ವೇಗ:",
    ttsEngine: "ಧ್ವನಿ:",
    ttsEngineAuto: "ನ್ಯೂರಲ್ + ಬ್ರೌಸರ್",
    ttsEngineBrowser: "ಬ್ರೌಸರ್ ಮಾತ್ರ",
    pauseGrace: "ವಿರಾಮ:",
    graceFast: "ವೇಗ",
    graceBalanced: "ಸಮತೋಲಿತ",
    gracePatient: "ನಿಧಾನ",
    showDiagnostics: "ಧ್ವನಿ ಡಯಾಗ್ನೋಸ್ಟಿಕ್ಸ್",
    hideDiagnostics: "ಡಯಾಗ್ನೋಸ್ಟಿಕ್ಸ್ ಮರೆಮಾಡಿ",
    smartConsentNote: "ಮೇಲೆ ಸಮ್ಮತಿ ನೀಡಿದ ನಂತರವೇ ಹ್ಯಾಂಡ್ಸ್-ಫ್ರೀ ಧ್ವನಿ ಪ್ರಾರಂಭವಾಗುತ್ತದೆ. ಅಲ್ಲಿಯವರೆಗೆ ಟೈಪ್ ಮಾಡಿ ಅಥವಾ 'ಮಾತನಾಡಿ' ಬಳಸಿ.",
    liveTranscript: "ಕೇಳಿಸಿದ್ದು:",
    listeningPrompt: (loc) => `${loc} ನಲ್ಲಿ ಕೇಳಲಾಗುತ್ತಿದೆ… ಸ್ಪಷ್ಟವಾಗಿ ಮಾತನಾಡಿ; ಕೆಳಗೆ ತಿದ್ದಬಹುದು.`,
    autoSubmitPrompt: "ನಿಮ್ಮ ಮಾತನ್ನು ಶೀಘ್ರದಲ್ಲೇ ಕಳುಹಿಸಲಾಗುತ್ತದೆ — ಕೆಳಗೆ ಪರಿಶೀಲಿಸಿ, ಈಗಲೇ ಕಳುಹಿಸಿ ಅಥವಾ ರದ್ದುಮಾಡಿ.",
    sendNow: "ಈಗಲೇ ಕಳುಹಿಸಿ",
    cancelEdit: "ತಿದ್ದಿ ಬರೆಯಿರಿ",
    voicePrivacyNote: "ಧ್ವನಿ ಗೌಪ್ಯತೆ: ಬ್ರೌಸರ್ ಧ್ವನಿ ಸೇವೆಯು ಬಾಹ್ಯ ಸೇವೆಯನ್ನು ಬಳಸಬಹುದು. ಯಾವುದೇ ಆಡಿಯೋ ಉಳಿಸಲಾಗುವುದಿಲ್ಲ ಮತ್ತು ದೃಢೀಕರಣಕ್ಕೆ ಬಟನ್ ಒತ್ತುವುದು ಕಡ್ಡಾಯ.",
    diagEngine: "ಸ್ಪೀಚ್ ಎಂಜಿನ್:",
    diagOnDevice: "ಆನ್-ಡಿವೈಸ್:",
    diagContinuous: "ನಿರಂತರ / ಸೂಚನೆ:",
    diagBrowserVoices: "ಬ್ರೌಸರ್ ಧ್ವನಿಗಳು:",
    diagNeuralTts: "TTS ಧ್ವನಿ:",
    diagMicStartup: "ಮೈಕ್ ಆರಂಭ:",
    diagFirstInterim: "ಮೊದಲ ಪಠ್ಯ:",
    diagFinalResult: "ಅಂತಿಮ ಫಲಿತಾಂಶ:",
    diagPauseWait: "ವಿರಾಮ ಕಾಯುವಿಕೆ:",
    diagBackendTurn: "ಸರ್ವರ್ ಸಮಯ:",
    diagTtsStartup: "ಧ್ವನಿ ಆರಂಭ:",
    diagTotalTurn: "ಒಟ್ಟು ಸಮಯ:",
    diagHonesty: "ಬ್ರೌಸರ್ performance.now() ನಿಂದ ಅಳೆಯಲಾಗಿದೆ; '—' ಎಂದರೆ ಆ ಹಂತ ನಡೆದಿಲ್ಲ.",
    states: {
      IDLE: "ಸಿದ್ಧ",
      STARTING: "ಮೈಕ್ ಪ್ರಾರಂಭವಾಗುತ್ತಿದೆ...",
      LISTENING: "ಕೇಳುತ್ತಿದೆ",
      HEARING_SPEECH: "ಮಾತು ಕೇಳುತ್ತಿದೆ...",
      FINALIZING: "ಸಿದ್ಧಪಡಿಸಲಾಗುತ್ತಿದೆ...",
      PROCESSING: "ಉತ್ತರ ಬರುತ್ತಿದೆ...",
      SPEAKING: "ಮಾತನಾಡುತ್ತಿದೆ...",
      WAITING_FOR_CONFIRMATION: "ಬಟನ್ ದೃಢೀಕರಣ ಬಾಕಿ",
      RECOVERY_PENDING: "ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ...",
      ERROR: "ಧ್ವನಿ ಲಭ್ಯವಿಲ್ಲ",
      STOPPED: "ನಿಲ್ಲಿಸಲಾಗಿದೆ",
    },
  },
  notices: {
    sessionStarted: "ಹೊಸ ರಿಸೆಪ್ಷನ್ ಸೆಷನ್ ಪ್ರಾರಂಭವಾಗಿದೆ.",
    sessionResumed: "ಉಳಿಸಿದ ಸೆಷನ್ ಮರುಸ್ಥಾಪಿಸಲಾಗಿದೆ.",
    manualRecovered: (stateName) => `ಹಿಂದಿನ ಸೆಷನ್ ಮರುಸ್ಥಾಪಿಸಲಾಗಿದೆ (${stateName}).`,
    tabHiddenPaused: "ಟ್ಯಾಬ್ ನಿಷ್ಕ್ರಿಯವಾಗಿದ್ದಾಗ ಧ್ವನಿ ಕೇಳುವುದನ್ನು ವಿರಾಮಗೊಳಿಸಲಾಗಿದೆ.",
    clearBlocked: "ಹೊಸ ಸೆಷನ್ ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಬಾಕಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
    smallAiFallback: "ಬ್ರೌಸರ್ ಧ್ವನಿಗೆ ಬದಲಾಯಿಸಲಾಗಿದೆ.",
    statusUpdated: (statusLabel) => `ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿ ನವೀಕರಿಸಲಾಗಿದೆ: ${statusLabel}.`,
    speechTooShort: "ಮಾತು ಅಸ್ಪಷ್ಟವಾಗಿದೆ ಅಥವಾ ತುಂಬಾ ಚಿಕ್ಕದಾಗಿದೆ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಹೇಳಿ ಅಥವಾ ಕೆಳಗೆ ಟೈಪ್ ಮಾಡಿ.",
    invalidDateClarify: "ಆ ಹುಟ್ಟಿದ ದಿನಾಂಕವನ್ನು ಪರಿಶೀಲಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು DD-MM-YYYY ನಮೂದಿಸಿ (ಉದಾ: 08-04-2003).",
    compactConfirmPrompt: (raw, suggestion) =>
      `"${raw}" ಕೇಳಿಸಿತು — ನಿಮ್ಮ ಉದ್ದೇಶ ${suggestion} ಆಗಿದೆಯೇ? ಕಳುಹಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಕೆಳಗೆ DD-MM-YYYY ನಲ್ಲಿ ಪರಿಶೀಲಿಸಿ ಅಥವಾ ತಿದ್ದಿ.`,
    compactAmbiguousPrompt: (raw, options) =>
      `"${raw}" ಒಂದಕ್ಕಿಂತ ಹೆಚ್ಚು ದಿನಾಂಕಗಳಿಗೆ (${options}) ಹೊಂದಿಕೆಯಾಗಬಹುದು. ಕಳುಹಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಕೆಳಗೆ DD-MM-YYYY ನಮೂದಿಸಿ.`,
    incompletePhone: (count) => `${count} ಅಂಕೆಗಳು ಮಾತ್ರ ಸಿಕ್ಕಿವೆ; ದಯವಿಟ್ಟು ಪೂರ್ಣ 10-ಅಂಕಿಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ಹೇಳಿ ಅಥವಾ ನಮೂದಿಸಿ.`,
    excessPhone: (count) => `${count} ಅಂಕೆಗಳು ಸಿಕ್ಕಿವೆ, ಇದು 10 ಅಂಕೆಗಳಿಗಿಂತ ಹೆಚ್ಚು. ದಯವಿಟ್ಟು ಕೆಳಗೆ ಸರಿಪಡಿಸಿ.`,
    uncertainPhone: "ಧ್ವನಿಯ ಅಂಕೆಗಳನ್ನು ಪರಿವರ್ತಿಸಲಾಗಿದೆ — ಕಳುಹಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಕೆಳಗೆ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
    recognizedPrefix: (raw) => `"${raw}" ಅನ್ನು ಪರಿಶೀಲನೆಗಾಗಿ ಸರಿಪಡಿಸಲಾಗಿದೆ.`,
    phoneFormHint: " ನೀವು ಮೇಲಿನ ಮೊಬೈಲ್ ಸಂಖ್ಯೆ ಬಾಕ್ಸ್‌ನಲ್ಲಿಯೂ ನೇರವಾಗಿ 10 ಅಂಕೆಗಳನ್ನು ನಮೂದಿಸಬಹುದು.",
    noTranscriptDetected:
      "ಈ ಸಾಧನದಲ್ಲಿ ಬ್ರೌಸರ್ ಧ್ವನಿ ಗುರುತಿಸುವಿಕೆಯಿಂದ ಯಾವುದೇ ಪಠ್ಯ ಬರಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಮಾತನಾಡಿ ಅಥವಾ ಕೆಳಗೆ ಟೈಪ್ ಮಾಡಿ.",
    speechNoMatch: "ಮಾತು ಸ್ಪಷ್ಟವಾಗಿ ಗುರುತಿಸಲಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾಗಿ ಹೇಳಿ ಅಥವಾ ಕೆಳಗೆ ಟೈಪ್ ಮಾಡಿ.",
    pulseSwitchedFallback:
      "Smallest.ai Pulse ಬ್ಯಾಕಪ್ ಧ್ವನಿ ಗುರುತಿಸುವಿಕೆಗೆ ಬದಲಾಯಿಸಲಾಗಿದೆ (ಆಡಿಯೋ ಉಳಿಸಲಾಗುವುದಿಲ್ಲ). ಮಾತನಾಡಿದ ನಂತರ ನಿಲ್ಲಿಸಿ ಒತ್ತಿ.",
    pulseRecordingActive:
      "Smallest.ai Pulse ಬ್ಯಾಕಪ್‌ನಲ್ಲಿ ಕೇಳಲಾಗುತ್ತಿದೆ (ಆಡಿಯೋ ಉಳಿಸಲಾಗುವುದಿಲ್ಲ). ಮುಗಿದ ಮೇಲೆ ನಿಲ್ಲಿಸಿ ಒತ್ತಿ.",
    pulseTranscribing: "Smallest.ai Pulse ಮೂಲಕ ಪಠ್ಯಕ್ಕೆ ಪರಿವರ್ತಿಸಲಾಗುತ್ತಿದೆ… ಕಳುಹಿಸುವ ಮೊದಲು ಪರಿಶೀಲಿಸಿ.",
    pulseConsentRequired:
      "ಬ್ರೌಸರ್ ಧ್ವನಿಯಿಂದ ಪಠ್ಯ ಸಿಗಲಿಲ್ಲ. ಬ್ಯಾಕಪ್ ಧ್ವನಿ ಬಳಸಲು ಮೊದಲು ಸಮ್ಮತಿ ನೀಡಿ ಅಥವಾ ಕೆಳಗೆ ಟೈಪ್ ಮಾಡಿ.",
    pulseErrorFallback:
      "ಬ್ಯಾಕಪ್ ಧ್ವನಿ ಗುರುತಿಸುವಿಕೆ ಈಗ ಪೂರ್ಣಗೊಳಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಕೆಳಗೆ ಟೈಪ್ ಮಾಡಿ.",
  },
  lifecycle: {
    currentlyBookingFor: "ಪ್ರಸ್ತುತ ಸೇವೆ ಪಡೆಯುತ್ತಿರುವವರು",
    relationshipLabel: "ಸಂಬಂಧ",
    authorizationLabel: "ಅನುಮತಿ ಸ್ಥಿತಿ",
    separateProfileNote: "ಪ್ರತ್ಯೇಕ ರೋಗಿ ಪ್ರೊಫೈಲ್ ಸಕ್ರಿಯ",
    unregisteredLabel: "ಹೊಸ ನೋಂದಣಿ (ಬಾಕಿ)",
    switchPatientBtn: "ರೋಗಿಯನ್ನು ಬದಲಿಸಿ / ಮರಳಿದ ರೋಗಿ",
    closeSwitcherBtn: "ಪ್ಯಾನೆಲ್ ಮುಚ್ಚಿ",
    newPatientModeBtn: "ನಾನು ಹೊಸ ರೋಗಿ",
    returningPatientModeBtn: "ಹಿಂದೆ ಬಂದಿರುವ ರೋಗಿ (ಕೋಡ್)",
    familyMemberModeBtn: "ಕುಟುಂಬದ ಸದಸ್ಯರಿಗೆ ಬುಕ್ ಮಾಡಿ",
    bookAnotherSelfBtn: "ನನಗಾಗಿ ಮತ್ತೊಂದು ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್",
    accessCodeLabel: "ಸಿಂಥೆಟಿಕ್ ಪ್ರವೇಶ ಕೋಡ್",
    accessCodePlaceholder: "ಉದಾ: CL-XXXX-XXXX-XXXX-XXXX",
    verifyReturningBtn: "ಪ್ರವೇಶ ಕೋಡ್ ಪರಿಶೀಲಿಸಿ",
    returningPrivacyNote: "ಗೌಪ್ಯತೆಗಾಗಿ ಫೋನ್ ಅಥವಾ ಹೆಸರಿನ ಮೂಲಕ ಹಳೆಯ ದಾಖಲೆಗಳನ್ನು ತೋರಿಸಲಾಗುವುದಿಲ್ಲ; ದಯವಿಟ್ಟು ನಿಮ್ಮ ಸಿಂಥೆಟಿಕ್ ಪ್ರವೇಶ ಕೋಡ್ ನಮೂದಿಸಿ.",
    selectRelationshipLabel: "ನಿಮ್ಮೊಂದಿಗಿನ ಸಂಬಂಧ",
    repConsentLabel: "ಈ ಕುಟುಂಬದ ಸದಸ್ಯರ ಪರವಾಗಿ ನೋಂದಾಯಿಸಲು ಮತ್ತು ಬುಕ್ ಮಾಡಲು ನನಗೆ ಅವರ ಅನುಮತಿ ಇದೆ ಎಂದು ದೃಢೀಕರಿಸುತ್ತೇನೆ.",
    guardianConsentLabel: "ಈ ಮಗುವಿನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಾಗಿ ಪೋಷಕರ ಅನುಮತಿಯನ್ನು ನಾನು ದೃಢೀಕರಿಸುತ್ತೇನೆ.",
    startFamilyNewBtn: "ಕುಟುಂಬದ ಸದಸ್ಯರ ಹೊಸ ನೋಂದಣಿ ಪ್ರಾರಂಭಿಸಿ",
    startFamilyReturningBtn: "ಕುಟುಂಬದ ಸದಸ್ಯರ ಕೋಡ್ ಪರಿಶೀಲಿಸಿ",
    postBookingTitle: "ನಿಮಗೆ ಇನ್ನು ಏನಾದರೂ ಸಹಾಯ ಬೇಕೇ?",
    postBookingSubtitle: "ಮುಂದುವರಿಯಲು ಕೆಳಗಿನ ಆಯ್ಕೆಯನ್ನು ಬಳಸಿ:",
    bookFollowupBtn: "ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಬುಕ್ ಮಾಡಿ",
    viewAppointmentsBtn: "ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳನ್ನು ನೋಡಿ",
    speakStaffBtn: "ಆಸ್ಪತ್ರೆ ಸಿಬ್ಬಂದಿಯೊಂದಿಗೆ ಮಾತನಾಡಿ",
    endConversationBtn: "ಸಂಭಾಷಣೆ ಮುಗಿಸಿ",
    endConversationMsg: "ಧನ್ಯವಾದ, ಇಷ್ಟೇ ಸಾಕು",
    verifiedAppointmentsTitle: "ಈ ಸಂಭಾಷಣೆಯಲ್ಲಿನ ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳು",
    verifiedAppointmentsEmpty: "ಈ ಸಂಭಾಷಣೆಯಲ್ಲಿ ಇನ್ನೂ ಯಾವುದೇ ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳು ದಾಖಲಾಗಿಲ್ಲ.",
    inboxTitle: "ಫಾಲೋ-ಅಪ್ ಮತ್ತು ಜ್ಞಾಪನೆ ಇನ್‌ಬಾಕ್ಸ್",
    unreadLabel: (count) => `${count} ಓದದಿರುವವು`,
    reminderConsentTitle: "ಜ್ಞಾಪನೆ ಸಮ್ಮತಿ ಮತ್ತು ಆದ್ಯತೆಗಳು",
    reminderConsentStatusLabel: "ಸ್ಥಿತಿ",
    grantRemindersBtn: "ಇನ್-ಆಪ್ ಜ್ಞಾಪನೆಗಳನ್ನು ಸಕ್ರಿಯಗೊಳಿಸಿ",
    declineRemindersBtn: "ಜ್ಞಾಪನೆಗಳು ಬೇಡ",
    revokeRemindersBtn: "ಜ್ಞಾಪನೆಗಳನ್ನು ನಿಲ್ಲಿಸಿ",
    snooze24hBtn: "ನಂತರ ನೆನಪಿಸಿ (24 ಗಂಟೆ)",
    inAppChannelNote: "ಇಲ್ಲಿ ನೈಜ ಇನ್-ಆಪ್ ಜ್ಞಾಪನೆಗಳು ಸಕ್ರಿಯವಾಗಿವೆ. ಪ್ರೋಟೋಟೈಪ್ ಮೋಡ್‌ನಲ್ಲಿ ಬಾಹ್ಯ SMS/WhatsApp ಕಳುಹಿಸಲಾಗುವುದಿಲ್ಲ.",
    recommendedDateLabel: "ಶಿಫಾರಸು ಮಾಡಿದ ದಿನಾಂಕ",
    followupStatusLabel: "ಫಾಲೋ-ಅಪ್ ಸ್ಥಿತಿ",
    bookFollowupActionBtn: "ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಬುಕ್ ಮಾಡಿ",
    notifyReadyBtn: "ನಾನು ಸಿದ್ಧ — ರಿಸೆಪ್ಷನ್‌ಗೆ ತಿಳಿಸಿ",
    markReadBtn: "ಓದಿದಂತೆ ಗುರುತಿಸಿ",
    noNotificationsYet: "ಇನ್ನೂ ಯಾವುದೇ ಇನ್-ಆಪ್ ಜ್ಞಾಪನೆಗಳಿಲ್ಲ.",
    syntheticPassBannerTitle: "ನಿಮ್ಮ ಸಿಂಥೆಟಿಕ್ ಪ್ರವೇಶ ಕೋಡ್ ಅನ್ನು ಸುರಕ್ಷಿತವಾಗಿಡಿ",
    syntheticPassBannerNote: "ಮುಂದೆ ಮರಳಿ ಪರಿಶೀಲನೆ ಅಥವಾ ಕುಟುಂಬ ಬುಕಿಂಗ್‌ಗಾಗಿ ಈ ಕೋಡ್ ಅನ್ನು ಉಳಿಸಿ:",
    relationships: {
      self: "ಸ್ವತಃ",
      mother: "ತಾಯಿ",
      father: "ತಂದೆ",
      spouse: "ಸಂಗಾತಿ",
      brother: "ಸಹೋದರ",
      sister: "ಸಹೋದರಿ",
      child: "ಮಗು",
      other: "ಕುಟುಂಬದ ಸದಸ್ಯರು",
    },
    authStatuses: {
      pending: "ಪರಿಶೀಲನೆ ಬಾಕಿ",
      authorized_self: "ಅಧಿಕೃತ ರೋಗಿ",
      authorized_representative: "ಅಧಿಕೃತ ಕುಟುಂಬ ಪ್ರತಿನಿಧಿ",
      authorized_guardian: "ಅಧಿಕೃತ ಪೋಷಕರು",
      authorized_returning: "ಪರಿಶೀಲಿಸಿದ ಮರಳಿದ ರೋಗಿ",
      revoked: "ಅನುಮತಿ ರದ್ದುಗೊಂಡಿದೆ",
      declined: "ಅನುಮತಿ ನಿರಾಕರಿಸಲಾಗಿದೆ",
    },
    followupStatuses: {
      awaiting_clarification: "ಸ್ಪಷ್ಟೀಕರಣ / ಸಿದ್ಧತೆ ಬಾಕಿ",
      scheduled: "ನಿಗದಿತ",
      due: "ಈಗ ಬಾಕಿ ಇದೆ",
      booking_in_progress: "ಬುಕಿಂಗ್ ಪ್ರಗತಿಯಲ್ಲಿದೆ",
      appointment_booked: "ಫಾಲೋ-ಅಪ್ ಬುಕ್ ಆಗಿದೆ",
      completed: "ಸಮಾಲೋಚನೆ ಪೂರ್ಣ",
      overdue: "ಅವಧಿ ಮೀರಿದೆ — ಪರಿಶೀಲಿಸಿ",
      withdrawn: "ಹಿಂಪಡೆಯಲಾಗಿದೆ",
      cancelled: "ರದ್ದು",
    },
    reminderConsents: {
      not_requested: "ಸೆಟ್ ಆಗಿಲ್ಲ",
      granted: "ಸಕ್ರಿಯ (ಇನ್-ಆಪ್)",
      declined: "ನಿರಾಕರಿಸಲಾಗಿದೆ",
      revoked: "ನಿಲ್ಲಿಸಲಾಗಿದೆ",
    },
  },
};

export function getUiCopy(locale: SpeechLocale = "en-IN"): PatientPortalUiCopy {
  if (locale === "hi-IN") return HI_UI;
  if (locale === "kn-IN") return KN_UI;
  return EN_UI;
}
