"""PostgreSQL connection management using psycopg3 + psycopg_pool with TLS enforcement."""

from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings

_pool: Optional[ConnectionPool] = None


def build_conn_kwargs(database_url: str, default_sslmode: str = "require") -> Dict[str, Any]:
    """Build psycopg connection kwargs using psycopg's native conninfo parser."""
    kwargs: Dict[str, Any] = {"row_factory": dict_row}
    parsed = conninfo_to_dict(database_url)
    hostname = str(parsed.get("host") or "").lower()
    is_local = hostname in {"localhost", "127.0.0.1", "::1"}
    if not parsed.get("sslmode") and not is_local:
        kwargs["sslmode"] = default_sslmode
    if str(parsed.get("port") or "") == "6543":
        kwargs["prepare_threshold"] = None
    return kwargs


def init_db_pool() -> Optional[ConnectionPool]:
    """Initialize global psycopg connection pool when DATABASE_URL is configured."""
    global _pool
    settings = get_settings()
    if not settings.is_db_configured:
        return None
    if _pool is None:
        conn_kwargs = build_conn_kwargs(settings.database_url, settings.db_sslmode)
        conn_kwargs.setdefault("connect_timeout", 10)
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=0,
            max_size=10,
            timeout=15.0,
            kwargs=conn_kwargs,
            open=True,
        )
    return _pool


def close_db_pool() -> None:
    """Close global psycopg connection pool on shutdown."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_db_connection() -> Iterator[psycopg.Connection]:
    """Yield a psycopg connection from the pool, raising RuntimeError if unconfigured."""
    pool = init_db_pool()
    if pool is None:
        raise RuntimeError("DATABASE_URL is not configured.")
    with pool.connection() as conn:
        yield conn


def check_db_health() -> tuple[bool, str]:
    """Ping PostgreSQL with SELECT 1 and return (ok, detail)."""
    settings = get_settings()
    if not settings.is_db_configured:
        return False, "not_configured"
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                row = cur.fetchone()
                return bool(row and row.get("ok") == 1), "connected"
    except Exception as exc:
        return False, f"error: {type(exc).__name__}"
