"""Phase 4 Frontdesk Alignment V2 — Authorized Laboratory Report Status unit tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.core.staff_auth import ROLE_PERMISSIONS
from app.schemas.conversation import ConversationTurnRequest
from app.schemas.lab_reports import LabReportItem
from app.services import conversation_service
from app.services.lab_report_service import (
    ALLOWED_LAB_STATUS_TRANSITIONS,
    build_grounded_lab_report_reply,
    is_lab_interpretation_request,
    is_lab_report_intent,
)


def _sample_report(**overrides) -> LabReportItem:
    now = datetime.now(timezone.utc)
    base = dict(
        report_id=uuid4(),
        report_reference="SYN-LAB-2026-0001",
        patient_id=uuid4(),
        clinic_id=uuid4(),
        clinic_name="CareLoop Central Primary & Specialty Clinic",
        test_name="Complete Blood Count (CBC)",
        collected_at_utc=now - timedelta(hours=8),
        collected_at_ist="12-12-2026 09:00 AM IST",
        status="processing",
        expected_available_at_utc=now + timedelta(hours=4),
        expected_available_at_ist="12-12-2026 06:00 PM IST",
        ready_at_utc=None,
        ready_at_ist=None,
        delay_reason=None,
        collection_instructions="Collect printed report at Ground Floor Diagnostics Desk with photo ID.",
        version=1,
        is_synthetic=True,
        updated_at_utc=now,
        updated_at_ist="12-12-2026 01:00 PM IST",
    )
    base.update(overrides)
    return LabReportItem(**base)


def test_phase4_rbac_and_status_transition_matrix() -> None:
    """Verify receptionist is read-only for lab reports while clinician/supervisor can update, and transitions are strict."""
    assert "view_lab_reports" in ROLE_PERMISSIONS["receptionist"]
    assert "update_lab_report_status" not in ROLE_PERMISSIONS["receptionist"]
    assert "update_lab_report_status" in ROLE_PERMISSIONS["clinician"]
    assert "update_lab_report_status" in ROLE_PERMISSIONS["supervisor"]

    assert "ready" in ALLOWED_LAB_STATUS_TRANSITIONS["processing"]
    assert "delayed" in ALLOWED_LAB_STATUS_TRANSITIONS["processing"]
    assert "ready" not in ALLOWED_LAB_STATUS_TRANSITIONS["ordered"]
    assert ALLOWED_LAB_STATUS_TRANSITIONS["ready"] == frozenset()
    assert ALLOWED_LAB_STATUS_TRANSITIONS["cancelled"] == frozenset()


def test_phase4_grounded_multilingual_replies_and_interpretation_refusal() -> None:
    """Verify EN/HI/KN replies, unknown expected timestamp handling, empty reports, and medical interpretation refusal."""
    assert is_lab_report_intent("Is my blood test report ready?") is True
    assert is_lab_report_intent("What is the status of my urine test?") is True
    assert is_lab_report_intent("मेरी ब्लड टेस्ट रिपोर्ट तैयार है?") is True
    assert is_lab_report_intent("ನನ್ನ ರಕ್ತ ಪರೀಕ್ಷಾ ವರದಿ ಸಿದ್ಧವಾಗಿದೆಯೇ?") is True

    # Medical interpretation refusal
    assert is_lab_interpretation_request("Is my HbA1c normal?") is True
    ref_en, act_en = build_grounded_lab_report_reply("Interpret my blood test results", [], preferred_language="en-IN")
    assert act_en == "escalate_clinical_interpretation"
    assert "cannot interpret" in ref_en.lower()

    ref_hi, _ = build_grounded_lab_report_reply("Is my cholesterol normal?", [], preferred_language="hi-IN")
    assert "व्याख्या" in ref_hi

    ref_kn, _ = build_grounded_lab_report_reply("Interpret my lab results", [], preferred_language="kn-IN")
    assert "ವ್ಯಾಖ್ಯಾನಿಸಲು" in ref_kn

    # Unknown expected timestamp must be stated honestly, never invented
    rep_unknown_eta = _sample_report(
        test_name="Lipid Profile Panel",
        status="delayed",
        expected_available_at_utc=None,
        expected_available_at_ist=None,
        delay_reason="Analyzer calibration check",
    )
    msg_unk, _ = build_grounded_lab_report_reply("When will my report be available?", [rep_unknown_eta], preferred_language="en-IN")
    assert "currently unavailable" in msg_unk.lower()
    assert "Analyzer calibration check" in msg_unk

    # Hindi & Kannada ready report formatting
    rep_ready = _sample_report(status="ready", ready_at_ist="12-12-2026 11:30 AM IST")
    msg_hi, _ = build_grounded_lab_report_reply("मेरी ब्लड टेस्ट रिपोर्ट तैयार है?", [rep_ready], preferred_language="hi-IN")
    assert "संग्रह के लिए तैयार" in msg_hi
    msg_kn, _ = build_grounded_lab_report_reply("ನನ್ನ ರಕ್ತ ಪರೀಕ್ಷಾ ವರದಿ ಸಿದ್ಧವಾಗಿದೆಯೇ?", [rep_ready], preferred_language="kn-IN")
    assert "ಸಂಗ್ರಹಕ್ಕೆ ಸಿದ್ಧವಾಗಿದೆ" in msg_kn

    # Unknown / zero reports handled honestly
    msg_none, _ = build_grounded_lab_report_reply("Is my blood test report ready?", [], preferred_language="en-IN")
    assert "could not find" in msg_none.lower()


def test_phase4_conversation_unverified_and_clinical_safety_priority() -> None:
    """Unverified callers must verify before report lookup; interpretation requests refuse safely."""
    sid = uuid4()
    unver_sess = {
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
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    r_unver = conversation_service.process_conversation_turn(
        session=dict(unver_sess),
        req=ConversationTurnRequest(session_id=sid, message="Is my blood test report ready?"),
    )
    assert r_unver.nlu_status == "not_invoked_lab_report_status"
    assert r_unver.permitted_next_action == "verify_patient_before_report_lookup"

    r_interp = conversation_service.process_conversation_turn(
        session=dict(unver_sess),
        req=ConversationTurnRequest(session_id=sid, message="Interpret my blood test results"),
    )
    assert r_interp.permitted_next_action == "escalate_clinical_interpretation"
    assert "cannot interpret" in r_interp.assistant_message.lower()
