# CareLoop AI — Day 2 Completion Report (Technical Closure)

**Project:** CareLoop AI (Team Crimson Codex · CODERED 2026 · Cassette Labs Track)
**Overall Day 2 Technical Status:** **TECHNICAL CLOSURE COMPLETE — PHYSICAL ACCEPTANCE PENDING**

---

## 1. Defects Discovered & Corrected During Final Day 2 Audit

1. **[P0] Clinical Safety Phone-Guard Blocking (`voiceSpeechNormalizer.ts`)**:
   - **Defect**: When `expectedField === "phone"`, emergency phrases containing adjacent alias/number words (e.g., `"chest pain for two days"`) matched `"for"` + `"two"` as a 2-digit phone fragment, flagging `incompletePhoneDetected` and blocking Smart Mode auto-submit.
   - **Fix**: Added `CLINICAL_SYMPTOM_GUARD` at the top of `prepareVoiceTranscript` and `normalizeSpokenPhoneExpressions` so clinical/emergency utterances pass untouched (`safeForAutoSubmit: true`) straight to backend `clinical_safety.py`.
2. **[P1] Incomplete Urdu Spoken-Number & Spoken-Date Support (`voiceSpeechNormalizer.ts`)**:
   - **Defect**: Urdu spoken digit words (`صفر..نو`), multipliers (`ڈبل`, `ٹرپل`), phone labels (`فون`, `موبائل`), and Urdu month names (`جنوری..دسمبر`) were missing from frontend normalization.
   - **Fix**: Added full Urdu spoken digit, multiplier, label, and month mappings alongside `ur-IN` RTL rendering.
3. **[P1] Multilingual Clinical Safety & Gemini PII Sanitization (`clinical_safety.py`, `gemini_nlu.py`)**:
   - **Fix**: Extended colloquial/mixed emergency & advice patterns (`not able to breathe`, `dil ghabra raha`, `कौन सी गोली`, `ಮಾತ್ರೆ`, `دوائی`) and extended `gemini_nlu.py` `_PII_PATTERNS` to strip Hindi/Kannada/Urdu named expressions before outbound Gemini calls.
4. **[P1] Live Database Multilingual Verification Gap (`test_day2_multilingual_live.py`)**:
   - **Fix**: Added separate live PostgreSQL end-to-end journeys for `en-IN`, `hi-IN`, `kn-IN`, and `ur-IN` under simulated 429 Gemini quota exhaustion (`COUNT(*) == 1` verified booking + `112` clinical lock preserving `'confirmed'` appointments).

---

## 2. Integration Test Coverage Reconciliation

- Total collected in `tests/integration/`: **23** tests (`17` original deterministic DB tests + `4` live EN/HI/KN + legacy-fallback DB tests in `test_day2_multilingual_live.py` + `2` live Gemini tests).
- Final technical closure runs **all 21 deterministic live PostgreSQL integration tests** (`-k "not live_gemini"`), with `2` live Gemini API tests deselected to conserve quota.

> **Round 2 Polish Update (`round2-mvp-polished-candidate`)**: Urdu (`ur-IN`) was removed as a supported product language in favor of **English (`en-IN`)**, **Hindi (`hi-IN`)**, and **Kannada (`kn-IN`)**, while preserving safe legacy `ur-IN -> en-IN` fallback and general clinical safety screening. See [INTERRUPTED_DEVELOPMENT_RECOVERY_REPORT.md](./INTERRUPTED_DEVELOPMENT_RECOVERY_REPORT.md), [MVP_PERFORMANCE_AUDIT.md](./MVP_PERFORMANCE_AUDIT.md), and [MVP_TEN_PASS_QUALITY_AUDIT.md](./MVP_TEN_PASS_QUALITY_AUDIT.md).

---

## 3. Physical Acceptance Status (`PENDING`)

Live microphone and speaker testing has **not** yet been executed for the updated numerical, `DD-MM-YYYY`, and multilingual features. All physical items in [MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md) remain **PENDING** user Chrome verification and are **not** required to begin Day 3 technical development (Staff Dashboard & autonomous recovery worker in [DAY3_HANDOVER.md](./DAY3_HANDOVER.md)).
