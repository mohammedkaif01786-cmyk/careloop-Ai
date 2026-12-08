# CareLoop AI — Voice Provider Integration (`Smallest.ai` + Browser Web Speech)

**Core Modules:** `backend/app/services/voice_provider_service.py`, `backend/app/api/v1/voice.py`, `frontend/src/api/client.ts`, `frontend/src/utils/voiceController.ts`, `frontend/src/components/VoiceControlsBar.tsx`, `frontend/src/pages/PatientPortalPage.tsx`

---

## 1. Account Capabilities Verified Live (`api.smallest.ai/waves/v1`)

Smallest.ai credentials were probed and verified live against official Waves v1 endpoints:
- **Deprecated Legacy Endpoints Avoided**: `lightning-v2` and `lightning-large` return `HTTP 410 MODEL_DEPRECATED`.
- **Verified Text-to-Speech (TTS)**: `POST /waves/v1/lightning-v3.1/get_speech` (`24000 Hz`, `audio/wav`, `230` voices cataloged).
  - Configured natural Indian voice (`chinmayi`, female Indian accent supporting `english`, `hindi`, and `kannada`) verified `HTTP 200` across `en-IN`, `hi-IN`, and `kn-IN`.
- **Verified Speech-to-Text (STT)**: `POST /waves/v1/pulse/get_text?model=pulse&language=<en|hi|kn>` verified `HTTP 200` across `en-IN`, `hi-IN` (Devanagari output), and `kn-IN` (Kannada output).

---

## 2. Backend-Only Secret Boundary & Endpoints (`/api/v1/voice/*`)

`SMALLEST_API_KEY` is never placed in `VITE_*` variables or frontend JS bundles. All Smallest.ai calls traverse FastAPI:
1. **`GET /api/v1/voice/capabilities`**: Public read-only status (`smallest_tts_available`, `smallest_stt_available`, configured voices per locale, `cooldown_active`).
2. **`POST /api/v1/voice/tts`**: Session-authenticated (`X-Session-Token`), strips UUIDs/emails/synthetic IDs before external synthesis, streams `audio/wav` cleanly, and opens a 60s circuit breaker on `401`/`402`/`403`/`429` returning `503` for immediate browser `speechSynthesis` fallback.
3. **`POST /api/v1/voice/stt`**: Session-authenticated AND strictly consent-gated (**returns `403 consent_required_for_external_audio` if `consent_status != 'granted'`** and `409 clinical_lock_active` if locked), accepts <=2 MB WAV clips, and passes transcripts through `classify_patient_input` clinical safety pre-screening immediately.

---

## 3. Frontend Lifecycle (`SmallestAudioTtsPlayer` + Fallback)

- `SmallestAudioTtsPlayer` uses `AbortController` fetch cancellation, single-active `<audio>` stream ownership, automatic object-URL cleanup, and `stopMicBeforeSpeak` invocation to prevent microphone echo/self-recognition.
- **Partial-Playback Guard**: If an upstream TTS request fails *before* playback starts, CareLoop falls back automatically to Browser `speechSynthesis` with a clear UI notice; if playback already started, interrupting errors stop cleanly without replaying the entire reply from scratch.
- **Physical Hardware Note**: Real Windows microphone-to-speaker audio quality, barge-in sensitivity, and live acoustic room testing remain **`PENDING`** manual hardware acceptance ([MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md)).
