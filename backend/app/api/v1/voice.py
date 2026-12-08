"""Authenticated voice intelligence endpoints (Smallest.ai Waves TTS & Pulse STT proxy)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.security import validate_session_ownership
from app.services.clinical_safety import classify_patient_input
from app.services.voice_provider_service import (
    get_voice_capabilities,
    synthesize_smallest_speech_stream,
    transcribe_smallest_pulse,
)

router = APIRouter(prefix="/voice", tags=["voice"])


class VoiceTtsRequest(BaseModel):
    session_id: UUID
    text: str = Field(min_length=1, max_length=1000)
    locale: Literal["en-IN", "hi-IN", "kn-IN"] = "en-IN"
    speed: float = Field(default=1.0, ge=0.75, le=1.35)


class VoiceSttResponse(BaseModel):
    transcript: str
    language: str
    provider: str
    model: str
    latency_ms: float
    safety_classification: str
    requires_emergency_112: bool


@router.get("/capabilities")
def voice_capabilities_endpoint():
    """Return safe public capability flags and configured regional voices (never exposes API keys)."""
    return get_voice_capabilities()


@router.post("/tts")
def synthesize_voice_endpoint(
    payload: VoiceTtsRequest,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
):
    """Stream natural TTS audio via Smallest.ai backend proxy for an authenticated session."""
    validate_session_ownership(payload.session_id, x_session_token)
    stream_iter, meta_headers = synthesize_smallest_speech_stream(
        text=payload.text,
        locale=payload.locale,
        speed=payload.speed,
    )
    return StreamingResponse(stream_iter, media_type="audio/wav", headers=meta_headers)


@router.post("/stt", response_model=VoiceSttResponse)
async def transcribe_voice_endpoint(
    request: Request,
    session_id: UUID = Query(...),
    locale: Literal["en-IN", "hi-IN", "kn-IN"] = Query(default="en-IN"),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
):
    """Transcribe consent-granted audio via Smallest.ai Pulse and pre-screen with Clinical Safety Engine."""
    session = validate_session_ownership(session_id, x_session_token)
    if session.get("consent_status") != "granted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "consent_required_for_external_audio",
                "message": "Explicit consent must be granted before transmitting voice audio to external speech services.",
            },
        )
    if session.get("is_locked_clinical"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "clinical_lock_active",
                "message": "Session is locked for safety/emergency guidance (call 112 in an emergency).",
            },
        )

    audio_bytes = await request.body()
    content_type = request.headers.get("content-type", "audio/wav")
    stt_res = transcribe_smallest_pulse(
        audio_bytes=audio_bytes,
        locale=locale,
        content_type=content_type,
    )
    classification, _ = classify_patient_input(stt_res["transcript"] or "")
    return VoiceSttResponse(
        **stt_res,
        safety_classification=classification.value,
        requires_emergency_112=(classification.value == "possible_emergency"),
    )
