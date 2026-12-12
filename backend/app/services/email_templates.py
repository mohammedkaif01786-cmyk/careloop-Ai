"""Revised Phase 9: Privacy-Minimized Multilingual Email Templates (English, Hindi, Kannada).

Strict Healthcare Data Minimization Rules:
  - Never include diagnoses, symptoms, laboratory measurement values, passwords, or access codes.
  - Direct patients to the authenticated CareLoop portal link for private details.
  - Staff alerts include only ticket/callback reference, queue, priority, and staff console link.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Dict, Optional


@dataclass
class RenderedEmailTemplate:
    subject: str
    body_text: str
    body_html: str


_PATIENT_TEMPLATES: Dict[str, Dict[str, Dict[str, str]]] = {
    "booking_confirmed": {
        "en-IN": {
            "subject": "CareLoop AI: Appointment Confirmed ({reference})",
            "headline": "Your appointment has been verified and confirmed.",
            "detail": "Reference: {reference} | Clinic: {clinic_name} | Slot (IST): {slot_ist}",
            "cta": "View or manage your appointment in the authenticated CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: अपॉइंटमेंट की पुष्टि हो गई ({reference})",
            "headline": "आपका अपॉइंटमेंट सत्यापित और कन्फर्म हो गया है।",
            "detail": "संदर्भ: {reference} | क्लीनिक: {clinic_name} | समय (IST): {slot_ist}",
            "cta": "विवरण देखने के लिए CareLoop पोर्टल पर जाएं: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢೀಕರಿಸಲಾಗಿದೆ ({reference})",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಪರಿಶೀಲಿಸಿ ದೃಢೀಕರಿಸಲಾಗಿದೆ.",
            "detail": "ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name} | ಸಮಯ (IST): {slot_ist}",
            "cta": "ವಿವರಗಳಿಗಾಗಿ CareLoop ಪೋರ್ಟಲ್‌ಗೆ ಭೇಟಿ ನೀಡಿ: {portal_url}",
        },
    },
    "booking_rescheduled": {
        "en-IN": {
            "subject": "CareLoop AI: Appointment Rescheduled ({reference})",
            "headline": "Your appointment has been verified and rescheduled.",
            "detail": "Reference: {reference} | Clinic: {clinic_name} | Updated Slot (IST): {slot_ist}",
            "cta": "Review your updated schedule in the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: अपॉइंटमेंट का समय बदला गया ({reference})",
            "headline": "आपका अपॉइंटमेंट नए समय पर पुनर्निर्धारित हो गया है।",
            "detail": "संदर्भ: {reference} | क्लीनिक: {clinic_name} | नया समय (IST): {slot_ist}",
            "cta": "नया विवरण CareLoop पोर्टल पर देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಮರುನಿಗದಿಪಡಿಸಲಾಗಿದೆ ({reference})",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಹೊಸ ಸಮಯಕ್ಕೆ ಮರುನಿಗದಿಪಡಿಸಲಾಗಿದೆ.",
            "detail": "ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name} | ಹೊಸ ಸಮಯ (IST): {slot_ist}",
            "cta": "ನವೀಕರಿಸಿದ ವಿವರಗಳಿಗೆ CareLoop ಪೋರ್ಟಲ್ ನೋಡಿ: {portal_url}",
        },
    },
    "booking_cancelled": {
        "en-IN": {
            "subject": "CareLoop AI: Appointment Cancelled ({reference})",
            "headline": "Your appointment cancellation has been verified.",
            "detail": "Reference: {reference} | Clinic: {clinic_name}",
            "cta": "To book a new appointment, visit the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: अपॉइंटमेंट रद्द किया गया ({reference})",
            "headline": "आपका अपॉइंटमेंट सफलतापूर्वक रद्द कर दिया गया है।",
            "detail": "संदर्भ: {reference} | क्लीनिक: {clinic_name}",
            "cta": "नया अपॉइंटमेंट बुक करने के लिए CareLoop पोर्टल पर जाएं: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ ({reference})",
            "headline": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದತಿಯನ್ನು ದೃಢೀಕರಿಸಲಾಗಿದೆ.",
            "detail": "ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name}",
            "cta": "ಹೊಸ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಾಗಿ CareLoop ಪೋರ್ಟಲ್‌ಗೆ ಭೇಟಿ ನೀಡಿ: {portal_url}",
        },
    },
    "appointment_reminder": {
        "en-IN": {
            "subject": "CareLoop AI: Upcoming Appointment Reminder ({reference})",
            "headline": "Reminder for your upcoming scheduled appointment.",
            "detail": "Reference: {reference} | Clinic: {clinic_name} | Slot (IST): {slot_ist}",
            "cta": "Manage or reschedule via CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: आगामी अपॉइंटमेंट रिमाइंडर ({reference})",
            "headline": "आपके आगामी अपॉइंटमेंट के लिए रिमाइंडर।",
            "detail": "संदर्भ: {reference} | क्लीनिक: {clinic_name} | समय (IST): {slot_ist}",
            "cta": "CareLoop पोर्टल पर विवरण देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಜ್ಞಾಪನೆ ({reference})",
            "headline": "ನಿಮ್ಮ ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಕುರಿತು ಜ್ಞಾಪನೆ.",
            "detail": "ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name} | ಸಮಯ (IST): {slot_ist}",
            "cta": "CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ವಿವರಗಳನ್ನು ನೋಡಿ: {portal_url}",
        },
    },
    "revisit_reminder": {
        "en-IN": {
            "subject": "CareLoop AI: Clinician-Recommended Follow-Up Reminder ({reference})",
            "headline": "Reminder for your clinician-recommended follow-up visit.",
            "detail": "Reference: {reference} | Clinic: {clinic_name} | Target Date: {slot_ist}",
            "cta": "Sign in to the CareLoop Portal to choose a slot (never auto-booked): {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: डॉक्टर द्वारा सुझाए गए फॉलो-अप का रिमाइंडर ({reference})",
            "headline": "आपके डॉक्टर द्वारा सुझाई गई फॉलो-अप विज़िट का रिमाइंडर।",
            "detail": "संदर्भ: {reference} | क्लीनिक: {clinic_name} | अनुशंसित तिथि: {slot_ist}",
            "cta": "स्लॉट चुनने के लिए CareLoop पोर्टल पर जाएं: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ವೈದ್ಯರು ಸೂಚಿಸಿದ ಫಾಲೋ-ಅಪ್ ಜ್ಞಾಪನೆ ({reference})",
            "headline": "ನಿಮ್ಮ ವೈದ್ಯರು ಸೂಚಿಸಿದ ಫಾಲೋ-ಅಪ್ ಭೇಟಿಯ ಜ್ಞಾಪನೆ.",
            "detail": "ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name} | ಸೂಚಿಸಿದ ದಿನಾಂಕ: {slot_ist}",
            "cta": "ಸಮಯವನ್ನು ಆಯ್ಕೆ ಮಾಡಲು CareLoop ಪೋರ್ಟಲ್‌ಗೆ ಭೇಟಿ ನೀಡಿ: {portal_url}",
        },
    },
    "lab_report_ready": {
        "en-IN": {
            "subject": "CareLoop AI: Laboratory Report Status Update ({reference})",
            "headline": "Your laboratory report status has been updated.",
            "detail": "Report Reference: {reference} | Clinic: {clinic_name}",
            "cta": "For privacy, view status or collection instructions in the authenticated CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: लैब रिपोर्ट स्थिति अपडेट ({reference})",
            "headline": "आपकी लैब रिपोर्ट की स्थिति अपडेट हो गई है।",
            "detail": "रिपोर्ट संदर्भ: {reference} | क्लीनिक: {clinic_name}",
            "cta": "गोपनीयता के लिए CareLoop पोर्टल में स्थिति देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ನವೀಕರಣ ({reference})",
            "headline": "ನಿಮ್ಮ ಲ್ಯಾಬ್ ವರದಿಯ ಸ್ಥಿತಿಯನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ.",
            "detail": "ವರದಿ ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name}",
            "cta": "ಗೌಪ್ಯತೆಗಾಗಿ CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಸ್ಥಿತಿ ನೋಡಿ: {portal_url}",
        },
    },
    "callback_update": {
        "en-IN": {
            "subject": "CareLoop AI: Callback Request Update ({reference})",
            "headline": "Your hospital callback request status has been updated.",
            "detail": "Callback Reference: {reference} | Clinic: {clinic_name} | Window: {slot_ist}",
            "cta": "Check status in the CareLoop Portal: {portal_url}",
        },
        "hi-IN": {
            "subject": "CareLoop AI: कॉलबैक अनुरोध अपडेट ({reference})",
            "headline": "आपके कॉलबैक अनुरोध की स्थिति अपडेट हो गई है।",
            "detail": "कॉलबैक संदर्भ: {reference} | क्लीनिक: {clinic_name} | समय: {slot_ist}",
            "cta": "CareLoop पोर्टल पर स्थिति देखें: {portal_url}",
        },
        "kn-IN": {
            "subject": "CareLoop AI: ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿ ನವೀಕರಣ ({reference})",
            "headline": "ನಿಮ್ಮ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯ ಸ್ಥಿತಿಯನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ.",
            "detail": "ಕಾಲ್‌ಬ್ಯಾಕ್ ಉಲ್ಲೇಖ: {reference} | ಕ್ಲಿನಿಕ್: {clinic_name} | ಸಮಯ: {slot_ist}",
            "cta": "CareLoop ಪೋರ್ಟಲ್‌ನಲ್ಲಿ ಸ್ಥಿತಿ ನೋಡಿ: {portal_url}",
        },
    },
}

_STAFF_TEMPLATES: Dict[str, str] = {
    "staff_urgent_handoff": "CareLoop Staff Alert: Urgent Handoff Requires Acknowledgement ({reference})",
    "staff_callback_assigned": "CareLoop Staff Alert: Callback Request Assigned ({reference})",
    "staff_sla_overdue": "CareLoop Staff Alert: Overdue Urgent Handoff SLA Breach ({reference})",
    "staff_supervisor_escalation": "CareLoop Supervisor Alert: Unresolved Request Escalation ({reference})",
}


def render_transactional_email(
    *,
    notification_type: str,
    language_code: str,
    reference: str,
    clinic_name: str,
    portal_url: str,
    slot_ist: Optional[str] = None,
    queue_label: Optional[str] = None,
) -> RenderedEmailTemplate:
    """Render privacy-minimized plain-text & HTML email in EN/HI/KN (zero clinical values or tokens)."""
    if notification_type in _STAFF_TEMPLATES:
        subj = _STAFF_TEMPLATES[notification_type].format(reference=reference)
        staff_url = f"{portal_url.rstrip('/')}/staff"
        text = (
            f"{subj}\n\n"
            f"Clinic: {clinic_name}\n"
            f"Reference: {reference}\n"
            f"Queue: {queue_label or 'Reception'}\n"
            f"Note: Patient details are minimized in email alerts. Sign in to the Staff Operations Console:\n"
            f"{staff_url}\n\n"
            "Emergency clinical guidance does not depend on email delivery."
        )
        html = (
            f"<h3>{escape(subj)}</h3>"
            f"<p><strong>Clinic:</strong> {escape(clinic_name)}<br/>"
            f"<strong>Reference:</strong> <code>{escape(reference)}</code><br/>"
            f"<strong>Queue:</strong> {escape(queue_label or 'Reception')}</p>"
            f"<p>Patient details are minimized in email alerts. "
            f"<a href=\"{escape(staff_url)}\">Open CareLoop Staff Console</a></p>"
            "<p><small>Synthetic demo notification. Urgent clinical safety guidance does not depend on email.</small></p>"
        )
        return RenderedEmailTemplate(subject=subj, body_text=text, body_html=html)

    tmpl_key = "revisit_reminder" if notification_type.startswith("revisit_reminder_") else notification_type
    lang_map = _PATIENT_TEMPLATES.get(tmpl_key, _PATIENT_TEMPLATES["booking_confirmed"])
    pack = lang_map.get(language_code, lang_map["en-IN"])

    fmt_args = {
        "reference": reference,
        "clinic_name": clinic_name,
        "slot_ist": slot_ist or "See CareLoop Portal",
        "portal_url": portal_url.rstrip("/"),
    }
    subj = pack["subject"].format(**fmt_args)
    headline = pack["headline"].format(**fmt_args)
    detail = pack["detail"].format(**fmt_args)
    cta = pack["cta"].format(**fmt_args)

    text = (
        f"{headline}\n\n"
        f"{detail}\n\n"
        f"{cta}\n\n"
        "For your privacy, clinical details and credentials are never sent by email. "
        "You may withdraw email notification consent at any time in the CareLoop Portal."
    )
    html = (
        f"<h3>{escape(headline)}</h3>"
        f"<p>{escape(detail)}</p>"
        f"<p><a href=\"{escape(fmt_args['portal_url'])}\">{escape(cta)}</a></p>"
        "<p><small>For your privacy, diagnoses, lab values, and access codes are never included in emails. "
        "You may opt out at any time in CareLoop Portal.</small></p>"
    )
    return RenderedEmailTemplate(subject=subj, body_text=text, body_html=html)
