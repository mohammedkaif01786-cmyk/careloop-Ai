# CareLoop AI

**Team Crimson Codex — CODERED ’26 (Cassette Labs Track: Autonomous Hospital Receptionist)**

CareLoop AI is a deterministic-first, multilingual hospital receptionist and accountable request-management system built with **React (Vite + TypeScript)**, **FastAPI**, **Supabase PostgreSQL & Auth**, **OpenAI (`gpt-5-nano`) / Gemini / Deterministic NLU**, **Smallest.ai (`lightning-v3.1` TTS + `pulse` STT) + Browser Web Speech Fallback**, an **Autonomous PostgreSQL Recovery, SLA & Follow-Up Reminder Worker**, and a **Role-Aware Staff Operations Command Centre** (`release/codered-round2`).

### Problem Statement & Product Solution
- **Problem:** Hospital outpatient intake suffers from repetitive manual desk friction, missed follow-up visits, dropped/ambiguous appointment bookings, unsafe symptom-chat hallucinations, and language barriers across regional speakers.
- **Solution:** CareLoop AI separates conversational understanding from deterministic clinical safety pre-screening (`112` Indian emergency lock before NLU), token-gated confirmation workflows (`No promise without proof` post-commit DB verification), multi-patient family isolation, clinician-provenance follow-ups, and accountable staff handoff queues with SLA tracking.

### Repository, Hosting & Release Links
- **Release Branch / Tag:** `release/codered-round2` (`codered26-round2-mvp`)
- **GitHub Repository:** Pending interactive `gh` / GitHub remote setup by owner (private repo recommended; see [DEPLOYMENT_GUIDE.md](./docs/DEPLOYMENT_GUIDE.md))
- **Hosted URLs (Render Blueprint Ready — [render.yaml](./render.yaml)):** Pending user Render login, isolated demo Supabase DB creation, and paid worker decision (`\$7/mo` Starter for continuous background worker); **Local Fallback Ready** (`http://127.0.0.1:5173/`, `http://127.0.0.1:5173/staff`, `http://127.0.0.1:8000/api/v1/health`).

### Business Model & Scalability Roadmap
- **Business Model Hypothesis:** B2B SaaS per-clinic monthly subscription + tiered automated patient engagement volume for Tier-1/2 multi-specialty clinics and diagnostic networks, reducing missed follow-ups and reception call overflow while keeping human staff in accountable oversight.
- **Scalability Roadmap:** Stateless FastAPI horizontal scaling behind TLS load balancers, PostgreSQL `FOR UPDATE SKIP LOCKED` partitioned worker pools, `aws-0-ap-south-1` compute co-location, EHR/HL7 FHIR adapter layer, and supervised multilingual voice customization.

---

