"""Apply an additive SQL migration file cleanly against DATABASE_URL."""

from __future__ import annotations

import pathlib
import sys

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import psycopg

from app.core.config import get_settings
from app.core.database import build_conn_kwargs


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python scripts/apply_migration.py <path-to-sql>")
    sql_path = pathlib.Path(sys.argv[1]).resolve()
    sql = sql_path.read_text(encoding="utf-8")

    settings = get_settings()
    if not settings.is_db_configured:
        raise SystemExit("DATABASE_URL is not configured.")

    kw = build_conn_kwargs(settings.database_url)
    kw.pop("row_factory", None)
    with psycopg.connect(settings.database_url, **kw) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'verified_actions'
                ORDER BY ordinal_position
                """
            )
            va_cols = [r[0] for r in cur.fetchall()]
            cur.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'handoff_tickets'
                ORDER BY ordinal_position
                """
            )
            ht_cols = [r[0] for r in cur.fetchall()]
        conn.commit()

    print("verified_actions columns:", va_cols)
    print("handoff_tickets has operation_id:", "operation_id" in ht_cols)


if __name__ == "__main__":
    main()
