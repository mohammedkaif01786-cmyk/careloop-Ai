"""Proposal-only OpenAI NLU service using direct HTTPX + strict JSON Schema + Pydantic validation.

Architectural boundary:
- Has ZERO direct database access and ZERO authority to confirm appointments or bypass safety rules.
- Uses HTTPX directly (no native C/Rust extension DLL dependency) with strict `json_schema` output.
- Applies pre-call secret & PII redaction via `sanitize_administrative_text_for_gemini`.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.nlu import NLUExtractionPayload, ProviderNLUResponse
from app.services.gemini_nlu import (
    NLU_SYSTEM_INSTRUCTION,
    sanitize_administrative_text_for_gemini,
)

OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
_OPENAI_QUOTA_COOLDOWN_SECONDS = 60.0
_OPENAI_QUOTA_COOLDOWN_UNTIL = 0.0

OPENAI_NLU_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": [
                "book_appointment",
                "register_patient",
                "check_availability",
                "provide_consent",
                "clarify",
                "request_human",
                "unknown",
            ],
        },
        "extracted_fields": {
            "type": "object",
            "properties": {
                "full_name": {"type": ["string", "null"]},
                "dob": {"type": ["string", "null"]},
                "phone": {"type": ["string", "null"]},
                "email": {"type": ["string", "null"]},
                "specialty": {"type": ["string", "null"]},
                "preferred_date_text": {"type": ["string", "null"]},
                "preferred_time_window": {"type": ["string", "null"]},
                "reason": {"type": ["string", "null"]},
                "consent_decision": {"type": ["string", "null"], "enum": ["grant", "decline", "withdraw", None]},
            },
            "required": [
                "full_name",
                "dob",
                "phone",
                "email",
                "specialty",
                "preferred_date_text",
                "preferred_time_window",
                "reason",
                "consent_decision",
            ],
            "additionalProperties": False,
        },
        "clarification_required": {"type": "boolean"},
        "clarification_question": {"type": ["string", "null"]},
        "proposed_next_step": {
            "type": "string",
            "enum": [
                "ask_clarification",
                "check_availability",
                "propose_registration",
                "propose_booking",
                "route_to_human",
            ],
        },
    },
    "required": [
        "intent",
        "extracted_fields",
        "clarification_required",
        "clarification_question",
        "proposed_next_step",
    ],
    "additionalProperties": False,
}


def reset_openai_cooldown_for_tests() -> None:
    """Clear in-process OpenAI quota circuit breaker (test helper only)."""
    global _OPENAI_QUOTA_COOLDOWN_UNTIL
    _OPENAI_QUOTA_COOLDOWN_UNTIL = 0.0


def _classify_http_status(code: int, body_text: str) -> tuple[str, str]:
    upper = body_text.upper()
    if code in {401, 403} or "INVALID_API_KEY" in upper or "AUTHENTICATION" in upper:
        return "invalid_credentials", "OpenAI API credentials were rejected."
    if code == 429 or "INSUFFICIENT_QUOTA" in upper or "RATE_LIMIT" in upper:
        return "quota_exhausted", "OpenAI quota or rate limit reached; continuing deterministically."
    if code in {408, 504}:
        return "timeout", "OpenAI timed out; your session state is preserved."
    if code in {400, 404, 422} and ("MODEL" in upper or "NOT_FOUND" in upper or "DOES NOT EXIST" in upper):
        return "model_unavailable", "Configured OpenAI model is unavailable on this account."
    return "error", f"OpenAI returned upstream error (HTTP {code})."


def extract_administrative_intent_openai(
    *,
    user_text: str,
    fsm_state: str = "GREETING",
    collected_field_names: Optional[List[str]] = None,
    language_code: str = "en-IN",
    model_name: Optional[str] = None,
    timeout_ms: Optional[int] = None,
    http_post: Optional[Any] = None,
) -> ProviderNLUResponse:
    """Invoke OpenAI Chat Completions with strict JSON Schema + Pydantic validation."""
    global _OPENAI_QUOTA_COOLDOWN_UNTIL
    settings = get_settings()
    chosen_model = (model_name or settings.openai_model or "gpt-5-nano").strip()
    eff_timeout_s = max(1.0, (timeout_ms or settings.nlu_timeout_ms) / 1000.0)

    if http_post is None and not settings.is_openai_configured:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="not_configured",
            model_used=chosen_model,
            error_detail="OPENAI_API_KEY is not configured.",
            fallback_message="OpenAI assistant is not configured; using deterministic guidance.",
        )

    bounded_text = " ".join((user_text or "")[:1000].strip().split())
    if not bounded_text:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="malformed_response",
            model_used=chosen_model,
            error_detail="Empty administrative input.",
            fallback_message="Please enter or speak your administrative request.",
        )

    sanitized = sanitize_administrative_text_for_gemini(bounded_text)
    if sanitized.secret_detected:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="privacy_blocked",
            model_used=chosen_model,
            error_detail="Blocked OpenAI call containing secret/token-like content.",
            fallback_message="Sensitive credential-like text was withheld from the external language assistant.",
        )
    if not sanitized.should_invoke_gemini:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="privacy_blocked",
            model_used=chosen_model,
            error_detail=sanitized.blocked_reason or "insufficient_non_pii_content",
            fallback_message="Routine details handled locally without external AI invocation.",
        )

    if http_post is None and time.monotonic() < _OPENAI_QUOTA_COOLDOWN_UNTIL:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="quota_exhausted",
            model_used=chosen_model,
            error_detail="openai_quota_cooldown_active",
            fallback_message="OpenAI quota cooldown active; continuing with deterministic reception guidance.",
        )

    safe_fields = ", ".join(collected_field_names or []) or "none"
    user_prompt = (
        f"Language locale: {language_code}\n"
        f"Current workflow FSM state: {fsm_state}\n"
        f"Already collected non-secret field names (values withheld for privacy): {safe_fields}\n"
        f"Sanitized administrative message: {sanitized.sanitized_text}\n"
        "Respond strictly matching the JSON schema; clarify politely in one sentence when needed."
    )
    payload: Dict[str, Any] = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": NLU_SYSTEM_INSTRUCTION},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "careloop_admin_intent",
                "strict": True,
                "schema": OPENAI_NLU_JSON_SCHEMA,
            },
        },
    }
    if chosen_model.lower().startswith(("gpt-5", "o3", "o4")):
        payload["reasoning_effort"] = settings.openai_reasoning_effort or "minimal"
    else:
        payload["temperature"] = 0.1
        payload["max_tokens"] = 512

    headers = {
        "Authorization": f"Bearer {settings.openai_api_key.strip()}",
        "Content-Type": "application/json",
    }
    post_fn = http_post or httpx.post

    t0 = time.perf_counter()
    try:
        resp = post_fn(
            OPENAI_CHAT_COMPLETIONS_URL,
            headers=headers,
            json=payload,
            timeout=eff_timeout_s,
        )
    except httpx.TimeoutException as exc:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="timeout",
            model_used=chosen_model,
            error_detail=type(exc).__name__,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            fallback_message="Language assistant timed out; your session state is preserved.",
        )
    except Exception as exc:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="error",
            model_used=chosen_model,
            error_detail=type(exc).__name__,
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
            fallback_message="Language assistant temporarily unavailable; continuing deterministically.",
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    if getattr(resp, "status_code", 500) >= 400:
        code = int(resp.status_code)
        err_status, safe_msg = _classify_http_status(code, str(getattr(resp, "text", "")))
        if err_status == "quota_exhausted" and http_post is None:
            _OPENAI_QUOTA_COOLDOWN_UNTIL = time.monotonic() + _OPENAI_QUOTA_COOLDOWN_SECONDS
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status=err_status,  # type: ignore[arg-type]
            model_used=chosen_model,
            error_detail=f"HTTP({code})",
            latency_ms=elapsed_ms,
            fallback_message=safe_msg,
        )

    try:
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        parsed_json = json.loads(content)
        proposal = NLUExtractionPayload.model_validate(parsed_json)
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError, ValidationError) as exc:
        return ProviderNLUResponse(
            ok=False,
            provider="openai",
            status="malformed_response",
            model_used=chosen_model,
            error_detail=type(exc).__name__,
            latency_ms=elapsed_ms,
            fallback_message="Assistant returned an unexpected format; continuing with structured guidance.",
        )

    usage = data.get("usage") or {}
    return ProviderNLUResponse(
        ok=True,
        provider="openai",
        status="ok",
        model_used=str(data.get("model") or chosen_model),
        proposal=proposal,
        latency_ms=elapsed_ms,
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        total_tokens=usage.get("total_tokens"),
    )
