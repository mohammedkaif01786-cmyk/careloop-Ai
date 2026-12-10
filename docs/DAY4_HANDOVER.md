# CareLoop AI — Day 4 Handover Guide

**From Branch:** `day3.6-patient-lifecycle` (extending verified Day 3.5 `fe11219` / Day 3 `day3-complete-candidate`)
**Completed Baseline:** Day 1 Verified Action Engine + Day 2 Safety/Voice + Day 3 Autonomous Recovery Worker, Genuine Supabase GoTrue Auth, Accountable Handoff, Dual SLA & Analytics + Day 3.5 OpenAI (`gpt-5-nano`) / Gemini / Smallest.ai Integration + Day 3.6 Session Continuity, Returning-Patient Verification, Family Context Isolation, Clinician-Provenance Follow-Ups, In-App Reminder Worker (`run_recovery_worker.py`), One-Click Follow-Up Rebooking & Staff Follow-Up Command Centre.

---

## 1. Remaining Manual Acceptance Before Production / Live Pitch

1. **Physical Hardware Microphone, Speaker & Native OS TTS Acceptance ([MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md))**:
   - All live audio capture, Smallest.ai + Browser speaker playback quality, real-room barge-in (`Interrupt & Speak`), and OS native TTS voice output checks remain **`PENDING`** until manually exercised on the physical Windows laptop microphone/speakers.
2. **Interactive Receptionist + Supervisor UI Provisioning**:
   - Synthetic Receptionist and Supervisor verification passed via ephemeral provisioned test accounts in `verify_phase1_supabase_auth.py` and `verify_phase1_browser.py`; before live demo judging, provision persistent demo credentials via `backend/scripts/provision_staff.py`.

---

## 2. Recommended Day 4 Scope (Deferred From Day 3)

1. **Deployment & Containerization**: Package FastAPI + standalone Recovery/SLA Worker + Vite static bundle with TLS reverse proxy and health probes.
2. **Pluggable Multi-Provider NLU (`gemini_nlu.py`)**: Add optional fallback NLU provider behind existing clinical pre-screen + PII redaction gates while preserving deterministic fast paths.
3. **Operational Enhancements**:
   - Explicit patient-facing appointment cancellation/rescheduling state machine (if hospital workflow requires it).
   - Scheduled report export & alert webhook integration for overdue `stat` SLA tickets.
4. **Remote WAN Latency Reduction**: Co-locate FastAPI compute region near Supabase `aws-0-ap-south-1` and batch independent read queries where transaction semantics allow (reducing ~170–220 ms/round-trip WAN overhead).

---

## 3. Preserved Branches & Checkpoints (Do Not Mutate)

- `main` (`4ef6b36`) — Frozen Day 2 technical closure baseline.
- `round2-mvp-candidate` (`4ef6b36`) — Preserved Round 2 MVP tag.
- `round2-mvp-polish` / `round2-mvp-polished-candidate` (`9cd4818`) — Preserved Round 2.5 polished MVP.
- `day3-reliability` (`e4148fa`) — Original Day 3 draft branch.
- `day3-reliability-v2` — Active Day 3 integrated branch.
