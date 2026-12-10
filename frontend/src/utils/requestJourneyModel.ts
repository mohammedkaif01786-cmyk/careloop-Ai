import type {
  BookingOperationResponse,
  ConversationTurnResponse,
  HandoffTicketResult,
  LedgerEventSummary,
  PendingConfirmationPayload,
  SessionStatusResponse,
} from "../types/api";

import { localizeHandoffQueueName } from "./i18n.ts";
import type { SpeechLocale } from "./voiceController.ts";

export type JourneyStageStatus = "completed" | "active" | "pending" | "attention";

export interface JourneyTimelineStage {
  id: string;
  track: "booking" | "recovery" | "handoff";
  title: string;
  detail: string;
  status: JourneyStageStatus;
  timestampIso?: string | null;
  referenceId?: string | null;
}

export function formatIstTimeOnly(isoString?: string | null): string {
  if (!isoString) return "";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return "";
  return (
    new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    })
      .format(parsed)
      .toUpperCase() + " IST"
  );
}

export function formatIstDateAndTime(isoString?: string | null): { date: string; time: string } {
  if (!isoString) return { date: "—", time: "—" };
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return { date: isoString, time: "IST" };
  }
  const date = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  })
    .format(parsed)
    .replace(/\//g, "-");
  return { date, time: formatIstTimeOnly(isoString) };
}

export function formatIstTimestamp(iso?: string | null): string | null {
  if (!iso) return null;
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return null;
  const { date, time } = formatIstDateAndTime(iso);
  return `${date} · ${time}`;
}

function findLedgerTimestamp(events: LedgerEventSummary[], types: string[]): string | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    if (types.includes(events[i].event_type)) {
      return events[i].created_at;
    }
  }
  return null;
}

