# CareLoop AI — Interrupted Development Recovery & Final MVP Closure Report

**Project:** CareLoop AI (Team Crimson Codex · CODERED 2026 · Cassette Labs Track)
**Branch:** `round2-mvp-polish` (cleanly branched from `round2-mvp-candidate` = `4ef6b36`)
**Preserved Branches & Tags:** `main` (`4ef6b36`), `round2-mvp-candidate` (`4ef6b36`), `day3-reliability` (`e4148fa`)

---

## 1. Previously Completed vs. Recovered Work

### Already Present on `round2-mvp-polish` Before Interruption
- Backend schema, localization, demographic parsing, NLU timeouts/cooldowns, consent fast-path, and deterministic routing updates (`conversation.py`, `conversation_service.py`, `demographic_parser.py`, `gemini_nlu.py`, `localization.py`, `patient_service.py`).
- Frontend 3-language `i18n.ts`, `voiceController.ts` (`computeAdaptiveGraceMs`, extended latency fields), `voiceSpeechNormalizer.ts` (Urdu removed), `VoiceControlsBar.tsx` (**Send Now** + extended diagnostics), and `PatientPortalPage.tsx` (LTR chat + `computeAdaptiveGraceMs`).

### Completed & Corrected During Recovery Session
1. **[P1] Gemini Cooldown Scope Defect (`backend/app/services/gemini_nlu.py`)**: Moved `global _QUOTA_COOLDOWN_UNTIL` to the top of `extract_administrative_intent` to eliminate Python `SyntaxError: name '_QUOTA_COOLDOWN_UNTIL' is used prior to global declaration`.
2. **[P1] Pre-Consent Repeat Request Regression (`backend/app/services/conversation_service.py`)**: Fixed `REPEAT_REQUEST_PATTERN` inside `consent_status != "granted"` so repeating pre-consent always reiterates the consent instruction instead of jumping to registration prompts.
3. **[P1] Empty Specific-Date Slot Dead-End (`backend/app/services/conversation_service.py`, `localization.py`)**: Added `slots_date_fallback` (EN/HI/KN) so requesting e.g. `"Cardiology tomorrow"` when tomorrow has `0` open slots reports that date honestly and proactively returns upcoming open PostgreSQL slots instead of `[]`.
4. **[P1] Test Suite Alignment & Mid-Session Switch / Urdu Fallback Coverage**: Fixed `VoiceLatencyTracker` snapshot test in `frontend/tests/voice_assistant_v2_regression.test.ts`, removed stale `enforce_turn_rate_limit` monkeypatch in `test_day2_multilingual_live.py`, and expanded `test_live_unsupported_urdu_locale_falls_back_to_english` to verify `hi-IN` → `kn-IN` language switching and `ur-IN` fallback preserve `consent_status`, `full_name`, and `dob` live in PostgreSQL.

---

## 2. Actual Performance Measurements

- **Deterministic Routing Eliminates Gemini Calls on Routine Flows**: Observed `nlu_status` values `not_invoked_consent_required`, `not_invoked_consent_recorded`, `not_invoked_local_registration`, `not_invoked_explicit_confirmation`, and `not_invoked_deterministic_route` on `"Cardiology tomorrow"`.
- **PostgreSQL `TestClient(app)` Timings**: See [MVP_PERFORMANCE_AUDIT.md](./MVP_PERFORMANCE_AUDIT.md) for exact Baseline (`940.7 ms` / `1442.8 ms` / `1558.4 ms`) vs Post-Optimization Initial/Warm measurements (`397.5 ms` session warm pool, `881.0 ms` registration intake, and `1.58 s – 7.27 s` depending on Supabase remote WAN/TLS latency).
- **Physical Browser Voice/TTS Timings**: Live Chrome microphone startup, interim, finalization, and TTS timings remain **PENDING** physical user testing.

---

## 3. Three-Language Acceptance & Urdu Removal Evidence

