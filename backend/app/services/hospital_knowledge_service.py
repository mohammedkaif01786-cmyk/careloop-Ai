"""Grounded, deterministic Hospital Knowledge Base & Approved Answers service (Phase 2).

All answers come strictly from the versioned synthetic demo policy fixture
(`backend/app/data/hospital_knowledge_base.json`). The LLM is never allowed to
invent hospital addresses, prices, policies, or clinical test-preparation advice.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.knowledge import (
    KnowledgeAnswerMetadata,
    KnowledgeCategoriesResponse,
    KnowledgeClinicSummary,
    KnowledgeEntrySummary,
    KnowledgeQueryResponse,
    StaffKnowledgeCatalogResponse,
)
from app.schemas.safety import ClinicalClassification
from app.services.clinical_safety import (
    CLINICAL_ADVICE_BOUNDARY_MESSAGE,
    EMERGENCY_112_GUIDANCE,
    UNCERTAIN_CLINICAL_MESSAGE,
    classify_patient_input,
)
from app.services.localization import normalize_language_code

_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "hospital_knowledge_base.json"

_SUPPORTED_CATEGORIES: List[str] = [
    "directions",
    "visiting_hours",
    "billing",
    "insurance",
    "test_preparation",
    "sample_collection",
    "policies",
]

# Booking/registration phrases that must NOT be hijacked as pure info queries
_BOOKING_ACTION_RE = re.compile(
    r"\b(?:book\s+(?:an?\s+)?appointment|schedule\s+(?:an?\s+)?appointment|i\s+want\s+to\s+book|"
    r"need\s+(?:an?\s+)?appointment|register\s+me|my\s+name\s+is|i\s+consent|grant\s+consent)\b",
    re.IGNORECASE,
)

# Clinical test-preparation questions that MUST NOT be answered with model-generated clinical advice
_CLINICAL_TEST_PREP_RE = re.compile(
    r"\b(?:fast(?:ing)?|empty\s+stomach|how\s+many\s+hours\s+(?:to\s+)?fast|stop\s+(?:my\s+)?(?:medicine|medication|pills|tablets|insulin|metformin|blood\s+pressure)|"
    r"take\s+(?:my\s+)?(?:medicine|medication|pills)\s+before|drink\s+water\s+before\s+(?:the\s+)?(?:blood|lab|ultrasound|scan|test)|"
    r"lipid\s+profile\s+prep|glucose\s+tolerance\s+prep|fasting\s+blood\s+sugar\s+prep)\b"
    r"|उपवास|खाली\s*पेट|दवा\s*बंद|ಉಪವಾಸ|ಖಾಲಿ\s*ಹೊಟ್ಟೆ|ಔಷಧಿ\s*ನಿಲ್ಲಿಸ",
    re.IGNORECASE,
)

# Patient-specific financial/billing queries that are protected and outside Phase 2 public scope
_PATIENT_SPECIFIC_FINANCIAL_RE = re.compile(
    r"\b(?:my\s+(?:bill|invoice|receipt\s+amount|balance|dues|payment\s+status|claim\s+status|insurance\s+approval|reimbursement\s+status)|"
    r"how\s+much\s+do\s+i\s+owe|did\s+my\s+insurance\s+(?:approve|cover)|is\s+my\s+(?:policy|insurance)\s+approved|"
    r"[a-z]+(?:'s|s')\s+(?:bill|invoice|balance|dues|claim)|invoice\s+for\s+[a-z]+)\b"
    r"|मेरा\s+बिल|मेरा\s+बकाया|ನನ್ನ\s+ಬಿಲ್|ನನ್ನ\s+ಬಾಕಿ",
    re.IGNORECASE,
)

# Unlisted diagnostic/procedure price queries (never fabricate prices!)
_UNLISTED_COST_RE = re.compile(
    r"\b(?:mri|ct\s*scan|x-?ray|ultrasound|ecg|echo|blood\s+test|surgery|operation|biopsy|endoscopy|angioplasty|package)\b"
    r".*\b(?:cost|price|fee|fees|charge|charges|rate|rates|how\s+much)\b"
    r"|\b(?:cost|price|fee|fees|charge|charges|rate|rates|how\s+much)\b"
    r".*\b(?:mri|ct\s*scan|x-?ray|ultrasound|ecg|echo|blood\s+test|surgery|operation|biopsy|endoscopy|angioplasty|package)\b",
    re.IGNORECASE,
)

# General hospital info intent triggers (EN / HI / KN)
_KNOWLEDGE_INTENT_RE = re.compile(
    r"(?:"
    r"\b(?:where\s+is|directions?\b|location\b|address\b|which\s+floor|floor\b|parking\b|wheelchair|porter\b|accessibility|entrance\b|check[\s-]?in\s+(?:location|instructions?|policy))\b"
    r"|\b(?:visiting\s+hours?|visitor\s+hours?|visitor\s+policy|hospital\s+timings?|clinic\s+(?:hours?|timings?)|opd\s+(?:hours?|timings?)|weekend\s+(?:hours?|timings?|policy)|holiday\s+(?:hours?|policy)|open\s+on\s+(?:saturday|sunday))\b"
    r"|\b(?:companion\s+policy|accompany\s+me|come\s+with\s+me|attendant\s+policy|hospital\s+polic(?:y|ies)|department\s+restrictions?)\b"
    r"|\b(?:billing\b|consultation\s+fee|fees?\b|how\s+much\s+(?:is|does|for)\b|payment\s+methods?|cost\s+estimate|insurance\b|cashless\b|tpa\b|pre[\s-]?approval|reimbursement)\b"
    r"|\b(?:sample\s+collection|submit\s+(?:a\s+)?(?:lab(?:oratory)?\s+)?sample|lab(?:oratory)?\s+timings?|diagnostics?\s+(?:timings?|location|counter)|test\s+prep(?:aration)?|preparation\s+instructions?|required\s+documents?)\b"
    r"|\b(?:cafeteria|canteen|pharmacy\s+hours?|ambulance\s+fee|valet\s+parking|wifi\s+password|atm\s+inside)\b"
    r"|कहां\s*है|कहाँ\s*है|पता\b|मंजिल|पार्किंग|मिलने\s+का\s+समय|वीकेंड|सप्ताहांत|सहयात्री|मेरे\s+साथ\s+आ|फीस|शुल्क|बिलिंग|बीमा|सैंपल\s+कलेक्शन|जांच\s+की\s+तैयारी|अस्पताल\s+नीति"
    r"|ಎಲ್ಲಿದೆ|ವಿಳಾಸ|ಮಹಡಿ|ಪಾರ್ಕಿಂಗ್|ಭೇಟಿ\s+ಸಮಯ|ವಾರಾಂತ್ಯ|ನನ್ನೊಂದಿಗೆ\s+ಬರಬಹುದೇ|ಶುಲ್ಕ|ಬಿಲ್ಲಿಂಗ್|ವಿಮೆ|ಸ್ಯಾಂಪಲ್\s+ಕಲೆಕ್ಷನ್|ಪರೀಕ್ಷಾ\s+ಸಿದ್ಧತೆ|ಆಸ್ಪತ್ರೆ\s+ನೀತಿ"
    r")",
    re.IGNORECASE,
)

_TRANSLATION_FALLBACK_PREFIX: Dict[str, str] = {
    "hi-IN": "नोट: यह विशिष्ट डेमो नीति प्रविष्टि अभी केवल अंग्रेज़ी में उपलब्ध है (अनुवाद उपलब्ध नहीं है):\n",
    "kn-IN": "ಸೂಚನೆ: ಈ ನಿರ್ದಿಷ್ಟ ಡೆಮೋ ನೀತಿ ಮಾಹಿತಿ ಪ್ರಸ್ತುತ ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ ಮಾತ್ರ ಲಭ್ಯವಿದೆ (ಅನುವಾದ ಲಭ್ಯವಿಲ್ಲ):\n",
}

_CLINICAL_PREP_MESSAGE: Dict[str, str] = {
    "en-IN": (
        "For your safety, this automated receptionist cannot provide clinical test preparation instructions "
        "(such as fasting hours, diet restrictions, or medication changes). Please confirm reviewed preparation "
        "instructions directly with our Diagnostics team or your ordering doctor."
    ),
    "hi-IN": (
        "आपकी सुरक्षा के लिए, यह स्वचालित सहायक चिकित्सीय जांच तैयारी के निर्देश (जैसे उपवास के घंटे या दवाओं में बदलाव) "
        "नहीं दे सकता। कृपया सटीक तैयारी निर्देशों के लिए सीधे डायग्नोस्टिक्स टीम या अपने डॉक्टर से पुष्टि करें।"
    ),
    "kn-IN": (
        "ನಿಮ್ಮ ಸುರಕ್ಷತೆಗಾಗಿ, ಈ ಸ್ವಯಂಚಾಲಿತ ಸಹಾಯಕ ವೈದ್ಯಕೀಯ ಪರೀಕ್ಷಾ ಸಿದ್ಧತೆ ಸೂಚನೆಗಳನ್ನು (ಉಪವಾಸದ ಅವಧಿ ಅಥವಾ ಔಷಧಿ ಬದಲಾವಣೆ) "
        "ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಡಯಾಗ್ನೋಸ್ಟಿಕ್ಸ್ ತಂಡ ಅಥವಾ ನಿಮ್ಮ ವೈದ್ಯರಿಂದ ನೇರವಾಗಿ ದೃಢಪಡಿಸಿಕೊಳ್ಳಿ."
    ),
}

_PATIENT_SPECIFIC_FINANCIAL_MESSAGE: Dict[str, str] = {
    "en-IN": (
        "For privacy and accuracy, this assistant cannot look up individual patient invoices, account balances, "
        "or personal insurance claim approvals. Please contact our Ground Floor Billing & Insurance Desk staff "
        "with your photo ID for patient-specific financial assistance."
    ),
    "hi-IN": (
        "गोपनीयता और सटीकता के लिए, यह सहायक व्यक्तिगत मरीज बिल, बकाया राशि या बीमा क्लेम की स्थिति नहीं देख सकता। "
        "कृपया अपने फोटो आईडी के साथ ग्राउंड फ्लोर बिलिंग व बीमा डेस्क स्टाफ से संपर्क करें।"
    ),
    "kn-IN": (
        "ಗೌಪ್ಯತೆ ಮತ್ತು ನಿಖರತೆಗಾಗಿ, ಈ ಸಹಾಯಕ ವೈಯಕ್ತಿಕ ರೋಗಿಗಳ ಬಿಲ್, ಬಾಕಿ ಅಥವಾ ವಿಮೆ ಕ್ಲೈಮ್ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. "
        "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಗುರುತಿನ ಚೀಟಿಯೊಂದಿಗೆ ನೆಲ ಮಹಡಿ ಬಿಲ್ಲಿಂಗ್ ಮತ್ತು ವಿಮೆ ಡೆಸ್ಕ್ ಸಿಬ್ಬಂದಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."
    ),
}

_UNLISTED_COST_MESSAGE: Dict[str, str] = {
    "en-IN": (
        "I only have indicative synthetic demo consultation fees (Primary Care ₹500, Pediatrics ₹600, Urgent Care ₹750, "
        "Cardiology ₹900) and cannot quote diagnostic scan, procedure, or package prices. "
        "Please contact our Billing Desk staff for an official cost estimate."
    ),
    "hi-IN": (
        "मेरे पास केवल संकेतात्मक डेमो ओपीडी परामर्श शुल्क की जानकारी है; मैं जांच, स्कैन या प्रक्रिया के शुल्क नहीं बता सकता। "
        "आधिकारिक अनुमान के लिए कृपया बिलिंग डेस्क स्टाफ से संपर्क करें।"
    ),
    "kn-IN": (
        "ನನ್ನ ಬಳಿ ಕೇವಲ ಸೂಚಕ ಡೆಮೋ ಓಪಿಡಿ ಸಮಾಲೋಚನೆ ಶುಲ್ಕದ ಮಾಹಿತಿ ಇದೆ; ಸ್ಕ್ಯಾನ್ ಅಥವಾ ಪರೀಕ್ಷಾ ದರಗಳನ್ನು ನೀಡಲು ಸಾಧ್ಯವಿಲ್ಲ. "
        "ಅಧಿಕೃತ ಅಂದಾಜಿಗಾಗಿ ದಯವಿಟ್ಟು ಬಿಲ್ಲಿಂಗ್ ಡೆಸ್ಕ್ ಸಿಬ್ಬಂದಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."
    ),
}

_CLINIC_CLARIFICATION_MESSAGE: Dict[str, str] = {
    "en-IN": (
        "We have two synthetic demo clinics: CareLoop Central Primary & Specialty Clinic and "
        "CareLoop Northside Urgent & Family Care. Which clinic would you like directions for?"
    ),
    "hi-IN": (
        "हमारे पास दो डेमो क्लीनिक हैं: CareLoop Central Primary & Specialty Clinic और "
        "CareLoop Northside Urgent & Family Care। आप किस क्लीनिक के बारे में जानकारी चाहते हैं?"
    ),
    "kn-IN": (
        "ನಮ್ಮಲ್ಲಿ ಎರಡು ಡೆಮೋ ಕ್ಲಿನಿಕ್‌ಗಳಿವೆ: CareLoop Central Primary & Specialty Clinic ಮತ್ತು "
        "CareLoop Northside Urgent & Family Care. ನಿಮಗೆ ಯಾವ ಕ್ಲಿನಿಕ್‌ನ ಮಾರ್ಗದರ್ಶನ ಬೇಕು?"
    ),
}

_UNKNOWN_HOSPITAL_MESSAGE: Dict[str, str] = {
    "en-IN": (
        "I do not have an approved hospital policy record for that specific question. "
        "I can help with clinic directions, visiting hours, companion policies, demo consultation fees, "
        "insurance desk info, and sample collection timings — or I can connect you with our Reception staff."
    ),
    "hi-IN": (
        "मेरे पास इस विशेष प्रश्न के लिए स्वीकृत अस्पताल नीति रिकॉर्ड उपलब्ध नहीं है। "
        "मैं क्लीनिक दिशा-निर्देश, मिलने के समय, सहयात्री नीति, डेमो शुल्क, बीमा डेस्क और सैंपल कलेक्शन समय में मदद कर सकता हूँ — "
        "या मैं आपको रिसेप्शन स्टाफ से जोड़ सकता हूँ।"
    ),
    "kn-IN": (
        "ಈ ನಿರ್ದಿಷ್ಟ ಪ್ರಶ್ನೆಗೆ ನನ್ನ ಬಳಿ ಅನುಮೋದಿತ ಆಸ್ಪತ್ರೆ ನೀತಿ ದಾಖಲೆ ಲಭ್ಯವಿಲ್ಲ. "
        "ನಾನು ಕ್ಲಿನಿಕ್ ಮಾರ್ಗದರ್ಶನ, ಭೇಟಿ ಸಮಯ, ಜೊತೆಗಾರರ ನೀತಿ, ಡೆಮೋ ಶುಲ್ಕ, ವಿಮೆ ಡೆಸ್ಕ್ ಮತ್ತು ಸ್ಯಾಂಪಲ್ ಕಲೆಕ್ಷನ್ ಸಮಯದಲ್ಲಿ ಸಹಾಯ ಮಾಡಬಹುದು — "
        "ಅಥವಾ ನಮ್ಮ ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿಯೊಂದಿಗೆ ಸಂಪರ್ಕಿಸಬಹುದು."
    ),
}


@lru_cache(maxsize=1)
def load_knowledge_base() -> Dict[str, Any]:
    """Load and cache the versioned synthetic hospital knowledge base fixture."""
    with _KB_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def get_knowledge_categories_catalog() -> KnowledgeCategoriesResponse:
    """Return public read-only catalog of supported categories and synthetic demo clinics."""
    kb = load_knowledge_base()
    clinics = [
        KnowledgeClinicSummary(
            clinic_id=c["clinic_id"],
            clinic_key=c["clinic_key"],
            clinic_name=c["clinic_name"],
            departments=list(c.get("departments") or []),
            is_synthetic_demo=True,
        )
        for c in kb.get("clinics", [])
    ]
    return KnowledgeCategoriesResponse(
        kb_version=kb["kb_version"],
        effective_date=kb["effective_date"],
        is_synthetic_demo=bool(kb.get("is_synthetic_demo", True)),
        synthetic_demo_notice=kb["synthetic_demo_notice"],
        categories=list(_SUPPORTED_CATEGORIES),
        clinics=clinics,
    )


def get_staff_knowledge_catalog() -> StaffKnowledgeCatalogResponse:
    """Return authenticated read-only staff visibility of all knowledge entries & metadata."""
    kb = load_knowledge_base()
    clinics = [
        KnowledgeClinicSummary(
            clinic_id=c["clinic_id"],
            clinic_key=c["clinic_key"],
            clinic_name=c["clinic_name"],
            departments=list(c.get("departments") or []),
            is_synthetic_demo=True,
        )
        for c in kb.get("clinics", [])
    ]
    entries = [
        KnowledgeEntrySummary(
            entry_id=e["entry_id"],
            clinic_id=e["clinic_id"],
            clinic_name=e["clinic_name"],
            department=e["department"],
            category=e["category"],
            aliases=list(e.get("aliases") or []),
            supported_languages=sorted(list((e.get("answers") or {}).keys())),
            source_reference=e["source_reference"],
            version=e["version"],
            review_status=e["review_status"],
            effective_date=e["effective_date"],
            escalation_destination=e["escalation_destination"],
            is_synthetic_demo=bool(e.get("is_synthetic_demo", True)),
        )
        for e in kb.get("entries", [])
    ]
    return StaffKnowledgeCatalogResponse(
        kb_version=kb["kb_version"],
        effective_date=kb["effective_date"],
        is_synthetic_demo=bool(kb.get("is_synthetic_demo", True)),
        review_status=kb.get("review_status", "synthetic_demo_fixture"),
        categories=list(_SUPPORTED_CATEGORIES),
        clinics=clinics,
        total_entries=len(entries),
        entries=entries,
    )


def is_hospital_knowledge_intent(text: str) -> bool:
    """Return True when the utterance is a hospital information / policy query rather than booking intake."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if _BOOKING_ACTION_RE.search(cleaned):
        return False
    return bool(
        _CLINICAL_TEST_PREP_RE.search(cleaned)
        or _PATIENT_SPECIFIC_FINANCIAL_RE.search(cleaned)
        or _UNLISTED_COST_RE.search(cleaned)
        or _KNOWLEDGE_INTENT_RE.search(cleaned)
    )


