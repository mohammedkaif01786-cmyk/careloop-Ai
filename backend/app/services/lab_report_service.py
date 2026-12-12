"""Authorized synthetic laboratory report status service (Phase 4).

Provides:
- Verified patient & authorized family representative report status lookup (zero cross-patient leaks).
- Strict clinic-scoped, RBAC-enforced staff status transitions with immutable audit history.
- Deterministic multilingual (EN/HI/KN) conversation responses without fabricating timestamps or
  providing medical interpretation of lab results.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.schemas.lab_reports import (
    LabReportItem,
    LabReportStatus,
    LabReportStatusEventItem,
    PatientLabReportsResponse,
    StaffLabReportDetailResponse,
    StaffLabReportsResponse,
    StaffLabReportUpdateRequest,
)
from app.services.appointment_modification_service import _assert_authorized_patient_session
from app.services.availability_service import IST_TZ
from app.services.localization import normalize_language_code
from app.services.recovery_ledger import record_audit_event

SYNTHETIC_LAB_NOTICE: Dict[str, str] = {
    "en-IN": "Synthetic demo laboratory status records only. No real diagnostic measurements or medical interpretations are generated.",
    "hi-IN": "केवल डेमो लैब रिपोर्ट स्थिति रिकॉर्ड। कोई वास्तविक जांच मान या चिकित्सीय व्याख्या नहीं दी जाती है।",
    "kn-IN": "ಕೇವಲ ಡೆಮೋ ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ದಾಖಲೆಗಳು. ಯಾವುದೇ ನಿಜವಾದ ವೈದ್ಯಕೀಯ ಮೌಲ್ಯಗಳು ಅಥವಾ ವ್ಯಾಖ್ಯಾನಗಳನ್ನು ನೀಡಲಾಗುವುದಿಲ್ಲ.",
}

ALLOWED_LAB_STATUS_TRANSITIONS: Dict[str, FrozenSet[str]] = {
    "ordered": frozenset({"sample_collected", "cancelled"}),
    "sample_collected": frozenset({"processing", "delayed", "cancelled"}),
    "processing": frozenset({"ready", "delayed", "cancelled"}),
    "delayed": frozenset({"processing", "ready", "cancelled"}),
    "ready": frozenset(),
    "cancelled": frozenset(),
}

LAB_REPORT_INTENT_RE = re.compile(
    r"(?:"
    r"\b(?:blood\s+test\s+report|urine\s+test(?:\s+report)?|lab(?:oratory)?\s+report|test\s+report|report\s+status|"
    r"is\s+my\s+(?:\w+\s+)?report\s+ready|when\s+will\s+my\s+report\s+be\s+(?:ready|available)|"
    r"where\s+can\s+i\s+collect\s+my\s+report|collect\s+my\s+(?:lab\s+)?report|"
    r"(?:mother|father|spouse|child|daughter|son)'?s?\s+(?:lab\s+)?report)\b"
    r"|रिपोर्ट\s+तैयार|रिपोर्ट\s+(?:की\s+)?स्थिति|ब्लड\s+टेस्ट\s+रिपोर्ट|जांच\s+रिपोर्ट"
    r"|ವರದಿ\s+ಸಿದ್ಧ|ವರದಿ\s+ಸ್ಥಿತಿ|ರಕ್ತ\s+ಪರೀಕ್ಷಾ\s+ವರದಿ"
    r")",
    re.IGNORECASE,
)

LAB_INTERPRETATION_RE = re.compile(
    r"(?:"
    r"\b(?:interpret|explain)\s+(?:my\s+|the\s+)?(?:(?:lab(?:oratory)?|test|blood|urine|diagnostic)\s+)*(?:report|results?|values?|numbers?)\b|"
    r"\bis\s+my\s+(?:hba1c|cholesterol|hemoglobin|sugar|creatinine|tsh|platelet|wbc|rbc|report|result)\s+(?:normal|high|low|dangerous|ok)\b|"
    r"\bwhat\s+does\s+(?:my\s+)?(?:high|low|abnormal|positive|negative)\s+(?:hba1c|cholesterol|sugar|report|result|test)\s+mean\b"
    r"|रिपोर्ट\s+का\s+मतलब|रिजल्ट\s+समझाएं|ವರದಿಯ\s+ಅರ್ಥ|ಫಲಿತಾಂಶ\s+ವಿವರಿಸಿ"
    r")",
    re.IGNORECASE,
)

_STATUS_LABELS: Dict[str, Dict[str, str]] = {
    "en-IN": {
        "ordered": "Ordered",
        "sample_collected": "Sample Collected",
        "processing": "Processing",
        "ready": "Ready for Collection",
        "delayed": "Delayed",
        "cancelled": "Cancelled",
    },
    "hi-IN": {
        "ordered": "ऑर्डर किया गया",
        "sample_collected": "सैंपल एकत्रित",
        "processing": "प्रक्रियाधीन",
        "ready": "संग्रह के लिए तैयार",
        "delayed": "विलंबित",
        "cancelled": "रद्द",
    },
    "kn-IN": {
        "ordered": "ಆರ್ಡರ್ ಮಾಡಲಾಗಿದೆ",
        "sample_collected": "ಸ್ಯಾಂಪಲ್ ಸಂಗ್ರಹಿಸಲಾಗಿದೆ",
        "processing": "ಪ್ರಕ್ರಿಯೆಯಲ್ಲಿದೆ",
        "ready": "ಸಂಗ್ರಹಕ್ಕೆ ಸಿದ್ಧವಾಗಿದೆ",
        "delayed": "ವಿಳಂಬವಾಗಿದೆ",
        "cancelled": "ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ",
    },
}


def _fmt_ist(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


def _row_to_report_item(row: Dict[str, Any]) -> LabReportItem:
    return LabReportItem(
        report_id=row["id"],
        report_reference=row["report_reference"],
        patient_id=row["patient_id"],
        patient_name=row.get("patient_name"),
        patient_mrn=row.get("patient_mrn"),
        clinic_id=row["clinic_id"],
        clinic_name=row["clinic_name"],
        test_name=row["test_name"],
        collected_at_utc=row.get("collected_at"),
        collected_at_ist=_fmt_ist(row.get("collected_at")),
        status=row["status"],
        expected_available_at_utc=row.get("expected_available_at"),
        expected_available_at_ist=_fmt_ist(row.get("expected_available_at")),
        ready_at_utc=row.get("ready_at"),
        ready_at_ist=_fmt_ist(row.get("ready_at")),
        delay_reason=row.get("delay_reason"),
        collection_instructions=row["collection_instructions"],
        updated_by_staff_id=row.get("updated_by_staff_id"),
        version=int(row.get("version") or 1),
        is_synthetic=bool(row.get("is_synthetic", True)),
        updated_at_utc=row["updated_at"],
        updated_at_ist=_fmt_ist(row["updated_at"]) or "",
    )


def is_lab_report_intent(text: str) -> bool:
    return bool(LAB_REPORT_INTENT_RE.search(text or ""))


def is_lab_interpretation_request(text: str) -> bool:
    return bool(LAB_INTERPRETATION_RE.search(text or ""))


def list_authorized_patient_reports(
    session: Dict[str, Any],
    *,
    preferred_language: str = "en-IN",
) -> PatientLabReportsResponse:
    """Retrieve laboratory report statuses belonging strictly to the active verified patient context."""
    lang = normalize_language_code(preferred_language)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh, patient_id, _ctx_id = _assert_authorized_patient_session(cur, session, lock_session=False)
            cur.execute(
                """
                SELECT r.id, r.report_reference, r.patient_id, r.clinic_id, c.name AS clinic_name,
                       r.test_name, r.collected_at, r.status, r.expected_available_at, r.ready_at,
                       r.delay_reason, r.collection_instructions, r.updated_by_staff_id,
                       r.version, r.is_synthetic, r.updated_at
                FROM lab_reports r
                JOIN clinics c ON c.id = r.clinic_id
                WHERE r.patient_id = %s
                ORDER BY r.updated_at DESC
                LIMIT 50
                """,
                (str(patient_id),),
            )
            rows = cur.fetchall()

    items = [_row_to_report_item(dict(r)) for r in rows]
    return PatientLabReportsResponse(
        patient_id=patient_id,
        total=len(items),
        synthetic_demo_notice=SYNTHETIC_LAB_NOTICE.get(lang, SYNTHETIC_LAB_NOTICE["en-IN"]),
        reports=items,
    )


def get_authorized_patient_report(
    session: Dict[str, Any],
    report_id: UUID,
) -> LabReportItem:
    """Retrieve a single report ONLY if owned by the active verified patient (never reveals existence for others)."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _fresh, patient_id, _ctx_id = _assert_authorized_patient_session(cur, session, lock_session=False)
            cur.execute(
                """
                SELECT r.id, r.report_reference, r.patient_id, r.clinic_id, c.name AS clinic_name,
                       r.test_name, r.collected_at, r.status, r.expected_available_at, r.ready_at,
                       r.delay_reason, r.collection_instructions, r.updated_by_staff_id,
                       r.version, r.is_synthetic, r.updated_at
                FROM lab_reports r
                JOIN clinics c ON c.id = r.clinic_id
                WHERE r.id = %s AND r.patient_id = %s
                """,
                (str(report_id), str(patient_id)),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "report_not_found", "message": "Laboratory report not found for active patient."},
        )
    return _row_to_report_item(dict(row))