export function buildRequestJourneyStages(params: {
  sessionId: string | null;
  sessionStatus: SessionStatusResponse | null;
  lastResponse: ConversationTurnResponse | null;
  pendingConfirmation: PendingConfirmationPayload | null;
  bookingResult: BookingOperationResponse | null;
  handoffResult: HandoffTicketResult | null;
  recentEvents?: LedgerEventSummary[];
  locale?: SpeechLocale;
}): JourneyTimelineStage[] {
  const {
    sessionId,
    sessionStatus,
    lastResponse,
    pendingConfirmation,
    bookingResult,
    handoffResult,
    recentEvents = [],
    locale = "en-IN",
  } = params;

  if (!sessionId) {
    return [];
  }

  const hi = locale === "hi-IN";
  const kn = locale === "kn-IN";

  const stages: JourneyTimelineStage[] = [];
  const consentGranted =
    lastResponse?.session_state.consent_status === "granted" ||
    sessionStatus?.consent_status === "granted";
  const patientId =
    lastResponse?.session_state.patient_id ?? sessionStatus?.patient_id ?? null;
  const collected =
    lastResponse?.collected_fields ?? sessionStatus?.collected_slots ?? {};

  // 1. Consent recorded
  stages.push({
    id: "consent",
    track: "booking",
    title: hi ? "सहमति दर्ज" : kn ? "ಸಮ್ಮತಿ ದಾಖಲಾಗಿದೆ" : "Consent Recorded",
    detail: consentGranted
      ? hi
        ? "डेमो पंजीकरण व बुकिंग के लिए आपकी सहमति दर्ज है।"
        : kn
        ? "ಡೆಮೊ ನೋಂದಣಿ ಮತ್ತು ಬುಕಿಂಗ್‌ಗೆ ನಿಮ್ಮ ಸಮ್ಮತಿ ದಾಖಲಾಗಿದೆ."
        : "Explicit consent recorded."
      : hi
      ? "आगे बढ़ने के लिए कृपया सहमति दें।"
      : kn
      ? "ಮುಂದುವರಿಯಲು ದಯವಿಟ್ಟು ಸಮ್ಮತಿ ನೀಡಿ."
      : "Awaiting explicit demonstration consent.",
    status: consentGranted ? "completed" : "active",
    timestampIso:
      sessionStatus?.consent_granted_at ??
      findLedgerTimestamp(recentEvents, ["consent_granted"]),
  });

  // 2. Registration completed
  const regPending = pendingConfirmation?.action_type === "register_patient";
  stages.push({
    id: "registration",
    track: "booking",
    title: hi ? "पंजीकरण सत्यापित" : kn ? "ನೋಂದಣಿ ಪರಿಶೀಲಿಸಲಾಗಿದೆ" : "Registration Verified",
    detail: patientId
      ? hi
        ? "रोगी प्रोफ़ाइल सुरक्षित रूप से सत्यापित हो चुकी है।"
        : kn
        ? "ರೋಗಿಯ ವಿವರಗಳನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ಪರಿಶೀಲಿಸಲಾಗಿದೆ."
        : "Patient record verified in database."
      : regPending
      ? hi
        ? "विवरण तैयार हैं — आगे बढ़ने के लिए पुष्टि करें दबाएं।"
        : kn
        ? "ವಿವರಗಳು ಸಿದ್ಧವಾಗಿವೆ — ದೃಢೀಕರಿಸಿ ಒತ್ತಿರಿ."
        : "Details ready — click Confirm to save registration."
      : hi
      ? "पूरा नाम, जन्म तिथि (DD-MM-YYYY) और 10-अंकों का मोबाइल नंबर आवश्यक है।"
      : kn
      ? "ಪೂರ್ಣ ಹೆಸರು, ಹುಟ್ಟಿದ ದಿನಾಂಕ (DD-MM-YYYY) ಮತ್ತು 10-ಅಂಕಿಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆ ಅಗತ್ಯವಿದೆ."
      : "Full name, DD-MM-YYYY date of birth, and 10-digit mobile number required.",
    status: patientId ? "completed" : regPending || consentGranted ? "active" : "pending",
    timestampIso: findLedgerTimestamp(recentEvents, ["patient_registered", "patient_registration_verified"]),
    referenceId: patientId,
  });

  // 3. Appointment selection & explicit confirmation
  const hasSlot = Boolean(collected.schedule_slot_id || bookingResult?.schedule_slot_id);
  const bookingConfirmPending = pendingConfirmation?.action_type === "book_appointment";
  const bookingVerified = Boolean(
    bookingResult?.verified_post_commit &&
      bookingResult.status === "verified" &&
      bookingResult.appointment_id,
  );

  stages.push({
    id: "slot_confirm",
    track: "booking",
    title: hi
      ? "समय चयन और पुष्टि"
      : kn
      ? "ಸಮಯ ಆಯ್ಕೆ ಮತ್ತು ದೃಢೀಕರಣ"
      : "Slot Selection & Explicit Confirmation",
    detail: bookingResult
      ? hi
        ? "रोगी ने बुकिंग की पुष्टि की।"
        : kn
        ? "ರೋಗಿಯು ಬುಕಿಂಗ್ ಅನ್ನು ದೃಢೀಕರಿಸಿದ್ದಾರೆ."
        : "Patient confirmed booking intent cleanly."
      : bookingConfirmPending
      ? hi
        ? "समय चुना गया — अंतिम पुष्टि बटन दबाएं।"
        : kn
        ? "ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಲಾಗಿದೆ — ಅಂತಿಮ ದೃಢೀಕರಣಕ್ಕಾಗಿ ಒತ್ತಿರಿ."
        : "Slot selected — waiting for explicit button confirmation."
      : hasSlot
      ? hi
        ? "अपॉइंटमेंट समय चुना गया।"
        : kn
        ? "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸಮಯ ಆಯ್ಕೆಯಾಗಿದೆ."
        : "Schedule slot selected."
      : hi
      ? "विभाग और उपलब्ध समय (IST) चुनें।"
      : kn
      ? "ವಿಭಾಗ ಮತ್ತು ಲಭ್ಯವಿರುವ ಸಮಯವನ್ನು (IST) ಆರಿಸಿ."
      : "Choose department and open Asia/Kolkata slot.",
    status: bookingResult || bookingVerified
      ? "completed"
      : bookingConfirmPending || (patientId && !handoffResult)
      ? "active"
      : "pending",
    timestampIso: findLedgerTimestamp(recentEvents, ["booking_intent_persisted", "booking_confirmed"]),
    referenceId: bookingResult?.operation_id ?? pendingConfirmation?.operation_id ?? null,
  });

  // 4. Recovery sub-track when an interruption / async recovery occurred
  if (
    bookingResult &&
    (bookingResult.recovery_pending ||
      bookingResult.status === "unknown" ||
      bookingResult.status === "committed_unverified" ||
      bookingResult.status === "intent_persisted" ||
      bookingResult.recovery_status === "recovered" ||
      bookingResult.recovery_status === "escalated" ||
      (bookingResult.recovery_attempts ?? 0) > 0)
  ) {
    const recStatus = bookingResult.recovery_status ?? "pending";
    const escalated = Boolean(bookingResult.requires_staff_escalation || recStatus === "escalated");
    const recovered = bookingVerified || recStatus === "recovered";

    stages.push({
      id: "recovery_accepted",
      track: "recovery",
      title: hi ? "अनुरोध सुरक्षित रूप से दर्ज" : kn ? "ವಿನಂತಿ ಸುರಕ್ಷಿತವಾಗಿ ದಾಖಲಾಗಿದೆ" : "Request Durably Accepted",
      detail: hi
        ? "बुकिंग पुष्टि अनुरोध सुरक्षित रूप से सहेजा गया है।"
        : kn
        ? "ಬುಕಿಂಗ್ ದೃಢೀಕರಣ ವಿನಂತಿಯನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ಉಳಿಸಲಾಗಿದೆ."
        : "Booking confirmation persisted in PostgreSQL Recovery Ledger.",
      status: "completed",
      referenceId: bookingResult.operation_id,
      timestampIso: findLedgerTimestamp(recentEvents, ["booking_intent_persisted"]),
    });

    stages.push({
      id: "recovery_worker",
      track: "recovery",
      title: recovered
        ? hi
          ? "सत्यापन पूर्ण"
          : kn
          ? "ಮರುಪರಿಶೀಲನೆ ಪೂರ್ಣ"
          : "Autonomous Recovery Verified"
        : escalated
        ? hi
          ? "स्टाफ समीक्षा के लिए भेजा गया"
          : kn
          ? "ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲನೆಗೆ ಕಳುಹಿಸಲಾಗಿದೆ"
          : "Recovery Escalated to Staff"
        : recStatus === "in_progress"
        ? hi
          ? "जांच जारी है"
          : kn
          ? "ಪರಿಶೀಲನೆ ಪ್ರಗತಿಯಲ್ಲಿದೆ"
          : "Recovery Attempted / In Progress"
        : hi
        ? "पृष्ठभूमि जांच निर्धारित"
        : kn
        ? "ಹಿನ್ನೆಲೆ ಪರಿಶೀಲನೆ ನಿಗದಿಯಾಗಿದೆ"
        : "Verification Pending / Recovery Scheduled",
      detail: recovered
        ? hi
          ? `${bookingResult.recovery_attempts ?? 0} स्वचालित जांच के बाद अपॉइंटमेंट सत्यापित हुआ।`
          : kn
          ? `${bookingResult.recovery_attempts ?? 0} ಪರಿಶೀಲನೆಗಳ ನಂತರ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕೃತಗೊಂಡಿದೆ.`
          : `Original appointment independently verified after ${bookingResult.recovery_attempts ?? 0} worker check(s).`
        : escalated
        ? hi
          ? "स्वचालित जांच के बाद मानवीय स्टाफ समीक्षा के लिए भेजा गया।"
          : kn
          ? "ಪರಿಶೀಲನೆಯ ನಂತರ ಸಿಬ್ಬಂದಿ ಸಹಾಯಕ್ಕೆ ಕಳುಹಿಸಲಾಗಿದೆ."
          : `Bounded recovery halted (${bookingResult.escalation_reason ?? "requires human review"}).`
        : hi
        ? "बिना दोबारा बुकिंग किए मूल अनुरोध की जांच की जा रही है।"
        : kn
        ? "ಮತ್ತೆ ಬುಕ್ ಮಾಡದೆ ಮೂಲ ವಿನಂತಿಯನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ."
        : "Autonomous recovery checks original operation without creating duplicate bookings.",
      status: recovered ? "completed" : escalated ? "attention" : "active",
      referenceId: bookingResult.operation_id,
      timestampIso: findLedgerTimestamp(recentEvents, [
        "booking_recovered_verified",
        "booking_reconciled_verified",
        "booking_recovery_escalated",
      ]),
    });
  }

  // 5. Verified Booking Outcome (strictly independent of handoff resolution!)
  stages.push({
    id: "verified_booking",
    track: "booking",
    title: hi
      ? "सत्यापित अपॉइंटमेंट और रसीद"
      : kn
      ? "ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಮತ್ತು ರಶೀದಿ"
      : "Database Verification & Receipt",
    detail: bookingVerified
      ? hi
        ? "आपका अपॉइंटमेंट डेटाबेस से सत्यापित होकर पक्का हो गया है।"
        : kn
        ? "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಡೇಟಾಬೇಸ್‌ನಿಂದ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ."
        : "Confirmed appointment independently read back from PostgreSQL."
      : bookingResult?.requires_staff_escalation
      ? hi
        ? "स्वचालित पुष्टि नहीं हो सकी — स्टाफ सहायता के लिए भेजा गया।"
        : kn
        ? "ಸ್ವಯಂಚಾಲಿತ ದೃಢೀಕರಣವಾಗಲಿಲ್ಲ — ಸಿಬ್ಬಂದಿ ಸಹಾಯಕ್ಕೆ ಕಳುಹಿಸಲಾಗಿದೆ."
        : "Not verified automatically — escalated for staff assistance."
      : hi
      ? "डेटाबेस सत्यापन पूरा होने पर ही अपॉइंटमेंट पक्का माना जाता है।"
      : kn
      ? "ಡೇಟಾಬೇಸ್ ಪರಿಶೀಲನೆ ಪೂರ್ಣಗೊಂಡ ನಂತರವೇ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಡುತ್ತದೆ."
      : "No appointment is claimed confirmed until independent database read-back succeeds.",
    status: bookingVerified
      ? "completed"
      : bookingResult?.requires_staff_escalation
      ? "attention"
      : bookingResult
      ? "active"
      : "pending",
    referenceId: bookingVerified ? bookingResult?.appointment_id : null,
    timestampIso: bookingVerified
      ? findLedgerTimestamp(recentEvents, [
          "booking_verified",
          "booking_reconciled_verified",
          "booking_recovered_verified",
        ])
      : null,
  });

  // 6. Handoff sub-track (strictly separated from verified booking state!)
  if (handoffResult) {
    const tStatus = handoffResult.ticket_status ?? (handoffResult.persisted ? "open" : null);
    const acked = tStatus === "acknowledged" || tStatus === "in_progress" || tStatus === "resolved";
    const inProg = tStatus === "in_progress" || tStatus === "resolved";
    const resolved = tStatus === "resolved";
    const queueDisplay = localizeHandoffQueueName(handoffResult.destination_queue, locale);

    stages.push({
      id: "handoff_created",
      track: "handoff",
      title: handoffResult.persisted
        ? hi
          ? "सहायता अनुरोध दर्ज"
          : kn
          ? "ಸಹಾಯ ವಿನಂತಿ ದಾಖಲಾಗಿದೆ"
          : "Durable Handoff Created"
        : hi
        ? "सहायता अनुरोध सहेजा नहीं जा सका"
        : kn
        ? "ಸಹಾಯ ವಿನಂತಿ ಉಳಿಸಲು ವಿಫಲವಾಗಿದೆ"
        : "Handoff Persistence Failed",
      detail: handoffResult.persisted
        ? hi
          ? `${queueDisplay} कतार में सहेजा गया।`
          : kn
          ? `${queueDisplay} ಸಾಲಿನಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ.`
          : `Queued to ${queueDisplay} (demo label).`
        : hi
        ? "सहायता अनुरोध सहेजा नहीं जा सका; आपातकाल में 112 पर कॉल करें।"
        : kn
        ? "ಸಹಾಯ ವಿನಂತಿ ಉಳಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ; ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ."
        : "Could not persist handoff ticket; call 112 in emergencies.",
      status: handoffResult.persisted ? "completed" : "attention",
      referenceId: handoffResult.ticket_id ?? null,
    });

    if (handoffResult.persisted) {
      stages.push({
        id: "handoff_ack",
        track: "handoff",
        title: acked
          ? hi
            ? "स्टाफ द्वारा स्वीकार किया गया"
            : kn
            ? "ಸಿಬ್ಬಂದಿ ಸ್ವೀಕರಿಸಿದ್ದಾರೆ"
            : "Staff Acknowledged"
          : hi
          ? "स्टाफ स्वीकृति प्रतीक्षित"
          : kn
          ? "ಸಿಬ್ಬಂದಿ ಅನುಮೋದನೆ ಬಾಕಿ ಇದೆ"
          : "Awaiting Staff Acknowledgement",
        detail: acked
          ? hi
            ? "अधिकृत स्टाफ सदस्य ने जिम्मेदारी ली है।"
            : kn
            ? "ಅಧಿಕೃತ ಸಿಬ್ಬಂದಿ ವಿನಂತಿಯನ್ನು ಸ್ವೀಕರಿಸಿದ್ದಾರೆ."
            : "Authorized staff claimed responsibility."
          : hi
          ? "रिसेप्शनिस्ट या सुपरवाइज़र की स्वीकृति प्रतीक्षित है।"
          : kn
          ? "ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಅಥವಾ ಮೇಲ್ವಿಚಾರಕರ ಅನುಮೋದನೆಗಾಗಿ ಕಾಯಲಾಗುತ್ತಿದೆ."
          : "Waiting for receptionist or supervisor acknowledgement.",
        status: acked ? "completed" : "active",
        timestampIso:
          handoffResult.acknowledged_at ??
          findLedgerTimestamp(recentEvents, ["handoff_acknowledged"]),
      });
      stages.push({
        id: "handoff_resolve",
        track: "handoff",
        title: resolved
          ? hi
            ? "सहायता पूर्ण"
            : kn
            ? "ಸಹಾಯ ಪೂರ್ಣಗೊಂಡಿದೆ"
            : "Handoff Resolved"
          : inProg
          ? hi
            ? "स्टाफ सहायता जारी है"
            : kn
            ? "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಪ್ರಗತಿಯಲ್ಲಿದೆ"
            : "Staff Handling In Progress"
          : hi
          ? "समीक्षा प्रतीक्षित"
          : kn
          ? "ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ"
          : "Pending Resolution",
        detail: resolved
          ? hi
            ? "स्टाफ ने इस सहायता अनुरोध को पूर्ण चिह्नित किया।"
            : kn
            ? "ಸಿಬ್ಬಂದಿ ಈ ಸಹಾಯ ವಿನಂತಿಯನ್ನು ಪೂರ್ಣಗೊಳಿಸಿದ್ದಾರೆ."
            : "Staff marked the handoff closed (separate from appointment verification)."
          : inProg
          ? hi
            ? "स्टाफ द्वारा सहायता चल रही है।"
            : kn
            ? "ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಸಕ್ರಿಯವಾಗಿದೆ."
            : "Staff handling active."
          : hi
          ? "स्टाफ समीक्षा और समाधान प्रतीक्षित है।"
          : kn
          ? "ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲನೆ ಬಾಕಿ ಇದೆ."
          : "Pending staff review and resolution.",
        status: resolved ? "completed" : inProg ? "active" : "pending",
        timestampIso:
          handoffResult.resolved_at ??
          findLedgerTimestamp(recentEvents, ["handoff_resolved"]),
      });
    }
  }

  return stages;
}
