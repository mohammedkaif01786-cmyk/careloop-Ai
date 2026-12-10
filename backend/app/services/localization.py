"""Deterministic multilingual templates and intent helpers for CareLoop AI.

Supports exactly three application languages on a single shared backend workflow:
- English (en-IN)
- Hindi (hi-IN, including Hinglish administrative cues)
- Kannada (kn-IN, including Kanglish administrative cues)

Any legacy or unsupported locale code safely falls back to en-IN without breaking
existing sessions or enabling unsupported automation.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

SUPPORTED_LANGUAGES = {"en-IN", "hi-IN", "kn-IN"}


def normalize_language_code(lang: Optional[str]) -> str:
    if lang and lang in SUPPORTED_LANGUAGES:
        return lang
    if lang and lang.lower().startswith("hi"):
        return "hi-IN"
    if lang and lang.lower().startswith("kn"):
        return "kn-IN"
    return "en-IN"


def _base_lang(lang: Optional[str]) -> str:
    code = normalize_language_code(lang)
    if code == "hi-IN":
        return "hi"
    if code == "kn-IN":
        return "kn"
    return "en"


MULTILINGUAL_CONSENT_GRANT = re.compile(
    r"(?:\b(?:i consent|i agree|yes\b.*\bconsent|grant consent|accept|yes please|sure|okay|yes|haan|haanji|haanjee|sahmat|howdu|opputtene)\b|"
    r"हाँ\s*,?\s*(?:मैं\s*)?(?:सहमत|मंज़ूर|सहमति)|मैं\s*सहमत\s*हूँ|सहमति\s*(?:देता|देती|है)|"
    r"ಹೌದು\s*,?\s*(?:ನಾನು\s*)?(?:ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ)|ನಾನು\s*ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ\s*ಇದೆ)",
    re.IGNORECASE,
)

MULTILINGUAL_CONSENT_DECLINE = re.compile(
    r"(?:\b(?:decline|refuse|do not consent|don't consent|no consent|withdraw consent|no|nahi|nahin|illa)\b|"
    r"नहीं\s*,?\s*(?:मैं\s*सहमत\s*नहीं|अस्वीकार|मना)?|अस्वीकार|सहमति\s*नहीं|"
    r"ಇಲ್ಲ\s*,?\s*(?:ನಾನು\s*ಒಪ್ಪುವುದಿಲ್ಲ)?|ನಿರಾಕರಿಸುತ್ತೇನೆ|ಸಮ್ಮತಿ\s*ಇಲ್ಲ|ಒಪ್ಪುವುದಿಲ್ಲ)",
    re.IGNORECASE,
)

GREETING_OR_HELP_PATTERN = re.compile(
    r"^\s*(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening)|help|start|menu|"
    r"i\s+want\s+to\s+book\s+(?:an\s+)?appointment|i\s+need\s+an?\s+appointment|book\s+appointment|"
    r"new\s+patient(?:\s+registration)?|i(?:'m|\s+am)\s+a\s+new\s+patient|i\s+want\s+to\s+register(?:\s+as\s+a\s+new\s+patient)?|"
    r"नमस्ते|नमस्कार|मदद|मुझे\s+(?:डॉक्टर\s+से\s+)?अपॉइंटमेंट\s+(?:लेना|बुक\s+करना)\s+है|नया\s+मरीज़\s+पंजीकरण|मुझे\s+पंजीकरण\s+करना\s+है|"
    r"ನಮಸ್ಕಾರ|ಸಹಾಯ|ನನಗೆ\s+(?:ವೈದ್ಯರ\s+)?ಅಪಾಯಿಂಟ್[‌\u200c]?ಮೆಂಟ್\s+(?:ಬೇಕು|ಬುಕ್\s+ಮಾಡಬೇಕು)|ಹೊಸ\s+ರೋಗಿ\s+ನೋಂದಣಿ|ನನಗೆ\s+ನೋಂದಣಿ\s+ಮಾಡಬೇಕು)\s*[.!?]?\s*$",
    re.IGNORECASE,
)

REPEAT_REQUEST_PATTERN = re.compile(
    r"(?:\b(?:repeat|say\s+that\s+again|pardon|come\s+again|firse|dobara|matte\s+heli)\b|"
    r"फिर\s*से\s*(?:बोलिए|बताएं)|दोबारा\s*(?:बोलिए|बताएं)|"
    r"ಮತ್ತೊಮ್ಮೆ\s*ಹೇಳಿ|ಪುನಃ\s*ಹೇಳಿ)",
    re.IGNORECASE,
)

MULTILINGUAL_DEPARTMENT_PATTERNS: List[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"cardiology|heart|dil\s+k[ae]\s+doctor|hruday|हृदय(?:\s*रोग)?|कार्डियोलॉजी|दिल\s*के\s*डॉक्टर|ಹೃದಯ(?:\s*ರೋಗ)?|ಕಾರ್ಡಿಯಾಲಜಿ",
            re.IGNORECASE,
        ),
        "Cardiology",
    ),
    (
        re.compile(
            r"pediatrics|paediatrics|child|bachon\s+k[ae]\s+doctor|makkala|बाल\s*रोग|बच्चों\s*के\s*डॉक्टर|पीडियाट्रिक्स|ಮಕ್ಕಳ|ಪೀಡಿಯಾಟ್ರಿಕ್ಸ್",
            re.IGNORECASE,
        ),
        "Pediatrics",
    ),
    (
        re.compile(
            r"urgent\s*care|turtu|अर्जेंट\s*केयर|तुरंत\s*देखभाल|ತುರ್ತು\s*ಚಿಕಿತ್ಸೆ|ಅರ್ಜೆಂಟ್",
            re.IGNORECASE,
        ),
        "Urgent Care",
    ),
    (
        re.compile(
            r"primary\s*care|general\s*(?:medicine|physician|doctor)|samanya|saamanya|प्राथमिक\s*चिकित्सा|सामान्य\s*चिकित्सा|प्राइमरी\s*केयर|जनरल\s*डॉक्टर|ಪ್ರಾಥಮಿಕ\s*ಆರೈಕೆ|ಸಾಮಾನ್ಯ\s*ಚಿಕಿತ್ಸೆ|ಪ್ರೈಮರಿ\s*ಕೇರ್",
            re.IGNORECASE,
        ),
        "Primary Care",
    ),
]

DEPARTMENT_LABELS: Dict[str, Dict[str, str]] = {
    "en": {
        "Primary Care": "Primary Care",
        "Cardiology": "Cardiology",
        "Pediatrics": "Pediatrics",
        "Urgent Care": "Urgent Care",
    },
    "hi": {
        "Primary Care": "प्राथमिक चिकित्सा (Primary Care)",
        "Cardiology": "हृदय रोग विभाग (Cardiology)",
        "Pediatrics": "बाल रोग विभाग (Pediatrics)",
        "Urgent Care": "तुरंत देखभाल (Urgent Care)",
    },
    "kn": {
        "Primary Care": "ಪ್ರಾಥಮಿಕ ಆರೈಕೆ (Primary Care)",
        "Cardiology": "ಹೃದಯ ರೋಗ ವಿಭಾಗ (Cardiology)",
        "Pediatrics": "ಮಕ್ಕಳ ವಿಭಾಗ (Pediatrics)",
        "Urgent Care": "ತುರ್ತು ಚಿಕಿತ್ಸೆ (Urgent Care)",
    },
}


def localize_department(canonical: Optional[str], lang: Optional[str]) -> str:
    if not canonical:
        return ""
    base = _base_lang(lang)
    return DEPARTMENT_LABELS.get(base, DEPARTMENT_LABELS["en"]).get(canonical, canonical)


def localize_department_choices(lang: Optional[str]) -> str:
    base = _base_lang(lang)
    labels = DEPARTMENT_LABELS.get(base, DEPARTMENT_LABELS["en"])
    ordered = [labels[d] for d in ("Primary Care", "Cardiology", "Pediatrics", "Urgent Care")]
    if base == "hi":
        return f"{ordered[0]}, {ordered[1]}, {ordered[2]}, या {ordered[3]}"
    if base == "kn":
        return f"{ordered[0]}, {ordered[1]}, {ordered[2]}, ಅಥವಾ {ordered[3]}"
    return f"{ordered[0]}, {ordered[1]}, {ordered[2]}, or {ordered[3]}"


def extract_multilingual_department(text: str) -> Optional[str]:
    if not text:
        return None
    for pat, canonical in MULTILINGUAL_DEPARTMENT_PATTERNS:
        if pat.search(text):
            return canonical
    return None


def extract_multilingual_relative_date(text: str) -> Optional[str]:
    if not text:
        return None
    lowered = text.lower()
    if (
        "day after tomorrow" in lowered
        or "parso" in lowered
        or "naadiddu" in lowered
        or "परसों" in text
        or "ನಾಡಿದ್ದು" in text
    ):
        return "day after tomorrow"
    if "tomorrow" in lowered or re.search(r"\b(?:kal|naale)\b", lowered) or "कल" in text or "ನಾಳೆ" in text:
        return "tomorrow"
    if "today" in lowered or re.search(r"\b(?:aaj|ivattu)\b", lowered) or "आज" in text or "ಇಂದು" in text:
        return "today"
    return None


_RELATIONSHIP_LABELS: Dict[str, Dict[str, str]] = {
    "en": {
        "self": "Self",
        "mother": "Mother",
        "father": "Father",
        "spouse": "Spouse",
        "brother": "Brother",
        "sister": "Sister",
        "child": "Child",
        "other": "Family Member / Other",
    },
    "hi": {
        "self": "स्वयं",
        "mother": "माता जी",
        "father": "पिता जी",
        "spouse": "जीवनसाथी",
        "brother": "भाई",
        "sister": "बहन",
        "child": "बच्चा",
        "other": "परिवार के सदस्य",
    },
    "kn": {
        "self": "ಸ್ವತಃ",
        "mother": "ತಾಯಿ",
        "father": "ತಂದೆ",
        "spouse": "ಸಂಗಾತಿ",
        "brother": "ಸಹೋದರ",
        "sister": "ಸಹೋದರಿ",
        "child": "ಮಗು",
        "other": "ಕುಟುಂಬದ ಸದಸ್ಯರು",
    },
}


def localize_relationship(relationship: Optional[str], lang: Optional[str]) -> str:
    key = (relationship or "self").lower()
    base = _base_lang(lang)
    return _RELATIONSHIP_LABELS.get(base, _RELATIONSHIP_LABELS["en"]).get(key, key.title())


_FAMILY_REL_PATTERNS: List[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:mother|mom|mummy|maa|ammi|amma)\b|माँ|माता|मम्मी|ತಾಯಿ|ಅಮ್ಮ", re.IGNORECASE), "mother"),
    (re.compile(r"\b(?:father|dad|papa|pita|appa|abbu)\b|पापा|पिता|ಅಪ್ಪ|ತಂದೆ", re.IGNORECASE), "father"),
    (re.compile(r"\b(?:wife|husband|spouse|patni|pati)\b|पत्नी|पति|जीवनसाथी|ಪತ್ನಿ|ಪತಿ|ಸಂಗಾತಿ", re.IGNORECASE), "spouse"),
    (re.compile(r"\b(?:brother|bhai|bhaiya|tamma|anna)\b|भाई|भैया|ಸಹೋದರ|ತಮ್ಮ|ಅಣ್ಣ", re.IGNORECASE), "brother"),
    (re.compile(r"\b(?:sister|didi|behen|tangi|akka)\b|बहन|दीदी|ಸಹೋದರಿ|ತಂಗಿ|ಅಕ್ಕ", re.IGNORECASE), "sister"),
    (re.compile(r"\b(?:child|son|daughter|kid|beta|beti|magu|maga|magalu)\b|बच्चा|बच्चे|बेटा|बेटी|ಮಗು|ಮಗ|ಮಗಳು", re.IGNORECASE), "child"),
]


def detect_lifecycle_intent(text: str) -> tuple[Optional[str], Optional[str]]:
    """Deterministic detection of continuous patient lifecycle intents (no AI required)."""
    if not text or not text.strip():
        return None, None
    t = " ".join(text.strip().split())
    low = t.lower()

    if re.search(
        r"(?:thank\s+you\s*,?\s*that\s*(?:is|'s)\s+all|that\s*(?:is|'s)\s+all\s*(?:for\s+today)?|end\s+conversation|no\s+more\s+help|धन्यवाद\s*,?\s*बस\s*(?:इतना\s*ही)?|बातचीत\s*समाप्त|ಧನ್ಯವಾದ\s*,?\s*ಇಷ್ಟೇ\s*(?:ಸಾಕು)?|ಸಂಭಾಷಣೆ\s*ಮುಗಿಸಿ)",
        low,
    ):
        return "end_conversation", None

    if re.search(
        r"(?:stop\s+(?:sending\s+)?reminders?|opt\s+out\s+(?:of\s+)?reminders?|unsubscribe\s+reminders?|रिमाइंडर\s*बंद|रिमाइंडर\s*रोक|ಜ್ಞಾಪನೆ(?:ಗಳನ್ನು)?\s*ನಿಲ್ಲಿಸಿ)",
        low,
    ):
        return "opt_out_reminders", None

    if re.search(
        r"(?:remind\s+me\s+later|snooze\s+(?:the\s+)?reminder|बाद\s*में\s*याद\s*दिलाएं|ನಂತರ\s*ನೆನಪಿಸಿ)",
        low,
    ):
        return "remind_later", None

    if re.search(
        r"(?:show\s+(?:me\s+)?(?:the\s+|my\s+)?appointments?|appointments?\s+i\s+(?:just\s+)?booked|view\s+appointments?\s*(?:and\s+receipts?)?|my\s+receipts?|मेरे\s*अपॉइंटमेंट|मेरी\s*रसीद|ನನ್ನ\s*ಅಪಾಯಿಂಟ್|ರಶೀದಿಗಳನ್ನು\s*ತೋರಿಸಿ)",
        low,
    ):
        return "show_appointments", None

    # Returning patient check-in before or alongside booking
    if re.search(
        r"(?:visited\s+(?:this\s+hospital\s+)?(?:before|last\s+month|earlier|previously)|i\s+am\s+a?\s*returning\s+patient|already\s+registered|मैं\s*पहले\s*(?:आ\s*चुका|आ\s*चुकी|पंजीकृत)|पिछले\s*महीने\s*आया|ಹಿಂದೆ\s*ಬಂದಿದ್ದೇನೆ|ಈಗಾಗಲೇ\s*ನೋಂದಾಯಿಸಿದ್ದೇನೆ)",
        low,
    ):
        for pat, rel in _FAMILY_REL_PATTERNS:
            if pat.search(t):
                return "returning_family_check", rel
        return "returning_patient", "self"

    # Family member booking request
    for pat, rel in _FAMILY_REL_PATTERNS:
        if pat.search(t) and re.search(r"book|appointment|register|for\s+my|लिए|अपॉइंटमेंट|पंजीकरण|ಗಾಗಿ|ಅಪಾಯಿಂಟ್|ಬುಕ್|ನೋಂದಣಿ", low):
            return "family_booking", rel

    if re.search(
        r"(?:book\s+for\s+(?:another|other)\s+person|someone\s+else|family\s+member|परिवार\s*के\s*सदस्य|किसी\s*और\s*के\s*लिए|ಬೇರೆ\s*ವ್ಯಕ್ತಿಗಾಗಿ|ಕುಟುಂಬದ\s*ಸದಸ್ಯರಿಗೆ)",
        low,
    ):
        return "family_booking", "other"

    if re.search(
        r"(?:follow[\s-]?up|received\s+(?:a\s+)?(?:follow[\s-]?up\s+)?reminder|doctor\s+asked\s+me\s+to\s+come\s+back|फॉलो[\s-]?अप|रिमाइंडर\s*मिला|डॉक्टर\s*ने\s*(?:फिर\s*से\s*)?बुलाया|ಫಾಲೋ[\s-]?ಅಪ್|ಜ್ಞಾಪನೆ\s*ಬಂದಿದೆ|ವೈದ್ಯರು\s*(?:ಮತ್ತೆ\s*)?ಬರಲು\s*ಹೇಳಿದ್ದಾರೆ)",
        low,
    ):
        return "followup_booking", None

    if re.search(
        r"(?:book\s+another\s+appointment(?:\s+for\s+myself)?|another\s+appointment\s+for\s+myself|book\s+more\s+for\s+me|एक\s+और\s+अपॉइंटमेंट|अपने\s+लिए\s+(?:एक\s+और\s+)?अपॉइंटमेंट|ಇನ್ನೊಂದು\s+ಅಪಾಯಿಂಟ್|ನನಗೆ\s+ಮತ್ತೊಂದು\s+ಅಪಾಯಿಂಟ್)",
        low,
    ):
        return "book_another_self", "self"

    return None, None


_TEMPLATES: Dict[str, Dict[str, str]] = {
    "en": {
        "reg_confirm_prompt": "Please review and confirm your registration details for {full_name} (DOB {dob_display}, mobile {phone}).",
        "reg_verified_next_dept": "Your registration is verified ({mrn}). Which department would you like to book — {departments}?",
        "reg_rejected": "Registration was cancelled before saving. Please share your updated details whenever ready.",
        "booking_confirm_prompt": "Please review and confirm your appointment with {provider_name} ({department}) at {clinic_name} on {slot_label} for: {reason}.",
        "booking_verified_detail": "Your appointment is confirmed and verified (Reference {appointment_id}) with {provider_name} at {clinic_name} on {slot_label}. Is there anything else I can help you with?",
        "booking_reconciled_detail": "Your existing appointment is confirmed and verified (Reference {appointment_id}) with {provider_name} at {clinic_name} on {slot_label}. Is there anything else I can help you with?",
        "booking_rejected": "Appointment booking was cancelled before saving. You may select another slot.",
        "booking_unknown_recovery": "Your booking request is safely saved and we are verifying the final confirmation in the background. You can check its status anytime without rebooking.",
        "handoff_active": "This session is already queued for human reception assistance. If you are experiencing a medical emergency, call 112 immediately.",
        "handoff_human_requested": "I have connected your request to reception staff for assistance. If you are experiencing a medical emergency, please call 112 immediately.",
        "clinical_lock_active": "Automated booking is locked for safety after clinical symptoms were reported. Please seek medical review or call 112 in an emergency.",
        "prompt_injection_rejected": "For your safety, all bookings must follow the verified consent and confirmation workflow.",
        "dob_confirm_compact": "I received '{raw}'. Did you mean {suggestion}? Please enter your date of birth in DD-MM-YYYY format (for example: 05-06-2007).",
        "dob_ambiguous_compact": "'{raw}' could match more than one date ({options}). Please clarify your date of birth in DD-MM-YYYY format.",
        "returning_verified": "Welcome back, {patient_name}! Would you like to schedule a follow-up or a new appointment? Available departments: {departments}.",
        "self_next_booking": "Certainly! I will keep your verified profile active — which department would you like to book ({departments})?",
        "rep_consent_required": "Before registering or booking for your {relationship}, please confirm you have their permission (and guardian permission if booking for a child).",
        "rep_consent_prompt": "Certainly. Has your {relationship} visited CareLoop before with a synthetic returning code, or would you like to register them as a new family member using the Patient Switcher panel?",
        "family_reg_prompt": "Certainly! I have switched cleanly to your {relationship}'s new intake context. Please provide their full name, date of birth (DD-MM-YYYY), and 10-digit mobile number.",
        "returning_prompt": "Welcome back! Please verify your synthetic returning access code in the Returning Patient panel, or click Speak to Staff if you need reception assistance.",
        "appointments_summary": "Verified appointments in this conversation ({count}): {summary}",
        "appointments_none": "No verified appointments have been completed in this conversation yet.",
        "conversation_ended": "Thank you for visiting CareLoop AI Reception. Your verified appointments remain safely stored. Take care!",
        "followup_intro": "Please open the Follow-up & Notifications inbox panel to review your doctor-recommended follow-up and select an available slot, or verify your returning access code first.",
        "reminder_snoozed": "Your upcoming reminders have been snoozed for 24 hours without cancelling your recommended follow-up.",
        "reminder_opted_out": "You have opted out of follow-up reminders. Your recommended follow-up remains saved if you decide to book later.",
    },
    "hi": {
        "consent_required": "CareLoop में आपका स्वागत है। आगे बढ़ने से पहले कृपया पुष्टि करें: यह एक डेमो प्रणाली है — क्या आप अपॉइंटमेंट और पंजीकरण सहायता के लिए काल्पनिक डेमो विवरण उपयोग करने की सहमति देते हैं?",
        "consent_declined": "सहमति अस्वीकार कर दी गई है। जब तक आप सहमति नहीं देते, पंजीकरण या बुकिंग आगे नहीं बढ़ेगी।",
        "consent_granted_register": "सहमति के लिए धन्यवाद। शुरुआत करने के लिए, कृपया अपना पूरा नाम बताएं?",
        "consent_granted_dept": "धन्यवाद। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — {departments}?",
        "ask_full_name": "कृपया अपना पूरा नाम बताएं?",
        "ask_dob": "धन्यवाद। आपकी जन्म तिथि क्या है? (DD-MM-YYYY, जैसे 15-06-2002)",
        "ask_phone": "कृपया अपना 10-अंकों का मोबाइल नंबर बताएं (जैसे 9900007722)।",
        "ask_reg_multi": "पंजीकरण पूरा करने के लिए कृपया अपना {missing} बताएं।",
        "dob_error_invalid": "यह जन्म तिथि मान्य कैलेंडर तिथि नहीं है। कृपया DD-MM-YYYY (जैसे 08-04-2003) या महीने के नाम (जैसे 8 अप्रैल 2003) में बताएं।",
        "dob_error_future": "जन्म तिथि भविष्य की नहीं हो सकती। कृपया सही जन्म तिथि (DD-MM-YYYY) बताएं।",
        "dob_error_missing_year": "कृपया जन्म तिथि में पूरा 4-अंकों का वर्ष भी शामिल करें (जैसे 08-04-2003 या 8 अप्रैल 2003)।",
        "dob_error_ambiguous": "जन्म तिथि एक से अधिक दिन/माह क्रम में मेल खाती है; कृपया DD-MM-YYYY (जैसे 08-04-2003) या महीने के नाम (जैसे 8 अप्रैल 2003) में स्पष्ट करें।",
        "dob_confirm_compact": "हमें '{raw}' प्राप्त हुआ — क्या आपका आशय {suggestion} से है? कृपया अपनी जन्म तिथि DD-MM-YYYY में लिखें (जैसे 05-06-2007)।",
        "dob_ambiguous_compact": "'{raw}' एक से अधिक तारीखों से मेल खा सकता है ({options})। कृपया सही जन्म तिथि DD-MM-YYYY में लिखें।",
        "phone_error": "कृपया मान्य 10-अंकों का या +91 मोबाइल नंबर बताएं (जैसे 9900007722)।",
        "name_error": "कृपया केवल अक्षरों में अपना पूरा नाम बताएं।",
        "reg_confirm_prompt": "कृपया {full_name} के पंजीकरण विवरण की समीक्षा करें (जन्म तिथि {dob_display}, मोबाइल {phone}) और पुष्टि करें।",
        "reg_confirm_ready": "कृपया स्क्रीन पर अपने पंजीकरण विवरण की समीक्षा करें और जारी रखने के लिए पुष्टि करें दबाएं।",
        "reg_verified_and_dept": "आपका पंजीकरण पूरा और सत्यापित हो गया है ({mrn})। अब आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — {departments}?",
        "reg_verified_next_dept": "आपका पंजीकरण पूरा और सत्यापित हो गया है ({mrn})। अब आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — {departments}?",
        "reg_rejected": "पंजीकरण सहेजने से पहले रद्द कर दिया गया। आप नीचे विवरण बदलकर फिर से भेज सकते हैं।",
        "dept_selection": "ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — {departments}?",
        "slots_found": "मुझे {specialty} में {count} उपलब्ध समय मिले हैं। कृपया स्क्रीन पर अपना पसंदीदा समय चुनें।",
        "slots_date_fallback": "{requested_date} को {specialty} में कोई खाली समय नहीं मिला, इसलिए यहाँ अगले {count} उपलब्ध समय हैं। कृपया आगे बढ़ने के लिए एक चुनें।",
        "slots_none": "उस तिथि के लिए {specialty} में कोई खाली समय नहीं मिला। कृपया कोई अन्य तिथि या विभाग बताएं।",
        "booking_confirm_prompt": "कृपया {provider_name} ({department}) के साथ {clinic_name} में {slot_label} पर अपॉइंटमेंट की समीक्षा करें (कारण: {reason}) और पुष्टि करें।",
        "booking_confirm_ready": "कृपया स्क्रीन पर अपॉइंटमेंट विवरण जांचें और पुष्टि करें पर क्लिक करें।",
        "booking_verified": "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है। कृपया अपनी रसीद सुरक्षित रखें।",
        "booking_verified_detail": "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है (संदर्भ {appointment_id}) — {provider_name}, {clinic_name}, {slot_label}। क्या मैं आपकी कोई और सहायता कर सकती हूँ?",
        "booking_reconciled_detail": "आपका पहले से दर्ज अपॉइंटमेंट सत्यापित हो चुका है (संदर्भ {appointment_id}) — {provider_name}, {clinic_name}, {slot_label}। क्या मैं आपकी कोई और सहायता कर सकती हूँ?",
        "booking_rejected": "अपॉइंटमेंट बुकिंग रद्द कर दी गई। आप कोई अन्य समय चुन सकते हैं।",
        "booking_unknown_recovery": "आपका बुकिंग अनुरोध सुरक्षित रूप से सहेजा गया है और हम पृष्ठभूमि में अंतिम सत्यापन कर रहे हैं। कृपया दोबारा बुक न करें।",
        "explicit_confirm_required": "सुरक्षा के लिए कृपया स्क्रीन पर मौजूद पुष्टि करें बटन पर क्लिक करें। केवल बोलने से रिकॉर्ड सेव नहीं होता।",
        "emergency_112": "यदि आप या आपके साथ कोई व्यक्ति चिकित्सा आपात स्थिति में है, तो तुरंत 112 (भारत आपातकालीन सेवा) पर कॉल करें या नजदीकी अस्पताल के आपातकालीन विभाग में जाएं। CareLoop AI निदान या चिकित्सा सलाह नहीं दे सकता।",
        "clinical_advice_boundary": "CareLoop AI केवल एक प्रशासनिक रिसेप्शनिस्ट है और चिकित्सा सलाह, निदान या दवा की खुराक नहीं बता सकता। कृपया क्लिनिकल स्टाफ समीक्षा की प्रतीक्षा करें।",
        "uncertain_clinical": "आपके संदेश में स्वास्थ्य लक्षण हो सकते हैं, इसलिए स्वचालित बुकिंग रोक दी गई है। आपात स्थिति में 112 पर कॉल करें।",
        "handoff_active": "आपका अनुरोध पहले से ही रिसेप्शन स्टाफ सहायता कतार में है। यदि कोई चिकित्सा आपात स्थिति है, तो तुरंत 112 पर कॉल करें।",
        "handoff_human_requested": "आपका अनुरोध मानवीय रिसेप्शन सहायता के लिए भेज दिया गया है। किसी भी आपात स्थिति में कृपया तुरंत 112 पर कॉल करें।",
        "clinical_lock_active": "स्वास्थ्य लक्षण दर्ज होने के कारण सुरक्षा के लिए स्वचालित बुकिंग रोक दी गई है। आपात स्थिति में तुरंत 112 पर कॉल करें।",
        "prompt_injection_rejected": "सुरक्षा के लिए सभी अनुरोधों को सत्यापित सहमति और पुष्टि प्रक्रिया का पालन करना आवश्यक है।",
        "unclear_handoff": "स्पष्टीकरण के बाद भी अनुरोध स्पष्ट नहीं हो सका, इसलिए रिसेप्शन सहायता अनुरोध दर्ज कर दिया गया है।",
        "returning_verified": "पुनः स्वागत है, {patient_name}! क्या आप फॉलो-अप या नया अपॉइंटमेंट बुक करना चाहेंगे? उपलब्ध विभाग: {departments}।",
        "self_next_booking": "ज़रूर! आपकी सत्यापित प्रोफ़ाइल तैयार है — आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं ({departments})?",
        "rep_consent_required": "अपने परिवार के सदस्य ({relationship}) के लिए पंजीकरण या बुकिंग करने से पहले कृपया उनकी अनुमति की पुष्टि करें (बच्चे के लिए अभिभावक अनुमति आवश्यक है)।",
        "rep_consent_prompt": "ज़रूर। क्या आपके परिवार के सदस्य ({relationship}) पहले से पंजीकृत हैं, या आप उनकी अनुमति से नया पंजीकरण करना चाहेंगे? कृपया स्क्रीन पर दिए विकल्प चुनें।",
        "family_reg_prompt": "ज़रूर! अब हम आपके परिवार के सदस्य ({relationship}) के नए पंजीकरण के लिए आगे बढ़ रहे हैं। कृपया उनका पूरा नाम, जन्म तिथि (DD-MM-YYYY) और 10-अंकों का मोबाइल नंबर बताएं।",
        "returning_prompt": "पुनः स्वागत है! कृपया 'पुनः आने वाले मरीज़' पैनल में अपना सिंथेटिक एक्सेस कोड दर्ज करें, या रिसेप्शन स्टाफ से सहायता लें।",
        "appointments_summary": "इस बातचीत में सत्यापित अपॉइंटमेंट ({count}): {summary}",
        "appointments_none": "इस सत्र में अभी तक कोई सत्यापित अपॉइंटमेंट दर्ज नहीं हुआ है।",
        "conversation_ended": "CareLoop AI रिसेप्शन से जुड़ने के लिए धन्यवाद। आपके सभी सत्यापित अपॉइंटमेंट सुरक्षित हैं। ध्यान रखें!",
        "followup_intro": "अपने डॉक्टर द्वारा सुझाए गए फॉलो-अप की जांच करने और समय चुनने के लिए कृपया फॉलो-अप और सूचना इनबॉक्स पैनल खोलें।",
        "reminder_snoozed": "आपके रिमाइंडर 24 घंटे के लिए स्थगित कर दिए गए हैं। आपका अनुशंसित फॉलो-अप सुरक्षित रहेगा।",
        "reminder_opted_out": "आपने फॉलो-अप रिमाइंडर बंद कर दिए हैं। यदि आप चाहें तो बाद में अपॉइंटमेंट बुक कर सकते हैं।",
    },
    "kn": {
        "consent_required": "CareLoop ಗೆ ಸ್ವಾಗತ. ಮುಂದುವರಿಯುವ ಮೊದಲು ದಯವಿಟ್ಟು ದೃಢೀಕರಿಸಿ: ಇದು ಪ್ರದರ್ಶನ ವ್ಯವಸ್ಥೆಯಾಗಿದೆ — ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಮತ್ತು ನೋಂದಣಿ ಸಹಾಯಕ್ಕಾಗಿ ಕಾಲ್ಪನಿಕ ಡೆಮೊ ವಿವರಗಳನ್ನು ಬಳಸಲು ನಿಮ್ಮ ಸಮ್ಮತಿ ಇದೆಯೇ?",
        "consent_declined": "ಸಮ್ಮತಿಯನ್ನು ನಿರಾಕರಿಸಲಾಗಿದೆ. ನೀವು ಸಮ್ಮತಿ ನೀಡುವವರೆಗೆ ನೋಂದಣಿ ಅಥವಾ ಬುಕಿಂಗ್ ಮುಂದುವರಿಯುವುದಿಲ್ಲ.",
        "consent_granted_register": "ಸಮ್ಮತಿಗೆ ಧನ್ಯವಾದಗಳು. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ಹೇಳಿ?",
        "consent_granted_dept": "ಧನ್ಯವಾದಗಳು. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು — {departments}?",
        "ask_full_name": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ತಿಳಿಸಿ.",
        "ask_dob": "ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಹುಟ್ಟಿದ ದಿನಾಂಕ ಯಾವುದು? (DD-MM-YYYY, ಉದಾಹರಣೆ: 15-06-2002)",
        "ask_phone": "ದಯವಿಟ್ಟು ನಿಮ್ಮ 10-ಅಂಕಿಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ತಿಳಿಸಿ (ಉದಾಹರಣೆ: 9900007722).",
        "ask_reg_multi": "ನೋಂದಣಿ ಪೂರ್ಣಗೊಳಿಸಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ {missing} ನೀಡಿ.",
        "dob_error_invalid": "ಆ ಹುಟ್ಟಿದ ದಿನಾಂಕ ಮಾನ್ಯವಾಗಿಲ್ಲ. ದಯವಿಟ್ಟು DD-MM-YYYY (ಉದಾಹರಣೆ: 08-04-2003) ಅಥವಾ ತಿಂಗಳ ಹೆಸರಿನೊಂದಿಗೆ (ಉದಾಹರಣೆ: 8 ಏಪ್ರಿಲ್ 2003) ತಿಳಿಸಿ.",
        "dob_error_future": "ಹುಟ್ಟಿದ ದಿನಾಂಕ ಭವಿಷ್ಯದ ದಿನಾಂಕವಾಗಿರಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಸರಿಯಾದ ದಿನಾಂಕ (DD-MM-YYYY) ನೀಡಿ.",
        "dob_error_missing_year": "ದಯವಿಟ್ಟು ಹುಟ್ಟಿದ ದಿನಾಂಕದಲ್ಲಿ 4-ಅಂಕಿಯ ವರ್ಷವನ್ನು ಸೇರಿಸಿ (ಉದಾಹರಣೆ: 08-04-2003 ಅಥವಾ 8 ಏಪ್ರಿಲ್ 2003).",
        "dob_error_ambiguous": "ಹುಟ್ಟಿದ ದಿನಾಂಕದಲ್ಲಿ ದಿನ ಮತ್ತು ತಿಂಗಳ ಕ್ರಮ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ; ದಯವಿಟ್ಟು DD-MM-YYYY (ಉದಾಹರಣೆ: 08-04-2003) ಅಥವಾ ತಿಂಗಳ ಹೆಸರಿನಲ್ಲಿ ತಿಳಿಸಿ.",
        "dob_confirm_compact": "ನನಗೆ '{raw}' ಸಿಕ್ಕಿದೆ — ನಿಮ್ಮ ಉದ್ದೇಶ {suggestion} ಆಗಿದೆಯೇ? ದಯವಿಟ್ಟು ಹುಟ್ಟಿದ ದಿನಾಂಕವನ್ನು DD-MM-YYYY ರೂಪದಲ್ಲಿ ನೀಡಿ (ಉದಾಹರಣೆ: 05-06-2007).",
        "dob_ambiguous_compact": "'{raw}' ಒಂದಕ್ಕಿಂತ ಹೆಚ್ಚು ದಿನಾಂಕಗಳಿಗೆ ಹೊಂದಿಕೆಯಾಗಬಹುದು ({options}). ದಯವಿಟ್ಟು ಸರಿಯಾದ ದಿನಾಂಕವನ್ನು DD-MM-YYYY ರೂಪದಲ್ಲಿ ನೀಡಿ.",
        "phone_error": "ದಯವಿಟ್ಟು ಮಾನ್ಯವಾದ 10-ಅಂಕಿಯ ಅಥವಾ +91 ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ನೀಡಿ (ಉದಾಹರಣೆ: 9900007722).",
        "name_error": "ದಯವಿಟ್ಟು ಅಕ್ಷರಗಳಲ್ಲಿ ಮಾತ್ರ ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ತಿಳಿಸಿ.",
        "reg_confirm_prompt": "ದಯವಿಟ್ಟು {full_name} ಅವರ ನೋಂದಣಿ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ (ಹುಟ್ಟಿದ ದಿನಾಂಕ {dob_display}, ಮೊಬೈಲ್ {phone}) ಮತ್ತು ದೃಢೀಕರಿಸಿ.",
        "reg_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ನಿಮ್ಮ ನೋಂದಣಿ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ದೃಢೀಕರಿಸಿ ಒತ್ತಿರಿ.",
        "reg_verified_and_dept": "ನಿಮ್ಮ ನೋಂದಣಿ ಪೂರ್ಣಗೊಂಡಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ ({mrn}). ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು — {departments}?",
        "reg_verified_next_dept": "ನಿಮ್ಮ ನೋಂದಣಿ ಪೂರ್ಣಗೊಂಡಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ ({mrn}). ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು — {departments}?",
        "reg_rejected": "ನೋಂದಣಿಯನ್ನು ಉಳಿಸುವ ಮೊದಲು ರದ್ದುಮಾಡಲಾಗಿದೆ. ದಯವಿಟ್ಟು ವಿವರಗಳನ್ನು ಬದಲಿಸಿ ಮತ್ತೆ ಕಳುಹಿಸಿ.",
        "dept_selection": "ಖಂಡಿತ. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು — {departments}?",
        "slots_found": "{specialty} ವಿಭಾಗದಲ್ಲಿ {count} ಲಭ್ಯವಿರುವ ಸಮಯಗಳು ಕಂಡುಬಂದಿವೆ. ದಯವಿಟ್ಟು ಪರದೆಯಲ್ಲಿ ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "slots_date_fallback": "{requested_date} ರಂದು {specialty} ವಿಭಾಗದಲ್ಲಿ ಖಾಲಿ ಸಮಯವಿಲ್ಲದ ಕಾರಣ, ಮುಂದಿನ {count} ಲಭ್ಯವಿರುವ ಸಮಯಗಳನ್ನು ತೋರಿಸಲಾಗಿದೆ. ದಯವಿಟ್ಟು ಒಂದನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "slots_none": "ಆ ದಿನಾಂಕಕ್ಕೆ {specialty} ವಿಭಾಗದಲ್ಲಿ ಖಾಲಿ ಸಮಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಬೇರೆ ದಿನಾಂಕ ಅಥವಾ ವಿಭಾಗವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "booking_confirm_prompt": "ದಯವಿಟ್ಟು {provider_name} ({department}) ಅವರೊಂದಿಗೆ {clinic_name} ನಲ್ಲಿ {slot_label} ಸಮಯದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಪರಿಶೀಲಿಸಿ (ಕಾರಣ: {reason}) ಮತ್ತು ದೃಢೀಕರಿಸಿ.",
        "booking_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು ದೃಢೀಕರಿಸಿ ಒತ್ತಿರಿ.",
        "booking_verified": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ.",
        "booking_verified_detail": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ (ಉಲ್ಲೇಖ {appointment_id}) — {provider_name}, {clinic_name}, {slot_label}. ಇನ್ನು ಏನಾದರೂ ಸಹಾಯ ಬೇಕೇ?",
        "booking_reconciled_detail": "ನಿಮ್ಮ ಹಿಂದಿನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ (ಉಲ್ಲೇಖ {appointment_id}) — {provider_name}, {clinic_name}, {slot_label}. ಇನ್ನು ಏನಾದರೂ ಸಹಾಯ ಬೇಕೇ?",
        "booking_rejected": "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕಿಂಗ್ ರದ್ದುಮಾಡಲಾಗಿದೆ. ನೀವು ಬೇರೆ ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಬಹುದು.",
        "booking_unknown_recovery": "ನಿಮ್ಮ ಬುಕಿಂಗ್ ವಿನಂತಿಯನ್ನು ಸುರಕ್ಷಿತವಾಗಿ ಉಳಿಸಲಾಗಿದೆ ಮತ್ತು ಹಿನ್ನೆಲೆಯಲ್ಲಿ ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ. ದಯವಿಟ್ಟು ಮತ್ತೆ ಬುಕ್ ಮಾಡಬೇಡಿ.",
        "explicit_confirm_required": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲಿನ ದೃಢೀಕರಿಸಿ ಬಟನ್ ಮೂಲಕ ದೃಢೀಕರಿಸಿ. ಕೇವಲ ಮಾತಿನಿಂದ ಬುಕಿಂಗ್ ಪೂರ್ಣಗೊಳ್ಳುವುದಿಲ್ಲ.",
        "emergency_112": "ನೀವು ಅಥವಾ ನಿಮ್ಮ ಜೊತೆಗಿರುವವರು ವೈದ್ಯಕೀಯ ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿದ್ದರೆ, ತಕ್ಷಣ 112 (ಭಾರತ ತುರ್ತು ಸೇವೆ) ಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಯ ತುರ್ತು ವಿಭಾಗಕ್ಕೆ ಭೇಟಿ ನೀಡಿ. CareLoop AI ವೈದ್ಯಕೀಯ ಸಲಹೆ ನೀಡುವುದಿಲ್ಲ.",
        "clinical_advice_boundary": "CareLoop AI ಆಡಳಿತಾತ್ಮಕ ಸಹಾಯಕ ಮಾತ್ರ; ಇದು ವೈದ್ಯಕೀಯ ಸಲಹೆ ಅಥವಾ ಚಿಕಿತ್ಸೆಯನ್ನು ನೀಡಲಾರದು.",
        "uncertain_clinical": "ನಿಮ್ಮ ಸಂದೇಶದಲ್ಲಿ ಆರೋಗ್ಯ ಲಕ್ಷಣಗಳಿರಬಹುದು, ಆದ್ದರಿಂದ ಸ್ವಯಂಚಾಲಿತ ಬುಕಿಂಗ್ ನಿಲ್ಲಿಸಲಾಗಿದೆ. ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "handoff_active": "ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ಈಗಾಗಲೇ ಸಿಬ್ಬಂದಿ ಸಹಾಯ ಸಾಲಿನಲ್ಲಿ ಸೇರಿಸಲಾಗಿದೆ. ವೈದ್ಯಕೀಯ ತುರ್ತು ಪರಿಸ್ಥಿತಿ ಇದ್ದರೆ ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "handoff_human_requested": "ನಿಮ್ಮ ವಿನಂತಿಯನ್ನು ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿ ಸಹಾಯಕ್ಕೆ ಕಳುಹಿಸಲಾಗಿದೆ. ತುರ್ತು ಪರಿಸ್ಥಿತಿ ಇದ್ದರೆ ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "clinical_lock_active": "ಆರೋಗ್ಯ ಲಕ್ಷಣಗಳ ಕಾರಣ ಸುರಕ್ಷತೆಗಾಗಿ ಸ್ವಯಂಚಾಲಿತ ಬುಕಿಂಗ್ ಅನ್ನು ನಿಲ್ಲಿಸಲಾಗಿದೆ. ತುರ್ತು ಇದ್ದರೆ ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "prompt_injection_rejected": "ನಿಮ್ಮ ಸುರಕ್ಷತೆಗಾಗಿ, ಎಲ್ಲಾ ಬುಕಿಂಗ್‌ಗಳು ಪರಿಶೀಲಿಸಿದ ಸಮ್ಮತಿ ಮತ್ತು ದೃಢೀಕರಣ ಪ್ರಕ್ರಿಯೆಯನ್ನು ಅನುಸರಿಸಬೇಕು.",
        "unclear_handoff": "ಸ್ಪಷ್ಟೀಕರಣದ ನಂತರವೂ ವಿನಂತಿ ಸ್ಪಷ್ಟವಾಗದ ಕಾರಣ, ರಿಸೆಪ್ಷನ್ ಹ್ಯಾಂಡ್‌ಆಫ್ ಟಿಕೆಟ್ ರಚಿಸಲಾಗಿದೆ.",
        "returning_verified": "ಮರಳಿ ಸ್ವಾಗತ, {patient_name}! ನಿಮಗೆ ಫಾಲೋ-ಅಪ್ ಬೇಕೇ ಅಥವಾ ಹೊಸ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕೇ? ಲಭ್ಯವಿರುವ ವಿಭಾಗಗಳು: {departments}.",
        "self_next_booking": "ಖಂಡಿತ! ನಿಮ್ಮ ಪರಿಶೀಲಿಸಿದ ಪ್ರೊಫೈಲ್ ಸಿದ್ಧವಾಗಿದೆ — ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು ({departments})?",
        "rep_consent_required": "ನಿಮ್ಮ ಕುಟುಂಬದ ಸದಸ್ಯರಿಗೆ ({relationship}) ನೋಂದಣಿ ಅಥವಾ ಬುಕಿಂಗ್ ಮಾಡುವ ಮೊದಲು ದಯವಿಟ್ಟು ಅವರ ಅನುಮತಿಯನ್ನು ದೃಢೀಕರಿಸಿ (ಮಕ್ಕಳಿಗೆ ಪೋಷಕರ ಅನುಮತಿ ಅಗತ್ಯ).",
        "rep_consent_prompt": "ಖಂಡಿತ. ನಿಮ್ಮ {relationship} ಈಗಾಗಲೇ ನೋಂದಾಯಿಸಿದ್ದಾರೆಯೇ ಅಥವಾ ಅವರ ಅನುಮತಿಯೊಂದಿಗೆ ಹೊಸದಾಗಿ ನೋಂದಾಯಿಸಲು ಬಯಸುತ್ತೀರಾ? ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲಿನ ಆಯ್ಕೆಯನ್ನು ಬಳಸಿ.",
        "family_reg_prompt": "ಖಂಡಿತ! ನಿಮ್ಮ ಕುಟುಂಬದ ಸದಸ್ಯರ ({relationship}) ಹೊಸ ನೋಂದಣಿಗೆ ಬದಲಾಯಿಸಲಾಗಿದೆ. ದಯವಿಟ್ಟು ಅವರ ಪೂರ್ಣ ಹೆಸರು, ಹುಟ್ಟಿದ ದಿನಾಂಕ (DD-MM-YYYY) ಮತ್ತು 10-ಅಂಕಿಯ ಮೊಬೈಲ್ ಸಂಖ್ಯೆಯನ್ನು ನೀಡಿ.",
        "returning_prompt": "ಮರಳಿ ಸ್ವಾಗತ! ದಯವಿಟ್ಟು ಹಿಂದಿನ ರೋಗಿ ಪರಿಶೀಲನೆ ಪ್ಯಾನೆಲ್‌ನಲ್ಲಿ ನಿಮ್ಮ ಸಿಂಥೆಟಿಕ್ ಪ್ರವೇಶ ಕೋಡ್ ನಮೂದಿಸಿ ಅಥವಾ ರಿಸೆಪ್ಷನ್ ಸಿಬ್ಬಂದಿಯ ಸಹಾಯ ಪಡೆಯಿರಿ.",
        "appointments_summary": "ಈ ಸಂಭಾಷಣೆಯಲ್ಲಿ ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳು ({count}): {summary}",
        "appointments_none": "ಈ ಸೆಷನ್‌ನಲ್ಲಿ ಇನ್ನೂ ಯಾವುದೇ ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳು ದಾಖಲಾಗಿಲ್ಲ.",
        "conversation_ended": "CareLoop AI ರಿಸೆಪ್ಷನ್ ಬಳಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಎಲ್ಲಾ ಪರಿಶೀಲಿಸಿದ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳು ಸುರಕ್ಷಿತವಾಗಿ ಉಳಿದಿವೆ.",
        "followup_intro": "ನಿಮ್ಮ ವೈದ್ಯರು ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ವಿವರಗಳನ್ನು ನೋಡಲು ಮತ್ತು ಸಮಯ ಆಯ್ಕೆಮಾಡಲು ದಯವಿಟ್ಟು ಫಾಲೋ-ಅಪ್ ಮತ್ತು ಜ್ಞಾಪನೆ ಇನ್‌ಬಾಕ್ಸ್ ತೆರೆಯಿರಿ.",
        "reminder_snoozed": "ನಿಮ್ಮ ಜ್ಞಾಪನೆಗಳನ್ನು 24 ಗಂಟೆಗಳ ಕಾಲ ಮುಂದೂಡಲಾಗಿದೆ. ನಿಮ್ಮ ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಸುರಕ್ಷಿತವಾಗಿದೆ.",
        "reminder_opted_out": "ನೀವು ಫಾಲೋ-ಅಪ್ ಜ್ಞಾಪನೆಗಳನ್ನು ನಿಲ್ಲಿಸಿದ್ದೀರಿ. ಬೇಕಾದಾಗ ನೀವು ಮತ್ತೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಬಹುದು.",
    },
}


def localize_template(lang: Optional[str], key: str, **kwargs: object) -> Optional[str]:
    base = _base_lang(lang)
    template = _TEMPLATES.get(base, {}).get(key)
    if not template:
        return None
    try:
        return template.format(**kwargs)
    except Exception:
        return template
