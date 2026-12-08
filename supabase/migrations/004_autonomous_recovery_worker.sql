-- Day 3 Phase 1: Additive persistent recovery lifecycle metadata on verified_actions
-- and optional operation_id linkage on handoff_tickets.
-- Fully backward-compatible with Round 2 MVP (all new columns nullable or defaulted).

ALTER TABLE verified_actions
    ADD COLUMN IF NOT EXISTS recovery_eligible boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS recovery_status text NOT NULL DEFAULT 'none' CHECK (
        recovery_status IN (
            'none',
            'pending',
            'scheduled',
            'in_progress',
            'recovered',
            'escalated',
            'ineligible',
            'terminal_failed'
        )
    ),
    ADD COLUMN IF NOT EXISTS last_recovery_attempt_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_failure_code text,
    ADD COLUMN IF NOT EXISTS worker_claim_token uuid,
    ADD COLUMN IF NOT EXISTS lease_epoch integer NOT NULL DEFAULT 0 CHECK (lease_epoch >= 0),
    ADD COLUMN IF NOT EXISTS recovery_completed_at timestamptz,
    ADD COLUMN IF NOT EXISTS requires_staff_escalation boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS escalation_reason text,
    ADD COLUMN IF NOT EXISTS handoff_ticket_id uuid REFERENCES handoff_tickets(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS terminal_recovery_state text;

ALTER TABLE handoff_tickets
    ADD COLUMN IF NOT EXISTS operation_id uuid REFERENCES verified_actions(operation_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_verified_actions_worker_eligible
    ON verified_actions (recovery_status, next_recovery_at, locked_until)
    WHERE recovery_status IN ('pending', 'scheduled', 'in_progress')
       OR status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown');

CREATE INDEX IF NOT EXISTS idx_handoff_operation_id
    ON handoff_tickets (operation_id)
    WHERE operation_id IS NOT NULL;
