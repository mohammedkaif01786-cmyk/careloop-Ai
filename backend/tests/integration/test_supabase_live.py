"""Live Supabase PostgreSQL integration tests (skipped unless DATABASE_URL is configured)."""

import uuid
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.main import app


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL is not configured in .env; skipping live Supabase integration test.")
    return settings.database_url


def test_live_postgres_tls_connectivity_and_health_endpoint() -> None:
    """Verify genuine TLS connection to Supabase PostgreSQL and /api/v1/health db_ok=True."""
    db_url = _require_live_db()
    kwargs = build_conn_kwargs(db_url)
    kwargs.pop("row_factory", None)
    with psycopg.connect(db_url, **kwargs) as conn:
        assert bool(conn.pgconn.ssl_in_use) is True, "Expected active TLS connection to Supabase Session Pooler"
        with conn.cursor() as cur:
            cur.execute("SELECT 1, current_database()")
            row = cur.fetchone()
            assert row is not None and row[0] == 1

    client = TestClient(app)
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db_ok"] is True
    assert body["db_detail"] == "connected"


def test_live_migrations_tables_and_constraints_present() -> None:
    """Verify all 13 tables, duplicate locks, and RLS are active on live Supabase."""
    db_url = _require_live_db()
    kwargs = build_conn_kwargs(db_url)
    kwargs.pop("row_factory", None)
    expected_tables = {
        "clinics",
        "providers",
        "provider_schedules",
        "patients",
        "staff_profiles",
        "conversation_sessions",
        "appointments",
        "recovery_ledger_events",
        "verified_actions",
        "idempotency_keys",
        "clinical_escalations",
        "handoff_tickets",
        "audit_events",
    }
    with psycopg.connect(db_url, **kwargs) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT tablename, rowsecurity
                FROM pg_tables
                WHERE schemaname = 'public'
                """
            )
            rows = {r[0]: r[1] for r in cur.fetchall()}
            for tbl in expected_tables:
                assert tbl in rows, f"Missing table: {tbl}"
                assert rows[tbl] is True, f"RLS not enabled on {tbl}"

            cur.execute(
                """
                SELECT indexname FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = 'appointments'
                """
            )
            indexes = {r[0] for r in cur.fetchall()}
            assert "uq_active_schedule_slot" in indexes
            assert "uq_active_provider_slot" in indexes

            cur.execute(
                """
                SELECT conname FROM pg_constraint
                WHERE conname = 'excl_patient_overlapping_appointment'
                """
            )
            assert cur.fetchone() is not None


def test_live_duplicate_booking_constraints_enforced_in_postgres() -> None:
    """Exercise duplicate slot & patient overlap exclusion constraints inside a rolled-back transaction."""
    db_url = _require_live_db()
    kwargs = build_conn_kwargs(db_url)
    kwargs.pop("row_factory", None)
    with psycopg.connect(db_url, **kwargs) as conn:
        with conn.cursor() as cur:
            # Find an already-seeded confirmed appointment and a second patient
            cur.execute(
                """
                SELECT a.patient_id, a.provider_id, a.clinic_id, a.schedule_slot_id,
                       a.specialty, a.slot_start, a.slot_end
                FROM appointments a
                WHERE a.status = 'confirmed'
                LIMIT 1
                """
            )
            appt = cur.fetchone()
            assert appt is not None, "Run seed_synthetic.py before running live integration tests."
            existing_patient_id, provider_id, clinic_id, slot_id, specialty, slot_start, slot_end = appt

            cur.execute("SELECT id FROM patients WHERE id <> %s LIMIT 1", (existing_patient_id,))
            other_patient_row = cur.fetchone()
            assert other_patient_row is not None
            other_patient_id = other_patient_row[0]

            # 1. Same schedule_slot_id / provider slot must raise IntegrityError
            cur.execute("SAVEPOINT sp_dup_slot")
            with pytest.raises(psycopg.errors.UniqueViolation):
                cur.execute(
                    """
                    INSERT INTO appointments (
                        operation_id, patient_id, provider_id, clinic_id,
                        schedule_slot_id, specialty, slot_start, slot_end, reason, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'dup test', 'confirmed')
                    """,
                    (
                        str(uuid.uuid4()),
                        other_patient_id,
                        provider_id,
                        clinic_id,
                        slot_id,
                        specialty,
                        slot_start,
                        slot_end,
                    ),
                )
            cur.execute("ROLLBACK TO SAVEPOINT sp_dup_slot")

            # 2. Overlapping appointment for the same patient with another provider must raise ExclusionViolation
            cur.execute(
                """
                SELECT ps.id, ps.provider_id, p.clinic_id, p.specialty, ps.slot_start, ps.slot_end
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                WHERE ps.provider_id <> %s
                  AND ps.slot_start = %s
                LIMIT 1
                """,
                (provider_id, slot_start),
            )
            other_slot = cur.fetchone()
            assert other_slot is not None
            other_slot_id, other_provider_id, other_clinic_id, other_spec, o_start, o_end = other_slot

            cur.execute("SAVEPOINT sp_overlap_patient")
            with pytest.raises(psycopg.errors.ExclusionViolation):
                cur.execute(
                    """
                    INSERT INTO appointments (
                        operation_id, patient_id, provider_id, clinic_id,
                        schedule_slot_id, specialty, slot_start, slot_end, reason, status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'overlap test', 'confirmed')
                    """,
                    (
                        str(uuid.uuid4()),
                        existing_patient_id,
                        other_provider_id,
                        other_clinic_id,
                        other_slot_id,
                        other_spec,
                        o_start,
                        o_end,
                    ),
                )
            cur.execute("ROLLBACK TO SAVEPOINT sp_overlap_patient")
        conn.rollback()
