import type { EmergencyGuidanceAlert, HandoffTicketResult } from "../types/api";
import { getUiCopy, localizeHandoffQueueName } from "../utils/i18n.ts";
import { formatTicketDeliveryStateLabel } from "../utils/safetyAndRecovery.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";

interface EmergencyGuidanceBannerProps {
  emergency: EmergencyGuidanceAlert;
  isLockedClinical: boolean;
  handoff?: HandoffTicketResult | null;
  locale?: SpeechLocale;
}

export function EmergencyGuidanceBanner({
  emergency,
  isLockedClinical,
  handoff,
  locale = "en-IN",
}: EmergencyGuidanceBannerProps) {
  const ui = getUiCopy(locale);

  return (
    <section
      className="emergency-banner"
      role="alert"
      aria-live="assertive"
      aria-label={ui.emergency.title}
    >
      <div className="emergency-top">
        <span className="emergency-code-pill">
          {ui.emergency.codePrefix} {emergency.code || "112"}
        </span>
        {isLockedClinical && (
          <span className="lock-pill">{ui.emergency.lockPill}</span>
        )}
      </div>

      <h2 className="emergency-title">{ui.emergency.title}</h2>
      <p className="emergency-message">{emergency.message}</p>

      {handoff && (
        <div className="emergency-handoff-box">
          <div>
            <strong>{ui.emergency.handoffStatus}:</strong>{" "}
            <span>{formatTicketDeliveryStateLabel(handoff.delivery_state, locale)}</span>
          </div>
          {handoff.destination_queue && (
            <div>
              <strong>{ui.emergency.queueLabel}:</strong>{" "}
              {localizeHandoffQueueName(handoff.destination_queue, locale)}{" "}
              <span className="muted-inline">{ui.emergency.queueDemoNote}</span>
            </div>
          )}
          {handoff.ticket_id && (
            <div>
              <strong>{ui.emergency.ticketRef}:</strong> <code>{handoff.ticket_id}</code>
            </div>
          )}
          {!handoff.staff_acknowledged && (
            <div className="muted-inline">{ui.emergency.unacknowledgedWarning}</div>
          )}
        </div>
      )}

      <p className="emergency-disclaimer">
        {locale === "en-IN"
          ? emergency.scopeNotice ?? ui.emergency.disclaimer
          : ui.emergency.disclaimer}
      </p>
    </section>
  );
}
