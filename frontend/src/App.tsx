import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";

interface HealthStatus {
  status: string;
  environment: string;
  db_ok: boolean;
  db_detail: string;
  gemini_configured: boolean;
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1";

function PatientLanding() {
  return (
    <section className="card">
      <h1>CareLoop AI — Patient Voice Intake</h1>
      <p>
        Day 1 foundation is initialized. Browser speech recognition, multi-turn registration,
        Verified Action Engine confirmation cards, and persistent recovery ledger controls will
        be wired in Days 2–3.
      </p>
    </section>
  );
}

function StaffPlaceholder() {
  return (
    <section className="card">
      <h1>Staff Dashboard (Authenticated)</h1>
      <p>
        Supabase Auth login, accountable handoff queue, clinical escalations, and recovery ledger
        inspector will be implemented in Day 3.
      </p>
    </section>
  );
}

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetch(`${API_BASE}/health`)
      .then((r) => r.json())
      .then((data: HealthStatus) => {
        if (active) {
          setHealth(data);
          setHealthError(null);
        }
      })
      .catch(() => {
        if (active) setHealthError("Backend offline");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="app-shell">
      <header className="top-nav">
        <Link to="/" className="brand">
          CareLoop AI
        </Link>
        <nav className="nav-links">
          <NavLink to="/" end>
            Patient Intake
          </NavLink>
          <NavLink to="/staff">Staff Dashboard</NavLink>
          <span
            className={`status-pill ${
              health ? (health.db_ok ? "ok" : "degraded") : ""
            }`}
          >
            {healthError
              ? healthError
              : health
              ? `API: ${health.status} (DB: ${health.db_detail})`
              : "Checking API..."}
          </span>
        </nav>
      </header>
      <main className="main-container">
        <Routes>
          <Route path="/" element={<PatientLanding />} />
          <Route path="/staff" element={<StaffPlaceholder />} />
        </Routes>
      </main>
    </div>
  );
}
