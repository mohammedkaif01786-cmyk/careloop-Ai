# CareLoop AI — Language Support Matrix (Day 2 Technical Closure)

CareLoop AI uses a single backend orchestrator, Verified Action Engine, and PostgreSQL schema while routing speech recognition, local normalization, deterministic templates, clinical safety rules, and TTS selection through a centralized language layer.

| Locale | Language | Script / Direction | Implemented | Automated Text/Unit Workflow | Live PostgreSQL Booking | Clinical Safety Coverage | Live Speech Recognition | Native TTS Verified | Notes |
|---|---|---|---|---|---|---|---|---|---|
| `en-IN` | English (India) — Primary Default | Latin / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (fixture/red-team; not clinically validated) | **PENDING** (Voice 2.0 numerical/DD-MM-YYYY retest) | **PENDING** | Default locale; bare digits, `double`/`triple`, spoken dates (`DD-MM-YYYY`). |
| `hi-IN` | Hindi (India) — Primary | Devanagari / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (incl. SOV post-clause negation) | **PENDING** | **PENDING** (runtime `hi*` voice check; falls back to localized text notice if absent) | Devanagari digits (`०-९`), Hindi digit words, months, verbatim native names. |
| `kn-IN` | Kannada (India) — Primary | Kannada / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (incl. SOV post-clause negation) | **PENDING** | **PENDING** (runtime `kn*` voice check; falls back to localized text notice if absent) | Kannada digits (`೦-೯`), Kannada digit words, months, verbatim native names. |
| `ur-IN` | Urdu (India) — Secondary | Perso-Arabic / **RTL** | Yes (`dir="rtl"`) | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (incl. SOV post-clause negation) | **PENDING** | **PENDING** (runtime `ur*` voice check; falls back to localized text notice if absent) | Urdu digits (`۰-۹`), Urdu digit words & multipliers, RTL transcript/composer. |
| `en-US` | English (US) — Fallback | Latin / LTR | Yes | **PASS** | **PASS** (shares `en` backend path) | **PASS** | **PENDING** | **PENDING** | Fallback English locale. |
| `te-IN` / `ta-IN` / `ml-IN` / `mr-IN` | Regional Optional | — | **No (Disabled)** | N/A | N/A | N/A | **UNSUPPORTED** | **UNSUPPORTED** | Excluded from active selector. |
