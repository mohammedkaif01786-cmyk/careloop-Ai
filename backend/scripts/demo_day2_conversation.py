"""Day 2 Phase 3B End-to-End HTTP Conversation Demonstration (Deterministic Fixtures + Bounded Live Gemini).

Redacts all tokens and cleans up only temporary demo records created during execution.
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path
from typing import Any, List
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import psycopg
from fastapi.testclient import TestClient

from app.api.v1 import conversation as conv_api
from app.core.config import get_settings
from app.core.database import build_conn_kwargs, close_db_pool
from app.main import app
from app.schemas.nlu import ExtractedNLUFields, GeminiNLUResponse, NLUExtractionPayload
from app.services import conversation_service


def _redact(token: str) -> str:
    return f"{token[:6]}...REDACTED({len(token)})"


def _deterministic_fixture_nlu(*, user_text: str, fsm_state: str = "GREETING", **_kwargs: Any) -> GeminiNLUResponse:
    lower = user_text.lower()
    if "my name is" in lower:
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="deterministic-fixture",
            proposal=NLUExtractionPayload(
                intent="register_patient",
                extracted_fields=ExtractedNLUFields(full_name=user_text.split("is", 1)[1].strip()),
                clarification_required=True,
                proposed_next_step="ask_clarification",
            ),
        )
    if "1993-11-05" in lower:
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="deterministic-fixture",
            proposal=NLUExtractionPayload(
                intent="register_patient",
                extracted_fields=ExtractedNLUFields(dob="1993-11-05"),
                clarification_required=True,
                proposed_next_step="ask_clarification",
            ),
        )
    if "+1555" in lower:
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="deterministic-fixture",
            proposal=NLUExtractionPayload(
                intent="register_patient",
                extracted_fields=ExtractedNLUFields(phone=user_text.strip()),
                clarification_required=False,
                proposed_next_step="propose_registration",
            ),
        )
    if "primary care" in lower:
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="deterministic-fixture",
            proposal=NLUExtractionPayload(
                intent="book_appointment",
                extracted_fields=ExtractedNLUFields(
                    specialty="Primary Care",
                    preferred_date_text="tomorrow" if "tomorrow" in lower else None,
                    reason="Demo annual health checkup",
                ),
                clarification_required=True,
                proposed_next_step="check_availability",
            ),
        )
    return GeminiNLUResponse(
        ok=True,
        status="ok",
        model_used="deterministic-fixture",
        proposal=NLUExtractionPayload(
            intent="clarify",
            extracted_fields=ExtractedNLUFields(),
            clarification_required=True,
            proposed_next_step="ask_clarification",
        ),
    )


def _cleanup(db_url: str, session_ids: List[str], patient_ids: List[str]) -> None:
    kw = build_conn_kwargs(db_url)
    kw.pop("row_factory", None)
    with psycopg.connect(db_url, **kw) as conn:
        with conn.cursor() as cur:
            for sid in session_ids:
                cur.execute("DELETE FROM appointments WHERE source_session_id = %s", (sid,))
                cur.execute("DELETE FROM idempotency_keys WHERE key LIKE %s", (f"%:{sid}:%",))
                cur.execute("DELETE FROM audit_events WHERE actor_id = %s OR entity_id = %s", (sid, sid))
                cur.execute("DELETE FROM conversation_sessions WHERE id = %s", (sid,))
            for pid in patient_ids:
                cur.execute("DELETE FROM appointments WHERE patient_id = %s", (pid,))
                cur.execute("DELETE FROM patients WHERE id = %s", (pid,))
        conn.commit()


def run_demo() -> None:
    settings = get_settings()
    if not settings.is_db_configured:
        raise RuntimeError("DATABASE_URL must be configured.")

    session_ids: List[str] = []
    patient_ids: List[str] = []
    orig_process = conv_api.process_conversation_turn

    # Patch only the NLU callable in process_conversation_turn for deterministic Steps 1-12
    def _fixture_turn(**kwargs: Any):
        kwargs["nlu_callable"] = _deterministic_fixture_nlu
        return conversation_service.process_conversation_turn(**kwargs)

    conv_api.process_conversation_turn = _fixture_turn  # type: ignore[assignment]

    try:
        with TestClient(app) as client:
            # 1. Create secure synthetic session
            s1 = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid1, tok1 = s1["session_id"], s1["session_token"]
            session_ids.append(sid1)
            h1 = {"X-Session-Token": tok1}
            print("1. Session created:", {"session_id": sid1, "session_token": _redact(tok1)})

            # 2. Start natural administrative conversation
            t2 = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": "Hello, I want to book an appointment", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d2-{uuid4()}"},
            ).json()
            print("2. Initial turn (consent prompt):", {"stage": t2["session_state"]["workflow_stage"], "missing": t2["missing_fields"]})

            # 3. Obtain explicit consent
            t3 = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": "Yes, I consent", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d3-{uuid4()}"},
            ).json()
            print("3. Consent recorded:", {"consent_status": t3["session_state"]["consent_status"], "stage": t3["session_state"]["workflow_stage"]})

            # 4. Collect registration information over multiple turns
            suffix = secrets.token_hex(4)
            alpha = "".join(chr(65 + (int(ch, 16) % 26)) for ch in suffix[:6])
            digits = f"{int(suffix[:6], 16) % 9000 + 1000:04d}"

            client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": f"My name is Demo Conv {alpha}", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d4a-{uuid4()}"},
            )
            client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": "My date of birth is 1993-11-05", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d4b-{uuid4()}"},
            )
            t4c = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": f"+1555019{digits}", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d4c-{uuid4()}"},
            ).json()
            reg_tok = t4c["pending_confirmation"]["confirmation_token"]
            print("4. Registration staged:", {"stage": t4c["session_state"]["workflow_stage"], "confirmation_token": _redact(reg_tok)})

            # 5. Confirm registration securely
            t5 = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid1,
                    "message": "Confirm registration",
                    "confirmation_token": reg_tok,
                    "confirm_decision": "confirm",
                },
                headers={**h1, "Idempotency-Key": f"d5-{uuid4()}"},
            ).json()
            pat_id = t5["session_state"]["patient_id"]
            patient_ids.append(pat_id)
            print("5. Registration verified:", {"patient_id": pat_id, "stage": t5["session_state"]["workflow_stage"]})

            # 6 & 7. Select department + retrieve genuine available slots
            t6 = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid1, "message": "Primary Care tomorrow", "input_channel": "voice"},
                headers={**h1, "Idempotency-Key": f"d6-{uuid4()}"},
            ).json()
            chosen = t6["available_slots"][-1]
            print("6-7. Department & slots retrieved:", {"stage": t6["session_state"]["workflow_stage"], "slots_count": len(t6["available_slots"]), "chosen_slot": chosen["display_label_ist"]})

            # 8. Select & explicitly confirm appointment
            t8a = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid1,
                    "message": "Select this Primary Care slot",
                    "selected_schedule_slot_id": chosen["schedule_slot_id"],
                },
                headers={**h1, "Idempotency-Key": f"d8a-{uuid4()}"},
            ).json()
            book_tok = t8a["pending_confirmation"]["confirmation_token"]
            op_id = t8a["pending_confirmation"]["operation_id"]

            book_idem = f"d8b-{uuid4()}"
            t8b = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid1,
                    "message": "Confirm booking",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                },
                headers={**h1, "Idempotency-Key": book_idem},
            ).json()
            print("8-9. Booking confirmed & verified:", json.dumps(t8b["booking_verification_status"], indent=2))

            # 10. Replay exact confirmed turn and verify zero duplicate
            t10 = client.post(
                "/api/v1/conversation/turn",
                json={
                    "session_id": sid1,
                    "message": "Confirm booking",
                    "confirmation_token": book_tok,
                    "confirm_decision": "confirm",
                },
                headers={**h1, "Idempotency-Key": book_idem},
            ).json()
            kw = build_conn_kwargs(settings.database_url, settings.db_sslmode)
            kw.pop("row_factory", None)
            with psycopg.connect(settings.database_url, **kw) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT count(*) FROM appointments WHERE operation_id = %s", (op_id,))
                    cnt = cur.fetchone()[0]
            print("10. Replay appointment_id:", t10["booking_verification_status"]["appointment_id"], "DB count:", cnt)
            assert cnt == 1

            # 11. Recover conversation state after interruption
            rec = client.get(f"/api/v1/sessions/{sid1}/recover", headers=h1).json()
            print("11. Recovered state:", {"fsm_state": rec["session"]["fsm_state"], "checkpoint_seq": rec["session"]["last_checkpoint_seq"]})

            # 12. Separate clinical escalation scenario
            s2 = client.post("/api/v1/sessions", json={"channel": "voice"}).json()
            sid2, tok2 = s2["session_id"], s2["session_token"]
            session_ids.append(sid2)
            t12 = client.post(
                "/api/v1/conversation/turn",
                json={"session_id": sid2, "message": "I have crushing chest pain and can't breathe", "input_channel": "voice"},
                headers={"X-Session-Token": tok2, "Idempotency-Key": f"d12-{uuid4()}"},
            ).json()
            print("12. Clinical escalation:", {
                "stage": t12["session_state"]["workflow_stage"],
                "is_locked": t12["safety_status"]["is_locked_clinical"],
                "emergency_code": t12["safety_status"]["emergency_guidance_code"],
                "queue": t12["handoff_status"]["destination_queue"],
                "delivery_state": t12["handoff_status"]["delivery_state"],
            })

            # Bounded live Gemini-assisted turn (real Gemini 3.5 Flash!)
            conv_api.process_conversation_turn = orig_process
            if settings.is_gemini_configured:
                s3 = client.post("/api/v1/sessions", json={"channel": "text"}).json()
                sid3, tok3 = s3["session_id"], s3["session_token"]
                session_ids.append(sid3)
                h3 = {"X-Session-Token": tok3}
                client.post(f"/api/v1/sessions/{sid3}/consent", json={"action": "grant"}, headers=h3)
                # Move consented session to registered synthetic patient or slot selection for live Gemini turn
                t_live = client.post(
                    "/api/v1/conversation/turn",
                    json={"session_id": sid3, "message": "I want to book a Primary Care appointment tomorrow", "input_channel": "text"},
                    headers={**h3, "Idempotency-Key": f"dlive-{uuid4()}"},
                ).json()
                print("LIVE_GEMINI_TURN:", {
                    "nlu_status": t_live["nlu_status"],
                    "stage": t_live["session_state"]["workflow_stage"],
                    "collected_fields": t_live["collected_fields"],
                    "missing_fields": t_live["missing_fields"],
                })
    finally:
        conv_api.process_conversation_turn = orig_process
        _cleanup(settings.database_url, session_ids, patient_ids)
        close_db_pool()


if __name__ == "__main__":
    run_demo()