def _detect_clinic_key(text: str, clinic_id: Optional[str], clinics: List[Dict[str, Any]]) -> Optional[str]:
    """Identify explicit clinic selection by UUID, clinic_key, or text mention."""
    if clinic_id:
        cid_low = clinic_id.strip().lower()
        for c in clinics:
            if c["clinic_id"].lower() == cid_low or c["clinic_key"].lower() == cid_low:
                return c["clinic_key"]
    low = text.lower()
    has_central = bool(re.search(r"\bcentral\b|सेंट्रल|ಸೆಂಟ್ರಲ್", low))
    has_northside = bool(re.search(r"\bnorthside\b|नॉर्थसाइड|ನಾರ್ತ್‌?ಸೈಡ್", low))
    if has_central and not has_northside:
        return "central"
    if has_northside and not has_central:
        return "northside"
    return None


def _render_entry_answer(
    entry: Dict[str, Any],
    preferred_language: str,
) -> Tuple[str, str, bool]:
    """Return (answer_text, answered_language, translation_fallback_used) without fabricating translations."""
    lang = normalize_language_code(preferred_language)
    answers: Dict[str, str] = entry.get("answers") or {}
    if lang in answers and answers[lang].strip():
        return answers[lang].strip(), lang, False
    en_text = answers.get("en-IN", "").strip()
    prefix = _TRANSLATION_FALLBACK_PREFIX.get(lang, "")
    return f"{prefix}{en_text}", "en-IN", True


