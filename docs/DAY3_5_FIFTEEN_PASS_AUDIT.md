# CareLoop AI — Day 3.5 Fifteen-Pass Delta Engineering Audit

**Branch:** `day3.5-intelligence-upgrade` (built cleanly on verified Day 3 `day3-complete-candidate` `c89b0da`)
**Base Audit:** Reuses [DAY3_FIFTEEN_PASS_AUDIT.md](./DAY3_FIFTEEN_PASS_AUDIT.md) without redundant re-audits of unchanged modules.

---

## PASS 1 — Architecture & Provider Abstraction
- **Scope**: `nlu_router.py`, `openai_nlu.py`, `gemini_nlu.py`, `conversation_service.py`, `voice_provider_service.py`, `api/v1/voice.py`.
- **Evidence**: Unit tests (`test_day35_openai_and_smallest_unit.py`), `conversation_service` routing preserving `nlu_callable` hook.
- **Confirmed Defect**: Earlier Day 3 `gemini_nlu` lacked shared multi-provider schema return fields (`provider`, `latency_ms`, `tokens`).
- **Correction**: Extended `ProviderNLUResponse` alias cleanly with optional telemetry while maintaining 100% Day 2 backward compatibility (`nlu_status == "ok"` preserved).

## PASS 2 — Configuration & Git Preservation
- **Scope**: `config.py`, `frontend/vite.config.ts`, `.env`, `.env.example`, Git branches/tags.
- **Evidence**: `envDir: ".."` in `vite.config.ts`, `.gitignore` `.env` check, preserved tags `round2-mvp-candidate`, `round2-mvp-polished-candidate`, `day3-complete-candidate`.
- **Confirmed Defect**: Vite defaulted to `frontend/` so root `.env` `VITE_*` variables were ignored; Python `openai` SDK pulled `jiter` DLL blocked by Windows WDAC/AppLocker.
- **Correction**: Added `envDir: ".."` in `vite.config.ts`; uninstalled `openai`/`jiter` and implemented OpenAI client purely over whitelisted `httpx` + Pydantic.

## PASS 3 — Supabase Authentication
- **Scope**: Genuine GoTrue Password Grant, Refresh, Logout, JWKS, `provision_staff.py`.
- **Evidence**: `verify_phase1_supabase_auth.py` + Chrome Playwright `/staff` real login.
- **Confirmed Defects**: None remaining; `503 supabase_auth_not_configured` resolved upon key configuration and live verified across Receptionist & Supervisor accounts.

## PASS 4 — Staff Authorization & Patient Isolation
- **Scope**: RBAC across 21 `/api/v1/staff/*` routes, disabled staff revocation, direct Supabase REST denial, session token isolation.
- **Evidence**: `verify_phase1_supabase_auth.py` (PostgREST `anon`/`authenticated` writes/reads rejected; disabled user immediately returns `403`).
- **Confirmed Defects**: None (`0`).

## PASS 5 — OpenAI Structured-Output Correctness
- **Scope**: `openai_nlu.py` JSON Schema validation, accessible models probe.
- **Evidence**: Live `/v1/models` returned `['gpt-5-nano', 'text-embedding-3-small', 'text-embedding-ada-002']`; live `gpt-5-nano` (`reasoning_effort="minimal"`) parsed EN/HI/KN with `strict: true` schema (`2.25 s`, `1.73 s`, `1.91 s`).
- **Confirmed Defects**: Without `reasoning_effort="minimal"`, `gpt-5-nano` spent `384` reasoning tokens (`3.62 s`); setting `"minimal"` reduced latency cleanly.

## PASS 6 — Gemini & Deterministic Fallback
- **Scope**: `gemini_nlu.py`, `nlu_router.py`.
- **Evidence**: Live probe showed `gemini-2.5-flash` / `gemini-2.5-flash-lite` return `404` deprecation, `gemini-3.5-flash` returned `503 UNAVAILABLE` / `400`, while `gemini-3.5-flash-lite` succeeded; cross-provider fallback disabled by default so turns degrade cleanly deterministically without double-billing.
- **Correction**: Reordered `STABLE_FLASH_FALLBACKS` in `gemini_nlu.py` to try active `gemini-3.5-flash-lite` before deprecated entries.

## PASS 7 — Smallest.ai Speech Recognition (Pulse STT)
- **Scope**: `voice_provider_service.py::transcribe_smallest_pulse`, `POST /api/v1/voice/stt`.
- **Evidence**: Verified live `HTTP 200` on `en-IN`, `hi-IN` (Devanagari), and `kn-IN` (Kannada) via FastAPI TestClient (`873–2653 ms`), strict `403` before consent grant, and clinical safety screening of transcripts.
- **Remaining Limitations**: Physical browser mic WAV capture remains `PENDING` manual hardware testing.

