-- 015_email_notifications.sql
-- Revised Phase 9: Durable Transactional Email Queue, Attempt History & Patient Email Preferences
--
-- Security & Reliability:
--   - Additive, non-destructive migration; preserves 001-014.
--   - Separate patient appointment email and follow-up reminder opt-in flags.
--   - Unique idempotency_key prevents duplicate email sends.
--   - Distinct status lifecycle: pending, processing, provider_accepted, delivered, failed, suppressed, uncertain.
--   - Never classifies provider_accepted as confirmed delivery.
--   - RLS enabled; direct anon/authenticated privileges revoked.
--
-- Target: Apply ONLY to isolated disposable local PostgreSQL test database until separate approval.

ALTER TABLE public.patient_notification_preferences
    ADD COLUMN IF NOT EXISTS appointment_email_opt_in boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS followup_email_opt_in boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS email_verified boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS representative_contact_email text;

CREATE TABLE IF NOT EXISTS public.email_notification_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key text NOT NULL UNIQUE,
    clinic_id uuid REFERENCES public.clinics(id) ON DELETE SET NULL,
    patient_id uuid REFERENCES public.patients(id) ON DELETE CASCADE,
    staff_recipient_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    recipient_type text NOT NULL CHECK (
        recipient_type IN ('patient', 'family_representative', 'staff')
    ),
    recipient_email text NOT NULL,
    recipient_masked text NOT NULL,
    notification_type text NOT NULL CHECK (
        notification_type IN (
            'booking_confirmed',
            'booking_rescheduled',
            'booking_cancelled',
            'appointment_reminder',
            'revisit_reminder_3d',
            'revisit_reminder_1d',
            'revisit_reminder_due',
            'lab_report_ready',
            'callback_update',
            'staff_urgent_handoff',
            'staff_callback_assigned',
            'staff_sla_overdue',
            'staff_supervisor_escalation'
        )
    ),
    language_code text NOT NULL DEFAULT 'en-IN' CHECK (
        language_code IN ('en-IN', 'hi-IN', 'kn-IN')
    ),
    related_operation_id uuid,
    related_appointment_id uuid REFERENCES public.appointments(id) ON DELETE SET NULL,
    related_followup_id uuid REFERENCES public.patient_followups(id) ON DELETE SET NULL,
    subject text NOT NULL,
    body_text text NOT NULL,
    body_html text NOT NULL,
    scheduled_for timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN (
            'pending',
            'processing',
            'provider_accepted',
            'delivered',
            'failed',
            'suppressed',
            'uncertain'
        )
    ),
    provider_name text NOT NULL DEFAULT 'brevo',
    provider_message_id text,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    next_retry_at timestamptz,
    last_error_code text,
    last_error_message text,
    suppression_reason text,
    delivery_evidence jsonb,
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_email_jobs_due
    ON public.email_notification_jobs (status, scheduled_for)
    WHERE status IN ('pending', 'uncertain');

CREATE INDEX IF NOT EXISTS idx_email_jobs_clinic_created
    ON public.email_notification_jobs (clinic_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_email_jobs_patient
    ON public.email_notification_jobs (patient_id, status);

CREATE INDEX IF NOT EXISTS idx_email_jobs_appointment
    ON public.email_notification_jobs (related_appointment_id, status);

CREATE INDEX IF NOT EXISTS idx_email_jobs_followup
    ON public.email_notification_jobs (related_followup_id, status);

CREATE TABLE IF NOT EXISTS public.email_notification_attempts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL REFERENCES public.email_notification_jobs(id) ON DELETE CASCADE,
    attempt_number integer NOT NULL CHECK (attempt_number >= 1),
    provider_name text NOT NULL,
    http_status integer,
    outcome_status text NOT NULL CHECK (
        outcome_status IN ('provider_accepted', 'delivered', 'failed', 'suppressed', 'uncertain')
    ),
    provider_message_id text,
    error_code text,
    error_detail text,
    attempted_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_email_attempts_job
    ON public.email_notification_attempts (job_id, attempt_number DESC);

ALTER TABLE public.email_notification_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.email_notification_attempts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_select_email_notification_jobs ON public.email_notification_jobs;
CREATE POLICY staff_select_email_notification_jobs
    ON public.email_notification_jobs
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.staff_profiles sp
            WHERE sp.user_id = auth.uid()
              AND sp.is_active = true
              AND (sp.clinic_id IS NULL OR sp.clinic_id = email_notification_jobs.clinic_id)
        )
    );

DROP POLICY IF EXISTS staff_select_email_notification_attempts ON public.email_notification_attempts;
CREATE POLICY staff_select_email_notification_attempts
    ON public.email_notification_attempts
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.email_notification_jobs j
            JOIN public.staff_profiles sp ON sp.user_id = auth.uid() AND sp.is_active = true
            WHERE j.id = email_notification_attempts.job_id
              AND (sp.clinic_id IS NULL OR sp.clinic_id = j.clinic_id)
        )
    );

REVOKE ALL ON TABLE public.email_notification_jobs FROM anon, authenticated;
REVOKE ALL ON TABLE public.email_notification_attempts FROM anon, authenticated;
