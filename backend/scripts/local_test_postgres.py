"""Reusable isolated local PostgreSQL 17.12 test-server manager & fail-closed target guard.

Guarantees:
- Uses ONLY the isolated server extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server\\pgsql
- Uses ONLY the separate disposable data directory %LOCALAPPDATA%\\CareLoop\\postgresql-test-data
- Listens strictly on loopback 127.0.0.1:55432 (no external network listener)
- Database name is strictly careloop_frontdesk_v2_test with per-run ephemeral scram-sha-256 credentials
- Never prints passwords or connection strings, never modifies root .env, and never touches Supabase.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus, urlparse

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"

LOCAL_APPDATA = Path(os.environ.get("LOCALAPPDATA", ""))
PG_ROOT = LOCAL_APPDATA / "CareLoop" / "postgresql-test-server" / "pgsql"
PG_BIN = PG_ROOT / "bin"
DATA_DIR = LOCAL_APPDATA / "CareLoop" / "postgresql-test-data"
LOG_FILE = LOCAL_APPDATA / "CareLoop" / "postgresql-test-server.log"

TEST_HOST = "127.0.0.1"
TEST_PORT = 55432
TEST_USER = "careloop_test_admin"
TEST_DB = "careloop_frontdesk_v2_test"


def _build_dsn(password: str, dbname: str = TEST_DB) -> str:
    return f"postgresql://{TEST_USER}:{quote_plus(password)}@{TEST_HOST}:{TEST_PORT}/{dbname}?sslmode=disable"


def assert_disposable_local_test_db(
    dsn: str,
    conn: Optional[psycopg.Connection] = None,
) -> None:
    """Fail-closed guard: abort immediately unless connected strictly to the disposable local test DB."""
    low = (dsn or "").lower()
    if "supabase" in low or "yoiuazoqofwsgnfieefr" in low or "pooler" in low:
        raise RuntimeError("REFUSED: Cloud/Supabase target detected by disposable test guard.")

    parsed = urlparse(dsn)
    host = (parsed.hostname or "").lower()
    port = parsed.port
    dbname = (parsed.path or "").lstrip("/")

    if host not in {"127.0.0.1", "localhost"}:
        raise RuntimeError(f"REFUSED: Non-loopback host {host!r} rejected by disposable test guard.")
    if port != TEST_PORT:
        raise RuntimeError(f"REFUSED: Unexpected port {port!r}; expected {TEST_PORT}.")
    if dbname != TEST_DB:
        raise RuntimeError(f"REFUSED: Unexpected database {dbname!r}; expected {TEST_DB!r}.")

    if conn is not None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT current_database() AS db, inet_server_port() AS port, current_setting('data_directory') AS data_dir"
            )
            row = cur.fetchone()
            assert row is not None
            if isinstance(row, dict):
                live_db, live_port, live_data_dir = row["db"], int(row["port"]), Path(row["data_dir"]).resolve()
            else:
                live_db, live_port, live_data_dir = row[0], int(row[1]), Path(row[2]).resolve()
            if live_db != TEST_DB or live_port != TEST_PORT:
                raise RuntimeError(f"REFUSED: Live DB mismatch ({live_db} on port {live_port}).")
            if live_data_dir != DATA_DIR.resolve():
                raise RuntimeError(
                    f"REFUSED: Live data_directory {live_data_dir} does not match isolated test dir {DATA_DIR.resolve()}."
                )


def stop_disposable_cluster() -> None:
    """Stop any running isolated test PostgreSQL server cleanly with bounded timeout."""
    pg_ctl = PG_BIN / "pg_ctl.exe"
    if pg_ctl.exists() and (DATA_DIR / "postmaster.pid").exists():
        subprocess.run(
            [str(pg_ctl), "-D", str(DATA_DIR), "-m", "immediate", "stop"],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )


def wait_for_pg_isready(timeout_seconds: float = 15.0) -> None:
    """Verify server readiness via pg_isready with bounded timeout."""
    pg_isready = PG_BIN / "pg_isready.exe"
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        res = subprocess.run(
            [str(pg_isready), "-h", TEST_HOST, "-p", str(TEST_PORT), "-U", TEST_USER],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        if res.returncode == 0:
            return
        time.sleep(0.25)
    raise RuntimeError(f"pg_isready did not report ready on {TEST_HOST}:{TEST_PORT} within {timeout_seconds}s.")


def start_fresh_disposable_cluster(password: Optional[str] = None) -> str:
    """Initialize a fresh isolated PostgreSQL 17.12 cluster on 127.0.0.1:55432 and return its DSN."""
    if not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists():
        raise RuntimeError(
            f"Isolated PostgreSQL 17 server not found under {PG_ROOT}. "
            "Extract the official PostgreSQL 17 Windows x64 binaries archive there first."
        )

    stop_disposable_cluster()
    if DATA_DIR.exists():
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    DATA_DIR.parent.mkdir(parents=True, exist_ok=True)
    if LOG_FILE.exists():
        LOG_FILE.unlink(missing_ok=True)

    ephemeral_pw = password or os.environ.get("CARELOOP_TEST_PG_PASSWORD") or secrets.token_urlsafe(18)

    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as pwf:
        pwf.write(ephemeral_pw)
        pw_path = Path(pwf.name)

    try:
        subprocess.run(
            [
                str(PG_BIN / "initdb.exe"),
                "-D",
                str(DATA_DIR),
                "-U",
                TEST_USER,
                "--pwfile",
                str(pw_path),
                "--auth-local=scram-sha-256",
                "--auth-host=scram-sha-256",
                "-E",
                "UTF8",
                "--no-locale",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        pw_path.unlink(missing_ok=True)

    # Enforce loopback-only listener in postgresql.conf
    pg_conf = DATA_DIR / "postgresql.conf"
    with pg_conf.open("a", encoding="utf-8") as fh:
        fh.write(
            "\n# CareLoop isolated disposable test configuration\n"
            "listen_addresses = '127.0.0.1'\n"
            f"port = {TEST_PORT}\n"
            "max_connections = 50\n"
            "log_min_messages = warning\n"
        )

    # Use DEVNULL on Windows so child postgres.exe cannot inherit stdout/stderr pipes and block pg_ctl
    subprocess.run(
        [
            str(PG_BIN / "pg_ctl.exe"),
            "-D",
            str(DATA_DIR),
            "-l",
            str(LOG_FILE),
            "start",
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    wait_for_pg_isready(timeout_seconds=15.0)

    admin_dsn = _build_dsn(ephemeral_pw, dbname="postgres")
    for _ in range(30):
        try:
            with psycopg.connect(admin_dsn) as conn:
                conn.autocommit = True
                with conn.cursor() as cur:
                    cur.execute(f'CREATE DATABASE "{TEST_DB}" OWNER "{TEST_USER}"')
                break
        except Exception:
            time.sleep(0.25)
    else:
        raise RuntimeError("Disposable PostgreSQL cluster did not become ready in time.")

    test_dsn = _build_dsn(ephemeral_pw, dbname=TEST_DB)
    assert_disposable_local_test_db(test_dsn)

    # Create minimal Supabase-compatible role & auth.uid() prerequisites inside the disposable DB only
    with psycopg.connect(test_dsn) as conn:
        assert_disposable_local_test_db(test_dsn, conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                        CREATE ROLE anon NOLOGIN;
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                        CREATE ROLE authenticated NOLOGIN;
                    END IF;
                END $$;
                CREATE SCHEMA IF NOT EXISTS auth;
                CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid
                LANGUAGE sql STABLE AS $$ SELECT NULL::uuid $$;
                """
            )
        conn.commit()

    return test_dsn


