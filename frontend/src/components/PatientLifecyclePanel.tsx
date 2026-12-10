import { useState } from "react";
import type {
  ActivePatientContextSummary,
  ConversationAppointmentSummaryItem,
  FamilyRelationship,
  NotificationInboxResponse,
  WorkflowStage,
} from "../types/api";
import { getUiCopy, localizeDepartmentName } from "../utils/i18n.ts";
import { formatDateDDMMYYYY } from "../utils/voiceSpeechNormalizer.ts";
import type { SpeechLocale } from "../utils/voiceController.ts";

interface PatientLifecyclePanelProps {
  sessionId: string | null;
  stage: WorkflowStage | null;
  consentGranted: boolean;
  isLockedClinical: boolean;
  hasUnresolvedOperation: boolean;
  busy: boolean;
  locale: SpeechLocale;
  activeContext: ActivePatientContextSummary | null;
  sessionAppointments: ConversationAppointmentSummaryItem[];
  inbox: NotificationInboxResponse | null;
  syntheticAccessCode: string | null;
  onDismissAccessCode: () => void;
  onBookAnotherSelf: () => Promise<void>;
  onSwitchNewFamily: (params: {
    relationship: FamilyRelationship;
    representativeConsent: boolean;
    minorGuardianConsent: boolean;
  }) => Promise<void>;
  onVerifyReturning: (params: {
    accessCode: string;
    relationship: FamilyRelationship;
    representativeConsent?: boolean;
    minorGuardianConsent?: boolean;
  }) => Promise<void>;
  onStartFollowupRebooking: (followupId: string) => Promise<void>;
  onReportConditionalReady: (followupId: string) => Promise<void>;
  onUpdateReminderPreferences: (action: "grant" | "decline" | "revoke") => Promise<void>;
  onSnoozeReminders: () => Promise<void>;
  onMarkNotificationRead: (notificationId: string) => Promise<void>;
  onQuickMessage: (message: string) => Promise<void>;
  onEndConversation: () => Promise<void>;
}

const RELATIONSHIPS: FamilyRelationship[] = [
  "mother",
  "father",
  "spouse",
  "brother",
  "sister",
  "child",
  "other",
];

