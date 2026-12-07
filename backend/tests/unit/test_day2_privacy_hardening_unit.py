"""Unit tests capturing outgoing Gemini payloads and enforcing pre-Gemini privacy hardening."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.schemas.conversation import ConversationTurnRequest, StructuredRegistrationInput
from app.schemas.nlu import ExtractedNLUFields, GeminiNLUResponse, NLUExtractionPayload
from app.schemas.safety import ClinicalClassification
from app.services import conversation_service
from app.services.gemini_nlu import extract_administrative_intent, sanitize_administrative_text_for_gemini


class _CapturingModels:
    def __init__(self, payload_json: str):
        self.payload_json = payload_json
        self.captured_requests: list[dict] = []

    def generate_content(self, **kwargs):
        self.captured_requests.append(kwargs)
        return SimpleNamespace(text=self.payload_json)


class _CapturingClient:
    def __init__(self, payload_json: str = '{"intent":"book_appointment","extracted_fields":{"specialty":"Cardiology"},"clarification_required":false,"proposed_next_step":"check_availability"}'):
        self.models = _CapturingModels(payload_json)


def test_sanitizer_redacts_synthetic_demographics_and_blocks_secrets_in_captured_gemini_payload() -> None:
    """Capture outgoing Gemini contents and ensure synthetic PII & secret-like strings are excluded."""
    client = _CapturingClient()
    res = extract_administrative_intent(
        user_text=(
            "Book Cardiology tomorrow, my name is Aarav Synthetic, DOB 1994-05-12, "
            "phone +919900001234, email aarav.synth@example.invalid, MRN SYN-99210"
        ),
        fsm_state="SLOT_SELECTION",
        client=client,
        model_name="gemini-3.5-flash",
    )
    assert res.ok is True
    assert len(client.models.captured_requests) == 1
    sent_contents = client.models.captured_requests[0]["contents"]

    for forbidden in ["Aarav Synthetic", "1994-05-12", "+919900001234", "aarav.synth@example.invalid", "SYN-99210"]:
        assert forbidden not in sent_contents
    assert "Cardiology" in sent_contents
    assert "tomorrow" in sent_contents

    # Secret-like values must block outbound Gemini call entirely (0 calls).
    secret_inputs = [
        "Book Cardiology tomorrow session_token=tok_abc1234567890xyz confirmation_token=conf_999888",
        "Check availability AIzaSyFakeExampleKey1234567890",
        "Book Primary Care postgres://user:pass@aws-0.pooler.supabase.com:5432/postgres",
        "Book Cardiology Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjMifQ.sig1234",
    ]
    for secret_msg in secret_inputs:
        c_sec = _CapturingClient()
        r_sec = extract_administrative_intent(
            user_text=secret_msg,
            fsm_state="SLOT_SELECTION",
            client=c_sec,
            model_name="gemini-3.5-flash",
        )
        assert r_sec.ok is False
        assert r_sec.status == "privacy_blocked"
        assert len(c_sec.models.captured_requests) == 0


def test_sanitizer_skips_gemini_when_only_demographics_remain() -> None:
    """Pure demographic messages leave no administrative intent after redaction and skip Gemini."""
    report = sanitize_administrative_text_for_gemini(
        "My full name is Kavya Demo, DOB 1994-06-20, phone +919900008811, email kavya@example.invalid"
    )
    assert report.should_invoke_gemini is False
    assert "Kavya Demo" not in report.sanitized_text
    assert "1994-06-20" not in report.sanitized_text
    assert "+919900008811" not in report.sanitized_text
    assert "kavya@example.invalid" not in report.sanitized_text


def test_orchestrator_skips_gemini_for_registration_and_runs_safety_before_sanitization(monkeypatch) -> None:
    """Verify routine registration/structured fields never call Gemini and clinical screening precedes sanitization."""
    sid = uuid4()
    pid = uuid4()
    fake_state = {
        "id": sid,
        "patient_id": None,
        "consent_status": "granted",
        "consent_granted_at": datetime.now(timezone.utc),
        "fsm_state": "REGISTERING",
        "collected_slots": {"consent_version": "synthetic-v1"},
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 2,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=20),
    }

    class _FakeCursor:
        def __init__(self, state):
            self._state = state
            self._one = None

        def execute(self, sql, _params=None):
            if "FROM idempotency_keys" in sql:
                self._one = None
            elif "FROM conversation_sessions" in sql and "FOR UPDATE" in sql:
                self._one = dict(self._state)

        def fetchone(self):
            return self._one

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def __init__(self, state):
            self._state = state

        def cursor(self):
            return _FakeCursor(self._state)

        def commit(self):
            self._state["last_checkpoint_seq"] += 1

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db_conn():
        yield _FakeConn(fake_state)

    monkeypatch.setattr(conversation_service, "get_db_connection", _fake_db_conn)
    monkeypatch.setattr(conversation_service, "_refresh_session_row", lambda _sid: dict(fake_state))
    monkeypatch.setattr(conversation_service, "append_ledger_event", lambda *a, **kw: 1)

    def _fake_propose_reg(_sess, reg_req):
        fake_state["fsm_state"] = "CONFIRMING_REGISTRATION"
        return SimpleNamespace(
            operation_id=uuid4(),
            confirmation_token="tok_reg_fake_1234567890",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            patient_summary=SimpleNamespace(
                model_dump=lambda mode="json": {
                    "full_name": reg_req.full_name,
                    "dob": reg_req.dob.isoformat(),
                    "phone_e164": reg_req.phone,
                    "is_synthetic": True,
                }
            ),
            confirmation_prompt="Please confirm your synthetic registration details.",
        )

    monkeypatch.setattr(conversation_service, "propose_patient_registration", _fake_propose_reg)

    nlu_captured: list[str] = []

    def _spy_nlu(*, user_text: str, fsm_state: str = "GREETING", **_kwargs):
        nlu_captured.append(user_text)
        return GeminiNLUResponse(
            ok=True,
            status="ok",
            model_used="spy",
            proposal=NLUExtractionPayload(
                intent="book_appointment",
                extracted_fields=ExtractedNLUFields(specialty="Cardiology", preferred_date_text="tomorrow"),
                clarification_required=False,
                proposed_next_step="check_availability",
            ),
        )

    # 1. Structured demographic turn in REGISTERING skips Gemini completely & never echoes PII in message
    res_reg = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="Submitted structured synthetic registration details",
            registration_data=StructuredRegistrationInput(
                full_name="Priya Synth",
                dob="1995-03-14",
                phone="+919900001199",
            ),
        ),
        nlu_callable=_spy_nlu,
    )
    assert len(nlu_captured) == 0
    assert res_reg.nlu_status == "not_invoked_local_registration"
    assert res_reg.session_state.workflow_stage == "REGISTRATION_CONFIRMATION"
    assert res_reg.pending_confirmation is not None
    assert res_reg.pending_confirmation.summary["full_name"] == "Priya Synth"

    # 2. Accidental PII inside a SLOT_SELECTION booking message is stripped before reaching spy NLU
    fake_state["patient_id"] = pid
    fake_state["fsm_state"] = "SLOT_SELECTION"
    fake_state["collected_slots"] = {"specialty": "Cardiology"}
    monkeypatch.setattr(conversation_service, "list_available_slots", lambda **_kw: SimpleNamespace(slots=[]))

    res_book = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="Book Cardiology tomorrow, phone +919900001199 email secret@example.invalid",
        ),
        nlu_callable=_spy_nlu,
    )
    assert len(nlu_captured) == 1
    assert "+919900001199" not in nlu_captured[0]
    assert "secret@example.invalid" not in nlu_captured[0]
    assert "Cardiology" in nlu_captured[0]
    assert res_book.nlu_status == "ok"

    # 3. Clinical safety check runs BEFORE sanitization even if message contains tokens/phones
    safety_calls: list[str] = []

    def _fake_eval(**kw):
        safety_calls.append(kw["raw_text"])
        return SimpleNamespace(
            classification=ClinicalClassification.POSSIBLE_EMERGENCY,
            clinical_lock_requested=True,
            guidance_message="Call 112 immediately.",
            emergency_guidance_shown=True,
            emergency_guidance_code="112",
            handoff=None,
        )

    monkeypatch.setattr(conversation_service, "evaluate_patient_input", _fake_eval)
    nlu_count_before = len(nlu_captured)
    res_emerg = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="Severe chest pain now phone +919900001199 token=AIzaSecretValue123456",
        ),
        nlu_callable=_spy_nlu,
    )
    assert len(nlu_captured) == nlu_count_before
    assert res_emerg.nlu_status == "not_invoked_safety_gate"
    assert res_emerg.safety_status.emergency_guidance_code == "112"
    assert len(safety_calls) == 1
