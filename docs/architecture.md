# CareLoop AI — Architecture Overview (MVP Scope)

CareLoop AI separates **untrusted conversational NLU** (English Browser Speech Recognition + Text Fallback + Gemini API) from **deterministic scheduling & clinical safety** (FastAPI Verified Action Engine + Clinical Safety Engine + Supabase PostgreSQL constraints).

## MVP Scope
- **Included**: English browser voice (`en-IN` / `en-US`) with text fallback, explicit consent-based synthetic patient registration, appointment booking, Verified Action Engine, Persistent Recovery Ledger, Clinical Safety Pre-Screen (`112` Indian emergency guidance), Accountable Human Handoff, and Authenticated Staff Dashboard (Supabase Auth JWKS).
- **Deferred (Post-MVP)**: Appointment rescheduling and cancellation.

## Core Guarantees
1. **Clinical Safety Pre-Screen (`POST /api/v1/intake/evaluate`)**:
   - Runs deterministically **before** any future Gemini invocation (`ready_for_nlu: true` only for non-locked administrative requests).
   - Classifies bounded input (`<= 1000` chars) into `administrative_request`, `possible_emergency`, `clinical_advice_request`, `uncertain_clinical_request`, `human_assistance_requested`, or `unclear_administrative_request`.
   - Delivers immediate **`112`** Indian emergency guidance for possible emergencies even during a database outage, without falsely claiming a ticket was saved or staff acknowledged it.
   - Enforces persistent `ESCALATED` + `is_locked_clinical` locks across consent, registration, booking, and recovery while preserving any previously committed appointments and allowing read-only operation reconciliation.
2. **Minimal Accountable Handoff (`handoff_tickets`)**:
   - Stores demonstration `destination_queue` labels (`Emergency assistance`, `Clinical staff`, `Reception`) in `context_snapshot` JSONB without claiming live hospital monitoring.
   - Distinguishes `ticket_created_staff_acknowledgement_pending`, `staff_acknowledged`, `ticket_resolved`, and `ticket_persistence_failed`.
   - Prevents concurrent duplicate active tickets using `FOR UPDATE` session locking.
3. **Cryptographic Session Ownership & Anti-Enumeration**:
   - `POST /api/v1/sessions` issues a 256-bit `X-Session-Token` stored hashed as `session_token_hash`. Session UUID alone never authorizes private session data; unauthenticated emergency messages return `401` with generic `112` guidance only.
4. **Verified Action Engine (`No promise without proof`) & Duplicate Prevention**:
   - Stages proposals as `awaiting_confirmation`, persists `intent_persisted`, executes atomic PostgreSQL transactions (`FOR UPDATE OF ps`), verifies post-commit via independent read-back, and reconciles `unknown` states by `operation_id`.
   - Hard DB locks: `uq_active_schedule_slot`, `uq_active_provider_slot`, `excl_patient_overlapping_appointment` (`btree_gist`), and session-bound `idempotency_keys`.

## Clinical Safety Limitations & Deployment Requirement
- CareLoop AI is an **administrative hospital receptionist**, **not** a medical diagnostic, triage, or clinical decision-support system.
- Deterministic keyword/clause pre-screening with basic negation handling cannot guarantee detection of all medical emergencies, atypical symptom presentations, or multilingual/colloquial phrasing.
- **Hospital-approved clinical validation, governance sign-off, and live clinical staffing integration are strictly required before any real-world deployment.**

---

## Frontend Conversation Contract (`POST /api/v1/conversation/turn`)

Required Headers:
- `X-Session-Token`: Secret session credential issued once by `POST /api/v1/sessions`.
- `Idempotency-Key`: Session-scoped unique key (`>= 8` chars) per turn.

Request Body (`ConversationTurnRequest`):
```json
{
  "session_id": "uuid",
  "message": "string (1..1000 chars)",
  "input_channel": "voice | text",
  "selected_schedule_slot_id": "uuid | null",
  "confirmation_token": "string | null",
  "confirm_decision": "confirm | reject | null"
}
```

