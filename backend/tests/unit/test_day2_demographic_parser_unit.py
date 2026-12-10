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

    # Ambiguous DD/MM vs MM/DD when both <= 12 and unequal (outside established DD-MM-YYYY context)
    amb = parse_dob_indian("04/07/2002")
    assert amb.iso_date is None
    assert amb.ambiguous is True
    assert amb.error_reason == "ambiguous_date"

    # Inside established DD-MM-YYYY context: failed reported dates and alphabetic/space equivalents resolve cleanly
    assert parse_dob_indian("05-06-2007", assume_dmy=True).iso_date == "2007-06-05"
    assert parse_dob_indian("05/06/2007", assume_dmy=True).iso_date == "2007-06-05"
    assert parse_dob_indian("05 06 2007", assume_dmy=True).iso_date == "2007-06-05"
    assert parse_dob_indian("5 June 2007").iso_date == "2007-06-05"
    assert parse_dob_indian("5th of June 2007").iso_date == "2007-06-05"
    assert parse_dob_indian("5 Jun 2007").iso_date == "2007-06-05"
    assert parse_dob_indian("fifth June two thousand seven").iso_date == "2007-06-05"
    assert parse_dob_indian("2007-06-05").iso_date == "2007-06-05"

    assert parse_dob_indian("08-04-2003", assume_dmy=True).iso_date == "2003-04-08"
    assert parse_dob_indian("08/04/2003", assume_dmy=True).iso_date == "2003-04-08"
    assert parse_dob_indian("08 04 2003", assume_dmy=True).iso_date == "2003-04-08"
    assert parse_dob_indian("8 April 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("8th April 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("8th of April 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("8 Apr 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("eighth April two thousand three").iso_date == "2003-04-08"
    assert parse_dob_indian("2003-04-08").iso_date == "2003-04-08"
    assert parse_dob_indian("29-02-2004", assume_dmy=True).iso_date == "2004-02-29"

    # Conflicting multiple dates remain ambiguous even inside DD-MM-YYYY context
    multi = parse_dob_indian("05-06-2007 or 08-04-2003", assume_dmy=True)
    assert multi.iso_date is None and multi.ambiguous is True

    # Invalid calendar dates, missing years, future dates, and invalid leap years must be rejected
    for bad in ["31/02/2002", "2002-02-30", "29/02/2001", "29-02-2001", "06/15/2002", "2099-01-01", "05-06-2099", "1850-01-01", "05-06", "8 April", "05-06-07"]:
        parsed = parse_dob_indian(bad, assume_dmy=True)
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
                self._one = dict(active_ref["state"])
            elif "UPDATE conversation_sessions" in sql:
                import json

                if _params and len(_params) >= 2 and "collected_slots" in sql:
                    active_ref["state"]["fsm_state"] = _params[0]
                    active_ref["state"]["collected_slots"] = json.loads(_params[1])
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
            active_ref["state"]["last_checkpoint_seq"] += 1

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

    # Turn 1: Unestablished DD-MM-YYYY format context preserves ambiguity clarification on "04/07/2002"
    r_pre = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="My name is Rohan Synthetic"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r_pre.nlu_status == "not_invoked_local_registration"
    assert r_pre.collected_fields["full_name"] == "Rohan Synthetic"
    assert "full_name" not in r_pre.assistant_message
    assert "dob" not in r_pre.assistant_message
    assert "date of birth" in r_pre.assistant_message.lower()
    assert "DD-MM-YYYY" in r_pre.assistant_message

    # Turn 2: Now DD-MM-YYYY is explicitly established; "05-06-2007" resolves immediately as 2007-06-05!
    r2 = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="05-06-2007"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r2.collected_fields["full_name"] == "Rohan Synthetic"
    assert r2.collected_fields["dob"] == "2007-06-05"
    assert r2.missing_fields == ["phone"]
    assert "dob_format_established" not in r2.collected_fields

    # Turn 3: Invalid phone + valid Indian DOB "08-04-2003" updates/retains DOB cleanly and rejects only bad phone
    r3 = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="08-04-2003 phone 123"),
        nlu_callable=_spy_nlu,
    )
    assert len(gemini_calls) == 0
    assert r3.collected_fields["full_name"] == "Rohan Synthetic"
    assert r3.collected_fields["dob"] == "2003-04-08"
    assert "phone" not in r3.collected_fields
    assert "+91" in r3.assistant_message
    assert "date of birth" not in r3.assistant_message.lower()

    # Turn 4: Missing-year DOB attempt does not erase prior valid DOB and does not falsely blame phone
    r_bad_year = conversation_service.process_conversation_turn(
        session=dict(fake_state),
        req=ConversationTurnRequest(session_id=sid, message="05-06"),
        nlu_callable=_spy_nlu,
    )
    assert r_bad_year.collected_fields["dob"] == "2003-04-08"
    assert "4-digit year" in r_bad_year.assistant_message

    # Turn 5: Ambiguous numeric DOB outside established context (IDENTIFYING before DD-MM-YYYY prompt) asks clarification
    fresh_ident = dict(
        fake_state,
        fsm_state="IDENTIFYING",
        collected_slots={"consent_version": "synthetic-v1", "full_name": "Rohan Synthetic"},
    )
    active_ref["state"] = fresh_ident
    r_amb = conversation_service.process_conversation_turn(
        session=dict(fresh_ident),
        req=ConversationTurnRequest(session_id=sid, message="04/07/2002"),
        nlu_callable=_spy_nlu,
    )
    assert "dob" not in r_amb.collected_fields
    assert "DD-MM-YYYY" in r_amb.assistant_message

    # Turn 6: Unconsented session still blocks demographics before extraction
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

    # Hindi & Kannada date expressions with numeric & native month forms
    assert parse_dob_indian("8 अप्रैल 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("०५-०६-२००७", assume_dmy=True).iso_date == "2007-06-05"
    assert parse_dob_indian("8 ಏಪ್ರಿಲ್ 2003").iso_date == "2003-04-08"
    assert parse_dob_indian("8ನೇ ಏಪ್ರಿಲ್ 2003").iso_date == "2003-04-08"

    # TTS natural month pronunciation across English, Hindi, and Kannada
    from app.services.voice_provider_service import format_dates_for_tts

    assert format_dates_for_tts("DOB 05-06-2007 confirmed.", "en-IN") == "DOB 5 June 2007 confirmed."
    assert format_dates_for_tts("जन्म तिथि 08-04-2003 है।", "hi-IN") == "जन्म तिथि 8 अप्रैल 2003 है।"
    assert format_dates_for_tts("ದಿನಾಂಕ 2003-04-08 ಆಗಿದೆ.", "kn-IN") == "ದಿನಾಂಕ 8 ಏಪ್ರಿಲ್ 2003 ಆಗಿದೆ."


def test_compact_spoken_dob_disambiguation_and_hindi_clarification(monkeypatch) -> None:
    """Compact STT digits (e.g. '562007') clarify DD-MM-YYYY without phone confusion or silent guessing."""
    # Exact 8-digit compact Indian date (DDMMYYYY) resolves cleanly when DD-MM-YYYY context is established
    parsed_8 = parse_dob_indian("05062007", assume_dmy=True)
    assert parsed_8.iso_date == "2007-06-05"
    assert parsed_8.ambiguous is False

    # 6-digit compact STT drop ('562007') suggests 05-06-2007 for explicit confirmation, never guessing silently
    parsed_6 = parse_dob_indian("562007", assume_dmy=True)
    assert parsed_6.iso_date is None
    assert parsed_6.ambiguous is True
    assert parsed_6.error_reason == "confirm_compact_date"
    assert parsed_6.suggestions == ["05-06-2007"]

    # 7-digit compact string ('1122003') lists unambiguous possible valid dates cleanly
    parsed_7 = parse_dob_indian("1122003", assume_dmy=True)
    assert parsed_7.iso_date is None
    assert parsed_7.ambiguous is True
    assert parsed_7.error_reason == "ambiguous_compact_date"
    assert parsed_7.suggestions == ["01-12-2003", "11-02-2003"]

    # In conversation flow, Hindi turn receiving '562007' after asking DOB retains full_name & replies in Hindi
    sid = uuid4()
    state = {
        "id": sid,
        "patient_id": None,
        "consent_status": "granted",
        "consent_granted_at": datetime.now(timezone.utc),
        "fsm_state": "REGISTERING",
        "collected_slots": {
            "consent_version": "synthetic-v1",
            "full_name": "अर्जुन शर्मा",
            "dob_format_established": True,
        },
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 2,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    class _FakeCur:
        def execute(self, sql: str, params=None) -> None:
            if "UPDATE conversation_sessions" in sql:
                state["last_checkpoint_seq"] += 1

        def fetchone(self):
            return dict(state)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCur()

        def commit(self):
            pass

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db():
        yield _FakeConn()

    monkeypatch.setattr(conversation_service, "get_db_connection", _fake_db)
    monkeypatch.setattr(conversation_service, "_refresh_session_row", lambda _sid: dict(state))
    monkeypatch.setattr(conversation_service, "append_ledger_event", lambda *a, **kw: 1)

    res = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(session_id=sid, message="562007", preferred_language="hi-IN"),
    )
    assert res.response_language == "hi-IN"
    assert res.collected_fields["full_name"] == "अर्जुन शर्मा"
    assert "dob" not in res.collected_fields
    assert "05-06-2007" in res.assistant_message
    assert "562007" in res.assistant_message
    assert "फ़ोन" not in res.assistant_message
    assert "सिंथेटिक" not in res.assistant_message and "synthetic" not in res.assistant_message.lower()
