# CareLoop AI — Language Support Matrix (Round 2 MVP)

CareLoop AI uses a single backend orchestrator, Verified Action Engine, and PostgreSQL schema across **three supported selectable languages** (`en-IN`, `hi-IN`, `kn-IN`).

| Locale | Language | Script / Direction | Supported | Automated Unit & UI Tests | Live PostgreSQL Booking & Fallback | Clinical Safety Coverage | Live Speech Recognition | Native TTS Verified | Notes |
|---|---|---|---|---|---|---|---|---|---|
| `en-IN` | English (India) — Default | Latin / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (rule-based/red-team; not clinically validated) | **PENDING** | **PENDING** | Default locale; bare digits, `double`/`triple`, spoken dates (`DD-MM-YYYY`), proactive upcoming-date fallback. |
| `hi-IN` | Hindi (India) & Hinglish | Devanagari / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (incl. SOV negation) | **PENDING** | **PENDING** (runtime `hi*` check; localized notice if absent) | Devanagari digits (`०-९`), Hindi words, Hinglish cues (`mera naam`, `kal`, `dil ke doctor`), verbatim native names. |
| `kn-IN` | Kannada (India) & Kanglish | Kannada / LTR | Yes | **PASS** | **PASS** (`test_day2_multilingual_live.py`) | **PASS** (incl. SOV negation) | **PENDING** | **PENDING** (runtime `kn*` check; localized notice if absent) | Kannada digits (`೦-೯`), Kannada words, Kanglish cues (`nanna hesaru`, `naale`), verbatim native names. |
| `ur-IN` | Urdu (Removed as Product Locale) | — | **No (Removed)** | **PASS** (safe `en-IN` fallback verified) | **PASS** (legacy `ur-IN` falls back to `en-IN` without session loss) | General emergency safety floor preserved | **UNSUPPORTED** | **UNSUPPORTED** | Removed from selectors, RTL UI, normalizers, and response templates. |
| Other Regional / US Locales | `en-US` / `te-IN` / `ta-IN` / `ml-IN` / `mr-IN` | — | **No (Excluded)** | N/A | Falls back to `en-IN` | Fallback safety rules | **UNSUPPORTED** | **UNSUPPORTED** | Internal browser recognition fallback uses `en-US` only when `en-IN` rejects. |