def list_staff_lab_reports(
    actor: StaffPrincipal,
    *,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> StaffLabReportsResponse:
    """List synthetic laboratory reports scoped strictly to the staff member's authorized clinic(s)."""
    clauses = ["r.is_synthetic = true"]
    params: List[Any] = []
    if actor.scope_mode == "single_clinic" and actor.clinic_id is not None:
        clauses.append("r.clinic_id = %s")
        params.append(str(actor.clinic_id))
    if status_filter:
        clauses.append("r.status = %s")
        params.append(status_filter.strip().lower())

    where_sql = " AND ".join(clauses)
    params.append(max(1, min(limit, 100)))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT r.id, r.report_reference, r.patient_id, p.full_name AS patient_name, p.mrn AS patient_mrn,
                       r.clinic_id, c.name AS clinic_name,
                       r.test_name, r.collected_at, r.status, r.expected_available_at, r.ready_at,
                       r.delay_reason, r.collection_instructions, r.updated_by_staff_id,
                       r.version, r.is_synthetic, r.updated_at
                FROM lab_reports r
                JOIN patients p ON p.id = r.patient_id
                JOIN clinics c ON c.id = r.clinic_id
                WHERE {where_sql}
                ORDER BY r.updated_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()

    items = [_row_to_report_item(dict(r)) for r in rows]
    return StaffLabReportsResponse(total=len(items), items=items)


def get_staff_lab_report_detail(
    actor: StaffPrincipal,
    report_id: UUID,
) -> StaffLabReportDetailResponse:
    """Return a single lab report + its immutable status transition history within clinic scope."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT r.id, r.report_reference, r.patient_id, p.full_name AS patient_name, p.mrn AS patient_mrn,
                       r.clinic_id, c.name AS clinic_name,
                       r.test_name, r.collected_at, r.status, r.expected_available_at, r.ready_at,
                       r.delay_reason, r.collection_instructions, r.updated_by_staff_id,
                       r.version, r.is_synthetic, r.updated_at
                FROM lab_reports r
                JOIN patients p ON p.id = r.patient_id
                JOIN clinics c ON c.id = r.clinic_id
                WHERE r.id = %s
                """,
                (str(report_id),),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "report_not_found", "message": "Laboratory report not found."},
                )
            enforce_clinic_scope(actor, row["clinic_id"])

            cur.execute(
                """
                SELECT id, report_id, previous_status, new_status, expected_available_at,
                       reason, actor_type, actor_id, created_at
                FROM lab_report_status_events
                WHERE report_id = %s
                ORDER BY created_at ASC
                """,
                (str(report_id),),
            )
            ev_rows = cur.fetchall()

    history = [
        LabReportStatusEventItem(
            event_id=e["id"],
            report_id=e["report_id"],
            previous_status=e.get("previous_status"),
            new_status=e["new_status"],
            expected_available_at_ist=_fmt_ist(e.get("expected_available_at")),
            reason=e.get("reason"),
            actor_type=e["actor_type"],
            actor_id=e["actor_id"],
            created_at_utc=e["created_at"],
            created_at_ist=_fmt_ist(e["created_at"]) or "",
        )
        for e in ev_rows
    ]
    return StaffLabReportDetailResponse(report=_row_to_report_item(dict(row)), history=history)


