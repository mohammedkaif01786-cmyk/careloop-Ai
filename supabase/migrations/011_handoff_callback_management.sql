-- 011_handoff_callback_management.sql
-- Phase 5: Additive schema for department-routed contextual handoffs, verified callback requests,
-- optimistic concurrency ownership protection, and immutable callback audit timelines.
--
-- Security:
--   - Synthetic demo records only (is_synthetic = true CHECK).
--   - Explicit callback consent enforced at DB level (callback_consent_given = true).
--   - RLS enabled and all Data API privileges revoked from anon & authenticated.
-- Target: Apply ONLY to isolated disposable test DB until separate cloud/production approval.

-- 1. Expand public.verified_actions.action_type CHECK to include 'request_callback' & 'cancel_callback'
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
          AND c.conname = 'chk_verified_actions_action_type_v2'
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
            RAISE EXCEPTION 'Migration 011 aborted: expected public.verified_actions.action_type CHECK constraint not found.';
        END IF;

        EXECUTE format('ALTER TABLE public.verified_actions DROP CONSTRAINT %I', con_name);
        ALTER TABLE public.verified_actions
            ADD CONSTRAINT chk_verified_actions_action_type_v2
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
                    'request_handoff',
                    'request_callback',
                    'cancel_callback'
                )
            );
    END IF;
END $$;

-- 2. Additive department_queue metadata on existing handoff_tickets (preserving all existing rows/SLAs)
ALTER TABLE public.handoff_tickets
    ADD COLUMN IF NOT EXISTS department_queue text DEFAULT 'reception',
    ADD COLUMN IF NOT EXISTS preferred_language text DEFAULT 'en-IN';

-- 3. Durable, verified callback requests (linked to verified_actions.operation_id for idempotency & recovery)
CREATE TABLE IF NOT EXISTS public.callback_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    callback_reference text NOT NULL UNIQUE,
    operation_id uuid NOT NULL UNIQUE REFERENCES public.verified_actions(operation_id) ON DELETE RESTRICT,
    session_id uuid NOT NULL REFERENCES public.conversation_sessions(id) ON DELETE CASCADE,
    patient_id uuid REFERENCES public.patients(id) ON DELETE SET NULL,
    patient_context_id uuid REFERENCES public.session_patient_contexts(id) ON DELETE SET NULL,
    clinic_id uuid NOT NULL REFERENCES public.clinics(id) ON DELETE CASCADE,
    department_queue text NOT NULL CHECK (
        department_queue IN (
            'reception',
            'appointment_assistance',
            'billing_insurance',
            'diagnostics',
            'clinical_assistance'
        )
    ),
    priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'urgent')),
    preferred_language text NOT NULL DEFAULT 'en-IN',
    reason text NOT NULL,
    contact_phone_e164 text NOT NULL,
    callback_consent_given boolean NOT NULL CHECK (callback_consent_given = true),
    preferred_window_start timestamptz NOT NULL,
    preferred_window_end timestamptz NOT NULL,
    linked_appointment_id uuid REFERENCES public.appointments(id) ON DELETE SET NULL,
    linked_report_id uuid REFERENCES public.lab_reports(id) ON DELETE SET NULL,
    status text NOT NULL DEFAULT 'requested' CHECK (
        status IN (
            'requested',
            'assigned',
            'acknowledged',
            'in_progress',
            'completed',
            'unable_to_reach',
            'cancelled'
        )
    ),
    assigned_staff_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    acknowledged_at timestamptz,
    completed_at timestamptz,
    cancelled_at timestamptz,
    outcome_notes text,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_callback_window_range CHECK (preferred_window_end > preferred_window_start),
    CONSTRAINT chk_callback_outcome_when_completed CHECK (
        status <> 'completed' OR (
            completed_at IS NOT NULL
            AND length(btrim(coalesce(outcome_notes, ''))) > 0
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_callback_requests_clinic_status
    ON public.callback_requests (clinic_id, department_queue, status, preferred_window_start);

CREATE INDEX IF NOT EXISTS idx_callback_requests_patient
    ON public.callback_requests (patient_id, created_at DESC)
    WHERE patient_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_callback_requests_session
    ON public.callback_requests (session_id, created_at DESC);

-- 4. Immutable callback lifecycle audit timeline
CREATE TABLE IF NOT EXISTS public.callback_request_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    callback_id uuid NOT NULL REFERENCES public.callback_requests(id) ON DELETE CASCADE,
    previous_status text,
    new_status text NOT NULL,
    previous_owner_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    new_owner_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    actor_type text NOT NULL CHECK (actor_type IN ('system', 'patient_session', 'staff')),
    actor_id text NOT NULL,
    action text NOT NULL,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_callback_events_callback
    ON public.callback_request_events (callback_id, created_at ASC);

-- 5. Strict RLS & Data API privilege hardening
ALTER TABLE public.callback_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.callback_request_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_callback_requests_select ON public.callback_requests;
CREATE POLICY staff_callback_requests_select ON public.callback_requests
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_callback_events_select ON public.callback_request_events;
CREATE POLICY staff_callback_events_select ON public.callback_request_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

REVOKE ALL ON public.callback_requests, public.callback_request_events FROM anon, authenticated;
