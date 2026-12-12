import { useState } from "react";
import type { KnowledgeAnswerMetadata } from "../types/api";
import type { SpeechLocale } from "../utils/voiceController";

interface HospitalInfoCardProps {
  locale: SpeechLocale;
  busy: boolean;
  isLockedClinical: boolean;
  latestKnowledgeAnswer?: KnowledgeAnswerMetadata | null;
  onAskQuestion: (query: string, clinicId: string | null) => Promise<void> | void;
}

interface QuickInfoAction {
  id: string;
  label: Record<SpeechLocale, string>;
  query: Record<SpeechLocale, string>;
}

const DEMO_CLINIC_OPTIONS: Array<{ id: string; label: string }> = [
  { id: "", label: "All Demo Clinics (Central & Northside)" },
  { id: "central", label: "CareLoop Central Primary & Specialty Clinic" },
  { id: "northside", label: "CareLoop Northside Urgent & Family Care" },
];

export const HOSPITAL_INFO_QUICK_ACTIONS: readonly QuickInfoAction[] = [
  {
    id: "directions",
    label: {
      "en-IN": "Hospital Directions",
      "hi-IN": "अस्पताल दिशा-निर्देश",
      "kn-IN": "ಆಸ್ಪತ್ರೆ ಮಾರ್ಗದರ್ಶನ",
    },
    query: {
      "en-IN": "Where is cardiology?",
      "hi-IN": "कार्डियोलॉजी कहां है?",
      "kn-IN": "ಹೃದ್ರೋಗ ವಿಭಾಗ ಎಲ್ಲಿದೆ?",
    },
  },
  {
    id: "visiting_hours",
    label: {
      "en-IN": "Visiting Hours",
      "hi-IN": "मिलने का समय",
      "kn-IN": "ಭೇಟಿ ಸಮಯ",
    },
    query: {
      "en-IN": "What are your visiting hours?",
      "hi-IN": "मिलने का समय क्या है?",
      "kn-IN": "ಭೇಟಿ ಸಮಯ ಏನು?",
    },
  },
  {
    id: "billing_insurance",
    label: {
      "en-IN": "Billing & Insurance",
      "hi-IN": "बिलिंग और बीमा",
      "kn-IN": "ಬಿಲ್ಲಿಂಗ್ ಮತ್ತು ವಿಮೆ",
    },
    query: {
      "en-IN": "How much is a Primary Care consultation?",
      "hi-IN": "प्राइमरी केयर की फीस कितनी है?",
      "kn-IN": "ಪ್ರಾಥಮಿಕ ಆರೈಕೆ ಶುಲ್ಕ ಎಷ್ಟು?",
    },
  },
  {
    id: "test_preparation",
    label: {
      "en-IN": "Test Preparation",
      "hi-IN": "जांच की तैयारी",
      "kn-IN": "ಪರೀಕ್ಷಾ ಸಿದ್ಧತೆ",
    },
    query: {
      "en-IN": "Where can I obtain preparation instructions for my scheduled test?",
      "hi-IN": "जांच की तैयारी के निर्देश कहां मिल सकते हैं?",
      "kn-IN": "ಪರೀಕ್ಷಾ ಸಿದ್ಧತೆ ಸೂಚನೆಗಳು ಎಲ್ಲಿ ಸಿಗುತ್ತವೆ?",
    },
  },
  {
    id: "sample_collection",
    label: {
      "en-IN": "Sample Collection",
      "hi-IN": "सैंपल कलेक्शन",
      "kn-IN": "ಸ್ಯಾಂಪಲ್ ಕಲೆಕ್ಷನ್",
    },
    query: {
      "en-IN": "When can I submit a laboratory sample?",
      "hi-IN": "सैंपल कलेक्शन समय क्या है?",
      "kn-IN": "ಲ್ಯಾಬ್ ಸ್ಯಾಂಪಲ್ ಸಮಯ ಏನು?",
    },
  },
  {
    id: "policies",
    label: {
      "en-IN": "Hospital Policies",
      "hi-IN": "अस्पताल नीतियां",
      "kn-IN": "ಆಸ್ಪತ್ರೆ ನೀತಿಗಳು",
    },
    query: {
      "en-IN": "Can my daughter accompany me?",
      "hi-IN": "क्या मेरी बेटी मेरे साथ आ सकती है?",
      "kn-IN": "ನನ್ನ ಮಗಳು ನನ್ನೊಂದಿಗೆ ಬರಬಹುದೇ?",
    },
  },
];

const CARD_COPY: Record<
  SpeechLocale,
  {
    title: string;
    subtitle: string;
    clinicLabel: string;
    demoBadge: string;
    sourcePrefix: string;
  }