def update_staff_lab_report_status(
    actor: StaffPrincipal,
    report_id: UUID,
    req: StaffLabReportUpdateRequest,
) -> StaffLabReportDetailResponse:
    """Atomically transition a lab report status with RBAC, clinic isolation & immutable audit trail."""
    if "update_lab_report_status" not in actor.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "insufficient_staff_permission",
                "message": "Your staff role is not permitted to update laboratory report statuses.",
            },
        )

    clean_reason = (req.reason or "").strip() or None
    if req.new_status == "delayed" and not clean_reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "delay_reason_required", "message": "A reason is required when marking a report delayed."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, clinic_id, status, expected_available_at, version
                FROM lab_reports
                WHERE id = %s
                FOR UPDATE
                """,
                (str(report_id),),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "report_not_found", "message": "Laboratory report not found."},
                )
            enforce_clinic_scope(actor, row["clinic_id"])

            if req.expected_version is not None and int(row["version"]) != req.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "stale_report_version", "message": "Report was updated by another staff member. Refresh and retry."},
                )

            prev_status = str(row["status"])
            allowed_next = ALLOWED_LAB_STATUS_TRANSITIONS.get(prev_status, frozenset())
            if req.new_status not in allowed_next:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "invalid_status_transition",
                        "message": f"Cannot transition laboratory report from '{prev_status}' to '{req.new_status}'.",
                    },
                )

            next_expected = req.expected_available_at if req.expected_available_at is not None else row.get("expected_available_at")
            next_ready_at = datetime.now(timezone.utc) if req.new_status == "ready" else None
            next_delay_reason = clean_reason if req.new_status == "delayed" else None

            cur.execute(
                """
                UPDATE lab_reports
                SET status = %s,
                    expected_available_at = %s,
                    ready_at = coalesce(%s, ready_at),
                    delay_reason = %s,
                    updated_by_staff_id = %s,
                    version = version + 1,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    req.new_status,
                    next_expected,
                    next_ready_at,
                    next_delay_reason,
                    str(actor.user_id),
                    str(report_id),
                ),
            )
            cur.execute(
                """
                INSERT INTO lab_report_status_events (
                    report_id, previous_status, new_status, expected_available_at, reason, actor_type, actor_id
                )
                VALUES (%s, %s, %s, %s, %s, 'staff', %s)
                """,
                (
                    str(report_id),
                    prev_status,
                    req.new_status,
                    next_expected,
                    clean_reason,
                    str(actor.user_id),
                ),
            )
            record_audit_event(
                conn,
                actor_type="staff",
                actor_id=str(actor.user_id),
                entity_type="lab_report",
                entity_id=str(report_id),
                action="lab_report_status_updated",
                metadata={
                    "previous_status": prev_status,
                    "new_status": req.new_status,
                    "reason": clean_reason,
                },
            )
        conn.commit()

    # Phase 9.5: Best-effort privacy-minimized lab report ready email (no measurements or diagnoses)
    if req.new_status == "ready" and prev_status != "ready":
        try:
            from app.core import database as _db_mod
            if _db_mod._pool is not None:
                from app.services.email_notification_service import enqueue_patient_email_job
                _detail = get_staff_lab_report_detail(actor, report_id)
                enqueue_patient_email_job(
                    idempotency_key=f"email:lab_report_ready:{report_id}",
                    clinic_id=_detail.report.clinic_id,
                    clinic_name=_detail.report.clinic_name,
                    patient_id=_detail.report.patient_id,
                    notification_type="lab_report_ready",
                    reference=_detail.report.report_reference,
                    language_code="en-IN",
                )
                return _detail
        except Exception:
            pass

    return get_staff_lab_report_detail(actor, report_id)


