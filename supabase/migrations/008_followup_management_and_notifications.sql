-- Day 3.6 Migration 008: Doctor-Recommended Follow-Up Management, Notification Consent,
-- Durable Reminder Scheduler/Worker, and Privacy-Preserving In-App Notifications.

-- 1. Doctor-recommended administrative follow-up records (never inferred from booking alone)
CREATE TABLE IF NOT EXISTS patient_followups (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    source_appointment_id uuid NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,
    source_consultation_completed_at timestamptz NOT NULL,
    provider_id uuid NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    clinic_id uuid NOT NULL REFERENCES clinics(id) ON DELETE CASCADE,
    specialty text NOT NULL,
    recorded_by_staff_id uuid NOT NULL REFERENCES staff_profiles(user_id) ON DELETE RESTRICT,
    clinician_instruction_provenance text NOT NULL,
    instruction_type text NOT NULL CHECK (
        instruction_type IN ('specific_date', 'after_days', 'after_weeks', 'after_months', 'conditional')
    ),
    interval_value integer CHECK (interval_value IS NULL OR interval_value > 0),
    condition_code text CHECK (
        condition_code IS NULL OR condition_code IN (
            'after_completing_medicines',
            'after_diagnostic_tests',
            'after_receiving_reports',
            'after_completing_treatment',
            'custom_clinician_condition'
        )
    ),
    condition_label text,
    patient_reported_ready boolean NOT NULL DEFAULT false,
    patient_reported_ready_at timestamptz,
    recommended_date_ist date,
    window_start_ist date,
    window_end_ist date,
    status text NOT NULL DEFAULT 'scheduled' CHECK (
        status IN (
            'awaiting_clarification',
            'scheduled',
            'due',
            'booking_in_progress',
            'appointment_booked',
            'completed',
            'overdue',
            'withdrawn',
            'cancelled'
        )
    ),
    linked_appointment_id uuid REFERENCES appointments(id) ON DELETE SET NULL,
    linked_operation_id uuid,
    requires_staff_intervention boolean NOT NULL DEFAULT false,
    intervention_reason text,
    preferred_doctor_unavailable boolean NOT NULL DEFAULT false,
    allow_alternative_provider boolean NOT NULL DEFAULT false,
    amended_count integer NOT NULL DEFAULT 0 CHECK (amended_count >= 0),
    last_amended_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    amendment_reason text,
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_active_followup_per_source_appt
    ON patient_followups (source_appointment_id)
    WHERE status NOT IN ('withdrawn', 'cancelled');

CREATE INDEX IF NOT EXISTS idx_patient_followups_patient_status
    ON patient_followups (patient_id, status, recommended_date_ist);

CREATE INDEX IF NOT EXISTS idx_patient_followups_clinic_queue
    ON patient_followups (clinic_id, status, recommended_date_ist);

-- Wire follow-up foreign keys cleanly onto verified_actions and appointments
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_verified_actions_followup_id'
    ) THEN
        ALTER TABLE verified_actions
            ADD CONSTRAINT fk_verified_actions_followup_id
            FOREIGN KEY (followup_id) REFERENCES patient_followups(id) ON DELETE SET NULL;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_appointments_followup_id'
    ) THEN
        ALTER TABLE appointments
            ADD CONSTRAINT fk_appointments_followup_id
            FOREIGN KEY (followup_id) REFERENCES patient_followups(id) ON DELETE SET NULL;
    END IF;
END $$;

