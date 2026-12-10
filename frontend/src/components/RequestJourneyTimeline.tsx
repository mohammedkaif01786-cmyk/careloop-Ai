import {
  buildRequestJourneyStages,
  formatIstTimestamp,
} from "../utils/requestJourneyModel.ts";
import { getUiCopy } from "../utils/i18n.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";
import type {
  BookingOperationResponse,
  ConversationTurnResponse,
  HandoffTicketResult,
  SessionRecoverResponse,
  SessionStatusResponse,
  PendingConfirmationPayload,
} from "../types/api";

interface RequestJourneyTimelineProps {
  sessionId: string | null;
  sessionStatus: SessionStatusResponse | null;
  recoveryData: SessionRecoverResponse | null;
  lastResponse: ConversationTurnResponse | null;
  pendingConfirmation: PendingConfirmationPayload | null;
  bookingResult: BookingOperationResponse | null;
  handoffResult: HandoffTicketResult | null;
  locale?: SpeechLocale;
}

export function RequestJourneyTimeline({
  sessionId,
  sessionStatus,
  recoveryData,
  lastResponse,
  pendingConfirmation,
  bookingResult,
  handoffResult,
  locale = "en-IN",
}: RequestJourneyTimelineProps) {
  const ui = getUiCopy(locale);
  const stages = buildRequestJourneyStages({
    sessionId,
    sessionStatus,
    lastResponse,
    pendingConfirmation,
    bookingResult,
    handoffResult,
    recentEvents: recoveryData?.recent_events,
    locale,
  });

  if (stages.length === 0) {
    return null;
  }

  return (
    <section
      className="card request-journey-card"
      aria-label={ui.journey.timelineHeading}
    >
      <div className="panel-header-row">
        <div>
          <h2 className="section-heading">{ui.journey.timelineHeading}</h2>
          <p className="muted-caption">{ui.journey.timelineSubtitle}</p>
        </div>
        {sessionStatus && (
          <span className="checkpoint-badge">
            {ui.journey.checkpointPrefix} #{sessionStatus.last_checkpoint_seq}
          </span>
        )}
      </div>

      <ol className="timeline-list">
        {stages.map((st) => {
          const istLabel = formatIstTimestamp(st.timestampIso);
          return (
            <li key={st.id} className={`timeline-item status-${st.status}`}>
              <span className="timeline-dot" aria-hidden="true" />
              <div className="timeline-body">
                <div className="timeline-head">
                  <span className="timeline-title">{st.title}</span>
                  <span className={`timeline-pill pill-${st.track}`}>
                    {st.track === "booking"
                      ? ui.journey.tracks.booking
                      : st.track === "recovery"
                      ? ui.journey.tracks.recovery
                      : ui.journey.tracks.handoff}
                  </span>
                </div>
                <p className="timeline-detail">{st.detail}</p>
                {(istLabel || st.referenceId) && (
                  <div className="timeline-meta">
                    {istLabel && <span>{istLabel}</span>}
                    {st.referenceId && (
                      <span>
                        {ui.journey.refLabel}: <code>{st.referenceId}</code>
                      </span>
                    )}
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
