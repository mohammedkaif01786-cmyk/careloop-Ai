import type { EmergencyGuidanceAlert, HandoffTicketResult } from "../types/api";
import { formatTicketDeliveryStateLabel } from "../utils/safetyAndRecovery.ts";

interface EmergencyGuidanceBannerProps {
  emergency: EmergencyGuidanceAlert;
  isLockedClinical: boolean;
  handoff?: HandoffTicketResult | null;
}

export function EmergencyGuidanceBanner({
  emergency,
  isLockedClinical,
  handoff,
}: EmergencyGuidanceBannerProps) {
  return (
    <section
      className="emergency-banner"
      role="alert"
      aria-live="assertive"
      aria-label="Emergency safety guidance"
    >
      <div className="emergency-top">
        <span className="emergency-code-pill">EMERGENCY {emergency.code || "112"}</span>
        {isLockedClinical && (
          <span className="lock-pill">Automated Booking Locked (Clinical Safety)</span>
        )}
      </div>

      <h2 className="emergency-title">Immediate Medical Attention Guidance</h2>
      <p className="emergency-message">{emergency.message}</p>

      {handoff && (
        <div className="emergency-handoff-box">
          <div>
            <strong>Handoff Status:</strong>{" "}
            <span>{formatTicketDeliveryStateLabel(handoff.delivery_state)}</span>
          </div>
          {handoff.destination_queue && (
            <div>
              <strong>Demonstration Queue Label:</strong> {handoff.destination_queue}{" "}
              <span className="muted-inline">(demonstration label — not live hospital monitoring)</span>
            </div>
          )}
          {handoff.ticket_id && (
            <div>
              <strong>Ticket Reference:</strong> <code>{handoff.ticket_id}</code>
            </div>
          )}
          <div>{handoff.status_message}</div>
          {!handoff.staff_acknowledged && (
            <div className="muted-inline">
              No live staff acknowledgement has been received. If this is a medical emergency, dial{" "}
              <strong>112</strong> directly.
            </div>
          )}
        </div>
      )}

      <p className="emergency-disclaimer">
        {emergency.scopeNotice ??
          "CareLoop AI is an administrative receptionist prototype, not a diagnostic or clinical triage system."}
      </p>
    </section>
  );
}