## Round 2 Release Documentation & Backlog
- [ROUND2_RELEASE_REPORT.md](./docs/ROUND2_RELEASE_REPORT.md) — Complete MVP capability classification & release readiness gate.
- [KNOWN_ISSUES.md](./docs/KNOWN_ISSUES.md) & [HACKATHON_24HR_BACKLOG.md](./docs/HACKATHON_24HR_BACKLOG.md) — Transparently preserved Round 2 manual acceptance defects (#1–#12) & P0/P1/P2 sprint plan.
- [DEPLOYMENT_GUIDE.md](./docs/DEPLOYMENT_GUIDE.md), [ROUND2_DEMO_GUIDE.md](./docs/ROUND2_DEMO_GUIDE.md) & [RELEASE_SECURITY_CHECKLIST.md](./docs/RELEASE_SECURITY_CHECKLIST.md).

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
| `GET /api/v1/voice/capabilities` | Public | Safe runtime voice provider status (`smallest_tts_available`, supported EN/HI/KN voices, no secrets). |
| `POST /api/v1/voice/tts` | `X-Session-Token` | Streams `audio/wav` via Smallest.ai (`lightning-v3.1`) backend proxy with PII sanitization & browser fallback. |
| `POST /api/v1/voice/stt` | `X-Session-Token` + `consent=granted` | Consent-gated audio transcription via Smallest.ai (`pulse`) with immediate clinical safety pre-screening. |

Swagger UI is available at `http://127.0.0.1:8000/docs` when running the backend locally.

---

## Startup & Testing Instructions

### 0. Windows Smart App Control / PostgreSQL Client Setup (Persistent Across Restarts)
On Windows hosts with Smart App Control / CodeIntegrity enabled, PyPI's `psycopg_binary` unsigned DLLs (`libssl-3-x64-*.dll`) may be blocked (`Event ID 3077/3033`). CareLoop AI supports pure-Python `psycopg` (`PSYCOPG_IMPL=python`) backed by an officially signed EnterpriseDB/PostgreSQL `libpq.dll` in `%LOCALAPPDATA%\Programs\PostgreSQL\17\bin` (no Windows security downgrade required):

```powershell
# Verified one-command startup after any Windows reboot:
powershell -ExecutionPolicy Bypass -File C:\Users\moham\CareLoop-AI\backend\scripts\start_windows_runtime.ps1
```

Or per-shell manually:
```powershell
$env:PATH = "$env:LOCALAPPDATA\Programs\PostgreSQL\17\bin;$env:PATH"
$env:PSYCOPG_IMPL = "python"
```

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

### 2b. Apply Day 3 & Day 3.6 Migrations (Idempotent)
```powershell
cd C:\Users\moham\CareLoop-AI\backend
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\004_autonomous_recovery_worker.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\005_staff_operations_and_sla.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\006_harden_data_api_grants.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\007_patient_lifecycle_and_context.sql
.\.venv\Scripts\python.exe scripts\apply_migration.py ..\supabase\migrations\008_followup_management_and_notifications.sql
```

### 2c. Start React Frontend
```powershell
cd C:\Users\moham\CareLoop-AI\frontend
npm.cmd run dev
```
- **Patient Portal**: `http://127.0.0.1:5173/`
- **Staff Dashboard**: `http://127.0.0.1:5173/staff` (requires `SUPABASE_ANON_KEY` in `.env` and staff accounts provisioned server-side)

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
  - **Staff Operations & Authentication (Day 3 Verified)**: Genuine Supabase Auth GoTrue sign-in (`Receptionist` & `Supervisor`), `refresh`, `logout`, JWKS (`ES256`), clinic/queue RBAC across 21 `/api/v1/staff/*` routes, dual SLA (`2/10/30 min` ack, `15/45/180 min` resolution), and Chrome Playwright QA across `360/768/1280/1440px` (`0` console errors) are verified cleanly (`day3-complete-candidate`).
  - **Multi-Provider NLU & Smallest.ai Voice (Day 3.5)**: OpenAI `gpt-5-nano` (`reasoning_effort="minimal"`), Gemini (`gemini-3.5-flash` / `gemini-3.5-flash-lite`), and Smallest.ai (`lightning-v3.1` TTS + consent-gated `pulse` STT) route safely through backend proxies with PII/secret redaction and browser/deterministic fallbacks. See [AI_PROVIDER_ARCHITECTURE.md](./docs/AI_PROVIDER_ARCHITECTURE.md) and [VOICE_PROVIDER_INTEGRATION.md](./docs/VOICE_PROVIDER_INTEGRATION.md).
  - **Privacy & Redaction Boundaries**: Local demographic intake (`demographic_parser.py` & `registration_data`) avoids sending routine registration details to external NLU providers, and pre-call regex sanitization blocks secret-like tokens; however, heuristic filtering on arbitrary free text does not guarantee complete privacy protection.
  - **Session Storage Trade-off**: Demonstration credentials (`sessionId`, `X-Session-Token`, staff tokens) are stored in browser `sessionStorage` (tab-scoped, vulnerable to XSS if untrusted scripts ran); production healthcare deployments should use `HttpOnly`, `Secure`, `SameSite` cookies.
  - **Genuine Test Evidence (`release/codered-round2` Gate):** Frontend tests (`35 passed`), TypeScript (`tsc --noEmit`), Vite production build, Backend unit tests (`55 passed`), Live PostgreSQL deterministic integration suite (`32 passed, 2 live_gemini deselected`), Chromium desktop/mobile QA (`0` console/page/network errors), and zero committed secrets/PII. See [ROUND2_RELEASE_REPORT.md](./docs/ROUND2_RELEASE_REPORT.md).
- **Physical Hardware & Known Limitations:** Physical Windows microphone, speaker playback, room barge-in, and acoustic latency remain **`PENDING`** ([MANUAL_VOICE_ACCEPTANCE.md](./docs/MANUAL_VOICE_ACCEPTANCE.md)); 12 manual acceptance backlog items are tracked in [KNOWN_ISSUES.md](./docs/KNOWN_ISSUES.md). External SMS/WhatsApp/email dispatchers remain disabled (`external_not_sent`).
- **Next Steps (Hosted Deployment & 24-Hour Sprint):** Create private GitHub remote, provision clean isolated Supabase demo DB + Render services ([DEPLOYMENT_GUIDE.md](./docs/DEPLOYMENT_GUIDE.md)), and execute P0/P1 items from [HACKATHON_24HR_BACKLOG.md](./docs/HACKATHON_24HR_BACKLOG.md).
