# CareLoop AI — Architecture Overview (MVP Scope)

CareLoop AI separates **untrusted conversational NLU** (English Browser Speech Recognition + Text Fallback + Gemini API) from **deterministic scheduling & clinical safety** (FastAPI Verified Action Engine + Supabase PostgreSQL constraints).

## MVP Scope
- **Included**: English browser voice (`en-IN` / `en-US`) with text fallback, explicit consent-based synthetic patient registration, appointment booking, Verified Action Engine, Persistent Recovery Ledger, Clinical Escalation (`112` Indian emergency guidance), Accountable Human Handoff, and Authenticated Staff Dashboard (Supabase Auth JWKS).
- **Deferred (Post-MVP)**: Appointment rescheduling and cancellation.

## Core Guarantees (Implemented on Day 1)
1. **Cryptographic Session Ownership**: `POST /api/v1/sessions` issues a 256-bit `X-Session-Token` stored hashed as `session_token_hash`. Session UUID alone never authorizes access.
2. **Consent Gate & Anti-Enumeration**: Registration and booking require `consent_status = 'granted'`. Duplicate demographic matches from unauthenticated sessions are rejected (`409`) without exposing existing `patient_id` or `mrn`.
3. **Verified Action Engine (`No promise without proof`)**:
   - Stages proposals as `awaiting_confirmation` with expiring single-use confirmation tokens.
   - Persists `intent_persisted` before executing the PostgreSQL booking transaction.
   - Locks `provider_schedules` (`FOR UPDATE OF ps`), inserts `appointments` with `operation_id`, and performs an independent post-commit read-back before marking `verified`.
   - Tracks `unknown` commit ambiguity and reconciles via `GET /api/v1/bookings/operations/{operation_id}` without duplicating bookings.
4. **Database-Level Duplicate Prevention**:
   - `uq_active_schedule_slot`, `uq_active_provider_slot`, `excl_patient_overlapping_appointment` (`btree_gist`), and session-bound `idempotency_keys`.
5. **Privacy & Minimal Audit Records**:
   - `recovery_ledger_events` and `audit_events` store minimal redacted summaries and SHA-256 hashes (no raw transcripts or secret tokens).
