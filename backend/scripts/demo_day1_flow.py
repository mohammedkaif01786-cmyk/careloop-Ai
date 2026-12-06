"""Phase 7 interactive HTTP client demonstration against FastAPI + live Supabase PostgreSQL.

Redacts all session tokens and confirmation tokens in printed output and cleans up
only the temporary demo records created during the demonstration run.
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import psycopg
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import build_conn_kwargs, close_db_pool
from app.main import app


def _redact(token: str) -> str:
    return f"{token[:6]}...REDACTED({len(token)})"


def main() -> int:
    settings = get_settings()
    if not settings.is_db_configured:
        raise RuntimeError("DATABASE_URL must be configured to run the live demonstration.")

    suffix = secrets.token_hex(4)
    alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
    digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"

    sid = None
    pat_id = None

    try:
      with TestClient(app) as client:
        # 1. Create secure patient session
        s_resp = client.post("/api/v1/sessions", json={"channel": "voice"})
        s_data = s_resp.json()
        sid = s_data["session_id"]
        token = s_data["session_token"]
        headers = {"X-Session-Token": token}
        print("1. Session created:", {"session_id": sid, "session_token": _redact(token), "fsm_state": s_data["fsm_state"]})

        # 2. Record explicit consent
        c_resp = client.post(
            f"/api/v1/sessions/{sid}/consent",
            json={"action": "grant", "consent_version": "synthetic-v1"},
            headers=headers,
        )
        print("2. Consent recorded:", c_resp.json())

        # 3. Register synthetic patient (propose + confirm)
        rp = client.post(
            "/api/v1/patients/register/propose",
            json={
                "session_id": sid,
                "full_name": f"Demo Patient {alpha}",
                "dob": "1994-09-18",
                "phone": f"+1555019{digits}",
                "email": f"demo.{suffix}@synthetic.careloop.local",
                "preferred_channel": "voice",
            },
            headers=headers,
        ).json()
        rc = client.post(
            "/api/v1/patients/register/confirm",
            json={"session_id": sid, "confirmation_token": rp["confirmation_token"], "decision": "confirm"},
            headers={**headers, "Idempotency-Key": f"demo-reg-{uuid4()}"},
        ).json()
        pat_id = rc["patient_id"]
        print("3. Synthetic patient registered:", {"patient_id": pat_id, "mrn": rc["mrn"], "consent_given": rc["consent_given"]})

        # 4. Retrieve available slots
        avail = client.get("/api/v1/availability", params={"specialty": "Primary Care", "limit": 10}).json()
        print("4. Available slots retrieved:", {"total_available": avail["total_available"], "timezone": avail["timezone_display"]})

        # 5. Select an appointment slot
        chosen = avail["slots"][-1]
        print("5. Selected slot:", {"schedule_slot_id": chosen["schedule_slot_id"], "provider": chosen["provider_name"], "time_ist": chosen["display_label_ist"]})

        # 6. Request booking confirmation
        bp = client.post(
            "/api/v1/bookings/propose",
            json={
                "session_id": sid,
                "schedule_slot_id": chosen["schedule_slot_id"],
                "reason": "Interactive Day 1 verification checkup",
            },
            headers=headers,
        ).json()
        op_id = bp["operation_id"]
        b_conf_tok = bp["confirmation_token"]
        print("6. Booking proposed:", {"operation_id": op_id, "status": bp["status"], "confirmation_token": _redact(b_conf_tok)})

        # 7-10. Confirm booking, commit to Supabase PostgreSQL, independently verify, return appointment reference
        idem = f"demo-book-{uuid4()}"
        bc = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": b_conf_tok, "decision": "confirm"},
            headers={**headers, "Idempotency-Key": idem},
        ).json()
        print("7-10. Booking confirmed & verified post-commit:", json.dumps(bc, indent=2))

        # 9b. Independent status query by operation_id
        op_check = client.get(
            f"/api/v1/bookings/operations/{op_id}",
            params={"session_id": sid},
            headers=headers,
        ).json()
        print("9b. Operation status check:", {"operation_id": op_check["operation_id"], "status": op_check["status"], "appointment_id": op_check["appointment_id"]})

        # 11. Repeat exact confirmation request
        bc_retry = client.post(
            "/api/v1/bookings/confirm",
            json={"session_id": sid, "confirmation_token": b_conf_tok, "decision": "confirm"},
            headers={**headers, "Idempotency-Key": idem},
        ).json()
        print("11. Retry confirmation response:", {"appointment_id": bc_retry["appointment_id"], "status": bc_retry["status"]})

        # 12. Verify only one appointment exists in Supabase PostgreSQL for operation_id
        kw = build_conn_kwargs(settings.database_url, settings.db_sslmode)
        kw.pop("row_factory", None)
        with psycopg.connect(settings.database_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_id,))
                appt_count = cur.fetchone()[0]
                print("12. PostgreSQL appointment count for operation_id:", appt_count)
                assert appt_count == 1
    finally:
        if sid or pat_id:
            kw = build_conn_kwargs(settings.database_url, settings.db_sslmode)
            kw.pop("row_factory", None)
            with psycopg.connect(settings.database_url, **kw) as conn:
                with conn.cursor() as cur:
                    if sid:
                        cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sid,))
                        cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sid}:%",))
                        cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sid, sid))
                        cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sid,))
                    if pat_id:
                        cur.execute("DELETE FROM patients WHERE id = %s", (pat_id,))
                conn.commit()
        close_db_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
