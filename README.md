# CareLoop AI

**Team Crimson Codex — CODERED ’26 (Cassette Labs Track: Autonomous Hospital Receptionist)**

CareLoop AI is a deterministic-first, voice-capable hospital receptionist MVP built with **React (Vite + TypeScript)**, **FastAPI**, **Supabase PostgreSQL**, **Gemini API** (Day 2), and **Browser Speech Recognition** (Day 3).

---

## Day 1 Completed Features

- **Supabase PostgreSQL Schema & Hard Locks (`supabase/migrations/001`–`003`)**:
  - 13 tables with RLS enabled (`13` policies), `pgcrypto`, and `btree_gist`.
  - Authoritative `schedule_slot_id` FK, `uq_active_schedule_slot`, `uq_active_provider_slot`, and `excl_patient_overlapping_appointment` (`btree_gist` overlap exclusion).
- **Cryptographic Patient Session Management**:
  - `POST /api/v1/sessions` generates a 256-bit `X-Session-Token` (stored only as SHA-256 `session_token_hash`), enforces 4-hour expiration, rejects UUID-only or cross-session access, and applies a 16 KB body size limit.
- **Explicit Consent & Synthetic Registration**:
  - Records explicit consent (`grant` / `decline` / `withdraw`) before demographic capture.
  - Normalizes synthetic names, DOBs (`1900-01-01`..today), E.164 contacts, and requires explicit confirmation before creating `SYN-*` records.
  - Anti-enumeration duplicate guard prevents duplicate records without exposing existing patient details to unauthenticated sessions.
- **Appointment Availability API (`Asia/Kolkata` + UTC)**:
  - Queries real `provider_schedules` slots, excludes booked/blocked/past slots, checks active providers and clinic operating hours in `Asia/Kolkata`, and stores UTC internally.
- **Verified Action Engine (`No promise without proof`)**:
  - Lifecycle: `PROPOSED` -> `AWAITING_CONFIRMATION` -> `INTENT_PERSISTED` -> `EXECUTING` -> `COMMITTED_UNVERIFIED` -> `VERIFIED` (plus `unknown`, `rejected`, `failed`).
  - Session-bound `Idempotency-Key` protection, `SELECT ... FOR UPDATE OF ps` slot locking, independent post-commit read-back verification by `operation_id`, and unknown-transaction reconciliation.
- **Clinical Safety Engine & Minimal Accountable Handoff (Day 2 Phase 1)**:
  - `POST /api/v1/intake/evaluate` runs deterministic pre-screening before any NLU call (`ready_for_nlu` gate).
  - Delivers immediate Indian **`112`** emergency guidance even if PostgreSQL is unavailable (never falsely claiming ticket persistence).
  - Enforces persistent `ESCALATED` + `is_locked_clinical` locks across consent, registration, booking, and recovery while preserving committed appointments and read-only reconciliation.
  - Creates concurrency-safe `handoff_tickets` with demonstration queue labels (`Emergency assistance`, `Clinical staff`, `Reception`) in `context_snapshot` and evidence-backed `delivery_state`.

---

## Clinical Safety Limitations

CareLoop AI is a **demonstration administrative receptionist** using synthetic data only—**not** a diagnostic or clinical triage tool. Deterministic pre-screening cannot detect every emergency, and queue labels do not imply live hospital monitoring. **Hospital-approved clinical validation is mandatory before any real-world deployment.**

---

## API Endpoints (`/api/v1`)

