"""Unit tests for proposal-only Gemini NLU isolation, model selection, and failure handling."""

import ast
from pathlib import Path
from types import SimpleNamespace

from google.genai import errors as genai_errors

from app.schemas.nlu import NLUExtractionPayload
from app.services import gemini_nlu
from app.services.gemini_nlu import extract_administrative_intent, select_supported_flash_model


class _FakeModels:
    def __init__(self, behavior):
        self.behavior = behavior
        self.calls = 0

    def generate_content(self, **_kwargs):
        self.calls += 1
        return self.behavior()


class _FakeClient:
    def __init__(self, behavior):
        self.models = _FakeModels(behavior)


def test_gemini_nlu_has_no_direct_database_or_booking_authority() -> None:
    """Requirement #8: Gemini NLU service must never import DB drivers or booking/VAE mutators."""
    tree = ast.parse(Path(gemini_nlu.__file__).read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)

    for mod in imported:
        for forbidden in ["psycopg", "app.core.database", "booking_service", "patient_service", "verified_actions"]:
            assert forbidden not in mod, f"Forbidden import {mod} found in gemini_nlu.py"


def test_model_selection_prefers_configured_or_stable_flash_fallback() -> None:
    """Requirement #3 & #4: Select configured model if supported, else stable Flash/Flash-Lite."""
    available = [
        SimpleNamespace(name="models/gemini-2.5-flash-lite", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/gemini-3.5-flash-lite", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/embedding-001", supported_actions=["embedContent"]),
    ]
    assert select_supported_flash_model("gemini-3.5-flash-lite", available) == "gemini-3.5-flash-lite"
    assert select_supported_flash_model("nonexistent-model", available) == "gemini-3.5-flash-lite"


def test_graceful_handling_of_timeout_credentials_model_quota_and_malformed() -> None:
    """Requirement #7: Handle timeouts, 401/403, 404, 429, and malformed JSON without retries."""
    # 1. Timeout
    c_to = _FakeClient(lambda: (_ for _ in ()).throw(TimeoutError("Read timed out")))
    r_to = extract_administrative_intent(user_text="Book appointment tomorrow", client=c_to, model_name="gemini-3.5-flash-lite")
    assert r_to.ok is False and r_to.status == "timeout"

    # 2. Invalid credentials (single attempt, no retry)
    def _auth_err():
        raise genai_errors.APIError(401, {"error": {"status": "UNAUTHENTICATED", "message": "API key not valid"}})

    c_auth = _FakeClient(_auth_err)
    r_auth = extract_administrative_intent(user_text="Book appointment", client=c_auth, model_name="gemini-3.5-flash-lite")
    assert r_auth.ok is False and r_auth.status == "invalid_credentials"
    assert c_auth.models.calls == 1

    # 3. Unavailable model (404)
    def _model_err():
        raise genai_errors.APIError(404, {"error": {"status": "NOT_FOUND", "message": "Model not found"}})

    c_mod = _FakeClient(_model_err)
    r_mod = extract_administrative_intent(user_text="Book appointment", client=c_mod, model_name="bad-model")
    assert r_mod.ok is False and r_mod.status == "model_unavailable"

    # 4. Quota exhaustion (429, single attempt, no retry)
    def _quota_err():
        raise genai_errors.APIError(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}})

    c_q = _FakeClient(_quota_err)
    r_q = extract_administrative_intent(user_text="Book appointment", client=c_q, model_name="gemini-3.5-flash-lite")
    assert r_q.ok is False and r_q.status == "quota_exhausted"
    assert c_q.models.calls == 1

    # 5a. Malformed non-JSON
    c_bad_json = _FakeClient(lambda: SimpleNamespace(text="{not valid json"))
    r_bad_json = extract_administrative_intent(user_text="Book appointment", client=c_bad_json, model_name="gemini-3.5-flash-lite")
    assert r_bad_json.ok is False and r_bad_json.status == "malformed_response"

    # 5b. Schema mismatch JSON
    c_bad_schema = _FakeClient(lambda: SimpleNamespace(text='{"intent":"confirm_booking"}'))
    r_bad_schema = extract_administrative_intent(user_text="Book appointment", client=c_bad_schema, model_name="gemini-3.5-flash-lite")
    assert r_bad_schema.ok is False and r_bad_schema.status == "malformed_response"

    # 6. Valid structured proposal
    valid_payload = NLUExtractionPayload(
        intent="book_appointment",
        extracted_fields={"preferred_date_text": "tomorrow"},
        clarification_required=True,
        clarification_question="Which department or specialty would you like?",
        proposed_next_step="ask_clarification",
    )
    c_ok = _FakeClient(lambda: SimpleNamespace(text=valid_payload.model_dump_json()))
    r_ok = extract_administrative_intent(user_text="I want to book an appointment tomorrow.", client=c_ok, model_name="gemini-3.5-flash")
    assert r_ok.ok is True and r_ok.status == "ok"
    assert r_ok.proposal is not None and r_ok.proposal.intent == "book_appointment"

    # 7. Configured model unavailable (503) triggers single Flash fallback cleanly
    calls: list[str] = []

    class _FallbackModels:
        def generate_content(self, **kwargs):
            calls.append(kwargs["model"])
            if len(calls) == 1:
                raise genai_errors.APIError(503, {"error": {"status": "UNAVAILABLE", "message": "Overloaded"}})
            return SimpleNamespace(text=valid_payload.model_dump_json())

    r_fb = extract_administrative_intent(
        user_text="I want to book an appointment tomorrow.",
        client=SimpleNamespace(models=_FallbackModels()),
    )
    assert r_fb.ok is True
    assert len(calls) == 2


def test_gemini_enforces_minimum_10s_server_deadline_with_bounded_budget() -> None:
    """Gemini server deadline must be >= 10s so Google API never rejects 6s with 400 INVALID_ARGUMENT."""
    assert gemini_nlu.MIN_SERVER_DEADLINE_MS >= 10000
    assert gemini_nlu.DEFAULT_TIMEOUT_MS >= 10000

    seen_deadlines: list[int] = []
    valid_payload = NLUExtractionPayload(
        intent="book_appointment",
        extracted_fields={"specialty": "Cardiology"},
        clarification_required=False,
        proposed_next_step="check_availability",
    )

    class _DeadlineSpyModels:
        def generate_content(self, **kwargs):
            seen_deadlines.append(int(kwargs["config"].http_options.timeout))
            return SimpleNamespace(text=valid_payload.model_dump_json())

    res = extract_administrative_intent(
        user_text="I want to book Cardiology tomorrow",
        client=SimpleNamespace(models=_DeadlineSpyModels()),
        timeout_ms=6000,
    )
    assert res.ok is True
    assert seen_deadlines == [10000]
