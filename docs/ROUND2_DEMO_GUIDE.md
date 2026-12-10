# CareLoop AI — Round 2 Judging Demonstration Guide

> **Use Synthetic Demonstration Data Only** (e.g., `Priya Demo`, `08-04-2003`, `9900008811`). Never enter real patient phone numbers or real PII.

---

## 1. Pre-Demo Checklist (3 Minutes Before Presenting)
1. Confirm backend health returns `status: ok`, `db_ok: true` (`/api/v1/health`).
2. Warm up Render Free Web Service (if hosted) by loading `/api/v1/health` 60 seconds early to clear cold-start latency.
3. Have Staff synthetic test credentials ready in password manager (never share on screen).
4. **Known Workarounds to Respect During Demo** (see [KNOWN_ISSUES.md](./KNOWN_ISSUES.md)):
   - If using free-text registration for a family member, use explicit phone prefix (e.g. `"phone 9876543210"`) or use the guided **Mobile Number** form field.
   - Enter single-person names cleanly without multi-person connectors (`"and my"`).
   - If inspecting an appointment in `/staff` -> **Appointments**, scroll smoothly down after clicking **View** if the table is long.

---

## 2. Three-Minute Live Evaluation Script

1. **Greeting, Consent & Trustworthy Registration (45 sec)**
   - Open `/` -> point out explicit `112` synthetic disclaimer & strictly `EN / HI / KN` localization.
   - Click **I Agree & Continue** -> register `Priya Demo`, `08-04-2003`, `9900008811` -> show **Review & Confirm** token-gated control -> click **Confirm** (`SYN-*` profile created, one-time `CL-...` returning code shown).
2. **Verified Booking & Request Journey (45 sec)**
   - Select `Cardiology` -> pick open IST slot -> click **Confirm Appointment**.
   - Show **VERIFIED** receipt (`Appointment Reference`, `Operation ID`, `DD-MM-YYYY` + `IST`) and **Request Journey Timeline**.
   - Click **Enable In-App Reminders** in Follow-Up & Reminder Inbox.
3. **Multilingual Continuity & Clinical Safety (45 sec)**
   - Switch selector mid-session to **हिन्दी (`hi-IN`)** or **ಕನ್ನಡ (`kn-IN`)** -> show instant full-portal translation and **Book Another for Myself** / **Family Switch** PII isolation.
   - In a **second fresh tab/session**, type `"I have severe chest pain"` -> show immediate **`112` Indian Emergency Banner** & persistent lock (preserving Session 1's verified booking).
4. **Authenticated Staff Operations `/staff` (45 sec)**
   - Open `/staff` -> sign in with verified Supabase JWT -> show **Overview**, **Handoff Queue**, **SLA Tracker**, **Recovery Monitor**, **Follow-Ups & Reminders**, and **Analytics / Audit** tabs.