def build_grounded_lab_report_reply(
    query: str,
    reports: List[LabReportItem],
    *,
    preferred_language: str = "en-IN",
) -> Tuple[str, str]:
    """Build a deterministic multilingual reply from authorized lab reports without inventing timestamps."""
    lang = normalize_language_code(preferred_language)
    labels = _STATUS_LABELS.get(lang, _STATUS_LABELS["en-IN"])

    if is_lab_interpretation_request(query):
        refusal = {
            "en-IN": (
                "CareLoop AI can only share administrative report readiness status and cannot interpret "
                "laboratory measurements or diagnose conditions. Please consult your ordering doctor or "
                "our clinical staff for result interpretation."
            ),
            "hi-IN": (
                "CareLoop AI केवल लैब रिपोर्ट की प्रशासनिक स्थिति बता सकता है और रिपोर्ट के मानों की व्याख्या या निदान "
                "नहीं कर सकता। कृपया परिणाम समझने के लिए अपने डॉक्टर या क्लिनिकल स्टाफ से संपर्क करें।"
            ),
            "kn-IN": (
                "CareLoop AI ಕೇವಲ ಲ್ಯಾಬ್ ವರದಿಯ ಆಡಳಿತಾತ್ಮಕ ಸ್ಥಿತಿಯನ್ನು ಮಾತ್ರ ತಿಳಿಸಬಹುದು; ವೈದ್ಯಕೀಯ ಮೌಲ್ಯಗಳನ್ನು "
                "ವ್ಯಾಖ್ಯಾನಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಫಲಿತಾಂಶದ ವಿವರಣೆಗಾಗಿ ನಿಮ್ಮ ವೈದ್ಯರನ್ನು ಸಂಪರ್ಕಿಸಿ."
            ),
        }
        return refusal.get(lang, refusal["en-IN"]), "escalate_clinical_interpretation"

    if not reports:
        none_msg = {
            "en-IN": "I could not find any synthetic laboratory report status records for your active verified patient account.",
            "hi-IN": "आपके सक्रिय सत्यापित मरीज खाते के लिए कोई डेमो लैब रिपोर्ट स्थिति रिकॉर्ड नहीं मिला।",
            "kn-IN": "ನಿಮ್ಮ ಸಕ್ರಿಯ ಪರಿಶೀಲಿತ ರೋಗಿ ಖಾತೆಗಾಗಿ ಯಾವುದೇ ಡೆಮೋ ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ ದಾಖಲೆ ಕಂಡುಬಂದಿಲ್ಲ.",
        }
        return none_msg.get(lang, none_msg["en-IN"]), "follow_verified_workflow"

    low = (query or "").lower()
    filtered = reports
    for kw in ("blood", "cbc", "hba1c", "urine", "lipid"):
        if kw in low:
            matches = [r for r in reports if kw in r.test_name.lower()]
            if matches:
                filtered = matches
                break

    lines: List[str] = []
    for r in filtered[:4]:
        st = labels.get(r.status, r.status)
        if r.status == "ready" and r.ready_at_ist:
            time_note = (
                f"Ready since {r.ready_at_ist}. {r.collection_instructions}"
                if lang == "en-IN"
                else (
                    f"{r.ready_at_ist} से तैयार। {r.collection_instructions}"
                    if lang == "hi-IN"
                    else f"{r.ready_at_ist} ರಿಂದ ಸಿದ್ಧವಾಗಿದೆ. {r.collection_instructions}"
                )
            )
        elif r.expected_available_at_ist:
            time_note = (
                f"Expected availability: {r.expected_available_at_ist}."
                if lang == "en-IN"
                else (
                    f"अनुमानित उपलब्धता: {r.expected_available_at_ist}।"
                    if lang == "hi-IN"
                    else f"ನಿರೀಕ್ಷಿತ ಲಭ್ಯತೆ: {r.expected_available_at_ist}."
                )
            )
        else:
            time_note = (
                "Expected availability time is currently unavailable."
                if lang == "en-IN"
                else (
                    "अनुमानित उपलब्धता समय अभी उपलब्ध नहीं है।"
                    if lang == "hi-IN"
                    else "ನಿರೀಕ್ಷಿತ ಲಭ್ಯತೆ ಸಮಯ ಪ್ರಸ್ತುತ ಲಭ್ಯವಿಲ್ಲ."
                )
            )
        delay_part = f" ({r.delay_reason})" if r.status == "delayed" and r.delay_reason else ""
        lines.append(f"• {r.test_name} [{r.report_reference}] at {r.clinic_name}: {st}{delay_part}. {time_note}")

    header = {
        "en-IN": "Synthetic Demo Report Status (Administrative Only):",
        "hi-IN": "डेमो लैब रिपोर्ट स्थिति (केवल प्रशासनिक जानकारी):",
        "kn-IN": "ಡೆಮೋ ಲ್ಯಾಬ್ ವರದಿ ಸ್ಥಿತಿ (ಆಡಳಿತಾತ್ಮಕ ಮಾಹಿತಿ ಮಾತ್ರ):",
    }.get(lang, "Synthetic Demo Report Status:")

    return f"{header}\n" + "\n".join(lines), "view_lab_reports"


