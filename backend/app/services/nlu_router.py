"""Intelligent Multi-Provider Administrative NLU Router (OpenAI, Gemini, Deterministic Fallback).

Routing policy:
1. Clinical safety pre-screen and prompt-injection checks run BEFORE reaching this router.
2. Deterministic registration and obvious slot/department turns bypass paid NLU cleanly.
3. Complex permitted utterances invoke ONLY ONE configured primary provider (`openai` or `gemini`)
   within a strict timeout and cooldown budget—never calling both paid APIs per turn.
4. Cross-provider fallback is disabled by default (`NLU_ALLOW_CROSS_PROVIDER_FALLBACK=false`) to
   prevent silent paid credit exhaustion; deterministic fallback preserves workflow reliability.
"""

from __future__ import annotations

from typing import List, Optional

from app.core.config import get_settings
from app.schemas.nlu import ProviderNLUResponse
from app.services.gemini_nlu import extract_administrative_intent as extract_gemini_intent
from app.services.openai_nlu import extract_administrative_intent_openai


def route_administrative_nlu(
    *,
    user_text: str,
    fsm_state: str = "GREETING",
    collected_field_names: Optional[List[str]] = None,
    language_code: str = "en-IN",
    primary_provider: Optional[str] = None,
    allow_cross_provider_fallback: Optional[bool] = None,
) -> ProviderNLUResponse:
    """Route a sanitized administrative turn to the configured single provider with safe fallback."""
    settings = get_settings()
    chosen = (primary_provider or settings.primary_nlu_provider or "openai").strip().lower()
    cross_fb = (
        settings.nlu_allow_cross_provider_fallback
        if allow_cross_provider_fallback is None
        else allow_cross_provider_fallback
    )

    if chosen in {"deterministic", "none"}:
        return ProviderNLUResponse(
            ok=False,
            provider="deterministic",
            status="not_configured",
            model_used="deterministic",
            error_detail="primary_provider_deterministic",
            fallback_message="Using deterministic local administrative intake.",
        )

    def _call_openai() -> ProviderNLUResponse:
        return extract_administrative_intent_openai(
            user_text=user_text,
            fsm_state=fsm_state,
            collected_field_names=collected_field_names,
            language_code=language_code,
        )

    def _call_gemini() -> ProviderNLUResponse:
        res = extract_gemini_intent(user_text=user_text, fsm_state=fsm_state)
        res.provider = "gemini"
        return res

    if chosen in {"gemini", "gemini_only"}:
        res = _call_gemini()
        if res.ok or not cross_fb or chosen == "gemini_only":
            return res
        if settings.is_openai_configured and res.status not in {"privacy_blocked", "malformed_response"}:
            return _call_openai()
        return res

    # Default / "openai" / "openai_only"
    if settings.is_openai_configured:
        res = _call_openai()
        if res.ok or not cross_fb or chosen == "openai_only":
            return res
        if settings.is_gemini_configured and res.status not in {"privacy_blocked", "malformed_response"}:
            return _call_gemini()
        return res

    # If OpenAI key isn't configured and mode isn't locked to openai_only, try Gemini if configured
    if chosen != "openai_only" and settings.is_gemini_configured:
        return _call_gemini()

    return ProviderNLUResponse(
        ok=False,
        provider="deterministic",
        status="not_configured",
        model_used="deterministic",
        error_detail="no_ai_provider_configured",
        fallback_message="External language providers are not configured; continuing deterministically.",
    )
