"""Proposal-only Gemini API NLU service.

Architectural boundary:
- Has ZERO direct database access (never imports psycopg or app.core.database).
- Has ZERO authority to confirm appointments or bypass Clinical Safety / Verified Action Engine.
- Only parses sanitized administrative requests into validated Pydantic NLU proposals.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, List, Optional

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.nlu import GeminiNLUResponse, NLUExtractionPayload

STABLE_FLASH_FALLBACKS: List[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
]

MIN_SERVER_DEADLINE_MS = 10000
DEFAULT_TIMEOUT_MS = 10000
_QUOTA_COOLDOWN_SECONDS = 60.0
_QUOTA_COOLDOWN_UNTIL = 0.0


@lru_cache(maxsize=4)
def _get_cached_genai_client(api_key: str, timeout_ms: int) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=genai_types.HttpOptions(
            timeout=timeout_ms,
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )

_SECRET_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("db_url", re.compile(r"postgres(?:ql)?://[^\s]+", re.IGNORECASE)),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{10,}\b")),
    ("api_secret_key", re.compile(r"\bsk-[0-9A-Za-z\-_]{10,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b")),
    (
        "credential_assignment",
        re.compile(
            r"\b(?:session_token|x-session-token|confirmation_token|api_key|gemini_api_key|database_url|password|secret)\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
    ),
    ("opaque_token", re.compile(r"\b(?=[A-Za-z0-9_-]{24,}\b)(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_-]{24,}\b")),
]

_PII_PATTERNS: List[tuple[str, str, re.Pattern[str]]] = [
    ("email", "[REDACTED_EMAIL]", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone", "[REDACTED_PHONE]", re.compile(r"(?<!\w)(?:\+?\d[\d\s\-()]{7,18}\d)\b")),
    (
        "date_or_dob",
        "[REDACTED_DATE]",
        re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b"),
    ),
    (
        "patient_name",
        "[REDACTED_NAME]",
        re.compile(
            r"(?:\b(?:my\s+(?:full\s+)?name\s+is|full\s+name\s*[:=]\s*|patient\s+name\s*[:=]\s*|"
            r"i\s+am|call\s+me)\s+[A-Za-z][A-Za-z\s\-'.]{1,60}?"
            r"(?=\s*(?:,|;|\.|dob\b|date\s+of\s+birth\b|born\b|phone\b|email\b|and\b|for\b|to\b|want\b|would\b|need\b|$))|"
            r"(?:मेरा\s+(?:पूरा\s+)?नाम|ನನ್ನ\s+(?:ಪೂರ್ಣ\s+)?ಹೆಸರು|میرا\s+(?:پورا\s+)?نام)\s*[^\d,;|\n.]{2,60})",
            re.IGNORECASE,
        ),
    ),
    ("patient_identifier", "[REDACTED_ID]", re.compile(r"\b(?:MRN|SYN)\s*[-:#]?\s*[A-Za-z0-9]{4,}\b", re.IGNORECASE)),
]

_FILLER_WORDS = {
    "dob",
    "date",
    "of",
    "birth",
    "born",
    "on",
    "phone",
    "number",
    "email",
    "name",
    "full",
    "my",
    "is",
    "and",
    "for",
    "the",
    "a",
    "an",
}


@dataclass
class SanitizationReport:
    """Result of deterministic pre-Gemini privacy & credential sanitization."""

    sanitized_text: str
    redacted_categories: List[str] = field(default_factory=list)
    secret_detected: bool = False
    should_invoke_gemini: bool = True
    blocked_reason: Optional[str] = None


def sanitize_administrative_text_for_gemini(user_text: str) -> SanitizationReport:
    """Best-effort defense-in-depth sanitizer removing secrets and demographic PII before Gemini calls.

    Note: Regex/heuristic filtering reduces accidental transmission of structured tokens and obvious
    demographics, but is not claimed to provide complete privacy guarantees on arbitrary free text.
    Routine demographic intake must stay local without invoking Gemini.
    """
    working = " ".join((user_text or "")[:1000].strip().split())
    if not working:
        return SanitizationReport(
            sanitized_text="",
            should_invoke_gemini=False,
            blocked_reason="empty_input",
        )

    categories: List[str] = []
    secret_detected = False

    for label, pattern in _SECRET_PATTERNS:
        if pattern.search(working):
            secret_detected = True
            categories.append(label)
            working = pattern.sub("[REDACTED_SECRET]", working)

    for label, replacement, pattern in _PII_PATTERNS:
        if pattern.search(working):
            categories.append(label)
            working = pattern.sub(replacement, working)

    # Check if any non-placeholder administrative content actually remains (Latin, Devanagari, or Kannada).
    without_tags = re.sub(r"\[REDACTED_[A-Z_]+\]", " ", working)
    alpha_words = [
        w.lower()
        for w in re.findall(r"(?:[A-Za-z]{2,}|[\u0900-\u097F]{2,}|[\u0C80-\u0CFF]{2,})", without_tags)
    ]
    substantive_words = [w for w in alpha_words if w not in _FILLER_WORDS]

    if secret_detected:
        return SanitizationReport(
            sanitized_text=working,
            redacted_categories=categories,
            secret_detected=True,
            should_invoke_gemini=False,
            blocked_reason="sensitive_secret_detected",
        )

    if len(substantive_words) < 2:
        return SanitizationReport(
            sanitized_text=working,
            redacted_categories=categories,
            secret_detected=False,
            should_invoke_gemini=False,
            blocked_reason="no_administrative_content_after_redaction",
        )

    return SanitizationReport(
        sanitized_text=working,
        redacted_categories=categories,
        secret_detected=False,
        should_invoke_gemini=True,
    )

NLU_SYSTEM_INSTRUCTION = (
    "You are an untrusted administrative slot-extraction helper for CareLoop AI, a demonstration "
    "hospital receptionist. Extract structured JSON matching the provided schema.\n"
    "Rules:\n"
    "1. You do NOT have database access and CANNOT confirm, book, reschedule, or cancel appointments.\n"
    "2. Never provide medical advice, diagnosis, or dosage recommendations.\n"
    "3. If required details for booking or registration are missing (such as specialty, patient identity, "
    "or specific date/time), set clarification_required=true and ask one concise administrative question.\n"
    "4. Map 'tomorrow' or relative dates into preferred_date_text verbatim without inventing exact slots."
)


def _normalize_model_id(name: str) -> str:
    return name.removeprefix("models/").strip()


def select_supported_flash_model(
    configured_model: str,
    available_models: List[Any],
) -> Optional[str]:
    """Verify configured model supports generateContent, or select a stable Flash/Flash-Lite model."""
    supported: set[str] = set()
    for m in available_models:
        actions = getattr(m, "supported_actions", None) or []
        if "generateContent" in actions:
            supported.add(_normalize_model_id(getattr(m, "name", "")))

    target = _normalize_model_id(configured_model)
    if target in supported:
        return target

    for candidate in STABLE_FLASH_FALLBACKS:
        if candidate in supported:
            return candidate
    return None


def _classify_api_error(exc: genai_errors.APIError) -> tuple[str, str]:
    """Map google-genai APIError cleanly without exposing secrets."""
    code = getattr(exc, "code", None)
    msg = str(exc)
    upper = msg.upper()

    if code in {401, 403} or "API_KEY_INVALID" in upper or "API KEY NOT VALID" in upper or "PERMISSION_DENIED" in upper:
        return "invalid_credentials", "Gemini API credentials were rejected."
    if code == 429 or "RESOURCE_EXHAUSTED" in upper or "QUOTA" in upper:
        return "quota_exhausted", "Gemini API quota exhausted; please try again later or continue manually."
    if code == 504 or "DEADLINE_EXCEEDED" in upper or "TIMEOUT" in upper:
        return "timeout", "The language assistant timed out. Your session state is preserved; please retry."
    if code in {404, 503} or "NOT_FOUND" in upper or "NOT SUPPORTED" in upper or "UNAVAILABLE" in upper:
        return "model_unavailable", "Configured Gemini model is unavailable or unsupported."
    return "error", f"Gemini API returned an upstream error (code={code})."


def _build_thinking_config(model_id: str) -> Optional[genai_types.ThinkingConfig]:
    """Keep NLU structured extraction low-latency by minimizing/disabling model thinking."""
    normalized = _normalize_model_id(model_id).lower()
    if normalized.startswith("gemini-3"):
        return genai_types.ThinkingConfig(thinking_level="MINIMAL")
    if normalized.startswith("gemini-2.5"):
        return genai_types.ThinkingConfig(thinking_budget=0)
    return None


def _invoke_model_once(
    active_client: genai.Client,
    model_id: str,
    prompt: str,
    timeout_ms: int,
) -> Any:
    return active_client.models.generate_content(
        model=model_id,
        contents=prompt,
        config=genai_types.GenerateContentConfig(
            system_instruction=NLU_SYSTEM_INSTRUCTION,
            response_mime_type="application/json",
            response_schema=NLUExtractionPayload,
            temperature=0.1,
            max_output_tokens=1024,
            thinking_config=_build_thinking_config(model_id),
            http_options=genai_types.HttpOptions(
                timeout=timeout_ms,
                retry_options=genai_types.HttpRetryOptions(attempts=1),
            ),
        ),
    )


def extract_administrative_intent(
    *,
    user_text: str,
    fsm_state: str = "GREETING",
    client: Optional[genai.Client] = None,
    model_name: Optional[str] = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> GeminiNLUResponse:
    """Invoke Gemini structured JSON extraction with graceful failure handling and zero DB authority."""
    global _QUOTA_COOLDOWN_UNTIL
    settings = get_settings()
    chosen_model = _normalize_model_id(model_name or settings.gemini_model)

    if client is None and not settings.is_gemini_configured:
        return GeminiNLUResponse(
            ok=False,
            status="not_configured",
            model_used=chosen_model,
            error_detail="GEMINI_API_KEY is not configured.",
            fallback_message="Natural-language assistant is not configured; please use structured controls.",
        )

    bounded_text = " ".join((user_text or "")[:1000].strip().split())
    if not bounded_text:
        return GeminiNLUResponse(
            ok=False,
            status="malformed_response",
            model_used=chosen_model,
            error_detail="Empty administrative input.",
            fallback_message="Please enter or speak your administrative request.",
        )

    sanitized = sanitize_administrative_text_for_gemini(bounded_text)
    if sanitized.secret_detected:
        return GeminiNLUResponse(
            ok=False,
            status="privacy_blocked",
            model_used=chosen_model,
            error_detail="Blocked Gemini invocation containing secret/token-like content.",
            fallback_message="Sensitive token or credential-like text was withheld from the external language assistant.",
        )
    if not sanitized.should_invoke_gemini:
        return GeminiNLUResponse(
            ok=False,
            status="privacy_blocked",
            model_used=chosen_model,
            error_detail="No non-demographic administrative text remaining after local sanitization.",
            fallback_message="Handled locally without sending personal details to the language assistant.",
        )

    if client is None and time.monotonic() < _QUOTA_COOLDOWN_UNTIL:
        return GeminiNLUResponse(
            ok=False,
            status="quota_exhausted",
            model_used=chosen_model,
            error_detail="Local 60s quota cooldown active after prior HTTP 429.",
            fallback_message="Using fast local receptionist routing while Gemini quota recovers.",
        )

    started_at = time.monotonic()
    overall_budget_ms = max(1000, int(timeout_ms))
    server_deadline_ms = max(MIN_SERVER_DEADLINE_MS, overall_budget_ms)
    active_client = client or _get_cached_genai_client(settings.gemini_api_key.strip(), server_deadline_ms)

    prompt = f"Current workflow state: {fsm_state}\nPatient administrative message: {sanitized.sanitized_text}"

    try:
        response = _invoke_model_once(active_client, chosen_model, prompt, server_deadline_ms)
    except TimeoutError as exc:
        return GeminiNLUResponse(
            ok=False,
            status="timeout",
            model_used=chosen_model,
            error_detail=type(exc).__name__,
            fallback_message="The language assistant timed out. Your session state is preserved; please retry.",
        )
    except genai_errors.APIError as exc:
        status_code, safe_msg = _classify_api_error(exc)
        err_code = getattr(exc, "code", None)
        if status_code == "quota_exhausted" and client is None:
            _QUOTA_COOLDOWN_UNTIL = time.monotonic() + _QUOTA_COOLDOWN_SECONDS
        # Never retry invalid_credentials (401/403) or quota_exhausted (429).
        # Only fall back once if model_unavailable (404/503), no custom model override was given,
        # and overall request budget still has time remaining.
        elapsed_ms = (time.monotonic() - started_at) * 1000.0
        if status_code == "model_unavailable" and model_name is None and elapsed_ms < (overall_budget_ms * 0.6):
            fallback_model = next((m for m in STABLE_FLASH_FALLBACKS if m != chosen_model), None)
            if fallback_model:
                try:
                    response = _invoke_model_once(active_client, fallback_model, prompt, server_deadline_ms)
                    chosen_model = fallback_model
                except genai_errors.APIError as fb_exc:
                    fb_status, fb_msg = _classify_api_error(fb_exc)
                    return GeminiNLUResponse(
                        ok=False,
                        status=fb_status,  # type: ignore[arg-type]
                        model_used=fallback_model,
                        error_detail=f"APIError({getattr(fb_exc, 'code', None)})",
                        fallback_message=fb_msg,
                    )
                except Exception as fb_exc:
                    return GeminiNLUResponse(
                        ok=False,
                        status="error",
                        model_used=fallback_model,
                        error_detail=type(fb_exc).__name__,
                        fallback_message="Language assistant temporarily unavailable; please continue with structured options.",
                    )
            else:
                return GeminiNLUResponse(
                    ok=False,
                    status=status_code,  # type: ignore[arg-type]
                    model_used=chosen_model,
                    error_detail=f"APIError({getattr(exc, 'code', None)})",
                    fallback_message=safe_msg,
                )
        else:
            return GeminiNLUResponse(
                ok=False,
                status=status_code,  # type: ignore[arg-type]
                model_used=chosen_model,
                error_detail=f"APIError({getattr(exc, 'code', None)})",
                fallback_message=safe_msg,
            )
    except Exception as exc:
        exc_name = type(exc).__name__
        if "timeout" in exc_name.lower() or "timed out" in str(exc).lower():
            return GeminiNLUResponse(
                ok=False,
                status="timeout",
                model_used=chosen_model,
                error_detail=exc_name,
                fallback_message="The language assistant timed out. Your session state is preserved; please retry.",
            )
        return GeminiNLUResponse(
            ok=False,
            status="error",
            model_used=chosen_model,
            error_detail=exc_name,
            fallback_message="Language assistant temporarily unavailable; please continue with structured options.",
        )

    raw_text = getattr(response, "text", None)
    if not raw_text or not str(raw_text).strip():
        return GeminiNLUResponse(
            ok=False,
            status="malformed_response",
            model_used=chosen_model,
            error_detail="Empty response text from Gemini.",
            fallback_message="Could not understand the assistant response; please rephrase or use structured options.",
        )

    try:
        parsed_json = json.loads(raw_text)
        proposal = NLUExtractionPayload.model_validate(parsed_json)
    except (json.JSONDecodeError, ValidationError) as exc:
        return GeminiNLUResponse(
            ok=False,
            status="malformed_response",
            model_used=chosen_model,
            error_detail=type(exc).__name__,
            fallback_message="Assistant returned an unexpected format; your session is preserved. Please clarify.",
        )

    return GeminiNLUResponse(
        ok=True,
        status="ok",
        model_used=chosen_model,
        proposal=proposal,
    )
