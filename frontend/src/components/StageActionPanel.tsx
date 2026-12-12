import { useEffect, useState } from "react";
import type {
  AvailableSlotItem,
  BookingOperationResponse,
  ConversationTurnRequest,
  ConversationTurnResponse,
  HandoffTicketResult,
  PendingConfirmationPayload,
  WorkflowStage,
} from "../types/api";

import { VerifiedAppointmentReceipt } from "./VerifiedAppointmentReceipt";
import {
  getHandoffStatusCopy,
  getUiCopy,
  localizeDepartmentName,
  localizeHandoffQueueName,
} from "../utils/i18n.ts";
import { formatIstDateAndTime, formatIstTimeOnly } from "../utils/requestJourneyModel.ts";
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
  activeFollowupId?: string | null;
  activeContextId?: string | null;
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

const DEPARTMENTS = ["Primary Care", "Cardiology", "Pediatrics", "Urgent Care"] as const;
const DEFAULT_VISIT_REASONS = new Set([
  "Routine consultation",
  "Synthetic routine consultation",
  "नियमित परामर्श",
  "ಸಾಮಾನ್ಯ ತಪಾಸಣೆ",
]);
const DEFAULT_PREFERRED_DATES = new Set(["tomorrow", "कल", "ನಾಳೆ"]);