- **Supported Selectable Languages (`i18n.ts`, `localization.py`, `conversation.py`)**: Strictly `en-IN`, `hi-IN`, and `kn-IN` (all LTR).
- **Urdu Removal**: Removed `ur-IN` and `en-US` from selectable language lists (`SUPPORTED_LANGUAGES`), frontend normalizers (`voiceSpeechNormalizer.ts`), RTL chat direction binding (`PatientPortalPage.tsx`), localization templates (`localization.py`), and `SupportedLanguage` schema (`Literal["en-IN", "hi-IN", "kn-IN"]`). Legacy/unsupported `ur-IN` requests safely fall back to `en-IN` without HTTP 422 or session loss (`test_day2_multilingual_live.py` + `test_day2_multilingual_unit.py`), while base emergency safety rules remain intact.

---

## 4. Final Automated Verification Results

| Check | Scope & Command | Outcome | Notes |
|---|---|---|---|
| **Frontend Regression** | `node --test tests/*.test.ts` | **26 passed, 0 failed** | Covers idempotency, state machine, adaptive timing, tracker, EN/HI/KN normalization, Urdu removal, clinical safety phone guard. |
| **TypeScript & Production Build** | `tsc --noEmit` + `npm run build` | **PASS** (`1.46 s`, `55` modules) | Outputs `dist/assets/index-1zXKvRwu.js` (`359.54 kB`). |
| **Secret Exclusion Scan** | `git ls-files` + regex scan on `frontend/dist/assets/*.js` | **0 matches / PASS** | Zero `.env`, key, secret, or DB credentials tracked or bundled. |
| **Backend Unit Tests** | `pytest tests/unit -q` | **38 passed, 0 failed** (`2.18 s`) | Zero DB required; covers safety, demographics, privacy, localization, repeat handling. |
| **Live PostgreSQL Integration** | `pytest tests/integration -k "not live_gemini" -v` | **21 passed, 0 failed, 2 deselected** (`205.89 s`) | Runs full Day 1 + Day 2 + EN/HI/KN bookings + switch/fallback + locks against live Supabase PostgreSQL; `2` `live_gemini` tests deselected to conserve quota. |

---

## 5. Day 3 Recovery Worker & Staff Dashboard Status

- Inspected `day3-reliability` (`e4148fa`): contains **only** two additive draft files (`supabase/migrations/004_autonomous_recovery_worker.sql` and `backend/scripts/apply_migration.py`).
- **Not yet implemented**: autonomous recovery worker loop, persistent retry scheduler, atomic worker claims/leases (`worker_claim_token`, `lease_epoch`), crash-recovery sweep, staff authentication (Supabase Auth JWKS), staff handoff lifecycle endpoints, or Day 3 Staff Dashboard UI (`backend/app/api/v1` has only `availability`, `bookings`, `conversation`, `health`, `intake`, `patients`, `sessions`).
- `day3-reliability` was preserved completely untouched and **not** merged into `round2-mvp-polish`.

---

## 6. AI Provider Extension Readiness (Post-MVP)

To support hackathon credits (e.g., **AI Grants India**, **Agnes AI**, **Adaption Labs**) after MVP closure without rewriting orchestration:
- Wrap `extract_administrative_intent` behind a minimal `AdministrativeNLUProvider` protocol in `backend/app/services/gemini_nlu.py` accepting `(sanitized_text, fsm_state) -> GeminiNLUResponse`.
- Preserve Gemini (`gemini_nlu.py`) as default provider, keep regex PII/secret sanitization before any outbound provider call, preserve deterministic fallback on failure/cooldown, and retain exclusive PostgreSQL mutation authority inside FastAPI Verified Action Engine.

---

## 7. Known Limitations & Physical Acceptance (`PENDING`)

- **Physical Microphone & Native TTS Testing**: Live Chrome/Edge microphone testing across numerical EN, HI, KN speech, **Send Now**, and native TTS voice availability remains **PENDING** manual hardware verification ([MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md)).
- **Clinical & Privacy Boundaries**: Administrative demonstration using synthetic data only (`SYN-*`); heuristic safety/PII rules do not replace hospital-approved clinical validation or real privacy compliance.
- **Exact Windows Launch Commands**:
  - Backend: `cd C:\Users\moham\CareLoop-AI\backend; .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload`
  - Frontend: `cd C:\Users\moham\CareLoop-AI\frontend; npm.cmd run dev`
