"""Phase 9.5: Professional Mobile-Responsive Multilingual Email Templates (English, Hindi, Kannada).

Strict Healthcare Data Minimization & Security Rules:
  - Never include diagnoses, symptoms, laboratory measurement values, passwords, or access codes.
  - Direct patients to the authenticated CareLoop portal link for private details.
  - Enforce trusted portal base URLs: HTTPS required in hosted/production environments;
    http://localhost or http://127.0.0.1 permitted ONLY during explicit local development.
  - Provide clear localized preference management / unsubscribe guidance mapped to
    CareLoop's real PATCH /api/v1/sessions/{session_id}/email-preferences workflow.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Dict, Optional
from urllib.parse import urlparse


DEFAULT_TRUSTED_PORTAL_URL = "https://careloop-ai-frontend.onrender.com"


@dataclass
class RenderedEmailTemplate:
    subject: str
    body_text: str
    body_html: str


def resolve_trusted_portal_url(raw_url: str, *, app_env: str = "development") -> str:
    """Validate portal URL: HTTPS required in hosted envs; localhost HTTP allowed only in development."""
    candidate = (raw_url or "").strip().rstrip("/")
    if not candidate:
        return DEFAULT_TRUSTED_PORTAL_URL
    parsed = urlparse(candidate)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https" and host:
        return candidate
    if scheme == "http" and app_env.strip().lower() == "development" and host in {"localhost", "127.0.0.1"}:
        return candidate
    return DEFAULT_TRUSTED_PORTAL_URL


_UI_CHROME: Dict[str, Dict[str, str]] = {
    "en-IN": {
        "brand_tagline": "Verified Hospital Reception & Patient Coordination",
        "cta_button": "Open CareLoop Portal",
        "staff_cta_button": "Open Staff Operations Console",
        "ref_label": "Reference",
        "clinic_label": "Clinic",
        "slot_label": "Scheduled Time (IST)",
        "queue_label": "Operations Queue",
        "privacy_notice": (
            "Privacy Notice: For your protection, clinical details, diagnoses, laboratory measurements, "
            "and access credentials are never included in emails."
        ),
        "prefs_text": "Manage email preferences or unsubscribe at any time in the authenticated CareLoop Portal:",
        "prefs_link_label": "Manage Notification Preferences / Unsubscribe",
        "demo_footer": "CareLoop AI Synthetic Demonstration — Team Crimson Codex",
    },
    "hi-IN": {
        "brand_tagline": "सत्यापित अस्पताल रिसेप्शन और रोगी समन्वय",
        "cta_button": "CareLoop पोर्टल खोलें",
        "staff_cta_button": "स्टाफ ऑपरेशंस कंसोल खोलें",
        "ref_label": "संदर्भ संख्या",
        "clinic_label": "क्लीनिक",
        "slot_label": "निर्धारित समय (IST)",
        "queue_label": "ऑपरेशंस क्यू",
        "privacy_notice": (
            "गोपनीयता सूचना: आपकी सुरक्षा के लिए ईमेल में कभी भी निदान, लैब रिपोर्ट के मान, "
            "या लॉगिन क्रेडेंशियल शामिल नहीं किए जाते।"
        ),
        "prefs_text": "आप किसी भी समय प्रमाणित CareLoop पोर्टल में ईमेल प्राथमिकताएं बदल सकते हैं या सदस्यता समाप्त कर सकते हैं:",
        "prefs_link_label": "ईमेल प्राथमिकताएं बदलें / सदस्यता समाप्त करें",
        "demo_footer": "CareLoop AI सिंथेटिक डेमो — टीम क्रिमसन कोडेक्स",
    },
    "kn-IN": {
        "brand_tagline": "ಪರಿಶೀಲಿಸಿದ ಆಸ್ಪತ್ರೆ ಸ್ವಾಗತ ಮತ್ತು ರೋಗಿ ಸಮನ್ವಯ",
        "cta_button": "CareLoop ಪೋರ್ಟಲ್ ತೆರೆಯಿರಿ",
        "staff_cta_button": "ಸಿಬ್ಬಂದಿ ಕಾರ್ಯಾಚರಣೆ ಕನ್ಸೋಲ್ ತೆರೆಯಿರಿ",
        "ref_label": "ಉಲ್ಲೇಖ ಸಂಖ್ಯೆ",
        "clinic_label": "ಕ್ಲಿನಿಕ್",
        "slot_label": "ನಿಗದಿತ ಸಮಯ (IST)",
        "queue_label": "ಕಾರ್ಯಾಚರಣೆ ಸರದಿ",
        "privacy_notice": (
            "ಗೌಪ್ಯತಾ ಸೂಚನೆ: ನಿಮ್ಮ ಸುರಕ್ಷತೆಗಾಗಿ ರೋಗನಿರ್ಣಯ, ಪ್ರಯೋಗಾಲಯದ ಮೌಲ್ಯಗಳು ಅಥವಾ "
            "ಪ್ರವೇಶ ಪಾಸ್‌ವರ್ಡ್‌ಗಳನ್ನು ಇಮೇಲ್‌ನಲ್ಲಿ ಎಂದಿಗೂ ಕಳುಹಿಸಲಾಗುವುದಿಲ್ಲ."
        ),
        "prefs_text": "ದೃಢೀಕರಿಸಿದ CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ನೀವು ಯಾವುದೇ ಸಮಯದಲ್ಲಿ ಇಮೇಲ್ ಆದ್ಯತೆಗಳನ್ನು ನಿರ್ವಹಿಸಬಹುದು ಅಥವಾ ಅನ್‌ಸಬ್‌ಸ್ಕ್ರೈಬ್ ಮಾಡಬಹುದು:",
        "prefs_link_label": "ಇಮೇಲ್ ಆದ್ಯತೆಗಳನ್ನು ನಿರ್ವಹಿಸಿ / ಅನ್‌ಸಬ್‌ಸ್ಕ್ರೈಬ್ ಮಾಡಿ",
        "demo_footer": "CareLoop AI ಸಿಂಥೆಟಿಕ್ ಡೆಮೊ — ಟೀಮ್ ಕ್ರಿಮ್ಸನ್ ಕೋಡೆಕ್ಸ್",
    },
}


_PATIENT_TEMPLATES: Dict[str, Dict[str, Dict[str, str]]] = {
    "booking_confirmed": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Appointment Confirmed ({reference})",
            "heading": "Appointment Verified & Confirmed",
            "headline": "Your appointment has been independently verified and confirmed.",
            "cta": "View or manage your appointment in the authenticated CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] अपॉइंटमेंट की पुष्टि हो गई ({reference})",
            "heading": "अपॉइंटमेंट सत्यापित और कन्फर्म हो गया",
            "headline": "आपका अपॉइंटमेंट स्वतंत्र रूप से सत्यापित और कन्फर्म हो गया है।",
            "cta": "विवरण देखने के लिए CareLoop पोर्टल पर जाएं: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಅಪಾಯಿಂಟ್‌ಮೆಟ್ ದೃಢೀಕರಿಸಲಾಗಿದೆ ({reference})",
            "heading": "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಪರಿಶೀಲಿಸಿ ದೃಢೀಕರಿಸಲಾಗಿದೆ",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಸ್ವತಂತ್ರವಾಗಿ ಪರಿಶೀಲಿಸಿ ದೃಢೀಕರಿಸಲಾಗಿದೆ.",
            "cta": "ವಿವರಗಳಿಗಾಗಿ CareLoop ಪೋರ್ಟಲ್‌ಗೆ ಭೇಟಿ ನೀಡಿ: {portal_url}",
        },
    },
    "booking_rescheduled": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Appointment Rescheduled ({reference})",
            "heading": "Appointment Rescheduled",
            "headline": "Your appointment has been verified and moved to your updated slot.",
            "cta": "Review your updated schedule in the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] अपॉइंटमेंट का समय बदला गया ({reference})",
            "heading": "अपॉइंटमेंट पुनर्निर्धारित हो गया",
            "headline": "आपका अपॉइंटमेंट सत्यापित होकर नए समय पर पुनर्निर्धारित हो गया है।",
            "cta": "नया विवरण CareLoop पोर्टल पर देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಮರುನಿಗದಿಪಡಿಸಲಾಗಿದೆ ({reference})",
            "heading": "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಮರುನಿಗದಿಪಡಿಸಲಾಗಿದೆ",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಹೊಸ ಸಮಯಕ್ಕೆ ಪರಿಶೀಲಿಸಿ ಮರುನಿಗದಿಪಡಿಸಲಾಗಿದೆ.",
            "cta": "ನವೀಕರಿಸಿದ ವಿವರಗಳಿಗೆ CareLoop ಪೋರ್ಟಲ್ ನೋಡಿ: {portal_url}",
        },
    },
    "booking_cancelled": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Appointment Cancelled ({reference})",
            "heading": "Appointment Cancellation Verified",
            "headline": "Your appointment cancellation has been verified and any pending reminders have been stopped.",
            "cta": "To book a new appointment, visit the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] अपॉइंटमेंट रद्द किया गया ({reference})",
            "heading": "अपॉइंटमेंट रद्द होने की पुष्टि",
            "headline": "आपका अपॉइंटमेंट सफलतापूर्वक रद्द कर दिया गया है और लंबित रिमाइंडर रोक दिए गए हैं।",
            "cta": "नया अपॉइंटमेंट बुक करने के लिए CareLoop पोर्टल पर जाएं: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ ({reference})",
            "heading": "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದತಿ ದೃಢೀಕರಿಸಲಾಗಿದೆ",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದತಿಯನ್ನು ದೃಢೀಕರಿಸಲಾಗಿದೆ ಮತ್ತು ಬಾಕಿ ಜ್ಞಾಪನೆಗಳನ್ನು ನಿಲ್ಲಿಸಲಾಗಿದೆ.",
            "cta": "ಹೊಸ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಾಗಿ CareLoop ಪೋರ್ಟಲ್‌ಗೆ ಭೇಟಿ ನೀಡಿ: {portal_url}",
        },
    },
    "appointment_reminder": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Upcoming Appointment Reminder ({reference})",
            "heading": "Upcoming Appointment Reminder",
            "headline": "This is a reminder for your upcoming verified appointment.",
            "cta": "Manage or reschedule via CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] आगामी अपॉइंटमेंट रिमाइंडर ({reference})",
            "heading": "आगामी अपॉइंटमेंट रिमाइंडर",
            "headline": "आपके आगामी सत्यापित अपॉइंटमेंट के लिए यह रिमाइंडर है।",
            "cta": "CareLoop पोर्टल पर विवरण देखें या समय बदलें: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಜ್ಞಾಪನೆ ({reference})",
            "heading": "ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಜ್ಞಾಪನೆ",
            "headline": "ನಿಮ್ಮ ಮುಂಬರುವ ಪರಿಶೀಲಿತ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಾಗಿ ಇದು ಜ್ಞಾಪನೆಯಾಗಿದೆ.",
            "cta": "CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ನಿರ್ವಹಿಸಿ ಅಥವಾ ಮರುನಿಗದಿಪಡಿಸಿ: {portal_url}",
        },
    },
    "revisit_reminder": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Recommended Follow-Up Visit Reminder ({reference})",
            "heading": "Clinician-Recommended Follow-Up Reminder",
            "headline": "Your care team recorded a recommended follow-up visit window.",
            "cta": "Book your follow-up visit via CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] अनुशंसित फॉलो-अप विज़िट रिमाइंडर ({reference})",
            "heading": "फॉलो-अप विज़िट रिमाइंडर",
            "headline": "आपकी देखभाल टीम ने अनुशंसित फॉलो-अप विज़िट दर्ज की है।",
            "cta": "CareLoop पोर्टल पर फॉलो-अप बुक करें: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಭೇಟಿ ಜ್ಞಾಪನೆ ({reference})",
            "heading": "ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಜ್ಞಾಪನೆ",
            "headline": "ನಿಮ್ಮ ಆರೈಕೆ ತಂಡವು ಶಿಫಾರಸು ಮಾಡಿದ ಫಾಲೋ-ಅಪ್ ಭೇಟಿಯನ್ನು ದಾಖಲಿಸಿದೆ.",
            "cta": "CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಫಾಲೋ-ಅಪ್ ಬುಕ್ ಮಾಡಿ: {portal_url}",
        },
    },
    "lab_report_ready": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Laboratory Report Status Update ({reference})",
            "heading": "Laboratory Report Ready",
            "headline": "Your requested laboratory report status is now marked Ready. Clinical values are never sent by email.",
            "cta": "Sign in to the authenticated CareLoop Portal to view report readiness: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] लैब रिपोर्ट स्थिति अपडेट ({reference})",
            "heading": "लैब रिपोर्ट तैयार है",
            "headline": "आपकी लैब रिपोर्ट की स्थिति अब 'तैयार' (Ready) है। सुरक्षा हेतु रिपोर्ट के मान ईमेल में नहीं भेजे जाते।",
            "cta": "प्रमाणित CareLoop पोर्टल पर रिपोर्ट स्थिति देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ನವೀಕರಣ ({reference})",
            "heading": "ಲ್ಯಾಬ್ ವರದಿ ಸಿದ್ಧವಾಗಿದೆ",
            "headline": "ನಿಮ್ಮ ಲ್ಯಾಬ್ ವರದಿಯ ಸ್ಥಿತಿ ಈಗ 'ಸಿದ್ಧವಾಗಿದೆ' (Ready). ಸುರಕ್ಷತೆಗಾಗಿ ವರದಿಯ ಮೌಲ್ಯಗಳನ್ನು ಇಮೇಲ್‌ನಲ್ಲಿ ಕಳುಹಿಸುವುದಿಲ್ಲ.",
            "cta": "ದೃಢೀಕರಿಸಿದ CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ವರದಿ ಸ್ಥಿತಿ ಪರಿಶೀಲಿಸಿ: {portal_url}",
        },
    },
    "callback_update": {
        "en-IN": {
            "subject": "[CareLoop AI Demo] Callback Request Update ({reference})",
            "heading": "Callback Request Update",
            "headline": "There is an administrative update on your hospital desk callback request.",
            "cta": "Review your callback status in the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "[CareLoop AI Demo] कॉलबैक अनुरोध अपडेट ({reference})",
            "heading": "कॉलबैक अनुरोध अपडेट",
            "headline": "आपके अस्पताल डेस्क कॉलबैक अनुरोध पर एक नया अपडेट है।",
            "cta": "CareLoop पोर्टल पर स्थिति देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "[CareLoop AI Demo] ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿ ನವೀಕರಣ ({reference})",
            "heading": "ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿ ನವೀಕರಣ",
            "headline": "ನಿಮ್ಮ ಆಸ್ಪತ್ರೆ ಡೆಸ್ಕ್ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯಲ್ಲಿ ಹೊಸ ನವೀಕರಣವಿದೆ.",
            "cta": "CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಸ್ಥಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ: {portal_url}",
        },
    },
}

_STAFF_TEMPLATES: Dict[str, Dict[str, str]] = {
    "staff_urgent_handoff": {
        "subject": "[CareLoop AI Demo] Urgent Handoff Alert ({reference})",
        "heading": "Urgent Handoff Assigned to Queue",
    },
    "staff_callback_assigned": {
        "subject": "[CareLoop AI Demo] Callback Assigned ({reference})",
        "heading": "Callback Request Assigned to You",
    },
    "staff_sla_overdue": {
        "subject": "[CareLoop AI Demo] Overdue SLA Alert ({reference})",
        "heading": "Overdue SLA Escalation Alert",
    },
    "staff_supervisor_escalation": {
        "subject": "[CareLoop AI Demo] Supervisor Escalation ({reference})",
        "heading": "Supervisor Escalation Required",
    },
}


def _render_responsive_html(
    *,
    lang: str,
    heading: str,
    headline: str,
    reference: str,
    clinic_name: str,
    secondary_label: str,
    secondary_value: Optional[str],
    cta_url: str,
    cta_label: str,
    prefs_url: Optional[str],
    is_staff: bool = False,
) -> str:
    chrome = _UI_CHROME.get(lang, _UI_CHROME["en-IN"])
    accent = "#b45309" if is_staff else "#0f766e"
    secondary_row = (
        f"<tr><td style=\"padding:6px 0;color:#475569;font-size:14px;\"><strong>{escape(secondary_label)}:</strong></td>"
        f"<td style=\"padding:6px 0;color:#0f172a;font-size:14px;text-align:right;\">{escape(secondary_value)}</td></tr>"
        if secondary_value
        else ""
    )
    prefs_block = (
        f"<p style=\"margin:12px 0 0 0;font-size:12px;color:#475569;line-height:1.5;\">"
        f"{escape(chrome['prefs_text'])} "
        f"<a href=\"{escape(prefs_url)}\" style=\"color:{accent};text-decoration:underline;\">"
        f"{escape(chrome['prefs_link_label'])}</a></p>"
        if prefs_url
        else ""
    )
    safety_line = (
        "<p style=\"margin:8px 0 0 0;font-size:12px;color:#64748b;\">"
        "Emergency clinical guidance does not depend on email delivery.</p>"
        if is_staff
        else ""
    )
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"UTF-8\"/>"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1.0\"/></head>"
        "<body style=\"margin:0;padding:0;background-color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;\">"
        "<table role=\"presentation\" width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"background-color:#f1f5f9;padding:20px 12px;\">"
        "<tr><td align=\"center\">"
        "<table role=\"presentation\" width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"max-width:600px;background-color:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;\">"
        f"<tr><td style=\"background-color:{accent};padding:20px 24px;color:#ffffff;\">"
        "<div style=\"font-size:18px;font-weight:700;letter-spacing:0.2px;\">CareLoop AI</div>"
        f"<div style=\"font-size:12px;opacity:0.9;margin-top:4px;\">{escape(chrome['brand_tagline'])}</div>"
        "</td></tr>"
        "<tr><td style=\"padding:24px;\">"
        f"<h1 style=\"margin:0 0 10px 0;font-size:20px;line-height:1.3;color:#0f172a;\">{escape(heading)}</h1>"
        f"<p style=\"margin:0 0 18px 0;font-size:15px;line-height:1.55;color:#334155;\">{escape(headline)}</p>"
        "<table role=\"presentation\" width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"background-color:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 16px;margin-bottom:20px;\">"
        f"<tr><td style=\"padding:6px 0;color:#475569;font-size:14px;\"><strong>{escape(chrome['ref_label'])}:</strong></td>"
        f"<td style=\"padding:6px 0;color:#0f172a;font-size:14px;text-align:right;font-family:monospace;\">{escape(reference)}</td></tr>"
        f"<tr><td style=\"padding:6px 0;color:#475569;font-size:14px;\"><strong>{escape(chrome['clinic_label'])}:</strong></td>"
        f"<td style=\"padding:6px 0;color:#0f172a;font-size:14px;text-align:right;\">{escape(clinic_name)}</td></tr>"
        f"{secondary_row}"
        "</table>"
        "<table role=\"presentation\" cellspacing=\"0\" cellpadding=\"0\" style=\"margin-bottom:20px;\"><tr>"
        f"<td style=\"border-radius:8px;background-color:{accent};\">"
        f"<a href=\"{escape(cta_url)}\" style=\"display:inline-block;padding:12px 22px;font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;\">"
        f"{escape(cta_label)}</a></td></tr></table>"
        "<div style=\"border-top:1px solid #e2e8f0;padding-top:14px;\">"
        f"<p style=\"margin:0;font-size:12px;color:#475569;line-height:1.5;\">{escape(chrome['privacy_notice'])}</p>"
        f"{prefs_block}"
        f"{safety_line}"
        f"<p style=\"margin:10px 0 0 0;font-size:11px;color:#94a3b8;\">{escape(chrome['demo_footer'])}</p>"
        "</div></td></tr></table></td></tr></table></body></html>"
    )


def render_transactional_email(
    *,
    notification_type: str,
    language_code: str,
    reference: str,
    clinic_name: str,
    portal_url: str,
    slot_ist: Optional[str] = None,
    queue_label: Optional[str] = None,
    app_env: str = "development",
) -> RenderedEmailTemplate:
    """Render privacy-minimized, mobile-responsive EN/HI/KN subject, plain text, and HTML body."""
    trusted_base = resolve_trusted_portal_url(portal_url, app_env=app_env)

    if notification_type in _STAFF_TEMPLATES:
        staff_pack = _STAFF_TEMPLATES[notification_type]
        subj = staff_pack["subject"].format(reference=reference)
        staff_url = f"{trusted_base}/staff"
        chrome = _UI_CHROME["en-IN"]
        headline = (
            "An operational item requires authorized staff attention. "
            "Patient details are minimized in email alerts; review full records in the authenticated Staff Console."
        )
        text = (
            f"{subj}\n\n"
            f"Clinic: {clinic_name}\n"
            f"Reference: {reference}\n"
            f"Queue: {queue_label or 'Reception'}\n\n"
            f"{headline}\n"
            f"Open CareLoop Staff Console: {staff_url}\n\n"
            "Emergency clinical guidance does not depend on email delivery."
        )
        html = _render_responsive_html(
            lang="en-IN",
            heading=staff_pack["heading"],
            headline=headline,
            reference=reference,
            clinic_name=clinic_name,
            secondary_label=chrome["queue_label"],
            secondary_value=queue_label or "Reception",
            cta_url=staff_url,
            cta_label=chrome["staff_cta_button"],
            prefs_url=None,
            is_staff=True,
        )
        return RenderedEmailTemplate(subject=subj, body_text=text, body_html=html)

    lang = language_code if language_code in _UI_CHROME else "en-IN"
    chrome = _UI_CHROME[lang]
    tmpl_key = "revisit_reminder" if notification_type.startswith("revisit_reminder_") else notification_type
    lang_map = _PATIENT_TEMPLATES.get(tmpl_key, _PATIENT_TEMPLATES["booking_confirmed"])
    pack = lang_map.get(lang, lang_map["en-IN"])

    prefs_url = f"{trusted_base}/?tab=preferences#email-preferences"
    subj = pack["subject"].format(reference=reference)
    headline = pack["headline"]
    cta = pack["cta"].format(portal_url=trusted_base)
    slot_val = slot_ist if slot_ist else None

    detail_parts = [f"{chrome['ref_label']}: {reference}", f"{chrome['clinic_label']}: {clinic_name}"]
    if slot_val:
        detail_parts.append(f"{chrome['slot_label']}: {slot_val}")

    text = (
        f"{pack['heading']}\n\n"
        f"{headline}\n\n"
        f"{' | '.join(detail_parts)}\n\n"
        f"{cta}\n\n"
        f"{chrome['privacy_notice']}\n"
        f"{chrome['prefs_text']} {prefs_url}"
    )
    html = _render_responsive_html(
        lang=lang,
        heading=pack["heading"],
        headline=headline,
        reference=reference,
        clinic_name=clinic_name,
        secondary_label=chrome["slot_label"],
        secondary_value=slot_val,
        cta_url=trusted_base,
        cta_label=chrome["cta_button"],
        prefs_url=prefs_url,
        is_staff=False,
    )
    return RenderedEmailTemplate(subject=subj, body_text=text, body_html=html)
