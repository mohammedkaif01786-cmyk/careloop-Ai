-- 009_appointment_modifications.sql
-- Phase 3: Additive, non-destructive schema support for verified appointment rescheduling,
-- verified cancellation, optimistic concurrency, and immutable modification history.
--
-- Repeatability: Safe to re-run (idempotent via named constraint & IF NOT EXISTS checks).
-- Security: Preserves all existing RLS policies & grants; locks down new table to backend/staff only.
-- Target: Apply ONLY to verified disposable test DB until separate production/cloud approval is granted.

-- 1. Expand public.appointments.status CHECK to allow 'cancelled'
--    (releases slot in 002 partial unique/exclusion indexes WHERE status IN ('confirmed', 'checked_in'))
DO $$
DECLARE
    con_name text;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'appointments'
          AND c.conname = 'chk_appointments_status'
    ) THEN
        SELECT c.conname INTO con_name
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'appointments'
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) ILIKE '%status%'
          AND pg_get_constraintdef(c.oid) ILIKE '%confirmed%'
          AND pg_get_constraintdef(c.oid) ILIKE '%checked_in%'
          AND pg_get_constraintdef(c.oid) ILIKE '%completed%'
          AND pg_get_constraintdef(c.oid) NOT ILIKE '%attendance_status%';

        IF con_name IS NULL THEN
            RAISE EXCEPTION 'Migration 009 aborted: expected public.appointments.status CHECK constraint not found.';
        END IF;

        EXECUTE format('ALTER TABLE public.appointments DROP CONSTRAINT %I', con_name);
        ALTER TABLE public.appointments
            ADD CONSTRAINT chk_appointments_status
            CHECK (status IN ('confirmed', 'checked_in', 'completed', 'cancelled'));
    END IF;
END $$;

-- 2. Additive optimistic concurrency & latest-modification metadata on public.appointments
ALTER TABLE public.appointments
    ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    ADD COLUMN IF NOT EXISTS last_modified_operation_id uuid REFERENCES public.verified_actions(operation_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS rescheduled_from_slot_id uuid REFERENCES public.provider_schedules(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS rescheduled_at timestamptz,
    ADD COLUMN IF NOT EXISTS reschedule_count integer NOT NULL DEFAULT 0 CHECK (reschedule_count >= 0),
    ADD COLUMN IF NOT EXISTS cancelled_at timestamptz,
    ADD COLUMN IF NOT EXISTS cancellation_reason text;

CREATE INDEX IF NOT EXISTS idx_appointments_last_modified_op
    ON public.appointments (last_modified_operation_id)
    WHERE last_modified_operation_id IS NOT NULL;

-- 3. Expand public.verified_actions.action_type CHECK + add target_appointment_id
DO $$
DECLARE
    con_name text;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'verified_actions'
          AND c.conname = 'chk_verified_actions_action_type'
    ) THEN
        SELECT c.conname INTO con_name
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'verified_actions'
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) ILIKE '%action_type%'
          AND pg_get_constraintdef(c.oid) ILIKE '%book_appointment%';

        IF con_name IS NULL THEN
            RAISE EXCEPTION 'Migration 009 aborted: expected public.verified_actions.action_type CHECK constraint not found.';
        END IF;

        EXECUTE format('ALTER TABLE public.verified_actions DROP CONSTRAINT %I', con_name);
        ALTER TABLE public.verified_actions
            ADD CONSTRAINT chk_verified_actions_action_type
            CHECK (
                action_type IN (
                    'record_consent',
                    'lookup_patient',
                    'register_patient',
                    'check_availability',
                    'book_appointment',
                    'reschedule_appointment',
                    'cancel_appointment',
                    'escalate_clinical',
                    'request_handoff'
                )
            );
    END IF;
END $$;

ALTER TABLE public.verified_actions
    ADD COLUMN IF NOT EXISTS target_appointment_id uuid REFERENCES public.appointments(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_verified_actions_target_appt
    ON public.verified_actions (target_appointment_id, created_at DESC)
    WHERE target_appointment_id IS NOT NULL;

-- 4. Expand public.conversation_sessions.fsm_state CHECK for isolated modification confirmation states
DO $$
DECLARE
    con_name text;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'conversation_sessions'
          AND c.conname = 'chk_conversation_sessions_fsm_state'
    ) THEN
        SELECT c.conname INTO con_name
        FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'conversation_sessions'
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) ILIKE '%fsm_state%'
          AND pg_get_constraintdef(c.oid) ILIKE '%CONFIRMING_BOOKING%';

        IF con_name IS NULL THEN
            RAISE EXCEPTION 'Migration 009 aborted: expected public.conversation_sessions.fsm_state CHECK constraint not found.';
        END IF;

        EXECUTE format('ALTER TABLE public.conversation_sessions DROP CONSTRAINT %I', con_name);
        ALTER TABLE public.conversation_sessions
            ADD CONSTRAINT chk_conversation_sessions_fsm_state
            CHECK (
                fsm_state IN (
                    'GREETING',
                    'CONSENT',
                    'IDENTIFYING',
                    'REGISTERING',
                    'CONFIRMING_REGISTRATION',
                    'SLOT_SELECTION',
                    'CONFIRMING_BOOKING',
                    'CONFIRMING_RESCHEDULE',
                    'CONFIRMING_CANCELLATION',
                    'BOOKED',
                    'ESCALATED',
                    'HANDOFF'
                )
            );
    END IF;
END $$;

-- 5. Immutable per-operation appointment modification history
--    Guarantees historical operation verification & recovery even after subsequent modifications.
CREATE TABLE IF NOT EXISTS public.appointment_modification_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    operation_id uuid NOT NULL UNIQUE REFERENCES public.verified_actions(operation_id) ON DELETE RESTRICT,
    appointment_id uuid NOT NULL REFERENCES public.appointments(id) ON DELETE CASCADE,
    patient_id uuid NOT NULL REFERENCES public.patients(id) ON DELETE CASCADE,
    action_type text NOT NULL CHECK (action_type IN ('reschedule_appointment', 'cancel_appointment')),
    before_version integer NOT NULL CHECK (before_version >= 1),
    after_version integer NOT NULL CHECK (after_version > before_version),
    before_status text NOT NULL,
    after_status text NOT NULL,
    before_slot_id uuid REFERENCES public.provider_schedules(id) ON DELETE SET NULL,
    after_slot_id uuid REFERENCES public.provider_schedules(id) ON DELETE SET NULL,
    before_provider_id uuid REFERENCES public.providers(id) ON DELETE SET NULL,
    after_provider_id uuid REFERENCES public.providers(id) ON DELETE SET NULL,
    before_clinic_id uuid REFERENCES public.clinics(id) ON DELETE SET NULL,
    after_clinic_id uuid REFERENCES public.clinics(id) ON DELETE SET NULL,
    before_slot_start timestamptz NOT NULL,
    before_slot_end timestamptz NOT NULL,
    after_slot_start timestamptz NOT NULL,
    after_slot_end timestamptz NOT NULL,
    reason text,
    performed_by_session_id uuid REFERENCES public.conversation_sessions(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_appt_mod_events_appt
    ON public.appointment_modification_events (appointment_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_appt_mod_events_patient
    ON public.appointment_modification_events (patient_id, created_at DESC);

-- 6. Strict RLS & Data API privilege hardening on new table (matches migrations 003, 005, 006, 007, 008)
ALTER TABLE public.appointment_modification_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_appt_mod_events_select ON public.appointment_modification_events;
CREATE POLICY staff_appt_mod_events_select ON public.appointment_modification_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

REVOKE ALL ON public.appointment_modification_events FROM anon, authenticated;
