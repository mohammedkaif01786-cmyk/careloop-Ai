import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import type {
  AfterHoursStatusResponse,
  CallbackClinicItem,
  CallbackOperationResponse,
  CallbackProposeResponse,
  DepartmentQueueKey,
  PatientCallbacksResponse,
} from "../types/api";
import type { SpeechLocale } from "../utils/voiceController";

export interface CallbackVerifiedEvent {
  kind: "confirm" | "cancel";
  key: string;
  message: string;
  clinicName?: string | null;
}

interface CallbackAndSupportCardProps {
  sessionId: string | null;
  sessionToken: string | null;
  locale: SpeechLocale;
  isLockedClinical: boolean;
  onRequestHumanAssistance: () => void;
  onCallbackVerified?: (event: CallbackVerifiedEvent) => void;
}

const COPY: Record<
  SpeechLocale,
  {
    title: string;
    humanBtn: string;
    callbackBtn: string;
    myCallbacksBtn: string;
    consentLabel: string;
    submitReviewBtn: string;
    confirmBtn: string;
    cancelBtn: string;
  }
> = {
  "en-IN": {
    title: "Human Assistance, Callbacks & After-Hours Support",
    humanBtn: "Request Human Assistance",
    callbackBtn: "Request Callback",
    myCallbacksBtn: "My Callback Requests",
    consentLabel: "I consent to hospital demo staff contacting this synthetic number during the selected window.",
    submitReviewBtn: "Review Callback Request",
    confirmBtn: "Confirm Callback Request",
    cancelBtn: "Cancel",
  },
  "hi-IN": {
    title: "मानव सहायता, कॉलबैक और आफ्टर-आवर्स सहायता",
    humanBtn: "मानव सहायता अनुरोध",
    callbackBtn: "कॉलबैक अनुरोध",
    myCallbacksBtn: "मेरे कॉलबैक अनुरोध",
    consentLabel: "मैं चुने गए समय पर इस डेमो नंबर पर संपर्क करने की सहमति देता/देती हूँ।",
    submitReviewBtn: "कॉलबैक समीक्षा करें",
    confirmBtn: "कॉलबैक पुष्टि करें",
    cancelBtn: "रद्द करें",
  },
  "kn-IN": {
    title: "ಮಾನವ ಸಹಾಯ, ಕಾಲ್‌ಬ್ಯಾಕ್ ಮತ್ತು ಆಫ್ಟರ್-ಅವರ್ಸ್ ಬೆಂಬಲ",
    humanBtn: "ಮಾನವ ಸಹಾಯ ವಿನಂತಿಸಿ",
    callbackBtn: "ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಸಿ",
    myCallbacksBtn: "ನನ್ನ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಗಳು",
    consentLabel: "ಆಯ್ಕೆ ಮಾಡಿದ ಸಮಯದಲ್ಲಿ ಈ ಡೆಮೋ ಸಂಖ್ಯೆಗೆ ಸಂಪರ್ಕಿಸಲು ನಾನು ಸಮ್ಮತಿಸುತ್ತೇನೆ.",
    submitReviewBtn: "ಕಾಲ್‌ಬ್ಯಾಕ್ ಪರಿಶೀಲಿಸಿ",
    confirmBtn: "ಕಾಲ್‌ಬ್ಯಾಕ್ ದೃಢೀಕರಿಸಿ",
    cancelBtn: "ರದ್ದುಮಾಡಿ",
  },
};

