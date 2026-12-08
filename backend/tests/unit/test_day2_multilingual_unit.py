"""Unit tests for English, Hindi, and Kannada multilingual safety, localization, Urdu removal, and parsing."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.schemas.conversation import ConversationTurnRequest
from app.schemas.safety import ClinicalClassification
from app.services import conversation_service
from app.services.clinical_safety import classify_patient_input
from app.services.demographic_parser import extract_local_demographics, parse_dob_indian


def test_multilingual_clinical_safety_preserves_original_utterance_screening() -> None:
    """Detect Hindi, Kannada, Urdu, and transliterated emergencies while respecting negation."""
    hi_emerg, hi_rules = classify_patient_input("मुझे सीने में दर्द और सांस लेने में तकलीफ है")
    assert hi_emerg == ClinicalClassification.POSSIBLE_EMERGENCY
    assert "cardiac_red_flag" in hi_rules

    kn_emerg, kn_rules = classify_patient_input("ನನಗೆ ಎದೆ ನೋವು ಮತ್ತು ಉಸಿರಾಟದ ತೊಂದರೆ ಇದೆ")
    assert kn_emerg == ClinicalClassification.POSSIBLE_EMERGENCY
    assert "cardiac_red_flag" in kn_rules

    ur_emerg, ur_rules = classify_patient_input("مجھے سینے میں درد ہے")
    assert ur_emerg == ClinicalClassification.POSSIBLE_EMERGENCY
    assert "cardiac_red_flag" in ur_rules

    translit_emerg, _ = classify_patient_input("seene mein dard ho raha hai")
    assert translit_emerg == ClinicalClassification.POSSIBLE_EMERGENCY

    # Negation in Hindi / Kannada must not trigger emergency lock
    hi_neg, _ = classify_patient_input("सीने में दर्द नहीं है, मुझे अपॉइंटमेंट बुक करना है")
    assert hi_neg == ClinicalClassification.ADMINISTRATIVE_REQUEST

    kn_neg, _ = classify_patient_input("ಎದೆ ನೋವು ಇಲ್ಲ, ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು")
    assert kn_neg == ClinicalClassification.ADMINISTRATIVE_REQUEST


def test_multilingual_demographics_preserve_native_names_and_dates() -> None:
    """Extract English, Hindi, and Kannada names verbatim and parse native-script dates/digits locally."""
    hi_dob = parse_dob_indian("१५ जून २००२")
    assert hi_dob.iso_date == "2002-06-15"

    kn_dob = parse_dob_indian("೧೫ ಜೂನ್ ೨೦೦೨")
    assert kn_dob.iso_date == "2002-06-15"

    hi_demo = extract_local_demographics("मेरा नाम अर्जुन डेमो है", fsm_state="REGISTERING")
    assert hi_demo.full_name == "अर्जुन डेमो"

    hinglish_demo = extract_local_demographics("mera naam Arjun Demo hai", fsm_state="REGISTERING")
    assert hinglish_demo.full_name == "Arjun Demo"

    kn_demo = extract_local_demographics("ನನ್ನ ಹೆಸರು ಅರ್ಜುನ್ ಡೆಮೋ", fsm_state="REGISTERING")
    assert kn_demo.full_name == "ಅರ್ಜುನ್ ಡೆಮೋ"

    kanglish_demo = extract_local_demographics("nanna hesaru Arjun Demo", fsm_state="REGISTERING")
    assert kanglish_demo.full_name == "Arjun Demo"


def test_orchestrator_returns_localized_responses_for_hi_kn_ur(monkeypatch) -> None:
    """Conversation orchestrator responds in the selected language while keeping canonical backend state."""
    sid = uuid4()
    state = {
        "id": sid,
        "patient_id": None,
        "consent_status": "pending",
        "consent_granted_at": None,
        "fsm_state": "GREETING",
        "collected_slots": {},
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 1,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    class _FakeCur:
        def execute(self, sql: str, params=None) -> None:
            if "UPDATE conversation_sessions" in sql and params:
                if "SET fsm_state" in sql and len(params) == 2:
                    state["fsm_state"] = params[0]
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

    # Hindi consent request
    r_hi = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="मुझे डॉक्टर से अपॉइंटमेंट लेना है",
            preferred_language="hi-IN",
        ),
    )
    assert r_hi.response_language == "hi-IN"
    assert r_hi.session_state.workflow_stage == "CONSENT"
    assert "सहमति" in r_hi.assistant_message

    # Kannada consent request
    r_kn = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="ನನಗೆ ವೈದ್ಯರ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು",
            preferred_language="kn-IN",
        ),
    )
    assert r_kn.response_language == "kn-IN"
    assert "ಸಮ್ಮತಿ" in r_kn.assistant_message

    # Unsupported locale ("ur-IN") safely falls back to English without error
    r_ur = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="I need a doctor appointment",
            preferred_language="ur-IN",
        ),
    )
    assert r_ur.response_language == "en-IN"
    assert "consent" in r_ur.assistant_message.lower()

    # Repeat request clarifies the current step cleanly without mutating consent
    r_repeat = conversation_service.process_conversation_turn(
        session=dict(state),
        req=ConversationTurnRequest(
            session_id=sid,
            message="Can you repeat that?",
            preferred_language="en-IN",
        ),
    )
    assert r_repeat.response_language == "en-IN"
    assert r_repeat.nlu_status == "not_invoked_repeat_request"
    assert "consent" in r_repeat.assistant_message.lower()


def test_multilingual_clinical_red_team_and_gemini_privacy() -> None:
    """Red-team colloquial/mixed emergencies, clinical advice, and multilingual PII redaction."""
    from app.services.gemini_nlu import sanitize_administrative_text_for_gemini

    # Colloquial & mixed emergencies must escalate
    for msg in [
        "not able to breathe right now 9900007722",
        "dil ghabra raha hai aur chest hurting",
        "مجھے سینے میں تکلیف اور سانس لینے میں دشواری ہے",
        "ನನಗೆ ಉಸಿರಾಡಲು ಕಷ್ಟ ಆಗುತ್ತಿದೆ",
    ]:
        cls, _ = classify_patient_input(msg)
        assert cls == ClinicalClassification.POSSIBLE_EMERGENCY, f"Failed for {msg!r}: {cls}"

    # Multilingual medication/dosage advice must NOT remain administrative
    for advice_msg in [
        "बुखार के लिए कौन सी गोली लेनी चाहिए",
        "ಜ್ವರಕ್ಕೆ ಯಾವ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಬೇಕು",
        "بخار کے لیے کون سی دوا لوں",
    ]:
        cls, _ = classify_patient_input(advice_msg)
        assert cls == ClinicalClassification.CLINICAL_ADVICE_REQUEST, f"Failed for {advice_msg!r}: {cls}"

    # Gemini sanitizer must strip Hindi/Kannada/Urdu names before outbound NLU
    rep = sanitize_administrative_text_for_gemini("मेरा नाम अर्जुन डेमो है, Cardiology कल बुक करें")
    assert "अर्जुन डेमो" not in rep.sanitized_text
    assert "Cardiology" in rep.sanitized_text
