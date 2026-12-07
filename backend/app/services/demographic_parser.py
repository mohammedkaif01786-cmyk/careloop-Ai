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
}

_MONTH_NAMES_RE = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})([/-])(\d{1,2})\2(\d{4})(?!\d)")
_NAMED_DMY_RE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s,.-]+({_MONTH_NAMES_RE})[\s,.-]+(\d{{4}})\b",
    re.IGNORECASE,
)
_NAMED_MDY_RE = re.compile(
    rf"\b({_MONTH_NAMES_RE})[\s]+(\d{{1,2}})(?:st|nd|rd|th)?(?:,|\s)+(\d{{4}})\b",
    re.IGNORECASE,
)

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

_LABELED_PHONE_RE = re.compile(
    r"\b(?:my\s+)?(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact(?:\s+number)?|tel(?:ephone)?)"
    r"\s*(?::|=|\bis\b)?\s*(\+?\d[\d\s\-().]{4,20}\d|\+?\d{3,15})\b",
    re.IGNORECASE,
)
_STANDALONE_PHONE_RE = re.compile(
    r"(?<![/\d.-])(\+\d[\d\s\-()]{8,18}\d|\b(?:0091|91|0)?[6-9]\d{4}[\s\-]?\d{5}\b|\b\d{3}[\s\-]?\d{3}[\s\-]?\d{4}\b)(?![/\d.-])"
)

_NAME_EXPRESSIONS: List[re.Pattern[str]] = [
    re.compile(
        r"\bmy\s+(?:full\s+)?name\s+is\s+"
        r"([A-Za-z][A-Za-z\s\-'.]{1,60}?)"
        r"(?=\s*(?:,|;|\||\n|\.|\b(?:dob|date\s+of\s+birth|birth\s+date|born|phone|mobile|contact|tel|email|e-mail|and\s+(?:my|born|dob|phone|email))\b|$))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:full\s+name|patient\s+name|name)\s*(?::|=|\bis\b)?\s+"
        r"([A-Za-z][A-Za-z\s\-'.]{1,60}?)"
        r"(?=\s*(?:,|;|\||\n|\.|\b(?:dob|date\s+of\s+birth|birth\s+date|born|phone|mobile|contact|tel|email|e-mail)\b|$))",
        re.IGNORECASE,
    ),
]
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


def _blank_span(text: str, span: Tuple[int, int]) -> str:
    start, end = span
    return text[:start] + (" " * (end - start)) + text[end:]


def parse_dob_indian(raw_text: str) -> ParsedDOBResult:
    """Parse DOB deterministically supporting ISO, Indian DD/MM/YYYY, DD-MM-YYYY, and named months.

    - Unambiguous DD/MM/YYYY (e.g. 15/06/2002) resolves deterministically via Indian day-first order.
    - Dates where both day and month are <= 12 and differ (e.g. 04/07/2002) are marked ambiguous
      so the assistant requests explicit confirmation (YYYY-MM-DD or month name) instead of guessing.
    - Invalid calendar dates (e.g. 31/02/2002, 2002-02-30) or out-of-range DOBs are rejected.
    """
    text = raw_text.strip()
    if not text:
        return ParsedDOBResult()

    candidates: List[Tuple[Tuple[int, int], str, Tuple[int, int, int]]] = []

    for m in _ISO_DATE_RE.finditer(text):
        candidates.append((m.span(), "iso", (int(m.group(1)), int(m.group(2)), int(m.group(3)))))

    for m in _DMY_DATE_RE.finditer(text):
        candidates.append((m.span(), "dmy", (int(m.group(4)), int(m.group(3)), int(m.group(1)))))  # (y, m_candidate, d_candidate)

    for m in _NAMED_DMY_RE.finditer(text):
        month_num = MONTH_MAP[m.group(2).lower()]
        candidates.append((m.span(), "named", (int(m.group(3)), month_num, int(m.group(1)))))

    for m in _NAMED_MDY_RE.finditer(text):
        month_num = MONTH_MAP[m.group(1).lower()]
        candidates.append((m.span(), "named", (int(m.group(3)), month_num, int(m.group(2)))))

    if not candidates:
        return ParsedDOBResult()

    # Sort by start offset and keep first match if multiple non-overlapping dates are distinct.
    candidates.sort(key=lambda item: item[0][0])

    resolved_dates: List[Tuple[Tuple[int, int], date]] = []
    for span, kind, (year, month_or_second, day_or_first) in candidates:
        if kind in {"iso", "named"}:
            try:
                parsed = date(year, month_or_second, day_or_first)
                validate_dob(parsed)
                resolved_dates.append((span, parsed))
            except (ValueError, HTTPException):
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
        else:
            # DD/MM/YYYY or DD-MM-YYYY -> day_or_first is first group, month_or_second is second group
            p1, p2 = day_or_first, month_or_second
            if p1 == 0 or p2 == 0 or p2 > 12 or p1 > 31:
                return ParsedDOBResult(
                    error_reason="invalid_calendar_date",
                    matched_span=span,
                )
            if p1 <= 12 and p2 <= 12 and p1 != p2:
                return ParsedDOBResult(
                    ambiguous=True,
                    error_reason="ambiguous_date",
                    matched_span=span,
                )
            try:
                parsed = date(year, p2, p1)
                validate_dob(parsed)
                resolved_dates.append((span, parsed))
            except (ValueError, HTTPException):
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