export function CallbackAndSupportCard({
  sessionId,
  sessionToken,
  locale,
  isLockedClinical,
  onRequestHumanAssistance,
  onCallbackVerified,
}: CallbackAndSupportCardProps) {
  const copy = COPY[locale] ?? COPY["en-IN"];
  const [panel, setPanel] = useState<"closed" | "form" | "list">("closed");
  const [clinics, setClinics] = useState<CallbackClinicItem[]>([]);
  const [clinicsLoading, setClinicsLoading] = useState(false);
  const [clinicsError, setClinicsError] = useState<string | null>(null);
  const [clinicId, setClinicId] = useState("");
  const [deptQueue, setDeptQueue] = useState<DepartmentQueueKey>("reception");
  const [reason, setReason] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [consentGiven, setConsentGiven] = useState(false);
  const [afterHours, setAfterHours] = useState<AfterHoursStatusResponse | null>(null);
  const [afterHoursLoading, setAfterHoursLoading] = useState(false);
  const [proposal, setProposal] = useState<CallbackProposeResponse | null>(null);
  const [receipt, setReceipt] = useState<CallbackOperationResponse | null>(null);
  const [myList, setMyList] = useState<PatientCallbacksResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const afterHoursReqSeqRef = useRef(0);

  const loadClinics = useCallback(async () => {
    setClinicsLoading(true);
    setClinicsError(null);
    try {
      const res = await careloopApi.listCallbackClinics();
      const list = Array.isArray(res.clinics) ? res.clinics : [];
      setClinics(list);
      setClinicId((prev) => {
        if (prev && list.some((c) => c.clinic_id === prev)) {
          return prev;
        }
        return list[0]?.clinic_id ?? "";
      });
    } catch (err) {
      setClinics([]);
      setClinicId("");
      setAfterHours(null);
      setClinicsError(
        err instanceof ApiClientError ? err.message : "Could not load hospital clinic list.",
      );
    } finally {
      setClinicsLoading(false);
    }
  }, []);

  const loadAfterHours = useCallback(async (cid: string) => {
    if (!cid) {
      setAfterHours(null);
      return;
    }
    const reqSeq = ++afterHoursReqSeqRef.current;
    setAfterHoursLoading(true);
    setAfterHours(null);
    try {
      const res = await careloopApi.getAfterHoursStatus(cid, locale);
      if (reqSeq !== afterHoursReqSeqRef.current) return;
      setAfterHours(res);
    } catch (err) {
      if (reqSeq !== afterHoursReqSeqRef.current) return;
      setAfterHours(null);
      setError(
        err instanceof ApiClientError ? err.message : "Could not load clinic callback hours.",
      );
    } finally {
      if (reqSeq === afterHoursReqSeqRef.current) {
        setAfterHoursLoading(false);
      }
    }
  }, [locale]);

  useEffect(() => {
    if (panel === "form") {
      void loadClinics();
    }
  }, [panel, loadClinics]);

  useEffect(() => {
    if (panel === "form" && clinicId) {
      void loadAfterHours(clinicId);
    }
  }, [panel, clinicId, loadAfterHours]);

  const loadMyCallbacks = useCallback(async () => {
    if (!sessionId || !sessionToken) return;
    setBusy(true);
    setError(null);
    try {
      const res = await careloopApi.listMyCallbacks(sessionId, sessionToken);
      setMyList(res);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load callback requests.");
    } finally {
      setBusy(false);
    }
  }, [sessionId, sessionToken]);

  const handlePropose = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sessionId || !sessionToken || !clinicId || !afterHours || afterHours.clinic_id !== clinicId) {
      return;
    }
    setBusy(true);
    setError(null);
    setProposal(null);
    setReceipt(null);
    try {
      const prop = await careloopApi.proposeCallback(
        {
          session_id: sessionId,
          clinic_id: clinicId,
          department_queue: deptQueue,
          reason: reason.trim(),
          contact_phone: contactPhone.trim(),
          callback_consent_given: consentGiven,
          preferred_window_start: afterHours.next_callback_window_start_utc,
          preferred_window_end: afterHours.next_callback_window_end_utc,
          preferred_language: locale,
        },
        sessionToken,
      );
      setProposal(prop);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not stage callback request.");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async (decision: "confirm" | "reject") => {
    if (!sessionId || !sessionToken || !proposal) return;
    setBusy(true);
    setError(null);
    try {
      const res = await careloopApi.confirmCallback(
        {
          session_id: sessionId,
          confirmation_token: proposal.confirmation_token,
          decision,
        },
        sessionToken,
        `cb-${proposal.operation_id}-${decision}`,
      );
      setReceipt(res);
      setProposal(null);
      if (decision === "confirm" && res.verified_post_commit) {
        onCallbackVerified?.({
          kind: "confirm",
          key: `callback-confirm:${res.operation_id}`,
          message: res.message,
          clinicName: proposal.summary.clinic_name,
        });
        setReason("");
        setPanel("list");
        void loadMyCallbacks();
      }
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not confirm callback request.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card" aria-label={copy.title} data-testid="callback-support-card">
      <div className="panel-header-row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        <h2 className="section-heading" style={{ marginBottom: 0 }}>
          {copy.title}
        </h2>
        <div className="button-row" style={{ margin: 0, flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isLockedClinical || busy}
            onClick={onRequestHumanAssistance}
          >
            {copy.humanBtn}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!sessionId || !sessionToken || isLockedClinical || busy}
            onClick={() => setPanel((p) => (p === "form" ? "closed" : "form"))}
          >
            {copy.callbackBtn}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!sessionId || !sessionToken || busy}
            onClick={() => {
              const next = panel === "list" ? "closed" : "list";
              setPanel(next);
              if (next === "list") void loadMyCallbacks();
            }}
          >
            {copy.myCallbacksBtn}
          </button>
        </div>
      </div>

      {error && (
        <div className="inline-stage-error" role="alert" style={{ marginTop: "0.5rem" }}>
          {error}
        </div>
      )}

      {receipt && (
        <div className="collected-box" role="status" style={{ marginTop: "0.5rem" }}>
          <strong>{receipt.verified_post_commit ? "Verified:" : "Update:"}</strong> {receipt.message}
        </div>
      )}

      {panel === "form" && (
        <div className="stage-box" style={{ marginTop: "0.7rem" }}>
          {afterHours && (
            <div className="collected-box" style={{ marginBottom: "0.6rem", fontSize: "0.82rem" }}>
              <div>
                <strong>{afterHours.is_open ? "Clinic Open" : "After-Hours Mode"}</strong> ({afterHours.current_time_ist}):{" "}
                {afterHours.notice}
              </div>
              <div className="muted-caption" style={{ marginTop: "0.2rem" }}>
                {afterHours.urgent_safety_notice}
              </div>
            </div>
          )}

          {!proposal ? (
            <form onSubmit={handlePropose} className="structured-form">
              {clinicsError && (
                <div className="inline-stage-error" role="alert" style={{ marginBottom: "0.5rem" }}>
                  {clinicsError}{" "}
                  <button
                    type="button"
                    className="btn btn-secondary"
                    style={{ marginLeft: "0.4rem", padding: "0.2rem 0.5rem", fontSize: "0.8rem" }}
                    onClick={() => void loadClinics()}
                    disabled={clinicsLoading}
                  >
                    Retry
                  </button>
                </div>
              )}
              {!clinicsLoading && !clinicsError && clinics.length === 0 && (
                <p className="muted-copy" role="status">
                  No eligible clinics are currently available for callback requests.
                </p>
              )}
              <div className="form-grid">
                <label className="field-label">
                  Clinic
                  <select
                    value={clinicId}
                    onChange={(e) => {
                      setClinicId(e.target.value);
                      setProposal(null);
                      setError(null);
                    }}
                    disabled={busy || clinicsLoading || clinics.length === 0}
                  >
                    {clinicsLoading ? (
                      <option value="">Loading clinics...</option>
                    ) : clinics.length === 0 ? (
                      <option value="">No clinics available</option>
                    ) : (
                      clinics.map((c) => (
                        <option key={c.clinic_id} value={c.clinic_id}>{c.name}</option>
                      ))
                    )}
                  </select>
                </label>
                <label className="field-label">
                  Department Queue
                  <select
                    value={deptQueue}
                    onChange={(e) => {
                      setDeptQueue(e.target.value as DepartmentQueueKey);
                      setProposal(null);
                    }}
                    disabled={busy}
                  >
                    <option value="reception">Reception</option>
                    <option value="appointment_assistance">Appointment Assistance</option>
                    <option value="billing_insurance">Billing &amp; Insurance</option>
                    <option value="diagnostics">Diagnostics</option>
                  </select>
                </label>
                <label className="field-label">
                  Contact Phone (10-digit synthetic)
                  <input
                    type="tel"
                    placeholder="9900007722"
                    value={contactPhone}
                    onChange={(e) => {
                      setContactPhone(e.target.value);
                      setProposal(null);
                    }}
                    disabled={busy}
                    required
                  />
                </label>
                <label className="field-label">
                  Reason for Callback
                  <input
                    type="text"
                    placeholder="e.g., Billing question or appointment help"
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                      setProposal(null);
                    }}
                    disabled={busy}
                    required
                  />
                </label>
              </div>
              {afterHoursLoading && (
                <p className="muted-caption">Loading eligible callback window...</p>
              )}
              {afterHours && afterHours.clinic_id === clinicId && (
                <p className="muted-caption">
                  Next eligible IST window: <strong>{afterHours.next_callback_window_label_ist}</strong>
                </p>
              )}
              <label style={{ display: "flex", gap: "0.4rem", alignItems: "center", fontSize: "0.84rem" }}>
                <input
                  type="checkbox"
                  checked={consentGiven}
                  onChange={(e) => {
                    setConsentGiven(e.target.checked);
                    setProposal(null);
                  }}
                  disabled={busy}
                />
                {copy.consentLabel}
              </label>
              <div className="button-row" style={{ marginTop: "0.5rem" }}>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={
                    busy ||
                    clinicsLoading ||
                    afterHoursLoading ||
                    !clinicId ||
                    !afterHours ||
                    afterHours.clinic_id !== clinicId
                  }
                >
                  {copy.submitReviewBtn}
                </button>
              </div>
            </form>
          ) : (
            <div className="confirmation-box">
              <p className="muted-copy">{proposal.confirmation_prompt}</p>
              <p className="muted-caption">{proposal.summary.disclaimer}</p>
              <div className="button-row">
                <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void handleConfirm("confirm")}>
                  {copy.confirmBtn}
                </button>
                <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void handleConfirm("reject")}>
                  {copy.cancelBtn}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {panel === "list" && (
        <div className="stage-box" style={{ marginTop: "0.7rem" }}>
          {!myList || myList.callbacks.length === 0 ? (
            <p className="muted-copy">No callback requests found for this session.</p>
          ) : (
            <div style={{ display: "grid", gap: "0.5rem" }}>
              {myList.callbacks.map((cb) => (
                <div key={cb.callback_id} className="collected-box" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.4rem" }}>
                  <div>
                    <strong>{cb.callback_reference}</strong> · {cb.department_queue.replace("_", " ")} ·{" "}
                    <strong>{cb.status}</strong>
                    <div className="muted-caption">
                      {cb.clinic_name} · Window: {cb.preferred_window_label_ist} · Reason: {cb.reason}
                    </div>
                  </div>
                  {cb.status !== "completed" && cb.status !== "cancelled" && sessionId && sessionToken && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await careloopApi.cancelCallback(
                            cb.callback_id,
                            { session_id: sessionId, confirm_cancel: true },
                            sessionToken,
                          );
                          onCallbackVerified?.({
                            kind: "cancel",
                            key: `callback-cancel:${cb.callback_id}`,
                            message: `Callback request ${cb.callback_reference} has been cancelled.`,
                            clinicName: cb.clinic_name,
                          });
                          void loadMyCallbacks();
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      {copy.cancelBtn}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
