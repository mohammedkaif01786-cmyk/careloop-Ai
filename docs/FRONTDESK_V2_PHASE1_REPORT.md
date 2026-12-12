# CareLoop AI — Frontdesk Alignment V2: Phase 1 Completion Report

- **Project**: CareLoop AI (Team Crimson Codex — CODERED '26, Cassette Labs Track)
- **Active Branch**: `feature/frontdesk-alignment-v2`
- **Base Commit**: `d0cf857` (preserving `hotfix/mobile-stt`, `release/codered-round2`, and frozen tag `codered26-round2-mvp` at `51c8893`)
- **Scope**: Phase 1 — Voice Accuracy & Patient Intake Correction only (Phase 2 not started)

---

## 1. Confirmed Defects Addressed

1. **Phone Normalization & Strict Rejection (`patient_service.py`, `demographic_parser.py`, `voiceSpeechNormalizer.ts`)**:
   - `_STANDALONE_PHONE_RE` previously rejected bare 10-digit Indian mobile numbers with trailing STT sentence punctuation (`"9900007722."`) and flexible digit groupings (`4+3+3` `"9900 007 722"`, `2+2+2+2+2`, `1+1...`).
   - `normalize_synthetic_phone` previously fell through to `stripped = f"+{stripped}"` for invalid bare 11-digit numbers (e.g., `99000077221`), allowing them to pass `E164_PATTERN` instead of rejecting them.
   - `voiceSpeechNormalizer.ts` did not strip boundary punctuation in `isDigitLikeToken` / `parseSpokenPhoneDigits`, and skipped single punctuated numeric tokens (`"9900007722."`) in Pass 2.
2. **Patient Name Extraction (`demographic_parser.py`)**:
   - `_NAME_EXPRESSIONS` absorbed trailing conversational clauses (`"and I want an appointment"`, `"please"`, `"for cardiology"`, `"thank you"`, and Hindi/Kannada equivalents) into `full_name`, and did not clarify dangling incomplete conjunctions (`"My name is Maya and"`).
3. **Date of Birth Initialization & Format Support (`conversation_service.py`, `demographic_parser.py`)**:
   - `dmy_established` started as `False` on Turn 1 of `REGISTERING` (before `dob_format_established` was saved), rejecting valid `DD-MM-YYYY` dates like `"05-06-2007"` on Turn 1.
   - Dotted `DD.MM.YYYY` (e.g., `"05.06.2007"`) was not supported in `_DMY_DATE_RE`.
4. **Conversation Memory, Stale Confirmation Invalidation & Context Isolation (`conversation_service.py`, `voiceSpeechNormalizer.ts`)**:
   - `REPEAT_REQUEST_PATTERN` omitted `collected_fields=collected`, dropping collected-field context on repeat prompts.
   - Editing pending details while in `CONFIRMING_REGISTRATION` did not invalidate the stale pending `verified_actions` confirmation token or clear `pending_action`, and an invalid edit could re-propose the old values because `if not missing_reg:` did not check `and not validation_errors`.
   - Demographic extraction was not guarded against overwriting `collected_slots` after `patient_id` was already verified.
   - Frontend `buildProactiveSpokenReply` asked for a "synthetic phone number" even when `phone` was already collected.
5. **Editable Patient Details (`StageActionPanel.tsx`)**:
   - Registration form inputs started empty instead of pre-populating collected `full_name`, `dob` (`DD-MM-YYYY`), `phone`, and `email` for in-place review and correction without restarting the session.

---

## 2. Files Modified / Added

- `backend/app/services/patient_service.py` — Hardened `normalize_synthetic_phone` (trailing punctuation stripping, strict `+91[6-9]\d{9}` / `+1\d{10}` / bare Indian mobile validation, zero silent truncation or `+` fallback on invalid 11-digit numbers).
- `backend/app/services/demographic_parser.py` — Updated `_DMY_DATE_RE` (dotted `DD.MM.YYYY`), `_LABELED_PHONE_RE`, `_STANDALONE_PHONE_RE`, added `_extract_spoken_phone_candidate` (EN/HI/KN spoken & mixed digits + clinical measurement guard), added `_clean_extracted_name` (strips trailing conversational clauses, flags incomplete conjunctions, preserves compound names, initials, apostrophes, hyphens, native scripts).
- `backend/app/services/conversation_service.py` — Fixed `dmy_established` for `REGISTERING`/`CONFIRMING_REGISTRATION` (preserving ambiguity clarification in `IDENTIFYING`), passed `collected_fields=collected` on repeat requests, guarded verified `patient_id` against demographic overwrites, invalidated stale `verified_actions` registration tokens (`status='rejected', error_code='details_updated'`) and cleared `pending_action` when pending details change, and required `not validation_errors` before proposing registration.
- `frontend/src/utils/voiceSpeechNormalizer.ts` — Stripped boundary punctuation in `parseSpokenPhoneDigits` and `isDigitLikeToken`, handled single punctuated numeric tokens in Pass 2, and fixed `buildProactiveSpokenReply` to ask only for actually missing fields without using the word "synthetic".
- `frontend/src/components/StageActionPanel.tsx` — Pre-populated collected registration fields (`full_name`, `dob` as `DD-MM-YYYY`, `phone`, `email`) with strict reset on `sessionId` / `activeContextId` switch so family contexts never leak; preserved mandatory explicit button confirmation.
- `backend/tests/unit/test_phase1_intake_accuracy_unit.py` — New Phase 1 backend regression test suite (4 comprehensive test functions covering all backend Phase 1 scenarios).
- `frontend/tests/voice_assistant_v2_regression.test.ts` — Added Phase 1 frontend intake & proactive prompt regression test.

---

## 3. Phone Normalization & Extraction Verification

- Accepted & normalized to `+919900007722` (or `+919990007722` for triple-nine):
  - Bare with punctuation: `"9900007722."`, `"9900007722,"`, `"9900007722!"`
  - Flexible groupings: `"9900 007 722"`, `"99 00 00 77 22"`, `"9 9 0 0 0 0 7 7 2 2"`, `"+91 99000-07722."`
  - Spoken & mixed (EN/HI/KN + Unicode): `"nine nine zero zero zero zero seven seven two two."`, `"double nine double zero double zero double seven double two"`, `"triple nine zero zero zero seven seven two two"`, `"99 zero zero 00 77 two two"`, Hindi Devanagari, Kannada native script, and Unicode digits (`९९०० ००७ ७२२.`, `೯೯೦೦ ೦೦೭ ೭೨೨.`).
- Rejected without silent truncation or guessing: `"990000772"`, `"99000077221"`, `"+9199000077221"`, `"1234567890"`, `"5123456789"`.
- Clinical guard verified: `"My BP is 120/80 and pulse is 98"` and `"My blood sugar is 250 mg/dl today"` extract `phone=None` with zero phone errors.

---

## 4. Patient Name & DOB Accuracy Verification

- Trailing clauses stripped cleanly: `"My name is Ananya Sharma and I want an appointment"` -> `"Ananya Sharma"`, `"I am Rohan Rao please"` -> `"Rohan Rao"`, `"My name is Priya Nair for cardiology"` -> `"Priya Nair"`, `"This is A. K. Verma, thank you"` -> `"A. K. Verma"`, plus Hindi & Kannada equivalents.
- Legitimate forms preserved: `"Sri Lakshmi Narayana Rao"`, `"A. K. Verma"`, `"Mary-Anne O'Connor"`, `"प्रिया शर्मा"`, `"ಪ್ರಿಯಾ ಶರ್ಮಾ"`.
- Incomplete conjunctions (`"My name is Maya and"`, `"मेरा नाम प्रिया और"`) trigger `"full_name"` clarification instead of corrupting the name.
- DOB parsing: Turn 1 `REGISTERING` accepts `"05-06-2007"` -> `"2007-06-05"` and dotted `"05.06.2007"` -> `"2007-06-05"`; leap-year (`"29-02-2000"` valid, `"29-02-2003"` rejected), impossible (`"32-01-2000"`), future (`"01-01-2099"`), conflicting (`"05-06-2007 or 06-05-2007"`), and unestablished `IDENTIFYING` (`"04/07/2002"`) guards all verified.

---

## 5. Conversation Memory, Editable Review & Confirmation Safety

- Single-field and combined demographic inputs merge incrementally while preserving earlier valid fields.
- Editing pending details during `CONFIRMING_REGISTRATION` (via chat or `StructuredRegistrationInput`) invalidates the prior `verified_actions` token (`status='rejected', error_code='details_updated'`), clears `pending_action`, and issues a fresh single-use confirmation token only when all fields are valid.
- Invalid edits during `CONFIRMING_REGISTRATION` invalidate the stale token and return to `REGISTRATION` without re-proposing stale data.
- Verified `patient_id` contexts cannot be overwritten by subsequent demographic utterances.
- Spoken or typed `"yes"` without an explicit button `confirmation_token` remains blocked (`not_invoked_confirmation_token_required`).
- `StageActionPanel.tsx` pre-populates collected fields in `DD-MM-YYYY` display format and resets cleanly on `sessionId`/`activeContextId` switch.

---

## 6. Mobile Voice Hotfix (`d0cf857`) Preservation

All mobile STT reliability mechanisms from `hotfix/mobile-stt` (`d0cf857`) remain intact and verified:
- No concurrent `getUserMedia` mic analyser during Android/mobile browser `SpeechRecognition`.
- Mobile `continuous=false`; Desktop `continuous=true` with live audio meter.
- Bounded 5000ms no-transcript watchdog with consent-gated Smallest.ai Pulse fallback.
- Graceful `stop()`, editable transcript preview, Manual Voice & Hands-Free modes, mic cleanup, and TTS playback.

---

## 7. Automated Test & Build Results

| Check | Result | Details |
|---|---|---|
| Backend Unit Suite (`DATABASE_URL=""`) | **PASS** | **59 passed, 0 failed** (up from 55 baseline) |
| Frontend Unit Suite (`node --experimental-strip-types --test`) | **PASS** | **38 passed, 0 failed** (up from 37 baseline) |
| TypeScript Check (`npx.cmd tsc --noEmit` & `tsc -b`) | **PASS** | 0 errors |
| Production Build (`npm.cmd run build`) | **PASS** | Built cleanly (`dist/assets/index-JhV8UDQe.js`, 1.58s) |
| Live PostgreSQL Integration Suite | **NOT RUN (Intentional)** | Isolated Phase 1 unit verification only; neither local dev DB nor cloud demo DB (`yoiuazoqofwsgnfieefr`) was touched |

---

## 8. Browser QA Results (Stateless Local Mock — Zero DB Contact)

- **Desktop Chrome QA**: `PASS` (`continuous=True`, `meter_active=True`, `transcript_editable=True`, `zero_errors=True`)
- **Simulated Android Mobile Chrome QA**: `PASS` (`continuous=False`, `zero_mic_contention=True`, `watchdog_fallback_to_pulse=True`, `stt_200=True`, `editable_before_send=True`, `zero_errors=True`)

---

## 9. Security & Privacy Verification

- `frontend/dist` secret scan: **`DIST_SECRET_HITS=0`** (no OpenAI, Gemini, Smallest.ai, Supabase service-role, or PostgreSQL secrets in bundle).
- Synthetic fixtures only in all tests; zero real PII or credentials.
- No database migrations, no root `.env` edits, no modification to local dev DB or cloud demo DB.
- Explicit consent, clinical safety locks, and single-use confirmation token enforcement preserved.

---

## 10. Known Limitations & Pending Physical Acceptance

- **Physical Android Chrome & Desktop Microphone Acceptance**: Remains **PENDING** user execution on actual hardware (English, Hindi, Kannada voice recognition, native TTS playback, and live Pulse fallback). Simulated Playwright verification does not replace physical device testing.
- **Live PostgreSQL Integration Tests**: Intentionally deferred during Phase 1 to guarantee zero modification of existing development or cloud demo databases.

---

## 11. Git Checkpoint & Next Steps

- **Branch**: `feature/frontdesk-alignment-v2` (local commit only; **NOT pushed**, **NOT deployed**).
- **Preserved Checkpoints**: `hotfix/mobile-stt` (`d0cf857`), `release/codered-round2` (`51c8893`), and tag `codered26-round2-mvp` (`51c8893`) remain completely untouched.
- **Next Phase (Awaiting Approval)**: Phase 2 — Hospital knowledge base, approved answers, billing, insurance, directions, visiting hours, sample collection, and test preparation.
