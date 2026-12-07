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
- `pending_confirmation`: `{ operation_id, action_type, confirmation_token, expires_at, summary, confirmation_prompt }` (never sent to Gemini).
- `permitted_next_action`, `safety_status` (`112` guidance & `is_locked_clinical`), `handoff_status`, `booking_verification_status`, `recovery_pending` (`HTTP 202` when `true`), and `nlu_status`.
