import type { WorkflowStage } from "../types/api";

interface JourneyProgressProps {
  workflowStage: WorkflowStage | null;
  consentStatus: string;
  isLockedClinical: boolean;
}

const STANDARD_STEPS: Array<{ key: string; label: string }> = [
  { key: "CONSENT", label: "Consent" },
  { key: "REGISTRATION", label: "Registration" },
  { key: "DEPARTMENT_SELECTION", label: "Department" },
  { key: "SLOT_SELECTION", label: "Slot Selection" },
  { key: "VERIFIED_BOOKING", label: "Verified Booking" },
];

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
}: JourneyProgressProps) {
  const activeIdx = resolveActiveIndex(workflowStage);

  return (
    <section className="card journey-card" aria-label="Patient journey progress">
      <div className="journey-header">
        <div>
          <h2 className="section-heading">Patient Journey</h2>
          <p className="muted-caption">
            Stage: <strong>{workflowStage ?? "NOT STARTED"}</strong> · Consent:{" "}
            <strong>{consentStatus}</strong>
          </p>
        </div>
        {isLockedClinical && (
          <span className="badge badge-danger">Clinical Safety Lock Active</span>
        )}
        {!isLockedClinical && workflowStage === "HANDOFF" && (
          <span className="badge badge-warn">Human Assistance Queued</span>
        )}
      </div>

      <ol className="journey-steps">
        {STANDARD_STEPS.map((step, index) => {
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
