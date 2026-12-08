# CareLoop AI

**Team Crimson Codex — CODERED ’26 (Cassette Labs Track: Autonomous Hospital Receptionist)**

CareLoop AI is a deterministic-first, voice-capable hospital receptionist and accountable request-management system built with **React (Vite + TypeScript)**, **FastAPI**, **Supabase PostgreSQL**, **Gemini API**, **Browser Speech Recognition**, and an **Autonomous PostgreSQL Recovery Worker** (Day 3 Phase 1 on `day3-reliability-v2`).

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

- **Voice Assistant 2.0 & Three-Language Support (Round 2 MVP)**:
  - **Modes**: Manual Voice Mode (dictate, edit, send) and Smart Conversation Mode (consent-gated continuous turn-taking with adaptive silence grace `computeAdaptiveGraceMs`, instant **Send Now** override, automatic pause on confirmation/clinical lock/HTTP 202 recovery/tab hide, and **Interrupt & Speak** half-duplex TTS interruption).
  - **Context-Aware Numerical & Indian Date Normalization**: Bare spoken digit runs (`"Nine nine zero zero zero zero seven seven two two"` -> `9900007722`), `double`/`triple` digit phrases, mixed words/digits, Devanagari (`०-९`) and Kannada (`೦-೯`) digits, and spoken dates (`"Fifteenth June two thousand two"` -> `15-06-2002`) formatted cleanly as `DD-MM-YYYY` in patient-facing UI while keeping ISO `YYYY-MM-DD` internally.
  - **Three Supported Languages**: Strictly **English (`en-IN`)**, **Hindi (`hi-IN` & Hinglish)**, and **Kannada (`kn-IN` & Kanglish)** sharing one deterministic orchestrator, PostgreSQL schema, proactive upcoming-date fallback, multilingual `112` safety pre-screening, and runtime native TTS voice detection (never silently speaking Hindi/Kannada in an English voice). Legacy `ur-IN` requests fall back safely to `en-IN`.
  - **Compatibility & Diagnostics**: `phrases-not-supported` safely disabled by default with one-time standard fallback, `VoiceTranscriptTracker` duplicate prevention, live Web Audio RMS microphone indicator, and `performance.now()` latency diagnostics (`Mic Startup`, `First Interim`, `Final Result`, `End-of-Speech Wait`, `Backend Turn`, `TTS Startup`, `Total Turn`). See [INTERRUPTED_DEVELOPMENT_RECOVERY_REPORT.md](./docs/INTERRUPTED_DEVELOPMENT_RECOVERY_REPORT.md).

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
| `POST /api/v1/conversation/turn` | `X-Session-Token` + `Idempotency-Key` | End-to-end deterministic + Gemini-assisted intake turn returning frontend state contract. |
| `POST /api/v1/patients/register/propose` | `X-Session-Token` | Validate synthetic demographics & issue single-use `confirmation_token`. |
| `POST /api/v1/patients/register/confirm` | `X-Session-Token` + `Idempotency-Key` | Confirm or reject pending synthetic registration. |
| `GET /api/v1/availability` | Public | Query open future slots (`specialty`, `provider_id`, `date_ist`). |
| `POST /api/v1/bookings/propose` | `X-Session-Token` | Validate slot/consent/registration & issue `operation_id` + `confirmation_token`. |
| `POST /api/v1/bookings/confirm` | `X-Session-Token` + `Idempotency-Key` | Persist intent, execute atomic DB booking, and verify post-commit. |
| `GET /api/v1/bookings/operations/{operation_id}` | `X-Session-Token` | Reconcile or inspect verified booking status by `operation_id`. |
| `/api/v1/staff/*` (21 routes) | `Authorization: Bearer <jwt>` | Protected Staff Operations (auth login/refresh/logout, summary, clinic-scoped appointments, recovery monitor, handoff queue & lifecycle, SLA, workload, analytics, audit). See [STAFF_DASHBOARD_API_CONTRACT.md](./docs/STAFF_DASHBOARD_API_CONTRACT.md). |

Swagger UI is available at `http://127.0.0.1:8000/docs` when running the backend locally.

---

## Startup & Testing Instructions

