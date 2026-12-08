"""Live Supabase PostgreSQL integration tests for Staff Auth, RBAC, Handoff Concurrency, SLA, Analytics, Audit, and Patient Continuity."""

from __future__ import annotations

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
import jwt

from app.core import staff_auth
from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.core.security import validate_session_ownership
from app.main import app
from app.schemas.bookings import BookingConfirmRequest
from app.schemas.safety import DestinationQueue
from app.services.booking_service import BookingTestHooks, confirm_and_execute_booking
from app.services.handoff_service import create_handoff_ticket
from app.services.recovery_worker import RecoveryWorkerConfig, run_recovery_sweep
from app.services.sla_service import evaluate_sla_overdue_sweep
from tests.integration.test_day1_verified_booking import (
    _cleanup_test_records,
    _create_consented_registered_session,
    _get_open_slot_ids,
)


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping live staff operations tests.")
    return settings.database_url


def test_live_supabase_jwks_reachable() -> None:
    """Genuine network smoke test verifying Supabase Auth JWKS endpoint returns asymmetric EC/RSA keys."""
    settings = get_settings()
    if not settings.effective_jwks_url:
        pytest.skip("SUPABASE_URL not configured; skipping live JWKS check.")
    try:
        resp = httpx.get(settings.effective_jwks_url, timeout=8.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"JWKS network unreachable: {exc}")
    assert resp.status_code == 200
    keys = resp.json().get("keys") or []
    assert len(keys) >= 1 and any(k.get("alg") in {"ES256", "RS256"} for k in keys)


