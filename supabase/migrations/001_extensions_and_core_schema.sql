-- 001_extensions_and_core_schema.sql
-- Core CareLoop AI PostgreSQL schema for Supabase (MVP Scope: Registration + Booking + Recovery + Escalation + Handoff)

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- 1. Clinics
CREATE TABLE IF NOT EXISTS clinics (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE,
    timezone text NOT NULL DEFAULT 'Asia/Kolkata',
    hours_json jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 2. Providers
CREATE TABLE IF NOT EXISTS providers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    full_name text NOT NULL,
    specialty text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_clinic_name UNIQUE (clinic_id, full_name)
);

-- 3. Provider Schedules (authoritative bookable slots)
CREATE TABLE IF NOT EXISTS provider_schedules (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    slot_start timestamptz NOT NULL,
    slot_end timestamptz NOT NULL,
    is_blocked boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_schedule_slot_range CHECK (slot_end > slot_start),
    CONSTRAINT uq_provider_schedule_slot UNIQUE (provider_id, slot_start)
);

-- 4. Patients (synthetic records only; explicit consent required)
CREATE TABLE IF NOT EXISTS patients (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    mrn text NOT NULL UNIQUE,
    full_name text NOT NULL,
    full_name_normalized text NOT NULL,
    dob date NOT NULL,
    phone_e164 text NOT NULL,
    email text,
    preferred_channel text NOT NULL DEFAULT 'voice' CHECK (preferred_channel IN ('voice', 'text')),
    consent_given boolean NOT NULL DEFAULT false,
    consent_timestamp timestamptz,
    consent_version text,
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_patient_consent_timestamp CHECK (
        (consent_given = false AND consent_timestamp IS NULL)
        OR (consent_given = true AND consent_timestamp IS NOT NULL)
    ),
    CONSTRAINT uq_patient_identity UNIQUE (full_name_normalized, dob, phone_e164)
);

-- 5. Staff Profiles (maps user_id to Supabase auth.users.id)
CREATE TABLE IF NOT EXISTS staff_profiles (
    user_id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    full_name text NOT NULL,
    role text NOT NULL CHECK (role IN ('receptionist', 'nurse', 'clinician', 'admin')),
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 6. Conversation Sessions (Persistent FSM, Consent & Cryptographic Session Ownership)
-- Security: session_id (UUID) alone NEVER authorizes access; clients must present X-Session-Token matching session_token_hash.
CREATE TABLE IF NOT EXISTS conversation_sessions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_token_hash text NOT NULL,
    patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    consent_status text NOT NULL DEFAULT 'pending' CHECK (consent_status IN ('pending', 'granted', 'declined')),
    consent_granted_at timestamptz,
    fsm_state text NOT NULL DEFAULT 'GREETING' CHECK (
        fsm_state IN (
            'GREETING',
            'CONSENT',
            'IDENTIFYING',
            'REGISTERING',
            'CONFIRMING_REGISTRATION',
            'SLOT_SELECTION',
            'CONFIRMING_BOOKING',
            'BOOKED',
            'ESCALATED',
            'HANDOFF'
        )
    ),
    collected_slots jsonb NOT NULL DEFAULT '{}'::jsonb,
    pending_action jsonb,
    failure_count integer NOT NULL DEFAULT 0 CHECK (failure_count >= 0),
    is_locked_clinical boolean NOT NULL DEFAULT false,
    last_checkpoint_seq integer NOT NULL DEFAULT 0 CHECK (last_checkpoint_seq >= 0),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '4 hours'),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 7. Appointments (MVP: booking only; backed by valid schedule_slot_id & immutable operation_id)
CREATE TABLE IF NOT EXISTS appointments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id uuid NOT NULL UNIQUE,
    patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    provider_id uuid NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    schedule_slot_id uuid NOT NULL REFERENCES provider_schedules(id) ON DELETE RESTRICT,
    specialty text NOT NULL,
    slot_start timestamptz NOT NULL,
    slot_end timestamptz NOT NULL,
    reason text NOT NULL,
    status text NOT NULL DEFAULT 'confirmed' CHECK (
        status IN ('confirmed', 'checked_in', 'completed')
    ),
    source_session_id uuid REFERENCES conversation_sessions(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_appointment_slot_range CHECK (slot_end > slot_start)
);

-- 8. Recovery Ledger Events (Append-Only State Checkpoints; NO raw verbatim transcripts stored)
CREATE TABLE IF NOT EXISTS recovery_ledger_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    seq integer NOT NULL CHECK (seq >= 1),
    event_type text NOT NULL,
    input_channel text NOT NULL DEFAULT 'system' CHECK (input_channel IN ('voice', 'text', 'system')),
    transcript_sha256 text,
    redacted_summary text,
    nlu_intent_payload jsonb,
    checkpoint_snapshot jsonb NOT NULL,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ledger_session_seq UNIQUE (session_id, seq)
);

