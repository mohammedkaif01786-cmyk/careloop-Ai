-- Day 3 Closure Hardening: Revoke dangerous Data API privileges (including TRUNCATE, which bypasses PostgreSQL RLS)
-- from anon and authenticated roles across all public schema tables while preserving intended read-only RLS policies.

REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON clinics, providers, provider_schedules
    FROM anon, authenticated;

REVOKE TRUNCATE, REFERENCES, TRIGGER
    ON appointments, audit_events, clinical_escalations, conversation_sessions,
       handoff_ownership_history, handoff_tickets, idempotency_keys, patients,
       recovery_ledger_events, staff_profiles, verified_actions
    FROM anon, authenticated;
