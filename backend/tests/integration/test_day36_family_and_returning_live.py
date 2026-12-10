"""Day 3.6 Live Integration Tests: Multi-Appointment Continuity, Returning Access Verification & Family Isolation."""

from __future__ import annotations

import secrets
from typing import Any, Dict, List

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import conversation as conv_api
from app.core.config import get_settings
from app.core.database import build_conn_kwargs
from app.main import app
from app.schemas.nlu import GeminiNLUResponse
from app.services import conversation_service
from app.services.patient_context_service import revoke_patient_access_credential
from app.services.recovery_worker import RecoveryWorkerConfig, run_recovery_sweep


def _require_live_db() -> str:
    settings = get_settings()
    if not settings.is_db_configured:
        pytest.skip("Live DATABASE_URL not configured; skipping Day 3.6 family/returning integration tests.")
    return settings.database_url


def _patch_deterministic_nlu(monkeypatch) -> None:
    def _no_ai_nlu(**_kwargs: Any) -> GeminiNLUResponse:
        return GeminiNLUResponse(
            ok=False,
            status="quota_exhausted",
            model_used="fixture-deterministic",
            error_detail="Deterministic Day 3.6 test route",
        )

    def _patched_turn(**kwargs: Any):
        kwargs["nlu_callable"] = _no_ai_nlu
        return conversation_service.process_conversation_turn(**kwargs)

    monkeypatch.setattr(conv_api, "process_conversation_turn", _patched_turn)


def _cleanup(db_url: str, *, session_ids: List[str], patient_ids: List[str]) -> None:
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)
    with psycopg.connect(db_url, **kw) as conn:
        with conn.cursor() as cur:
            for pid in patient_ids:
                cur.execute("DELETE FROM patient_notifications WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM followup_reminder_jobs WHERE patient_id = %s OR recipient_patient_id = %s", (pid, pid))
                cur.execute("DELETE FROM patient_followups WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patient_notification_preferences WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM appointments WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patient_access_credentials WHERE patient_id = %s", (pid,))
            for sid in session_ids:
                cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sid,))
                cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sid}:%",))
                cur.execute("DELETE FROM session_patient_contexts WHERE session_id = %s", (sid,))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sid, sid))
                cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sid,))
            for pid in patient_ids:
                cur.execute("DELETE FROM patients WHERE id = %s", (pid,))
        conn.commit()


