# CareLoop AI — Day 3.5 Master Intelligence Upgrade Report

**Branch:** `day3.5-intelligence-upgrade` (branched from verified `day3-complete-candidate` `c89b0da`)
**Target Tag:** `day3.5-intelligence-candidate`
**Product Principle:** *NO PROMISE WITHOUT PROOF*

---

## 1. Executive Summary & Verification Matrix

Following verified completion of all remaining Day 3 technical closure gates (genuine Supabase GoTrue authentication for Receptionist & Supervisor accounts plus headless Chrome Playwright verification across `360px`, `768px`, `1280px`, and `1440px` with `0` console errors), `day3.5-intelligence-upgrade` integrates multi-provider NLU routing, Smallest.ai neural voice capabilities across all three supported languages (`en-IN`, `hi-IN`, `kn-IN`), and warm context-aware receptionist interaction without weakening Verified Action Engine guarantees.

| Domain | Verification Method | Result |
|---|---|---|
| **Day 3 Acceptance** | Real Supabase GoTrue (`verify_phase1_supabase_auth.py`) + Chrome Playwright (`360/768/1280/1440px`, `0` errors) | **PASS** (`day3-complete-candidate` `c89b0da`) |
| **OpenAI NLU (`gpt-5-nano`)** | Direct HTTPX strict JSON Schema (`reasoning_effort="minimal"`), unit error/privacy tests + live EN/HI/KN calls | **PASS** (`en-IN` `2247.9 ms`, `hi-IN` `1726.6 ms`, `kn-IN` `1905.3 ms`) |
| **Gemini NLU** | Active `gemini-3.5-flash-lite` verified live (`gemini-3.5-flash` upstream `503`, `2.5-*` deprecated `404`) | **Verified & Preserved** (`STABLE_FLASH_FALLBACKS` updated) |
| **Smallest.ai Voice (`lightning-v3.1` + `pulse`)** | Live FastAPI `/voice/capabilities`, `/voice/tts`, consent-gated `/voice/stt` across EN/HI/KN (`chinmayi`) | **PASS** (`TTS 1.21–1.50 s`, `STT 0.87–2.65 s`, pre-consent STT `403`) |
| **Frontend Suite & Build** | `node --experimental-strip-types --test tests/*.test.ts`, `tsc.cmd --noEmit`, Vite build, bundle secret scan | **30/30 PASS** (`214.33 ms`), `0` secret matches |
| **Backend Unit Suite** | `pytest tests/unit -q` | **47/47 PASS** (`1.07 s`) |
| **Deterministic Live PostgreSQL Suite** | `pytest tests/integration -k "not live_gemini" -v` (`27` collected, `2` deselected) | **25/25 PASS** (`309.16 s`) |
| **Live Browser QA (Day 3.5)** | Headless Chrome Playwright (`360/768/1280/1440px`, `/`, `/staff`) | **PASS** (`0` console/page errors, `scrollWidth <= innerWidth`) |
| **Physical Hardware Voice** | Physical microphone, speakers, ambient room barge-in & native OS voice checks | **`PENDING`** ([MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md)) |

---

## 2. Key Technical Improvements & Fixes Found

1. **Multilingual Privacy Sanitizer Fix (`P0`)**: `gemini_nlu.sanitize_administrative_text_for_gemini` previously matched only `[A-Za-z]{2,}`, blocking all pure Hindi and Kannada sentences with `privacy_blocked`. Updated to count Devanagari (`\u0900-\u097F`) and Kannada (`\u0C80-\u0CFF`) words; live EN/HI/KN OpenAI calls now all return `ok=True`.
2. **Windows Application Control Compatibility (`openai_nlu.py`)**: Installed `openai` SDK pulled native `jiter` DLL blocked by WDAC/AppLocker (`ImportError`). Replaced SDK transport with pure whitelisted `httpx` JSON Schema + Pydantic validation (`NLUExtractionPayload`).
3. **Deprecated Provider Endpoints Replaced**: Discovered live that Smallest.ai `lightning-v2` returns `410 MODEL_DEPRECATED` and Gemini `2.5-*` returns `404`; updated to `lightning-v3.1/get_speech`, `pulse/get_text`, and `gemini-3.5-flash-lite`.
4. **React Dashboard Loop & Favicon Fix (`day3-complete-candidate`)**: Live Chrome Playwright QA exposed an infinite `useCallback` / `setAuthSession` cancellation loop in `StaffDashboardPage.tsx` and `/favicon.ico` 404 noise; both fixed cleanly (`0` console errors).

---

## 3. Companion Documentation

- [AI_PROVIDER_ARCHITECTURE.md](./AI_PROVIDER_ARCHITECTURE.md)
- [VOICE_PROVIDER_INTEGRATION.md](./VOICE_PROVIDER_INTEGRATION.md)
- [PROVIDER_PERFORMANCE_COMPARISON.md](./PROVIDER_PERFORMANCE_COMPARISON.md)
- [DAY3_5_FIFTEEN_PASS_AUDIT.md](./DAY3_5_FIFTEEN_PASS_AUDIT.md)
- [MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md)
- [DEMO_SCENARIOS.md](./DEMO_SCENARIOS.md)
- [DAY4_HANDOVER.md](./DAY4_HANDOVER.md)
