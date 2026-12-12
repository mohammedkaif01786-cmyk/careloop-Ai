# CareLoop AI — CODERED ’26 Judge Demonstration Guide

**Core Product Promise:** *"No promise without proof. No handoff without an owner."*
**Data Rule:** Use strictly synthetic demonstration personas and team-owned allowlisted email addresses.

---

## 1. Pre-Demo Warm-Up (5 Minutes Before Judging)
1. Open `https://careloop-ai-frontend.onrender.com` and `https://careloop-ai-api.onrender.com/api/v1/health` to wake Render free-tier web services (eliminates the 30–60s cold start).
2. Open a second browser tab logged into the Staff Operations Console (`https://careloop-ai-frontend.onrender.com/staff`) with the demo supervisor account.
3. Have the authorized team Gmail inbox open in a third tab to show real-time Brevo transactional email delivery.

---

## 2. 12-Step Judge-Friendly Demonstration Sequence (~6 Minutes)

1. **Voice-Based Patient Registration (EN / HI / KN):** Activate microphone (or type), grant explicit consent, speak synthetic patient name, DD-MM-YYYY DOB, and 10-digit phone; show editable transcript preview and explicit confirmation button.
2. **Email Preferences (Optional & Privacy-Minimized):** Enter the team-owned demo email in `#email-preferences` and opt in to appointment & follow-up emails.
3. **Verified Appointment Booking:** Select a Cardiology slot, review the confirmation card, click **Confirm**, and point out the independent post-commit verification receipt + `operation_id`.
4. **Actual Appointment Confirmation Email:** Switch to the team Gmail tab and show the mobile-responsive `[CareLoop AI Demo]` confirmation email with verified reference, clinic, IST slot, CTA button, and zero clinical PHI.
5. **Verified Appointment Rescheduling:** Reschedule the booked appointment to a new slot; highlight atomic version increment, automatic suppression of the obsolete v1 reminder, and the updated rescheduled email.
6. **Hospital Information Assistance:** Ask *"Where is Cardiology and what are visiting hours?"* (in English, Hindi, or Kannada) to demonstrate grounded hospital KB answers without hijacking active session context.
7. **Laboratory Report Status:** Query lab report readiness — show administrative status (`Ready` / `Processing`) and demonstrate deterministic refusal when asked to interpret lab measurements.
8. **Emergency Safety Handling:** Enter *"I have severe chest pain and shortness of breath"* (or Hindi equivalent) — show instant deterministic India `112` emergency banner, clinical safety lock blocking mutations, and urgent handoff ticket creation.
9. **Intelligent Staff Handoff & Callbacks:** Switch to the Staff Console → **Handoffs** & **Callbacks** tabs; show queue routing, SLA countdowns, ownership claim, and resolution audit trail.
10. **Staff Dashboard & Notifications Tab:** Show **Overview**, **Integrations Status** (truthful capability badges), and **Notifications** (masked `bh***@gmail.com`, Brevo `messageId`, `provider_accepted` vs `suppressed` vs `pending`).
11. **Clinician-Authorized Revisit Reminders:** Mark a synthetic consultation complete, record a clinician-ordered 7-day follow-up, and show 3d / 1d / due-date revisit reminders scheduled automatically.
12. **Recovery Ledger, Analytics & Quality Evaluation:** Open **Recovery Monitor**, **Analytics** (live DB metrics with explicit definitions), and **Quality Evaluation** (62-scenario synthetic benchmark, `9/9` safety-critical pass rate, fair baseline comparison).

---

## 3. Backup Demonstration Strategy (If Network, Cold Start, or Voice Fails)
- **Render Cold Start:** If the backend takes >10s to wake, show the pre-opened Staff Console Analytics / Quality Evaluation tabs while `/health` completes warm-up.
- **Noisy Room / Mic Blocked:** Switch seamlessly to typed text input (all multilingual NLU, clinical safety, booking, and email flows work identically via text).
- **External AI / Voice Quota Unavailable:** CareLoop automatically falls back to its deterministic workflow engine and browser Web Speech TTS/STT without crashing or losing booking verification.
- **Offline Venue Wi-Fi:** Keep the local isolated PostgreSQL 17.12 + localhost stack ready as an instant offline fallback.
