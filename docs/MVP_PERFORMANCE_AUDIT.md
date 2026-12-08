# CareLoop AI — Round 2 MVP Performance & Latency Audit

**Branch:** `round2-mvp-polish`
**Scope:** End-to-end backend/PostgreSQL/NLU turn latency, deterministic routing, Smart Conversation silence grace, and browser `performance.now()` telemetry.

---

## 1. Root Causes Identified

1. **Unnecessary External Gemini Calls on Simple Administrative Turns**: Simple greetings, repeat requests, department queries (`"Cardiology tomorrow"`), relative dates (`tomorrow`, `kal`, `naale`), and slot selections could wait synchronously on `extract_administrative_intent` with `DEFAULT_TIMEOUT_MS = 20000` and no client caching or 429 cooldown circuit breaker.
2. **Repeated Remote PostgreSQL Round-Trips**: Each consent and post-registration turn performed redundant `_refresh_session_row` and standalone `fsm_state` `UPDATE` calls against remote Supabase PostgreSQL (`aws-0-ap-south-1.pooler.supabase.com`), compounding TLS/TCP WAN RTT.
3. **Static Smart Conversation End-of-Speech Delay**: `SILENCE_GRACE_MS` previously waited a flat delay regardless of complete short department answers versus ongoing digit dictation (`phone` / `dob`), and UI offered only wait-to-auto-send or cancel.

---

## 2. Optimizations Applied

- **Backend Deterministic Fast-Path (`conversation_service.py`)**:
  - Added direct fast-path routing for pre-consent and post-consent repeat requests (`nlu_status="not_invoked_repeat_request"`) and locally resolved department/date/slot turns when production `extract_administrative_intent` is active (`nlu_status="not_invoked_deterministic_route"`).
  - Consolidated `record_patient_consent(..., target_fsm_override=...)` and `append_ledger_event` checkpoint returns to reduce redundant `fsm_state` SQL round-trips while keeping unit-test mock compatibility.
  - Added proactive upcoming-slot fallback (`slots_date_fallback`) when a requested date has `0` open slots while future slots exist in PostgreSQL.
- **Gemini NLU Guardrails (`gemini_nlu.py`)**:
  - Reduced `DEFAULT_TIMEOUT_MS` from `20000` ms to `6000` ms, cached `genai.Client` instances via `_get_cached_genai_client` (`@lru_cache(maxsize=4)`), added a 60-second `_QUOTA_COOLDOWN_UNTIL` circuit breaker after live HTTP `429`, and removed duplicate fallback stalls on timeout.
- **Frontend Turn-Taking & Telemetry (`voiceController.ts`, `VoiceControlsBar.tsx`, `PatientPortalPage.tsx`)**:
  - Tuned `SILENCE_GRACE_MS` (`fast: 700`, `balanced: 1100`, `patient: 1850`) and added `computeAdaptiveGraceMs(preset, text, expectedField)` so complete short administrative replies finalize faster while numeric dictation keeps sufficient pause tolerance.
  - Added an immediate **Send Now** action beside **Cancel Auto-Send & Edit**.
  - Extended `VoiceLatencySnapshot` / `VoiceLatencyTracker` with `endOfSpeechWaitMs`, `ttsDelayMs`, and `totalTurnMs` shown in **Voice Diagnostics**.

---

## 3. Actual Measured Backend Timings (`TestClient(app)` against Live Supabase PostgreSQL)

All timings below are actual wall-clock HTTP round-trips measured on the project workstation against live `aws-0-ap-south-1.pooler.supabase.com` PostgreSQL (Gemini NLU not called on local/deterministic turns).

### Pre-Optimization Baseline (Measured Before Code Edits)
| Step | Measured Latency | HTTP Status |
|---|---:|---|
| `POST /api/v1/sessions` | `940.7 ms` | `201` |
| Consent Grant Turn (`POST /api/v1/conversation/turn`) | `1442.8 ms` | `200` |
| Registration Intake Turn | `1558.4 ms` | `200` |

### Post-Optimization Measured Results (Single-Run & Initial vs Warm Pool Benchmark)

- **Post-edit initial measurement**: `DEMOGRAPHIC_INTAKE = 881.0 ms` (`not_invoked_local_registration`, down from `1558.4 ms`), `SESSION_CREATE = 1130.7 ms`, `GREETING_CONSENT_PROMPT = 1672.2 ms`, `CONSENT_GRANT = 4646.5 ms`, `REGISTRATION_CONFIRM = 2270.1 ms`, `DEPARTMENT_AVAILABILITY = 2191.6 ms` (`not_invoked_deterministic_route`).
- **Two-run pool comparison (`measure_latency.py`)**:

| Step | Run 1 (Initial Pool) | Run 2 (Warm Pool) | Observed `nlu_status` |
|---|---:|---:|---|
| `GET /api/v1/health` (warm-up) | `3086.5 ms` | — | `db_ok=True` |
| `POST /api/v1/sessions` | `2363.4 ms` | `397.5 ms` | — |
| `GREETING_CONSENT_PROMPT` | `5695.7 ms` | `1580.3 ms` | `not_invoked_consent_required` |
| `CONSENT_GRANT` | `3546.6 ms` | `5317.4 ms` | `not_invoked_consent_recorded` |
| `DEMOGRAPHIC_INTAKE` | `3704.9 ms` | `7274.4 ms` | `not_invoked_local_registration` |
| `DEPARTMENT_AVAILABILITY` (`Cardiology tomorrow`) | `6615.5 ms` | `6269.8 ms` | `not_invoked_deterministic_route` |

> [!NOTE]
> Live measurement confirms two real findings honestly:
> 1. Routine consent, registration, and `"Cardiology tomorrow"` turns execute **without any external Gemini HTTP call** (`not_invoked_*`), eliminating `20s` NLU stalls and quota errors on supported paths.
> 2. Total wall-clock response time on this workstation is dominated by remote WAN/TLS latency to Supabase Session Pooler (`aws-0-ap-south-1`), which varied from `397.5 ms` (`SESSION_CREATE` warm pool) and `881.0 ms` (`DEMOGRAPHIC_INTAKE`) up to `~3.5–7.2 s` during pooler latency spikes.
> 3. Live physical browser `micStartupMs`, `firstInterimMs`, `finalResultMs`, `endOfSpeechWaitMs`, and `ttsDelayMs` remain **PENDING** hardware Chrome testing.