export function PatientLifecyclePanel({
  sessionId,
  stage,
  consentGranted,
  isLockedClinical,
  hasUnresolvedOperation,
  busy,
  locale,
  activeContext,
  sessionAppointments,
  inbox,
  syntheticAccessCode,
  onDismissAccessCode,
  onBookAnotherSelf,
  onSwitchNewFamily,
  onVerifyReturning,
  onStartFollowupRebooking,
  onReportConditionalReady,
  onUpdateReminderPreferences,
  onSnoozeReminders,
  onMarkNotificationRead,
  onQuickMessage,
  onEndConversation,
}: PatientLifecyclePanelProps) {
  const ui = getUiCopy(locale);
  const lc = ui.lifecycle;

  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [switcherMode, setSwitcherMode] = useState<"returning" | "family">("returning");
  const [accessCode, setAccessCode] = useState("");
  const [relationship, setRelationship] = useState<FamilyRelationship>("mother");
  const [repConsent, setRepConsent] = useState(false);
  const [guardianConsent, setGuardianConsent] = useState(false);
  const [inboxOpen, setInboxOpen] = useState(true);
  const [apptsOpen, setApptsOpen] = useState(true);

  if (!sessionId) {
    return null;
  }

  const controlsDisabled = busy || isLockedClinical || hasUnresolvedOperation || !consentGranted;
  const activeRelLabel = lc.relationships[activeContext?.relationship ?? "self"] ?? "Self";
  const activeAuthLabel =
    lc.authStatuses[activeContext?.authorization_status ?? "pending"] ?? "Pending";

  const pickLocalizedNotification = (n: NotificationInboxResponse["notifications"][number]) => {
    if (locale === "hi-IN") return { title: n.title_hi, body: n.body_hi };
    if (locale === "kn-IN") return { title: n.title_kn, body: n.body_kn };
    return { title: n.title_en, body: n.body_en };
  };

  return (
    <div className="lifecycle-stack">
      {/* A. Active Patient Context Indicator */}
      <section className="card lifecycle-context-card" aria-label={lc.currentlyBookingFor}>
        <div className="panel-header-row">
          <div>
            <span className="muted-caption">{lc.currentlyBookingFor}:</span>{" "}
            <strong>{activeContext?.display_name ?? lc.unregisteredLabel}</strong>
            <div className="context-meta-row">
              <span className="pill-badge">
                {lc.relationshipLabel}: {activeRelLabel}
              </span>
              <span className="pill-badge pill-teal">
                {lc.authorizationLabel}: {activeAuthLabel}
              </span>
              {activeContext?.patient_id && (
                <span className="pill-badge">{lc.separateProfileNote}</span>
              )}
              {activeContext?.active_request_label && (
                <span className="pill-badge">
                  {localizeDepartmentName(activeContext.active_request_label, locale)}
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={busy || isLockedClinical || hasUnresolvedOperation}
            onClick={() => setSwitcherOpen((prev) => !prev)}
          >
            {switcherOpen ? lc.closeSwitcherBtn : lc.switchPatientBtn}
          </button>
        </div>

        {/* One-time synthetic returning pass shown immediately after registration */}
        {syntheticAccessCode && (
          <div className="info-note-box synthetic-pass-box" role="status">
            <div className="panel-header-row">
              <strong>{lc.syntheticPassBannerTitle}</strong>
              <button type="button" className="btn-link" onClick={onDismissAccessCode}>
                ✕
              </button>
            </div>
            <p className="muted-caption">{lc.syntheticPassBannerNote}</p>
            <code className="access-code-display">{syntheticAccessCode}</code>
          </div>
        )}

        {/* Returning Patient / Multi-Patient Family Context Switcher */}
        {switcherOpen && (
          <div className="switcher-drawer">
            <div className="button-row compact">
              <button
                type="button"
                className={`btn btn-sm ${switcherMode === "returning" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setSwitcherMode("returning")}
              >
                {lc.returningPatientModeBtn}
              </button>
              <button
                type="button"
                className={`btn btn-sm ${switcherMode === "family" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setSwitcherMode("family")}
              >
                {lc.familyMemberModeBtn}
              </button>
              {(activeContext?.caller_patient_id || activeContext?.patient_id) && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={controlsDisabled}
                  onClick={async () => {
                    await onBookAnotherSelf();
                    setSwitcherOpen(false);
                  }}
                >
                  {lc.bookAnotherSelfBtn}
                </button>
              )}
            </div>

            {switcherMode === "returning" ? (
              <form
                className="inline-form-stack"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!accessCode.trim() || controlsDisabled) return;
                  await onVerifyReturning({
                    accessCode: accessCode.trim(),
                    relationship: "self",
                  });
                  setAccessCode("");
                  setSwitcherOpen(false);
                }}
              >
                <p className="muted-caption">{lc.returningPrivacyNote}</p>
                <label className="field-label">
                  {lc.accessCodeLabel}
                  <input
                    type="text"
                    value={accessCode}
                    onChange={(e) => setAccessCode(e.target.value)}
                    placeholder={lc.accessCodePlaceholder}
                    required
                  />
                </label>
                <button
                  type="submit"
                  className="btn btn-primary btn-sm"
                  disabled={controlsDisabled || !accessCode.trim()}
                >
                  {lc.verifyReturningBtn}
                </button>
              </form>
            ) : (
              <div className="inline-form-stack">
                <label className="field-label">
                  {lc.selectRelationshipLabel}
                  <select
                    value={relationship}
                    onChange={(e) => setRelationship(e.target.value as FamilyRelationship)}
                  >
                    {RELATIONSHIPS.map((r) => (
                      <option key={r} value={r}>
                        {lc.relationships[r] ?? r}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="checkbox-row">
                  <input
                    type="checkbox"
                    checked={repConsent}
                    onChange={(e) => setRepConsent(e.target.checked)}
                  />
                  <span>{lc.repConsentLabel}</span>
                </label>

                {relationship === "child" && (
                  <label className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={guardianConsent}
                      onChange={(e) => setGuardianConsent(e.target.checked)}
                    />
                    <span>{lc.guardianConsentLabel}</span>
                  </label>
                )}

                <label className="field-label">
                  {lc.accessCodeLabel} (optional for returning family)
                  <input
                    type="text"
                    value={accessCode}
                    onChange={(e) => setAccessCode(e.target.value)}
                    placeholder={lc.accessCodePlaceholder}
                  />
                </label>

                <div className="button-row compact">
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={
                      controlsDisabled ||
                      !repConsent ||
                      (relationship === "child" && !guardianConsent)
                    }
                    onClick={async () => {
                      await onSwitchNewFamily({
                        relationship,
                        representativeConsent: repConsent,
                        minorGuardianConsent: guardianConsent,
                      });
                      setSwitcherOpen(false);
                    }}
                  >
                    {lc.startFamilyNewBtn}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={
                      controlsDisabled ||
                      !accessCode.trim() ||
                      !repConsent ||
                      (relationship === "child" && !guardianConsent)
                    }
                    onClick={async () => {
                      await onVerifyReturning({
                        accessCode: accessCode.trim(),
                        relationship,
                        representativeConsent: repConsent,
                        minorGuardianConsent: guardianConsent,
                      });
                      setAccessCode("");
                      setSwitcherOpen(false);
                    }}
                  >
                    {lc.startFamilyReturningBtn}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* B. Post-Booking Continuation Options */}
      {stage === "VERIFIED_BOOKING" && !isLockedClinical && (
        <section className="card post-booking-card" aria-label={lc.postBookingTitle}>
          <h3 className="section-heading">{lc.postBookingTitle}</h3>
          <p className="muted-copy">{lc.postBookingSubtitle}</p>
          <div className="button-row compact">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={controlsDisabled}
              onClick={() => void onBookAnotherSelf()}
            >
              {lc.bookAnotherSelfBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={controlsDisabled}
              onClick={() => {
                setSwitcherMode("family");
                setSwitcherOpen(true);
              }}
            >
              {lc.familyMemberModeBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setInboxOpen(true)}
            >
              {lc.bookFollowupBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setApptsOpen(true)}
            >
              {lc.viewAppointmentsBtn}
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy}
              onClick={() => void onQuickMessage(ui.hero.quickHandoffMsg)}
            >
              {lc.speakStaffBtn}
            </button>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={busy}
              onClick={() => void onEndConversation()}
            >
              {lc.endConversationBtn}
            </button>
          </div>
        </section>
      )}

      {/* C. Authorized Conversation Appointments Summary */}
      {sessionAppointments.length > 0 && (
        <section className="card lifecycle-appts-card" aria-label={lc.verifiedAppointmentsTitle}>
          <div className="panel-header-row">
            <h3 className="section-heading">
              {lc.verifiedAppointmentsTitle} ({sessionAppointments.length})
            </h3>
            <button
              type="button"
              className="btn-link"
              onClick={() => setApptsOpen((p) => !p)}
            >
              {apptsOpen ? "▾" : "▸"}
            </button>
          </div>
          {apptsOpen && (
            <ul className="compact-list">
              {sessionAppointments.map((a) => (
                <li key={a.appointment_id} className="slot-item compact-summary-item">
                  <div>
                    <strong>{a.patient_name}</strong> ({lc.relationships[a.relationship] ?? a.relationship}) ·{" "}
                    {localizeDepartmentName(a.specialty, locale)}
                    <div className="muted-caption">
                      {a.provider_name} · {a.clinic_name} · {a.slot_label_ist}
                    </div>
                  </div>
                  <span className="pill-badge pill-teal">{ui.receipt.verifiedSeal}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* D / E / F. Authorized Follow-Up & Reminder Notification Inbox */}
      {activeContext?.patient_id && inbox && (
        <section className="card lifecycle-inbox-card" aria-label={lc.inboxTitle}>
          <div className="panel-header-row">
            <div>
              <h3 className="section-heading">
                {lc.inboxTitle} ({lc.unreadLabel(inbox.unread_count)})
              </h3>
              <p className="muted-caption">{lc.inAppChannelNote}</p>
            </div>
            <button
              type="button"
              className="btn-link"
              onClick={() => setInboxOpen((p) => !p)}
            >
              {inboxOpen ? "▾" : "▸"}
            </button>
          </div>

          {inboxOpen && (
            <div className="inline-form-stack">
              <div className="stage-box compact-prefs-box">
                <div className="panel-header-row">
                  <span>
                    <strong>{lc.reminderConsentTitle}:</strong>{" "}
                    {lc.reminderConsents[inbox.preferences.reminder_consent_status] ??
                      inbox.preferences.reminder_consent_status}
                  </span>
                  <div className="button-row compact">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={busy}
                      onClick={() => void onUpdateReminderPreferences("grant")}
                    >
                      {lc.grantRemindersBtn}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={busy}
                      onClick={() => void onSnoozeReminders()}
                    >
                      {lc.snooze24hBtn}
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger-outline btn-sm"
                      disabled={busy}
                      onClick={() => void onUpdateReminderPreferences("revoke")}
                    >
                      {lc.revokeRemindersBtn}
                    </button>
                  </div>
                </div>
              </div>

              {inbox.followups.map((fu) => {
                const canBook =
                  fu.status === "scheduled" ||
                  fu.status === "due" ||
                  fu.status === "overdue" ||
                  fu.status === "booking_in_progress";
                return (
                  <div key={fu.id} className="slot-item followup-item-card">
                    <div>
                      <strong>
                        {localizeDepartmentName(fu.specialty, locale)} · {fu.provider_name}
                      </strong>
                      <div className="muted-caption">
                        {lc.followupStatusLabel}:{" "}
                        <strong>{lc.followupStatuses[fu.status] ?? fu.status}</strong>
                        {fu.recommended_date_display
                          ? ` · ${lc.recommendedDateLabel}: ${fu.recommended_date_display}`
                          : fu.condition_label
                          ? ` · ${fu.condition_label}`
                          : ""}
                      </div>
                    </div>
                    <div className="button-row compact">
                      {canBook && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          disabled={controlsDisabled}
                          onClick={() => void onStartFollowupRebooking(fu.id)}
                        >
                          {lc.bookFollowupActionBtn}
                        </button>
                      )}
                      {fu.status === "awaiting_clarification" && !fu.patient_reported_ready && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={busy}
                          onClick={() => void onReportConditionalReady(fu.id)}
                        >
                          {lc.notifyReadyBtn}
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}

              {inbox.notifications.length === 0 ? (
                <p className="muted-caption">{lc.noNotificationsYet}</p>
              ) : (
                <ul className="compact-list">
                  {inbox.notifications.map((n) => {
                    const copy = pickLocalizedNotification(n);
                    return (
                      <li
                        key={n.id}
                        className={`slot-item ${n.is_read ? "" : "unread-notification"}`}
                      >
                        <div>
                          <strong>{copy.title}</strong>{" "}
                          {n.recommended_date_display
                            ? `(${n.recommended_date_display})`
                            : ""}
                          <div className="muted-caption">
                            {copy.body}
                            {" · "}
                            {formatDateDDMMYYYY(n.created_at)}
                          </div>
                        </div>
                        {!n.is_read && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={busy}
                            onClick={() => void onMarkNotificationRead(n.id)}
                          >
                            {lc.markReadBtn}
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
