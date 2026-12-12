import { useCallback, useEffect, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import type {
  AppointmentLookupResponse,
  AppointmentModificationOperationResponse,
  AppointmentModificationProposeResponse,
  AvailableSlotItem,
  EligibleAppointmentItem,
} from "../types/api";

interface AppointmentManagementCardProps {
  sessionId: string | null;
  sessionToken: string | null;
  patientId: string | null;
  activeContextId: string | null;
  isLockedClinical: boolean;
  onModificationVerified?: (receipt: AppointmentModificationOperationResponse) => void;
}

export function AppointmentManagementCard({
  sessionId,
  sessionToken,
  patientId,
  activeContextId,
  isLockedClinical,
  onModificationVerified,
}: AppointmentManagementCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lookup, setLookup] = useState<AppointmentLookupResponse | null>(null);

  const [selectedAppt, setSelectedAppt] = useState<EligibleAppointmentItem | null>(null);
  const [mode, setMode] = useState<"idle" | "reschedule" | "cancel">("idle");
  const [allowAltProvider, setAllowAltProvider] = useState(false);
  const [replacementSlots, setReplacementSlots] = useState<AvailableSlotItem[]>([]);
  const [cancelReason, setCancelReason] = useState("");
  const [proposal, setProposal] = useState<AppointmentModificationProposeResponse | null>(null);
  const [receipt, setReceipt] = useState<AppointmentModificationOperationResponse | null>(null);

  // Invalidate any stale proposal or selection whenever session, patient, or family context changes
  useEffect(() => {
    setLookup(null);
    setSelectedAppt(null);
    setMode("idle");
    setReplacementSlots([]);
    setProposal(null);
    setReceipt(null);
    setError(null);
    setCancelReason("");
  }, [sessionId, patientId, activeContextId]);

  const loadAppointments = useCallback(async () => {
    if (!sessionId || !sessionToken || !patientId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await careloopApi.listAuthorizedAppointments(sessionId, sessionToken);
      setLookup(res);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load appointments.");
    } finally {
      setLoading(false);
    }
  }, [sessionId, sessionToken, patientId]);

  const handleOpen = () => {
    const next = !expanded;
    setExpanded(next);
    if (next) void loadAppointments();
  };

  const handleStartReschedule = async (appt: EligibleAppointmentItem, alt = false) => {
    if (!sessionId || !sessionToken) return;
    setSelectedAppt(appt);
    setMode("reschedule");
    setAllowAltProvider(alt);
    setProposal(null);
    setReceipt(null);
    setError(null);
    setBusy(true);
    try {
      const res = await careloopApi.listReplacementSlots(
        sessionId,
        appt.appointment_id,
        sessionToken,
        alt,
      );
      setReplacementSlots(res.slots);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load replacement slots.");
      setReplacementSlots([]);
    } finally {
      setBusy(false);
    }
  };

  const handleStageReschedule = async (slot: AvailableSlotItem) => {
    if (!sessionId || !sessionToken || !selectedAppt) return;
    setBusy(true);
    setError(null);
    setProposal(null);
    try {
      const prop = await careloopApi.proposeReschedule(
        {
          session_id: sessionId,
          appointment_id: selectedAppt.appointment_id,
          replacement_schedule_slot_id: slot.schedule_slot_id,
          expected_version: selectedAppt.version,
          allow_alternative_provider: allowAltProvider,
        },
        sessionToken,
      );
      setProposal(prop);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not stage reschedule proposal.");
    } finally {
      setBusy(false);
    }
  };

  const handleStageCancel = async () => {
    if (!sessionId || !sessionToken || !selectedAppt) return;
    setBusy(true);
    setError(null);
    setProposal(null);
    try {
      const prop = await careloopApi.proposeCancellation(
        {
          session_id: sessionId,
          appointment_id: selectedAppt.appointment_id,
          expected_version: selectedAppt.version,
          cancellation_reason: cancelReason.trim() || null,
        },
        sessionToken,
      );
      setProposal(prop);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not stage cancellation.");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDecision = async (decision: "confirm" | "reject") => {
    if (!sessionId || !sessionToken || !proposal) return;
    setBusy(true);
    setError(null);
    const idemKey = `mod-${proposal.operation_id}-${decision}`;
    try {
      const res =
        proposal.action_type === "reschedule_appointment"
          ? await careloopApi.confirmReschedule(
              {
                session_id: sessionId,
                confirmation_token: proposal.confirmation_token,
                decision,
              },
              sessionToken,
              idemKey,
            )
          : await careloopApi.confirmCancellation(
              {
                session_id: sessionId,
                confirmation_token: proposal.confirmation_token,
                decision,
              },
              sessionToken,
              idemKey,
            );
      setReceipt(res);
      setProposal(null);
      setMode("idle");
      setSelectedAppt(null);
      if (res.verified_post_commit) {
        onModificationVerified?.(res);
      }
      void loadAppointments();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Modification failed.");
    } finally {
      setBusy(false);
    }
  };

  if (!sessionId || !sessionToken || !patientId) {
    return null;
  }

  return (
    <section className="card" aria-label="My Appointments" data-testid="my-appointments-card">
      <div className="panel-header-row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <h2 className="section-heading" style={{ marginBottom: "0.15rem" }}>
            My Appointments (Reschedule &amp; Cancel)
          </h2>
          <p className="muted-caption" style={{ margin: 0 }}>
            View eligible appointments for the active verified patient, reschedule, or cancel with explicit confirmation.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={isLockedClinical || loading}
          onClick={handleOpen}
        >
          {expanded ? "Hide My Appointments" : "My Appointments"}
        </button>
      </div>

      {error && (
        <div className="inline-stage-error" role="alert" style={{ marginTop: "0.5rem" }}>
          {error}
        </div>
      )}

      {receipt && (
        <div className="collected-box" role="status" style={{ marginTop: "0.6rem" }}>
          <strong>{receipt.verified_post_commit ? "Verified Receipt:" : "Update:"}</strong>{" "}
          {receipt.message}
          {receipt.recovery_pending && (
            <button
              type="button"
              className="btn btn-secondary"
              style={{ marginLeft: "0.5rem", fontSize: "0.8rem" }}
              onClick={async () => {
                if (!sessionId || !sessionToken) return;
                const rec = await careloopApi.reconcileModification(
                  sessionId,
                  receipt.operation_id,
                  sessionToken,
                );
                setReceipt(rec);
                void loadAppointments();
              }}
            >
              Check Status
            </button>
          )}
        </div>
      )}

      {expanded && (
        <div style={{ marginTop: "0.75rem" }}>
          {loading ? (
            <p className="muted-copy">Loading authorized appointments...</p>
          ) : !lookup || lookup.appointments.length === 0 ? (
            <p className="muted-copy">No appointments found for the active verified patient.</p>
          ) : (
            <>
              <p className="muted-caption" style={{ marginBottom: "0.5rem" }}>
                {lookup.policy_notice}
              </p>
              <div style={{ display: "grid", gap: "0.6rem" }}>
                {lookup.appointments.map((appt) => (
                  <div
                    key={appt.appointment_id}
                    className="stage-box"
                    style={{ padding: "0.65rem", borderRadius: "10px" }}
                  >
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        justifyContent: "space-between",
                        gap: "0.4rem",
                      }}
                    >
                      <div>
                        <strong>
                          {appt.provider_name} ({appt.specialty})
                        </strong>{" "}
                        · {appt.clinic_name}
                        <div className="muted-caption">
                          {appt.display_label_ist} · Status: <strong>{appt.status}</strong> · Ref{" "}
                          <code>{appt.appointment_id.slice(0, 8)}</code>
                        </div>
                      </div>
                      <div className="button-row" style={{ margin: 0 }}>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busy || isLockedClinical || !appt.can_reschedule}
                          onClick={() => void handleStartReschedule(appt, false)}
                        >
                          Reschedule Appointment
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busy || isLockedClinical || !appt.can_cancel}
                          onClick={() => {
                            setSelectedAppt(appt);
                            setMode("cancel");
                            setProposal(null);
                            setReceipt(null);
                            setError(null);
                          }}
                        >
                          Cancel Appointment
                        </button>
                      </div>
                    </div>
                    {appt.ineligible_reason && (
                      <div className="muted-caption" style={{ marginTop: "0.25rem" }}>
                        Policy note: {appt.ineligible_reason.replace(/_/g, " ")}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}

          {/* Reschedule Slot Picker */}
          {mode === "reschedule" && selectedAppt && !proposal && (
            <div className="stage-box" style={{ marginTop: "0.75rem" }}>
              <div className="panel-header-row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                <strong>
                  Select Replacement Slot for {selectedAppt.provider_name} ({selectedAppt.display_label_ist})
                </strong>
                <label className="muted-caption" style={{ display: "flex", alignItems: "center", gap: "0.3rem" }}>
                  <input
                    type="checkbox"
                    checked={allowAltProvider}
                    disabled={busy}
                    onChange={(e) => void handleStartReschedule(selectedAppt, e.target.checked)}
                  />
                  Allow alternative {selectedAppt.specialty} doctor
                </label>
              </div>
              {replacementSlots.length === 0 ? (
                <p className="muted-copy">No replacement slots available for this selection.</p>
              ) : (
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.45rem", marginTop: "0.5rem" }}>
                  {replacementSlots.map((slot) => (
                    <button
                      key={slot.schedule_slot_id}
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={() => void handleStageReschedule(slot)}
                    >
                      {slot.display_label_ist} — {slot.provider_name}
                    </button>
                  ))}
                </div>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                style={{ marginTop: "0.5rem" }}
                onClick={() => {
                  setMode("idle");
                  setSelectedAppt(null);
                }}
              >
                Back
              </button>
            </div>
          )}

          {/* Cancellation Reason Input */}
          {mode === "cancel" && selectedAppt && !proposal && (
            <div className="stage-box" style={{ marginTop: "0.75rem" }}>
              <strong>
                Cancel Appointment: {selectedAppt.provider_name} on {selectedAppt.display_label_ist}
              </strong>
              <label className="field-label" style={{ marginTop: "0.5rem" }}>
                Optional Cancellation Reason
                <input
                  type="text"
                  value={cancelReason}
                  placeholder="e.g., Schedule conflict"
                  onChange={(e) => setCancelReason(e.target.value)}
                  disabled={busy}
                />
              </label>
              <div className="button-row" style={{ marginTop: "0.5rem" }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy}
                  onClick={() => void handleStageCancel()}
                >
                  Review Cancellation
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => {
                    setMode("idle");
                    setSelectedAppt(null);
                  }}
                >
                  Back
                </button>
              </div>
            </div>
          )}

          {/* Explicit Confirmation Review Card */}
          {proposal && (
            <div className="stage-box confirmation-box" style={{ marginTop: "0.75rem" }}>
              <div className="confirm-title">
                {proposal.action_type === "reschedule_appointment"
                  ? "Confirm Appointment Reschedule"
                  : "Confirm Appointment Cancellation"}
              </div>
              <p className="muted-copy">{proposal.confirmation_prompt}</p>
              <dl className="summary-grid">
                <div className="summary-row">
                  <dt>Original Appointment</dt>
                  <dd>
                    {proposal.summary.original_provider_name} ({proposal.summary.original_specialty}) ·{" "}
                    {proposal.summary.original_clinic_name} · {proposal.summary.original_slot_label_ist}
                  </dd>
                </div>
                {proposal.action_type === "reschedule_appointment" && (
                  <div className="summary-row">
                    <dt>Proposed Replacement</dt>
                    <dd>
                      {proposal.summary.replacement_provider_name} ({proposal.summary.replacement_specialty}) ·{" "}
                      {proposal.summary.replacement_clinic_name} · {proposal.summary.replacement_slot_label_ist}
                    </dd>
                  </div>
                )}
                {proposal.summary.reason && (
                  <div className="summary-row">
                    <dt>Reason</dt>
                    <dd>{proposal.summary.reason}</dd>
                  </div>
                )}
              </dl>
              <div className="button-row">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || isLockedClinical}
                  onClick={() => void handleConfirmDecision("confirm")}
                >
                  {proposal.action_type === "reschedule_appointment"
                    ? "Confirm Reschedule"
                    : "Confirm Cancellation"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={() => void handleConfirmDecision("reject")}
                >
                  Cancel / Keep Original
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
