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
    r"हाँ\s*(?:मैं\s*)?(?:सहमत|मंज़ूर|सहमति)|मैं\s*सहमत\s*हूँ|सहमति\s*देता|सहमति\s*देती|"
    r"ಹೌದು\s*(?:ನಾನು\s*)?(?:ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ)|ನಾನು\s*ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ)",
    re.IGNORECASE,
)

MULTILINGUAL_CONSENT_DECLINE = re.compile(
    r"(?:\b(?:decline|refuse|do not consent|don't consent|no consent|withdraw consent|no|nahi|nahin|illa)\b|"
    r"नहीं|अस्वीकार|मना|सहमति\s*नहीं|"
    r"ಇಲ್ಲ|ನಿರಾಕರಿಸುತ್ತೇನೆ|ಸಮ್ಮತಿ\s*ಇಲ್ಲ)",
    re.IGNORECASE,
)

GREETING_OR_HELP_PATTERN = re.compile(
    r"^\s*(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening)|help|start|menu|"
    r"i\s+want\s+to\s+book\s+(?:an\s+)?appointment|i\s+need\s+an?\s+appointment|book\s+appointment|"
    r"new\s+patient|i(?:'m|\s+am)\s+a\s+new\s+patient|"
    r"नमस्ते|नमस्कार|मदद|मुझे\s+डॉक्टर\s+से\s+अपॉइंटमेंट\s+लेना\s+है|"
    r"ನಮಸ್ಕಾರ|ಸಹಾಯ|ನನಗೆ\s+ವೈದ್ಯರ\s+ಅಪಾಯಿಂಟ್[‌\u200c]?ಮೆಂಟ್\s+ಬೇಕು)\s*[.!?]?\s*$",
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
            r"cardiology|heart|dil\s+k[ae]\s+doctor|hruday|हृदय|कार्डियोलॉजी|दिल\s*के\s*डॉक्टर|ಹೃದಯ|ಕಾರ್ಡಿಯಾಲಜಿ",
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
            r"primary\s*care|general\s*(?:medicine|physician|doctor)|samanya|saamanya|सामान्य\s*चिकित्सा|प्राइमरी\s*केयर|जनरल\s*डॉक्टर|ಸಾಮಾನ್ಯ\s*ಚಿಕಿತ್ಸೆ|ಪ್ರೈಮರಿ\s*ಕೇರ್",
            re.IGNORECASE,
        ),
        "Primary Care",
    ),
]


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


