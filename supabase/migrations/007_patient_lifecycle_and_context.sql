-- Day 3.6 Migration 007: Patient Lifecycle Continuity, Returning-Patient Synthetic Verification,
-- Multi-Patient Family Context Isolation, and Consultation Completion Tracking.
-- Additive and non-destructive: preserves all existing Day 1-3.5 records and constraints.

-- 1. Revocable high-entropy synthetic returning-patient & representative access credentials
-- Security note: these are synthetic hackathon demonstration credentials, NOT production identity verification.
CREATE TABLE IF NOT EXISTS patient_access_credentials (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    credential_code_hash text NOT NULL UNIQUE,
    code_prefix text NOT NULL,
    issued_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    scope text NOT NULL DEFAULT 'returning_and_representative' CHECK (
        scope IN ('self_only', 'returning_and_representative', 'guardian')
    ),
    failed_attempts integer NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    locked_until timestamptz,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '30 days'),
    revoked_at timestamptz,
    revoked_reason text,
    last_used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_patient_creds_patient
    ON patient_access_credentials (patient_id, created_at DESC);

-- 2. Per-patient context isolation inside one conversation session
-- Separates caller identity, active patient context, representative authorization, and registration drafts.
CREATE TABLE IF NOT EXISTS session_patient_contexts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES conversation_sessions(id) ON DELETE CASCADE,
    patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    relationship text NOT NULL DEFAULT 'self' CHECK (
        relationship IN ('self', 'mother', 'father', 'spouse', 'brother', 'sister', 'child', 'other')
    ),
    patient_mode text NOT NULL DEFAULT 'new' CHECK (
        patient_mode IN ('new', 'returning', 'authorized_family')
    ),
    authorization_status text NOT NULL DEFAULT 'pending' CHECK (
        authorization_status IN (
            'pending',
            'authorized_self',
            'authorized_representative',
            'authorized_guardian',
            'authorized_returning',
            'revoked',
            'declined'
        )
    ),
    representative_consent_given boolean NOT NULL DEFAULT false,
    representative_consent_at timestamptz,
    minor_guardian_confirmed boolean NOT NULL DEFAULT false,
    verified_credential_id uuid REFERENCES patient_access_credentials(id) ON DELETE SET NULL,
    draft_slots jsonb NOT NULL DEFAULT '{}'::jsonb,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_session_patient_context
    ON session_patient_contexts (session_id)
    WHERE is_active = true;

CREATE INDEX IF NOT EXISTS idx_session_contexts_session_patient
    ON session_patient_contexts (session_id, patient_id, updated_at DESC);

-- 3. Additive lifecycle metadata on conversation_sessions, verified_actions, and appointments
ALTER TABLE conversation_sessions
    ADD COLUMN IF NOT EXISTS caller_patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS active_context_id uuid REFERENCES session_patient_contexts(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS conversation_closed boolean NOT NULL DEFAULT false;

ALTER TABLE verified_actions
    ADD COLUMN IF NOT EXISTS patient_context_id uuid REFERENCES session_patient_contexts(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS target_patient_id uuid REFERENCES patients(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS followup_id uuid;

CREATE INDEX IF NOT EXISTS idx_verified_actions_target_patient
    ON verified_actions (session_id, target_patient_id, created_at DESC)
    WHERE target_patient_id IS NOT NULL;

ALTER TABLE appointments
    ADD COLUMN IF NOT EXISTS source_context_id uuid REFERENCES session_patient_contexts(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS followup_id uuid,
    ADD COLUMN IF NOT EXISTS consultation_completed_at timestamptz,
    ADD COLUMN IF NOT EXISTS consultation_completed_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS attendance_status text NOT NULL DEFAULT 'scheduled' CHECK (
        attendance_status IN ('scheduled', 'attended', 'consultation_completed', 'no_show', 'cancelled')
    );

-- 4. Lock down Supabase Data API exposure strictly (backend service-role APIs enforce authorization)
ALTER TABLE patient_access_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE session_patient_contexts ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON patient_access_credentials, session_patient_contexts FROM anon, authenticated;
