import type { SpeechLocale } from "./voiceController.ts";

interface ApiErrorLike {
  name?: string;
  status?: number;
  errorCode?: string;
  message?: string;
}

function asApiErrorLike(err: unknown): Required<Pick<ApiErrorLike, "status" | "errorCode" | "message">> | null {
  if (!err || typeof err !== "object") return null;
  const candidate = err as ApiErrorLike;
  if (typeof candidate.status === "number" && typeof candidate.errorCode === "string") {
    return {
      status: candidate.status,
      errorCode: candidate.errorCode,
      message: typeof candidate.message === "string" ? candidate.message : "Request failed.",
    };
  }
  return null;
}

export type TurnFailureKind =
  | "non_retryable_conflict"
  | "concurrent_conflict_recover"
  | "expired_confirmation"
  | "reconcile_and_retry"
  | "validation_or_auth";

export interface ClassifiedTurnFailure {
  kind: TurnFailureKind;
  status: number;
  errorCode: string;
  retryable: boolean;
  shouldRecoverSession: boolean;
  shouldReconcileOperation: boolean;
  clearPendingConfirmation: boolean;
  bannerMessage: string;
  transcriptMessage: string;
}

export function classifyTurnFailure(
  err: unknown,
  pendingOperationId?: string | null,
  locale: SpeechLocale = "en-IN",
): ClassifiedTurnFailure {
  const hi = locale === "hi-IN";
  const kn = locale === "kn-IN";
  const apiErr = asApiErrorLike(err);
  if (!apiErr) {
    const fallbackMsg =
      err instanceof Error
        ? err.message
        : hi
        ? "सर्वर से संपर्क करने में समस्या आई। कृपया पुनः प्रयास करें।"
        : kn
        ? "ಸರ್ವರ್‌ನೊಂದಿಗೆ ಸಂಪರ್ಕಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ."
        : "Unexpected error communicating with CareLoop AI backend.";
    return {
      kind: "validation_or_auth",
      status: 0,
      errorCode: "client_error",
      retryable: false,
      shouldRecoverSession: false,
      shouldReconcileOperation: false,
      clearPendingConfirmation: false,
      bannerMessage: fallbackMsg,
      transcriptMessage: hi
        ? `अनुरोध भेजा नहीं जा सका: ${fallbackMsg}`
        : kn
        ? `ವಿನಂತಿಯನ್ನು ಕಳುಹಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ: ${fallbackMsg}`
        : `Request could not be submitted: ${fallbackMsg}`,
    };
  }

  const { status, errorCode, message } = apiErr;

  if (status === 409 && errorCode === "idempotency_payload_mismatch") {
    return {
      kind: "non_retryable_conflict",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: hi
        ? "यह पुष्टि अनुरोध पहले के अनुरोध से अलग था। वर्तमान स्थिति सिंक की जा रही है।"
        : kn
        ? "ಈ ದೃಢೀಕರಣ ವಿನಂತಿಯು ಹಿಂದಿನ ವಿನಂತಿಯೊಂದಿಗೆ ಹೊಂದಿಕೆಯಾಗಲಿಲ್ಲ. ಪ್ರಸ್ತುತ ಸ್ಥಿತಿಯನ್ನು ಸಿಂಕ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
        : `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? "सत्र की वर्तमान स्थिति सिंक की जा रही है ताकि दोहरी बुकिंग न हो।"
        : kn
        ? "ದ್ವಿಗುಣ ಬುಕಿಂಗ್ ತಡೆಯಲು ಸೆಷನ್ ಸ್ಥಿತಿಯನ್ನು ಸಿಂಕ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
        : "HTTP 409 Conflict (idempotency_payload_mismatch): This confirmation request conflicted with an earlier Idempotency-Key. It was NOT retried automatically; syncing current session state.",
    };
  }

  if (status === 409 && errorCode === "concurrent_turn_conflict") {
    return {
      kind: "concurrent_conflict_recover",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: hi
        ? "सत्र में एक साथ दूसरा अपडेट हुआ। वर्तमान स्थिति पुनः लोड की जा रही है।"
        : kn
        ? "ಸೆಷನ್‌ನಲ್ಲಿ ಏಕಕಾಲದಲ್ಲಿ ಮತ್ತೊಂದು ಬದಲಾವಣೆಯಾಗಿದೆ. ಪ್ರಸ್ತುತ ಸ್ಥಿತಿಯನ್ನು ಮರುಲೋಡ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
        : `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? "आगे बढ़ने से पहले वर्तमान सत्र स्थिति सुरक्षित रूप से बहाल की जा रही है।"
        : kn
        ? "ಮುಂದುವರಿಯುವ ಮೊದಲು ಪ್ರಸ್ತುತ ಸೆಷನ್ ಸ್ಥಿತಿಯನ್ನು ಮರುಸ್ಥಾಪಿಸಲಾಗುತ್ತಿದೆ."
        : "HTTP 409 Conflict (concurrent_turn_conflict): Another update modified this session concurrently. Recovering current session state before continuing.",
    };
  }

  if (status === 410 || errorCode === "confirmation_expired") {
    return {
      kind: "expired_confirmation",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: false,
      clearPendingConfirmation: true,
      bannerMessage: hi
        ? "पुष्टि करने का समय समाप्त हो गया। कोई बुकिंग नहीं हुई — कृपया समय दोबारा चुनें।"
        : kn
        ? "ದೃಢೀಕರಣದ ಅವಧಿ ಮುಗಿದಿದೆ. ಯಾವುದೇ ಬುಕಿಂಗ್ ಆಗಿಲ್ಲ — ದಯವಿಟ್ಟು ಸಮಯವನ್ನು ಮತ್ತೆ ಆರಿಸಿ."
        : `HTTP ${status} (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? "पुष्टि समय सीमा समाप्त हो गई; कृपया नया उपलब्ध समय चुनें।"
        : kn
        ? "ದೃಢೀಕರಣ ಅವಧಿ ಮುಗಿದಿದೆ; ದಯವಿಟ್ಟು ಹೊಸ ಸಮಯವನ್ನು ಆರಿಸಿ."
        : "Confirmation expired (HTTP 410): This single-use confirmation token is no longer valid. No booking was committed; please select an appointment slot again.",
    };
  }

  if (status === 409 && errorCode === "confirmation_token_already_consumed") {
    return {
      kind: "expired_confirmation",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: true,
      bannerMessage: hi
        ? "यह पुष्टि पहले ही उपयोग हो चुकी है। वर्तमान स्थिति जांची जा रही है।"
        : kn
        ? "ಈ ದೃಢೀಕರಣವನ್ನು ಈಗಾಗಲೇ ಬಳಸಲಾಗಿದೆ. ಪ್ರಸ್ತುತ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ."
        : `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? "आगे बढ़ने से पहले सत्र और अपॉइंटमेंट स्थिति जांची जा रही है।"
        : kn
        ? "ಮುಂದುವರಿಯುವ ಮೊದಲು ಸೆಷನ್ ಮತ್ತು ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ."
        : "Confirmation token already consumed (HTTP 409): Checking session and operation status before proceeding.",
    };
  }

  if (status === 409) {
    return {
      kind: "non_retryable_conflict",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: hi
        ? `अनुरोध टकराव (${errorCode === "duplicate_identity_protected" ? "समान प्रोफ़ाइल पहले से मौजूद है" : message})`
        : kn
        ? `ವಿನಂತಿ ವ್ಯತ್ಯಾಸ (${errorCode === "duplicate_identity_protected" ? "ಒಂದೇ ರೀತಿಯ ಪ್ರೊಫೈಲ್ ಈಗಾಗಲೇ ಇದೆ" : message})`
        : `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? "सत्र स्थिति सिंक की जा रही है।"
        : kn
        ? "ಸೆಷನ್ ಸ್ಥಿತಿಯನ್ನು ಸಿಂಕ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
        : `Request conflict (HTTP 409 · ${errorCode}): ${message}`,
    };
  }

  if (status === 0 || status >= 500) {
    return {
      kind: "reconcile_and_retry",
      status,
      errorCode,
      retryable: true,
      shouldRecoverSession: false,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: hi
        ? "नेटवर्क या सर्वर से संपर्क अस्थायी रूप से टूट गया। आपका अनुरोध सुरक्षित है — पहले स्थिति जांचें या पुनः प्रयास करें।"
        : kn
        ? "ನೆಟ್‌ವರ್ಕ್ ಅಥವಾ ಸರ್ವರ್ ಸಂಪರ್ಕ ತಾತ್ಕಾಲಿಕವಾಗಿ ಕಡಿತಗೊಂಡಿದೆ. ನಿಮ್ಮ ವಿನಂತಿ ಸುರಕ್ಷಿತವಾಗಿದೆ — ಮೊದಲು ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಿ ಅಥವಾ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ."
        : `HTTP ${status || "NET"} (${errorCode}): ${message}`,
      transcriptMessage: hi
        ? pendingOperationId
          ? "दोबारा प्रयास करने से पहले कृपया मौजूदा अपॉइंटमेंट की स्थिति जांचें।"
          : "आप यही अनुरोध सुरक्षित रूप से पुनः भेज सकते हैं।"
        : kn
        ? pendingOperationId
          ? "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸುವ ಮೊದಲು ದಯವಿಟ್ಟು ಅಸ್ತಿತ್ವದಲ್ಲಿರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ."
          : "ನೀವು ಇದೇ ವಿನಂತಿಯನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ಮತ್ತೆ ಕಳುಹಿಸಬಹುದು."
        : `Network or server uncertainty (HTTP ${status || "NET"}): Original Idempotency-Key preserved. ${
            pendingOperationId
              ? "Reconcile the existing operation status first before retrying."
              : "You may safely retry this exact request."
          }`,
    };
  }

  if (status === 401) {
    return {
      kind: "validation_or_auth",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: false,
      shouldReconcileOperation: false,
      clearPendingConfirmation: true,
      bannerMessage: hi
        ? "आपका सत्र समाप्त हो गया है या अमान्य है। जारी रखने के लिए कृपया नया सत्र शुरू करें।"
        : kn
        ? "ನಿಮ್ಮ ಸೆಷನ್ ಅವಧಿ ಮುಗಿದಿದೆ ಅಥವಾ ಅಮಾನ್ಯವಾಗಿದೆ. ಮುಂದುವರಿಯಲು ದಯವಿಟ್ಟು ಹೊಸ ಸೆಷನ್ ಪ್ರಾರಂಭಿಸಿ."
        : "Your session has expired or is no longer authorized. Please start a new session to continue.",
      transcriptMessage: hi
        ? "सत्र समाप्त हो गया — पुराना नियंत्रण साफ़ किया गया है। नया सत्र शुरू करें।"
        : kn
        ? "ಸೆಷನ್ ಅವಧಿ ಮುಗಿದಿದೆ — ಹಳೆಯ ನಿಯಂತ್ರಣಗಳನ್ನು ತೆರವುಗೊಳಿಸಲಾಗಿದೆ. ಹೊಸ ಸೆಷನ್ ಪ್ರಾರಂಭಿಸಿ."
        : "Session expired — stale controls were cleared. Start a new session to continue.",
    };
  }

  if (status === 403) {
    const needsConsent = errorCode === "consent_required";
    const needsReg =
      errorCode === "registration_required" || errorCode === "patient_consent_or_synthetic_invalid";
    return {
      kind: "validation_or_auth",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: false,
      clearPendingConfirmation: true,
      bannerMessage: needsConsent
        ? hi
          ? "आगे बढ़ने से पहले कृपया सहमति दें।"
          : kn
          ? "ಮುಂದುವರಿಯುವ ಮೊದಲು ದಯವಿಟ್ಟು ಸಮ್ಮತಿ ನೀಡಿ."
          : "Please grant consent before continuing."
        : needsReg
        ? hi
          ? "बुकिंग से पहले रोगी पंजीकरण पूरा करना आवश्यक है। स्थिति सिंक की जा रही है।"
          : kn
          ? "ಬುಕಿಂಗ್ ಮಾಡುವ ಮೊದಲು ರೋಗಿ ನೋಂದಣಿ ಪೂರ್ಣಗೊಳಿಸಬೇಕು. ಸ್ಥಿತಿಯನ್ನು ಸಿಂಕ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
          : "Please complete patient registration before selecting an appointment slot. Syncing current step."
        : hi
        ? message
        : kn
        ? message
        : `HTTP ${status} (${errorCode}): ${message}`,
      transcriptMessage: needsReg
        ? hi
          ? "पंजीकरण अभी पूरा नहीं हुआ है — वर्तमान चरण सिंक किया जा रहा है।"
          : kn
          ? "ನೋಂದಣಿ ಇನ್ನೂ ಪೂರ್ಣಗೊಂಡಿಲ್ಲ — ಪ್ರಸ್ತುತ ಹಂತವನ್ನು ಸಿಂಕ್ ಮಾಡಲಾಗುತ್ತಿದೆ."
          : "Registration is required before slot selection — syncing workflow step."
        : message,
    };
  }

  return {
    kind: "validation_or_auth",
    status,
    errorCode,
    retryable: false,
    shouldRecoverSession: false,
    shouldReconcileOperation: false,
    clearPendingConfirmation: false,
    bannerMessage: hi ? message : kn ? message : `HTTP ${status} (${errorCode}): ${message}`,
    transcriptMessage: hi || kn ? message : `Request notice (HTTP ${status} · ${errorCode}): ${message}`,
  };
}