_TEMPLATES: Dict[str, Dict[str, str]] = {
    "hi": {
        "consent_required": "CareLoop में आपका स्वागत है। आगे बढ़ने से पहले कृपया पुष्टि करें: क्या आप सिंथेटिक डेमो पंजीकरण और अपॉइंटमेंट सहायता के लिए सहमति देते हैं?",
        "consent_declined": "सहमति अस्वीकार कर दी गई है। जब तक आप सहमति नहीं देते, पंजीकरण या बुकिंग आगे नहीं बढ़ेगी।",
        "consent_granted_register": "सहमति के लिए धन्यवाद। शुरुआत करने के लिए, कृपया अपना पूरा नाम बताएं?",
        "consent_granted_dept": "धन्यवाद। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — Primary Care, Cardiology, Pediatrics, या Urgent Care?",
        "ask_full_name": "कृपया अपना पूरा नाम बताएं?",
        "ask_dob": "धन्यवाद। आपकी जन्म तिथि क्या है? (DD-MM-YYYY, जैसे 15-06-2002)",
        "ask_phone": "कृपया अपना 10-अंकों का सिंथेटिक मोबाइल नंबर बताएं (जैसे 9900007722)।",
        "ask_reg_multi": "पंजीकरण पूरा करने के लिए कृपया अपना {missing} बताएं।",
        "dob_error_invalid": "यह जन्म तिथि मान्य कैलेंडर तिथि नहीं है। कृपया DD-MM-YYYY (जैसे 08-04-2003) या महीने के नाम (जैसे 8 अप्रैल 2003) में बताएं।",
        "dob_error_future": "जन्म तिथि भविष्य की नहीं हो सकती। कृपया मान्य जन्म तिथि (DD-MM-YYYY) बताएं।",
        "dob_error_missing_year": "कृपया जन्म तिथि में पूरा 4-अंकों का वर्ष भी शामिल करें (जैसे 08-04-2003 या 8 अप्रैल 2003)।",
        "dob_error_ambiguous": "जन्म तिथि एक से अधिक दिन/माह क्रम में मेल खाती है; कृपया DD-MM-YYYY (जैसे 08-04-2003) या महीने के नाम (जैसे 8 अप्रैल 2003) में स्पष्ट करें।",
        "phone_error": "कृपया मान्य 10-अंकों का या +91 मोबाइल नंबर बताएं (जैसे 9900007722)।",
        "name_error": "कृपया केवल अक्षरों में अपना पूरा नाम बताएं।",
        "reg_confirm_ready": "कृपया स्क्रीन पर अपने पंजीकरण विवरण की समीक्षा करें और पुष्टि के लिए Confirm पर क्लिक करें।",
        "dept_selection": "ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं — Primary Care, Cardiology, Pediatrics, या Urgent Care?",
        "slots_found": "मुझे {specialty} में {count} उपलब्ध समय मिले हैं (Asia/Kolkata)। कृपया स्क्रीन पर अपना पसंदीदा समय चुनें।",
        "slots_date_fallback": "{requested_date} को {specialty} में कोई खाली स्लॉट नहीं मिला, इसलिए यहाँ अगले {count} उपलब्ध स्लॉट हैं (Asia/Kolkata)। कृपया आगे बढ़ने के लिए एक चुनें।",
        "slots_none": "उस तिथि के लिए {specialty} में कोई खाली समय नहीं मिला। कृपया कोई अन्य तिथि या विभाग बताएं।",
        "booking_confirm_ready": "कृपया स्क्रीन पर अपॉइंटमेंट विवरण जांचें और Confirm Appointment पर क्लिक करें।",
        "booking_verified": "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है। कृपया अपनी रसीद सुरक्षित रखें।",
        "explicit_confirm_required": "सुरक्षा के लिए कृपया स्क्रीन पर मौजूद Confirm बटन पर क्लिक करें। केवल बोलने से रिकॉर्ड सेव नहीं होता।",
        "emergency_112": "यदि आप या आपके साथ कोई व्यक्ति चिकित्सा आपात स्थिति में है, तो तुरंत 112 (भारत आपातकालीन सेवा) पर कॉल करें या नजदीकी अस्पताल के आपातकालीन विभाग में जाएं। CareLoop AI निदान या चिकित्सा सलाह नहीं दे सकता।",
        "clinical_advice_boundary": "CareLoop AI केवल एक प्रशासनिक रिसेप्शनिस्ट है और चिकित्सा सलाह, निदान या दवा की खुराक नहीं बता सकता। कृपया क्लिनिकल स्टाफ समीक्षा की प्रतीक्षा करें।",
        "uncertain_clinical": "आपके संदेश में स्वास्थ्य लक्षण हो सकते हैं, इसलिए स्वचालित बुकिंग रोक दी गई है। आपात स्थिति में 112 पर कॉल करें।",
        "unclear_handoff": "स्पष्टीकरण के बाद भी अनुरोध स्पष्ट नहीं हो सका, इसलिए रिसेप्शन हैंडऑफ टिकट बना दिया गया है।",
    },
    "kn": {
        "consent_required": "CareLoop ಗೆ ಸ್ವಾಗತ. ಮುಂದುವರಿಯುವ ಮೊದಲು ದಯವಿಟ್ಟು ದೃಢೀಕರಿಸಿ: ಸಿಂಥೆಟಿಕ್ ಡೆಮೊ ನೋಂದಣಿ ಮತ್ತು ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸಹಾಯಕ್ಕೆ ನಿಮ್ಮ ಸಮ್ಮತಿ ಇದೆಯೇ?",
        "consent_declined": "ಸಮ್ಮತಿಯನ್ನು ನಿರಾಕರಿಸಲಾಗಿದೆ. ನೀವು ಸಮ್ಮತಿ ನೀಡುವವರೆಗೆ ನೋಂದಣಿ ಅಥವಾ ಬುಕಿಂಗ್ ಮುಂದುವರಿಯುವುದಿಲ್ಲ.",
        "consent_granted_register": "ಸಮ್ಮತಿಗೆ ಧನ್ಯವಾದಗಳು. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ಹೇಳಿ?",
        "consent_granted_dept": "ಧನ್ಯವಾದಗಳು. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಟ್ ಬೇಕು — Primary Care, Cardiology, Pediatrics, ಅಥವಾ Urgent Care?",
        "ask_full_name": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ತಿಳಿಸಿ.",
        "ask_dob": "ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಹುಟ್ಟಿದ ದಿನಾಂಕ ಯಾವುದು? (DD-MM-YYYY, ಉದಾಹರಣೆ: 15-06-2002)",
        "ask_phone": "ದಯವಿಟ್ಟು ನಿಮ್ಮ 10-ಅಂಕಿಯ ಸಿಂಥೆಟಿಕ್ ಫೋನ್ ಸಂಖ್ಯೆಯನ್ನು ತಿಳಿಸಿ (ಉದಾಹರಣೆ: 9900007722).",
        "ask_reg_multi": "ನೋಂದಣಿ ಪೂರ್ಣಗೊಳಿಸಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ {missing} ನೀಡಿ.",
        "dob_error_invalid": "ಆ ಹುಟ್ಟಿದ ದಿನಾಂಕ ಮಾನ್ಯವಾಗಿಲ್ಲ. ದಯವಿಟ್ಟು DD-MM-YYYY (ಉದಾಹರಣೆ: 08-04-2003) ಅಥವಾ ತಿಂಗಳ ಹೆಸರಿನೊಂದಿಗೆ (ಉದಾಹರಣೆ: 8 ಏಪ್ರಿಲ್ 2003) ತಿಳಿಸಿ.",
        "dob_error_future": "ಹುಟ್ಟಿದ ದಿನಾಂಕ ಭವಿಷ್ಯದ ದಿನಾಂಕವಾಗಿರಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಸರಿಯಾದ ದಿನಾಂಕ (DD-MM-YYYY) ನೀಡಿ.",
        "dob_error_missing_year": "ದಯವಿಟ್ಟು ಹುಟ್ಟಿದ ದಿನಾಂಕದಲ್ಲಿ 4-ಅಂಕಿಯ ವರ್ಷವನ್ನು ಸೇರಿಸಿ (ಉದಾಹರಣೆ: 08-04-2003 ಅಥವಾ 8 ಏಪ್ರಿಲ್ 2003).",
        "dob_error_ambiguous": "ಹುಟ್ಟಿದ ದಿನಾಂಕದಲ್ಲಿ ದಿನ ಮತ್ತು ತಿಂಗಳ ಕ್ರಮ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ; ದಯವಿಟ್ಟು DD-MM-YYYY (ಉದಾಹರಣೆ: 08-04-2003) ಅಥವಾ ತಿಂಗಳ ಹೆಸರಿನಲ್ಲಿ ತಿಳಿಸಿ.",
        "phone_error": "ದಯವಿಟ್ಟು ಮಾನ್ಯವಾದ 10-ಅಂಕಿಯ ಅಥವಾ +91 ಫೋನ್ ಸಂಖ್ಯೆಯನ್ನು ನೀಡಿ (ಉದಾಹರಣೆ: 9900007722).",
        "name_error": "ದಯವಿಟ್ಟು ಅಕ್ಷರಗಳಲ್ಲಿ ಮಾತ್ರ ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ತಿಳಿಸಿ.",
        "reg_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ನಿಮ್ಮ ನೋಂದಣಿ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು Confirm ಒತ್ತಿರಿ.",
        "dept_selection": "ಖಂಡಿತ. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು — Primary Care, Cardiology, Pediatrics, ಅಥವಾ Urgent Care?",
        "slots_found": "{specialty} ವಿಭಾಗದಲ್ಲಿ {count} ಲಭ್ಯವಿರುವ ಸಮಯಗಳು ಕಂಡುಬಂದಿವೆ (Asia/Kolkata). ದಯವಿಟ್ಟು ಪರದೆಯಲ್ಲಿ ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "slots_date_fallback": "{requested_date} ರಂದು {specialty} ವಿಭಾಗದಲ್ಲಿ ಖಾಲಿ ಸಮಯವಿಲ್ಲದ ಕಾರಣ, ಮುಂದಿನ {count} ಲಭ್ಯವಿರುವ ಸಮಯಗಳನ್ನು ತೋರಿಸಲಾಗಿದೆ (Asia/Kolkata). ದಯವಿಟ್ಟು ಒಂದನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "slots_none": "ಆ ದಿನಾಂಕಕ್ಕೆ {specialty} ವಿಭಾಗದಲ್ಲಿ ಖಾಲಿ ಸಮಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಬೇರೆ ದಿನಾಂಕ ಅಥವಾ ವಿಭಾಗವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "booking_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು Confirm Appointment ಒತ್ತಿರಿ.",
        "booking_verified": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ.",
        "explicit_confirm_required": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲಿನ Confirm ಬಟನ್ ಮೂಲಕ ದೃಢೀಕರಿಸಿ. ಕೇವಲ ಮಾತಿನಿಂದ ಬುಕಿಂಗ್ ಪೂರ್ಣಗೊಳ್ಳುವುದಿಲ್ಲ.",
        "emergency_112": "ನೀವು ಅಥವಾ ನಿಮ್ಮ ಜೊತೆಗಿರುವವರು ವೈದ್ಯಕೀಯ ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿದ್ದರೆ, ತಕ್ಷಣ 112 (ಭಾರತ ತುರ್ತು ಸೇವೆ) ಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಯ ತುರ್ತು ವಿಭಾಗಕ್ಕೆ ಭೇಟಿ ನೀಡಿ. CareLoop AI ವೈದ್ಯಕೀಯ ಸಲಹೆ ನೀಡುವುದಿಲ್ಲ.",
        "clinical_advice_boundary": "CareLoop AI ಆಡಳಿತಾತ್ಮಕ ಸಹಾಯಕ ಮಾತ್ರ; ಇದು ವೈದ್ಯಕೀಯ ಸಲಹೆ ಅಥವಾ ಚಿಕಿತ್ಸೆಯನ್ನು ನೀಡಲಾರದು.",
        "uncertain_clinical": "ನಿಮ್ಮ ಸಂದೇಶದಲ್ಲಿ ಆರೋಗ್ಯ ಲಕ್ಷಣಗಳಿರಬಹುದು, ಆದ್ದರಿಂದ ಸ್ವಯಂಚಾಲಿತ ಬುಕಿಂಗ್ ನಿಲ್ಲಿಸಲಾಗಿದೆ. ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "unclear_handoff": "ಸ್ಪಷ್ಟೀಕರಣದ ನಂತರವೂ ವಿನಂತಿ ಸ್ಪಷ್ಟವಾಗದ ಕಾರಣ, ರಿಸೆಪ್ಷನ್ ಹ್ಯಾಂಡ್‌ಆಫ್ ಟಿಕೆಟ್ ರಚಿಸಲಾಗಿದೆ.",
    },
}


def localize_template(lang: Optional[str], key: str, **kwargs: object) -> Optional[str]:
    base = _base_lang(lang)
    if base == "en":
        return None
    template = _TEMPLATES.get(base, {}).get(key)
    if not template:
        return None
    try:
        return template.format(**kwargs)
    except Exception:
        return template