Response Body (`ConversationTurnResponse`):
- `assistant_message`: Deterministic backend prompt/guidance.
- `session_state`: `{ fsm_state, workflow_stage, consent_status, patient_id, last_checkpoint_seq }`.
- `collected_fields` & `missing_fields`: Safe non-secret progress fields (`unclear_clarification_count` omitted).
- `available_slots`: Real PostgreSQL slots (`Asia/Kolkata` + UTC + `schedule_slot_id`).
- `pending_confirmation`: `{ operation_id, action_type, confirmation_token, expires_at, summary, confirmation_prompt }` (never sent to Gemini and never displayed to users in the UI).
- `permitted_next_action`, `safety_status` (`112` guidance & `is_locked_clinical`), `handoff_status`, `booking_verification_status`, `recovery_pending` (`HTTP 202` when `true`), and `nlu_status`.

---

## Day 2 Voice Assistant 2.0, Responsiveness & Three-Language Architecture

- **Voice Assistant 2.0 (`voiceController.ts`, `VoiceControlsBar.tsx`, `PatientPortalPage.tsx`)**:
  - 11-state deterministic voice machine (`IDLE`, `STARTING`, `LISTENING`, `HEARING_SPEECH`, `FINALIZING`, `PROCESSING`, `SPEAKING`, `WAITING_FOR_CONFIRMATION`, `RECOVERY_PENDING`, `ERROR`, `STOPPED`).
  - `WebSpeechRecognitionProvider` runs `continuous = true` and `interimResults = true` with contextual phrase biasing disabled by default (`phrases-not-supported` single-attempt fallback) and `VoiceTranscriptTracker` slot-indexed deduplication.
  - Adaptive Smart Conversation grace (`computeAdaptiveGraceMs`), instant **Send Now** finalization override, real `performance.now()` latency diagnostics (`VoiceLatencyTracker`, including `endOfSpeechWaitMs`, `ttsDelayMs`, and `totalTurnMs`), and Web Audio RMS microphone level meter (`MicAudioLevelMonitor`).
- **Context-Aware Numerical & Indian Date Normalization (`voiceSpeechNormalizer.ts`, `demographic_parser.py`)**:
  - Uses backend `workflow_stage` and `missing_fields` (`resolveExpectedField`) so bare spoken phone sequences (`"Nine nine zero zero zero zero seven seven two two"`), `double`/`triple` digit phrases, mixed words/digits, and Devanagari/Kannada digits normalize cleanly without requiring `"My phone number is"`.
  - All patient-facing dates render in `DD-MM-YYYY` (`15-06-2002`) while preserving ISO `YYYY-MM-DD` internally for FastAPI/Pydantic/PostgreSQL.
- **Centralized Three-Language Layer (`i18n.ts`, `localization.py`, `clinical_safety.py`)**:
  - Shares one backend orchestrator, Verified Action Engine, and PostgreSQL schema strictly across **`en-IN` (default), `hi-IN` (Hindi/Hinglish), and `kn-IN` (Kannada/Kanglish)** (all LTR). Legacy `ur-IN` sessions fall back safely to `en-IN` without losing patient data or operation state.
  - Clinical safety runs on the **original utterance** before normalization, including English, Hindi, and Kannada emergency, clinical advice, SOV post-clause negation, and fallback safety rules.
  - Native TTS availability is checked at runtime (`pickPreferredVoiceForLanguage`); missing native voices trigger an explicit localized text notice rather than silently speaking non-English text with an English voice.

---

## Deterministic Fast-Path & Pluggable AI Provider Readiness