### 1. Environment Setup
Copy `.env.example` to `.env` and populate your Supabase Session Pooler `DATABASE_URL` (`?sslmode=require`), `SUPABASE_URL`, and `SUPABASE_ANON_KEY`. Never commit `.env`.

### 2. Start Backend & Autonomous Recovery Worker (FastAPI + Worker CLI)
```powershell
# Terminal 1 — FastAPI Backend
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload

# Terminal 2 — Autonomous Recovery Worker (standalone process avoids reload duplicates)
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe scripts\run_recovery_worker.py
```

### 2b. Apply Day 3 Additive Recovery Migration (Idempotent)
```powershell
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\004_autonomous_recovery_worker.sql
```

### 3. Seed Synthetic Demo Data (Idempotent)
```powershell
.\.venv\Scripts\python.exe scripts\seed_synthetic.py --dry-run
.\.venv\Scripts\python.exe scripts\seed_synthetic.py
```

### 4. Example End-to-End Synthetic Conversation & Booking Workflows
Run the scripted Day 2 conversation demonstration (deterministic multi-turn registration, consent, IST date/slot booking, post-commit verification, replay idempotency, recovery, `112` escalation, plus a bounded live Gemini turn):
```powershell
.\.venv\Scripts\python.exe scripts\demo_day2_conversation.py
```

Or run the Day 1 direct verified-booking script:
```powershell
.\.venv\Scripts\python.exe scripts\demo_day1_flow.py
```

### 5. Run Tests
```powershell
# Local unit tests (no DB required)
.\.venv\Scripts\python.exe -m pytest tests/unit -v

# Live Supabase PostgreSQL & Gemini integration tests (Day 1 + Day 2 suites)
.\.venv\Scripts\python.exe -m pytest tests/integration -v
```

### 6. Run Frontend Regression Tests & Build
```powershell
cd C:\Users\moham\CareLoop-AI\frontend
npm.cmd install
node --test tests/*.test.ts
npm.cmd run build
```

---

## Known Limitations & Remaining Roadmap

- **Current Verified Limitations**:
  - **Voice Input & Browser Compatibility**: Browser `SpeechRecognition`/`webkitSpeechRecognition` (`en-IN`, `hi-IN`, `kn-IN` with internal `en-US` recognition fallback) and `speechSynthesis` depend on browser/OS support (Chromium/Edge/Chrome recommended; browsers without Web Speech support gracefully fall back to text input). Browser speech recognition may route audio through external vendor speech services; speech processing is not guaranteed purely local.
  - **Staff Dashboard (Day 3 Execution 2/3)**: Autonomous Recovery Worker and Staff Dashboard API contract ([STAFF_DASHBOARD_API_CONTRACT.md](./docs/STAFF_DASHBOARD_API_CONTRACT.md)) are complete on `day3-reliability-v2`; Supabase Auth JWKS staff endpoints and Staff Dashboard UI remain for Execution 2/3 (`Emergency assistance`, `Clinical staff`, `Reception` remain demonstration queue labels).
  - **Privacy & Redaction Boundaries**: Local demographic intake (`demographic_parser.py` & `registration_data`) avoids sending routine registration details to Gemini, and pre-Gemini regex sanitization blocks secret-like tokens; however, heuristic filtering on arbitrary free text does not guarantee complete privacy protection.
  - **Session Storage Trade-off**: Demonstration credentials (`sessionId`, `X-Session-Token`) are stored in browser `sessionStorage` (tab-scoped, vulnerable to XSS if untrusted scripts ran); production healthcare deployments should use `HttpOnly`, `Secure`, `SameSite` cookies.
  - **Gemini Free-Tier Quota**: External Gemini calls fall back automatically to local deterministic extraction on upstream `429` (`quota_exhausted`) or `504` (`timeout`).
  - **Clinical Pre-Screening**: Deterministic keyword/negation rules cannot detect every atypical clinical emergency; formal hospital governance approval is required before any real-world use.
- **Remaining Roadmap**:
  - **Day 3 / Next**: Staff JWKS auth/dashboard (`handoff_tickets` acknowledgement), and autonomous background recovery worker.
  - **Final Hardening**: Full acceptance verification and CODERED ’26 demo readiness.