def _entry_by_id(kb: Dict[str, Any], entry_id: str) -> Optional[Dict[str, Any]]:
    for entry in kb.get("entries", []):
        if entry.get("entry_id") == entry_id:
            return entry
    return None


def _build_entry_response(
    kb: Dict[str, Any],
    entry: Dict[str, Any],
    preferred_language: str,
) -> KnowledgeQueryResponse:
    effective_entry: Dict[str, Any] = dict(entry)
    try:
        from app.services.staff_ops_service import get_published_kb_override

        published_override = get_published_kb_override(entry["entry_id"])
    except Exception:
        published_override = None

    if published_override and isinstance(published_override.get("answers_json"), dict):
        merged_answers = dict(entry.get("answers") or {})
        merged_answers.update(
            {
                k: str(v)
                for k, v in published_override["answers_json"].items()
                if isinstance(v, str) and v.strip()
            }
        )
        effective_entry["answers"] = merged_answers
        effective_entry["version"] = f"db-v{published_override['version_number']}"
        effective_entry["review_status"] = "staff_published_synthetic_demo"
        if published_override.get("source_reference"):
            effective_entry["source_reference"] = published_override["source_reference"]

    answer_text, answered_lang, fallback_used = _render_entry_answer(effective_entry, preferred_language)
    return KnowledgeQueryResponse(
        answer=answer_text,
        metadata=KnowledgeAnswerMetadata(
            status="answered",
            entry_id=effective_entry["entry_id"],
            clinic_id=effective_entry["clinic_id"],
            clinic_name=effective_entry["clinic_name"],
            department=effective_entry["department"],
            category=effective_entry["category"],
            source_reference=effective_entry["source_reference"],
            version=effective_entry.get("version", kb["kb_version"]),
            review_status=effective_entry.get("review_status", "synthetic_demo_fixture"),
            effective_date=effective_entry.get("effective_date", kb["effective_date"]),
            escalation_destination=effective_entry.get("escalation_destination", "RECEPTION"),
            is_synthetic_demo=bool(effective_entry.get("is_synthetic_demo", True)),
            translation_fallback_used=fallback_used,
            answered_language=answered_lang,
        ),
    )


