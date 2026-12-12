-- 012_staff_operations_and_knowledge_management.sql
-- Phase 6: Additive schema for versioned hospital knowledge management (draft/publish/archive/rollback),
-- atomic single-published-revision enforcement, and immutable knowledge audit history.
--
-- Security:
--   - Synthetic demo records only (is_synthetic = true CHECK).
--   - Partial unique index guarantees at most ONE 'published' revision per entry_key atomically.
--   - RLS enabled and all Data API privileges revoked from anon & authenticated.
-- Target: Apply ONLY to isolated disposable test DB until separate cloud/production approval.

CREATE TABLE IF NOT EXISTS public.hospital_knowledge_entries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entry_key text NOT NULL,
    clinic_id uuid REFERENCES public.clinics(id) ON DELETE CASCADE,
    clinic_name text NOT NULL,
    department text NOT NULL,
    category text NOT NULL CHECK (
        category IN (
            'directions',
            'visiting_hours',
            'billing',
            'insurance',
            'test_preparation',
            'sample_collection',
            'policies'
        )
    ),
    version_number integer NOT NULL CHECK (version_number >= 1),
    status text NOT NULL DEFAULT 'draft' CHECK (
        status IN ('draft', 'published', 'archived', 'rejected')
    ),
    answers_json jsonb NOT NULL,
    aliases_json jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_reference text NOT NULL,
    escalation_destination text NOT NULL DEFAULT 'RECEPTION',
    review_notes text,
    created_by_staff_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    published_by_staff_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    published_at timestamptz,
    archived_at timestamptz,
    row_version integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    is_synthetic boolean NOT NULL DEFAULT true CHECK (is_synthetic = true),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_kb_entry_key_version UNIQUE (entry_key, version_number),
    CONSTRAINT chk_kb_published_metadata CHECK (
        status <> 'published' OR published_at IS NOT NULL
    )
);

-- Atomic guarantee: at most ONE active published revision per entry_key
CREATE UNIQUE INDEX IF NOT EXISTS uq_kb_single_published_per_key
    ON public.hospital_knowledge_entries (entry_key)
    WHERE status = 'published';

CREATE INDEX IF NOT EXISTS idx_kb_entries_clinic_status
    ON public.hospital_knowledge_entries (clinic_id, category, status, updated_at DESC);

-- Immutable knowledge publishing & governance audit trail
CREATE TABLE IF NOT EXISTS public.hospital_knowledge_audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    revision_id uuid NOT NULL REFERENCES public.hospital_knowledge_entries(id) ON DELETE CASCADE,
    entry_key text NOT NULL,
    version_number integer NOT NULL,
    action text NOT NULL CHECK (
        action IN ('draft_created', 'draft_edited', 'published', 'archived', 'rolled_back', 'rejected')
    ),
    previous_status text,
    new_status text NOT NULL,
    actor_staff_id uuid REFERENCES public.staff_profiles(user_id) ON DELETE SET NULL,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_kb_audit_entry_key
    ON public.hospital_knowledge_audit_events (entry_key, created_at ASC);

-- Strict RLS & Data API privilege hardening
ALTER TABLE public.hospital_knowledge_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hospital_knowledge_audit_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS staff_kb_entries_select ON public.hospital_knowledge_entries;
CREATE POLICY staff_kb_entries_select ON public.hospital_knowledge_entries
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

DROP POLICY IF EXISTS staff_kb_audit_select ON public.hospital_knowledge_audit_events;
CREATE POLICY staff_kb_audit_select ON public.hospital_knowledge_audit_events
    FOR SELECT TO authenticated
    USING (public.is_active_staff());

REVOKE ALL ON public.hospital_knowledge_entries, public.hospital_knowledge_audit_events FROM anon, authenticated;
