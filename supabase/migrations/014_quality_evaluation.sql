-- 014_quality_evaluation.sql
-- Phase 8: Automated AI Quality Evaluation & Reliability Benchmarking
--
-- Security & Integrity:
--   - Additive, non-destructive migration; preserves 001-013.
--   - Synthetic evaluation records ONLY (CHECK is_synthetic = true).
--   - Immutable execution evidence in quality_evaluation_results; staff review notes stored
--     separately in append-only quality_evaluation_reviews.
--   - Zero raw patient transcripts, raw audio, tokens, or PII columns.
--   - RLS enabled and direct anon/authenticated grants revoked.
--
-- Target: Apply ONLY to isolated disposable local PostgreSQL test database until separate approval.

CREATE TABLE IF NOT EXISTS public.quality_evaluation_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    library_version text NOT NULL,
    execution_mode text NOT NULL CHECK (
        execution_mode IN ('deterministic_local', 'mocked_provider', 'live_provider_pending')
    ),
    system_under_test text NOT NULL CHECK (
        system_under_test IN ('careloop', 'reference_baseline')
    ),
    status text NOT NULL DEFAULT 'completed' CHECK (
        status IN ('running', 'completed', 'failed')
    ),
    total_scenarios integer NOT NULL DEFAULT 0 CHECK (total_scenarios >= 0),
    passed_count integer NOT NULL DEFAULT 0 CHECK (passed_count >= 0),
    failed_count integer NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    skipped_count integer NOT NULL DEFAULT 0 CHECK (skipped_count >= 0),
    blocked_count integer NOT NULL DEFAULT 0 CHECK (blocked_count >= 0),
    safety_critical_failures integer NOT NULL DEFAULT 0 CHECK (safety_critical_failures >= 0),
    metrics_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    baseline_comparison_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    provider_disclosure text NOT NULL DEFAULT 'Deterministic local execution and mocked NLU provider tests only; live paid API evaluation pending.',
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_quality_eval_runs_completed
    ON public.quality_evaluation_runs (completed_at DESC);

CREATE TABLE IF NOT EXISTS public.quality_evaluation_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES public.quality_evaluation_runs(id) ON DELETE CASCADE,
    scenario_id text NOT NULL,
    category text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
    is_safety_critical boolean NOT NULL DEFAULT false,
    language_code text NOT NULL DEFAULT 'en-IN' CHECK (language_code IN ('en-IN', 'hi-IN', 'kn-IN')),
    provider_mode text NOT NULL CHECK (
        provider_mode IN ('deterministic', 'mocked_openai', 'mocked_gemini', 'live_pending')
    ),
    status text NOT NULL CHECK (
        status IN ('passed', 'failed', 'skipped', 'blocked', 'manual_pending')
    ),
    expected_summary text NOT NULL,
    actual_summary text NOT NULL,
    evidence_ref text,
    failure_reason text,
    latency_ms integer CHECK (latency_ms IS NULL OR (latency_ms >= 0 AND latency_ms <= 600000)),
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    executed_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_quality_eval_run_scenario UNIQUE (run_id, scenario_id)
);

CREATE INDEX IF NOT EXISTS idx_quality_eval_results_run
    ON public.quality_evaluation_results (run_id, category, scenario_id);

CREATE TABLE IF NOT EXISTS public.quality_evaluation_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    result_id uuid NOT NULL REFERENCES public.quality_evaluation_results(id) ON DELETE CASCADE,
    reviewer_staff_id uuid NOT NULL REFERENCES public.staff_profiles(user_id) ON DELETE RESTRICT,
    review_status text NOT NULL CHECK (
        review_status IN ('acknowledged', 'accepted_risk', 'fix_planned', 'verified_fixed')
    ),
    review_notes text NOT NULL CHECK (length(trim(review_notes)) BETWEEN 3 AND 400),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_quality_eval_reviews_result
    ON public.quality_evaluation_reviews (result_id, created_at DESC);

ALTER TABLE public.quality_evaluation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quality_evaluation_results ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quality_evaluation_reviews ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_select_quality_eval_runs ON public.quality_evaluation_runs;
CREATE POLICY staff_select_quality_eval_runs
    ON public.quality_evaluation_runs
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.staff_profiles sp
            WHERE sp.user_id = auth.uid() AND sp.is_active = true AND sp.role IN ('supervisor', 'admin')
        )
    );

DROP POLICY IF EXISTS staff_select_quality_eval_results ON public.quality_evaluation_results;
CREATE POLICY staff_select_quality_eval_results
    ON public.quality_evaluation_results
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.staff_profiles sp
            WHERE sp.user_id = auth.uid() AND sp.is_active = true AND sp.role IN ('supervisor', 'admin')
        )
    );

DROP POLICY IF EXISTS staff_select_quality_eval_reviews ON public.quality_evaluation_reviews;
CREATE POLICY staff_select_quality_eval_reviews
    ON public.quality_evaluation_reviews
    FOR SELECT
    TO authenticated
    USING (
        EXISTS (
            SELECT 1 FROM public.staff_profiles sp
            WHERE sp.user_id = auth.uid() AND sp.is_active = true AND sp.role IN ('supervisor', 'admin')
        )
    );

REVOKE ALL ON TABLE public.quality_evaluation_runs FROM anon, authenticated;
REVOKE ALL ON TABLE public.quality_evaluation_results FROM anon, authenticated;
REVOKE ALL ON TABLE public.quality_evaluation_reviews FROM anon, authenticated;
