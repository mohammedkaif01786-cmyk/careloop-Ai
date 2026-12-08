"""Secure staff account provisioning CLI for CareLoop AI (Supabase Auth + PostgreSQL staff_profiles).

Never stores or prints default passwords, access tokens, or service-role keys.
Requires SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, and interactive getpass (or CARELOOP_STAFF_PASSWORD).
"""

from __future__ import annotations

import argparse
import getpass
import os
import pathlib
import sys
from typing import Optional
from uuid import UUID

import httpx
import psycopg

BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import get_settings
from app.core.database import build_conn_kwargs


def provision_staff_account(
    *,
    email: str,
    full_name: str,
    role: str,
    password: str,
    clinic_id: Optional[str] = None,
) -> UUID:
    settings = get_settings()
    service_key = settings.supabase_service_role_key.strip()
    base_url = settings.supabase_url.strip().rstrip("/")
    if not base_url or not service_key or not settings.is_db_configured:
        raise RuntimeError(
            "SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, and DATABASE_URL must be configured in backend/.env "
            "(or create users manually in Supabase Dashboard -> Authentication -> Users and insert into staff_profiles)."
        )

    admin_headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
    }
    resp = httpx.post(
        f"{base_url}/auth/v1/admin/users",
        headers=admin_headers,
        json={
            "email": email.strip().lower(),
            "password": password,
            "email_confirm": True,
        },
        timeout=10.0,
    )
    if resp.status_code >= 400:
        # Look up existing user by email if already created in Supabase Auth
        list_resp = httpx.get(
            f"{base_url}/auth/v1/admin/users",
            headers=admin_headers,
            params={"per_page": 100},
            timeout=10.0,
        )
        list_resp.raise_for_status()
        users = list_resp.json().get("users") or []
        matched = next((u for u in users if (u.get("email") or "").lower() == email.strip().lower()), None)
        if not matched:
            raise RuntimeError(f"Supabase Admin API error ({resp.status_code}); check server-side service role configuration.")
        user_id = UUID(str(matched["id"]))
    else:
        user_id = UUID(str(resp.json()["id"]))

    kw = build_conn_kwargs(settings.database_url)
    kw.pop("row_factory", None)
    with psycopg.connect(settings.database_url, **kw) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO staff_profiles (user_id, email, full_name, role, is_active, clinic_id)
                VALUES (%s, %s, %s, %s, true, %s)
                ON CONFLICT (user_id) DO UPDATE SET
                    email = EXCLUDED.email,
                    full_name = EXCLUDED.full_name,
                    role = EXCLUDED.role,
                    is_active = true,
                    deactivated_at = NULL,
                    clinic_id = EXCLUDED.clinic_id,
                    updated_at = now()
                """,
                (str(user_id), email.strip().lower(), full_name.strip(), role, clinic_id),
            )
        conn.commit()
    return user_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision synthetic CareLoop staff user in Supabase Auth + staff_profiles")
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", required=True)
    parser.add_argument("--role", required=True, choices=["receptionist", "supervisor", "admin"])
    parser.add_argument("--clinic-id", default=None)
    args = parser.parse_args()

    password = os.environ.get("CARELOOP_STAFF_PASSWORD") or getpass.getpass("Enter strong password for staff user: ")
    if len(password) < 8:
        raise SystemExit("Password must be at least 8 characters.")

    uid = provision_staff_account(
        email=args.email,
        full_name=args.full_name,
        role=args.role,
        password=password,
        clinic_id=args.clinic_id,
    )
    print(f"Provisioned active {args.role} account user_id={uid} clinic_id={args.clinic_id or 'all_clinics'}")


if __name__ == "__main__":
    main()
