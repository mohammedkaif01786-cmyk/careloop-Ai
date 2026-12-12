-- 010_lab_report_status.sql
-- Phase 4: Additive, non-destructive schema for authorized synthetic laboratory report status tracking
-- and immutable status-transition audit history.
--
-- Security:
--   - Synthetic demo records only (is_synthetic = true CHECK).
--   - Zero laboratory measurement values or clinical interpretation columns.
--   - RLS enabled and all Data API privileges revoked from anon & authenticated.
-- Target: Apply ONLY to isolated disposable test DB until separate cloud/production approval.

CREATE TABLE IF NOT EXISTS public.lab_reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    report_reference text NOT NULL UNIQUE,
    patient_id uuid NOT NULL REFERENCES public.patients(id) ON DELETE CASCADE,
    clinic_id uuid NOT NULL REFERENCES public.clinics(id) ON DELETE CASCADE,
    test_name text NOT NULL,
    collected_at timestamptz,
    status text NOT NULL DEFAULT 'ordered' CHECK (
        status IN ('ordered', 'sample_collected', 'processing', 'ready', 'delayed', 'cancelled')
    ),
    expected_available_at timestamptz,
    ready_at timestamptz,
    delay_reason text,
    collection_instructions text NOT NULL DEFAULT 'Please collect your printed report from the Ground Floor Diagnostics Desk with a valid photo ID.',
    updated_by_staff_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chk_lab_report_ready_ts CHECK (
        status <> 'ready' OR ready_at IS NOT NULL
    )
);

CREATE INDEX IF NOT EXISTS idx_lab_reports_patient_updated
    ON public.lab_reports (patient_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_lab_reports_clinic_status
    ON public.lab_reports (clinic_id, status, updated_at DESC);

-- Immutable audit history of every laboratory report status transition
CREATE TABLE IF NOT EXISTS public.lab_report_status_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    report_id uuid NOT NULL REFERENCES public.lab_reports(id) ON DELETE CASCADE,
    previous_status text,
    new_status text NOT NULL CHECK (
        new_status IN ('ordered', 'sample_collected', 'processing', 'ready', 'delayed', 'cancelled')
    ),
    expected_available_at timestamptz,
    reason text,
    actor_type text NOT NULL CHECK (actor_type IN ('system', 'staff')),
    actor_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_lab_report_events_report
    ON public.lab_report_status_events (report_id, created_at ASC);

-- Strict RLS & Data API privilege hardening (matches 003, 005, 006, 007, 008, 009)
ALTER TABLE public.lab_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lab_report_status_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_lab_reports_select ON public.lab_reports;
CREATE POLICY staff_lab_reports_select ON public.lab_reports
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_lab_report_events_select ON public.lab_report_status_events;
CREATE POLICY staff_lab_report_events_select ON public.lab_report_status_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

REVOKE ALL ON public.lab_reports, public.lab_report_status_events FROM anon, authenticated;
