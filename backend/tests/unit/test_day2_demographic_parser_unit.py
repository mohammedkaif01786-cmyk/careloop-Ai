"""Regression tests for deterministic Indian demographic parsing, privacy, and friendly prompts."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.schemas.conversation import ConversationTurnRequest
from app.services import conversation_service
from app.services.demographic_parser import extract_local_demographics, parse_dob_indian
from app.services.patient_service import normalize_synthetic_phone


def test_supported_name_expressions() -> None:
    """Support common natural-language name expressions locally."""
    for msg in [
        "Full name Rohan Synthetic",
        "My full name is Rohan Synthetic",
        "My name is Rohan Synthetic",
        "Name: Rohan Synthetic",
    ]:
        res = extract_local_demographics(msg, fsm_state="REGISTERING")
        assert res.full_name == "Rohan Synthetic", f"Failed for {msg!r}: {res}"
        assert res.validation_errors == []


def test_indian_dob_formats_ambiguity_and_calendar_validation() -> None:
    """Support ISO, DD/MM/YYYY, DD-MM-YYYY, and named month; flag ambiguity and reject invalid dates."""
    assert parse_dob_indian("2002-06-15").iso_date == "2002-06-15"
    assert parse_dob_indian("15/06/2002").iso_date == "2002-06-15"
    assert parse_dob_indian("15-06-2002").iso_date == "2002-06-15"
    assert parse_dob_indian("15 June 2002").iso_date == "2002-06-15"
    assert parse_dob_indian("05/05/2002").iso_date == "2002-05-05"

    # Ambiguous DD/MM vs MM/DD when both <= 12 and unequal -> must request clarification
    amb = parse_dob_indian("04/07/2002")
    assert amb.iso_date is None
    assert amb.ambiguous is True
    assert amb.error_reason == "ambiguous_date"

    # Invalid calendar dates & out-of-range dates must be rejected
    for bad in ["31/02/2002", "2002-02-30", "29/02/2001", "06/15/2002", "2099-01-01", "1850-01-01"]:
        parsed = parse_dob_indian(bad)
        assert parsed.iso_date is None, f"Should reject {bad}"
        assert parsed.error_reason is not None


def test_indian_phone_formats_and_date_fragment_exclusion() -> None:
    """Normalize valid Indian numbers and never extract date fragments as phone numbers."""
    for raw in ["9900007722", "+919900007722", "+91 99000 07722", "09900007722"]:
        assert normalize_synthetic_phone(raw) == "+919900007722"

    labeled = extract_local_demographics("My phone number is 9900007722", fsm_state="REGISTERING")
    assert labeled.phone == "+919900007722"

    spaced = extract_local_demographics("+91 99000 07722", fsm_state="REGISTERING")
    assert spaced.phone == "+919900007722"

    # Date fragments must NEVER bleed into phone field
    for date_msg in [
        "DOB 2002-06-15",
        "15-06-2002",
        "15/06/2002",
        "I was born on 31/02/2002",
        "04/07/2002",
    ]:
        res = extract_local_demographics(date_msg, fsm_state="REGISTERING")
        assert res.phone is None, f"Date leaked into phone for {date_msg!r}: {res.phone}"


def test_combined_labelled_demographics_and_partial_invalid_preservation() -> None:
    """Extract multiple labelled fields cleanly and keep valid fields when another field is invalid."""
    combined = extract_local_demographics(
        "Full name Rohan Synthetic DOB 15/06/2002 phone +91 99000 07722 email rohan.synth@example.invalid",
        fsm_state="REGISTERING",
    )
    assert combined.full_name == "Rohan Synthetic"
    assert combined.dob == "2002-06-15"
    assert combined.phone == "+919900007722"
    assert combined.email == "rohan.synth@example.invalid"
    assert combined.validation_errors == []

    # Invalid DOB alongside valid phone must still retain valid phone and report DOB error cleanly
    partial = extract_local_demographics(
        "Name: Rohan Synthetic, born 31/02/2002, My phone number is 9900007722",
        fsm_state="REGISTERING",
    )
    assert partial.full_name == "Rohan Synthetic"
    assert partial.dob is None
    assert partial.phone == "+919900007722"
    assert "dob" in partial.validation_errors


def test_orchestrator_preserves_valid_slots_skips_gemini_and_uses_friendly_messages(monkeypatch) -> None:
    """Ensure orchestrator preserves valid slots across turns, never calls Gemini, and avoids internal field names."""
    sid = uuid4()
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
        def execute(self, sql, _params=None):
            if "FROM idempotency_keys" in sql:
                self._one = None
            elif "FROM conversation_sessions" in sql and "FOR UPDATE" in sql:
                self._one = dict(fake_state)
            elif "UPDATE conversation_sessions" in sql:
                import json

                if _params and len(_params) >= 2 and "collected_slots" in sql:
                    fake_state["fsm_state"] = _params[0]
                    fake_state["collected_slots"] = json.loads(_params[1])
                elif "SET fsm_state = 'CONSENT'" in sql:
                    unconsented_state["fsm_state"] = "CONSENT"

        def fetchone(self):
            return getattr(self, "_one", None)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCursor()

        def commit(self):
            fake_state["last_checkpoint_seq"] += 1

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db_conn():
        yield _FakeConn()

    unconsented_state = dict(
        fake_state, consent_status="pending", fsm_state="GREETING", collected_slots={}
    )
    active_ref = {"state": fake_state}
    monkeypatch.setattr(conversation_service, "get_db_connection", _fake_db_conn)
    monkeypatch.setattr(conversation_service, "_refresh_session_row", lambda _sid: dict(active_ref["state"]))
    monkeypatch.setattr(conversation_service, "append_ledger_event", lambda *a, **kw: 1)

    gemini_calls: list[str] = []

    def _spy_nlu(**kwargs):
        gemini_calls.append(str(kwargs))
        raise AssertionError("Gemini NLU must never be invoked for demographic intake")

    # Turn 1: Name via "Full name Rohan Synthetic"
    r1 = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="Full name Rohan Synthetic"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r1.nlu_status == "not_invoked_local_registration"
    assert r1.collected_fields["full_name"] == "Rohan Synthetic"
    assert "full_name" not in r1.assistant_message
    assert "dob" not in r1.assistant_message
    assert "date of birth" in r1.assistant_message.lower()

    # Turn 2: Ambiguous DOB "04/07/2002" preserves full_name and asks for friendly clarification
    r2 = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="04/07/2002"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r2.collected_fields["full_name"] == "Rohan Synthetic"
    assert "dob" not in r2.collected_fields
    assert "full_name" not in r2.assistant_message
    assert "dob" not in r2.assistant_message
    assert "2002-07-04" in r2.assistant_message or "04 July 2002" in r2.assistant_message

    # Turn 3: Invalid phone + valid Indian DOB "15 June 2002" preserves both valid full_name & dob
    r3 = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="15 June 2002 phone 123"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r3.collected_fields["full_name"] == "Rohan Synthetic"
    assert r3.collected_fields["dob"] == "2002-06-15"
    assert "phone" not in r3.collected_fields
    assert "+91" in r3.assistant_message

    # Turn 4: Unconsented session still blocks demographics before extraction
    active_ref["state"] = unconsented_state
    r_unconsented = conversation_service.process_conversation_turn(
        session=dict(unconsented_state),
        req=ConversationTurnRequest(session_id=sid, message="Full name Rohan Synthetic DOB 15/06/2002"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r_unconsented.session_state.workflow_stage == "CONSENT"
    assert r_unconsented.collected_fields == {}


def test_spoken_indian_dates_and_unicode_digits() -> None:
    """Support spoken ordinal dates and Unicode native digits while keeping ISO YYYY-MM-DD internally."""
    assert parse_dob_indian("fifteenth June two thousand two").iso_date == "2002-06-15"
    assert parse_dob_indian("first of August nineteen ninety five").iso_date == "1995-08-01"
    assert parse_dob_indian("१५-०६-२००२").iso_date == "2002-06-15"
    assert parse_dob_indian("thirty first February two thousand two").iso_date is None

    res = extract_local_demographics(
        "My name is Aarav Demo DOB fifteenth June two thousand two phone ९९००००७७२२",
        fsm_state="REGISTERING",
    )
    assert res.full_name == "Aarav Demo"
    assert res.dob == "2002-06-15"
    assert res.phone == "+919900007722"
    assert res.validation_errors == []