def apply_migrations_and_seed(
    test_dsn: str,
    *,
    include_009: bool = True,
    include_010: bool = True,
    include_011: bool = True,
    include_012: bool = True,
    include_013: bool = True,
    include_014: bool = True,
    include_015: bool = True,
    seed: bool = True,
) -> dict:
    """Apply migrations 001-008, seed synthetic data, then apply (and re-apply) 009-015."""
    assert_disposable_local_test_db(test_dsn)
    migrations = sorted(MIGRATIONS_DIR.glob("*.sql"))
    m_001_to_008 = [
        m
        for m in migrations
        if not (
            m.name.startswith("009_")
            or m.name.startswith("010_")
            or m.name.startswith("011_")
            or m.name.startswith("012_")
            or m.name.startswith("013_")
            or m.name.startswith("014_")
            or m.name.startswith("015_")
        )
    ]
    m_009 = MIGRATIONS_DIR / "009_appointment_modifications.sql"
    m_010 = MIGRATIONS_DIR / "010_lab_report_status.sql"
    m_011 = MIGRATIONS_DIR / "011_handoff_callback_management.sql"
    m_012 = MIGRATIONS_DIR / "012_staff_operations_and_knowledge_management.sql"
    m_013 = MIGRATIONS_DIR / "013_operational_analytics.sql"
    m_014 = MIGRATIONS_DIR / "014_quality_evaluation.sql"
    m_015 = MIGRATIONS_DIR / "015_email_notifications.sql"

    with psycopg.connect(test_dsn) as conn:
        assert_disposable_local_test_db(test_dsn, conn)
        for mf in m_001_to_008:
            with conn.cursor() as cur:
                cur.execute(mf.read_text(encoding="utf-8"))
            conn.commit()

    if seed:
        env = os.environ.copy()
        env["DATABASE_URL"] = test_dsn
        env["PSYCOPG_IMPL"] = "python"
        env["PATH"] = f"{PG_BIN};{env.get('PATH', '')}"
        subprocess.run(
            [str(BACKEND_DIR / ".venv" / "Scripts" / "python.exe"), str(BACKEND_DIR / "scripts" / "seed_synthetic.py")],
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )

    for enabled, mpath in (
        (include_009, m_009),
        (include_010, m_010),
        (include_011, m_011),
        (include_012, m_012),
        (include_013, m_013),
        (include_014, m_014),
        (include_015, m_015),
    ):
        if enabled and mpath.exists():
            with psycopg.connect(test_dsn) as conn:
                assert_disposable_local_test_db(test_dsn, conn)
                sql_text = mpath.read_text(encoding="utf-8")
                with conn.cursor() as cur:
                    cur.execute(sql_text)
                conn.commit()
                with conn.cursor() as cur:
                    cur.execute(sql_text)
                conn.commit()

    with psycopg.connect(test_dsn) as conn:
        assert_disposable_local_test_db(test_dsn, conn)
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM clinics")
            clinics = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM appointments")
            appts = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM appointments WHERE version = 1")
            appts_v1 = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM provider_schedules")
            schedules = cur.fetchone()[0]
            cur.execute(
                """
                SELECT relrowsecurity FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname = 'appointment_modification_events'
                """
            )
            rls_row = cur.fetchone()
            rls_enabled = bool(rls_row and rls_row[0])
            cur.execute(
                "SELECT has_table_privilege('anon', 'public.appointment_modification_events', 'SELECT'), "
                "has_table_privilege('authenticated', 'public.appointment_modification_events', 'INSERT')"
            )
            anon_sel, auth_ins = cur.fetchone()

    return {
        "database": TEST_DB,
        "port": TEST_PORT,
        "clinics": clinics,
        "schedules": schedules,
        "seeded_appointments": appts,
        "seeded_appointments_v1": appts_v1,
        "rls_enabled_on_mod_events": rls_enabled,
        "anon_select_denied": not anon_sel,
        "authenticated_insert_denied": not auth_ins,
    }


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Manage CareLoop isolated disposable PostgreSQL test server.")
    parser.add_argument("action", choices=["verify", "stop"], default="verify")
    args = parser.parse_args()
    if args.action == "stop":
        stop_disposable_cluster()
        print("DISPOSABLE_PG_STOPPED=OK")
    else:
        try:
            dsn = start_fresh_disposable_cluster()
            summary = apply_migrations_and_seed(dsn, include_009=True, seed=True)
            print("DISPOSABLE_PG_VERIFY=PASS", json.dumps(summary))
        finally:
            stop_disposable_cluster()