def seed_synthetic_lab_reports_in_conn(conn: Any) -> int:
    """Seed deterministic synthetic demo lab reports across both demo clinics (zero real PII/values)."""
    ns = uuid.UUID("7f3b9c8a-2a91-4b5a-9c74-9a4e11d8c201")
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT id, name FROM clinics ORDER BY name ASC")
        clinics = cur.fetchall()
        cur.execute("SELECT id, mrn FROM patients ORDER BY mrn ASC LIMIT 4")
        patients = cur.fetchall()
        if len(clinics) < 2 or len(patients) < 2:
            return 0

        c_central = clinics[0]["id"]
        c_north = clinics[1]["id"]
        p0, p1 = patients[0]["id"], patients[1]["id"]

        fixtures = [
            (
                str(uuid.uuid5(ns, "lab_report:SYN-LAB-2026-0001")),
                "SYN-LAB-2026-0001",
                p0,
                c_central,
                "Complete Blood Count (CBC)",
                now - timedelta(hours=18),
                "ready",
                now - timedelta(hours=4),
                now - timedelta(hours=3),
                None,
            ),
            (
                str(uuid.uuid5(ns, "lab_report:SYN-LAB-2026-0002")),
                "SYN-LAB-2026-0002",
                p0,
                c_central,
                "Routine Urine Analysis",
                now - timedelta(hours=4),
                "processing",
                now + timedelta(hours=5),
                None,
                None,
            ),
            (
                str(uuid.uuid5(ns, "lab_report:SYN-LAB-2026-0003")),
                "SYN-LAB-2026-0003",
                p0,
                c_north,
                "Lipid Profile Panel",
                now - timedelta(hours=10),
                "delayed",
                None,  # Intentionally NULL to verify unknown availability timestamp handling
                None,
                "Additional analyzer calibration check in progress",
            ),
            (
                str(uuid.uuid5(ns, "lab_report:SYN-LAB-2026-0004")),
                "SYN-LAB-2026-0004",
                p1,
                c_north,
                "HbA1c Blood Test",
                now - timedelta(hours=6),
                "cancelled",
                None,
                None,
                None,
            ),
        ]
        inserted = 0
        for row in fixtures:
            cur.execute(
                """
                INSERT INTO lab_reports (
                    id, report_reference, patient_id, clinic_id, test_name,
                    collected_at, status, expected_available_at, ready_at, delay_reason, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true)
                ON CONFLICT (report_reference) DO NOTHING
                RETURNING id
                """,
                row,
            )
            if cur.fetchone() is not None:
                inserted += 1
                cur.execute(
                    """
                    INSERT INTO lab_report_status_events (
                        report_id, previous_status, new_status, expected_available_at, reason, actor_type, actor_id
                    )
                    VALUES (%s, NULL, %s, %s, %s, 'system', 'synthetic_seed')
                    """,
                    (row[0], row[6], row[7], row[9] or "Initial synthetic demo fixture"),
                )
    conn.commit()
    return inserted