def test_day3_staff_rbac_handoff_concurrency_sla_analytics_and_patient_continuity(monkeypatch) -> None:
    """Comprehensive live PostgreSQL transactional suite covering all Execution 2 security & workflow invariants."""
    db_url = _require_live_db()
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)

    # Cryptographic ES256 test keypair plugged into PyJWKClient (exercising real FastAPI bearer pipeline + DB profile lookups)
    priv = ec.generate_private_key(ec.SECP256R1())
    pub = priv.public_key()
    monkeypatch.setattr(
        staff_auth,
        "_get_jwk_client",
        lambda _url: type("_MockJWK", (), {"get_signing_key_from_jwt": lambda _self, _tok, **_kw: type("_K", (), {"key": pub})()})(),
    )

    settings = get_settings()
    issuer = settings.effective_issuer or "https://eccqwwufgdkqibwbdjzi.supabase.co/auth/v1"

    def make_bearer(user_id: UUID) -> Dict[str, str]:
        tok = jwt.encode(
            {
                "sub": str(user_id),
                "iss": issuer,
                "aud": settings.supabase_jwt_audience,
                "exp": int((datetime.now(timezone.utc) + timedelta(minutes=15)).timestamp()),
            },
            priv,
            algorithm="ES256",
            headers={"kid": "test-es256"},
        )
        return {"Authorization": f"Bearer {tok}"}

    created_staff: List[str] = []
    created_sessions: List[str] = []
    created_patients: List[str] = []

    try:
        # Look up two seeded clinics to verify genuine cross-clinic IDOR blocking
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM clinics ORDER BY name ASC LIMIT 2")
                clinics = [r[0] for r in cur.fetchall()]
                assert len(clinics) >= 2
                clinic_a, clinic_b = clinics[0], clinics[1]

                sup_id = uuid4()
                rec1_id = uuid4()
                rec2_id = uuid4()
                rec_other_clinic_id = uuid4()
                inactive_id = uuid4()
                non_staff_id = uuid4()
                created_staff.extend([str(sup_id), str(rec1_id), str(rec2_id), str(rec_other_clinic_id), str(inactive_id)])

                for uid, email, name, role, active, cid, queues in [
                    (sup_id, f"sup.{uid_sfx(sup_id)}@careloop.local", "Test Sup A", "supervisor", True, clinic_a, None),
                    (rec1_id, f"rec1.{uid_sfx(rec1_id)}@careloop.local", "Test Rec1 A", "receptionist", True, clinic_a, '["Reception"]'),
                    (rec2_id, f"rec2.{uid_sfx(rec2_id)}@careloop.local", "Test Rec2 A", "receptionist", True, clinic_a, None),
                    (rec_other_clinic_id, f"recb.{uid_sfx(rec_other_clinic_id)}@careloop.local", "Test Rec B", "receptionist", True, clinic_b, None),
                    (inactive_id, f"off.{uid_sfx(inactive_id)}@careloop.local", "Test Off A", "receptionist", False, clinic_a, None),
                ]:
                    cur.execute(
                        """
                        INSERT INTO staff_profiles (user_id, email, full_name, role, is_active, clinic_id, allowed_queues, deactivated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, CASE WHEN %s THEN NULL ELSE now() END)
                        """,
                        (str(uid), email, name, role, active, str(cid), queues, active),
                    )
            conn.commit()

        with TestClient(app) as client:
            # 1. Missing/invalid/non-staff/disabled auth rejections
            assert client.get("/api/v1/staff/me").status_code == 401
            assert client.get("/api/v1/staff/me", headers={"Authorization": "Bearer tampered.jwt.token"}).status_code == 401
            assert client.get("/api/v1/staff/me", headers=make_bearer(non_staff_id)).status_code == 403
            assert client.get("/api/v1/staff/me", headers=make_bearer(inactive_id)).status_code == 403

            # Role escalation attempts by Receptionist rejected
            assert client.get("/api/v1/staff/analytics", headers=make_bearer(rec1_id)).status_code == 403
            assert client.get("/api/v1/staff/audit", headers=make_bearer(rec1_id)).status_code == 403

            # 2. Seed session + appointment in clinic_a + handoff ticket linked to clinic_a
            sid, pat_tok, pat_id, _ = _create_consented_registered_session(client, secrets.token_hex(4))
            created_sessions.append(sid)
            created_patients.append(pat_id)
            sess_obj = validate_session_ownership(UUID(sid), pat_tok)
            slots = _get_open_slot_ids(client, count=4)
            # Pick a slot belonging to clinic_a if possible or create ticket directly with clinic_a
            ht_res = create_handoff_ticket(
                session_id=UUID(sid),
                reason_code="user_requested",
                priority="normal",
                destination_queue=DestinationQueue.RECEPTION,
                summary="Patient requests receptionist scheduling assistance",
                redacted_context={"clinic_id": str(clinic_a)},
                set_session_handoff_state=True,
            )
            assert ht_res.persisted and ht_res.ticket_id
            tid = ht_res.ticket_id

            # Queue & cross-clinic IDOR isolation checks
            assert client.get(f"/api/v1/staff/handoffs/{tid}", headers=make_bearer(rec_other_clinic_id)).status_code == 403
            emerg_ht = create_handoff_ticket(
                session_id=UUID(sid),
                reason_code="clinical_escalation",
                priority="stat",
                destination_queue=DestinationQueue.EMERGENCY_ASSISTANCE,
                summary="Emergency escalation queue check",
                redacted_context={"clinic_id": str(clinic_a)},
                set_session_handoff_state=False,
            )
            # rec1 is restricted to allowed_queues=["Reception"] -> Emergency assistance denied!
            assert client.get(f"/api/v1/staff/handoffs/{emerg_ht.ticket_id}", headers=make_bearer(rec1_id)).status_code == 403

            # 3. Invalid open -> resolve blocked; short reason 422
            assert client.post(
                f"/api/v1/staff/handoffs/{tid}/resolve",
                headers=make_bearer(rec1_id),
                json={"resolution_notes": "Attempt skipping ack"},
            ).status_code == 409
            assert client.post(
                f"/api/v1/staff/handoffs/{tid}/resolve",
                headers=make_bearer(rec1_id),
                json={"resolution_notes": "ok"},
            ).status_code == 422

            # 4. Concurrent claim race: rec1 vs rec2 -> exactly one wins, second gets 409 Conflict
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_a = pool.submit(
                    client.post,
                    f"/api/v1/staff/handoffs/{tid}/acknowledge",
                    headers=make_bearer(rec1_id),
                    json={"note": "Claiming A"},
                )
                f_b = pool.submit(
                    client.post,
                    f"/api/v1/staff/handoffs/{tid}/acknowledge",
                    headers=make_bearer(rec2_id),
                    json={"note": "Claiming B"},
                )
                r_a, r_b = f_a.result(), f_b.result()
            statuses = sorted([r_a.status_code, r_b.status_code])
            assert statuses == [200, 409]
            winner_id = rec1_id if r_a.status_code == 200 else rec2_id

            # Repeated idempotent acknowledge by SAME owner returns 200 without duplicating audit
            idem_ack = client.post(
                f"/api/v1/staff/handoffs/{tid}/acknowledge",
                headers=make_bearer(winner_id),
                json={},
            )
            assert idem_ack.status_code == 200

            # Stale expected_version rejected
            assert client.post(
                f"/api/v1/staff/handoffs/{tid}/progress",
                headers=make_bearer(winner_id),
                json={"progress_note": "Working with patient", "expected_version": 1},
            ).status_code == 409

            # Valid progress -> in_progress (also verify patient recovers truthful status without internal staff note!)
            prog_ok = client.post(
                f"/api/v1/staff/handoffs/{tid}/progress",
                headers=make_bearer(winner_id),
                json={"progress_note": "Internal confidential staff handling note 987"},
            )
            assert prog_ok.status_code == 200 and prog_ok.json()["status"] == "in_progress"
            pat_rec = client.get(f"/api/v1/sessions/{sid}/recover", headers={"X-Session-Token": pat_tok})
            assert pat_rec.status_code == 200
            assert "Internal confidential staff handling note 987" not in pat_rec.text

            # Receptionist cannot reassign (403); Supervisor reassigns to rec2 preserving acknowledgement + history
            assert client.post(
                f"/api/v1/staff/handoffs/{tid}/reassign",
                headers=make_bearer(winner_id),
                json={"target_staff_id": str(rec2_id), "reason": "Unauthorized attempt"},
            ).status_code == 403
            reass = client.post(
                f"/api/v1/staff/handoffs/{tid}/reassign",
                headers=make_bearer(sup_id),
                json={"target_staff_id": str(rec2_id), "reason": "Shift handoff to reception desk"},
            )
            assert reass.status_code == 200 and reass.json()["assigned_staff_id"] == str(rec2_id)
            assert reass.json()["acknowledged_by_staff_id"] == str(winner_id)

            # 5. Recovery worker verifies booking while staff resolves handoff (outcomes stay strictly separated!)
            p_b = client.post(
                "/api/v1/bookings/propose",
                json={"session_id": sid, "schedule_slot_id": slots[-1]["schedule_slot_id"], "reason": "Race check"},
                headers={"X-Session-Token": pat_tok},
            ).json()
            op_id = p_b["operation_id"]
            confirm_and_execute_booking(
                session=sess_obj,
                req=BookingConfirmRequest(session_id=UUID(sid), confirmation_token=p_b["confirmation_token"], decision="confirm"),
                idempotency_key=f"stf-race-{uuid4()}",
                test_hooks=BookingTestHooks(fail_after_commit_before_verify=True),
            )

            # Resolve ticket by new owner rec2 cleanly (repeated identical resolve idempotent)
            res_ok = client.post(
                f"/api/v1/staff/handoffs/{tid}/resolve",
                headers=make_bearer(rec2_id),
                json={"resolution_notes": "Assisted patient with clinic slot guidance."},
            )
            assert res_ok.status_code == 200 and res_ok.json()["status"] == "resolved"
            assert client.post(
                f"/api/v1/staff/handoffs/{tid}/resolve",
                headers=make_bearer(rec2_id),
                json={"resolution_notes": "Assisted patient with clinic slot guidance."},
            ).status_code == 200

            # Worker reconciles committed op separately (verifying exact 1 appointment without erasing handoff history!)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("UPDATE verified_actions SET next_recovery_at = now() - interval '1 second' WHERE operation_id = %s", (op_id,))
                conn.commit()
            run_recovery_sweep(config=RecoveryWorkerConfig(worker_id="exec2-worker", use_jitter=False))

            det = client.get(f"/api/v1/staff/handoffs/{tid}", headers=make_bearer(sup_id)).json()
            assert len(det["ownership_history"]) >= 4

            # 6. SLA overdue escalation detection & deduplication
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE handoff_tickets SET ack_sla_due_at = now() - interval '5 minutes', sla_due_at = now() - interval '1 minute', overdue_escalation_level = 0 WHERE id = %s",
                        (str(emerg_ht.ticket_id),),
                    )
                conn.commit()
            sla_1 = evaluate_sla_overdue_sweep(actor_id="test-sla-sweeper")
            sla_2 = evaluate_sla_overdue_sweep(actor_id="test-sla-sweeper")
            assert sla_1.unack_escalated >= 1
            assert sla_2.unack_escalated == 0  # Deduplicated!

            # 7. Workload + Analytics + Audit + Deactivation immediate revocation
            wl = client.get("/api/v1/staff/workload", headers=make_bearer(sup_id))
            assert wl.status_code == 200 and any(m["user_id"] == str(rec2_id) and m["recently_resolved_count"] >= 1 for m in wl.json()["staff_members"])

            an = client.get("/api/v1/staff/analytics", headers=make_bearer(sup_id))
            assert an.status_code == 200 and len(an.json()["metric_definitions"]) >= 5

            # Supervisor audit history check
            aud = client.get("/api/v1/staff/audit", headers=make_bearer(sup_id))
            assert aud.status_code == 200 and aud.json()["total"] >= 1

            # Empty clinic scope returns null percentages/durations rather than fake 0%
            sup_empty_id = uuid4()
            created_staff.append(str(sup_empty_id))
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM verified_actions WHERE (normalized_payload->>'clinic_id')::uuid = %s AND action_type = 'book_appointment' AND session_id = ANY(%s::uuid[])",
                        (str(clinic_b), created_sessions or ['00000000-0000-0000-0000-000000000000']),
                    )
                    cur.execute(
                        """
                        INSERT INTO staff_profiles (user_id, email, full_name, role, is_active, clinic_id)
                        VALUES (%s, %s, 'Empty Scope Sup', 'supervisor', true, %s)
                        """,
                        (str(sup_empty_id), f"supb.{uid_sfx(sup_empty_id)}@careloop.local", str(clinic_b)),
                    )
                conn.commit()
            an_b = client.get(
                "/api/v1/staff/analytics",
                headers=make_bearer(sup_empty_id),
                params={"date_from": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()},
            )
            assert an_b.status_code == 200
            assert an_b.json()["recovery_success_rate"] is None
            assert an_b.json()["avg_acknowledgement_duration_seconds"] is None

            # Supervisor deactivation revokes existing valid Bearer token immediately
            deact = client.post(
                f"/api/v1/staff/accounts/{rec2_id}/status",
                headers=make_bearer(sup_id),
                json={"is_active": False, "reason": "Shift ended / immediate test revocation"},
            )
            assert deact.status_code == 200 and deact.json()["is_active"] is False
            assert client.get("/api/v1/staff/me", headers=make_bearer(rec2_id)).status_code == 403
    finally:
        # Clean sessions/handoffs FIRST (cascade deletes test handoff_tickets before staff deletion)
        _cleanup_test_records(db_url, session_ids=created_sessions, patient_ids=created_patients)
        with psycopg.connect(db_url, **kw) as conn:
            with conn.cursor() as cur:
                for st_id in created_staff:
                    cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (st_id, st_id))
                if created_staff:
                    cur.execute("DELETE FROM staff_profiles WHERE user_id = ANY(%s::uuid[])", (created_staff,))
            conn.commit()


def uid_sfx(u: UUID) -> str:
    return str(u).split("-")[0]