-- 2. Explicit, patient-specific, purpose-specific notification consent & preferences
-- Strictly separate from general registration consent and follow-up clinical/admin status.
CREATE TABLE IF NOT EXISTS patient_notification_preferences (
    patient_id uuid PRIMARY KEY REFERENCES patients(id) ON DELETE CASCADE,
    reminder_consent_status text NOT NULL DEFAULT 'not_requested' CHECK (
        reminder_consent_status IN ('not_requested', 'granted', 'declined', 'revoked')
    ),
    consent_recorded_at timestamptz,
    consent_revoked_at timestamptz,
    consent_version text,
    preferred_channel text NOT NULL DEFAULT 'in_app' CHECK (
        preferred_channel IN ('in_app', 'browser_push', 'sms', 'whatsapp', 'email', 'voice')
    ),
    sms_opt_in boolean NOT NULL DEFAULT false,
    whatsapp_opt_in boolean NOT NULL DEFAULT false,
    email_opt_in boolean NOT NULL DEFAULT false,
    browser_push_opt_in boolean NOT NULL DEFAULT false,
    quiet_hours_start_ist integer NOT NULL DEFAULT 9 CHECK (quiet_hours_start_ist BETWEEN 0 AND 23),
    quiet_hours_end_ist integer NOT NULL DEFAULT 20 CHECK (quiet_hours_end_ist BETWEEN 0 AND 23),
    snoozed_until timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 3. Persistent database-backed reminder scheduler & atomic worker jobs (separate from recovery worker)
CREATE TABLE IF NOT EXISTS followup_reminder_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    followup_id uuid NOT NULL REFERENCES patient_followups(id) ON DELETE CASCADE,
    patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    recipient_patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    reminder_type text NOT NULL CHECK (
        reminder_type IN ('3_days_before', '1_day_before', 'due_date', 'snoozed_followup')
    ),
    schedule_occurrence text NOT NULL,
    scheduled_for timestamptz NOT NULL,
    channel text NOT NULL DEFAULT 'in_app' CHECK (
        channel IN ('in_app', 'browser_push', 'sms', 'whatsapp', 'email', 'voice')
    ),
    status text NOT NULL DEFAULT 'scheduled' CHECK (
        status IN ('scheduled', 'in_progress', 'sent', 'suppressed', 'failed', 'escalated')
    ),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_retry_at timestamptz,
    worker_claim_token uuid,
    locked_until timestamptz,
    lease_epoch integer NOT NULL DEFAULT 0 CHECK (lease_epoch >= 0),
    last_error_category text,
    suppression_reason text,
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_reminder_job_idempotent UNIQUE (
        followup_id,
        schedule_occurrence,
        recipient_patient_id,
        channel
    )
);

CREATE INDEX IF NOT EXISTS idx_reminder_jobs_due
    ON followup_reminder_jobs (status, scheduled_for, next_retry_at, locked_until)
    WHERE status IN ('scheduled', 'in_progress');

-- 4. Durable privacy-preserving in-app notifications (no medical diagnosis/meds in payloads)
CREATE TABLE IF NOT EXISTS patient_notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reminder_job_id uuid UNIQUE REFERENCES followup_reminder_jobs(id) ON DELETE SET NULL,
    followup_id uuid NOT NULL REFERENCES patient_followups(id) ON DELETE CASCADE,
    patient_id uuid NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
    channel text NOT NULL DEFAULT 'in_app',
    delivery_status text NOT NULL DEFAULT 'in_app_persisted' CHECK (
        delivery_status IN (
            'in_app_persisted',
            'browser_displayed',
            'external_not_sent',
            'external_delivered',
            'external_failed'
        )
    ),
    title_en text NOT NULL,
    title_hi text NOT NULL,
    title_kn text NOT NULL,
    body_en text NOT NULL,
    body_hi text NOT NULL,
    body_kn text NOT NULL,
    recommended_date_ist date,
    is_read boolean NOT NULL DEFAULT false,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_patient_notifications_inbox
    ON patient_notifications (patient_id, is_read, created_at DESC);

-- 5. Strict Supabase Data API / RLS protection on all new lifecycle tables
ALTER TABLE patient_followups ENABLE ROW LEVEL SECURITY;
ALTER TABLE patient_notification_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE followup_reminder_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE patient_notifications ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON patient_followups, patient_notification_preferences, followup_reminder_jobs, patient_notifications
    FROM anon, authenticated;