- **Deterministic Routing First (`conversation_service.py`)**: Pre-consent/post-consent repeat requests (`not_invoked_repeat_request`), consent, local registration, and locally resolved department/date/slot selections bypass external LLM calls while preserving `DEFAULT_TIMEOUT_MS = 6000`, `@lru_cache` client reuse, and a 60s `429` cooldown circuit breaker in `gemini_nlu.py`.
- **Minimal Multi-Provider Extension Strategy (Post-MVP)**:
  - Keep Gemini (`extract_administrative_intent`) as default configurable NLU provider with deterministic fallback intact.
  - To utilize hackathon credits (e.g., **AI Grants India**, **Agnes AI**, or **Adaption Labs**) after Round 2 closure without altering scheduling or DB integrity, isolate provider calls behind a single `AdministrativeNLUProvider` interface accepting `(sanitized_text, fsm_state) -> GeminiNLUResponse`.
  - Every provider remains strictly untrusted: regex PII/secret redaction runs before outbound calls, clinical safety runs before everything, and FastAPI retains exclusive PostgreSQL write authority.

---

## Day 2 Phase 4 Privacy, Safety & Recovery Behavior

- **Local Demographic Processing (`demographic_parser.py`) & Privacy Hardening**:
  - Clinical safety screening runs **first** on raw user input before any sanitization or extraction.
  - Structured synthetic registration (`registration_data`) and natural-language demographic collection (`REGISTERING` / `IDENTIFYING`) run deterministically on the backend (supporting Indian `DD/MM/YYYY`, `DD-MM-YYYY`, `15 June 2002`, `YYYY-MM-DD`, `+91` / 10-digit phones, and flagging ambiguous dates like `04/07/2002` for clarification while masking date spans so date fragments never match phone numbers). **Gemini is not invoked for routine registration (`not_invoked_local_registration`).**
  - Non-registration administrative turns pass through `sanitize_administrative_text_for_gemini` to strip obvious PII and block secret-like values (`AIza...`, JWTs, `Bearer ...`, `postgres://...`, `session_token=...`) before `generate_content`. Regex/heuristic filtering does **not** guarantee complete privacy protection on arbitrary free text.
- **Browser Session Recovery & Duplicate Prevention**:
  - Confirmation `Idempotency-Key`s are scoped to `(sessionId, operationId, confirm_decision, confirmationToken, message)` via `resolveScopedTurnIdempotencyKey` and protected against same-tick double clicks via `InFlightTurnGuard` (never falling back to generic keys).
  - Page refresh calls `GET /api/v1/sessions/{session_id}/recover`, restores `clinical_safety` (`112` banner, lock state disabling routine registration/booking, and reconstructed `HandoffTicketResult` distinguishing pending vs acknowledged vs resolved vs failed persistence), and reconciles `lastOperationId` via `GET /api/v1/bookings/operations/{operation_id}`.
  - Unresolved `HTTP 202` (`recovery_pending=true` / `status='unknown'`) outcomes disable new booking creation and session abandonment (`Clear Tab Session`) until the original `operation_id` is reconciled.
