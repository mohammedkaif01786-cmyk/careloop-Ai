# CareLoop AI — Day 3.6 Acceptance Test Matrix

Verification scope on branch `day3.6-patient-lifecycle`:

| Group | Acceptance Coverage | Evidence Suite / Verification | Status |
|---|---|---|---|
| **A — Continuity & Error Hygiene** | Hindi dup reg `409` reset, Kannada dept switch, browser refresh slot & receipt recovery, expired `401` invalidation | `tests/integration/test_day36_session_continuity_live.py` (`PASSED`) | VERIFIED (LIVE DB) |
| **B — Multi-Appt & Returning Patient** | Multiple appointments for caller without re-reg, high-entropy `CL-...` verification, non-enumerating `401`, credential revocation | `tests/integration/test_day36_family_and_returning_live.py` + `tests/unit/test_day36_lifecycle_unit.py` | VERIFIED (LIVE DB) |
| **C — Multi-Patient Family Switching** | Rep & child guardian consent enforcement, PII draft/form clearing, `409` stale token block, clinical lock retention, isolated background recovery | `tests/integration/test_day36_family_and_returning_live.py` + Chromium QA (`step_61.png`) | VERIFIED (LIVE DB + CHROMIUM) |
| **D — Follow-Up Lifecycle** | Booking != consultation completion (`409`), provenance check (`422`), true calendar-month & leap-year IST arithmetic, conditional `awaiting_clarification`, readiness update | `tests/unit/test_day36_lifecycle_unit.py` + `tests/integration/test_day36_followup_and_reminders_live.py` | VERIFIED (LIVE DB) |
| **E — Consent, Notifications & Worker** | Notification consent separation, immediate opt-out suppression, `FOR UPDATE SKIP LOCKED`, crash-after-insert idempotency, retries, snooze, privacy-safe copy | `tests/integration/test_day36_followup_and_reminders_live.py` + `tests/unit/test_day36_lifecycle_unit.py` | VERIFIED (LIVE DB) |
| **F — One-Click Rebooking & Staff** | Cross-patient `403`, same-doctor slots, explicit confirmation linkage, auto-suppression, receptionist vs supervisor follow-up RBAC, date amendment | `tests/integration/test_day36_followup_and_reminders_live.py` + `frontend/tests/day3_dashboard_and_journey.test.ts` | VERIFIED (LIVE DB + UI RBAC) |
| **G — Browser UI & Multilingual** | Rendered `1280x800` & mobile `390x844` EN/HI/KN flows, post-booking prompts, access code banner, `/staff` gate, `0` console/page/network errors | Chromium Browser QA (`BROWSER_HOST_FACTS`) | VERIFIED (RENDERED CHROMIUM) |
| **Physical Hardware Voice** | Real Windows microphone STT accuracy, physical speaker Smallest/native OS TTS clarity, hardware latency | `docs/MANUAL_VOICE_ACCEPTANCE.md` | **PENDING** (Human Hardware Test) |