def _strip_all_date_spans(text: str) -> str:
    """Remove all date-like tokens from text so date fragments can never match phone patterns."""
    scrubbed = text
    for pattern in (_ISO_DATE_RE, _DMY_DATE_RE, _NAMED_DMY_RE, _NAMED_MDY_RE):
        for match in pattern.finditer(scrubbed):
            scrubbed = _blank_span(scrubbed, match.span())
    return scrubbed


def extract_local_demographics(user_text: str, fsm_state: str = "REGISTERING") -> LocalDemographicExtraction:
    """Deterministically extract and validate registration fields without calling Gemini."""
    result = LocalDemographicExtraction()
    raw = " ".join((user_text or "").strip().split())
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
    has_dob_cue = bool(re.search(r"\b(?:dob|date\s+of\s+birth|birth\s+date|born)\b", raw, re.IGNORECASE))
    if fsm_state in {"REGISTERING", "IDENTIFYING"} or has_dob_cue:
        dob_res = parse_dob_indian(raw)
        if dob_res.iso_date:
            result.dob = dob_res.iso_date
        elif dob_res.ambiguous:
            result.dob_ambiguous = True
            result.dob_error_detail = dob_res.error_reason
            result.validation_errors.append("dob_ambiguous")
        elif dob_res.error_reason:
            result.dob_error_detail = dob_res.error_reason
            result.validation_errors.append("dob")

    # Always strip all date-like spans before scanning for phone numbers!
    scrubbed = _strip_all_date_spans(scrubbed)

    # 3. Phone extraction from date-free & email-free text
    phone_candidate: Optional[str] = None
    phone_span: Optional[Tuple[int, int]] = None

    labeled_phone_m = _LABELED_PHONE_RE.search(scrubbed)
    if labeled_phone_m:
        phone_candidate = labeled_phone_m.group(1).strip()
        phone_span = labeled_phone_m.span(1)
    else:
        standalone_m = _STANDALONE_PHONE_RE.search(scrubbed)
        if standalone_m:
            phone_candidate = standalone_m.group(1).strip()
            phone_span = standalone_m.span(1)
        elif re.fullmatch(r"[\d\s\-()+]{3,20}", scrubbed.strip()) and any(ch.isdigit() for ch in scrubbed):
            # Standalone invalid numeric input during registration (e.g. "123")
            phone_candidate = scrubbed.strip()

    if phone_candidate:
        try:
            result.phone = normalize_synthetic_phone(phone_candidate)
        except HTTPException:
            result.validation_errors.append("phone")
        if phone_span:
            scrubbed = _blank_span(scrubbed, phone_span)

    # 4. Full name extraction supporting common expressions
    matched_name = False
    for name_pat in _NAME_EXPRESSIONS:
        name_m = name_pat.search(scrubbed)
        if name_m:
            candidate_name = name_m.group(1).strip()
            matched_name = True
            try:
                result.full_name = normalize_full_name(candidate_name)
            except HTTPException:
                result.validation_errors.append("full_name")
            break

    if not matched_name:
        invalid_name_m = _LABELED_INVALID_NAME_RE.search(scrubbed)
        if invalid_name_m and not re.match(r"^[A-Za-z]", invalid_name_m.group(1)):
            result.validation_errors.append("full_name")

    return result
