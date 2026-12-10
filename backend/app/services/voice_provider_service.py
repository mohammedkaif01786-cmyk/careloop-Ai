"""Smallest.ai Waves Voice Intelligence backend service (TTS lightning-v3.1 & STT pulse).

Security & Reliability Boundaries:
- `SMALLEST_API_KEY` stays strictly server-side; never returned in responses or exposed to Vite bundles.
- External audio upload (STT) strictly enforces active session ownership AND consent_status == 'granted'.
- Bounded timeouts and 60s quota/auth circuit breaker prevent stalling turns; failures degrade
  cleanly to browser Web Speech API / speechSynthesis fallback.
- Never synthesizes unverified booking confirmations from speculative text.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterator, Optional

import httpx
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.services.localization import normalize_language_code

_SMALLEST_COOLDOWN_UNTIL = 0.0
_SMALLEST_COOLDOWN_SECONDS = 60.0

_TTS_STRIP_PATTERNS = [
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE), "reference ID"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "your email"),
    (re.compile(r"\bSYN[-_][A-Z0-9]+\b", re.IGNORECASE), "synthetic ID"),
]

SMALLEST_LANG_MAP = {
    "en-IN": "en",
    "hi-IN": "hi",
    "kn-IN": "kn",
}

_TTS_MONTH_NAMES: Dict[str, tuple[str, ...]] = {
    "en": (
        "", "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
    "hi": (
        "", "जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून",
        "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
    ),
    "kn": (
        "", "ಜನವರಿ", "ಫೆಬ್ರವರಿ", "ಮಾರ್ಚ್", "ಏಪ್ರಿಲ್", "ಮೇ", "ಜೂನ್",
        "ಜುಲೈ", "ಆಗಸ್ಟ್", "ಸೆಪ್ಟೆಂಬರ್", "ಅಕ್ಟೋಬರ್", "ನವೆಂಬರ್", "ಡಿಸೆಂಬರ್",
    ),
}
_TTS_ISO_DATE_RE = re.compile(r"\b((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})\b")
_TTS_DMY_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-]((?:19|20)\d{2})(?!\d)")


def format_dates_for_tts(text: str, locale: str = "en-IN") -> str:
    """Convert DD-MM-YYYY / DD/MM/YYYY / YYYY-MM-DD tokens to natural month-name pronunciation for TTS."""
    if not text:
        return text
    lang = SMALLEST_LANG_MAP.get(normalize_language_code(locale), "en")
    months = _TTS_MONTH_NAMES.get(lang, _TTS_MONTH_NAMES["en"])

    def _iso_repl(match: re.Match[str]) -> str:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{day} {months[month]} {year}"
        return match.group(0)

    def _dmy_repl(match: re.Match[str]) -> str:
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{day} {months[month]} {year}"
        return match.group(0)

    out = _TTS_ISO_DATE_RE.sub(_iso_repl, text)
    return _TTS_DMY_DATE_RE.sub(_dmy_repl, out)


def reset_smallest_cooldown_for_tests() -> None:
    """Clear Smallest.ai circuit breaker cooldown in tests."""
    global _SMALLEST_COOLDOWN_UNTIL
    _SMALLEST_COOLDOWN_UNTIL = 0.0


def sanitize_text_for_tts(text: str) -> str:
    """Strip long UUIDs, raw emails, and synthetic IDs before external TTS synthesis."""
    cleaned = " ".join((text or "").strip().split())
    for pat, repl in _TTS_STRIP_PATTERNS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned[:900]


def get_voice_capabilities() -> Dict[str, Any]:
    """Return safe runtime capability metadata (never exposing API keys)."""
    s = get_settings()
    smallest_ready = s.is_smallest_configured and time.monotonic() >= _SMALLEST_COOLDOWN_UNTIL
    return {
        "smallest_configured": s.is_smallest_configured,
        "smallest_tts_available": smallest_ready,
        "smallest_stt_available": smallest_ready,
        "tts_model": s.smallest_tts_model,
        "stt_model": s.smallest_stt_model,
        "supported_languages": ["en-IN", "hi-IN", "kn-IN"],
        "voices": {
            "en-IN": s.smallest_tts_voice_en,
            "hi-IN": s.smallest_tts_voice_hi,
            "kn-IN": s.smallest_tts_voice_kn,
        },
        "stt_requires_consent": True,
        "fallback_provider": "browser_web_speech",
        "cooldown_active": time.monotonic() < _SMALLEST_COOLDOWN_UNTIL,
    }


def _select_voice_for_locale(locale: str) -> tuple[str, str]:
    s = get_settings()
    norm = normalize_language_code(locale)
    lang = SMALLEST_LANG_MAP.get(norm, "en")
    if norm == "hi-IN":
        return lang, s.smallest_tts_voice_hi.strip() or "chinmayi"
    if norm == "kn-IN":
        return lang, s.smallest_tts_voice_kn.strip() or "chinmayi"
    return lang, s.smallest_tts_voice_en.strip() or "chinmayi"


def _handle_smallest_http_error(resp_status: int, detail: str = "") -> HTTPException:
    global _SMALLEST_COOLDOWN_UNTIL
    if resp_status in {401, 402, 403, 429}:
        _SMALLEST_COOLDOWN_UNTIL = time.monotonic() + _SMALLEST_COOLDOWN_SECONDS
    if resp_status in {401, 403}:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_auth_rejected", "message": "Voice provider credentials were rejected; falling back to browser voice."},
        )
    if resp_status in {402, 429}:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_quota_exhausted", "message": "Voice provider credits or rate limit reached; using browser fallback."},
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"error": "smallest_upstream_error", "message": f"Voice synthesis error (HTTP {resp_status}); using browser fallback."},
    )


def synthesize_smallest_speech_stream(
    *,
    text: str,
    locale: str = "en-IN",
    speed: float = 1.0,
) -> tuple[Iterator[bytes], Dict[str, str]]:
    """Request streaming WAV audio from Smallest.ai Waves API (`lightning-v3.1`)."""
    s = get_settings()
    if not s.is_smallest_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_not_configured", "message": "Smallest.ai key not configured; use browser speech."},
        )
    if time.monotonic() < _SMALLEST_COOLDOWN_UNTIL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_cooldown_active", "message": "Smallest.ai temporarily paused; use browser speech."},
        )

    safe_text = format_dates_for_tts(sanitize_text_for_tts(text), locale=locale)
    if not safe_text:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"error": "empty_tts_text"})

    lang, voice_id = _select_voice_for_locale(locale)
    base = s.smallest_base_url.strip().rstrip("/")
    model_slug = (s.smallest_tts_model or "lightning-v3.1").strip()
    url = f"{base}/{model_slug}/get_speech"
    clamped_speed = max(0.75, min(1.35, float(speed)))
    payload = {
        "text": safe_text,
        "voice_id": voice_id,
        "language": lang,
        "sample_rate": 24000,
        "output_format": "wav",
        "speed": clamped_speed,
    }
    headers = {
        "Authorization": f"Bearer {s.smallest_api_key.strip()}",
        "Content-Type": "application/json",
    }
    timeout_s = max(2.0, s.smallest_timeout_ms / 1000.0)

    client = httpx.Client(timeout=timeout_s)
    req = client.build_request("POST", url, headers=headers, json=payload)
    try:
        resp = client.send(req, stream=True)
    except httpx.HTTPError as exc:
        client.close()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_unreachable", "message": f"Voice service unreachable ({type(exc).__name__})."},
        ) from exc

    if resp.status_code >= 400:
        err_text = resp.read().decode("utf-8", errors="ignore")[:200]
        code = resp.status_code
        resp.close()
        client.close()
        raise _handle_smallest_http_error(code, err_text)

    def _iter_chunks() -> Iterator[bytes]:
        try:
            for chunk in resp.iter_bytes(chunk_size=4096):
                if chunk:
                    yield chunk
        finally:
            resp.close()
            client.close()

    meta_headers = {
        "X-Voice-Provider": "smallest_ai",
        "X-Voice-Model": model_slug,
        "X-Voice-Id": voice_id,
        "X-Voice-Language": lang,
    }
    return _iter_chunks(), meta_headers


def transcribe_smallest_pulse(
    *,
    audio_bytes: bytes,
    locale: str = "en-IN",
    content_type: str = "audio/wav",
    http_post: Optional[Any] = None,
) -> Dict[str, Any]:
    """Transcribe consent-authorized WAV audio via Smallest.ai Pulse STT."""
    s = get_settings()
    if http_post is None and not s.is_smallest_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_not_configured", "message": "Smallest.ai key not configured; use browser speech."},
        )
    if http_post is None and time.monotonic() < _SMALLEST_COOLDOWN_UNTIL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_cooldown_active", "message": "Smallest.ai temporarily paused; use browser speech."},
        )
    if not audio_bytes or len(audio_bytes) < 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "empty_audio", "message": "Audio recording was too short or empty."},
        )
    if len(audio_bytes) > 2 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={"error": "audio_too_large", "message": "Audio clip exceeds 2 MB limit."},
        )

    norm = normalize_language_code(locale)
    lang = SMALLEST_LANG_MAP.get(norm, "en")
    base = s.smallest_base_url.strip().rstrip("/")
    stt_model = (s.smallest_stt_model or "pulse").strip()
    url = f"{base}/pulse/get_text?model={stt_model}&language={lang}"
    headers = {
        "Authorization": f"Bearer {s.smallest_api_key.strip()}",
        "Content-Type": content_type if content_type.startswith("audio/") else "audio/wav",
    }
    timeout_s = max(2.0, s.smallest_timeout_ms / 1000.0)
    post_fn = http_post or httpx.post

    t0 = time.perf_counter()
    try:
        resp = post_fn(url, headers=headers, content=audio_bytes, timeout=timeout_s)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "smallest_stt_unreachable", "message": f"Speech recognition unreachable ({type(exc).__name__})."},
        ) from exc

    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    if getattr(resp, "status_code", 500) >= 400:
        raise _handle_smallest_http_error(int(resp.status_code), str(getattr(resp, "text", ""))[:200])

    data = resp.json()
    transcript = str(data.get("transcription") or data.get("text") or "").strip()
    return {
        "transcript": transcript,
        "language": norm,
        "provider": "smallest_ai",
        "model": stt_model,
        "latency_ms": latency_ms,
    }
