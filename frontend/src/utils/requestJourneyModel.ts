import type {
  BookingOperationResponse,
  ConversationTurnResponse,
  HandoffTicketResult,
  LedgerEventSummary,
  PendingConfirmationPayload,
  SessionStatusResponse,
} from "../types/api";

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
}): JourneyTimelineStage[] {
  const {
    sessionId,
    sessionStatus,
    lastResponse,
    pendingConfirmation,
    bookingResult,
    handoffResult,
    recentEvents = [],
  } = params;

  if (!sessionId) {
    return [];
  }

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
    title: "Consent Recorded",
    detail: consentGranted
      ? "Explicit synthetic consent recorded."
      : "Awaiting explicit synthetic demonstration consent.",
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
    title: "Registration Verified",
    detail: patientId
      ? "Synthetic patient record verified in PostgreSQL."
      : regPending
      ? "Demographics staged — click Confirm Synthetic Registration."
      : "Synthetic name, DD-MM-YYYY date of birth, and 10-digit phone required.",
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
    title: "Slot Selection & Explicit Confirmation",
    detail: bookingResult
      ? "Patient confirmed booking intent cleanly."
      : bookingConfirmPending
      ? "Slot selected — waiting for explicit button confirmation."
      : hasSlot
      ? "Schedule slot selected."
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
      title: "Request Durably Accepted",
      detail: "Booking confirmation persisted in PostgreSQL Recovery Ledger.",
      status: "completed",
      referenceId: bookingResult.operation_id,
      timestampIso: findLedgerTimestamp(recentEvents, ["booking_intent_persisted"]),
    });

    stages.push({
      id: "recovery_worker",
      track: "recovery",
      title: recovered
        ? "Autonomous Recovery Verified"
        : escalated
        ? "Recovery Escalated to Staff"
        : recStatus === "in_progress"
        ? "Recovery Attempted / In Progress"
        : "Verification Pending / Recovery Scheduled",
      detail: recovered
        ? `Original appointment independently verified after ${bookingResult.recovery_attempts ?? 0} worker check(s).`
        : escalated
        ? `Bounded recovery halted (${bookingResult.escalation_reason ?? "requires human review"}).`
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
    title: "Database Verification & Receipt",
    detail: bookingVerified
      ? "Confirmed appointment independently read back from PostgreSQL."
      : bookingResult?.requires_staff_escalation
      ? "Not verified automatically — escalated for staff assistance."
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

    stages.push({
      id: "handoff_created",
      track: "handoff",
      title: handoffResult.persisted ? "Durable Handoff Created" : "Handoff Persistence Failed",
      detail: handoffResult.persisted
        ? `Queued to ${handoffResult.destination_queue ?? "Reception"} (demo label).`
        : "Could not persist handoff ticket; call 112 in emergencies.",
      status: handoffResult.persisted ? "completed" : "attention",
      referenceId: handoffResult.ticket_id ?? null,
    });

    if (handoffResult.persisted) {
      stages.push({
        id: "handoff_ack",
        track: "handoff",
        title: acked ? "Staff Acknowledged" : "Awaiting Staff Acknowledgement",
        detail: acked
          ? "Authorized staff claimed responsibility."
          : "Waiting for receptionist or supervisor acknowledgement.",
        status: acked ? "completed" : "active",
        timestampIso:
          handoffResult.acknowledged_at ??
          findLedgerTimestamp(recentEvents, ["handoff_acknowledged"]),
      });
      stages.push({
        id: "handoff_resolve",
        track: "handoff",
        title: resolved ? "Handoff Resolved" : inProg ? "Staff Handling In Progress" : "Pending Resolution",
        detail: resolved
          ? "Staff marked the handoff closed (separate from appointment verification)."
          : inProg
          ? "Staff handling active."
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