- **Verification Evidence (Day 2 Phase 4)**:
  - Verified live React + FastAPI + Supabase PostgreSQL end-to-end synthetic booking (`session_id=2de5a511...`, `appointment_id=6e9405ba-1ad8-45d3-983b-c04a8c1461c1`, `operation_id=07ead7c3-58a8-41d0-a1b0-107769e4aaae`, `APPOINTMENT_COUNT=1`, `verified_actions.status='verified'`).
  - Verified controlled `BookingTestHooks` HTTP failure recovery (`503` pre-intent failure with 0 rows, `202 recovery_pending=true` lost-response reconciliation to exact 1 appointment, and post-escalation appointment preservation).
  - **Day 3 Phase 1 Autonomous Recovery & Patient Visibility (`recovery_worker.py`, `004_autonomous_recovery_worker.sql`)**:
    - Standalone worker (`scripts/run_recovery_worker.py`) + opt-in lifespan hook (`RECOVERY_WORKER_EMBEDDED_ENABLED=false` default to avoid duplicate Uvicorn reload loops) discovers eligible `book_appointment` operations via `FOR UPDATE SKIP LOCKED`, claims atomically with `worker_claim_token` + `lease_epoch` + `locked_until >= now()` fencing, reconciles committed appointments first (Case A), safely retries definitely uncommitted authorized operations (Case B) without minting new tokens or changing slots, schedules bounded backoff+jitter retries (Case C), and escalates unresolved operations to durable `handoff_tickets` (`operation_id` linked).
  - **Day 3 Staff Operations, SLA & Analytics (`005`–`006` migrations, `staff.py`, `sla_service.py`, `staff_handoff_service.py`, `staff_analytics_service.py`)**:
    - 21 protected `/api/v1/staff/*` endpoints backed by Supabase GoTrue auth proxy, JWKS (`ES256`/`RS256`) verification + live PostgreSQL `staff_profiles` checks, RBAC + clinic/queue IDOR enforcement, optimistic `version` locking, append-only `handoff_ownership_history`, dual administrative SLA policies (`2/10/30 min` ack, `15/45/180 min` resolution), and null-safe analytics (`Test Synth %` fixture filtering + `null` on zero denominator).
    - Direct Data API grants (`006_harden_data_api_grants.sql`) strip all write/`TRUNCATE` privileges from `anon` and `authenticated` roles across all `14` RLS-enabled tables.
    - `SessionStatusResponse.latest_recovery_operation` + bounded visibility-aware frontend polling keep patients informed truthfully (`Processing`, `Verification Pending`, `Recovery Scheduled`, `Recovering`, `Verified Outcome`, `Human Assistance Required`, `Unresolved`) in `en-IN`, `hi-IN`, and `kn-IN`. See [DAY3_RECOVERY_WORKER.md](./DAY3_RECOVERY_WORKER.md) and [STAFF_DASHBOARD_API_CONTRACT.md](./STAFF_DASHBOARD_API_CONTRACT.md).
  - **Day 3 Staff Command Centre & UI Verification**: Genuine Supabase GoTrue Sign-In, Refresh, Logout, Request Journey Timeline, Verified Receipt (`VERIFIED DB PROOF` vs `NOT YET VERIFIED`), and all 8 Staff Operations modules verified in Chrome Playwright (`360/768/1280/1440px`, `0` console errors; `day3-complete-candidate`).
  - **Day 3.5 Multi-Provider AI & Smallest.ai Voice Intelligence (`day3.5-intelligence-upgrade`)**: Adds direct HTTPX `openai_nlu.py` (`gpt-5-nano` strict JSON Schema, `reasoning_effort="minimal"`), `nlu_router.py` (single-provider budget-safe routing with deterministic fallback), and `voice_provider_service.py` / `voice.py` Smallest.ai (`lightning-v3.1` WAV TTS + consent-gated `pulse` STT across `en-IN`, `hi-IN`, `kn-IN`) integrated with `SmallestAudioTtsPlayer` browser fallback. See [AI_PROVIDER_ARCHITECTURE.md](./AI_PROVIDER_ARCHITECTURE.md) and [VOICE_PROVIDER_INTEGRATION.md](./VOICE_PROVIDER_INTEGRATION.md).
  - **Day 3.6 Intelligent Patient Lifecycle Management (`day3.6-patient-lifecycle`)**: Adds additive migrations `007` & `008` (`patient_access_credentials`, `session_patient_contexts`, `patient_followups`, `patient_notification_preferences`, `followup_reminder_jobs`, `patient_notifications`), isolated multi-patient family switching, revocable high-entropy returning passes (`CL-...`), consultation completion gating, clinician-provenance follow-ups, unified recovery + reminder worker sweeps (`run_recovery_worker.py`), and Staff Follow-Up Command Centre. See [PATIENT_CONTEXT_ARCHITECTURE.md](./PATIENT_CONTEXT_ARCHITECTURE.md), [FOLLOW_UP_MANAGEMENT_GUIDE.md](./FOLLOW_UP_MANAGEMENT_GUIDE.md), and [NOTIFICATION_WORKER_GUIDE.md](./NOTIFICATION_WORKER_GUIDE.md).