-- 9. Verified Actions (Persistent Intent, Ambiguity/Unknown Status, Post-Commit Read-Back & Recovery Worker Support)
CREATE TABLE IF NOT EXISTS verified_actions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    ledger_event_id uuid REFERENCES recovery_ledger_events(id) ON DELETE SET NULL,
    action_type text NOT NULL CHECK (
        action_type IN (
            'record_consent',
            'lookup_patient',
            'register_patient',
            'check_availability',
            'book_appointment',
            'escalate_clinical',
            'request_handoff'
        )
    ),
    proposed_payload jsonb NOT NULL,
    normalized_payload jsonb,
    status text NOT NULL CHECK (
        status IN (
            'proposed',
            'awaiting_confirmation',
            'intent_persisted',
            'executing',
            'committed_unverified',
            'verified',
            'unknown',
            'rejected',
            'failed'
        )
    ),
    rejection_reason text,
    confirmation_token_hash text UNIQUE,
    idempotency_key text UNIQUE,
    resulting_appointment_id uuid REFERENCES appointments(id) ON DELETE SET NULL,
    intent_persisted_at timestamptz,
    execution_started_at timestamptz,
    post_commit_verified_at timestamptz,
    recovery_attempts integer NOT NULL DEFAULT 0 CHECK (recovery_attempts >= 0),
    next_recovery_at timestamptz,
    locked_by_worker text,
    locked_until timestamptz,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    executed_at timestamptz
);

-- 10. Idempotency Keys
CREATE TABLE IF NOT EXISTS idempotency_keys (
    key text PRIMARY KEY,
    endpoint text NOT NULL,
    request_hash text NOT NULL,
    operation_id uuid,
    response_status integer NOT NULL,
    response_body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

-- 11. Clinical Escalations (Minimal redacted summary; Indian emergency guidance 112)
CREATE TABLE IF NOT EXISTS clinical_escalations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    severity text NOT NULL CHECK (severity IN ('stat', 'urgent', 'routine_clinical')),
    trigger_source text NOT NULL CHECK (trigger_source IN ('regex_prescreen', 'llm_classifier', 'both')),
    matched_rules jsonb NOT NULL DEFAULT '[]'::jsonb,
    symptom_summary text NOT NULL,
    redacted_trigger_summary text NOT NULL,
    emergency_guidance_code text NOT NULL DEFAULT '112',
    safety_banner_shown boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 12. Handoff Tickets (Accountable Staff Ownership & Overdue Escalation)
CREATE TABLE IF NOT EXISTS handoff_tickets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    escalation_id uuid REFERENCES clinical_escalations(id) ON DELETE SET NULL,
    reason_code text NOT NULL CHECK (
        reason_code IN ('clinical_escalation', 'repeated_failures', 'user_requested', 'duplicate_conflict', 'recovery_unresolved')
    ),
    priority text NOT NULL CHECK (priority IN ('stat', 'urgent', 'normal')),
    status text NOT NULL DEFAULT 'open' CHECK (
        status IN ('open', 'acknowledged', 'in_progress', 'resolved')
    ),
    summary text NOT NULL,
    context_snapshot jsonb NOT NULL,
    assigned_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    sla_due_at timestamptz NOT NULL,
    sla_breached boolean NOT NULL DEFAULT false,
    overdue_escalation_level integer NOT NULL DEFAULT 0 CHECK (overdue_escalation_level >= 0),
    escalated_overdue_at timestamptz,
    escalated_to_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    acknowledged_at timestamptz,
    resolved_at timestamptz,
    resolution_notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_handoff_owner_when_active CHECK (
        status = 'open' OR assigned_staff_id IS NOT NULL
    ),
    CONSTRAINT chk_handoff_resolution_notes CHECK (
        status <> 'resolved' OR (
            resolved_at IS NOT NULL
            AND length(btrim(coalesce(resolution_notes, ''))) > 0
        )
    )
);

-- 13. Audit Events (Minimal Accountability Trail; no raw transcripts or unnecessary PII)
CREATE TABLE IF NOT EXISTS audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_type text NOT NULL CHECK (actor_type IN ('system', 'recovery_worker', 'patient_session', 'staff')),
    actor_id text NOT NULL,
    entity_type text NOT NULL,
    entity_id text NOT NULL,
    action text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Operational & Recovery Indexes
CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON conversation_sessions (session_token_hash);
CREATE INDEX IF NOT EXISTS idx_appointments_patient_status ON appointments (patient_id, status);
CREATE INDEX IF NOT EXISTS idx_appointments_provider_start ON appointments (provider_id, slot_start);
CREATE INDEX IF NOT EXISTS idx_ledger_session_seq ON recovery_ledger_events (session_id, seq);
CREATE INDEX IF NOT EXISTS idx_verified_actions_recovery ON verified_actions (status, next_recovery_at)
    WHERE status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown');
CREATE INDEX IF NOT EXISTS idx_handoff_queue_priority ON handoff_tickets (status, priority, sla_due_at);
CREATE INDEX IF NOT EXISTS idx_handoff_overdue_scan ON handoff_tickets (sla_due_at, overdue_escalation_level)
    WHERE status IN ('open', 'acknowledged', 'in_progress');
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_events (entity_type, entity_id, created_at DESC);
