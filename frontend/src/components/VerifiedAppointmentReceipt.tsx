import { useState } from "react";
import type { BookingOperationResponse } from "../types/api";
import {
  getRecoveryStatusCopy,
  getUiCopy,
  localizeDepartmentName,
  type PatientRecoveryUiStage,
} from "../utils/i18n.ts";
import { formatIstDateAndTime, formatIstTimestamp } from "../utils/requestJourneyModel.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";

interface VerifiedAppointmentReceiptProps {
  bookingResult: BookingOperationResponse;
  departmentLabel: string;
  patientName?: string | null;
  locale: SpeechLocale;
  busy: boolean;
  onCheckOperation: (operationId: string) => Promise<void>;
}

export function resolvePatientRecoveryLabels(
  res: BookingOperationResponse,
  locale: SpeechLocale = "en-IN",
): { title: string; label: string } {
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
  if (stage === "human_assistance" && res.escalation_reason && locale === "en-IN") {
    return { title: copy.title, label: `${copy.label} · ${res.escalation_reason}` };
  }
  return copy;
}

export function VerifiedAppointmentReceipt({
  bookingResult,
  departmentLabel,
  patientName,
  locale,
  busy,
  onCheckOperation,
}: VerifiedAppointmentReceiptProps) {
  const [copied, setCopied] = useState(false);
  const ui = getUiCopy(locale);

  const isVerifiedSuccess = Boolean(
    bookingResult.verified_post_commit &&
      bookingResult.status === "verified" &&
      bookingResult.appointment_id,
  );
  const formattedIst = formatIstDateAndTime(bookingResult.slot_start_ist);
  const recoveryLabels = resolvePatientRecoveryLabels(bookingResult, locale);
  const nextRetryIst = formatIstTimestamp(bookingResult.next_recovery_at);
  const localizedDepartment = localizeDepartmentName(departmentLabel, locale);

  const subtitle = isVerifiedSuccess
    ? bookingResult.recovery_status === "recovered"
      ? ui.receipt.reconciledSubtitle
      : ui.receipt.verifiedSubtitle
    : bookingResult.status === "rejected" || bookingResult.status === "failed"
    ? ui.receipt.rejectedSubtitle
    : ui.receipt.pendingSubtitle;

  const handleCopyRef = async () => {
    const refText = bookingResult.appointment_id || bookingResult.operation_id;
    try {
      await navigator.clipboard.writeText(refText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard unavailable in restricted context
    }
  };

  return (
    <div
      className={`stage-box verified-receipt-card ${
        isVerifiedSuccess ? "receipt-verified" : "receipt-pending"
      }`}
    >
      <div className="receipt-header">
        <div>
          <div className="confirm-title">{recoveryLabels.title}</div>
          <p className="receipt-subtitle">{subtitle}</p>
        </div>
        <span className={`receipt-seal ${isVerifiedSuccess ? "seal-verified" : "seal-pending"}`}>
          {isVerifiedSuccess ? ui.receipt.verifiedSeal : ui.receipt.pendingSeal}
        </span>
      </div>

      <dl className="summary-grid">
        {bookingResult.appointment_id && (
          <div className="summary-row">
            <dt>{ui.receipt.appointmentRef}</dt>
            <dd>
              <code>{bookingResult.appointment_id}</code>
            </dd>
          </div>
        )}
        {patientName && (
          <div className="summary-row">
            <dt>{ui.receipt.patient}</dt>
            <dd>{patientName}</dd>
          </div>
        )}
        {bookingResult.provider_name && (
          <div className="summary-row">
            <dt>{ui.receipt.doctor}</dt>
            <dd>{bookingResult.provider_name}</dd>
          </div>
        )}
        <div className="summary-row">
          <dt>{ui.receipt.department}</dt>
          <dd>{localizedDepartment}</dd>
        </div>
        {bookingResult.clinic_name && (
          <div className="summary-row">
            <dt>{ui.receipt.clinic}</dt>
            <dd>{bookingResult.clinic_name}</dd>
          </div>
        )}
        {bookingResult.slot_start_ist && (
          <>
            <div className="summary-row">
              <dt>{ui.receipt.date}</dt>
              <dd>{formattedIst.date}</dd>
            </div>
            <div className="summary-row">
              <dt>{ui.receipt.timeIst}</dt>
              <dd>{formattedIst.time}</dd>
            </div>
          </>
        )}
        <div className="summary-row">
          <dt>{ui.receipt.status}</dt>
          <dd>{recoveryLabels.label}</dd>
        </div>
        {nextRetryIst && !isVerifiedSuccess && (
          <div className="summary-row">
            <dt>{ui.receipt.nextRecoveryCheck}</dt>
            <dd>{nextRetryIst}</dd>
          </div>
        )}
        {bookingResult.handoff_ticket_id && (
          <div className="summary-row">
            <dt>{ui.receipt.handoffTicket}</dt>
            <dd>
              <code>{bookingResult.handoff_ticket_id}</code>
            </dd>
          </div>
        )}
      </dl>

      <details className="tech-details">
        <summary>{ui.actions.technicalDetailsSummary}</summary>
        <dl className="summary-grid compact-tech">
          <div className="summary-row">
            <dt>{ui.receipt.operationId}</dt>
            <dd>
              <code>{bookingResult.operation_id}</code>
            </dd>
          </div>
        </dl>
      </details>

      <div className="button-row compact">
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={busy}
          onClick={() => onCheckOperation(bookingResult.operation_id)}
        >
          {ui.receipt.reconcileBtn}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={handleCopyRef}
        >
          {copied ? ui.receipt.copiedRefBtn : ui.receipt.copyRefBtn}
        </button>
        {isVerifiedSuccess && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => window.print()}
          >
            {ui.receipt.printBtn}
          </button>
        )}
      </div>
    </div>
  );
}