def test_day36_multi_appointment_returning_and_family_context_isolation_live(monkeypatch) -> None:
    """Group B & C End-to-End Live PostgreSQL Proof:
    1) Single patient books 2 distinct departments in one continuous Hindi->Kannada->English session without re-registering.
    2) Returning access credential verification works in a new session; bad codes return non-enumerating 401;
       revocation blocks future checks and invalidates active credentialed session context.
    3) Family context switch enforces representative & child guardian consent, isolates demographic drafts,
       blocks stale Patient A confirmation tokens under Patient B context (409), preserves caller clinical lock/identity,
       and recovers a Patient A background operation without redirecting switched Patient B.
    """
    db_url = _require_live_db()
    _patch_deterministic_nlu(monkeypatch)
    created_sessions: List[str] = []
    created_patients: List[str] = []
    rand_tag = secrets.token_hex(4)

    phone_caller = f"+9197{secrets.randbelow(90000000) + 10000000}"
    phone_mother = f"+9196{secrets.randbelow(90000000) + 10000000}"

    try:
        with TestClient(app) as client:
            # --- Session 1: Hindi Registration + Double Self Booking ---
            s1 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid1, tok1 = s1["session_id"], s1["session_token"]
            created_sessions.append(sid1)
            h1 = lambda: {"X-Session-Token": tok1, "Idempotency-Key": f"d36f-{secrets.token_hex(6)}"}

            assert client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={"session_id": sid1, "message": "हाँ, मैं सहमत हूँ", "preferred_language": "hi-IN"},
            ).status_code == 200

            reg1_prop = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "पंजीकरण विवरण भेजें",
                    "preferred_language": "hi-IN",
                    "registration_data": {
                        "full_name": "आरव परीक्षण",
                        "dob": "1996-05-14",
                        "phone": phone_caller,
                    },
                },
            )
            assert reg1_prop.status_code == 200
            reg1_tok = reg1_prop.json()["pending_confirmation"]["confirmation_token"]

            reg1_conf = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "पुष्टि करें",
                    "confirmation_token": reg1_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "hi-IN",
                },
            )
            assert reg1_conf.status_code == 200
            reg1_body = reg1_conf.json()
            caller_id = reg1_body["session_state"]["patient_id"]
            created_patients.append(caller_id)
            caller_code = reg1_body["synthetic_access_code"]
            assert caller_code and caller_code.startswith("CL-")

            # Appointment #1 in Primary Care (Hindi)
            slots_d = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={"session_id": sid1, "message": "सामान्य चिकित्सा विभाग में समय दिखाएं", "preferred_language": "hi-IN"},
            )
            assert slots_d.status_code == 200
            slot1_id = slots_d.json()["available_slots"][0]["schedule_slot_id"]

            pick1 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "यह समय चुनें",
                    "selected_schedule_slot_id": slot1_id,
                    "preferred_language": "hi-IN",
                },
            )
            b1_tok = pick1.json()["pending_confirmation"]["confirmation_token"]
            book1 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "पुष्टि करें",
                    "confirmation_token": b1_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "hi-IN",
                },
            )
            assert book1.status_code == 200
            assert book1.json()["booking_verification_status"]["verified_post_commit"] is True
            appt1_id = book1.json()["booking_verification_status"]["appointment_id"]

            # Book another for myself without re-registering -> Cardiology Appointment #2
            switch_self = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={"mode": "self_new_booking", "relationship": "self", "preferred_language": "en-IN"},
            )
            assert switch_self.status_code == 200
            assert switch_self.json()["active_context"]["patient_id"] == caller_id
            assert switch_self.json()["workflow_stage"] == "DEPARTMENT_SELECTION"

            slots_c = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={"session_id": sid1, "message": "Cardiology please", "preferred_language": "en-IN"},
            )
            assert slots_c.status_code == 200
            # Pick a different time slot on Cardiology to keep patient busy slots clean
            slot2_id = slots_c.json()["available_slots"][-1]["schedule_slot_id"]
            pick2 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Select slot",
                    "selected_schedule_slot_id": slot2_id,
                    "preferred_language": "en-IN",
                },
            )
            b2_tok = pick2.json()["pending_confirmation"]["confirmation_token"]
            book2 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Confirm",
                    "confirmation_token": b2_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "en-IN",
                },
            )
            assert book2.status_code == 200
            appt2_id = book2.json()["booking_verification_status"]["appointment_id"]
            assert appt2_id != appt1_id

            # --- Family Switch Consent Guards & Draft/Token Isolation ---
            bad_rep = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={
                    "mode": "new_family_member",
                    "relationship": "mother",
                    "representative_consent_given": False,
                    "preferred_language": "kn-IN",
                },
            )
            assert bad_rep.status_code == 200
            assert bad_rep.json()["active_context"]["authorization_status"] == "declined"
            assert bad_rep.json()["active_context"]["patient_id"] is None

            bad_child = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={
                    "mode": "new_family_member",
                    "relationship": "child",
                    "representative_consent_given": True,
                    "minor_guardian_confirmed": False,
                    "preferred_language": "en-IN",
                },
            )
            assert bad_child.status_code == 403
            assert bad_child.json()["detail"]["error"] == "guardian_confirmation_required"

            # Valid switch to Mother in Kannada -> drafts isolated!
            ok_mother = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={
                    "mode": "new_family_member",
                    "relationship": "mother",
                    "representative_consent_given": True,
                    "preferred_language": "kn-IN",
                },
            )
            assert ok_mother.status_code == 200
            m_data = ok_mother.json()
            assert m_data["active_context"]["patient_id"] is None
            assert m_data["collected_fields"].get("full_name") is None
            assert m_data["collected_fields"].get("phone") is None

            # Mother registration proposal -> DO NOT confirm yet!
            m_prop = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "ತಾಯಿಯ ವಿವರ",
                    "preferred_language": "kn-IN",
                    "registration_data": {
                        "full_name": "ಲಕ್ಷ್ಮಿ ಪರೀಕ್ಷೆ",
                        "dob": "1970-02-10",
                        "phone": phone_mother,
                    },
                },
            )
            assert m_prop.status_code == 200
            stale_mother_tok = m_prop.json()["pending_confirmation"]["confirmation_token"]

            # Switch to Child BEFORE confirming Mother, then try replaying Mother's token -> MUST REJECT 409!
            ok_child = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={
                    "mode": "new_family_member",
                    "relationship": "child",
                    "representative_consent_given": True,
                    "minor_guardian_confirmed": True,
                    "preferred_language": "en-IN",
                },
            )
            assert ok_child.status_code == 200
            assert ok_child.json()["pending_confirmation_cleared"] is True

            replay_attempt = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "Confirm",
                    "confirmation_token": stale_mother_tok,
                    "confirm_decision": "confirm",
                    "preferred_language": "en-IN",
                },
            )
            assert replay_attempt.status_code in (400, 409, 410)

            # Register Mother cleanly in Mother context and verify appointments summary isolates both patients
            client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={
                    "mode": "new_family_member",
                    "relationship": "mother",
                    "representative_consent_given": True,
                    "preferred_language": "kn-IN",
                },
            )
            m_prop2 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "ತಾಯಿಯ ವಿವರ",
                    "preferred_language": "kn-IN",
                    "registration_data": {
                        "full_name": "ಲಕ್ಷ್ಮಿ ಪರೀಕ್ಷೆ",
                        "dob": "1970-02-10",
                        "phone": phone_mother,
                    },
                },
            )
            m_tok2 = m_prop2.json()["pending_confirmation"]["confirmation_token"]
            m_conf2 = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "ದೃಢೀಕರಿಸಿ",
                    "confirmation_token": m_tok2,
                    "confirm_decision": "confirm",
                    "preferred_language": "kn-IN",
                },
            )
            assert m_conf2.status_code == 200
            mother_id = m_conf2.json()["session_state"]["patient_id"]
            created_patients.append(mother_id)
            assert mother_id != caller_id

            m_slots = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={"session_id": sid1, "message": "ಸಾಮಾನ್ಯ ಚಿಕಿತ್ಸೆ", "preferred_language": "kn-IN"},
            )
            m_slot_id = m_slots.json()["available_slots"][0]["schedule_slot_id"]
            m_pick = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "ಆರಿಸಿ",
                    "selected_schedule_slot_id": m_slot_id,
                    "preferred_language": "kn-IN",
                },
            )
            m_btok = m_pick.json()["pending_confirmation"]["confirmation_token"]
            m_book = client.post(
                "/api/v1/conversation/turn",
                headers=h1(),
                json={
                    "session_id": sid1,
                    "message": "ದೃಢೀಕರಿಸಿ",
                    "confirmation_token": m_btok,
                    "confirm_decision": "confirm",
                    "preferred_language": "kn-IN",
                },
            )
            assert m_book.status_code == 200
            assert m_book.json()["booking_verification_status"]["verified_post_commit"] is True

            # Session appointments summary lists Caller (2) + Mother (1) = 3 verified appointments
            appts_summary = client.get(
                f"/api/v1/sessions/{sid1}/appointments",
                headers={"X-Session-Token": tok1},
            )
            assert appts_summary.status_code == 200
            assert appts_summary.json()["total_verified"] == 3

            # Patient-specific recovery guard: Caller's unresolved op recovered WITHOUT switching session off Mother!
            from datetime import datetime, timedelta, timezone
            import json as _json
            from app.services.availability_service import list_available_slots

            urgent_slots = list_available_slots(specialty="Urgent Care", limit=10).slots
            existing_appts = client.get(
                f"/api/v1/sessions/{sid1}/appointments",
                headers={"X-Session-Token": tok1},
            ).json()["appointments"]
            caller_windows = [
                (a["slot_start_utc"], a["slot_end_utc"])
                for a in existing_appts
                if str(a["patient_id"]) == str(caller_id)
            ]
            u_slot = next(
                (
                    s
                    for s in urgent_slots
                    if not any(
                        s.slot_start_utc.isoformat() < end_w and s.slot_end_utc.isoformat() > start_w
                        for start_w, end_w in caller_windows
                    )
                ),
                urgent_slots[-1],
            )
            import uuid
            op_uuid = str(uuid.uuid4())
            now_utc = datetime.now(timezone.utc)
            norm_json = _json.dumps(
                {
                    "patient_id": caller_id,
                    "provider_id": str(u_slot.provider_id),
                    "clinic_id": str(u_slot.clinic_id),
                    "schedule_slot_id": str(u_slot.schedule_slot_id),
                    "specialty": u_slot.specialty,
                    "slot_start_utc": u_slot.slot_start_utc.isoformat(),
                    "slot_end_utc": u_slot.slot_end_utc.isoformat(),
                    "reason": "Follow-up lab review",
                    "expires_at": (now_utc + timedelta(minutes=10)).isoformat(),
                }
            )
            kw = build_conn_kwargs(db_url)
            kw.pop("row_factory", None)
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO verified_actions (
                            session_id, target_patient_id, operation_id, action_type, status,
                            confirmation_token_hash, intent_persisted_at,
                            recovery_eligible, recovery_status, next_recovery_at, idempotency_key,
                            proposed_payload, normalized_payload
                        )
                        VALUES (%s, %s, %s, 'book_appointment', 'intent_persisted', %s, %s, true, 'scheduled', now(), %s, %s::jsonb, %s::jsonb)
                        """,
                        (
                            sid1,
                            caller_id,
                            op_uuid,
                            secrets.token_hex(32),
                            now_utc,
                            f"rec-isol-{rand_tag}",
                            norm_json,
                            norm_json,
                        ),
                    )
                    conn.commit()

            blocked_sw = client.post(
                f"/api/v1/sessions/{sid1}/contexts/switch",
                headers={"X-Session-Token": tok1},
                json={"mode": "self_new_booking", "relationship": "self"},
            )
            assert blocked_sw.status_code == 409
            assert blocked_sw.json()["detail"]["error"] == "unresolved_operation_must_reconcile"

            sweep_res = run_recovery_sweep(config=RecoveryWorkerConfig(worker_id=f"test-isol-{rand_tag}"))
            assert sweep_res.recovered_verified >= 1

            # Verify session active patient remained Mother while Caller got recovered appointment!
            ctx_after = client.get(
                f"/api/v1/sessions/{sid1}/contexts/active",
                headers={"X-Session-Token": tok1},
            )
            assert ctx_after.status_code == 200
            assert ctx_after.json()["patient_id"] == mother_id

            # --- Session 2: Returning Access Code Check-In + Revocation + Non-Disclosing 401 ---
            s2 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
            sid2, tok2 = s2["session_id"], s2["session_token"]
            created_sessions.append(sid2)

            assert client.post(
                "/api/v1/conversation/turn",
                headers={"X-Session-Token": tok2, "Idempotency-Key": f"d36r-c-{rand_tag}"},
                json={"session_id": sid2, "message": "Yes, I consent", "preferred_language": "en-IN"},
            ).status_code == 200

            bad_ret = client.post(
                f"/api/v1/sessions/{sid2}/returning/verify",
                headers={"X-Session-Token": tok2},
                json={"access_code": "CL-0000-0000-0000-0000", "relationship": "self"},
            )
            assert bad_ret.status_code == 401
            assert "cannot confirm whether a record exists" in bad_ret.json()["detail"]["message"]

            ok_ret = client.post(
                f"/api/v1/sessions/{sid2}/returning/verify",
                headers={"X-Session-Token": tok2},
                json={"access_code": caller_code, "relationship": "self"},
            )
            assert ok_ret.status_code == 200
            assert ok_ret.json()["verified"] is True
            assert ok_ret.json()["active_context"]["patient_id"] == caller_id
            assert len(ok_ret.json()["appointments"]) >= 2

            # Revoke credential directly -> new session verify must fail cleanly & active context invalidated!
            with psycopg.connect(db_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT id FROM patient_access_credentials WHERE patient_id = %s AND revoked_at IS NULL LIMIT 1",
                        (caller_id,),
                    )
                    cred_id = cur.fetchone()[0]
            revoke_patient_access_credential(credential_id=cred_id, staff_id=caller_id, reason="Test revocation")

            revoked_ctx = client.get(
                f"/api/v1/sessions/{sid2}/contexts/active",
                headers={"X-Session-Token": tok2},
            )
            assert revoked_ctx.json()["authorization_status"] == "revoked"

            retry_revoked = client.post(
                f"/api/v1/sessions/{sid2}/returning/verify",
                headers={"X-Session-Token": tok2},
                json={"access_code": caller_code, "relationship": "self"},
            )
            assert retry_revoked.status_code == 401
    finally:
        _cleanup(db_url, session_ids=created_sessions, patient_ids=created_patients)
