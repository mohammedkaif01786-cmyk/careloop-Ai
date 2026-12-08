"""Pydantic schemas for proposal-only Gemini NLU structured extraction."""

from typing import Literal, Optional

from pydantic import BaseModel, Field


class ExtractedNLUFields(BaseModel):
    """Structured administrative slots extracted by Gemini (never authoritative until VAE validates)."""

    full_name: Optional[str] = Field(default=None, max_length=120)
    dob: Optional[str] = Field(default=None, max_length=32, description="ISO date YYYY-MM-DD if stated")
    phone: Optional[str] = Field(default=None, max_length=24)
    email: Optional[str] = Field(default=None, max_length=160)
    specialty: Optional[str] = Field(default=None, max_length=80)
    preferred_date_text: Optional[str] = Field(default=None, max_length=64)
    preferred_time_window: Optional[str] = Field(default=None, max_length=64)
    reason: Optional[str] = Field(default=None, max_length=300)
    consent_decision: Optional[Literal["grant", "decline", "withdraw"]] = None


class NLUExtractionPayload(BaseModel):
    """Structured JSON output validated from Gemini API responses."""

    intent: Literal[
        "book_appointment",
        "register_patient",
        "check_availability",
        "provide_consent",
        "clarify",
        "request_human",
        "unknown",
    ]
    extracted_fields: ExtractedNLUFields = Field(default_factory=ExtractedNLUFields)
    clarification_required: bool
    clarification_question: Optional[str] = Field(default=None, max_length=240)
    proposed_next_step: Literal[
        "ask_clarification",
        "check_availability",
        "propose_registration",
        "propose_booking",
        "route_to_human",
    ]


class GeminiNLUResponse(BaseModel):
    """Service wrapper separating proposal extraction from authoritative backend execution."""

    ok: bool
    status: Literal[
        "ok",
        "timeout",
        "invalid_credentials",
        "model_unavailable",
        "quota_exhausted",
        "malformed_response",
        "not_configured",
        "privacy_blocked",
        "error",
    ]
    provider: Literal["openai", "gemini", "deterministic"] = "gemini"
    model_used: str
    proposal: Optional[NLUExtractionPayload] = None
    error_detail: Optional[str] = None
    fallback_message: Optional[str] = None
    latency_ms: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


ProviderNLUResponse = GeminiNLUResponse