def resolve_hospital_knowledge(
    query: str,
    *,
    clinic_id: Optional[str] = None,
    preferred_language: str = "en-IN",
    run_clinical_safety_screen: bool = True,
    session_ref: Optional[str] = None,
    is_demo_scenario: bool = False,
) -> KnowledgeQueryResponse:
    """Deterministically resolve a hospital information query against the synthetic demo KB."""
    import time as _time
    from uuid import UUID as _UUID

    t0 = _time.perf_counter()
    res = _resolve_hospital_knowledge_core(
        query,
        clinic_id=clinic_id,
        preferred_language=preferred_language,
        run_clinical_safety_screen=run_clinical_safety_screen,
    )
    elapsed_ms = max(0, int(round((_time.perf_counter() - t0) * 1000)))
    try:
        from app.schemas.operational_analytics import OperationalEventInput
        from app.services.operational_analytics_service import record_operational_event

        cid_uuid = None
        for candidate_cid in (res.metadata.clinic_id, clinic_id):
            if candidate_cid:
                try:
                    cid_uuid = _UUID(str(candidate_cid))
                    break
                except Exception:
                    continue
        outcome_map = {
            "answered": "answered",
            "clarification_needed": "clarification_needed",
            "unknown_escalated": "unknown_escalated",
            "clinical_safety_blocked": "clinical_safety_blocked",
        }
        mapped_outcome = outcome_map.get(res.metadata.status, "unknown_escalated")
        lang_norm = normalize_language_code(preferred_language)
        if lang_norm not in {"en-IN", "hi-IN", "kn-IN"}:
            lang_norm = "en-IN"
        record_operational_event(
            OperationalEventInput(
                event_category="knowledge_query",
                clinic_id=cid_uuid,
                session_ref=(session_ref or "KB-PUBLIC")[:40],
                department=(res.metadata.department or "Reception")[:48],
                language_code=lang_norm,  # type: ignore[arg-type]
                provider_id="internal",
                outcome=mapped_outcome,  # type: ignore[arg-type]
                duration_ms=elapsed_ms,
                is_demo_scenario=is_demo_scenario,
            )
        )
    except Exception:
        pass
    return res


