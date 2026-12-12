import { Link, Navigate, useLocation } from "react-router-dom";

export function HomeLandingPage() {
  const location = useLocation();

  // Preserve existing email portal deep links (e.g. /?tab=preferences#email-preferences)
  if (
    location.hash === "#email-preferences" ||
    location.search.includes("tab=preferences") ||
    location.search.includes("mode=patient")
  ) {
    return <Navigate to={`/patient${location.search}${location.hash}`} replace />;
  }

  return (
    <div className="landing-page" style={{ display: "grid", gap: "1.25rem", maxWidth: "1080px", margin: "0 auto" }}>
      <div
        className="card"
        style={{
          background: "linear-gradient(135deg, #0f766e 0%, #115e59 100%)",
          color: "#ffffff",
          padding: "2rem 1.75rem",
          border: "none",
        }}
      >
        <div
          style={{
            display: "inline-block",
            background: "rgba(255,255,255,0.16)",
            padding: "0.25rem 0.7rem",
            borderRadius: "999px",
            fontSize: "0.8rem",
            fontWeight: 600,
            marginBottom: "0.75rem",
          }}
        >
          CODERED ’26 · Cassette Labs Track · Team Crimson Codex
        </div>
        <h1 style={{ margin: "0 0 0.6rem 0", fontSize: "clamp(1.6rem, 3.2vw, 2.3rem)", lineHeight: 1.2 }}>
          CareLoop AI — Verified Hospital Reception & Operations
        </h1>
        <p style={{ margin: "0 0 1rem 0", fontSize: "1.02rem", lineHeight: 1.55, opacity: 0.95, maxWidth: "740px" }}>
          <strong>No promise without proof. No handoff without an owner.</strong> Multilingual voice and text
          patient coordination backed by independent post-commit PostgreSQL verification, deterministic India 112
          clinical safety locks, autonomous recovery, and accountable staff workflows.
        </p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", marginTop: "1.1rem" }}>
          <Link
            to="/patient"
            className="btn"
            style={{
              background: "#ffffff",
              color: "#0f766e",
              fontWeight: 700,
              textDecoration: "none",
              padding: "0.7rem 1.3rem",
            }}
          >
            Open Patient Portal
          </Link>
          <Link
            to="/staff"
            className="btn"
            style={{
              background: "rgba(255,255,255,0.14)",
              color: "#ffffff",
              border: "1px solid rgba(255,255,255,0.45)",
              fontWeight: 600,
              textDecoration: "none",
              padding: "0.7rem 1.3rem",
            }}
          >
            Staff Operations Login
          </Link>
        </div>
      </div>

      <div
        className="card"
        style={{
          background: "#fffbeb",
          border: "1px solid #fcd34d",
          color: "#78350f",
          padding: "0.85rem 1.1rem",
          fontSize: "0.88rem",
        }}
      >
        <strong>Synthetic Demonstration Prototype:</strong> Please use fictional demo details only. CareLoop AI
        does not diagnose medical conditions or interpret laboratory values. For medical emergencies in India,
        call <strong>112</strong> immediately.
      </div>

      <section
        aria-label="Choose CareLoop AI portal"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))",
          gap: "1.1rem",
        }}
      >
        <article className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: "0.85rem" }}>
          <div>
            <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "#0f766e", textTransform: "uppercase", letterSpacing: "0.04em" }}>
              For Patients & Families
            </div>
            <h2 style={{ margin: "0.35rem 0 0.5rem 0", fontSize: "1.25rem" }}>Patient Reception Portal</h2>
            <p className="muted-copy" style={{ margin: "0 0 0.75rem 0", lineHeight: 1.5 }}>
              Register with explicit consent, book, reschedule, or cancel verified appointments, check laboratory
              report readiness, ask grounded hospital questions, and manage optional email notifications.
            </p>
            <ul style={{ margin: 0, paddingLeft: "1.15rem", fontSize: "0.9rem", lineHeight: 1.65 }}>
              <li>English (en-IN), Hindi (hi-IN), and Kannada (kn-IN) voice & text</li>
              <li>Explicit confirmation tokens & independent booking receipts</li>
              <li>Deterministic emergency red-flag interception (India 112)</li>
              <li>Privacy-minimized transactional email confirmations & opt-out</li>
            </ul>
          </div>
          <div>
            <Link to="/patient" className="btn btn-primary" style={{ textDecoration: "none", display: "inline-block" }}>
              Enter Patient Portal →
            </Link>
          </div>
        </article>

        <article className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: "0.85rem" }}>
          <div>
            <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "#b45309", textTransform: "uppercase", letterSpacing: "0.04em" }}>
              For Authorized Hospital Staff
            </div>
            <h2 style={{ margin: "0.35rem 0 0.5rem 0", fontSize: "1.25rem" }}>Staff Operations Console</h2>
            <p className="muted-copy" style={{ margin: "0 0 0.75rem 0", lineHeight: 1.5 }}>
              Role-based hospital command center authenticated via Supabase Auth ES256 JWKS and clinic-isolated
              PostgreSQL membership.
            </p>
            <ul style={{ margin: 0, paddingLeft: "1.15rem", fontSize: "0.9rem", lineHeight: 1.65 }}>
              <li>Unified operations overview, SLA handoffs & callback queues</li>
              <li>Clinician-ordered follow-ups & laboratory report status updates</li>
              <li>Versioned hospital knowledge base with audit trail</li>
              <li>Operational analytics, 62-scenario quality eval & email notifications</li>
            </ul>
          </div>
          <div>
            <Link to="/staff" className="btn btn-secondary" style={{ textDecoration: "none", display: "inline-block" }}>
              Secure Staff Sign-In →
            </Link>
          </div>
        </article>
      </section>

      <section
        aria-label="Platform reliability highlights"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
          gap: "0.85rem",
        }}
      >
        <div className="card" style={{ padding: "0.95rem 1rem" }}>
          <strong style={{ display: "block", marginBottom: "0.25rem" }}>Verified Action Engine</strong>
          <span className="muted-copy" style={{ fontSize: "0.84rem" }}>
            Idempotent atomic PostgreSQL commits with independent post-commit read-back.
          </span>
        </div>
        <div className="card" style={{ padding: "0.95rem 1rem" }}>
          <strong style={{ display: "block", marginBottom: "0.25rem" }}>Autonomous Recovery</strong>
          <span className="muted-copy" style={{ fontSize: "0.84rem" }}>
            Durable recovery ledger, advisory-locked sweeps, and crash-safe email reconciliation.
          </span>
        </div>
        <div className="card" style={{ padding: "0.95rem 1rem" }}>
          <strong style={{ display: "block", marginBottom: "0.25rem" }}>Clinical Safety First</strong>
          <span className="muted-copy" style={{ fontSize: "0.84rem" }}>
            Pre-LLM deterministic red-flag detection with immediate India 112 escalation locks.
          </span>
        </div>
        <div className="card" style={{ padding: "0.95rem 1rem" }}>
          <strong style={{ display: "block", marginBottom: "0.25rem" }}>Privacy Minimized</strong>
          <span className="muted-copy" style={{ fontSize: "0.84rem" }}>
            Row-level security, masked staff notification views, and zero PHI in emails.
          </span>
        </div>
      </section>
    </div>
  );
}
