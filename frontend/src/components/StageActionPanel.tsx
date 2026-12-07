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

interface StageActionPanelProps {
  sessionId: string | null;
  lastResponse: ConversationTurnResponse | null;
  pendingConfirmation: PendingConfirmationPayload | null;
  bookingResult: BookingOperationResponse | null;
  availableSlots: AvailableSlotItem[];
  handoffResult: HandoffTicketResult | null;
  busy: boolean;
  onSendTurn: (payload: Omit<ConversationTurnRequest, "session_id">, userDisplayText?: string) => Promise<void>;
  onCheckOperation: (operationId: string) => Promise<void>;
}

const DEPARTMENTS = ["Primary Care", "Cardiology", "Pediatrics", "Urgent Care"];

function formatSummaryLabel(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function StageActionPanel({
  sessionId,
  lastResponse,
  pendingConfirmation,
  bookingResult,
  availableSlots,
  handoffResult,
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

  const handleSubmitRegistrationFields = async (e: React.FormEvent) => {
    e.preventDefault();
    const parts: string[] = [];
    if (fullName.trim()) parts.push(`My full name is ${fullName.trim()}`);
    if (dob.trim()) parts.push(`DOB ${dob.trim()}`);
    if (phone.trim()) parts.push(`phone ${phone.trim()}`);
    if (email.trim()) parts.push(`email ${email.trim()}`);
    if (parts.length === 0) return;
    await onSendTurn({
      message: parts.join(", "),
      input_channel: "text",
    });
  };

  return (
    <section className="card action-panel" aria-label="Stage actions">
      <div className="panel-header-row">
        <h2 className="section-heading">Active Step: {stage.replace(/_/g, " ")}</h2>
        <span className="nlu-chip">Engine: {lastResponse.nlu_status}</span>
      </div>

      {/* Consent Card */}
      {(stage === "GREETING" || stage === "CONSENT") && (
        <div className="stage-box">
          <p className="stage-intro">
            CareLoop AI requires your explicit consent before storing synthetic patient details or
            searching appointment slots.
          </p>
          <div className="button-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={() => onSendTurn({ message: "Yes, I consent", input_channel: "text" })}
            >
              Grant Synthetic Consent
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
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
            below. Missing: <strong>{lastResponse.missing_fields.join(", ") || "none"}</strong>
          </p>
          {Object.keys(collected).length > 0 && (
            <div className="collected-box">
              {Object.entries(collected).map(([k, v]) => (
                <span key={k} className="kv-chip">
                  {k}: <strong>{String(v)}</strong>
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
                Date of Birth (YYYY-MM-DD)
                <input
                  type="text"
                  placeholder="1994-05-12"
                  value={dob}
                  onChange={(e) => setDob(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label className="field-label">
                Synthetic Phone
                <input
                  type="text"
                  placeholder="+919900001234"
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
            <button type="submit" className="btn btn-primary" disabled={busy}>
              Submit Synthetic Details
            </button>
          </form>
        </div>
      )}

      {/* Explicit Confirmation Card (Registration or Booking) */}
      {(stage === "REGISTRATION_CONFIRMATION" || stage === "BOOKING_CONFIRMATION") &&
        pendingConfirmation && (
          <div className="stage-box confirmation-box">
            <div className="confirm-title">
              Explicit Confirmation Required ({pendingConfirmation.action_type.replace(/_/g, " ")})
            </div>
            <p className="muted-copy">
              {pendingConfirmation.confirmation_prompt ?? lastResponse.assistant_message}
            </p>
            <dl className="summary-grid">
              {Object.entries(pendingConfirmation.summary).map(([key, value]) => (
                <div key={key} className="summary-row">
                  <dt>{formatSummaryLabel(key)}</dt>
                  <dd>{String(value ?? "—")}</dd>
                </div>
              ))}
            </dl>
            <div className="button-row">
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || !pendingConfirmation.confirmation_token}
                onClick={() =>
                  onSendTurn({
                    message: "Confirm",
                    input_channel: "text",
                    confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                    confirm_decision: "confirm",
                  })
                }
              >
                {pendingConfirmation.action_type === "register_patient"
                  ? "Confirm Synthetic Registration"
                  : "Confirm Appointment"}
              </button>
              <button
                type="button"
                className="btn btn-danger-outline"
                disabled={busy || !pendingConfirmation.confirmation_token}
                onClick={() =>
                  onSendTurn({
                    message: "Reject",
                    input_channel: "text",
                    confirmation_token: pendingConfirmation.confirmation_token ?? undefined,
                    confirm_decision: "reject",
                  })
                }
              >
                Reject & Edit
              </button>
            </div>
            <p className="muted-caption">
              Text-only &ldquo;yes&rdquo; cannot execute writes; single-use confirmation token is
              validated server-side.
            </p>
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
                placeholder="tomorrow or YYYY-MM-DD"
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
                  disabled={busy}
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
                      disabled={busy}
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
      {bookingResult && (
        <div
          className={`stage-box ${
            bookingResult.verified_post_commit ? "receipt-verified" : "receipt-pending"
          }`}
        >
          <div className="confirm-title">
            {bookingResult.verified_post_commit
              ? "Verified Appointment Receipt"
              : bookingResult.recovery_pending
              ? "Recovery Pending — Outcome Unknown"
              : `Booking Status: ${bookingResult.status}`}
          </div>
          <p>{bookingResult.message}</p>
          <dl className="summary-grid">
            <div className="summary-row">
              <dt>Operation ID</dt>
              <dd>
                <code>{bookingResult.operation_id}</code>
              </dd>
            </div>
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
            {bookingResult.clinic_name && (
              <div className="summary-row">
                <dt>Clinic</dt>
                <dd>{bookingResult.clinic_name}</dd>
              </div>
            )}
            {bookingResult.slot_start_ist && (
              <div className="summary-row">
                <dt>Slot Start (IST)</dt>
                <dd>{bookingResult.slot_start_ist}</dd>
              </div>
            )}
            <div className="summary-row">
              <dt>Post-Commit Verified</dt>
              <dd>{bookingResult.verified_post_commit ? "Yes (verified in DB)" : "No"}</dd>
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
      )}

      {/* Human Handoff Card */}
      {stage === "HANDOFF" && handoffResult && (
        <div className="stage-box handoff-card">
          <div className="confirm-title">Human Assistance Handoff</div>
          <p>{handoffResult.status_message}</p>
          <dl className="summary-grid">
            <div className="summary-row">
              <dt>Delivery State</dt>
              <dd>{handoffResult.delivery_state}</dd>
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
      )}
    </section>
  );
}
