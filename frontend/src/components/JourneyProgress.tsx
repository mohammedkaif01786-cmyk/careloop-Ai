import type { WorkflowStage } from "../types/api";
import { getUiCopy } from "../utils/i18n.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";

interface JourneyProgressProps {
  workflowStage: WorkflowStage | null;
  consentStatus: string;
  isLockedClinical: boolean;
  locale?: SpeechLocale;
}

function resolveActiveIndex(stage: WorkflowStage | null): number {
  switch (stage) {
    case "GREETING":
    case "CONSENT":
      return 0;
    case "REGISTRATION":
    case "REGISTRATION_CONFIRMATION":
      return 1;
    case "DEPARTMENT_SELECTION":
      return 2;
    case "SLOT_SELECTION":
    case "BOOKING_CONFIRMATION":
      return 3;
    case "VERIFIED_BOOKING":
      return 4;
    default:
      return -1;
  }
}

export function JourneyProgress({
  workflowStage,
  consentStatus,
  isLockedClinical,
  locale = "en-IN",
}: JourneyProgressProps) {
  const ui = getUiCopy(locale);
  const activeIdx = resolveActiveIndex(workflowStage);
  const stageLabel = workflowStage
    ? ui.journey.stageNames[workflowStage] ?? workflowStage
    : ui.journey.stageNames.NOT_STARTED;
  const consentLabel = ui.journey.consentValues[consentStatus] ?? consentStatus;

  return (
    <section className="card journey-card" aria-label={ui.journey.heading}>
      <div className="journey-header">
        <div>
          <h2 className="section-heading">{ui.journey.heading}</h2>
          <p className="muted-caption">
            {ui.journey.stepLabel}: <strong>{stageLabel}</strong> · {ui.journey.consentLabel}:{" "}
            <strong>{consentLabel}</strong>
          </p>
        </div>
        {isLockedClinical && (
          <span className="badge badge-danger">{ui.journey.lockActive}</span>
        )}
        {!isLockedClinical && workflowStage === "HANDOFF" && (
          <span className="badge badge-warn">{ui.journey.handoffQueued}</span>
        )}
      </div>

      <ol className="journey-steps">
        {ui.journey.steps.map((step, index) => {
          const isCompleted = activeIdx > index || (activeIdx === 4 && index === 4);
          const isCurrent = activeIdx === index && workflowStage !== "VERIFIED_BOOKING";
          const stateClass = isCompleted
            ? "completed"
            : isCurrent
            ? "current"
            : "upcoming";
          return (
            <li key={step.key} className={`journey-step ${stateClass}`}>
              <span className="step-dot" aria-hidden="true">
                {isCompleted ? "✓" : index + 1}
              </span>
              <span className="step-label">{step.label}</span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
