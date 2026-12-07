import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { careloopApi } from "./api/client";
import { PatientPortalPage } from "./pages/PatientPortalPage";
import type { HealthStatus } from "./types/api";

function StaffPlaceholder() {
  return (
    <section className="card">
      <h1>Staff Dashboard (Scheduled for Phase 5 / Day 3)</h1>
      <p className="muted-copy">
        Supabase Auth JWKS login, accountable handoff queue acknowledgement, clinical escalation
        review, and recovery ledger controls will be connected after Phase 4B.
      </p>
    </section>
  );
}

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const checkHealth = () => {
      careloopApi
        .getHealth()
        .then((data) => {
          if (active) {
            setHealth(data);
            setHealthError(null);
          }
        })
        .catch(() => {
          if (active) setHealthError("Backend offline");
        });
    };
    checkHealth();
    const timer = window.setInterval(checkHealth, 30000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand-group">
          <Link to="/" className="brand">
            <span className="brand-mark" aria-hidden="true">
              +
            </span>
            <span>
              CareLoop AI
              <small className="brand-subtitle">Autonomous Hospital Reception</small>
            </span>
          </Link>
        </div>

        <nav className="nav-links" aria-label="Primary navigation">
          <NavLink to="/" end>
            Patient Portal
          </NavLink>
          <NavLink to="/staff">Staff Dashboard</NavLink>
          <span
            className={`status-pill ${
              health ? (health.db_ok ? "ok" : "degraded") : healthError ? "offline" : ""
            }`}
          >
            {healthError
              ? healthError
              : health
              ? `API: ${health.status} · DB: ${health.db_ok ? "Connected" : health.db_detail}`
              : "Checking API..."}
          </span>
        </nav>
      </header>

      <main className="main-container">
        <Routes>
          <Route path="/" element={<PatientPortalPage />} />
          <Route path="/staff" element={<StaffPlaceholder />} />
        </Routes>
      </main>
    </div>
  );
}
