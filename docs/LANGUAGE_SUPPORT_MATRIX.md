# CareLoop AI — Language Support Matrix (Day 2)

CareLoop AI uses a single backend orchestrator, Verified Action Engine, and PostgreSQL schema while routing speech recognition, local normalization, deterministic templates, clinical safety rules, and TTS selection through a centralized language layer.

**Classification Legend:**
- **Implemented**: Code, UI selector, local normalization, safety rules, and templates exist.
- **Automated Tests Passed**: Verified via deterministic unit/regression suites (no live physical microphone).
- **Live Speech Verified**: Observed end-to-end with real microphone/speaker hardware in Chrome/Edge.
- **Pending**: Awaiting user's physical Chrome hardware acceptance run.
- **Not Implemented / Disabled**: Intentionally excluded from active selector to avoid unsupported behavior.

| Locale | Language | Script / Direction | Implemented | Automated Tests Passed | Live Speech Verified | Native TTS Behavior | Notes |
|---|---|---|---|---|---|---|---|
| `en-IN` | English (India) — Primary Default | Latin / LTR | Yes | PASS (`voice_assistant_v2_regression.test.ts`, `test_day2_demographic_parser_unit.py`) | **Pending** (Manual Voice 2.0 numerical/DD-MM-YYYY retest) | Uses best `en-IN` voice (`Natural`/`Google`/`Neural` preferred) | Default locale; supports spoken dates, `double`/`triple` digits, and context-aware bare phone digits. |
| `hi-IN` | Hindi (India) — Primary | Devanagari / LTR | Yes | PASS (`test_day2_multilingual_unit.py`, `voice_assistant_v2_regression.test.ts`) | **Pending** | Strict `hi*` voice check; falls back to localized text notice if browser lacks Hindi TTS voice | Devanagari digits (`०-९`), Hindi digit words (`शून्य..नौ`), months, names preserved verbatim, `112` & negation rules. |
| `kn-IN` | Kannada (India) — Primary | Kannada / LTR | Yes | PASS (`test_day2_multilingual_unit.py`, `voice_assistant_v2_regression.test.ts`) | **Pending** | Strict `kn*` voice check; falls back to localized text notice if browser lacks Kannada TTS voice | Kannada digits (`೦-೯`), Kannada digit words (`ಸೊನ್ನೆ..ಒಂಬತ್ತು`), months, names preserved verbatim, `112` & negation rules. |
| `ur-IN` | Urdu (India) — Secondary | Perso-Arabic / **RTL** | Yes (`dir="rtl"`) | PASS (`test_day2_multilingual_unit.py`, `voice_assistant_v2_regression.test.ts`) | **Pending** | Strict `ur*` voice check; falls back to localized text notice if browser lacks Urdu TTS voice | RTL transcript/composer rendering, Urdu digits (`۰-۹`), months, localized templates & `112` safety rules. |
| `en-US` | English (US) — Fallback | Latin / LTR | Yes | PASS | **Pending** | Uses `en-US` / English voice | Fallback English locale. |
| `te-IN` | Telugu | Telugu / LTR | No (Disabled) | N/A | N/A | N/A | Excluded from selector until localized templates & safety tests are added. |
| `ta-IN` | Tamil | Tamil / LTR | No (Disabled) | N/A | N/A | N/A | Excluded from selector until localized templates & safety tests are added. |
| `ml-IN` / `mr-IN` | Malayalam / Marathi | LTR | No (Disabled) | N/A | N/A | N/A | Optional; not enabled in Day 2. |
