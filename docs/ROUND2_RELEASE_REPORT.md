# CareLoop AI — Round 2 MVP Release Report

**Project:** CareLoop AI | **Team:** Crimson Codex | **Event:** CODERED 2026 | **Track:** Cassette Labs  
**Release Branch:** `release/codered-round2` | **Release Candidate Tag:** `codered26-round2-mvp`  
**Base Development Checkpoint:** `ba8d996` (`day3.6-patient-lifecycle`)

---

## 1. Executive Release Summary

CareLoop AI is frozen for CODERED 2026 Round 2 evaluation on isolated release branch `release/codered-round2` without feature expansion beyond Day 3.6. All automated backend unit tests, live PostgreSQL integration suites (excluding live external LLM calls), TypeScript checks, Vite production builds, secret/privacy scans, and local rendered Chromium smoke tests pass on the release branch.

Live GitHub upload and Render cloud deployment remain **`PENDING` user interactive steps & billing approval** (no `gh` CLI or `render` CLI is installed locally, no GitHub remote is configured, Render background workers require a paid Starter plan at `\$7/month`, and an isolated clean Supabase demo database is required before hosting). Full local runtime execution remains ready on Windows as a verified demonstration fallback.

---

## 2. Complete MVP Capability Audit (Phase 2)

| Domain & Capability | Classification | Evidence / Notes |
|---|---|---|
| **Patient Portal — Explicit Consent** | **Verified manually** + **Verified automatically** | Manual browser QA & Day 1/2/3.6 automated tests |
| **Patient Portal — New Patient Registration** | **Verified manually** + **Verified automatically** | Single-patient English/Hindi & Chromium QA pass |
| **Patient Portal — Demographic Extraction** | **Partially verified** | Core single-patient EN/HI/KN numeric & alphabetic DOB pass; compound-phrase edge cases recorded in Known Issues (#1, #2) |
| **Patient Portal — Registration Confirmation** | **Verified automatically** + **Partially verified (manual)** | Click confirmation verified; voice correction UX during muted confirmation flagged (#3) |
| **Patient Portal — Department Selection & Availability** | **Verified manually** + **Verified automatically** | Live `provider_schedules` IST slots & upcoming fallback |
| **Patient Portal — Protected Booking Confirmation & DB Proof** | **Verified automatically** + **Verified manually** | Atomic tx, `operation_id` verification, verified receipts |
| **Patient Portal — Multiple Appointments (Same Patient)** | **Verified automatically** + **Partially verified (manual)** | Automated integration passes (`total_verified`); manual post-booking edge-case 409 noted (#4) |
| **Patient Portal — Returning Patient Verification** | **Verified automatically** + **Partially verified (manual UI rendered)** | Automated 64-bit `CL-...` pass, lockout & revocation pass |
| **Patient Portal — Family Patient Contexts** | **Partially verified** (backend automatic + Chromium switch pass; manual defects logged) | Family switch PII isolation fixed; bare-phone & prompt wording defects recorded (#1, #5, #7) |
| **Patient Portal — Session Refresh & Restoration** | **Verified automatically** + **Partially verified (manual)** | Phase 1 continuity fix verified in `test_day36_session_continuity_live.py` |
| **Patient Portal — Localization (`en-IN`, `hi-IN`, `kn-IN`)** | **Verified automatically** + **Partially verified (manual)** | Chrome UI EN/HI/KN & Urdu removal verified; physical native audio pending (#11) |
| **Patient Portal — Voice Recognition & Synthesis** | **Partially verified** (Smallest/Browser automated & API checks); **Pending** physical mic/speaker | Physical hardware microphone, speaker, barge-in & acoustic latency pending (#11) |
| **Patient Portal — Human Assistance & Emergency `112` Safety** | **Verified automatically** + **Partially verified (manual)** | `112` lock verified automatically; multi-turn handoff continuation needs further manual verification (#8) |
| **Staff Dashboard — Genuine Supabase Auth & RBAC** | **Verified automatically** + **Verified manually (login render)** | Live Supabase GoTrue + ES256 JWKS + Receptionist/Supervisor RBAC matrix |
| **Staff Dashboard — Appointment Listing & Detail View** | **Partially verified** | Backend listing & completion work; manual appointment **View** button unresponsive issue recorded (#6) |
| **Staff Dashboard — Handoff Queue, Ownership, Ack & Resolution** | **Verified automatically** + **Partially verified (manual)** | Automated optimistic lock/reassign/resolve pass; handoff continuation logged (#8) |
| **Staff Dashboard — SLA, Recovery Monitor, Analytics & Audit** | **Verified automatically** | Dual SLA, null-safe analytics & IST audit timeline verified automatically |
| **Staff Dashboard — Consultation Completion, Creds & Follow-Up Cmd Centre** | **Verified automatically** + **Partially verified (manual)** | Automated RBAC/worker/rebooking pass; manual follow-up end-to-end UI acceptance pending (#10) |
| **Autonomous Worker — Recovery Ledger, Idempotency & Duplicate Prevention** | **Verified automatically** | `FOR UPDATE SKIP LOCKED`, `lease_epoch` fencing, crash recovery verified |
| **Autonomous Worker — Follow-Up Persistence, Consent-Gated Reminders, In-App Inbox & Rebooking Suppression** | **Verified automatically**; **Pending** manual acceptance (#10) | External SMS/WhatsApp/Email intentionally **Not implemented** (#12; honest `external_not_sent`) |
