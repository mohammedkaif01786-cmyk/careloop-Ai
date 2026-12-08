# CareLoop AI — Provider Capability & Measured Latency Comparison

> **Methodological Honesty:** All timings below were directly observed in controlled live runs on this Windows host (`Aws ap-south-1` Supabase / public provider APIs) using small synthetic requests to conserve credits. Because sample sizes are small (`n=1..5`), raw observed values and means are reported without fabricating p95 claims or claiming sub-second remote LLM/audio latency. Physical microphone-to-speaker acoustic round-trip latency remains **`PENDING`**.

---

## 1. Administrative NLU Providers

| Provider | Model / Route Tested | Observed Result | Measured Latency | Token Usage | Notes / Observed Behavior |
|---|---|---|---|---|---|
| **Deterministic Local** | Regex + Multilingual Parser + FSM | **PASS** (EN/HI/KN) | `< 1–5 ms` local compute (+ DB turn) | `0` external tokens | Used automatically for greetings, consent, routine registration (`full_name`/`dob`/`phone`), and unambiguous department/slot turns |
| **OpenAI (Direct HTTPX)** | `gpt-5-nano-2025-08-07` (`reasoning_effort="minimal"`, `strict: true` schema) | **3/3 PASS** (`en-IN`, `hi-IN`, `kn-IN`) | `en-IN`: `2247.9 ms` · `hi-IN`: `1726.6 ms` · `kn-IN`: `1905.3 ms` *(vs `3616.3 ms` without minimal reasoning effort)* | `en-IN`: `542` · `hi-IN`: `566` · `kn-IN`: `561` tokens | Only chat/NLU model accessible on configured OpenAI key (`['gpt-5-nano', 'text-embedding-3-small', 'text-embedding-ada-002']`); Devanagari & Kannada extraction works cleanly |
| **Gemini (`google-genai`)** | `gemini-3.5-flash` / `gemini-3.5-flash-lite` | Mixed (`gemini-3.5-flash` hit `503 UNAVAILABLE` / `400`; `gemini-3.5-flash-lite` **PASS**) | `631.8 ms` on upstream `503`/`400` error; live `2.5-*` models returned `404 deprecated` | Provider-managed | Updated `STABLE_FLASH_FALLBACKS` to prioritize active `gemini-3.5-flash-lite` over deprecated `2.5-*` models |

**Conclusion:** Neither OpenAI nor Gemini is universally superior across all conditions—OpenAI `gpt-5-nano` reliably parsed all 3 Indian languages (`1.73–2.25 s`) with strict schema compliance, while local deterministic routing remains vastly faster (`0` tokens) for routine steps.

---

## 2. Voice Synthesis (TTS) & Recognition (STT)

| Provider & Direction | Endpoint / Model / Voice | Languages Verified (Live API) | Measured RTT (`verify_day35_live_providers.py`) | Notes |
|---|---|---|---|---|
| **Smallest.ai TTS** | `POST /waves/v1/lightning-v3.1/get_speech` (`voice_id="chinmayi"`, 24 kHz WAV) | `en-IN`, `hi-IN`, `kn-IN` (**3/3 HTTP 200**) | `en-IN`: `1500.9 ms` (184 KB) · `hi-IN`: `1440.7 ms` (163 KB) · `kn-IN`: `1206.9 ms` (104 KB) | High-clarity Indian multilingual voice across EN/HI/KN; legacy `lightning-v2` returns `410` |
| **Smallest.ai Pulse STT** | `POST /waves/v1/pulse/get_text?model=pulse` | `en-IN`, `hi-IN`, `kn-IN` (**3/3 HTTP 200**) | `en-IN`: `2653.1 ms` · `hi-IN`: `1443.6 ms` · `kn-IN`: `872.9 ms` | Strictly gated behind session ownership + `consent_status='granted'`; clinical safety runs on returned text |
| **Browser Web Speech API** | Chromium `SpeechRecognition` + OS `speechSynthesis` | OS/Browser dependent | **PENDING** physical mic test | Immediate local fallback when Smallest.ai hits `503`/quota/network failure |

---

## 3. Core PostgreSQL / API Endpoint Timings (Pre-Day-3.5 Baseline Reference)

- `/api/v1/health`: COLD `715.9 ms`, WARM (`n=5`) avg `199.1 ms` (`169.2–246.9 ms`).
- `/api/v1/availability`: WARM (`n=3`) avg `221.3 ms`.
- `/api/v1/bookings/propose`: `885.9 ms` · `confirm_and_execute`: `1903.4 ms` · Synthetic Case A recovery sweep (`recovered=1`): `1341.8 ms`.
- Remote WAN/TLS RTT to `aws-0-ap-south-1` remains the primary floor (~`170 ms` per DB round trip).
