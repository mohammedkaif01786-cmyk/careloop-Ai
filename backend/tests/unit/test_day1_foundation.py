"""Day 1 local unit tests (no live DB required): config, schema audit, health endpoint, and seed integrity."""

from pathlib import Path
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import build_conn_kwargs
from app.main import app
from scripts.seed_synthetic import build_synthetic_dataset

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_health_endpoint_local_without_live_db(monkeypatch) -> None:
    """Health endpoint returns degraded/not_configured cleanly when DATABASE_URL is absent."""
    monkeypatch.setenv("DATABASE_URL", "")
    from app.core.config import get_settings

    get_settings.cache_clear()
    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in {"ok", "degraded"}
    assert "db_ok" in body
    assert "gemini_configured" in body
    get_settings.cache_clear()


def test_config_derives_jwks_and_enforces_tls_on_remote_db() -> None:
    """Verify JWKS URL auto-derivation and remote TLS enforcement for Supabase pooler."""
    settings = Settings(
        supabase_url="https://demoabc123.supabase.co",
        database_url="postgresql://postgres.demoabc123:secret@aws-0-ap-south-1.pooler.supabase.com:5432/postgres",
    )
    assert settings.effective_jwks_url == "https://demoabc123.supabase.co/auth/v1/.well-known/jwks.json"
    assert settings.is_db_configured is True

    kwargs = build_conn_kwargs(settings.database_url)
    assert kwargs.get("sslmode") == "require"
    assert "prepare_threshold" not in kwargs

    tx_kwargs = build_conn_kwargs(
        "postgresql://postgres.demoabc123:secret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    )
    assert tx_kwargs.get("prepare_threshold") is None


def test_supabase_migrations_enforce_mvp_security_and_reliability() -> None:
    """Verify all 3 SQL migrations enforce consent, session token ownership, slot FKs, unknown status, and 112 guidance."""
    mig_dir = REPO_ROOT / "supabase" / "migrations"
    sql_001 = (mig_dir / "001_extensions_and_core_schema.sql").read_text(encoding="utf-8")
    sql_002 = (mig_dir / "002_duplicate_prevention_constraints.sql").read_text(encoding="utf-8")
    sql_003 = (mig_dir / "003_rls_policies.sql").read_text(encoding="utf-8")

    for required_fragment in [
        "consent_given boolean NOT NULL DEFAULT false",
        "session_token_hash text NOT NULL",
        "schedule_slot_id uuid NOT NULL REFERENCES provider_schedules(id)",
        "operation_id uuid NOT NULL UNIQUE",
        "'intent_persisted'",
        "'unknown'",
        "'committed_unverified'",
        "post_commit_verified_at timestamptz",
        "locked_by_worker text",
        "emergency_guidance_code text NOT NULL DEFAULT '112'",
        "sla_breached boolean NOT NULL DEFAULT false",
        "overdue_escalation_level integer NOT NULL DEFAULT 0",
        "chk_handoff_owner_when_active",
        "chk_handoff_resolution_notes",
    ]:
        assert required_fragment in sql_001, f"Missing in 001: {required_fragment}"

    assert "raw_transcript" not in sql_001
    assert "transcript_excerpt" not in sql_001
    assert "uq_active_schedule_slot" in sql_002
    assert "uq_active_provider_slot" in sql_002
    assert "excl_patient_overlapping_appointment" in sql_002
    assert "ENABLE ROW LEVEL SECURITY" in sql_003
    assert "public.is_active_staff()" in sql_003


def test_synthetic_dataset_is_deterministic_consented_and_safe() -> None:
    """Synthetic seed produces deterministic, consented, synthetic-only records with slot FKs."""
    ds1 = build_synthetic_dataset()
    ds2 = build_synthetic_dataset()

    assert len(ds1.clinics) == 2
    assert len(ds1.providers) == 5
    assert len(ds1.patients) == 25
    assert len(ds1.appointments) == 5
    assert len(ds1.staff_profiles) == 3
    assert ds1.patients == ds2.patients
    assert all(p["is_synthetic"] is True for p in ds1.patients)
    assert all(p["consent_given"] is True for p in ds1.patients)
    assert all(p["mrn"].startswith("SYN-") for p in ds1.patients)
    assert all(p["phone_e164"].startswith("+1555010") for p in ds1.patients)
    assert all(bool(a["schedule_slot_id"]) and bool(a["operation_id"]) for a in ds1.appointments)
