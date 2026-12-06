-- 003_rls_policies.sql
-- Enable Row-Level Security across all tables and enforce least-privilege policies.
-- FastAPI uses privileged server DB access for Verified Action Engine orchestration while verifying session ownership & staff JWTs.

ALTER TABLE clinics ENABLE ROW LEVEL SECURITY;
ALTER TABLE providers ENABLE ROW LEVEL SECURITY;
ALTER TABLE provider_schedules ENABLE ROW LEVEL SECURITY;
ALTER TABLE patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE appointments ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversation_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE recovery_ledger_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE verified_actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE idempotency_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical_escalations ENABLE ROW LEVEL SECURITY;
ALTER TABLE handoff_tickets ENABLE ROW LEVEL SECURITY;
ALTER TABLE staff_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;

-- Helper function: true when authenticated Supabase user is an active staff member
CREATE OR REPLACE FUNCTION public.is_active_staff()
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.staff_profiles sp
        WHERE sp.user_id = auth.uid()
          AND sp.is_active = true
    );
$$;

-- Public read-only access to clinic/provider directory & non-blocked schedules (zero PHI)
DROP POLICY IF EXISTS clinics_public_read ON clinics;
CREATE POLICY clinics_public_read ON clinics
    FOR SELECT TO anon, authenticated
    USING (true);

DROP POLICY IF EXISTS providers_public_read ON providers;
CREATE POLICY providers_public_read ON providers
    FOR SELECT TO anon, authenticated
    USING (is_active = true);

DROP POLICY IF EXISTS schedules_public_read ON provider_schedules;
CREATE POLICY schedules_public_read ON provider_schedules
    FOR SELECT TO anon, authenticated
    USING (is_blocked = false);

-- Staff-only policies for operational tables (explicitly denied to anon)
DROP POLICY IF EXISTS staff_profiles_self_read ON staff_profiles;
CREATE POLICY staff_profiles_self_read ON staff_profiles
    FOR SELECT TO authenticated
    USING (user_id = auth.uid() AND is_active = true);

DROP POLICY IF EXISTS staff_patients_select ON patients;
CREATE POLICY staff_patients_select ON patients
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_appointments_select ON appointments;
CREATE POLICY staff_appointments_select ON appointments
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_handoffs_select ON handoff_tickets;
CREATE POLICY staff_handoffs_select ON handoff_tickets
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_handoffs_update ON handoff_tickets;
CREATE POLICY staff_handoffs_update ON handoff_tickets
    FOR UPDATE TO authenticated
    USING (public.is_active_staff())
    WITH CHECK (public.is_active_staff());

DROP POLICY IF EXISTS staff_escalations_select ON clinical_escalations;
CREATE POLICY staff_escalations_select ON clinical_escalations
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_sessions_select ON conversation_sessions;
CREATE POLICY staff_sessions_select ON conversation_sessions
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_ledger_select ON recovery_ledger_events;
CREATE POLICY staff_ledger_select ON recovery_ledger_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_verified_actions_select ON verified_actions;
CREATE POLICY staff_verified_actions_select ON verified_actions
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_audit_select ON audit_events;
CREATE POLICY staff_audit_select ON audit_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());
