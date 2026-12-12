"""Deterministic local demographic parser for Indian dates, names, and phone numbers.

Architectural rules:
- Runs strictly locally with zero external LLM calls and zero database authority.
- Extracts dates BEFORE phone numbers and masks date/email spans so date fragments
  never get misinterpreted as phone numbers.
- Applies deterministic Indian date interpretation (DD/MM/YYYY, DD-MM-YYYY, named month,
  and ISO YYYY-MM-DD), flags genuinely ambiguous day/month pairs for clarification,
  and rejects invalid calendar dates.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.services.patient_service import (
    normalize_email,
    normalize_full_name,
    normalize_synthetic_phone,
    validate_dob,
)

MONTH_MAP: Dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
    # Hindi month names (including common nukta/half-nasal variants)
    "जनवरी": 1, "फरवरी": 2, "फ़रवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6,
    "जुलाई": 7, "अगस्त": 8, "सितंबर": 9, "सितम्बर": 9, "अक्टूबर": 10, "अक्तूबर": 10,
    "नवंबर": 11, "नवम्बर": 11, "दिसंबर": 12, "दिसम्बर": 12,
    # Kannada month names
    "ಜನವರಿ": 1, "ಫೆಬ್ರವರಿ": 2, "ಮಾರ್ಚ್": 3, "ಏಪ್ರಿಲ್": 4, "ಮೇ": 5, "ಜೂನ್": 6,
    "ಜುಲೈ": 7, "ಆಗಸ್ಟ್": 8, "ಸೆಪ್ಟೆಂಬರ್": 9, "ಅಕ್ಟೋಬರ್": 10, "ನವೆಂಬರ್": 11, "ಡಿಸೆಂಬರ್": 12,
}

_MONTH_NAMES_RE = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"(?<![\d.])(\d{1,2})([/.-])(\d{1,2})\2(\d{4})(?![\d.])")
_SPACE_DMY_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\s+(\d{1,2})\s+(\d{4})(?!\d)")
_NAMED_DMY_RE = re.compile(
    rf"(?<!\w)(\d{{1,2}})(?:st|nd|rd|th|ನೇ)?(?:\s+of)?[\s,.-]+({_MONTH_NAMES_RE})[\s,.-]+(\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_NAMED_MDY_RE = re.compile(
    rf"(?<!\w)({_MONTH_NAMES_RE})[\s,.-]+(\d{{1,2}})(?:st|nd|rd|th|ನೇ)?(?:,|\s)+(\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_MISSING_YEAR_TWO_DIGIT_RE = re.compile(
    r"(?<!\d)(0?[1-9]|[12]\d|3[01])([/-])(0?[1-9]|1[0-2])\2(\d{2})(?!\d)"
)
_MISSING_YEAR_NUMERIC_RE = re.compile(
    r"(?<![\d/+.-])(0?[1-9]|[12]\d|3[01])([/-])(0?[1-9]|1[0-2])(?![\d/.-])"
)
_MISSING_YEAR_NAMED_RE = re.compile(
    rf"(?<!\w)(\d{{1,2}})(?:st|nd|rd|th|ನೇ)?(?:\s+of)?[\s,.-]+({_MONTH_NAMES_RE})(?!\s*,?\s*\d{{2,4}})(?!\w)",
    re.IGNORECASE,
)
_MISSING_YEAR_MDY_RE = re.compile(
    rf"(?<!\w)({_MONTH_NAMES_RE})[\s,.-]+(\d{{1,2}})(?:st|nd|rd|th|ನೇ)?(?!\s*,?\s*\d{{2,4}})(?!\w)",
    re.IGNORECASE,
)

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

_LABELED_PHONE_RE = re.compile(
    r"(?:^|(?<=\s)|(?<=[,.;:]))(?:my\s+)?(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact(?:\s+number)?|tel(?:ephone)?|number|फ़ोन(?:\s+नंबर)?|फोन(?:\s+नंबर)?|मोबाइल(?:\s+नंबर)?|नंबर|ಫೋನ್(?:\s+ನಂಬರ್)?|ಮೊಬೈಲ್(?:\s+ನಂಬರ್)?|ನಂಬರ್)"
    r"\s*(?::|=|\bis\b|है|ಆಗಿದೆ)?\s*(\+?\d[\d\s\-()]{4,24}\d|\+?\d{3,15})(?=[.,!?\s,;]|$)",
    re.IGNORECASE,
)
_STANDALONE_PHONE_RE = re.compile(
    r"(?<![/\d+])("
    r"\+91[\s\-]?0?[6-9](?:[\s\-]?\d){9,13}"
    r"|\+1[\s\-]?\d(?:[\s\-]?\d){9,12}"
    r"|\+\d[\d\s\-()]{8,18}\d"
    r"|(?:0091[\s\-]?|91[\s\-]|0)?[6-9](?:[\s\-]?\d){9,13}"
    r"|555(?:[\s\-]?\d){7}"
    r")(?=[.,!?\s,;)]|$)"
)
_CLINICAL_MEASUREMENT_RE = re.compile(
    r"\b(?:bp|blood\s+pressure|sugar|glucose|pulse|heart\s+rate|spo2|oxygen|temp(?:erature)?|mg/dl|mmhg|chest\s+pain|breathing|bleeding|fever|cough)\b",
    re.IGNORECASE,
)
_SPOKEN_PHONE_DIGIT_MAP: Dict[str, str] = {
    # English
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    # Hindi (Devanagari & transliterated)
    "शून्य": "0", "सिफर": "0", "जीरो": "0", "ज़िरो": "0", "shunya": "0",
    "एक": "1", "ek": "1", "दो": "2", "do": "2", "तीन": "3", "teen": "3",
    "चार": "4", "char": "4", "पांच": "5", "पाँच": "5", "paanch": "5", "panch": "5",
    "छह": "6", "छः": "6", "chhah": "6", "che": "6", "सात": "7", "saat": "7",
    "आठ": "8", "aath": "8", "नौ": "9", "nau": "9",
    # Kannada (Native & transliterated)
    "ಸೊನ್ನೆ": "0", "sonne": "0", "ಒಂದು": "1", "ondu": "1",
    "ಎರಡು": "2", "eradu": "2", "ಮೂರು": "3", "mooru": "3",
    "ನಾಲ್ಕು": "4", "nalku": "4", "ಐದು": "5", "aidu": "5",
    "ಆರು": "6", "aaru": "6", "ಏಳು": "7", "elu": "7",
    "ಎಂಟು": "8", "entu": "8", "ಒಂಬತ್ತು": "9", "ombattu": "9",
}
_SPOKEN_MULTIPLIER_MAP: Dict[str, int] = {
    "double": 2, "डबल": 2, "ಡಬಲ್": 2,
    "triple": 3, "ट्रिपल": 3, "ಟ್ರಿಪಲ್": 3,
}

_NAME_EXPRESSIONS: List[re.Pattern[str]] = [
    re.compile(
        r"\bmy\s+(?:full\s+)?name\s+is\s+"
        r"([A-Za-z][A-Za-z\s\-'.]{1,80}?)"
        r"(?=\s*(?:,|;|\||\n|\b(?:dob|date\s+of\s+birth|birth\s+date|born|phone|mobile|contact|tel|email|e-mail)\b|$))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:i\s+am|i'm|this\s+is)\s+"
        r"([A-Za-z][A-Za-z\s\-'.]{1,80}?)"
        r"(?=\s*(?:,|;|\||\n|\b(?:dob|date\s+of\s+birth|birth\s+date|born|phone|mobile|contact|tel|email|e-mail)\b|$))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:full\s+name|patient\s+name|name)\s*(?::|=|\bis\b)?\s+"
        r"([A-Za-z][A-Za-z\s\-'.]{1,80}?)"
        r"(?=\s*(?:,|;|\||\n|\b(?:dob|date\s+of\s+birth|birth\s+date|born|phone|mobile|contact|tel|email|e-mail)\b|$))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:mera\s+(?:poora\s+)?naam|nanna\s+hesaru)\s+([A-Za-z][A-Za-z\s\-'.]{1,80}?)"
        r"(?=\s*(?:\bhai\b|\bide\b|,|;|\||\n|\b(?:dob|phone|mobile|janam)\b|$))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:मेरा\s+(?:पूरा\s+)?नाम|नाम)\s*(?::|है)?\s*([^\d,;|\n]{2,80}?)"
        r"(?=\s*(?:है|हैं|फ़ोन|फोन|मोबाइल|जन्म|ईमेल|,|;|\||\n|$))",
    ),
    re.compile(
        r"(?:ನನ್ನ\s+(?:ಪೂರ್ಣ\s+)?ಹೆಸರು|ಹೆಸರು)\s*(?::|ಇದೆ)?\s*([^\d,;|\n]{2,80}?)"
        r"(?=\s*(?:ಆಗಿದೆ|ಇದೆ|ಫೋನ್|ಮೊಬೈಲ್|ಹುಟ್ಟಿದ|ಜನ್ಮ|ಇಮೇಲ್|,|;|\||\n|$))",
    ),
]
_NAME_TRAILING_CLAUSE_RE = re.compile(
    r"\s+(?:"
    r"(?:and|but|so)\s+(?:i\b|i'm\b|my\b|we\b|want\b|need\b|would\b|looking\b|book\b|booking\b|schedule\b|please\b|for\b|to\b|dob\b|born\b|date\b|phone\b|mobile\b|number\b|call\b|email\b|here\b).*"
    r"|for\s+(?:cardiology|general\s+medicine|orthopedics|orthopaedics|dermatology|pediatrics|paediatrics|ent|ophthalmology|neurology|gynecology|gynaecology|dental|an?\s+appointment|consultation|checkup|check-up|follow[\s-]?up|doctor|dr\.?)\b.*"
    r"|(?:i\s+(?:want|need|would\s+like|am\s+looking|have)|want\s+to\s+book|need\s+an?\s+appointment|book\s+an?\s+appointment|looking\s+for)\b.*"
    r"|(?:please|kindly|thanks|thank\s+you|sir|ma'am|madam)\b.*"
    r"|(?:और\s+(?:मुझे|मैं|मेरा|मेरी|हमें|अपॉइंटमेंट|डॉक्टर|जन्म|फ़ोन|फोन|नंबर)|कृपया|धन्यवाद|के\s+लिए|अपॉइंटमेंट\s+चाहिए).*"
    r"|(?:ಮತ್ತು\s+(?:ನನಗೆ|ನಾನು|ನನ್ನ|ಅಪಾಯಿಂಟ್|ಡಾಕ್ಟರ್|ಜನ್ಮ|ಫೋನ್|ನಂಬರ್)|ದಯವಿಟ್ಟು|ಧನ್ಯವಾದ|ಅಪಾಯಿಂಟ್‌?ಮೆಂಟ್\s+ಬೇಕು).*"
    r")$",
    re.IGNORECASE,
)
_NAME_DANGLING_CONJUNCTION_RE = re.compile(
    r"(?:\s+|^)(?:and|or|but|with|और|ಮತ್ತು)\s*$",
    re.IGNORECASE,
)
_NAME_NON_NAME_PREFIX_RE = re.compile(
    r"^(?:calling|looking|here|trying|booking|wanting|needing|having|suffering|feeling|experiencing|going|coming|returning|a\s+patient|new\s+patient|an?\s+appointment|not\s+sure|sure|ok|okay|yes|no)\b",
    re.IGNORECASE,
)
_LABELED_INVALID_NAME_RE = re.compile(
    r"\b(?:my\s+(?:full\s+)?name\s+is|full\s+name|patient\s+name|name)\s*(?::|=|\bis\b)?\s+([^\s,;|\n]+)",
    re.IGNORECASE,
)


@dataclass
class ParsedDOBResult:
    """Result of deterministic Indian DOB parsing."""

    iso_date: Optional[str] = None
    ambiguous: bool = False
    error_reason: Optional[str] = None
    matched_span: Optional[Tuple[int, int]] = None
    suggestions: List[str] = field(default_factory=list)
    raw_candidate: Optional[str] = None


@dataclass
class LocalDemographicExtraction:
    """Validated local demographic fields and per-field errors."""

    full_name: Optional[str] = None
    dob: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    validation_errors: List[str] = field(default_factory=list)
    dob_ambiguous: bool = False
    dob_error_detail: Optional[str] = None
    dob_suggestions: List[str] = field(default_factory=list)
    dob_raw_candidate: Optional[str] = None


_SPOKEN_DAY_WORDS: Dict[str, int] = {
    "first": 1, "1st": 1, "one": 1,
    "second": 2, "2nd": 2, "two": 2,
    "third": 3, "3rd": 3, "three": 3,
    "fourth": 4, "4th": 4, "four": 4,
    "fifth": 5, "5th": 5, "five": 5,
    "sixth": 6, "6th": 6, "six": 6,
    "seventh": 7, "7th": 7, "seven": 7,
    "eighth": 8, "8th": 8, "eight": 8,
    "ninth": 9, "9th": 9, "nine": 9,
    "tenth": 10, "10th": 10, "ten": 10,
    "eleventh": 11, "11th": 11, "eleven": 11,
    "twelfth": 12, "12th": 12, "twelve": 12,
    "thirteenth": 13, "13th": 13, "thirteen": 13,
    "fourteenth": 14, "14th": 14, "fourteen": 14,
    "fifteenth": 15, "15th": 15, "fifteen": 15,
    "sixteenth": 16, "16th": 16, "sixteen": 16,
    "seventeenth": 17, "17th": 17, "seventeen": 17,
    "eighteenth": 18, "18th": 18, "eighteen": 18,
    "nineteenth": 19, "19th": 19, "nineteen": 19,
    "twentieth": 20, "20th": 20, "twenty": 20,
    "twenty first": 21, "twenty-first": 21, "21st": 21,
    "twenty second": 22, "twenty-second": 22, "22nd": 22,
    "twenty third": 23, "twenty-third": 23, "23rd": 23,
    "twenty fourth": 24, "twenty-fourth": 24, "24th": 24,
    "twenty fifth": 25, "twenty-fifth": 25, "25th": 25,
    "twenty sixth": 26, "twenty-sixth": 26, "26th": 26,
    "twenty seventh": 27, "twenty-seventh": 27, "27th": 27,
    "twenty eighth": 28, "twenty-eighth": 28, "28th": 28,
    "twenty ninth": 29, "twenty-ninth": 29, "29th": 29,
    "thirtieth": 30, "30th": 30, "thirty": 30,
    "thirty first": 31, "thirty-first": 31, "31st": 31,
}

_ONES_TEENS: Dict[str, int] = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}

_TENS_WORDS: Dict[str, int] = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_YEAR_TOK = "(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
_YEAR_PHRASE_RE = (
    rf"(?:19\d{{2}}|20\d{{2}}|(?:two\s+thousand(?:\s+and)?(?:\s+{_YEAR_TOK}(?:[-\s]+{_YEAR_TOK})?)?)"
    rf"|(?:(?:nineteen|twenty)\s+{_YEAR_TOK}(?:[-\s]+{_YEAR_TOK})?))"
)
_SPOKEN_DAY_RE = "|".join(sorted((re.escape(k) for k in _SPOKEN_DAY_WORDS.keys()), key=len, reverse=True))
_SPOKEN_DMY_WORDS_RE = re.compile(
    rf"\b({_SPOKEN_DAY_RE})(?:\s+of)?\s+({_MONTH_NAMES_RE})\s+({_YEAR_PHRASE_RE})\b",
    re.IGNORECASE,
)


def normalize_unicode_digits(text: str) -> str:
    """Convert native Unicode decimal digits (Devanagari, Kannada, Urdu, etc.) to ASCII."""
    if not text:
        return text
    out: List[str] = []
    for ch in text:
        if ord(ch) > 127 and ch.isdigit():
            try:
                out.append(str(unicodedata.digit(ch)))
                continue
            except ValueError:
                pass
        out.append(ch)
    return "".join(out)


def _parse_spoken_year(raw_year: str) -> Optional[int]:
    cleaned = raw_year.strip().lower().replace("-", " ")
    if re.fullmatch(r"(?:19|20)\d{2}", cleaned):
        return int(cleaned)
    tokens = [t for t in cleaned.split() if t and t != "and"]
    if not tokens:
        return None

    def _sub100(parts: List[str]) -> Optional[int]:
        if len(parts) == 1:
            if parts[0] in _ONES_TEENS:
                return _ONES_TEENS[parts[0]]
            if parts[0] in _TENS_WORDS:
                return _TENS_WORDS[parts[0]]
        elif len(parts) == 2:
            if parts[0] in {"zero", "oh"} and parts[1] in _ONES_TEENS and _ONES_TEENS[parts[1]] < 10:
                return _ONES_TEENS[parts[1]]
            if parts[0] in _TENS_WORDS and parts[1] in _ONES_TEENS and 1 <= _ONES_TEENS[parts[1]] <= 9:
                return _TENS_WORDS[parts[0]] + _ONES_TEENS[parts[1]]
        return None

    if len(tokens) >= 2 and tokens[0] == "two" and tokens[1] == "thousand":
        if len(tokens) == 2:
            return 2000
        rem = _sub100(tokens[2:])
        return 2000 + rem if rem is not None else None
    if len(tokens) >= 2 and tokens[0] == "nineteen":
        rem = _sub100(tokens[1:])
        return 1900 + rem if rem is not None else None
    if len(tokens) >= 2 and tokens[0] == "twenty":
        rem = _sub100(tokens[1:])
        return 2000 + rem if rem is not None else None
    return None


def _normalize_spoken_dates_in_text(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        day_val = _SPOKEN_DAY_WORDS.get(" ".join(match.group(1).lower().split()))
        month_val = MONTH_MAP.get(match.group(2).lower())
        year_val = _parse_spoken_year(match.group(3))
        if day_val is None or month_val is None or year_val is None:
            return match.group(0)
        return f"{day_val:02d} {match.group(2)} {year_val:04d}"

    return _SPOKEN_DMY_WORDS_RE.sub(_repl, text)


_COMPACT_DOB_RE = re.compile(r"(?<!\d)(\d{6,8})(?!\d)")


def _analyze_compact_dob(compact_digits: str, span: Tuple[int, int]) -> ParsedDOBResult:
    """Safely interpret 6-8 digit compact DOB transcripts (e.g. '05062007', '562007', '1122003') without guessing."""
    today_utc = datetime.now(timezone.utc).date()
    n = len(compact_digits)

    if n == 8:
        dd, mm, yyyy = int(compact_digits[0:2]), int(compact_digits[2:4]), int(compact_digits[4:8])
        if 1900 <= yyyy <= 2099:
            try:
                parsed = date(yyyy, mm, dd)
            except ValueError:
                return ParsedDOBResult(error_reason="invalid_calendar_date", matched_span=span, raw_candidate=compact_digits)
            if parsed > today_utc:
                return ParsedDOBResult(error_reason="future_date", matched_span=span, raw_candidate=compact_digits)
            return ParsedDOBResult(iso_date=parsed.isoformat(), matched_span=span, raw_candidate=compact_digits)
        return ParsedDOBResult(error_reason="invalid_calendar_date", matched_span=span, raw_candidate=compact_digits)

    # 6 or 7 digits ending in 4-digit birth year (e.g. 562007 from Hindi STT for 05-06-2007, or 1122003)
    yyyy = int(compact_digits[-4:])
    prefix = compact_digits[:-4]
    if yyyy < 1900 or yyyy > 2099:
        return ParsedDOBResult(error_reason="invalid_calendar_date", matched_span=span, raw_candidate=compact_digits)

    plausible: List[str] = []
    for split_idx in range(1, len(prefix)):
        d_str, m_str = prefix[:split_idx], prefix[split_idx:]
        if len(d_str) > 2 or len(m_str) > 2:
            continue
        dd, mm = int(d_str), int(m_str)
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            try:
                parsed = date(yyyy, mm, dd)
                validate_dob(parsed)
                formatted = parsed.strftime("%d-%m-%Y")
                if formatted not in plausible:
                    plausible.append(formatted)
            except (ValueError, HTTPException):
                continue

    if not plausible:
        return ParsedDOBResult(error_reason="invalid_calendar_date", matched_span=span, raw_candidate=compact_digits)
    if len(plausible) == 1:
        return ParsedDOBResult(
            ambiguous=True,
            error_reason="confirm_compact_date",
            matched_span=span,
            suggestions=plausible,
            raw_candidate=compact_digits,
        )
    return ParsedDOBResult(
        ambiguous=True,
        error_reason="ambiguous_compact_date",
        matched_span=span,
        suggestions=plausible,
        raw_candidate=compact_digits,
    )


def _blank_span(text: str, span: Tuple[int, int]) -> str:
    start, end = span
    return text[:start] + (" " * (end - start)) + text[end:]


def parse_dob_indian(raw_text: str, *, assume_dmy: bool = False) -> ParsedDOBResult:
    """Parse DOB deterministically supporting ISO, Indian DD/MM/YYYY, DD-MM-YYYY, and named months.

    - When ``assume_dmy`` is False (outside an established DD-MM-YYYY context), numeric dates where
      both day and month are <= 12 and differ (e.g. 04/07/2002) are marked ambiguous so the
      assistant requests clarification instead of guessing.
    - When ``assume_dmy`` is True (DD-MM-YYYY explicitly established by the registration workflow
      or structured DD-MM-YYYY input), numeric DD-MM-YYYY, DD/MM/YYYY, and space-separated
      DD MM YYYY dates are resolved deterministically in Indian day-first order.
    - Invalid calendar dates (e.g. 31/02/2002, 29/02/2001), missing years, and future/out-of-range
      DOBs are always rejected.
    """
    text = _normalize_spoken_dates_in_text(normalize_unicode_digits(raw_text.strip()))
    if not text:
        return ParsedDOBResult()

    candidates: List[Tuple[Tuple[int, int], str, Tuple[int, int, int]]] = []

    for m in _ISO_DATE_RE.finditer(text):
        candidates.append((m.span(), "iso", (int(m.group(1)), int(m.group(2)), int(m.group(3)))))

    for m in _DMY_DATE_RE.finditer(text):
        candidates.append((m.span(), "dmy", (int(m.group(4)), int(m.group(3)), int(m.group(1)))))  # (y, m_candidate, d_candidate)

    if assume_dmy:
        for m in _SPACE_DMY_DATE_RE.finditer(text):
            candidates.append((m.span(), "space_dmy", (int(m.group(3)), int(m.group(2)), int(m.group(1)))))

    for m in _NAMED_DMY_RE.finditer(text):
        month_num = MONTH_MAP[m.group(2).lower()]
        candidates.append((m.span(), "named", (int(m.group(3)), month_num, int(m.group(1)))))

    for m in _NAMED_MDY_RE.finditer(text):
        month_num = MONTH_MAP[m.group(1).lower()]
        candidates.append((m.span(), "named", (int(m.group(3)), month_num, int(m.group(2)))))

    if not candidates:
        if assume_dmy:
            compact_m = _COMPACT_DOB_RE.search(text)
            # Only treat 6-8 digits ending in a birth year (19xx/20xx) as compact DOB when no phone indicator
            if compact_m and not re.search(r"\b(?:phone|mobile|contact|tel|फ़ोन|मोबाइल|ಫೋನ್|ಮೊಬೈಲ್)\b", text, re.IGNORECASE):
                digits = compact_m.group(1)
                if digits[-4:].startswith(("19", "20")):
                    return _analyze_compact_dob(digits, compact_m.span())
        for pat in (
            _MISSING_YEAR_TWO_DIGIT_RE,
            _MISSING_YEAR_NUMERIC_RE,
            _MISSING_YEAR_NAMED_RE,
            _MISSING_YEAR_MDY_RE,
        ):
            missing_m = pat.search(text)
            if missing_m:
                return ParsedDOBResult(
                    error_reason="missing_year",
                    matched_span=missing_m.span(),
                )
        return ParsedDOBResult()

    # Sort by start offset and deduplicate overlapping spans cleanly.
    candidates.sort(key=lambda item: (item[0][0], -(item[0][1] - item[0][0])))
    deduped_candidates: List[Tuple[Tuple[int, int], str, Tuple[int, int, int]]] = []
    last_end = -1
    for item in candidates:
        if item[0][0] >= last_end:
            deduped_candidates.append(item)
            last_end = item[0][1]

    today_utc = datetime.now(timezone.utc).date()
    resolved_dates: List[Tuple[Tuple[int, int], date]] = []
    for span, kind, (year, month_or_second, day_or_first) in deduped_candidates:
        if kind in {"iso", "named"}:
            try:
                parsed = date(year, month_or_second, day_or_first)
            except ValueError:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
            if parsed > today_utc:
                return ParsedDOBResult(
                    error_reason="future_date",
                    matched_span=span,
                )
            try:
                validate_dob(parsed)
                resolved_dates.append((span, parsed))
            except HTTPException:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
        else:
            # DD/MM/YYYY, DD-MM-YYYY, or DD MM YYYY -> day_or_first is day, month_or_second is month
            p1, p2 = day_or_first, month_or_second
            if p1 == 0 or p2 == 0 or p2 > 12 or p1 > 31:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
            if p1 <= 12 and p2 <= 12 and p1 != p2 and not assume_dmy:
                return ParsedDOBResult(
                    ambiguous=True,
                    error_reason="ambiguous_date",
                    matched_span=span,
                )
            try:
                parsed = date(year, p2, p1)
            except ValueError:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
            if parsed > today_utc:
                return ParsedDOBResult(
                    error_reason="future_date",
                    matched_span=span,
                )
            try:
                validate_dob(parsed)
                resolved_dates.append((span, parsed))
            except HTTPException:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )

    distinct_iso = {d.isoformat() for _, d in resolved_dates}
    if len(distinct_iso) > 1:
        return ParsedDOBResult(
            ambiguous=True,
            error_reason="ambiguous_multiple_dates",
            matched_span=resolved_dates[0][0],
        )

    first_span, first_date = resolved_dates[0]
    return ParsedDOBResult(iso_date=first_date.isoformat(), matched_span=first_span)


def _strip_all_date_spans(text: str, *, include_space_dmy: bool = False) -> str:
    """Remove all date-like tokens from text so date fragments can never match phone patterns."""
    scrubbed = text
    patterns = [_ISO_DATE_RE, _DMY_DATE_RE, _NAMED_DMY_RE, _NAMED_MDY_RE]
    if include_space_dmy:
        patterns.append(_SPACE_DMY_DATE_RE)
    for pattern in patterns:
        for match in pattern.finditer(scrubbed):
            scrubbed = _blank_span(scrubbed, match.span())
    return scrubbed


def _extract_spoken_phone_candidate(text: str) -> Optional[str]:
    """Extract a spoken or mixed spoken+numeric phone candidate (EN/HI/KN) without truncating."""
    if _CLINICAL_MEASUREMENT_RE.search(text):
        return None
    tokens = [tok.strip(".,!?;:()[]") for tok in text.split() if tok.strip(".,!?;:()[]")]
    if not tokens:
        return None

    best_digits = ""
    i = 0
    while i < len(tokens):
        run_digits: List[str] = []
        run_spoken_tokens = 0
        j = i
        while j < len(tokens):
            low = tokens[j].lower()
            if low in _SPOKEN_MULTIPLIER_MAP and j + 1 < len(tokens):
                nxt = tokens[j + 1].lower()
                digit_val = _SPOKEN_PHONE_DIGIT_MAP.get(nxt)
                if digit_val is None and re.fullmatch(r"\d", nxt):
                    digit_val = nxt
                if digit_val is not None:
                    run_digits.append(digit_val * _SPOKEN_MULTIPLIER_MAP[low])
                    run_spoken_tokens += 2
                    j += 2
                    continue
                break
            if low in _SPOKEN_PHONE_DIGIT_MAP:
                run_digits.append(_SPOKEN_PHONE_DIGIT_MAP[low])
                run_spoken_tokens += 1
                j += 1
                continue
            if re.fullmatch(r"\+?\d+", tokens[j]):
                run_digits.append(tokens[j])
                j += 1
                continue
            break

        if run_spoken_tokens > 0 and run_digits:
            joined = "".join(run_digits)
            if len(re.sub(r"\D", "", joined)) > len(re.sub(r"\D", "", best_digits)):
                best_digits = joined
            i = max(j, i + 1)
        else:
            i += 1

    digit_count = len(re.sub(r"\D", "", best_digits))
    if digit_count >= 7:
        return best_digits
    return None


_BARE_NAME_REJECT_RE = re.compile(
    r"^(?:"
    r"hi|hello|hey|namaste|namaskara|good\s+(?:morning|afternoon|evening)"
    r"|yes|yeah|yep|no|nope|ok|okay|sure|thanks|thank\s+you|please|help|repeat|sorry|cancel|stop|confirm|proceed"
    r"|i\s+(?:agree|consent|confirm|decline|want|need|would|have|am)"
    r"|(?:book|schedule|reschedule|cancel|check|show|find|need|want)\b.*"
    r"|(?:cardiology|primary\s+care|general\s+medicine|pediatrics|paediatrics|orthopedics|orthopaedics|dermatology|urgent\s+care|ent|neurology|ophthalmology|gynecology|dental)"
    r"|(?:appointment|doctor|slot|report|lab|test|billing|insurance|visiting\s+hours|hours|address|directions|parking|callback|human|receptionist|staff|today|tomorrow)"
    r")$",
    re.IGNORECASE,
)
_BARE_NAME_EDGE_LABELS_RE = re.compile(
    r"(?:^|\s)(?:my\s+)?(?:dob|date\s+of\s+birth|birth\s+date|born(?:\s+on)?|phone(?:\s+number)?|mobile(?:\s+number)?|contact(?:\s+number)?|tel(?:ephone)?|email|e-mail|जन्म(?:\s+तिथि)?|फ़ोन|फोन|मोबाइल|ಹುಟ್ಟಿದ(?:\s+ದಿನಾಂಕ)?|ಫೋನ್|ಮೊಬೈಲ್)(?:\s*(?:is|:|=|है|ಆಗಿದೆ))?(?=\s|$)",
    re.IGNORECASE,
)


def _clean_extracted_name(
    raw_name: str,
    *,
    strip_trailing_conjunction: bool = False,
) -> Tuple[Optional[str], bool]:
    """Strip conversational trailing clauses while preserving legitimate compound names & initials.

    Returns (cleaned_name_or_none, is_incomplete_conjunction).
    """
    candidate = " ".join(raw_name.strip().split())
    # Strip trailing sentence punctuation, preserving single-letter initial periods like "A."
    candidate = re.sub(r"[,;:!?]+$", "", candidate).strip()
    if candidate.endswith(".") and not re.search(r"(?:^|\s)[A-Za-z]\.$", candidate):
        candidate = candidate[:-1].strip()

    # Cut trailing conversational clauses ("and I want an appointment", "please", "for cardiology")
    candidate = _NAME_TRAILING_CLAUSE_RE.sub("", candidate).strip()
    candidate = re.sub(r"[,;:!?]+$", "", candidate).strip()
    if candidate.endswith(".") and not re.search(r"(?:^|\s)[A-Za-z]\.$", candidate):
        candidate = candidate[:-1].strip()

    # Check for dangling incomplete conjunction ("My name is Maya and").
    # If another demographic field (DOB/phone/email) was already stripped from this utterance,
    # the conjunction simply joined the name to that field ("My name is Aarav Sharma and 05-06-2007").
    if _NAME_DANGLING_CONJUNCTION_RE.search(candidate):
        if strip_trailing_conjunction:
            candidate = _NAME_DANGLING_CONJUNCTION_RE.sub("", candidate).strip()
            candidate = re.sub(r"[,;:!?]+$", "", candidate).strip()
        else:
            return None, True

    # Strip trailing Hindi/Kannada copulas if left behind
    candidate = re.sub(r"\s+(?:है|हैं|हूँ|हूं|ಆಗಿದೆ|ಇದೆ)$", "", candidate).strip()

    if not candidate or _NAME_NON_NAME_PREFIX_RE.match(candidate):
        return None, False

    return candidate, False


def extract_local_demographics(
    user_text: str,
    fsm_state: str = "REGISTERING",
    *,
    assume_dmy: bool = False,
) -> LocalDemographicExtraction:
    """Deterministically extract and validate registration fields without calling Gemini."""
    result = LocalDemographicExtraction()
    raw = " ".join(normalize_unicode_digits((user_text or "").strip()).split())
    raw = _normalize_spoken_dates_in_text(raw)
    if not raw:
        return result

    scrubbed = raw

    # 1. Email first (and mask before phone/name scan)
    email_m = _EMAIL_RE.search(scrubbed)
    if email_m:
        try:
            norm_email = normalize_email(email_m.group(1))
            if norm_email:
                result.email = norm_email
        except HTTPException:
            result.validation_errors.append("email")
        scrubbed = _blank_span(scrubbed, email_m.span())

    # 2. DOB parsing in registration context or when explicitly labeled
    has_dob_cue = bool(re.search(r"\b(?:dob|date\s+of\s+birth|birth\s+date|born|dd[-/.]mm[-/.]yyyy)\b", raw, re.IGNORECASE))
    effective_assume_dmy = assume_dmy or bool(re.search(r"\bdd[-/.]mm[-/.]yyyy\b", raw, re.IGNORECASE))
    dob_error_span: Optional[Tuple[int, int]] = None
    if fsm_state in {"REGISTERING", "IDENTIFYING", "CONFIRMING_REGISTRATION"} or has_dob_cue:
        dob_res = parse_dob_indian(raw, assume_dmy=effective_assume_dmy)
        if dob_res.iso_date:
            result.dob = dob_res.iso_date
        elif dob_res.ambiguous:
            result.dob_ambiguous = True
            result.dob_error_detail = dob_res.error_reason
            result.dob_suggestions = list(dob_res.suggestions)
            result.dob_raw_candidate = dob_res.raw_candidate
            result.validation_errors.append("dob_ambiguous")
            dob_error_span = dob_res.matched_span
        elif dob_res.error_reason:
            result.dob_error_detail = dob_res.error_reason
            result.dob_raw_candidate = dob_res.raw_candidate
            result.validation_errors.append("dob")
            dob_error_span = dob_res.matched_span

    # Always strip all date-like spans before scanning for phone numbers!
    scrubbed = _strip_all_date_spans(scrubbed, include_space_dmy=effective_assume_dmy)
    if dob_error_span is not None:
        scrubbed = _blank_span(scrubbed, dob_error_span)

    # 3. Phone extraction from date-free & email-free text
    phone_candidate: Optional[str] = None
    phone_span: Optional[Tuple[int, int]] = None
    is_clinical_statement = bool(_CLINICAL_MEASUREMENT_RE.search(scrubbed))

    labeled_phone_m = _LABELED_PHONE_RE.search(scrubbed)
    if labeled_phone_m:
        phone_candidate = labeled_phone_m.group(1).strip()
        phone_span = labeled_phone_m.span(1)
    elif not is_clinical_statement:
        standalone_m = _STANDALONE_PHONE_RE.search(scrubbed)
        if standalone_m:
            phone_candidate = standalone_m.group(1).strip()
            phone_span = standalone_m.span(1)
        else:
            spoken_phone = _extract_spoken_phone_candidate(scrubbed)
            if spoken_phone:
                phone_candidate = spoken_phone
            elif (
                re.fullmatch(r"[\d\s\-()+]{3,24}[.,!?]?", scrubbed.strip())
                and any(ch.isdigit() for ch in scrubbed)
                and not result.dob
                and not result.dob_ambiguous
                and "dob" not in result.validation_errors
            ):
                # Standalone invalid numeric input during registration (e.g. "123", "990000772", "99000077221.")
                phone_candidate = scrubbed.strip()

    if phone_candidate:
        try:
            result.phone = normalize_synthetic_phone(phone_candidate)
        except HTTPException:
            result.validation_errors.append("phone")
        if phone_span:
            scrubbed = _blank_span(scrubbed, phone_span)

    # 4. Full name extraction supporting common expressions while stripping trailing conversational clauses
    has_other_demographics = bool(
        result.dob or result.phone or result.email or dob_error_span is not None
    )
    matched_name = False
    for name_pat in _NAME_EXPRESSIONS:
        name_m = name_pat.search(scrubbed)
        if name_m:
            raw_candidate_name = name_m.group(1).strip()
            cleaned_name, is_incomplete = _clean_extracted_name(
                raw_candidate_name,
                strip_trailing_conjunction=has_other_demographics,
            )
            if is_incomplete:
                matched_name = True
                if "full_name" not in result.validation_errors:
                    result.validation_errors.append("full_name")
                break
            if not cleaned_name:
                continue
            matched_name = True
            try:
                result.full_name = normalize_full_name(cleaned_name)
            except HTTPException:
                result.validation_errors.append("full_name")
            break

    if not matched_name:
        invalid_name_m = _LABELED_INVALID_NAME_RE.search(scrubbed)
        if invalid_name_m and not re.match(r"^[A-Za-z]", invalid_name_m.group(1)):
            result.validation_errors.append("full_name")
            matched_name = True

    # 4b. Bare name fallback in active registration states (e.g. "Aarav Sharma 05-06-2007" or "Aarav Sharma")
    if (
        not matched_name
        and fsm_state in {"REGISTERING", "IDENTIFYING", "CONFIRMING_REGISTRATION"}
        and not is_clinical_statement
    ):
        residual = _BARE_NAME_EDGE_LABELS_RE.sub(" ", scrubbed)
        residual = re.sub(r"^[\s,;:|\-/–—]+|[\s,;:|\-/–—]+$", "", residual)
        residual = " ".join(residual.split())
        if residual and not any(ch.isdigit() for ch in residual):
            cleaned_bare, is_incomplete_bare = _clean_extracted_name(
                residual,
                strip_trailing_conjunction=has_other_demographics,
            )
            if cleaned_bare and not is_incomplete_bare:
                words = cleaned_bare.split()
                if (
                    1 <= len(words) <= 5
                    and (len(words) >= 2 or has_other_demographics or len(cleaned_bare) >= 3)
                    and not _BARE_NAME_REJECT_RE.match(cleaned_bare)
                ):
                    try:
                        result.full_name = normalize_full_name(cleaned_bare)
                    except HTTPException:
                        pass

    return result