| Method & Path | Auth | Description |
|---|---|---|
| `GET /api/v1/health` | Public | Service readiness & live PostgreSQL connectivity check (`db_ok`). |
| `POST /api/v1/sessions` | Public | Create secure session; returns `session_id` and one-time `session_token`. |
| `GET /api/v1/sessions/{session_id}` | `X-Session-Token` | Authorized session status (never exposes token hashes). |
| `GET /api/v1/sessions/{session_id}/recover` | `X-Session-Token` | Authorized Persistent Recovery Ledger checkpoint & events. |
| `POST /api/v1/sessions/{session_id}/consent` | `X-Session-Token` | Record explicit `grant`, `decline`, or `withdraw` consent. |
| `POST /api/v1/intake/evaluate` | `X-Session-Token` | Deterministic Clinical Safety Engine gate (`112` guidance, lock, handoff) before NLU. |
| `POST /api/v1/patients/register/propose` | `X-Session-Token` | Validate synthetic demographics & issue single-use `confirmation_token`. |
| `POST /api/v1/patients/register/confirm` | `X-Session-Token` + `Idempotency-Key` | Confirm or reject pending synthetic registration. |
| `GET /api/v1/availability` | Public | Query open future slots (`specialty`, `provider_id`, `date_ist`). |
| `POST /api/v1/bookings/propose` | `X-Session-Token` | Validate slot/consent/registration & issue `operation_id` + `confirmation_token`. |
| `POST /api/v1/bookings/confirm` | `X-Session-Token` + `Idempotency-Key` | Persist intent, execute atomic DB booking, and verify post-commit. |
| `GET /api/v1/bookings/operations/{operation_id}` | `X-Session-Token` | Reconcile or inspect verified booking status by `operation_id`. |

Swagger UI is available at `http://127.0.0.1:8000/docs` when running the backend locally.

---

## Startup & Testing Instructions

### 1. Environment Setup
Copy `.env.example` to `.env` and populate your Supabase Session Pooler `DATABASE_URL` (`?sslmode=require`), `SUPABASE_URL`, and `SUPABASE_ANON_KEY`. Never commit `.env`.

### 2. Start Backend (FastAPI)
```powershell
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

### 3. Seed Synthetic Demo Data (Idempotent)
```powershell
.\.venv\Scripts\python.exe scripts\seed_synthetic.py --dry-run
.\.venv\Scripts\python.exe scripts\seed_synthetic.py
```

### 4. Example End-to-End Synthetic Booking Workflow
Run the scripted Day 1 demonstration (creates session, grants consent, registers synthetic patient, checks availability, proposes & confirms booking, verifies post-commit, repeats confirmation idempotently):
```powershell
.\.venv\Scripts\python.exe scripts\demo_day1_flow.py
```

### 5. Run Tests
```powershell
# Local unit tests (no DB required)
.\.venv\Scripts\python.exe -m pytest tests/unit -v

# Live Supabase PostgreSQL integration tests (20 Day 1 scenarios + 3 DB foundation checks)
.\.venv\Scripts\python.exe -m pytest tests/integration -v
```

### 6. Build Frontend Foundation
```powershell
cd C:\Users\moham\CareLoop-AI\frontend
npm.cmd install
npm.cmd run build
```

---

## Known Limitations & Remaining Days 2–4 Roadmap

- **Known Day 1 Limitations**:
  - Gemini NLU free-text parsing and clinical red-flag pre-screen (`112` Indian emergency escalation) are scheduled for Day 2.
  - Autonomous background recovery worker (for unattended `unknown` operations and SLA overdue handoff sweeps) and Supabase Auth JWKS staff dashboard endpoints are scheduled for Day 2–3.
  - Frontend currently renders the Day 1 health-connected shell; English Web Speech API intake and staff dashboard UI ship on Day 3.
- **Remaining Roadmap**:
  - **Day 2**: Clinical safety pre-screen (`112`), Gemini NLU proposal adapter, Accountable Human Handoff service + overdue escalation, Staff JWKS auth/RBAC, background recovery worker.
  - **Day 3**: English browser voice (`en-IN` / `en-US`) + text fallback UI, consent/confirmation cards, `112` emergency banner, Staff Dashboard.
  - **Day 4**: Full 30-scenario scripted acceptance test suite, end-to-end hardening, and CODERED ’26 demo readiness.
