-- Day 3 Execution 2/3: Additive staff authorization scope, accountable handoff ownership,
-- dual-deadline administrative SLA metadata, ownership history, and strict Supabase Data API hardening.

-- 1. Extend staff_profiles roles (adding 'supervisor'), clinic/hospital scoping, and lifecycle timestamps
ALTER TABLE staff_profiles
    DROP CONSTRAINT IF EXISTS staff_profiles_role_check;

ALTER TABLE staff_profiles
    ADD CONSTRAINT staff_profiles_role_check CHECK (
        role IN ('receptionist', 'supervisor', 'nurse', 'clinician', 'admin')
    );

ALTER TABLE staff_profiles
    ADD COLUMN IF NOT EXISTS clinic_id uuid REFERENCES clinics(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS allowed_queues jsonb,
    ADD COLUMN IF NOT EXISTS deactivated_at timestamptz,
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

-- 2. Extend handoff_tickets with clinic scoping, dual SLA deadlines, actor tracking, notes, and optimistic version
ALTER TABLE handoff_tickets
    ADD COLUMN IF NOT EXISTS clinic_id uuid REFERENCES clinics(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS ack_sla_due_at timestamptz,
    ADD COLUMN IF NOT EXISTS resolution_sla_due_at timestamptz,
    ADD COLUMN IF NOT EXISTS acknowledged_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS resolved_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS escalation_reason text,
    ADD COLUMN IF NOT EXISTS last_progress_note text,
    ADD COLUMN IF NOT EXISTS last_updated_by_staff_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();

-- Backfill dual SLA deadlines cleanly for existing tickets
UPDATE handoff_tickets
SET ack_sla_due_at = CASE priority
        WHEN 'stat' THEN created_at + interval '2 minutes'
        WHEN 'urgent' THEN created_at + interval '10 minutes'
        ELSE created_at + interval '30 minutes'
    END,
    resolution_sla_due_at = sla_due_at
WHERE ack_sla_due_at IS NULL OR resolution_sla_due_at IS NULL;

-- 3. Append-only handoff ownership & state transition history
CREATE TABLE IF NOT EXISTS handoff_ownership_history (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id uuid NOT NULL REFERENCES handoff_tickets(id) ON DELETE CASCADE,
    previous_owner_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    new_owner_id uuid REFERENCES staff_profiles(user_id) ON DELETE SET NULL,
    previous_status text,
    new_status text,
    actor_type text NOT NULL CHECK (actor_type IN ('system', 'recovery_worker', 'staff')),
    actor_id text NOT NULL,
    action text NOT NULL,
    reason text,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE handoff_ownership_history ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_handoff_history_select ON handoff_ownership_history;
CREATE POLICY staff_handoff_history_select ON handoff_ownership_history
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

-- 4. Additive structured state/entity links on audit_events
ALTER TABLE audit_events
    ADD COLUMN IF NOT EXISTS previous_state text,
    ADD COLUMN IF NOT EXISTS new_state text,
    ADD COLUMN IF NOT EXISTS reason text,
    ADD COLUMN IF NOT EXISTS operation_id uuid,
    ADD COLUMN IF NOT EXISTS ticket_id uuid,
    ADD COLUMN IF NOT EXISTS clinic_id uuid REFERENCES clinics(id) ON DELETE SET NULL;

-- 5. Operational indexes for prioritization, SLA detection, workload, and audit lookups
CREATE INDEX IF NOT EXISTS idx_handoff_clinic_status
    ON handoff_tickets (clinic_id, status, priority, sla_due_at);
CREATE INDEX IF NOT EXISTS idx_handoff_assigned_staff
    ON handoff_tickets (assigned_staff_id, status, resolved_at);
CREATE INDEX IF NOT EXISTS idx_handoff_ack_sla
    ON handoff_tickets (ack_sla_due_at, sla_breached)
    WHERE status = 'open';
CREATE INDEX IF NOT EXISTS idx_ownership_history_ticket
    ON handoff_ownership_history (ticket_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_audit_ticket_op
    ON audit_events (ticket_id, operation_id, created_at DESC);

-- 6. Strengthen Supabase Data API / RLS boundaries (mutations & private reads go through FastAPI RBAC)
DROP POLICY IF EXISTS staff_handoffs_update ON handoff_tickets;

REVOKE ALL ON audit_events, handoff_ownership_history, staff_profiles, handoff_tickets,
    verified_actions, patients, appointments, conversation_sessions,
    recovery_ledger_events, clinical_escalations, idempotency_keys FROM anon;

REVOKE INSERT, UPDATE, DELETE ON audit_events, handoff_ownership_history, staff_profiles,
    handoff_tickets, verified_actions, patients, appointments,
    conversation_sessions, recovery_ledger_events, clinical_escalations, idempotency_keys FROM authenticated;