> = {
  "en-IN": {
    title: "Hospital Information & Reception Services",
    subtitle: "Ask by voice, text, or quick topic — answers come from synthetic demo clinic policy records.",
    clinicLabel: "Clinic",
    demoBadge: "Synthetic Demo Policy Record",
    sourcePrefix: "Policy Ref",
  },
  "hi-IN": {
    title: "अस्पताल जानकारी और रिसेप्शन सेवाएं",
    subtitle: "आवाज़, टेक्स्ट या नीचे दिए गए विकल्पों से पूछें — सभी उत्तर डेमो नीति रिकॉर्ड पर आधारित हैं।",
    clinicLabel: "क्लीनिक",
    demoBadge: "डेमो नीति रिकॉर्ड",
    sourcePrefix: "नीति संदर्भ",
  },
  "kn-IN": {
    title: "ಆಸ್ಪತ್ರೆ ಮಾಹಿತಿ ಮತ್ತು ರಿಸೆಪ್ಷನ್ ಸೇವೆಗಳು",
    subtitle: "ಧ್ವನಿ, ಪಠ್ಯ ಅಥವಾ ಕೆಳಗಿನ ವಿಷಯಗಳ ಮೂಲಕ ಕೇಳಿ — ಉತ್ತರಗಳು ಡೆಮೋ ನೀತಿ ದಾಖಲೆಗಳಿಂದ ಬರುತ್ತವೆ.",
    clinicLabel: "ಕ್ಲಿನಿಕ್",
    demoBadge: "ಡೆಮೋ ನೀತಿ ದಾಖಲೆ",
    sourcePrefix: "ನೀತಿ ಉಲ್ಲೇಖ",
  },
};

export function HospitalInfoCard({
  locale,
  busy,
  isLockedClinical,
  latestKnowledgeAnswer,
  onAskQuestion,
}: HospitalInfoCardProps) {
  const [selectedClinic, setSelectedClinic] = useState<string>("");
  const copy = CARD_COPY[locale] ?? CARD_COPY["en-IN"];

  return (
    <section
      className="card hospital-info-card"
      aria-label={copy.title}
      data-testid="hospital-info-card"
    >
      <div className="panel-header-row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <h2 className="section-heading" style={{ marginBottom: "0.2rem" }}>
            {copy.title}
          </h2>
          <p className="muted-caption" style={{ margin: 0 }}>
            {copy.subtitle}
          </p>
        </div>
        <span className="kv-chip" style={{ fontSize: "0.75rem" }}>
          {copy.demoBadge}
        </span>
      </div>

      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: "0.5rem",
          marginTop: "0.65rem",
          marginBottom: "0.65rem",
        }}
      >
        <label
          htmlFor="hospital-info-clinic-select"
          className="muted-caption"
          style={{ fontWeight: 600 }}
        >
          {copy.clinicLabel}:
        </label>
        <select
          id="hospital-info-clinic-select"
          value={selectedClinic}
          onChange={(e) => setSelectedClinic(e.target.value)}
          disabled={busy || isLockedClinical}
          style={{
            padding: "0.35rem 0.6rem",
            borderRadius: "8px",
            border: "1px solid var(--border-subtle, #cbd5e1)",
            fontSize: "0.85rem",
            maxWidth: "100%",
          }}
        >
          {DEMO_CLINIC_OPTIONS.map((opt) => (
            <option key={opt.id || "all"} value={opt.id}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>

      <div
        className="hospital-info-actions"
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: "0.45rem",
        }}
      >
        {HOSPITAL_INFO_QUICK_ACTIONS.map((action) => (
          <button
            key={action.id}
            type="button"
            className="btn btn-secondary"
            style={{ fontSize: "0.82rem", padding: "0.4rem 0.7rem" }}
            disabled={busy || isLockedClinical}
            onClick={() => {
              const baseQuery =
                action.id === "directions" && selectedClinic
                  ? selectedClinic === "central"
                    ? "Where is CareLoop Central clinic?"
                    : "Where is CareLoop Northside clinic?"
                  : action.query[locale] ?? action.query["en-IN"];
              void onAskQuestion(baseQuery, selectedClinic || null);
            }}
          >
            {action.label[locale] ?? action.label["en-IN"]}
          </button>
        ))}
      </div>

      {latestKnowledgeAnswer && (
        <div
          className="collected-box"
          style={{ marginTop: "0.65rem", fontSize: "0.8rem" }}
          role="status"
        >
          {latestKnowledgeAnswer.clinic_name && (
            <span className="kv-chip">
              {copy.clinicLabel}: <strong>{latestKnowledgeAnswer.clinic_name}</strong>
            </span>
          )}
          {latestKnowledgeAnswer.source_reference && (
            <span className="kv-chip">
              {copy.sourcePrefix}:{" "}
              <strong>
                {latestKnowledgeAnswer.source_reference} ({latestKnowledgeAnswer.version})
              </strong>
            </span>
          )}
          <span className="kv-chip">{copy.demoBadge}</span>
        </div>
      )}
    </section>
  );
}
