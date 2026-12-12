"""Phase 1 Frontdesk Alignment V2 — Voice accuracy, demographic extraction, memory & confirmation tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.conversation import ConversationTurnRequest, StructuredRegistrationInput
from app.schemas.patients import NormalizedPatientSummary, PatientRegisterProposeResponse
from app.services import conversation_service
from app.services.demographic_parser import extract_local_demographics, parse_dob_indian
from app.services.patient_service import normalize_synthetic_phone


def test_phase1_phone_punctuation_groupings_spoken_and_rejection() -> None:
    """Scenarios 1-7: Trailing punctuation, flexible groupings, spoken/mixed/EN-HI-KN, strict rejection & clinical guard."""
    # Trailing sentence punctuation & flexible groupings (4+3+3, 2+2+2+2+2, 1+1..., +91)
    for raw in (
        "9900007722.",
        "9900007722,",
        "9900007722!",
        "9900 007 722",
        "99 00 00 77 22",
        "9 9 0 0 0 0 7 7 2 2",
        "+91 99000-07722.",
        "my number is 9900 007 722.",
    ):
        ext = extract_local_demographics(raw, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.phone == "+919900007722", f"Failed for {raw!r}: {ext}"
        assert ext.validation_errors == []

    # Spoken English, double/triple, mixed numeric+spoken, Hindi, Kannada, Unicode
    spoken_cases = [
        ("nine nine zero zero zero zero seven seven two two.", "+919900007722"),
        ("double nine double zero double zero double seven double two", "+919900007722"),
        ("triple nine zero zero zero seven seven two two", "+919990007722"),
        ("99 zero zero 00 77 two two", "+919900007722"),
        ("नौ नौ शून्य शून्य शून्य शून्य सात सात दो दो", "+919900007722"),
        ("ಒಂಬತ್ತು ಒಂಬತ್ತು ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು ಏಳು ಎರಡು ಎರಡು", "+919900007722"),
        ("९९०० ००७ ७२२.", "+919900007722"),
        ("೯೯೦೦ ೦೦೭ ೭೨೨.", "+919900007722"),
    ]
    for raw, expected in spoken_cases:
        ext = extract_local_demographics(raw, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.phone == expected, f"Failed for {raw!r}: {ext}"
        assert ext.validation_errors == []

    # Strict rejection of invalid / incomplete / 11-digit / non-Indian bare numbers (NEVER silently truncate!)
    for bad in ("990000772", "99000077221", "+9199000077221", "1234567890", "5123456789"):
        with pytest.raises(HTTPException):
            normalize_synthetic_phone(bad)
        ext = extract_local_demographics(bad, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.phone is None, f"Should not accept invalid phone {bad!r}"
        assert "phone" in ext.validation_errors, f"Should flag invalid phone for {bad!r}"

    # Clinical statement guard: never extract phone numbers from clinical vitals/symptoms
    for clinical in (
        "My BP is 120/80 and pulse is 98",
        "My blood sugar is 250 mg/dl today",
    ):
        ext = extract_local_demographics(clinical, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.phone is None
        assert "phone" not in ext.validation_errors


def test_phase1_name_extraction_clauses_conjunctions_and_preservation() -> None:
    """Scenarios 8-10: Strip trailing clauses, clarify incomplete conjunctions, preserve legitimate names."""
    clause_cases = [
        ("My name is Ananya Sharma and I want an appointment", "Ananya Sharma"),
        ("I am Rohan Rao please", "Rohan Rao"),
        ("My name is Priya Nair for cardiology", "Priya Nair"),
        ("This is A. K. Verma, thank you", "A. K. Verma"),
        ("My name is Mary-Anne O'Connor and I need to see a doctor", "Mary-Anne O'Connor"),
        ("My name is Sri Lakshmi Narayana Rao.", "Sri Lakshmi Narayana Rao"),
        ("मेरा नाम प्रिया शर्मा है और मुझे अपॉइंटमेंट चाहिए", "प्रिया शर्मा"),
        ("ನನ್ನ ಹೆಸರು ಪ್ರಿಯಾ ಶರ್ಮಾ ಮತ್ತು ನನಗೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು", "ಪ್ರಿಯಾ ಶರ್ಮಾ"),
    ]
    for raw, expected in clause_cases:
        ext = extract_local_demographics(raw, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.full_name == expected, f"Failed for {raw!r}: got {ext.full_name!r}"
        assert "full_name" not in ext.validation_errors

    # Incomplete trailing conjunction must trigger clarification, never corrupt the name
    for incomplete in ("My name is Maya and", "मेरा नाम प्रिया और"):
        ext = extract_local_demographics(incomplete, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.full_name is None
        assert "full_name" in ext.validation_errors


def test_phase1_dob_dotted_leap_future_and_conflicting() -> None:
    """Scenarios 11-12: Dotted DD.MM.YYYY, leap years, future dates, impossible dates, conflicting dates."""
    assert parse_dob_indian("05.06.2007", assume_dmy=True).iso_date == "2007-06-05"
    assert parse_dob_indian("29-02-2000", assume_dmy=True).iso_date == "2000-02-29"
    assert parse_dob_indian("29-02-2003", assume_dmy=True).iso_date is None
    assert parse_dob_indian("32-01-2000", assume_dmy=True).iso_date is None
    assert parse_dob_indian("01-01-2099", assume_dmy=True).iso_date is None

    conflicting = parse_dob_indian("05-06-2007 or 06-05-2007", assume_dmy=True)
    assert conflicting.iso_date is None
    assert conflicting.ambiguous is True


def test_phase1_turn1_dmy_memory_confirmation_invalidation_and_isolation(monkeypatch) -> None:
    """Scenarios 11, 14-19: Turn-1 REGISTERING DD-MM-YYYY, stale token invalidation on edit, context isolation."""
    sid = uuid4()
    invalidated_queries: list[str] = []
    proposed_payloads: list[dict] = []

    state = {
        "id": sid,
        "patient_id": None,
        "consent_status": "granted",
        "consent_granted_at": datetime.now(timezone.utc),
        "fsm_state": "REGISTERING",
        "collected_slots": {"consent_version": "synthetic-v1"},
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 1,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    class _FakeCur:
        def execute(self, sql: str, params=None) -> None:
            if "UPDATE verified_actions" in sql and "details_updated" in sql:
                invalidated_queries.append(sql)
            elif "UPDATE conversation_sessions" in sql and params:
                import json

                state["fsm_state"] = params[0]
                state["collected_slots"] = json.loads(params[1])
                if len(params) >= 3 and params[2] is True:
                    state["pending_action"] = None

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
            state["last_checkpoint_seq"] += 1

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db():
        yield _FakeConn()

    def _fake_propose(session_row, req):
        proposed_payloads.append(req.model_dump(mode="json"))
        token = f"tok-{len(proposed_payloads)}"
        op_id = uuid4()
        state["fsm_state"] = "CONFIRMING_REGISTRATION"
        state["pending_action"] = {"operation_id": str(op_id), "action_type": "register_patient"}
        return PatientRegisterProposeResponse(
            operation_id=op_id,
            status="awaiting_confirmation",
            confirmation_token=token,
            confirmation_prompt=f"Confirm {req.full_name} {req.dob} {req.phone}",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            patient_summary=NormalizedPatientSummary(
                full_name=req.full_name,
                dob=req.dob,
                phone_e164=req.phone,
                email=req.email,
                preferred_channel=req.preferred_channel,
            ),
        )

    monkeypatch.setattr(conversation_service, "get_db_connection", _fake_db)
    monkeypatch.setattr(conversation_service, "_refresh_session_row", lambda _sid: dict(state))
    monkeypatch.setattr(conversation_service, "append_ledger_event", lambda *a, **kw: {"seq": state["last_checkpoint_seq"] + 1})
    monkeypatch.setattr(conversation_service, "propose_patient_registration", _fake_propose)

    # Turn 1 in REGISTERING (before dob_format_established was ever saved!): combined input with DD-MM-YYYY + trailing period
    r1 = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="My name is Priya Nair and I want an appointment, DOB 05-06-2007, phone 9900 007 722.",
        ),
    )
    assert r1.session_state.workflow_stage == "REGISTRATION_CONFIRMATION"
    assert r1.collected_fields["full_name"] == "Priya Nair"
    assert r1.collected_fields["dob"] == "2007-06-05"
    assert r1.collected_fields["phone"] == "+919900007722"
    assert r1.pending_confirmation is not None
    first_token = r1.pending_confirmation.confirmation_token
    assert first_token == "tok-1"

    # Explicit confirmation safeguard: spoken/typed "yes" alone cannot commit
    r_yes = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(session_id=sid, message="yes"),
    )
    assert r_yes.permitted_next_action == "confirm_with_token"
    assert r_yes.nlu_status == "not_invoked_confirmation_token_required"

    # Editing pending details while in CONFIRMING_REGISTRATION invalidates stale token & issues fresh token
    r_edit = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="Update details",
            registration_data=StructuredRegistrationInput(
                full_name="Priya Nair",
                dob="08-04-2003",
                phone="9876543210",
            ),
        ),
    )
    assert len(invalidated_queries) == 1
    assert r_edit.session_state.workflow_stage == "REGISTRATION_CONFIRMATION"
    assert r_edit.collected_fields["dob"] == "2003-04-08"
    assert r_edit.collected_fields["phone"] == "+919876543210"
    assert r_edit.pending_confirmation is not None
    assert r_edit.pending_confirmation.confirmation_token == "tok-2"
    assert r_edit.pending_confirmation.confirmation_token != first_token

    # Invalid edit while in CONFIRMING_REGISTRATION invalidates stale token and stays in REGISTRATION (does NOT re-propose!)
    r_bad_edit = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="phone 123",
        ),
    )
    assert len(invalidated_queries) == 2
    assert r_bad_edit.session_state.workflow_stage == "REGISTRATION"
    assert r_bad_edit.pending_confirmation is None
    assert len(proposed_payloads) == 2

    # Context isolation: once patient_id is verified, demographic text cannot overwrite verified patient slots
    state["patient_id"] = uuid4()
    state["fsm_state"] = "SLOT_SELECTION"
    state["collected_slots"] = {
        "consent_version": "synthetic-v1",
        "full_name": "Priya Nair",
        "dob": "2003-04-08",
        "phone": "+919876543210",
    }
    r_iso = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="My name is Someone Else, phone 9900007722",
        ),
    )
    assert r_iso.collected_fields["full_name"] == "Priya Nair"
    assert r_iso.collected_fields["phone"] == "+919876543210"


def test_stabilization_combined_bare_name_and_dob_registration() -> None:
    """Stabilization fix: accept combined Name + DOB (with or without labels/conjunctions) and bare names."""
    combined_cases = [
        ("Aarav Sharma 05-06-2007", "Aarav Sharma", "2007-06-05", None),
        ("Aarav Sharma, 05-06-2007", "Aarav Sharma", "2007-06-05", None),
        ("Aarav Sharma 14/05/1994", "Aarav Sharma", "1994-05-14", None),
        ("Aarav Sharma 14 May 1994", "Aarav Sharma", "1994-05-14", None),
        ("Aarav Sharma May 14, 1994", "Aarav Sharma", "1994-05-14", None),
        ("Aarav Sharma 05.06.2007", "Aarav Sharma", "2007-06-05", None),
        ("My name is Aarav Sharma and 05-06-2007", "Aarav Sharma", "2007-06-05", None),
        ("Aarav Sharma, 05-06-2007, 9876543210", "Aarav Sharma", "2007-06-05", "+919876543210"),
        ("Aarav Sharma", "Aarav Sharma", None, None),
    ]
    for raw, exp_name, exp_dob, exp_phone in combined_cases:
        ext = extract_local_demographics(raw, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.full_name == exp_name, f"Name mismatch for {raw!r}: {ext}"
        assert ext.dob == exp_dob, f"DOB mismatch for {raw!r}: {ext}"
        assert ext.phone == exp_phone, f"Phone mismatch for {raw!r}: {ext}"
        assert ext.validation_errors == [], f"Unexpected errors for {raw!r}: {ext.validation_errors}"

    # Non-name utterances must never be misclassified as a patient name
    for non_name in ("Hello", "Yes", "Cardiology", "I want to book an appointment", "help"):
        ext = extract_local_demographics(non_name, fsm_state="REGISTERING", assume_dmy=True)
        assert ext.full_name is None, f"Should not extract name from {non_name!r}: got {ext.full_name!r}"
