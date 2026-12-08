import { useState } from "react";
import type {
  AvailableSlotItem,
  BookingOperationResponse,
  ConversationTurnRequest,
  ConversationTurnResponse,
  HandoffTicketResult,
  PendingConfirmationPayload,
  WorkflowStage,
} from "../types/api";

import {
  getHandoffStatusCopy,
  getRecoveryStatusCopy,
  type PatientRecoveryUiStage,
} from "../utils/i18n.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";
import { formatDateDDMMYYYY } from "../utils/voiceSpeechNormalizer.ts";

export interface TurnDispatchOptions {
  operationId?: string;
}

interface StageActionPanelProps {
  sessionId: string | null;
  lastResponse: ConversationTurnResponse | null;
  pendingConfirmation: PendingConfirmationPayload | null;
  pendingActionOpId?: string | null;
  bookingResult: BookingOperationResponse | null;
  availableSlots: AvailableSlotItem[];
  handoffResult: HandoffTicketResult | null;
  locale?: SpeechLocale;
  stageError?: string | null;
  isLockedClinical?: boolean;
  hasUnresolvedOperation?: boolean;
  busy: boolean;
  onSendTurn: (
    payload: Omit<ConversationTurnRequest, "session_id">,
    options?: TurnDispatchOptions,
  ) => Promise<void>;
  onCheckOperation: (operationId: string) => Promise<void>;
}

const DEPARTMENTS = ["Primary Care", "Cardiology", "Pediatrics", "Urgent Care"];

const FRIENDLY_FIELD_LABELS: Record<string, string> = {
  full_name: "Full Name",
  dob: "Date of Birth",
  phone: "Phone Number",
  email: "Email Address",
  consent: "Synthetic Consent",
  consent_version: "Consent Version",
  specialty: "Department",
  preferred_date_ist: "Preferred Date",
  schedule_slot_id: "Appointment Slot",
  reason: "Visit Reason",
  explicit_confirmation: "Confirmation",
};

function formatSummaryLabel(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatFriendlyField(key: string): string {
  return FRIENDLY_FIELD_LABELS[key] ?? formatSummaryLabel(key);
}

function formatIstDateAndTime(isoString?: string | null): { date: string; time: string } {
  if (!isoString) return { date: "—", time: "—" };
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return { date: isoString, time: "IST" };
  }
  const date = formatDateDDMMYYYY(isoString);
  const time = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }).format(parsed);
  return { date, time: `${time.toUpperCase()} IST` };
}