function formatSummaryLabel(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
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
  activeFollowupId = null,
  activeContextId = null,
  stageError,
  isLockedClinical = false,
  hasUnresolvedOperation = false,
  busy,
  onSendTurn,
  onCheckOperation,
}: StageActionPanelProps) {
  const ui = getUiCopy(locale);
  const [fullName, setFullName] = useState("");
  const [dob, setDob] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [preferredDate, setPreferredDate] = useState(ui.actions.defaultPreferredDate);
  const [visitReason, setVisitReason] = useState(ui.actions.defaultVisitReason);

  useEffect(() => {
    setVisitReason((prev) => (DEFAULT_VISIT_REASONS.has(prev) ? ui.actions.defaultVisitReason : prev));
  }, [ui.actions.defaultVisitReason]);

  useEffect(() => {
    setPreferredDate((prev) =>
      DEFAULT_PREFERRED_DATES.has(prev) ? ui.actions.defaultPreferredDate : prev,
    );
  }, [ui.actions.defaultPreferredDate]);

  const collectedFields = lastResponse?.collected_fields ?? {};
  const collectedFullName =
    typeof collectedFields.full_name === "string" ? collectedFields.full_name : "";
  const collectedDobDisplay =
    typeof collectedFields.dob === "string" && collectedFields.dob.trim()
      ? formatDateDDMMYYYY(collectedFields.dob)
      : "";
  const collectedPhone =
    typeof collectedFields.phone === "string" ? collectedFields.phone : "";
  const collectedEmail =
    typeof collectedFields.email === "string" ? collectedFields.email : "";

  // Reset form cleanly when switching session or active family patient context (never leak across contexts)
  useEffect(() => {
    setFullName(collectedFullName);
    setDob(collectedDobDisplay);
    setPhone(collectedPhone);
    setEmail(collectedEmail);
  }, [sessionId, activeContextId]);

  // Pre-populate collected registration fields so patients can review and edit without restarting
  useEffect(() => {
    if (collectedFullName) setFullName(collectedFullName);
  }, [collectedFullName]);

  useEffect(() => {
    if (collectedDobDisplay) setDob(collectedDobDisplay);
  }, [collectedDobDisplay]);

  useEffect(() => {
    if (collectedPhone) setPhone(collectedPhone);
  }, [collectedPhone]);

  useEffect(() => {
    if (collectedEmail) setEmail(collectedEmail);
  }, [collectedEmail]);

  const formatFriendlyField = (key: string): string =>
    ui.actions.fieldLabels[key] ?? formatSummaryLabel(key);

  if (!sessionId || !lastResponse) {
    return (
      <section className="card action-panel">
        <h2 className="section-heading">{ui.actions.emptyTitle}</h2>
        <p className="muted-copy">{ui.actions.emptyBody}</p>
      </section>
    );
  }

  const stage: WorkflowStage = lastResponse.session_state.workflow_stage;
  const stageDisplayName = ui.journey.stageNames[stage] ?? stage;
  const collected = lastResponse.collected_fields ?? {};
  const bookingControlsDisabled = busy || isLockedClinical || hasUnresolvedOperation;

  const handleSubmitRegistrationFields = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!fullName.trim() && !dob.trim() && !phone.trim() && !email.trim()) return;
    await onSendTurn({
      message: ui.actions.submitRegBtn,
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
    <section className="card action-panel" aria-label={ui.actions.emptyTitle}>
      <div className="panel-header-row">
        <h2 className="section-heading">
          {ui.actions.currentStepPrefix}: {stageDisplayName}
        </h2>
      </div>

      {isLockedClinical && (
        <div className="clinical-lock-notice" role="status">
          <strong>{ui.actions.lockTitle}</strong> {ui.actions.lockBody}
        </div>
      )}

      {hasUnresolvedOperation && !isLockedClinical && (
        <div className="unresolved-note" role="status">
          <strong>{ui.actions.unresolvedTitle}</strong> {ui.actions.unresolvedBody}
        </div>
      )}

      {/* Consent Card */}
      {(stage === "GREETING" || stage === "CONSENT") && (
        <div className="stage-box">
          <p className="stage-intro">{ui.actions.consentIntro}</p>
          {lastResponse.session_state.consent_status === "declined" && (
            <div className="consent-declined-note" role="status">
              {ui.actions.consentDeclinedNote}
            </div>
          )}
          <div className="button-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={bookingControlsDisabled}
              onClick={() =>
                onSendTurn({ message: ui.actions.grantConsentMsg, input_channel: "text" })
              }
            >
              {ui.actions.grantConsentBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={bookingControlsDisabled}
              onClick={() =>
                onSendTurn({ message: ui.actions.declineConsentMsg, input_channel: "text" })
              }
            >
              {ui.actions.declineConsentBtn}
            </button>
          </div>
        </div>
      )}

      {/* Patient Registration Form */}
      {stage === "REGISTRATION" && (
        <div className="stage-box">
          <p className="stage-intro">
            {ui.actions.regIntroPrefix}{" "}
            <strong>
              {lastResponse.missing_fields.map(formatFriendlyField).join(", ") ||
                ui.actions.noneLabel}
            </strong>
          </p>
          {Object.keys(collected).length > 0 && (
            <div className="collected-box">
              {Object.entries(collected)
                .filter(
                  ([k]) =>
                    k !== "consent_version" &&
                    k !== "dob_format_established" &&
                    k !== "unclear_clarification_count",
                )
                .map(([k, v]) => (
                  <span key={k} className="kv-chip">
                    {formatFriendlyField(k)}:{" "}
                    <strong>
                      {k === "dob" || k === "preferred_date_ist"
                        ? formatDateDDMMYYYY(String(v))
                        : k === "specialty"
                        ? localizeDepartmentName(String(v), locale)
                        : String(v)}
                    </strong>
                  </span>
                ))}
            </div>
          )}
          <form onSubmit={handleSubmitRegistrationFields} className="structured-form">
            <div className="form-grid">
              <label className="field-label">
                {ui.actions.fullNameLabel}
                <input
                  type="text"
                  placeholder={ui.actions.fullNamePlaceholder}
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                {ui.actions.dobLabel}
                <input
                  type="text"
                  placeholder={ui.actions.dobPlaceholder}
                  value={dob}
                  onChange={(e) => setDob(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                {ui.actions.phoneLabel}
                <input
                  type="tel"
                  inputMode="numeric"
                  placeholder={ui.actions.phonePlaceholder}
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                {ui.actions.emailLabel}
                <input
                  type="email"
                  placeholder={ui.actions.emailPlaceholder}
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  disabled={busy}
                />
              </label>
            </div>
            <button type="submit" className="btn btn-primary" disabled={bookingControlsDisabled}>
              {ui.actions.submitRegBtn}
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
                {isBooking ? ui.actions.confirmBookTitle : ui.actions.confirmRegTitle}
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
                      <dt>{ui.actions.patientLabel}</dt>
                      <dd>{authorizedPatientName}</dd>
                    </div>
                  )}
                  <div className="summary-row">
                    <dt>{ui.actions.doctorLabel}</dt>
                    <dd>{String(summary.provider_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.departmentLabel}</dt>
                    <dd>
                      {localizeDepartmentName(
                        typeof summary.specialty === "string" ? summary.specialty : null,
                        locale,
                      )}
                    </dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.clinicLabel}</dt>
                    <dd>{String(summary.clinic_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.dateTimeLabel}</dt>
                    <dd>
                      {startIst.date} · {startIst.time}
                      {endIstTime ? ` – ${endIstTime}` : ""}
                    </dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.visitReasonSummaryLabel}</dt>
                    <dd>{String(summary.reason ?? "—")}</dd>
                  </div>
                </dl>
              ) : (
                <dl className="summary-grid">
                  <div className="summary-row">
                    <dt>{ui.actions.patientNameLabel}</dt>
                    <dd>{String(summary.full_name ?? "—")}</dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.dobSummaryLabel}</dt>
                    <dd>
                      {typeof summary.dob === "string"
                        ? formatDateDDMMYYYY(summary.dob)
                        : "—"}
                    </dd>
                  </div>
                  <div className="summary-row">
                    <dt>{ui.actions.phoneSummaryLabel}</dt>
                    <dd>{String(summary.phone_e164 ?? "—")}</dd>
                  </div>
                  {summary.email ? (
                    <div className="summary-row">
                      <dt>{ui.actions.emailSummaryLabel}</dt>
                      <dd>{String(summary.email)}</dd>
                    </div>
                  ) : null}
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
                        message: ui.actions.confirmActionMsg,
                        input_channel: "text",
                        confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                        confirm_decision: "confirm",
                      },
                      { operationId: pendingConfirmation.operation_id },
                    )
                  }
                >
                  {busy
                    ? ui.actions.confirmingBtn
                    : isBooking
                    ? ui.actions.confirmBookBtn
                    : ui.actions.confirmRegBtn}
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
                        message: ui.actions.editActionMsg,
                        input_channel: "text",
                        confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                        confirm_decision: "reject",
                      },
                      { operationId: pendingConfirmation.operation_id },
                    )
                  }
                >
                  {ui.actions.editDetailsBtn}
                </button>
              </div>

              <details className="tech-details">
                <summary>{ui.actions.technicalDetailsSummary}</summary>
                <dl className="summary-grid compact-tech">
                  <div className="summary-row">
                    <dt>{ui.actions.operationIdLabel}</dt>
                    <dd>
                      <code>{pendingConfirmation.operation_id}</code>
                    </dd>
                  </div>
                  {pendingConfirmation.expires_at && (
                    <div className="summary-row">
                      <dt>{ui.actions.expiresLabel}</dt>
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
            <div className="confirm-title">{ui.actions.recoveredConfirmTitle}</div>
            <p className="muted-copy">{ui.actions.recoveredConfirmBody}</p>
            <div className="button-row">
              {pendingActionOpId && stage === "BOOKING_CONFIRMATION" && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => onCheckOperation(pendingActionOpId)}
                >
                  {ui.actions.checkOpStatusBtn}
                </button>
              )}
              {stage === "BOOKING_CONFIRMATION" && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => {
                    const canonicalDept = String(collected.specialty ?? "Primary Care");
                    const deptLabel = localizeDepartmentName(canonicalDept, locale);
                    void onSendTurn({
                      message: `${ui.actions.browseSlotsMsgPrefix} ${deptLabel}`,
                      input_channel: "text",
                    });
                  }}
                >
                  {ui.actions.browseSlotsAgainBtn}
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
              {ui.actions.preferredDateLabel}
              <input
                type="text"
                value={preferredDate}
                onChange={(e) => setPreferredDate(e.target.value)}
                placeholder={ui.actions.preferredDatePlaceholder}
                disabled={busy}
              />
            </label>
            <label className="field-label">
              {ui.actions.visitReasonInputLabel}
              <input
                type="text"
                value={visitReason}
                onChange={(e) => setVisitReason(e.target.value)}
                disabled={busy}
              />
            </label>
          </div>

          <div className="dept-row" role="group" aria-label={ui.actions.deptGroupAria}>
            {DEPARTMENTS.map((dept) => {
              const selected = collected.specialty === dept;
              const deptLabel = localizeDepartmentName(dept, locale);
              return (
                <button
                  key={dept}
                  type="button"
                  className={`btn ${selected ? "btn-primary" : "btn-secondary"}`}
                  disabled={bookingControlsDisabled}
                  onClick={() =>
                    onSendTurn({
                      message: ui.actions.selectDeptTurnMessage(
                        deptLabel,
                        dept,
                        preferredDate,
                        visitReason,
                      ),
                      input_channel: "text",
                    })
                  }
                >
                  {deptLabel}
                </button>
              );
            })}
          </div>

          {availableSlots.length > 0 && (
            <div className="slots-section">
              <h3 className="sub-heading">
                {ui.actions.availableSlotsHeading(availableSlots.length)}
              </h3>
              <div className="slots-grid">
                {availableSlots.map((slot) => {
                  const slotIst = formatIstDateAndTime(slot.slot_start_ist);
                  const slotEnd = formatIstTimeOnly(slot.slot_end_ist);
                  const displayIst = `${slotIst.date} · ${slotIst.time}${slotEnd ? ` – ${slotEnd}` : ""}`;
                  return (
                    <div key={slot.schedule_slot_id} className="slot-card">
                      <div className="slot-time">{displayIst}</div>
                      <div className="slot-provider">{slot.provider_name}</div>
                      <div className="slot-clinic">
                        {localizeDepartmentName(slot.specialty, locale)} · {slot.clinic_name}
                      </div>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={bookingControlsDisabled}
                        onClick={() =>
                          onSendTurn({
                            message: ui.actions.selectSlotTurnMessage(displayIst),
                            input_channel: "text",
                            selected_schedule_slot_id: slot.schedule_slot_id,
                            followup_id: activeFollowupId ?? undefined,
                          })
                        }
                      >
                        {ui.actions.selectSlotBtn}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Verified Booking Receipt / Truthful Recovery Status */}
      {bookingResult && (() => {
        const matchedSlot = availableSlots.find(
          (s) => s.schedule_slot_id === bookingResult.schedule_slot_id,
        );
        const departmentLabel =
          (typeof collected.specialty === "string" && collected.specialty) ||
          matchedSlot?.specialty ||
          "Outpatient Clinic";
        const patientName =
          typeof collected.full_name === "string" ? collected.full_name : null;

        return (
          <VerifiedAppointmentReceipt
            bookingResult={bookingResult}
            departmentLabel={departmentLabel}
            patientName={patientName}
            locale={locale}
            busy={busy}
            onCheckOperation={onCheckOperation}
          />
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
            <div className="confirm-title">{ui.actions.handoffTitle}</div>
            <p>{handoffCopy.summary}</p>
            <dl className="summary-grid">
              <div className="summary-row">
                <dt>{ui.actions.handoffDeliveryStateLabel}</dt>
                <dd>{handoffCopy.label}</dd>
              </div>
              <div className="summary-row">
                <dt>{ui.actions.handoffQueueLabel}</dt>
                <dd>
                  {localizeHandoffQueueName(handoffResult.destination_queue, locale)}{" "}
                  {ui.actions.handoffDemoNote}
                </dd>
              </div>
              {handoffResult.ticket_id && (
                <div className="summary-row">
                  <dt>{ui.actions.handoffTicketLabel}</dt>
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
