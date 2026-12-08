# CareLoop AI — Day 4 Handover Guide

**From Branch:** `day3-reliability-v2`
**Completed Day 3 Baseline:** Autonomous Recovery Worker + Protected Staff Operations + Accountable Handoff + Dual SLA + Null-Safe Operational Analytics + Patient Request Journey & Staff Command Centre UI (`43` backend unit tests, `28` frontend tests, live PostgreSQL integration tests).

---

## 1. Immediate Pre-Demo & External Configuration Actions

Before live demonstration of `/staff` sign-in or physical voice testing:
1. **Configure Supabase Auth Keys in root `.env` (Operator Action Required)**:
   - Set `SUPABASE_ANON_KEY` (required for `POST /api/v1/staff/auth/login`, `/refresh`, `/logout`).
   - Set `SUPABASE_SERVICE_ROLE_KEY` temporarily or during admin runs to execute `backend/scripts/provision_staff.py` for Receptionist & Supervisor demo accounts (never expose in `VITE_*` or frontend bundles).
2. **Run Physical Browser Voice & Hardware Acceptance (`docs/MANUAL_VOICE_ACCEPTANCE.md`)**:
   - All microphone, speaker, Web Speech API latency, native OS HI/KN TTS voice availability, and live Chrome DevTools responsive visual inspection checks remain **`PENDING`** until executed manually on physical Windows hardware.
3. **Verify Genuine Supabase Login Flow End-to-End**:
   - Once keys and accounts are provisioned, sign in at `http://127.0.0.1:5173/staff` and verify live GoTrue token issuance -> FastAPI JWKS validation -> clinic-scoped dashboard operations.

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
