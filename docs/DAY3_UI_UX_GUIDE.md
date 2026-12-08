# CareLoop AI — Day 3 UI/UX Architecture & Accessibility Guide

**Branch:** `day3-reliability-v2`
**Frontend Root:** `frontend/src/`
**Patient Portal URL:** `http://127.0.0.1:5173/` (or `http://localhost:5173/`)
**Staff Operations Portal URL:** `http://127.0.0.1:5173/staff`

---

## 1. Visual System & Healthcare Design Principles

- **Color System**: Clean navy (`--navy`), clinical white surfaces (`--surface`), slate ink/borders, and teal interactive accents (`--teal`, `--teal-bright`), paired with semantic red danger styling strictly reserved for clinical `112` safety locks, overdue SLA alerts, and error states.
- **Typography & Localization**: System sans-serif UI typography with explicit clean rendering for Latin (`en-IN`), Devanagari (`hi-IN`), and Kannada (`kn-IN`) scripts, tabular numbers/badges, and consistent Indian presentation (`DD-MM-YYYY` dates + `Asia/Kolkata` `HH:MM AM/PM IST` timestamps via shared helpers in `frontend/src/utils/requestJourneyModel.ts`).
- **Accessibility & Motion**:
  - `:focus-visible` outlines (`2px solid var(--teal-bright)`), semantic `<label>` form associations, ARIA live regions (`role="alert"`, `role="status"`), and `overflow-wrap: anywhere` for UUID references.
  - `@media (prefers-reduced-motion: reduce)` disables animations/transitions.
  - `@media print` strips navigation/composers cleanly when printing the Verified Appointment Receipt.

---

## 2. Patient Portal (`/`) Signature Features

1. **Voice Assistant 2.0 (`VoiceControlsBar.tsx`, `voiceController.ts`)**:
   - **State Machine**: Clear visual state pills and real Web Audio RMS microphone level activity (never fabricated audio waves) across Ready, Listening, Hearing Speech, Finalizing, Processing, Speaking, Waiting Confirmation, Recovery Pending, Error, and Stopped.
   - **Controls**: Manual Voice Mode & Smart Conversation Mode, adaptive silence grace (`computeAdaptiveGraceMs`), **Send Now**, **Repeat**, **Interrupt & Speak**, **Pause / Resume**, editable transcript composer, text fallback, runtime native TTS voice checking, and **Voice Diagnostics** (`performance.now()` metrics).
2. **Transparent Request Journey (`RequestJourneyTimeline.tsx`, `requestJourneyModel.ts`)**:
   - Renders persisted session stages (Consent, Registration, Slot Selection, Confirmation/Execution, Verification, Autonomous Recovery, Human Handoff) backed strictly by `SessionStatusResponse`, `BookingOperationResponse`, and `RecoveryLedgerEvent` checkpoints (`Checkpoint #seq`).
   - Separates booking verification (`verified_booking`) from human handoff resolution (`handoff_resolve`).
3. **Verified Appointment Receipt (`VerifiedAppointmentReceipt.tsx`)**:
   - Displays authorized patient name, doctor/provider, department, clinic, `DD-MM-YYYY` + `IST` timestamp, Appointment Reference, Operation ID, and Handoff Ticket ID (when present).
   - Displays `VERIFIED DB PROOF` seal **only** when `verified_post_commit === true && status === "verified" && appointment_id` is non-null; otherwise shows `NOT YET VERIFIED` and truthful localized recovery status (`Verification Pending`, `Recovery Scheduled`, `Recovering`, `Human Assistance Required`, `Unresolved`).
   - Includes **Copy Reference**, **Reconcile Operation Status**, and **Print Receipt** actions.
4. **Connectivity & Clinical Safety Precedence (`PatientPortalPage.tsx`)**:
   - Live API/DB health pill (`Connected`, `Degraded`, `Offline`), immediate `112` emergency banner that locks mutating booking controls, and strict `en-IN` / `hi-IN` / `kn-IN` language selector (`ur-IN` excluded and gracefully fallen back to English).

---

## 3. Staff Operations Command Centre (`/staff`)

- **Real Authentication (`StaffDashboardPage.tsx`, `staffClient.ts`)**:
  - Sign-in posts credentials to `POST /api/v1/staff/auth/login` (Supabase GoTrue + backend JWKS + PostgreSQL `staff_profiles`).
  - Zero hardcoded passwords or mock logins. When `SUPABASE_ANON_KEY` is unset, UI cleanly displays the server's `503 supabase_auth_not_configured` error and provisioning policy without revealing backend file paths or secret names.
  - Refresh-token rotation (`POST /api/v1/staff/auth/refresh`), server logout (`POST /api/v1/staff/auth/logout`), `AbortController` request cancellation, and request-epoch fencing prevent stale responses from repopulating data after logout or account switches.
- **Role-Aware Modules (`staffPermissions.ts`, `StaffHandoffWorkspace.tsx`, `StaffAnalyticsPanel.tsx`)**:
  1. **Overview**: Real DB KPI counts (verified bookings, active/recovered/escalated recoveries, handoff lifecycle counts, SLA policy notice).
  2. **Appointments**: Searchable, paginated, specialty/date-filtered verified bookings with clinic scoping.
  3. **Recovery Monitor** *(Supervisor)*: Filterable recovery operations + expandable attempt/ledger timeline.
  4. **Handoff Workspace**: Prioritized queue (`STAT` / `URGENT` / `NORMAL` + clinical/SLA highlight badges), optimistic version locking (`expected_version`), **Acknowledge & Claim**, **Update Progress**, **Reassign** *(Supervisor)*, **Resolve**, **Escalate**, and full `handoff_ownership_history` timeline.
  5. **SLA Tracker**: Live acknowledgement (`2/10/30 min`) & resolution (`15/45/180 min`) overdue counters and countdown badges (explicitly labeled as administrative targets, never medical response guarantees).
  6. **Staff Workload**: Clinic-scoped active/unresolved/overdue/resolved ticket metrics per active staff member.
  7. **Operational Analytics** *(Supervisor)*: Date-range filter, synthetic test fixture exclusion toggle (`Test Synth %`), SVG department breakdown bars, 14-day IST booking bars, null-safe recovery rate & SLA durations (`—` when denominator = 0, never fake `0%`), and transparent metric definitions.
  8. **Audit Timeline** *(Supervisor)*: Paginated chronological accountability events (`created_at` formatted in IST).

---

## 4. Responsive CSS Verification

`frontend/src/index.css` includes breakpoints at `max-width: 900px` and `max-width: 520px` (targeting `360px` mobile, `768px` tablet, `1280px` desktop, and `1440px` wide layouts), horizontal table scroll wrappers (`.table-scroll`), and wrapping navigation/filters. *Note: Live Chrome DevTools rendering inspection could not run in this session because local Chrome remote debugging (`DevToolsActivePort`) was unavailable.*
