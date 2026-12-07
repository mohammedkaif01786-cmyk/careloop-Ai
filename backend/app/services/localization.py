"""Deterministic multilingual templates and intent helpers for CareLoop AI.

Maintains a single backend workflow, Conversation Orchestrator, Verified Action Engine,
and PostgreSQL database while supporting English (en-IN/en-US), Hindi (hi-IN),
Kannada (kn-IN), and Urdu (ur-IN).
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

SUPPORTED_LANGUAGES = {"en-IN", "en-US", "hi-IN", "kn-IN", "ur-IN"}


def normalize_language_code(lang: Optional[str]) -> str:
    if lang and lang in SUPPORTED_LANGUAGES:
        return lang
    return "en-IN"


def _base_lang(lang: Optional[str]) -> str:
    code = normalize_language_code(lang)
    if code.startswith("hi"):
        return "hi"
    if code.startswith("kn"):
        return "kn"
    if code.startswith("ur"):
        return "ur"
    return "en"


MULTILINGUAL_CONSENT_GRANT = re.compile(
    r"(?:\b(?:i consent|i agree|yes\b.*\bconsent|grant consent|accept|yes please|sure|okay|yes)\b|"
    r"हाँ\s*(?:मैं\s*)?(?:सहमत|मंज़ूर|सहमति)|मैं\s*सहमत\s*हूँ|सहमति\s*देता|सहमति\s*देती|"
    r"ಹೌದು\s*(?:ನಾನು\s*)?(?:ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ)|ನಾನು\s*ಒಪ್ಪುತ್ತೇನೆ|ಸಮ್ಮತಿ|"
    r"جی\s*ہاں|میں\s*(?:متفق|رضامند)\s*ہوں|رضامندی)",
    re.IGNORECASE,
)

MULTILINGUAL_CONSENT_DECLINE = re.compile(
    r"(?:\b(?:decline|refuse|do not consent|don't consent|no consent|withdraw consent|no)\b|"
    r"नहीं|अस्वीकार|मना|सहमति\s*नहीं|"
    r"ಇಲ್ಲ|ನಿರಾಕರಿಸುತ್ತೇನೆ|ಸಮ್ಮತಿ\s*ಇಲ್ಲ|"
    r"نہیں|انکار|رضامند\s*نہیں)",
    re.IGNORECASE,
)

MULTILINGUAL_DEPARTMENT_PATTERNS: List[tuple[re.Pattern[str], str]] = [
    (re.compile(r"cardiology|heart|हृदय|कार्डियोलॉजी|दिल\s*के\s*डॉक्टर|ಹೃದಯ|ಕಾರ್ಡಿಯಾಲಜಿ|دل\s*کے\s*شعبے|کارڈیالوجی", re.IGNORECASE), "Cardiology"),
    (re.compile(r"pediatrics|paediatrics|child|बाल\s*रोग|बच्चों\s*के\s*डॉक्टर|पीडियाट्रिक्स|ಮಕ್ಕಳ|ಪೀಡಿಯಾಟ್ರಿಕ್ಸ್|بچوں\s*کے\s*شعبے", re.IGNORECASE), "Pediatrics"),
    (re.compile(r"urgent\s*care|अर्जेंट\s*केयर|तुरंत\s*देखभाल|ತುರ್ತು\s*ಚಿಕಿತ್ಸೆ|ಅರ್ಜೆಂಟ್|فوری\s*طبی|ارجنٹ\s*کیئر", re.IGNORECASE), "Urgent Care"),
    (re.compile(r"primary\s*care|general\s*(?:medicine|physician)|सामान्य\s*चिकित्सा|प्राइमरी\s*केयर|जनरल\s*डॉक्टर|ಸಾಮಾನ್ಯ\s*ಚಿಕಿತ್ಸೆ|ಪ್ರೈಮರಿ\s*ಕೇರ್|بنیادی\s*طبی|جنرل\s*ڈاکٹر", re.IGNORECASE), "Primary Care"),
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
    if "day after tomorrow" in lowered or "परसों" in text or "ನಾಡಿದ್ದು" in text or "پرسوں" in text:
        return "day after tomorrow"
    if "tomorrow" in lowered or "कल" in text or "ನಾಳೆ" in text or "کل" in text:
        return "tomorrow"
    if "today" in lowered or "आज" in text or "ಇಂದು" in text or "آج" in text:
        return "today"
    return None


_TEMPLATES: Dict[str, Dict[str, str]] = {
    "hi": {
        "consent_required": "आगे बढ़ने से पहले कृपया पुष्टि करें: क्या आप CareLoop AI को सिंथेटिक डेमो पंजीकरण विवरण प्रोसेस करने की सहमति देते हैं?",
        "consent_declined": "सहमति अस्वीकार कर दी गई है। जब तक आप सहमति नहीं देते, पंजीकरण या बुकिंग आगे नहीं बढ़ेगी।",
        "consent_granted_register": "सहमति के लिए धन्यवाद। कृपया अपना पूरा नाम, जन्म तिथि (DD-MM-YYYY), और सिंथेटिक 10-अंकों का फ़ोन नंबर बताएं।",
        "consent_granted_dept": "धन्यवाद। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं (Primary Care, Cardiology, Pediatrics, या Urgent Care)?",
        "ask_full_name": "कृपया अपना पूरा नाम बताएं।",
        "ask_dob": "धन्यवाद। कृपया अपनी जन्म तिथि बताएं (उदाहरण: 15-06-2002)।",
        "ask_phone": "कृपया अपना 10-अंकों का सिंथेटिक फ़ोन नंबर एक-एक अंक बोलकर बताएं।",
        "ask_reg_multi": "सिंथेटिक पंजीकरण पूरा करने के लिए कृपया अपना {missing} बताएं।",
        "reg_confirm_ready": "कृपया स्क्रीन पर अपने सिंथेटिक पंजीकरण विवरण की समीक्षा करें और जारी रखने के लिए Confirm पर क्लिक करें।",
        "dept_selection": "ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं? उपलब्ध विभाग: Primary Care, Cardiology, Pediatrics, Urgent Care।",
        "slots_found": "मुझे {specialty} विभाग में {count} उपलब्ध स्लॉट मिले हैं (समय Asia/Kolkata में)। कृपया स्क्रीन पर समय चुनें।",
        "slots_none": "उस तिथि के लिए {specialty} में कोई खाली स्लॉट नहीं मिला। कृपया कोई अन्य तिथि या विभाग चुनें।",
        "booking_confirm_ready": "कृपया स्क्रीन पर अपॉइंटमेंट विवरण की समीक्षा करें और पुष्टि करने के लिए Confirm Appointment पर क्लिक करें।",
        "booking_verified": "आपका अपॉइंटमेंट पक्का और सत्यापित हो गया है। कृपया अपनी रसीद सुरक्षित रखें।",
        "explicit_confirm_required": "कृपया स्क्रीन पर मौजूद Confirm बटन से पुष्टि करें। केवल बोलने या लिखने से रिकॉर्ड सेव नहीं होता।",
        "emergency_112": "यदि आप या आपके साथ कोई व्यक्ति चिकित्सा आपात स्थिति में है, तो तुरंत 112 (भारत आपातकालीन सेवा) पर कॉल करें या नजदीकी अस्पताल के आपातकालीन विभाग में जाएं। CareLoop AI निदान या चिकित्सा सलाह नहीं दे सकता।",
        "clinical_advice_boundary": "CareLoop AI केवल एक प्रशासनिक रिसेप्शनिस्ट है और चिकित्सा सलाह, निदान या दवा की खुराक नहीं बता सकता। कृपया क्लिनिकल स्टाफ समीक्षा की प्रतीक्षा करें।",
        "uncertain_clinical": "आपके संदेश में स्वास्थ्य लक्षण हो सकते हैं, इसलिए स्वचालित बुकिंग रोक दी गई है। आपात स्थिति में 112 पर कॉल करें।",
        "unclear_handoff": "स्पष्टीकरण के बाद भी अनुरोध स्पष्ट नहीं हो सका, इसलिए रिसेप्शन हैंडऑफ टिकट बना दिया गया है।",
    },
    "kn": {
        "consent_required": "ಮುಂದುವರಿಯುವ ಮೊದಲು ದಯವಿಟ್ಟು ದೃಢೀಕರಿಸಿ: ಸಿಂಥೆಟಿಕ್ ಡೆಮೊ ನೋಂದಣಿ ಮಾಹಿತಿಯನ್ನು ಪ್ರಕ್ರಿಯೆಗೊಳಿಸಲು CareLoop AI ಗೆ ನಿಮ್ಮ ಸಮ್ಮತಿ ಇದೆಯೇ?",
        "consent_declined": "ಸಮ್ಮತಿಯನ್ನು ನಿರಾಕರಿಸಲಾಗಿದೆ. ನೀವು ಸಮ್ಮತಿ ನೀಡುವವರೆಗೆ ನೋಂದಣಿ ಅಥವಾ ಬುಕಿಂಗ್ ಮುಂದುವರಿಯುವುದಿಲ್ಲ.",
        "consent_granted_register": "ಸಮ್ಮತಿಗೆ ಧನ್ಯವಾದಗಳು. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರು, ಹುಟ್ಟಿದ ದಿನಾಂಕ (DD-MM-YYYY), ಮತ್ತು ಸಿಂಥೆಟಿಕ್ 10-ಅಂಕಿಯ ಫೋನ್ ಸಂಖ್ಯೆಯನ್ನು ತಿಳಿಸಿ.",
        "consent_granted_dept": "ಧನ್ಯವಾದಗಳು. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು (Primary Care, Cardiology, Pediatrics, ಅಥವಾ Urgent Care)?",
        "ask_full_name": "ದಯವಿಟ್ಟು ನಿಮ್ಮ ಪೂರ್ಣ ಹೆಸರನ್ನು ತಿಳಿಸಿ.",
        "ask_dob": "ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಹುಟ್ಟಿದ ದಿನಾಂಕವನ್ನು ತಿಳಿಸಿ (ಉದಾಹರಣೆ: 15-06-2002).",
        "ask_phone": "ದಯವಿಟ್ಟು ನಿಮ್ಮ 10-ಅಂಕಿಯ ಸಿಂಥೆಟಿಕ್ ಫೋನ್ ಸಂಖ್ಯೆಯನ್ನು ಒಂದೊಂದೇ ಅಂಕಿಯಾಗಿ ತಿಳಿಸಿ.",
        "ask_reg_multi": "ಸಿಂಥೆಟಿಕ್ ನೋಂದಣಿಯನ್ನು ಪೂರ್ಣಗೊಳಿಸಲು ದಯವಿಟ್ಟು ನಿಮ್ಮ {missing} ನೀಡಿ.",
        "reg_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ನಿಮ್ಮ ನೋಂದಣಿ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು Confirm ಬಟನ್ ಒತ್ತಿರಿ.",
        "dept_selection": "ಖಂಡಿತ. ನಿಮಗೆ ಯಾವ ವಿಭಾಗದಲ್ಲಿ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು? ಲಭ್ಯವಿರುವ ವಿಭಾಗಗಳು: Primary Care, Cardiology, Pediatrics, Urgent Care.",
        "slots_found": "{specialty} ವಿಭಾಗದಲ್ಲಿ {count} ಲಭ್ಯವಿರುವ ಸ್ಲಾಟ್‌ಗಳು ಕಂಡುಬಂದಿವೆ (Asia/Kolkata ಸಮಯ). ದಯವಿಟ್ಟು ಪರದೆಯಲ್ಲಿ ಸಮಯವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "slots_none": "ಆ ದಿನಾಂಕಕ್ಕೆ {specialty} ವಿಭಾಗದಲ್ಲಿ ಖಾಲಿ ಸ್ಲಾಟ್‌ಗಳಿಲ್ಲ. ದಯವಿಟ್ಟು ಬೇರೆ ದಿನಾಂಕ ಅಥವಾ ವಿಭಾಗವನ್ನು ಆಯ್ಕೆಮಾಡಿ.",
        "booking_confirm_ready": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ವಿವರಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಮತ್ತು Confirm Appointment ಒತ್ತಿರಿ.",
        "booking_verified": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲ್ಪಟ್ಟಿದೆ ಮತ್ತು ಪರಿಶೀಲಿಸಲ್ಪಟ್ಟಿದೆ.",
        "explicit_confirm_required": "ದಯವಿಟ್ಟು ಪರದೆಯ ಮೇಲಿನ Confirm ಬಟನ್ ಮೂಲಕ ದೃಢೀಕರಿಸಿ. ಕೇವಲ ಮಾತಿನಿಂದ ಬುಕಿಂಗ್ ಪೂರ್ಣಗೊಳ್ಳುವುದಿಲ್ಲ.",
        "emergency_112": "ನೀವು ಅಥವಾ ನಿಮ್ಮ ಜೊತೆಗಿರುವವರು ವೈದ್ಯಕೀಯ ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿದ್ದರೆ, ತಕ್ಷಣ 112 (ಭಾರತ ತುರ್ತು ಸೇವೆ) ಗೆ ಕರೆ ಮಾಡಿ ಅಥವಾ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಯ ತುರ್ತು ವಿಭಾಗಕ್ಕೆ ಭೇಟಿ ನೀಡಿ. CareLoop AI ವೈದ್ಯಕೀಯ ಸಲಹೆ ನೀಡುವುದಿಲ್ಲ.",
        "clinical_advice_boundary": "CareLoop AI ಆಡಳಿತಾತ್ಮಕ ಸಹಾಯಕ ಮಾತ್ರ; ಇದು ವೈದ್ಯಕೀಯ ಸಲಹೆ ಅಥವಾ ಚಿಕಿತ್ಸೆಯನ್ನು ನೀಡಲಾರದು.",
        "uncertain_clinical": "ನಿಮ್ಮ ಸಂದೇಶದಲ್ಲಿ ಆರೋಗ್ಯ ಲಕ್ಷಣಗಳಿರಬಹುದು, ಆದ್ದರಿಂದ ಸ್ವಯಂಚಾಲಿತ ಬುಕಿಂಗ್ ನಿಲ್ಲಿಸಲಾಗಿದೆ. ತುರ್ತು ಇದ್ದರೆ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
        "unclear_handoff": "ಸ್ಪಷ್ಟೀಕರಣದ ನಂತರವೂ ವಿನಂತಿ ಸ್ಪಷ್ಟವಾಗದ ಕಾರಣ, ರಿಸೆಪ್ಷನ್ ಹ್ಯಾಂಡ್‌ಆಫ್ ಟಿಕೆಟ್ ರಚಿಸಲಾಗಿದೆ.",
    },
    "ur": {
        "consent_required": "آگے بڑھنے سے پہلے براہِ کرم تصدیق کریں: کیا آپ مصنوعی ڈیمو معلومات کی پروسیسنگ کے لیے CareLoop AI کو رضامندی دیتے ہیں؟",
        "consent_declined": "رضامندی مسترد کر دی گئی ہے۔ رضامندی کے بغیر رجسٹریشن یا بکنگ آگے نہیں بڑھے گی۔",
        "consent_granted_register": "رضامندی کا شکریہ۔ براہِ کرم اپنا پورا نام، تاریخِ پیدائش (DD-MM-YYYY)، اور 10 ہندسوں کا مصنوعی فون نمبر بتائیں۔",
        "consent_granted_dept": "شکریہ۔ آپ کس شعبے میں اپائنٹمنٹ لینا چاہتے ہیں (Primary Care, Cardiology, Pediatrics, یا Urgent Care)؟",
        "ask_full_name": "براہِ کرم اپنا پورا نام بتائیں۔",
        "ask_dob": "شکریہ۔ آپ کی تاریخِ پیدائش کیا ہے؟",
        "ask_phone": "براہِ کرم اپنا 10 ہندسوں کا مصنوعی فون نمبر بتائیں۔",
        "ask_reg_multi": "رجسٹریشن مکمل کرنے کے لیے براہِ کرم اپنا {missing} فراہم کریں۔",
        "reg_confirm_ready": "براہِ کرم اسکرین پر اپنی تفصیلات دیکھیں اور Confirm پر کلک کریں۔",
        "dept_selection": "ضرور، آپ کس شعبے میں اپائنٹمنٹ لینا چاہتے ہیں؟ Primary Care, Cardiology, Pediatrics, Urgent Care۔",
        "slots_found": "{specialty} میں {count} دستیاب اوقات ملے ہیں (Asia/Kolkata وقت)۔ براہِ کرم اسکرین پر وقت منتخب کریں۔",
        "slots_none": "اس تاریخ کے لیے {specialty} میں کوئی خالی وقت نہیں ملا۔ براہِ کرم دوسری تاریخ یا شعبہ منتخب کریں۔",
        "booking_confirm_ready": "براہِ کرم اسکرین پر اپائنٹمنٹ کی تفصیلات دیکھیں اور Confirm Appointment پر کلک کریں۔",
        "booking_verified": "آپ کی اپائنٹمنٹ تصدیق شدہ اور محفوظ ہو گئی ہے۔",
        "explicit_confirm_required": "براہِ کرم اسکرین پر Confirm بٹن سے تصدیق کریں۔ صرف بولنے سے بکنگ نہیں ہوگی۔",
        "emergency_112": "اگر آپ یا آپ کے ساتھ کوئی شخص طبی ہنگامی حالت میں ہے، تو فوری طور پر 112 (بھارت ایمرجنسی سروس) پر کال کریں یا قریبی اسپتال جائیں۔ CareLoop AI طبی مشورہ نہیں دیتا۔",
        "clinical_advice_boundary": "CareLoop AI صرف انتظامی معاون ہے اور طبی تشخیص یا دوا کا مشورہ نہیں دے سکتا۔",
        "uncertain_clinical": "آپ کے پیغام میں طبی علامات ہو سکتی ہیں، اس لیے خودکار بکنگ روک دی گئی ہے۔ ہنگامی صورت میں 112 پر کال کریں۔",
        "unclear_handoff": "وضاحت کے باوجود درخواست واضح نہ ہو سکی، اس لیے استقبالیہ ہینڈ آف ٹکٹ بنا دیا گیا ہے۔",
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
