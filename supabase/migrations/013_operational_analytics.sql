-- 013_operational_analytics.sql
-- Phase 7: Privacy-Preserving Structured Operational Analytics Events
--
-- Design & Security:
--   - Additive, non-destructive migration; preserves all tables/constraints from 001-012.
--   - Allowlisted structured columns ONLY (zero free-text payload, zero raw transcripts,
--     zero raw audio, zero patient names/phones/emails/tokens/access codes).
--   - Idempotent deduplication via UNIQUE (dedup_key).
--   - Synthetic demo indicator enforced via CHECK (is_synthetic = true).
--   - Row Level Security enabled; all direct Data API privileges revoked from anon & authenticated.
--   - Retention policy: synthetic operational events retained for 90 days in demo environments.
--
-- Target: Apply ONLY to isolated disposable local PostgreSQL test database until separate approval.

CREATE TABLE IF NOT EXISTS public.operational_analytics_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dedup_key text UNIQUE,
    event_category text NOT NULL CHECK (
        event_category IN (
            'conversation_turn',
            'knowledge_query',
            'nlu_inference',
            'voice_operation',
            'protected_action_lifecycle'
        )
    ),
    clinic_id uuid REFERENCES public.clinics(id) ON DELETE SET NULL,
    session_ref text NOT NULL CHECK (
        length(session_ref) BETWEEN 4 AND 40
        AND session_ref ~ '^[A-Za-z0-9_-]+$'
    ),
    operation_id uuid,
    department text CHECK (
        department IS NULL OR (length(department) BETWEEN 2 AND 48 AND department ~ '^[A-Za-z0-9 _&-]+$')
    ),
    language_code text NOT NULL DEFAULT 'en-IN' CHECK (
        language_code IN ('en-IN', 'hi-IN', 'kn-IN')
    ),
    provider_id text NOT NULL DEFAULT 'internal' CHECK (
        provider_id IN (
            'internal',
            'openai',
            'gemini',
            'deterministic_fallback',
            'smallest_pulse',
            'smallest_lightning',
            'browser_fallback'
        )
    ),
    outcome text NOT NULL CHECK (
        outcome IN (
            'answered',
            'clarification_needed',
            'unknown_escalated',
            'clinical_safety_blocked',
            'success',
            'fallback',
            'timeout',
            'error',
            'rejected',
            'completed'
        )
    ),
    duration_ms integer CHECK (
        duration_ms IS NULL OR (duration_ms >= 0 AND duration_ms <= 600000)
    ),
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    is_demo_scenario boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ops_analytics_clinic_created
    ON public.operational_analytics_events (clinic_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ops_analytics_category_created
    ON public.operational_analytics_events (event_category, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ops_analytics_lang_provider_created
    ON public.operational_analytics_events (language_code, provider_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ops_analytics_created_at
    ON public.operational_analytics_events (created_at DESC);

ALTER TABLE public.operational_analytics_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_select_operational_analytics_events ON public.operational_analytics_events;
CREATE POLICY staff_select_operational_analytics_events
    ON public.operational_analytics_events
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.staff_profiles sp
            WHERE sp.user_id = auth.uid()
              AND sp.is_active = true
              AND sp.role IN ('supervisor', 'admin')
              AND (sp.clinic_id IS NULL OR sp.clinic_id = operational_analytics_events.clinic_id)
        )
    );

REVOKE ALL ON TABLE public.operational_analytics_events FROM anon, authenticated;