function formatIstTimeOnly(isoString?: string | null): string {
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

function formatPatientRecoveryStatus(
  res: BookingOperationResponse,
  locale: SpeechLocale = "en-IN",
): {
  title: string;
  label: string;
} {
  let stage: PatientRecoveryUiStage;
  if (res.verified_post_commit && res.status === "verified" && res.appointment_id) {
    stage = "verified";
  } else if (res.requires_staff_escalation || res.recovery_status === "escalated") {
    stage = "human_assistance";
  } else if (res.recovery_status === "in_progress") {
    stage = "recovering";
  } else if (res.recovery_status === "scheduled") {
    stage = "recovery_scheduled";
  } else if (res.recovery_status === "pending" || res.status === "committed_unverified") {
    stage = "verification_pending";
  } else if (res.status === "intent_persisted" || res.status === "executing") {
    stage = "processing";
  } else {
    stage = "unresolved";
  }
  const copy = getRecoveryStatusCopy(stage, locale);
  if (stage === "human_assistance" && res.escalation_reason) {
    return { title: copy.title, label: `${copy.label} · ${res.escalation_reason}` };
  }
  return copy;
}

export function StageActionPanel({
  sessionId,
  lastResponse,
  pendingConfirmation,
  pendingActionOpId,
  bookingResult,
  availableSlots,
  handoffResult,
  locale = "en-IN",
  stageError,
  isLockedClinical = false,
  hasUnresolvedOperation = false,
  busy,
  onSendTurn,
  onCheckOperation,
}: StageActionPanelProps) {
  const [fullName, setFullName] = useState("");
  const [dob, setDob] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [preferredDate, setPreferredDate] = useState("tomorrow");
  const [visitReason, setVisitReason] = useState("Synthetic routine consultation");

  if (!sessionId || !lastResponse) {
    return (
      <section className="card action-panel">
        <h2 className="section-heading">Guided Reception Controls</h2>
        <p className="muted-copy">
          Start a secure synthetic session or use one of the quick actions above to begin consent,
          synthetic registration, and real appointment slot lookup.
        </p>
      </section>
    );
  }

  const stage: WorkflowStage = lastResponse.session_state.workflow_stage;
  const collected = lastResponse.collected_fields ?? {};
  const bookingControlsDisabled = busy || isLockedClinical || hasUnresolvedOperation;

  const handleSubmitRegistrationFields = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!fullName.trim() && !dob.trim() && !phone.trim() && !email.trim()) return;
    await onSendTurn({
      message: "Submitted structured synthetic registration details",
      input_channel: "text",
      registration_data: {
        full_name: fullName.trim() || null,
        dob: dob.trim() || null,
        phone: phone.trim() || null,
        email: email.trim() || null,
      },
    });
  };

  return (
    <section className="card action-panel" aria-label="Stage actions">
      <div className="panel-header-row">
        <h2 className="section-heading">Active Step: {stage.replace(/_/g, " ")}</h2>
        <span className="nlu-chip">Engine: {lastResponse.nlu_status}</span>
      </div>

      {isLockedClinical && (
        <div className="clinical-lock-notice" role="status">
          <strong>Clinical Safety Lock Active:</strong> Routine synthetic registration and new
          booking actions are disabled for this session. Any previously confirmed appointment remains
          preserved below.
        </div>
      )}

      {hasUnresolvedOperation && !isLockedClinical && (
        <div className="unresolved-note" role="status">
          <strong>Unresolved Booking Outcome:</strong> Reconcile the original booking operation
          below before starting another appointment action.
        </div>
      )}

      {/* Consent Card */}
      {(stage === "GREETING" || stage === "CONSENT") && (
        <div className="stage-box">
          <p className="stage-intro">
            CareLoop AI requires your explicit consent before storing synthetic patient details or
            searching appointment slots.
          </p>
          {lastResponse.session_state.consent_status === "declined" && (
            <div className="consent-declined-note" role="status">
              Consent declined: patient registration and appointment booking are blocked until
              consent is granted.
            </div>
          )}
          <div className="button-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={bookingControlsDisabled}
              onClick={() => onSendTurn({ message: "Yes, I consent", input_channel: "text" })}
            >
              Grant Synthetic Consent
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={bookingControlsDisabled}
              onClick={() => onSendTurn({ message: "Decline consent", input_channel: "text" })}
            >
              Decline Consent
            </button>
          </div>
        </div>
      )}

      {/* Synthetic Registration Form */}
      {stage === "REGISTRATION" && (
        <div className="stage-box">
          <p className="stage-intro">
            Provide <strong>synthetic-only</strong> patient details via chat or structured fields
            below. Still needed:{" "}
            <strong>
              {lastResponse.missing_fields.map(formatFriendlyField).join(", ") || "none"}
            </strong>
          </p>
          {Object.keys(collected).length > 0 && (
            <div className="collected-box">
              {Object.entries(collected).map(([k, v]) => (
                <span key={k} className="kv-chip">
                  {formatFriendlyField(k)}:{" "}
                  <strong>
                    {k === "dob" || k === "preferred_date_ist"
                      ? formatDateDDMMYYYY(String(v))
                      : String(v)}
                  </strong>
                </span>
              ))}
            </div>
          )}
          <form onSubmit={handleSubmitRegistrationFields} className="structured-form">
            <div className="form-grid">
              <label className="field-label">
                Full Name (Synthetic)
                <input
                  type="text"
                  placeholder="e.g. Aarav Demo"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                Date of Birth (DD-MM-YYYY)
                <input
                  type="text"
                  placeholder="15-06-2002"
                  value={dob}
                  onChange={(e) => setDob(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                Synthetic Phone (10 digits or +91)
                <input
                  type="tel"
                  inputMode="numeric"
                  placeholder="9900007722 or +919900007722"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                Synthetic Email (Optional)
                <input
                  type="email"
                  placeholder="aarav.demo@example.invalid"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  disabled={busy}
                />
              </label>
            </div>
            <button type="submit" className="btn btn-primary" disabled={bookingControlsDisabled}>
              Submit Synthetic Details
            </button>
          </form>
        </div>
      )}

      {/* Explicit Confirmation Card (Registration or Booking) */}
      {(stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") &&
        pendingConfirmation && (() => {
          const summary = pendingConfirmation.summary ?? {};
          const isBooking = pendingConfirmation.action_type === "book_appointment";
          const authorizedPatientName =
            (typeof collected.full_name === "string" && collected.full_name) ||
            (typeof summary.full_name === "string" && summary.full_name) ||
            null;
          const startIst = formatIstDateAndTime(
            typeof summary.slot_start_ist === "string" ? summary.slot_start_ist : null,
          );
          const endIstTime = formatIstTimeOnly(
            typeof summary.slot_end_ist === "string" ? summary.slot_end_ist : null,
          );

          return (
            <div className="stage-box confirmation-box">
              <div className="confirm-title">
                {isBooking
                  ? "Confirm Appointment Booking"
                  : "Confirm Synthetic Patient Registration"}
              </div>
              <p className="muted-copy">
                {pendingConfirmation.confirmation_prompt ?? lastResponse.assistant_message}
              </p>

              {stageError && (
                <div className="inline-stage-error" role="alert">
                  {stageError}
                </div>
              )}

              {isBooking ? (
                <dl className="summary-grid">
                  {authorizedPatientName && (
                    <div className="summary-row">
                      <dt>Patient</dt>
                      <dd>{authorizedPatientName}</dd>
                    </div>
                  )}
                  <div className="summary-row">
                    <dt>Doctor</dt>
                    <dd>{String(summary.provider_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Department</dt>
                    <dd>{String(summary.specialty ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Clinic</dt>
                    <dd>{String(summary.clinic_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Date &amp; Time (IST)</dt>
                    <dd>
                      {startIst.date} · {startIst.time}
                      {endIstTime ? ` – ${endIstTime}` : ""}
                    </dd>
                  </div>
                  <div className="summary-row">
                    <dt>Visit Reason</dt>
                    <dd>{String(summary.reason ?? "—")}</dd>
                  </div>
                </dl>
              ) : (
                <dl className="summary-grid">
                  <div className="summary-row">
                    <dt>Patient Name</dt>
                    <dd>{String(summary.full_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Date of Birth</dt>
                    <dd>
                      {typeof summary.dob === "string"
                        ? formatDateDDMMYYYY(summary.dob)
                        : "—"}
                    </dd>
                  </div>
                  <div className="summary-row">
                    <dt>Synthetic Phone</dt>
                    <dd>{String(summary.phone_e164 ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Synthetic Email</dt>
                    <dd>{String(summary.email ?? "—")}</dd>
                  </div>
                </dl>
              )}

              <div className="button-row">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={
                    bookingControlsDisabled ||
                    !pendingConfirmation.operation_id ||
                    !pendingConfirmation.confirmation_token
                  }
                  onClick={() =>
                    onSendTurn(
                      {
                        message: "Confirm",
                        input_channel: "text",
                        confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                        confirm_decision: "confirm",
                      },
                      { operationId: pendingConfirmation.operation_id },
                    )
                  }
                >
                  {busy
                    ? "Confirming…"
                    : isBooking
                    ? "Confirm Appointment"
                    : "Confirm Synthetic Registration"}
                </button>
                <button
                  type="button"
                  className="btn btn-danger-outline"
                  disabled={
                    bookingControlsDisabled ||
                    !pendingConfirmation.operation_id ||
                    !pendingConfirmation.confirmation_token
                  }
                  onClick={() =>
                    onSendTurn(
                      {
                        message: "Reject",
                        input_channel: "text",
                        confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                        confirm_decision: "reject",
                      },
                      { operationId: pendingConfirmation.operation_id },
                    )
                  }
                >
                  Reject &amp; Edit
                </button>
              </div>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl className="summary-grid compact-tech">
                  <div className="summary-row">
                    <dt>Operation ID</dt>
                    <dd>
                      <code>{pendingConfirmation.operation_id}</code>
                    </dd>
                  </div>
                  {pendingConfirmation.expires_at && (
                    <div className="summary-row">
                      <dt>Confirmation Expires</dt>
                      <dd>{new Date(pendingConfirmation.expires_at).toLocaleString()}</dd>
                    </div>
                  )}
                  {Object.entries(summary)
                    .filter(([k]) =>
                      [
                        "patient_id",
                        "provider_id",
                        "clinic_id",
                        "schedule_slot_id",
                        "slot_start_utc",
                        "slot_end_utc",
                        "is_synthetic",
                      ].includes(k),
                    )
                    .map(([k, v]) => (
                      <div key={k} className="summary-row">
                        <dt>{formatSummaryLabel(k)}</dt>
                        <dd>
                          <code>{String(v ?? "—")}</code>
                        </dd>
                      </div>
                    ))}
                </dl>
              </details>
            </div>
          );
        })()}

      {/* Recovered Confirmation Stage After Page Refresh (No Plaintext Token Stored) */}
      {(stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") &&
        !pendingConfirmation && (
          <div className="stage-box confirmation-box">
            <div className="confirm-title">Pending Confirmation Recovered</div>
            <p className="muted-copy">
              Your single-use confirmation token was not kept across browser refresh for security.
              Check the existing operation status first or return to slot selection to generate a
              fresh confirmation.
            </p>
            <div className="button-row">
              {pendingActionOpId && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => onCheckOperation(pendingActionOpId)}
                >
                  Check Existing Operation Status
                </button>
              )}
              {stage === "BOOKING_CONFIRMATION" && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() =>
                    onSendTurn({
                      message: `Show ${String(collected.specialty ?? "Primary Care")} availability`,
                      input_channel: "text",
                    })
                  }
                >
                  Browse Slots Again
                </button>
              )}
            </div>
          </div>
        )}

      {/* Department & Available Slots */}
      {(stage === "DEPARTMENT_SELECTION" || stage === "SLOT_SELECTION") && (
        <div className="stage-box">
          <div className="form-grid compact">
            <label className="field-label">
              Preferred Date (IST / natural)
              <input
                type="text"
                value={preferredDate}
                onChange={(e) => setPreferredDate(e.target.value)}
                placeholder="tomorrow or DD-MM-YYYY"
                disabled={busy}
              />
            </label>
            <label className="field-label">
              Administrative Visit Reason
              <input
                type="text"
                value={visitReason}
                onChange={(e) => setVisitReason(e.target.value)}
                disabled={busy}
              />
            </label>
          </div>

          <div className="dept-row" role="group" aria-label="Hospital departments">
            {DEPARTMENTS.map((dept) => {
              const selected = collected.specialty === dept;
              return (
                <button
                  key={dept}
                  type="button"
                  className={`btn ${selected ? "btn-primary" : "btn-secondary"}`}
                  disabled={bookingControlsDisabled}
                  onClick={() =>
                    onSendTurn({
                      message: `I would like ${dept} ${preferredDate ? `on ${preferredDate}` : ""} for ${visitReason}`,
                      input_channel: "text",
                    })
                  }
                >
                  {dept}
                </button>
              );
            })}
          </div>

          {availableSlots.length > 0 && (
            <div className="slots-section">
              <h3 className="sub-heading">
                Live PostgreSQL Availability ({availableSlots.length} open slots · Asia/Kolkata)
              </h3>
              <div className="slots-grid">
                {availableSlots.map((slot) => (
                  <div key={slot.schedule_slot_id} className="slot-card">
                    <div className="slot-time">{slot.display_label_ist}</div>
                    <div className="slot-provider">{slot.provider_name}</div>
                    <div className="slot-clinic">
                      {slot.specialty} · {slot.clinic_name}
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={bookingControlsDisabled}
                      onClick={() =>
                        onSendTurn({
                          message: `Select slot ${slot.display_label_ist}`,
                          input_channel: "text",
                          selected_schedule_slot_id: slot.schedule_slot_id,
                        })
                      }
                    >
                      Select This Slot
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Verified Booking / Unknown Recovery Pending */}
      {bookingResult && (() => {
        const isVerifiedSuccess = Boolean(
          bookingResult.verified_post_commit &&
            bookingResult.status === "verified" &&
            bookingResult.appointment_id,
        );
        const matchedSlot = availableSlots.find(
          (s) => s.schedule_slot_id === bookingResult.schedule_slot_id,
        );
        const departmentLabel =
          (typeof collected.specialty === "string" && collected.specialty) ||
          matchedSlot?.specialty ||
          "Outpatient Clinic";
        const formattedIst = formatIstDateAndTime(bookingResult.slot_start_ist);
        const recoveryLabels = formatPatientRecoveryStatus(bookingResult, locale);

        return (
          <div
            className={`stage-box ${
              isVerifiedSuccess ? "receipt-verified" : "receipt-pending"
            }`}
          >
            <div className="confirm-title">{recoveryLabels.title}</div>
            <p>{bookingResult.message}</p>
            <dl className="summary-grid">
              {bookingResult.appointment_id && (
                <div className="summary-row">
                  <dt>Appointment Reference</dt>
                  <dd>
                    <code>{bookingResult.appointment_id}</code>
                  </dd>
                </div>
              )}
              {bookingResult.provider_name && (
                <div className="summary-row">
                  <dt>Provider</dt>
                  <dd>{bookingResult.provider_name}</dd>
                </div>
              )}
              <div className="summary-row">
                <dt>Department</dt>
                <dd>{departmentLabel}</dd>
              </div>
              {bookingResult.clinic_name && (
                <div className="summary-row">
                  <dt>Clinic</dt>
                  <dd>{bookingResult.clinic_name}</dd>
                </div>
              )}
              {bookingResult.slot_start_ist && (
                <>
                  <div className="summary-row">
                    <dt>Appointment Date</dt>
                    <dd>{formattedIst.date}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>Appointment Time (IST)</dt>
                    <dd>{formattedIst.time}</dd>
                  </div>
                </>
              )}
              <div className="summary-row">
                <dt>Verification Status</dt>
                <dd>{recoveryLabels.label}</dd>
              </div>
              {bookingResult.handoff_ticket_id && (
                <div className="summary-row">
                  <dt>Handoff Ticket</dt>
                  <dd>
                    <code>{bookingResult.handoff_ticket_id}</code>
                  </dd>
                </div>
              )}
              <div className="summary-row">
                <dt>Operation ID</dt>
                <dd>
                  <code>{bookingResult.operation_id}</code>
                </dd>
              </div>
            </dl>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => onCheckOperation(bookingResult.operation_id)}
            >
              Reconcile Operation Status
            </button>
          </div>
        );
      })()}

      {/* Human Handoff Card */}
      {handoffResult && (stage === "HANDOFF" || stage === "ESCALATED") && (() => {
        const handoffCopy = getHandoffStatusCopy(
          handoffResult.ticket_status,
          handoffResult.persisted,
          locale,
        );
        return (
          <div className="stage-box handoff-card">
            <div className="confirm-title">Human Assistance Handoff</div>
            <p>{handoffCopy.summary}</p>
            <dl className="summary-grid">
              <div className="summary-row">
                <dt>Delivery State</dt>
                <dd>{handoffCopy.label}</dd>
              </div>
              <div className="summary-row">
                <dt>Queue Label</dt>
                <dd>{handoffResult.destination_queue ?? "Reception"} (demo label)</dd>
              </div>
              {handoffResult.ticket_id && (
                <div className="summary-row">
                  <dt>Ticket ID</dt>
                  <dd>
                    <code>{handoffResult.ticket_id}</code>
                  </dd>
                </div>
              )}
            </dl>
          </div>
        );
      })()}
    </section>
  );
}