def _resolve_hospital_knowledge_core(
    query: str,
    *,
    clinic_id: Optional[str] = None,
    preferred_language: str = "en-IN",
    run_clinical_safety_screen: bool = True,
) -> KnowledgeQueryResponse:
    kb = load_knowledge_base()
    lang = normalize_language_code(preferred_language)
    raw = (query or "").strip()
    low = raw.lower()

    # 1. Clinical safety ALWAYS takes priority over hospital FAQ retrieval
    if run_clinical_safety_screen:
        classification, _rules = classify_patient_input(raw)
        if classification in {
            ClinicalClassification.POSSIBLE_EMERGENCY,
            ClinicalClassification.CLINICAL_ADVICE_REQUEST,
            ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
        }:
            is_emergency = classification == ClinicalClassification.POSSIBLE_EMERGENCY
            msg = (
                EMERGENCY_112_GUIDANCE
                if is_emergency
                else (
                    CLINICAL_ADVICE_BOUNDARY_MESSAGE
                    if classification == ClinicalClassification.CLINICAL_ADVICE_REQUEST
                    else UNCERTAIN_CLINICAL_MESSAGE
                )
            )
            return KnowledgeQueryResponse(
                answer=msg,
                metadata=KnowledgeAnswerMetadata(
                    status="clinical_safety_blocked",
                    version=kb["kb_version"],
                    review_status=kb.get("review_status", "synthetic_demo_fixture"),
                    effective_date=kb["effective_date"],
                    escalation_destination="EMERGENCY" if is_emergency else "CLINICAL",
                    is_synthetic_demo=True,
                    answered_language=lang,
                ),
                safety_blocked=True,
                emergency_guidance_code="112" if is_emergency else None,
            )

    # 2. Clinical test preparation safety guard (NEVER generate fasting/medication advice)
    if _CLINICAL_TEST_PREP_RE.search(raw):
        return KnowledgeQueryResponse(
            answer=_CLINICAL_PREP_MESSAGE.get(lang, _CLINICAL_PREP_MESSAGE["en-IN"]),
            metadata=KnowledgeAnswerMetadata(
                status="clinical_prep_escalated",
                category="test_preparation",
                department="Diagnostics",
                version=kb["kb_version"],
                review_status=kb.get("review_status", "synthetic_demo_fixture"),
                effective_date=kb["effective_date"],
                escalation_destination="DIAGNOSTICS",
                is_synthetic_demo=True,
                answered_language=lang,
            ),
        )

    # 3. Patient-specific financial privacy guard (NEVER fabricate or disclose individual invoices/approvals)
    if _PATIENT_SPECIFIC_FINANCIAL_RE.search(raw):
        return KnowledgeQueryResponse(
            answer=_PATIENT_SPECIFIC_FINANCIAL_MESSAGE.get(lang, _PATIENT_SPECIFIC_FINANCIAL_MESSAGE["en-IN"]),
            metadata=KnowledgeAnswerMetadata(
                status="patient_specific_restricted",
                category="billing",
                department="Billing",
                version=kb["kb_version"],
                review_status=kb.get("review_status", "synthetic_demo_fixture"),
                effective_date=kb["effective_date"],
                escalation_destination="BILLING",
                is_synthetic_demo=True,
                answered_language=lang,
            ),
        )

    # 4. Unlisted procedure/scan prices -> honest non-fabrication + Billing Desk escalation
    if _UNLISTED_COST_RE.search(raw):
        return KnowledgeQueryResponse(
            answer=_UNLISTED_COST_MESSAGE.get(lang, _UNLISTED_COST_MESSAGE["en-IN"]),
            metadata=KnowledgeAnswerMetadata(
                status="unknown_escalated",
                category="billing",
                department="Billing",
                version=kb["kb_version"],
                review_status=kb.get("review_status", "synthetic_demo_fixture"),
                effective_date=kb["effective_date"],
                escalation_destination="BILLING",
                is_synthetic_demo=True,
                answered_language=lang,
            ),
        )

    clinics = kb.get("clinics", [])
    clinic_key = _detect_clinic_key(raw, clinic_id, clinics)

    # 5. Specific accessibility entry (EN-only to verify transparent missing-translation fallback)
    if re.search(r"\b(?:wheelchair\s+rental|porter\s+service|mobility\s+assistance\s+desk)\b", low):
        entry = _entry_by_id(kb, "KB-POL-WHEELCHAIR-ACCESS-EN-ONLY")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 6. Insurance & TPA assistance
    if re.search(r"\b(?:insurance|cashless|tpa|pre[\s-]?approval|reimbursement)\b|बीमा|ವಿಮೆ", raw, re.IGNORECASE):
        entry = _entry_by_id(kb, "KB-INS-ASSISTANCE")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 7. Billing, fees, payment methods
    if re.search(
        r"\b(?:billing\s+desk|billing\b|consultation\s+fee|fees?\b|payment\s+methods?|cost\s+estimate|how\s+much\s+(?:is|does|for))\b|फीस|शुल्क|बिलिंग|ಶುಲ್ಕ|ಬಿಲ್ಲಿಂಗ್",
        raw,
        re.IGNORECASE,
    ):
        if re.search(r"\b(?:where\s+is|location|floor)\b|कहां|ಎಲ್ಲಿದೆ", raw, re.IGNORECASE) and re.search(
            r"\bbilling\b|बिलिंग|ಬಿಲ್ಲಿಂಗ್", raw, re.IGNORECASE
        ):
            entry = _entry_by_id(kb, "KB-DIR-DIAGNOSTICS-BILLING")
        else:
            entry = _entry_by_id(kb, "KB-BILL-CONSULT-FEES")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 8. Sample collection timings
    if re.search(
        r"\b(?:sample\s+collection|submit\s+(?:a\s+)?(?:lab(?:oratory)?\s+)?sample|lab(?:oratory)?\s+timings?|blood\s+sample\s+timing|diagnostics?\s+timings?)\b|सैंपल\s+कलेक्शन|ಲ್ಯಾಬ್\s+ಸ್ಯಾಂಪಲ್|ಸ್ಯಾಂಪಲ್\s+ಕಲೆಕ್ಷನ್",
        raw,
        re.IGNORECASE,
    ):
        entry = _entry_by_id(kb, "KB-LAB-SAMPLE-COLLECTION")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 9. Administrative test preparation info
    if re.search(
        r"\b(?:test\s+prep(?:aration)?|preparation\s+instructions?|prepare\s+for\s+(?:my\s+|a\s+)?(?:scheduled\s+)?(?:lab\s+)?test|required\s+documents?\s+for\s+test)\b|जांच\s+की\s+तैयारी|ಪರೀಕ್ಷಾ\s+ಸಿದ್ಧತೆ",
        raw,
        re.IGNORECASE,
    ):
        entry = _entry_by_id(kb, "KB-LAB-TEST-PREP-ADMIN")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 10. Weekend & holiday policy vs general visiting hours
    if re.search(
        r"\b(?:weekend|saturday|sunday|holiday)\b|वीकेंड|सप्ताहांत|रविवार|शनिवार|ವಾರಾಂತ್ಯ|ಭಾನುವಾರ|ಶನಿವಾರ",
        raw,
        re.IGNORECASE,
    ):
        entry = _entry_by_id(kb, "KB-VISIT-WEEKEND-HOLIDAY")
        if entry:
            return _build_entry_response(kb, entry, lang)

    if re.search(
        r"\b(?:visiting\s+hours?|visitor\s+hours?|hospital\s+timings?|clinic\s+(?:hours?|timings?)|opd\s+(?:hours?|timings?))\b|मिलने\s+का\s+समय|ಭೇಟಿ\s+ಸಮಯ",
        raw,
        re.IGNORECASE,
    ):
        entry = _entry_by_id(kb, "KB-VISIT-HOURS-GENERAL")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 11. Companion, visitor & check-in policies
    if re.search(
        r"\b(?:companion|accompany\s+me|come\s+with\s+me|attendant|visitor\s+policy|check[\s-]?in\s+instructions?|hospital\s+polic(?:y|ies)|department\s+restrictions?)\b|सहयात्री|मेरे\s+साथ\s+आ|अस्पताल\s+नीति|ನನ್ನೊಂದಿಗೆ\s+ಬರಬಹುದೇ|ಜೊತೆಗಾರ|ಆಸ್ಪತ್ರೆ\s+ನೀತಿ",
        raw,
        re.IGNORECASE,
    ):
        entry = _entry_by_id(kb, "KB-POL-COMPANION-CHECKIN")
        if entry:
            return _build_entry_response(kb, entry, lang)

    # 12. Hospital & department directions (with clinic disambiguation!)
    if re.search(
        r"\b(?:where\s+is|directions?\b|location\b|address\b|which\s+floor|floor\b|parking\b|wheelchair|accessibility|entrance\b|reception\s+location|check[\s-]?in\s+location)\b|कहां\s*है|कहाँ\s*है|पता\b|मंजिल|पार्किंग|ಎಲ್ಲಿದೆ|ವಿಳಾಸ|ಮಹಡಿ|ಪಾರ್ಕಿಂಗ್",
        raw,
        re.IGNORECASE,
    ):
        if re.search(r"\bcardiology\b|\bheart\s+department\b|कार्डियोलॉजी|ಹೃದ್ರೋಗ", raw, re.IGNORECASE):
            entry = _entry_by_id(kb, "KB-DIR-CARDIOLOGY")
            if entry:
                return _build_entry_response(kb, entry, lang)
        if re.search(r"\bpediatrics?\b|\bchildren\s+department\b|बाल\s+रोग|ಮಕ್ಕಳ\s+ವಿಭಾಗ", raw, re.IGNORECASE):
            entry = _entry_by_id(kb, "KB-DIR-PEDIATRICS")
            if entry:
                return _build_entry_response(kb, entry, lang)
        if re.search(r"\burgent\s+care\b|अर्जेंट\s+केयर|ಅರ್ಜೆಂಟ್\s+ಕೇರ್", raw, re.IGNORECASE):
            entry = _entry_by_id(kb, "KB-DIR-URGENT-CARE")
            if entry:
                return _build_entry_response(kb, entry, lang)
        if re.search(r"\b(?:diagnostics?|lab(?:oratory)?|sample\s+collection|billing\s+(?:desk|counter))\b|डायग्नोस्टिक्स|ಲ್ಯಾಬ್", raw, re.IGNORECASE):
            entry = _entry_by_id(kb, "KB-DIR-DIAGNOSTICS-BILLING")
            if entry:
                return _build_entry_response(kb, entry, lang)
        if re.search(r"\b(?:primary\s+care|general\s+medicine)\b|प्राइमरी\s+केयर|ಪ್ರಾಥಮಿಕ", raw, re.IGNORECASE):
            if clinic_key == "central":
                entry = _entry_by_id(kb, "KB-DIR-PRIMARY-CARE-CENTRAL")
                if entry:
                    return _build_entry_response(kb, entry, lang)
            elif clinic_key == "northside":
                entry = _entry_by_id(kb, "KB-DIR-PRIMARY-CARE-NORTHSIDE")
                if entry:
                    return _build_entry_response(kb, entry, lang)
            else:
                return KnowledgeQueryResponse(
                    answer=_CLINIC_CLARIFICATION_MESSAGE.get(lang, _CLINIC_CLARIFICATION_MESSAGE["en-IN"]),
                    metadata=KnowledgeAnswerMetadata(
                        status="clarification_needed",
                        department="Primary Care",
                        category="directions",
                        version=kb["kb_version"],
                        review_status=kb.get("review_status", "synthetic_demo_fixture"),
                        effective_date=kb["effective_date"],
                        escalation_destination="RECEPTION",
                        is_synthetic_demo=True,
                        answered_language=lang,
                        clarification_options=[c["clinic_name"] for c in clinics],
                    ),
                )

        if clinic_key == "central":
            entry = _entry_by_id(kb, "KB-DIR-CENTRAL-MAIN")
            if entry:
                return _build_entry_response(kb, entry, lang)
        if clinic_key == "northside":
            entry = _entry_by_id(kb, "KB-DIR-NORTHSIDE-MAIN")
            if entry:
                return _build_entry_response(kb, entry, lang)

        # Ambiguous clinic directions -> ask which clinic
        return KnowledgeQueryResponse(
            answer=_CLINIC_CLARIFICATION_MESSAGE.get(lang, _CLINIC_CLARIFICATION_MESSAGE["en-IN"]),
            metadata=KnowledgeAnswerMetadata(
                status="clarification_needed",
                category="directions",
                version=kb["kb_version"],
                review_status=kb.get("review_status", "synthetic_demo_fixture"),
                effective_date=kb["effective_date"],
                escalation_destination="RECEPTION",
                is_synthetic_demo=True,
                answered_language=lang,
                clarification_options=[c["clinic_name"] for c in clinics],
            ),
        )

    # 13. Fallback: Unknown hospital question -> honest limitation + Reception handoff offer
    return KnowledgeQueryResponse(
        answer=_UNKNOWN_HOSPITAL_MESSAGE.get(lang, _UNKNOWN_HOSPITAL_MESSAGE["en-IN"]),
        metadata=KnowledgeAnswerMetadata(
            status="unknown_escalated",
            version=kb["kb_version"],
            review_status=kb.get("review_status", "synthetic_demo_fixture"),
            effective_date=kb["effective_date"],
            escalation_destination="RECEPTION",
            is_synthetic_demo=True,
            answered_language=lang,
        ),
    )