## PASS 8 — Smallest.ai Speech Synthesis (Lightning v3.1 TTS)
- **Scope**: `voice_provider_service.py::synthesize_smallest_speech_stream`, `POST /api/v1/voice/tts`.
- **Evidence**: Verified legacy `lightning-v2` returns `410`; updated to `lightning-v3.1/get_speech` with multilingual Indian voice `chinmayi` (`HTTP 200` EN/HI/KN `1.21–1.50 s` audio/wav).

## PASS 9 — Voice Lifecycle & Interruption
- **Scope**: `SmallestAudioTtsPlayer`, `PatientPortalPage.tsx`, `VoiceControlsBar.tsx`, `day3_dashboard_and_journey.test.ts`.
- **Evidence**: Unit test proves `stop()` / interrupt aborts `fetch`, revokes object URLs, stops `<audio>`, does not trigger fallback on intentional cancel, and avoids replaying partial clips on mid-playback errors.
- **Confirmed Defects**: Infinite React `useEffect` loop fixed on `StaffDashboardPage.tsx` (caught in Chrome QA).

## PASS 10 — Multilingual & Demographic Accuracy
- **Scope**: EN/HI/KN normalization, native script sanitization.
- **Evidence**: Live tests + `test_day2_multilingual_unit.py` + `test_day2_multilingual_live.py`.
- **Confirmed Defect (Critical — P0)**: `sanitize_administrative_text_for_gemini` checked `[A-Za-z]{2,}` only, blocking ALL pure Hindi and Kannada sentences with `privacy_blocked`.
- **Correction**: Updated regex to count Latin, Devanagari (`\u0900-\u097F`), and Kannada (`\u0C80-\u0CFF`) words; re-verified live OpenAI HI (`1726.6 ms`) & KN (`1905.3 ms`) `ok=True`.

## PASS 11 — Clinical Safety & Protected Confirmation
- **Scope**: `POST /api/v1/voice/stt`, `POST /api/v1/conversation/turn`, explicit token confirmation.
- **Evidence**: Recognized STT audio runs through `classify_patient_input`; locked clinical sessions block new turns/STT (`409`); speech alone never auto-confirms registrations or bookings.

## PASS 12 — Booking Integrity & Autonomous Recovery
- **Scope**: Unchanged VAE & `recovery_worker.py` + integration with Day 3.5 NLU router.
- **Evidence**: Complete deterministic live PostgreSQL integration suite + recovery worker fencing tests.

## PASS 13 — Privacy, Credentials & Credit Control
- **Scope**: `.env` key handling, Vite bundle scan, cooldowns, no double-spend default.
- **Evidence**: Frontend Vite bundle secret scan (`AIza`, `sk-...`, `postgres://`, `service_role`, `OPENAI_API_KEY`, `SMALLEST_API_KEY`) returned `0` matches; `NLU_ALLOW_CROSS_PROVIDER_FALLBACK=false` default prevents unrequested dual-API billing; UUIDs/emails/SYN IDs scrubbed before TTS.

## PASS 14 — Frontend Quality & Performance
- **Scope**: Headless Chrome Playwright QA across `360px`, `768px`, `1280px`, `1440px`; `30` frontend unit tests.
- **Evidence**: `scrollWidth <= innerWidth` across all 4 viewports on `/`, `/staff` login, and `/staff` dashboard; `0` console errors after adding inline SVG favicon; React cancellation loop fixed in `StaffDashboardPage.tsx`.

## PASS 15 — Skeptical CODERED Evaluation
- **Strengths**: End-to-end "No Promise Without Proof" story now spans real multi-provider AI (`gpt-5-nano` / `gemini-3.5-flash-lite` / deterministic), natural Indian voice across EN/HI/KN (`Smallest.ai lightning-v3.1` + `pulse` with clean browser fallback), real Supabase RBAC, autonomous PostgreSQL recovery, and transparent request journey receipts.
- **Remaining Hackathon Demo Risks**: (1) Live Gemini `gemini-3.5-flash` upstream `503` spikes (mitigated cleanly by OpenAI primary + deterministic fallback); (2) Physical microphone ambient noise & echo performance unverified until manual Windows Chrome test; (3) Remote `aws-0-ap-south-1` PostgreSQL RTT (`~170 ms` per query) + external OpenAI/Smallest.ai RTT creates ~`1.5–3 s` multi-step turn latency.
