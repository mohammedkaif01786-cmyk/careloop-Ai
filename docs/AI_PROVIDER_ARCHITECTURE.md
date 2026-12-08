# CareLoop AI — Multi-Provider AI NLU Architecture (`day3.5-intelligence-upgrade`)

**Core Modules:** `backend/app/services/openai_nlu.py`, `backend/app/services/gemini_nlu.py`, `backend/app/services/nlu_router.py`, `backend/app/services/conversation_service.py`, `backend/app/schemas/nlu.py`, `backend/app/core/config.py`

---

## 1. Architectural Boundaries (Verified Action Engine Preserved)

CareLoop AI treats **all** external LLM outputs (OpenAI and Gemini alike) as untrusted proposals:
- Neither OpenAI nor Gemini can execute SQL, confirm appointments, grant consent, override `is_locked_clinical`, skip single-use confirmation tokens, or perform medical triage/diagnosis.
- **Clinical Safety Pre-Screen First**: Original patient utterances always pass `clinical_safety.classify_patient_input` before any privacy sanitization or NLU call.
- **Prompt Injection Defense**: `PROMPT_INJECTION_PATTERN` rejects policy/SQL bypass strings prior to external NLU calls.
- **Routine & Unambiguous Bypass**: Demographic intake (`REGISTERING`/`IDENTIFYING`), unambiguous department/slot selections, consent turns, and `repeat` requests run deterministically locally (`0` LLM tokens, `0` external RTT).

---

## 2. Intelligent Routing Flow (`nlu_router.py`)

```
Patient Utterance -> Clinical Safety Pre-Screen -> Prompt Injection Guard
  -> Local Registration / Deterministic Route?
     |-- YES -> Local Extraction (0 external AI calls)
     |-- NO  -> PII & Secret Sanitizer (`sanitize_administrative_text_for_gemini`)
                |-- Secret detected or empty -> Blocked / Local Fallback
                |-- Clean administrative text -> `route_administrative_nlu`
                       |-- PRIMARY_NLU_PROVIDER="openai" (default: gpt-5-nano, HTTPX strict JSON Schema)
                       |-- PRIMARY_NLU_PROVIDER="gemini" (gemini-3.5-flash / gemini-3.5-flash-lite)
                       |-- PRIMARY_NLU_PROVIDER="deterministic" (local only)
                       '-- On error/timeout/quota -> Deterministic fallback
                           (Cross-provider fallback OFF by default to prevent silent double billing)
```

---

## 3. OpenAI Implementation Details (`openai_nlu.py`)

- **Transport**: Direct `httpx` JSON POST against `https://api.openai.com/v1/chat/completions` (`strict: true` JSON Schema matching `NLUExtractionPayload` + Pydantic validation) — avoids native DLL dependencies blocked by Windows Application Control policies (`jiter`).
- **Configured Model**: Verified account model `gpt-5-nano` (`gpt-5-nano-2025-08-07`) with `reasoning_effort="minimal"` (configurable via `OPENAI_MODEL` and `OPENAI_REASONING_EFFORT`).
- **Context & Privacy**: Receives `language_code`, `fsm_state`, non-PII `collected_field_names` only (never values), and `sanitize_administrative_text_for_gemini` output (supporting Latin, Devanagari `\u0900-\u097F`, and Kannada `\u0C80-\u0CFF` text).
- **Credit & Failure Safety**: Bounded `NLU_TIMEOUT_MS` (default `8000 ms`), zero retries on `401`/`403`/`404`/`429`, 60-second in-memory cooldown on `429` quota exhaustion.
