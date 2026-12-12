import { useCallback, useEffect, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import type { LabReportStatus, PatientLabReportsResponse } from "../types/api";
import type { SpeechLocale } from "../utils/voiceController";

interface MyReportsCardProps {
  sessionId: string | null;
  sessionToken: string | null;
  patientId: string | null;
  activeContextId: string | null;
  locale: SpeechLocale;
  isLockedClinical: boolean;
}

const COPY: Record<
  SpeechLocale,
  {
    title: string;
    subtitle: string;
    openBtn: string;
    hideBtn: string;
    demoBadge: string;
    loading: string;
    empty: string;
    refLabel: string;
    collectedLabel: string;
    expectedLabel: string;
    readyLabel: string;
    unavailable: string;
    statuses: Record<LabReportStatus, string>;
  }
> = {
  "en-IN": {
    title: "My Reports (Laboratory Status)",
    subtitle: "Administrative readiness status for your authorized synthetic demo lab reports.",
    openBtn: "My Reports",
    hideBtn: "Hide My Reports",
    demoBadge: "Synthetic Demo Status Only",
    loading: "Loading authorized laboratory reports...",
    empty: "No laboratory report status records found for the active verified patient.",
    refLabel: "Ref",
    collectedLabel: "Collected",
    expectedLabel: "Expected Availability",
    readyLabel: "Ready Since",
    unavailable: "Currently unavailable",
    statuses: {
      ordered: "Ordered",
      sample_collected: "Sample Collected",
      processing: "Processing",
      ready: "Ready",
      delayed: "Delayed",
      cancelled: "Cancelled",
    },
  },
  "hi-IN": {
    title: "मेरी रिपोर्ट (लैब स्थिति)",
    subtitle: "आपके सत्यापित डेमो लैब रिपोर्ट की केवल प्रशासनिक तैयारी स्थिति।",
    openBtn: "मेरी रिपोर्ट",
    hideBtn: "रिपोर्ट छिपाएं",
    demoBadge: "केवल डेमो स्थिति रिकॉर्ड",
    loading: "लैब रिपोर्ट स्थिति लोड हो रही है...",
    empty: "सक्रिय सत्यापित मरीज के लिए कोई लैब रिपोर्ट रिकॉर्ड नहीं मिला।",
    refLabel: "संदर्भ",
    collectedLabel: "सैंपल संग्रह",
    expectedLabel: "अनुमानित उपलब्धता",
    readyLabel: "तैयार समय",
    unavailable: "अभी उपलब्ध नहीं",
    statuses: {
      ordered: "ऑर्डर किया गया",
      sample_collected: "सैंपल एकत्रित",
      processing: "प्रक्रियाधीन",
      ready: "तैयार",
      delayed: "विलंबित",
      cancelled: "रद्द",
    },
  },
  "kn-IN": {
    title: "ನನ್ನ ವರದಿಗಳು (ಲ್ಯಾಬ್ ಸ್ಥಿತಿ)",
    subtitle: "ನಿಮ್ಮ ಪರಿಶೀಲಿತ ಡೆಮೋ ಲ್ಯಾಬ್ ವರದಿಗಳ ಆಡಳಿತಾತ್ಮಕ ಸ್ಥಿತಿ ಮಾತ್ರ.",
    openBtn: "ನನ್ನ ವರದಿಗಳು",
    hideBtn: "ವರದಿಗಳನ್ನು ಮರೆಮಾಡಿ",
    demoBadge: "ಡೆಮೋ ಸ್ಥಿತಿ ಮಾತ್ರ",
    loading: "ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ಲೋಡ್ ಆಗುತ್ತಿದೆ...",
    empty: "ಸಕ್ರಿಯ ಪರಿಶೀಲಿತ ರೋಗಿಗೆ ಯಾವುದೇ ಲ್ಯಾಬ್ ವರದಿ ದಾಖಲೆ ಕಂಡುಬಂದಿಲ್ಲ.",
    refLabel: "ಉಲ್ಲೇಖ",
    collectedLabel: "ಸಂಗ್ರಹಿಸಿದ ಸಮಯ",
    expectedLabel: "ನಿರೀಕ್ಷಿತ ಲಭ್ಯತೆ",
    readyLabel: "ಸಿದ್ಧವಾದ ಸಮಯ",
    unavailable: "ಪ್ರಸ್ತುತ ಲಭ್ಯವಿಲ್ಲ",
    statuses: {
      ordered: "ಆರ್ಡರ್ ಮಾಡಲಾಗಿದೆ",
      sample_collected: "ಸ್ಯಾಂಪಲ್ ಸಂಗ್ರಹಿಸಲಾಗಿದೆ",
      processing: "ಪ್ರಕ್ರಿಯೆಯಲ್ಲಿದೆ",
      ready: "ಸಿದ್ಧವಾಗಿದೆ",
      delayed: "ವಿಳಂಬವಾಗಿದೆ",
      cancelled: "ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ",
    },
  },
};

const STATUS_BADGE_COLORS: Record<LabReportStatus, { bg: string; fg: string }> = {
  ordered: { bg: "#e2e8f0", fg: "#1e293b" },
  sample_collected: { bg: "#dbeafe", fg: "#1e40af" },
  processing: { bg: "#fef3c7", fg: "#92400e" },
  ready: { bg: "#dcfce7", fg: "#166534" },
  delayed: { bg: "#ffedd5", fg: "#9a3412" },
  cancelled: { bg: "#fee2e2", fg: "#991b1b" },
};

export function MyReportsCard({
  sessionId,
  sessionToken,
  patientId,
  activeContextId,
  locale,
  isLockedClinical,
}: MyReportsCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<PatientLabReportsResponse | null>(null);
  const copy = COPY[locale] ?? COPY["en-IN"];

  useEffect(() => {
    setData(null);
    setError(null);
  }, [sessionId, patientId, activeContextId]);

  const loadReports = useCallback(async () => {
    if (!sessionId || !sessionToken || !patientId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await careloopApi.listMyLabReports(sessionId, sessionToken, locale);
      setData(res);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Could not load laboratory reports.");
    } finally {
      setLoading(false);
    }
  }, [sessionId, sessionToken, patientId, locale]);

  if (!sessionId || !sessionToken || !patientId) {
    return null;
  }

  return (
    <section className="card" aria-label={copy.title} data-testid="my-reports-card">
      <div className="panel-header-row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <h2 className="section-heading" style={{ marginBottom: "0.15rem" }}>
            {copy.title}
          </h2>
          <p className="muted-caption" style={{ margin: 0 }}>
            {copy.subtitle}
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
          <span className="kv-chip" style={{ fontSize: "0.75rem" }}>
            {copy.demoBadge}
          </span>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isLockedClinical || loading}
            onClick={() => {
              const next = !expanded;
              setExpanded(next);
              if (next) void loadReports();
            }}
          >
            {expanded ? copy.hideBtn : copy.openBtn}
          </button>
        </div>
      </div>

      {error && (
        <div className="inline-stage-error" role="alert" style={{ marginTop: "0.5rem" }}>
          {error}
        </div>
      )}

      {expanded && (
        <div style={{ marginTop: "0.75rem" }}>
          {loading ? (
            <p className="muted-copy">{copy.loading}</p>
          ) : !data || data.reports.length === 0 ? (
            <p className="muted-copy">{copy.empty}</p>
          ) : (
            <div style={{ display: "grid", gap: "0.6rem" }}>
              <p className="muted-caption" style={{ margin: 0 }}>
                {data.synthetic_demo_notice}
              </p>
              {data.reports.map((rep) => {
                const badge = STATUS_BADGE_COLORS[rep.status] ?? STATUS_BADGE_COLORS.ordered;
                return (
                  <div
                    key={rep.report_id}
                    className="stage-box"
                    style={{ padding: "0.65rem", borderRadius: "10px" }}
                  >
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "0.4rem",
                      }}
                    >
                      <div>
                        <strong>{rep.test_name}</strong> · {rep.clinic_name}
                        <div className="muted-caption">
                          {copy.refLabel}: <code>{rep.report_reference}</code>
                          {rep.collected_at_ist ? ` · ${copy.collectedLabel}: ${rep.collected_at_ist}` : ""}
                        </div>
                      </div>
                      <span
                        style={{
                          background: badge.bg,
                          color: badge.fg,
                          padding: "0.2rem 0.55rem",
                          borderRadius: "999px",
                          fontSize: "0.78rem",
                          fontWeight: 600,
                        }}
                      >
                        {copy.statuses[rep.status] ?? rep.status}
                      </span>
                    </div>
                    <div className="muted-caption" style={{ marginTop: "0.35rem" }}>
                      {rep.status === "ready" && rep.ready_at_ist ? (
                        <span>
                          <strong>{copy.readyLabel}:</strong> {rep.ready_at_ist}
                        </span>
                      ) : (
                        <span>
                          <strong>{copy.expectedLabel}:</strong>{" "}
                          {rep.expected_available_at_ist ?? copy.unavailable}
                        </span>
                      )}
                      {rep.delay_reason ? ` · ${rep.delay_reason}` : ""}
                    </div>
                    <div className="muted-caption" style={{ marginTop: "0.25rem" }}>
                      {rep.collection_instructions}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
