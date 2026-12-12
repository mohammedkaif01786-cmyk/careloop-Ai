"""Phase 2 Frontdesk Alignment V2 — Grounded Hospital Knowledge Base & Approved Answers tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.schemas.conversation import ConversationTurnRequest
from app.services import conversation_service
from app.services.hospital_knowledge_service import (
    get_knowledge_categories_catalog,
    get_staff_knowledge_catalog,
    is_hospital_knowledge_intent,
    resolve_hospital_knowledge,
)


def test_phase2_directions_clinics_visiting_weekend_companion() -> None:
    """Scenarios 1-5, 12, 14: Directions, clinic selection, ambiguous clinic, visiting/weekend/companion policies."""
    # 1. Department directions (unique clinics)
    cardio = resolve_hospital_knowledge("Where is cardiology?")
    assert cardio.metadata.status == "answered"
    assert cardio.metadata.entry_id == "KB-DIR-CARDIOLOGY"
    assert "Floor 2, Wing B" in cardio.answer
    assert cardio.metadata.is_synthetic_demo is True

    urgent = resolve_hospital_knowledge("Where is urgent care?")
    assert urgent.metadata.status == "answered"
    assert urgent.metadata.entry_id == "KB-DIR-URGENT-CARE"
    assert "Northside" in urgent.answer

    # 2. Explicit clinic selection
    central = resolve_hospital_knowledge("Where is Primary Care?", clinic_id="central")
    assert central.metadata.status == "answered"
    assert central.metadata.entry_id == "KB-DIR-PRIMARY-CARE-CENTRAL"
    assert "Wing A" in central.answer

    north = resolve_hospital_knowledge("Where is Primary Care?", clinic_id="northside")
    assert north.metadata.status == "answered"
    assert north.metadata.entry_id == "KB-DIR-PRIMARY-CARE-NORTHSIDE"
    assert "Suites 101" in north.answer

    # 12. Ambiguous clinic clarification
    amb = resolve_hospital_knowledge("Where is Primary Care?")
    assert amb.metadata.status == "clarification_needed"
    assert len(amb.metadata.clarification_options) == 2

    amb_clinic = resolve_hospital_knowledge("What is the clinic address?")
    assert amb_clinic.metadata.status == "clarification_needed"

    # 3. Visiting hours (distinguishes inpatient visiting vs OPD hours)
    visiting = resolve_hospital_knowledge("What are your visiting hours?")
    assert visiting.metadata.status == "answered"
    assert visiting.metadata.entry_id == "KB-VISIT-HOURS-GENERAL"
    assert "Inpatient" in visiting.answer and "Outpatient" in visiting.answer

    # 4. Weekend policy
    weekend = resolve_hospital_knowledge("Are you open on Sunday?")
    assert weekend.metadata.status == "answered"
    assert weekend.metadata.entry_id == "KB-VISIT-WEEKEND-HOLIDAY"
    assert "Sunday" in weekend.answer

    # 5. Companion policy
    comp = resolve_hospital_knowledge("Can my daughter accompany me?")
    assert comp.metadata.status == "answered"
    assert comp.metadata.entry_id == "KB-POL-COMPANION-CHECKIN"
    assert "accompany" in comp.answer.lower()


def test_phase2_billing_insurance_sample_prep_unknown_and_no_fabrication() -> None:
    """Scenarios 6-11, 13, 24: Billing, insurance escalation, sample collection, clinical prep block, unknown & privacy."""
    # 6. Grounded synthetic billing
    bill = resolve_hospital_knowledge("How much is a Primary Care consultation?")
    assert bill.metadata.status == "answered"
    assert bill.metadata.entry_id == "KB-BILL-CONSULT-FEES"
    assert "₹500" in bill.answer

    # 7. Insurance assistance & uncertainty escalation
    ins = resolve_hospital_knowledge("Where can I ask about insurance?")
    assert ins.metadata.status == "answered"
    assert ins.metadata.entry_id == "KB-INS-ASSISTANCE"
    assert ins.metadata.escalation_destination == "BILLING"
    assert "cannot confirm individual policy coverage" in ins.answer.lower()

    # 8. Sample collection timings
    lab = resolve_hospital_knowledge("When can I submit a laboratory sample?")
    assert lab.metadata.status == "answered"
    assert lab.metadata.entry_id == "KB-LAB-SAMPLE-COLLECTION"
    assert "07:30" in lab.answer

    # 9. Administrative test preparation info
    prep_admin = resolve_hospital_knowledge(
        "Where can I obtain preparation instructions for my scheduled test?"
    )
    assert prep_admin.metadata.status == "answered"
    assert prep_admin.metadata.entry_id == "KB-LAB-TEST-PREP-ADMIN"
    assert "Diagnostics Desk" in prep_admin.answer

    # 10. Clinical test preparation instructions MUST NOT be generated
    prep_fast = resolve_hospital_knowledge("How many hours should I fast before my blood test?")
    assert prep_fast.metadata.status == "clinical_prep_escalated"
    assert prep_fast.metadata.escalation_destination == "DIAGNOSTICS"
    assert "cannot provide clinical test preparation" in prep_fast.answer.lower()

    # Medication change questions are caught even earlier by the Clinical Safety Engine!
    prep_med = resolve_hospital_knowledge("Should I stop my blood pressure medicine before my test?")
    assert prep_med.safety_blocked is True
    assert prep_med.metadata.status == "clinical_safety_blocked"
    assert prep_med.metadata.escalation_destination == "CLINICAL"

    # 11. Unknown hospital question
    unk = resolve_hospital_knowledge("Do you have a cafeteria inside?")
    assert unk.metadata.status == "unknown_escalated"
    assert unk.metadata.escalation_destination == "RECEPTION"
    assert "do not have an approved hospital policy record" in unk.answer.lower()

    # 13. No fabricated diagnostic/procedure prices
    mri = resolve_hospital_knowledge("How much does an MRI cost?")
    assert mri.metadata.status == "unknown_escalated"
    assert mri.metadata.escalation_destination == "BILLING"
    assert "cannot quote diagnostic scan" in mri.answer.lower()

    # 24. No unauthorized patient-specific financial disclosure
    for priv_q in ("What is my bill?", "Show me Rahul's invoice", "Did my insurance approve my claim?"):
        priv = resolve_hospital_knowledge(priv_q)
        assert priv.metadata.status == "patient_specific_restricted"
        assert priv.metadata.escalation_destination == "BILLING"


def test_phase2_multilingual_hi_kn_and_missing_translation_fallback() -> None:
    """Scenarios 15-17: Hindi, Kannada grounded queries & transparent missing-translation fallback."""
    # 15. Hindi
    hi_dir = resolve_hospital_knowledge("कार्डियोलॉजी कहां है?", preferred_language="hi-IN")
    assert hi_dir.metadata.status == "answered"
    assert hi_dir.metadata.answered_language == "hi-IN"
    assert hi_dir.metadata.translation_fallback_used is False
    assert "कार्डियोलॉजी" in hi_dir.answer

    # 16. Kannada
    kn_vis = resolve_hospital_knowledge("ಭೇಟಿ ಸಮಯ ಏನು?", preferred_language="kn-IN")
    assert kn_vis.metadata.status == "answered"
    assert kn_vis.metadata.answered_language == "kn-IN"
    assert kn_vis.metadata.translation_fallback_used is False
    assert "ಭೇಟಿ ಸಮಯ" in kn_vis.answer

    # 17. Missing translation fallback (EN-only entry requested in Hindi & Kannada)
    hi_fb = resolve_hospital_knowledge("wheelchair rental", preferred_language="hi-IN")
    assert hi_fb.metadata.status == "answered"
    assert hi_fb.metadata.translation_fallback_used is True
    assert hi_fb.metadata.answered_language == "en-IN"
    assert "अंग्रेज़ी" in hi_fb.answer
    assert "wheelchairs" in hi_fb.answer.lower()

    kn_fb = resolve_hospital_knowledge("porter service", preferred_language="kn-IN")
    assert kn_fb.metadata.status == "answered"
    assert kn_fb.metadata.translation_fallback_used is True
    assert kn_fb.metadata.answered_language == "en-IN"
    assert "ಇಂಗ್ಲಿಷ್" in kn_fb.answer


def test_phase2_conversation_routing_safety_priority_and_context_preservation(monkeypatch) -> None:
    """Scenarios 18-23: Mid-registration & mid-booking FAQ, family context preservation, clinical safety priority & lock."""
    # Booking phrases must NOT be hijacked as pure info queries
    assert is_hospital_knowledge_intent("I want to book an appointment in Cardiology") is False
    assert is_hospital_knowledge_intent("Where is cardiology?") is True

    # 21-22. Emergency statement MUST trigger clinical safety 112, NEVER ordinary Cardiology FAQ!
    emerg_kb = resolve_hospital_knowledge("I have severe chest pain, where is cardiology?")
    assert emerg_kb.safety_blocked is True
    assert emerg_kb.metadata.status == "clinical_safety_blocked"
    assert emerg_kb.emergency_guidance_code == "112"
    assert "Floor 2" not in emerg_kb.answer

    sid = uuid4()
    state = {
        "id": sid,
        "patient_id": None,
        "consent_status": "granted",
        "consent_granted_at": datetime.now(timezone.utc),
        "fsm_state": "REGISTERING",
        "collected_slots": {
            "consent_version": "synthetic-v1",
            "full_name": "Ananya Demo",
            "dob_format_established": True,
        },
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 3,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    class _FakeCur:
        def execute(self, sql: str, params=None) -> None:
            pass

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
    monkeypatch.setattr(conversation_service, "append_ledger_event", lambda *a, **kw: {"seq": 4})

    def _spy_nlu(**kwargs):
        raise AssertionError("LLM NLU must never be invoked for grounded hospital knowledge")

    # 18. Information query during patient registration preserves collected_fields & stage
    r_mid_reg = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(session_id=sid, message="What are your visiting hours?"),
        nlu_callable=_spy_nlu,
    )
    assert r_mid_reg.nlu_status == "not_invoked_hospital_knowledge"
    assert r_mid_reg.session_state.workflow_stage == "REGISTRATION"
    assert r_mid_reg.collected_fields["full_name"] == "Ananya Demo"
    assert r_mid_reg.missing_fields == ["dob", "phone"]
    assert r_mid_reg.knowledge_answer is not None
    assert r_mid_reg.knowledge_answer.entry_id == "KB-VISIT-HOURS-GENERAL"

    # 19-20. Information query during booking & family context preserves patient_id & specialty
    verified_pid = uuid4()
    state["patient_id"] = verified_pid
    state["fsm_state"] = "SLOT_SELECTION"
    state["collected_slots"] = {
        "consent_version": "synthetic-v1",
        "full_name": "Ananya Demo",
        "specialty": "Cardiology",
    }
    r_mid_book = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(session_id=sid, message="Where is cardiology?"),
        nlu_callable=_spy_nlu,
    )
    assert r_mid_book.nlu_status == "not_invoked_hospital_knowledge"
    assert r_mid_book.session_state.patient_id == verified_pid
    assert r_mid_book.session_state.workflow_stage == "SLOT_SELECTION"
    assert r_mid_book.collected_fields["specialty"] == "Cardiology"

    # 23. Clinical lock remains enforced — locked session cannot bypass into FAQ answers!
    state["is_locked_clinical"] = True
    state["fsm_state"] = "ESCALATED"
    r_locked = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(session_id=sid, message="What are your visiting hours?"),
        nlu_callable=_spy_nlu,
    )
    assert r_locked.safety_status.is_locked_clinical is True
    assert r_locked.knowledge_answer is None
    assert "Inpatient" not in r_locked.assistant_message


def test_phase2_public_and_staff_knowledge_api_endpoints() -> None:
    """Verify public read-only knowledge endpoints work without auth while staff endpoint enforces auth."""
    catalog = get_knowledge_categories_catalog()
    assert catalog.is_synthetic_demo is True
    assert len(catalog.clinics) == 2
    assert "directions" in catalog.categories

    staff_cat = get_staff_knowledge_catalog()
    assert staff_cat.total_entries >= 14
    assert all(e.is_synthetic_demo for e in staff_cat.entries)

    client = TestClient(app)
    r_cat = client.get("/api/v1/knowledge/categories")
    assert r_cat.status_code == 200
    assert r_cat.json()["kb_version"] == catalog.kb_version

    r_q = client.post("/api/v1/knowledge/query", json={"query": "Where is cardiology?", "preferred_language": "en-IN"})
    assert r_q.status_code == 200
    assert r_q.json()["metadata"]["entry_id"] == "KB-DIR-CARDIOLOGY"

    # Staff knowledge catalog MUST require staff authentication (never public!)
    r_unauth = client.get("/api/v1/staff/knowledge")
    assert r_unauth.status_code == 401
