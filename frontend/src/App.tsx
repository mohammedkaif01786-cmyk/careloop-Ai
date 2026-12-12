import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { careloopApi } from "./api/client";
import { HomeLandingPage } from "./pages/HomeLandingPage";
import { PatientPortalPage } from "./pages/PatientPortalPage";
import { StaffDashboardPage } from "./pages/StaffDashboardPage";
import type { HealthStatus } from "./types/api";
import { getUiCopy } from "./utils/i18n.ts";
import type { SpeechLocale } from "./utils/voiceController.ts";

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [patientLocale, setPatientLocale] = useState<SpeechLocale>("en-IN");
  const location = useLocation();
  const isStaffRoute = location.pathname.startsWith("/staff");
  const activeNavLocale: SpeechLocale = isStaffRoute ? "en-IN" : patientLocale;
  const ui = getUiCopy(activeNavLocale);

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
          if (active) setHealthError("offline");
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
              <small className="brand-subtitle">{ui.nav.brandSubtitle}</small>
            </span>
          </Link>
        </div>

        <nav className="nav-links" aria-label={ui.nav.patientPortal}>
          <NavLink to="/" end>
            Home
          </NavLink>
          <NavLink to="/patient">{ui.nav.patientPortal}</NavLink>
          <NavLink to="/staff">{ui.nav.staffDashboard}</NavLink>
          <span
            className={`status-pill ${
              health ? (health.db_ok ? "ok" : "degraded") : healthError ? "offline" : ""
            }`}
          >
            {healthError
              ? ui.nav.backendOffline
              : health
              ? health.db_ok
                ? ui.nav.apiReady
                : ui.nav.apiDegraded
              : ui.nav.apiChecking}
          </span>
        </nav>
      </header>

      <main className="main-container">
        <Routes>
          <Route path="/" element={<HomeLandingPage />} />
          <Route
            path="/patient"
            element={
              <PatientPortalPage
                locale={patientLocale}
                onLocaleChange={setPatientLocale}
              />
            }
          />
          <Route path="/staff" element={<StaffDashboardPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
