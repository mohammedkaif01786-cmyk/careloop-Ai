"""Phase 5: Department-specific administrative routing, after-hours assistance & verified callbacks.

Key guarantees:
- Deterministic department routing without diagnosing symptoms or inventing medical specialties.
- Asia/Kolkata operating-hours evaluation with injectable clock for tests; urgent symptoms never
  told to wait until opening hours.
- Durable operation ID, explicit callback consent, explicit confirmation token, Idempotency-Key
  duplicate protection, independent post-commit read-back, and lost-response recovery.
- Staff clinic isolation, optimistic version ownership protection, valid lifecycle transitions,
  mandatory outcome notes on completion, and immutable callback_request_events timeline.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import (
    canonical_request_hash,
    generate_confirmation_token,
    hash_token,
    verify_token_hash,
)
from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.schemas.callbacks import (
    AfterHoursStatusResponse,
    CallbackCancelRequest,
    CallbackClinicItem,
    CallbackClinicsResponse,
    CallbackConfirmRequest,
    CallbackEventItem,
    CallbackOperationResponse,
    CallbackProposalSummary,
    CallbackProposeRequest,
    CallbackProposeResponse,
    CallbackRequestItem,
    DepartmentQueueKey,
    PatientCallbacksResponse,
    StaffCallbackDetailResponse,
    StaffCallbacksResponse,
    StaffCallbackUpdateRequest,
)
from app.schemas.safety import DestinationQueue
from app.services.availability_service import IST_TZ, format_ist_range
from app.services.clinical_safety import is_session_clinically_locked
from app.services.localization import normalize_language_code
from app.services.patient_service import normalize_synthetic_phone
from app.services.recovery_ledger import append_ledger_event, record_audit_event
from app.services.verified_actions import CONFIRMATION_TTL_MINUTES, ActionStatus

CALLBACK_SUBMISSION_DISCLAIMER = (
    "Submitting a callback request records your synthetic demo request for staff review only. "
    "It does not initiate a live telephone call or guarantee immediate staff contact."
)

ALLOWED_CALLBACK_TRANSITIONS: Dict[str, FrozenSet[str]] = {
    "requested": frozenset({"assigned", "acknowledged", "cancelled"}),
    "assigned": frozenset({"acknowledged", "in_progress", "cancelled"}),
    "acknowledged": frozenset({"in_progress", "completed", "unable_to_reach", "cancelled"}),
    "in_progress": frozenset({"completed", "unable_to_reach", "cancelled"}),
    "unable_to_reach": frozenset({"in_progress", "completed", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}

# Offline unit-test fallback ONLY (used strictly when DATABASE_URL is unset/empty).
# UUIDs match backend/scripts/seed_synthetic.py stable_uuid("clinic", "central" | "northside").
CLINIC_OPERATING_HOURS_IST: Dict[str, Dict[str, Any]] = {
    "ff562e53-cbfe-52b8-abc3-e0df289e6855": {
        "clinic_name": "CareLoop Central Primary & Specialty Clinic",
        "timezone": "Asia/Kolkata",
        "hours": {
            0: (time(8, 0), time(18, 0)),
            1: (time(8, 0), time(18, 0)),
            2: (time(8, 0), time(18, 0)),
            3: (time(8, 0), time(18, 0)),
            4: (time(8, 0), time(18, 0)),
            5: (time(9, 0), time(13, 0)),
            6: None,  # Closed Sunday
        },
    },
    "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e": {
        "clinic_name": "CareLoop Northside Urgent & Family Care",
        "timezone": "Asia/Kolkata",
        "hours": {
            0: (time(8, 0), time(20, 0)),
            1: (time(8, 0), time(20, 0)),
            2: (time(8, 0), time(20, 0)),
            3: (time(8, 0), time(20, 0)),
            4: (time(8, 0), time(20, 0)),
            5: (time(9, 0), time(17, 0)),
            6: (time(9, 0), time(17, 0)),
        },
    },
}

_WEEKDAY_KEY_TO_IDX: Dict[str, int] = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def _parse_hhmm(raw: Any) -> time:
    if not isinstance(raw, str) or ":" not in raw:
        raise ValueError("Invalid HH:MM operating hour entry")
    parts = raw.strip().split(":")
    if len(parts) != 2:
        raise ValueError("Invalid HH:MM operating hour entry")
    return time(int(parts[0]), int(parts[1]))


def _parse_clinic_hours_json(hours_json: Any) -> Dict[int, Optional[Tuple[time, time]]]:
    """Parse authoritative clinics.hours_json into weekday index -> (open_time, close_time) | None."""
    if isinstance(hours_json, str):
        try:
            hours_json = json.loads(hours_json)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "clinic_hours_unavailable", "message": "Clinic operating hours are invalid."},
            ) from exc
    if not isinstance(hours_json, dict) or not hours_json:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "clinic_hours_unavailable", "message": "Clinic operating hours are unavailable."},
        )
    parsed: Dict[int, Optional[Tuple[time, time]]] = {}
    open_day_count = 0
    for day_key, idx in _WEEKDAY_KEY_TO_IDX.items():
        val = hours_json.get(day_key)
        if val is None:
            parsed[idx] = None
            continue
        if not isinstance(val, (list, tuple)) or len(val) != 2:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "clinic_hours_unavailable", "message": "Clinic operating hours format is invalid."},
            )
        try:
            open_t = _parse_hhmm(val[0])
            close_t = _parse_hhmm(val[1])
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "clinic_hours_unavailable", "message": "Clinic operating hours contain invalid times."},
            ) from exc
        if close_t <= open_t:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "clinic_hours_unavailable", "message": "Clinic closing time must be after opening time."},
            )
        parsed[idx] = (open_t, close_t)
        open_day_count += 1

    if open_day_count == 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "clinic_hours_unavailable", "message": "Clinic has no configured open callback hours."},
        )
    return parsed


def list_callback_clinics() -> CallbackClinicsResponse:
    """Return authoritative clinics from the PostgreSQL clinics table in deterministic order."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, timezone
                FROM clinics
                ORDER BY name ASC, id ASC
                """
            )
            rows = cur.fetchall()
    return CallbackClinicsResponse(
        clinics=[
            CallbackClinicItem(
                clinic_id=row["id"],
                name=row["name"],
                timezone=row.get("timezone") or "Asia/Kolkata",
            )
            for row in rows
        ],
        is_synthetic_demo=True,
    )

CALLBACK_INTENT_RE = re.compile(
    r"(?:"
    r"\b(?:call\s+me\s+back|callback|call\s+back|contact\s+me|have\s+someone\s+(?:from\s+\w+\s+)?call|"
    r"ask\s+(?:billing|diagnostics|reception|someone)\s+to\s+call|help\s+me\s+with\s+my\s+appointment\s+later)\b"
    r"|कॉल\s*बैक|वापस\s*कॉल|ಕರೆ\s*ಮಾಡಿ|ಕಾಲ್\s*ಬ್ಯಾಕ್"
    r")",
    re.IGNORECASE,
)


@dataclass
class CallbackTestHooks:
    """Internal test-only fault hooks for lost-response callback recovery."""

    fail_after_commit_before_verify: bool = False


def route_administrative_department(text: str) -> Tuple[Optional[DepartmentQueueKey], DestinationQueue, bool]:
    """Deterministically route an administrative request to the right queue.

    Returns (department_queue_key_or_none, destination_queue, needs_clarification).
    Never diagnoses symptoms or selects a medical specialty based on symptoms.
    """
    raw = (text or "").strip()
    if re.search(r"\b(?:billing|invoice|fee|fees|payment|insurance|tpa|cashless|reimbursement)\b|बिलिंग|बीमा|ಬಿಲ್ಲಿಂಗ್|ವಿಮೆ", raw, re.IGNORECASE):
        return "billing_insurance", DestinationQueue.BILLING_INSURANCE, False
    if re.search(r"\b(?:diagnostics?|lab(?:oratory)?|sample|report|blood\s+test|urine\s+test)\b|लैब|रिपोर्ट|डायग्नोस्टिक्स|ಲ್ಯಾಬ್|ವರದಿ", raw, re.IGNORECASE):
        return "diagnostics", DestinationQueue.DIAGNOSTICS, False
    if re.search(r"\b(?:appointment|booking|reschedule|cancel\s+my\s+appointment|slot)\b|अपॉइंटमेंट|ಅಪಾಯಿಂಟ್", raw, re.IGNORECASE):
        return "appointment_assistance", DestinationQueue.APPOINTMENT_ASSISTANCE, False
    if re.search(r"\b(?:reception|front\s+desk|directions?|visiting|parking|general\s+help)\b|रिसेप्शन|ರಿಸೆಪ್ಷನ್", raw, re.IGNORECASE):
        return "reception", DestinationQueue.RECEPTION, False
    if re.search(r"\b(?:nurse|doctor\s+callback|clinical\s+staff|clinical\s+assistance)\b", raw, re.IGNORECASE):
        return "clinical_assistance", DestinationQueue.CLINICAL_STAFF, False
    return None, DestinationQueue.RECEPTION, True


def is_callback_request_intent(text: str) -> bool:
    return bool(CALLBACK_INTENT_RE.search(text or ""))


def _is_offline_test_mode_allowed() -> bool:
    """Permit offline synthetic fallback strictly inside pytest/test runs when DATABASE_URL is unset.

    Production/staging/Render environments with missing DATABASE_URL MUST fail closed.
    """
    if os.getenv("DATABASE_URL", "").strip():
        return False
    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if app_env in {"production", "prod", "staging"} or os.getenv("RENDER", "").strip().lower() in {"1", "true"}:
        return False
    return bool(os.getenv("PYTEST_CURRENT_TEST")) or app_env in {"test", "testing"}


def evaluate_clinic_operating_status(
    clinic_id: Optional[str] = None,
    *,
    now_utc: Optional[datetime] = None,
    preferred_language: str = "en-IN",
) -> AfterHoursStatusResponse:
    """Evaluate clinic open/closed status from authoritative DB clinics.hours_json (offline fallback strictly in test mode)."""
    lang = normalize_language_code(preferred_language)
    use_offline_fallback = _is_offline_test_mode_allowed()

    resolved_clinic_id: str
    clinic_name: str
    tz_name = "Asia/Kolkata"
    hours_map: Dict[int, Optional[Tuple[time, time]]]

    if not use_offline_fallback:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if clinic_id and clinic_id.strip():
                    try:
                        parsed_cid = str(UUID(clinic_id.strip()))
                    except ValueError as exc:
                        raise HTTPException(
                            status_code=status.HTTP_404_NOT_FOUND,
                            detail={"error": "clinic_not_found", "message": "Selected clinic not found."},
                        ) from exc
                    cur.execute(
                        "SELECT id, name, timezone, hours_json FROM clinics WHERE id = %s",
                        (parsed_cid,),
                    )
                    row = cur.fetchone()
                else:
                    cur.execute(
                        "SELECT id, name, timezone, hours_json FROM clinics ORDER BY name ASC, id ASC LIMIT 1"
                    )
                    row = cur.fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "clinic_not_found", "message": "Selected clinic not found."},
            )
        resolved_clinic_id = str(row["id"])
        clinic_name = str(row["name"])
        tz_name = str(row.get("timezone") or "Asia/Kolkata")
        hours_map = _parse_clinic_hours_json(row.get("hours_json"))
    else:
        # Offline unit-test mode ONLY (DATABASE_URL explicitly empty). Never silently substitute unknown clinics.
        if clinic_id and clinic_id.strip():
            cfg = CLINIC_OPERATING_HOURS_IST.get(clinic_id.strip())
            if cfg is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "clinic_not_found", "message": "Selected clinic not found."},
                )
            resolved_clinic_id = clinic_id.strip()
        else:
            resolved_clinic_id, cfg = next(iter(CLINIC_OPERATING_HOURS_IST.items()))
        clinic_name = cfg["clinic_name"]
        tz_name = cfg.get("timezone") or "Asia/Kolkata"
        hours_map = cfg["hours"]

    if tz_name == "Asia/Kolkata":
        clinic_tz = IST_TZ
    else:
        try:
            clinic_tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            clinic_tz = IST_TZ

    current_utc = now_utc or datetime.now(timezone.utc)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=timezone.utc)
    current_local = current_utc.astimezone(clinic_tz)

    today_hours = hours_map.get(current_local.weekday())
    is_open = False
    if today_hours is not None:
        open_t, close_t = today_hours
        if open_t <= current_local.time() < close_t:
            is_open = True

    # Find next eligible 1-hour callback window starting >= 30 mins in the future within clinic hours
    candidate_local = (current_local + timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    win_start_local: Optional[datetime] = None
    win_end_local: Optional[datetime] = None
    for day_offset in range(0, 8):
        day_dt = (current_local + timedelta(days=day_offset)).date()
        dh = hours_map.get(day_dt.weekday())
        if dh is None:
            continue
        open_dt = datetime.combine(day_dt, dh[0], tzinfo=clinic_tz)
        close_dt = datetime.combine(day_dt, dh[1], tzinfo=clinic_tz)
        start_try = max(open_dt, candidate_local) if day_offset == 0 else open_dt
        if start_try + timedelta(hours=1) <= close_dt:
            win_start_local = start_try
            win_end_local = start_try + timedelta(hours=1)
            break

    if win_start_local is None or win_end_local is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "clinic_hours_unavailable", "message": "No eligible callback window found for clinic."},
        )
    win_start_utc = win_start_local.astimezone(timezone.utc)
    win_end_utc = win_end_local.astimezone(timezone.utc)
    _, _, win_label_ist = format_ist_range(win_start_utc, win_end_utc)

    if is_open:
        notice_map = {
            "en-IN": f"{clinic_name} (Synthetic Demo) is currently open. You may ask hospital questions, manage appointments, or request a callback.",
            "hi-IN": f"{clinic_name} (डेमो क्लीनिक) अभी खुला है। आप अस्पताल की जानकारी, अपॉइंटमेंट या कॉलबैक अनुरोध कर सकते हैं।",
            "kn-IN": f"{clinic_name} (ಡೆಮೋ ಕ್ಲಿನಿಕ್) ಪ್ರಸ್ತುತ ತೆರೆದಿದೆ. ನೀವು ಆಸ್ಪತ್ರೆ ಮಾಹಿತಿ, ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಅಥವಾ ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಸಬಹುದು.",
        }
    else:
        notice_map = {
            "en-IN": (
                f"{clinic_name} (Synthetic Demo) is currently closed for regular desk hours. "
                f"I can still answer approved hospital policy questions now or schedule a callback request "
                f"for the next available window ({win_label_ist}). Queues are not staffed after hours."
            ),
            "hi-IN": (
                f"{clinic_name} (डेमो क्लीनिक) अभी नियमित समय के बाहर बंद है। "
                f"मैं अभी भी स्वीकृत अस्पताल जानकारी दे सकता हूँ या अगले उपलब्ध समय ({win_label_ist}) के लिए कॉलबैक अनुरोध दर्ज कर सकता हूँ।"
            ),
            "kn-IN": (
                f"{clinic_name} (ಡೆಮೋ ಕ್ಲಿನಿಕ್) ಪ್ರಸ್ತುತ ಮುಚ್ಚಿದೆ. "
                f"ನಾನು ಅನುಮೋದಿತ ಆಸ್ಪತ್ರೆ ಮಾಹಿತಿಯನ್ನು ನೀಡಬಹುದು ಅಥವಾ ಮುಂದಿನ ಲಭ್ಯವಿರುವ ಸಮಯಕ್ಕೆ ({win_label_ist}) ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ದಾಖಲಿಸಬಹುದು."
            ),
        }

    urgent_map = {
        "en-IN": "For any medical emergency or urgent symptoms, do NOT wait for opening hours — call 112 (India Emergency Services) or go to the nearest emergency department immediately.",
        "hi-IN": "किसी भी आपातकालीन या गंभीर लक्षण के लिए खुलने के समय की प्रतीक्षा न करें — तुरंत 112 पर कॉल करें।",
        "kn-IN": "ಯಾವುದೇ ತುರ್ತು ಲಕ್ಷಣಗಳಿಗಾಗಿ ಕ್ಲಿನಿಕ್ ತೆರೆಯುವವರೆಗೆ ಕಾಯಬೇಡಿ — ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ.",
    }

    return AfterHoursStatusResponse(
        clinic_id=resolved_clinic_id,
        clinic_name=clinic_name,
        current_time_ist=current_utc.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST"),
        is_open=is_open,
        notice=notice_map.get(lang, notice_map["en-IN"]),
        next_callback_window_start_utc=win_start_utc,
        next_callback_window_end_utc=win_end_utc,
        next_callback_window_label_ist=win_label_ist,
        urgent_safety_notice=urgent_map.get(lang, urgent_map["en-IN"]),
    )


def _fmt_ist_ts(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TZ).strftime("%d-%m-%Y %I:%M %p IST")


def _row_to_callback_item(row: Dict[str, Any], *, now_utc: Optional[datetime] = None) -> CallbackRequestItem:
    now = now_utc or datetime.now(timezone.utc)
    ws = row["preferred_window_start"].astimezone(timezone.utc)
    we = row["preferred_window_end"].astimezone(timezone.utc)
    _, _, label_ist = format_ist_range(ws, we)
    is_overdue = row["status"] in {"requested", "assigned", "acknowledged", "in_progress"} and we < now
    return CallbackRequestItem(
        callback_id=row["id"],
        callback_reference=row["callback_reference"],
        operation_id=row["operation_id"],
        session_id=row["session_id"],
        patient_id=row.get("patient_id"),
        patient_name=row.get("patient_name"),
        clinic_id=row["clinic_id"],
        clinic_name=row["clinic_name"],
        department_queue=row["department_queue"],
        priority=row["priority"],
        preferred_language=row["preferred_language"],
        reason=row["reason"],
        contact_phone_e164=row["contact_phone_e164"],
        preferred_window_start_utc=ws,
        preferred_window_end_utc=we,
        preferred_window_label_ist=label_ist,
        status=row["status"],
        assigned_staff_id=row.get("assigned_staff_id"),
        acknowledged_at_ist=_fmt_ist_ts(row.get("acknowledged_at")),
        completed_at_ist=_fmt_ist_ts(row.get("completed_at")),
        cancelled_at_ist=_fmt_ist_ts(row.get("cancelled_at")),
        outcome_notes=row.get("outcome_notes"),
        is_window_overdue=is_overdue,
        version=int(row.get("version") or 1),
        is_synthetic=bool(row.get("is_synthetic", True)),
        created_at_ist=_fmt_ist_ts(row["created_at"]) or "",
    )


def _validate_callback_window_ist(
    clinic_id: str,
    window_start: datetime,
    window_end: datetime,
    *,
    now_utc: Optional[datetime] = None,
) -> Tuple[datetime, datetime, str]:
    """Validate callback window in Asia/Kolkata: must be in future, positive duration, and within clinic hours."""
    now = now_utc or datetime.now(timezone.utc)
    ws = window_start.replace(tzinfo=timezone.utc) if window_start.tzinfo is None else window_start.astimezone(timezone.utc)
    we = window_end.replace(tzinfo=timezone.utc) if window_end.tzinfo is None else window_end.astimezone(timezone.utc)
    if we <= ws or (we - ws) > timedelta(hours=6):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_callback_window", "message": "Preferred callback window end must be after start (max 6 hours)."},
        )
    if ws <= now:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "past_callback_window", "message": "Preferred callback window cannot be in the past."},
        )

    ws_ist = ws.astimezone(IST_TZ)
    we_ist = we.astimezone(IST_TZ)
    if ws_ist.date() != we_ist.date():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_callback_window", "message": "Preferred callback window must stay within a single day (IST)."},
        )

    cfg = CLINIC_OPERATING_HOURS_IST.get(clinic_id)
    if cfg is not None:
        dh = cfg["hours"].get(ws_ist.weekday())
        if dh is None or ws_ist.time() < dh[0] or we_ist.time() > dh[1]:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "error": "outside_callback_hours",
                    "message": f"Selected window is outside {cfg['clinic_name']} callback hours (IST).",
                },
            )

    _, _, label_ist = format_ist_range(ws, we)
    return ws, we, label_ist


def propose_callback(
    session: Dict[str, Any],
    req: CallbackProposeRequest,
    *,
    now_utc: Optional[datetime] = None,
) -> CallbackProposeResponse:
    """Validate callback consent, contact phone, window & clinic, then stage durable proposal."""
    if is_session_clinically_locked(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )
    if not req.callback_consent_given:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "callback_consent_required", "message": "Explicit consent to be contacted is required before requesting a callback."},
        )

    phone_e164 = normalize_synthetic_phone(req.contact_phone)
    ws_utc, we_utc, win_label = _validate_callback_window_ist(
        str(req.clinic_id),
        req.preferred_window_start,
        req.preferred_window_end,
        now_utc=now_utc,
    )
    lang = normalize_language_code(req.preferred_language)
    clean_reason = " ".join(req.reason.strip().split())

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, is_locked_clinical, patient_id, active_context_id FROM conversation_sessions WHERE id = %s FOR UPDATE",
                (str(session["id"]),),
            )
            fresh = cur.fetchone()
            if fresh is None or is_session_clinically_locked(fresh):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session is unavailable or clinically locked."},
                )
            if fresh.get("active_context_id"):
                cur.execute(
                    "SELECT authorization_status FROM session_patient_contexts WHERE id = %s",
                    (str(fresh["active_context_id"]),),
                )
                ctx = cur.fetchone()
                if ctx and ctx["authorization_status"] in {"revoked", "declined"}:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "patient_context_unauthorized", "message": "Active family/patient authorization is inactive."},
                    )

            cur.execute("SELECT id, name FROM clinics WHERE id = %s", (str(req.clinic_id),))
            clinic = cur.fetchone()
            if clinic is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "clinic_not_found", "message": "Selected clinic not found."},
                )

            operation_id = uuid4()
            token = generate_confirmation_token()
            token_hash = hash_token(token)
            expires_at = (now_utc or datetime.now(timezone.utc)) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

            normalized_payload = {
                "clinic_id": str(clinic["id"]),
                "clinic_name": clinic["name"],
                "department_queue": req.department_queue,
                "reason": clean_reason,
                "contact_phone_e164": phone_e164,
                "callback_consent_given": True,
                "preferred_window_start_utc": ws_utc.isoformat(),
                "preferred_window_end_utc": we_utc.isoformat(),
                "preferred_window_label_ist": win_label,
                "preferred_language": lang,
                "priority": req.priority,
                "patient_id": str(fresh["patient_id"]) if fresh.get("patient_id") else None,
                "patient_context_id": str(fresh["active_context_id"]) if fresh.get("active_context_id") else None,
                "linked_appointment_id": str(req.linked_appointment_id) if req.linked_appointment_id else None,
                "linked_report_id": str(req.linked_report_id) if req.linked_report_id else None,
                "expires_at": expires_at.isoformat(),
            }
            cur.execute(
                """
                INSERT INTO verified_actions (
                    operation_id, session_id, action_type, proposed_payload, normalized_payload,
                    status, confirmation_token_hash, patient_context_id, target_patient_id
                )
                VALUES (%s, %s, 'request_callback', %s::jsonb, %s::jsonb, %s, %s, %s, %s)
                """,
                (
                    str(operation_id),
                    str(session["id"]),
                    json.dumps(req.model_dump(mode="json")),
                    json.dumps(normalized_payload),
                    ActionStatus.AWAITING_CONFIRMATION.value,
                    token_hash,
                    str(fresh["active_context_id"]) if fresh.get("active_context_id") else None,
                    str(fresh["patient_id"]) if fresh.get("patient_id") else None,
                ),
            )
            append_ledger_event(
                conn,
                session_id=session["id"],
                event_type="callback_proposed",
                input_channel="text",
                redacted_summary=f"Staged callback proposal {operation_id} for queue {req.department_queue}.",
            )
            conn.commit()

    summary = CallbackProposalSummary(
        clinic_id=clinic["id"],
        clinic_name=clinic["name"],
        department_queue=req.department_queue,
        reason=clean_reason,
        contact_phone_e164=phone_e164,
        preferred_language=lang,
        preferred_window_label_ist=win_label,
        priority=req.priority,
        disclaimer=CALLBACK_SUBMISSION_DISCLAIMER,
    )
    prompt = (
        f"Please confirm submitting a callback request to {req.department_queue.replace('_', ' ').title()} "
        f"at {clinic['name']} for {win_label} (contact {phone_e164})."
    )
    return CallbackProposeResponse(
        operation_id=operation_id,
        status="awaiting_confirmation",
        confirmation_token=token,
        expires_at=expires_at,
        summary=summary,
        confirmation_prompt=prompt,
    )


def _independent_callback_readback(operation_id: UUID) -> Optional[Dict[str, Any]]:
    with get_db_connection() as verify_conn:
        with verify_conn.cursor() as cur:
            cur.execute(
                """
                SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                FROM callback_requests cb
                JOIN clinics c ON c.id = cb.clinic_id
                LEFT JOIN patients p ON p.id = cb.patient_id
                WHERE cb.operation_id = %s
                """,
                (str(operation_id),),
            )
            row = cur.fetchone()
    return dict(row) if row is not None else None


def confirm_and_execute_callback(
    session: Dict[str, Any],
    req: CallbackConfirmRequest,
    *,
    idempotency_key: str,
    test_hooks: Optional[CallbackTestHooks] = None,
) -> CallbackOperationResponse:
    """Persist verified callback request atomically with Idempotency-Key & independent read-back."""
    hooks = test_hooks or CallbackTestHooks()
    clean_idem = idempotency_key.strip()
    if not clean_idem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "missing_idempotency_key", "message": "Idempotency-Key header is required."},
        )

    scoped_key = f"{session['id']}:request_callback:{clean_idem}"
    req_hash = canonical_request_hash(
        {
            "session_id": str(session["id"]),
            "confirmation_token": req.confirmation_token,
            "decision": req.decision,
        }
    )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT request_hash, response_body FROM idempotency_keys WHERE key = %s", (scoped_key,))
            cached = cur.fetchone()
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "idempotency_key_mismatch", "message": "Idempotency-Key reused with different payload."},
                    )
                return CallbackOperationResponse(**cached["response_body"])

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, is_locked_clinical, patient_id, active_context_id FROM conversation_sessions WHERE id = %s FOR UPDATE",
                (str(session["id"]),),
            )
            fresh = cur.fetchone()
            if fresh is None or is_session_clinically_locked(fresh):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
                )

            token_hash = hash_token(req.confirmation_token)
            cur.execute(
                """
                SELECT operation_id, normalized_payload, status, confirmation_token_hash
                FROM verified_actions
                WHERE session_id = %s
                  AND action_type = 'request_callback'
                  AND confirmation_token_hash = %s
                FOR UPDATE
                """,
                (str(session["id"]), token_hash),
            )
            action = cur.fetchone()
            if action is None or not verify_token_hash(req.confirmation_token, action["confirmation_token_hash"]):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "invalid_confirmation_token", "message": "Invalid callback confirmation token."},
                )

            operation_id = UUID(str(action["operation_id"]))
            np = dict(action["normalized_payload"] or {})

            if action["status"] == ActionStatus.VERIFIED.value:
                cb_row = _independent_callback_readback(operation_id)
                if cb_row is not None:
                    item = _row_to_callback_item(cb_row)
                    return CallbackOperationResponse(
                        operation_id=operation_id,
                        status="verified",
                        verified_post_commit=True,
                        callback=item,
                        message=f"Callback request {item.callback_reference} is already verified.",
                    )

            if action["status"] != ActionStatus.AWAITING_CONFIRMATION.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "confirmation_already_processed", "message": "Callback proposal is no longer awaiting confirmation."},
                )

            if np.get("expires_at") and datetime.fromisoformat(np["expires_at"]) < datetime.now(timezone.utc):
                cur.execute(
                    "UPDATE verified_actions SET status = 'rejected', rejection_reason = 'expired' WHERE operation_id = %s",
                    (str(operation_id),),
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail={"error": "confirmation_expired", "message": "Callback confirmation token expired."},
                )

            if req.decision == "reject":
                cur.execute(
                    "UPDATE verified_actions SET status = 'rejected', rejection_reason = 'user_rejected' WHERE operation_id = %s",
                    (str(operation_id),),
                )
                conn.commit()
                return CallbackOperationResponse(
                    operation_id=operation_id,
                    status="rejected",
                    verified_post_commit=False,
                    message="Callback request cancelled before submission.",
                )

            cb_ref = f"SYN-CB-{operation_id.hex[:8].upper()}"
            cur.execute(
                """
                INSERT INTO callback_requests (
                    callback_reference, operation_id, session_id, patient_id, patient_context_id,
                    clinic_id, department_queue, priority, preferred_language, reason,
                    contact_phone_e164, callback_consent_given, preferred_window_start, preferred_window_end,
                    linked_appointment_id, linked_report_id, status, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, %s, %s, %s, 'requested', true)
                RETURNING id
                """,
                (
                    cb_ref,
                    str(operation_id),
                    str(session["id"]),
                    np.get("patient_id"),
                    np.get("patient_context_id"),
                    np["clinic_id"],
                    np["department_queue"],
                    np["priority"],
                    np["preferred_language"],
                    np["reason"],
                    np["contact_phone_e164"],
                    np["preferred_window_start_utc"],
                    np["preferred_window_end_utc"],
                    np.get("linked_appointment_id"),
                    np.get("linked_report_id"),
                ),
            )
            cb_id = cur.fetchone()["id"]
            cur.execute(
                """
                INSERT INTO callback_request_events (
                    callback_id, previous_status, new_status, actor_type, actor_id, action, notes
                )
                VALUES (%s, NULL, 'requested', 'patient_session', %s, 'callback_requested', %s)
                """,
                (str(cb_id), str(session["id"]), f"Submitted for {np['department_queue']}"),
            )
            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'committed_unverified', idempotency_key = %s, executed_at = now()
                WHERE operation_id = %s
                """,
                (scoped_key, str(operation_id)),
            )
            record_audit_event(
                conn,
                actor_type="patient_session",
                actor_id=str(session["id"]),
                entity_type="callback_request",
                entity_id=str(cb_id),
                action="callback_requested",
                metadata={"operation_id": str(operation_id), "department_queue": np["department_queue"]},
            )
            conn.commit()

    if hooks.fail_after_commit_before_verify:
        with get_db_connection() as err_conn:
            with err_conn.cursor() as cur:
                cur.execute(
                    "UPDATE verified_actions SET status = 'unknown', recovery_eligible = true, recovery_status = 'pending', last_error = 'lost_response_after_commit' WHERE operation_id = %s",
                    (str(operation_id),),
                )
            err_conn.commit()
        return CallbackOperationResponse(
            operation_id=operation_id,
            status="unknown",
            verified_post_commit=False,
            recovery_pending=True,
            message="Callback submission was interrupted before read-back verification. Use Check Status to reconcile safely.",
        )

    cb_row = _independent_callback_readback(operation_id)
    assert cb_row is not None
    item = _row_to_callback_item(cb_row)
    res = CallbackOperationResponse(
        operation_id=operation_id,
        status="verified",
        verified_post_commit=True,
        callback=item,
        message=(
            f"Callback request {item.callback_reference} recorded for {item.department_queue.replace('_', ' ').title()} "
            f"at {item.clinic_name} ({item.preferred_window_label_ist}). "
            "Staff acknowledgement is pending; no live telephone call has been placed."
        ),
    )
    with get_db_connection() as fin_conn:
        with fin_conn.cursor() as cur:
            cur.execute(
                "UPDATE verified_actions SET status = 'verified', post_commit_verified_at = now(), recovery_status = 'none' WHERE operation_id = %s",
                (str(operation_id),),
            )
            cur.execute(
                """
                INSERT INTO idempotency_keys (key, endpoint, request_hash, operation_id, response_status, response_body, expires_at)
                VALUES (%s, 'callbacks/confirm', %s, %s, 200, %s::jsonb, now() + interval '24 hours')
                ON CONFLICT (key) DO UPDATE SET response_body = EXCLUDED.response_body
                """,
                (scoped_key, req_hash, str(operation_id), json.dumps(res.model_dump(mode="json"))),
            )
        fin_conn.commit()
    return res


def reconcile_callback_operation(session: Dict[str, Any], operation_id: UUID) -> CallbackOperationResponse:
    """Safely reconcile an uncertain callback submission via independent read-back (never duplicates)."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT operation_id, status FROM verified_actions WHERE session_id = %s AND operation_id = %s AND action_type = 'request_callback'",
                (str(session["id"]), str(operation_id)),
            )
            action = cur.fetchone()
    if action is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "operation_not_found", "message": "Callback operation not found for this session."},
        )

    cb_row = _independent_callback_readback(operation_id)
    if cb_row is not None:
        with get_db_connection() as fin_conn:
            with fin_conn.cursor() as cur:
                cur.execute(
                    "UPDATE verified_actions SET status = 'verified', post_commit_verified_at = coalesce(post_commit_verified_at, now()), recovery_status = 'recovered' WHERE operation_id = %s",
                    (str(operation_id),),
                )
            fin_conn.commit()
        item = _row_to_callback_item(cb_row)
        return CallbackOperationResponse(
            operation_id=operation_id,
            status="verified",
            verified_post_commit=True,
            callback=item,
            reconciled=True,
            message=f"Callback request {item.callback_reference} reconciled and verified.",
        )

    return CallbackOperationResponse(
        operation_id=operation_id,
        status=action["status"],
        verified_post_commit=False,
        recovery_pending=action["status"] in {"unknown", "executing", "committed_unverified"},
        message="Callback request did not commit prior to interruption.",
    )


def list_patient_callbacks(session: Dict[str, Any]) -> PatientCallbacksResponse:
    """List callback requests belonging strictly to this session or active verified patient."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, patient_id, active_context_id FROM conversation_sessions WHERE id = %s",
                (str(session["id"]),),
            )
            fresh = cur.fetchone()
            if fresh is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
            if fresh.get("active_context_id"):
                cur.execute(
                    "SELECT authorization_status FROM session_patient_contexts WHERE id = %s",
                    (str(fresh["active_context_id"]),),
                )
                ctx = cur.fetchone()
                if ctx and ctx["authorization_status"] in {"revoked", "declined"}:
                    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "patient_context_unauthorized"})

            if fresh.get("patient_id"):
                cur.execute(
                    """
                    SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                    FROM callback_requests cb
                    JOIN clinics c ON c.id = cb.clinic_id
                    LEFT JOIN patients p ON p.id = cb.patient_id
                    WHERE cb.patient_id = %s OR cb.session_id = %s
                    ORDER BY cb.created_at DESC
                    LIMIT 30
                    """,
                    (str(fresh["patient_id"]), str(session["id"])),
                )
            else:
                cur.execute(
                    """
                    SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                    FROM callback_requests cb
                    JOIN clinics c ON c.id = cb.clinic_id
                    LEFT JOIN patients p ON p.id = cb.patient_id
                    WHERE cb.session_id = %s
                    ORDER BY cb.created_at DESC
                    LIMIT 30
                    """,
                    (str(session["id"]),),
                )
            rows = cur.fetchall()

    items = [_row_to_callback_item(dict(r)) for r in rows]
    return PatientCallbacksResponse(total=len(items), disclaimer=CALLBACK_SUBMISSION_DISCLAIMER, callbacks=items)


def cancel_patient_callback(
    session: Dict[str, Any],
    callback_id: UUID,
    req: CallbackCancelRequest,
) -> CallbackRequestItem:
    """Allow an authorized patient/session to cancel an eligible callback with explicit confirmation."""
    if not req.confirm_cancel:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "explicit_confirmation_required", "message": "Explicit confirmation is required to cancel a callback."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, patient_id FROM conversation_sessions WHERE id = %s", (str(session["id"]),))
            fresh = cur.fetchone()
            cur.execute(
                """
                SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                FROM callback_requests cb
                JOIN clinics c ON c.id = cb.clinic_id
                LEFT JOIN patients p ON p.id = cb.patient_id
                WHERE cb.id = %s
                FOR UPDATE OF cb
                """,
                (str(callback_id),),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "callback_not_found"})

            owns = str(row["session_id"]) == str(session["id"]) or (
                fresh and fresh.get("patient_id") and row.get("patient_id") and str(row["patient_id"]) == str(fresh["patient_id"])
            )
            if not owns:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "callback_unauthorized"})

            prev_status = row["status"]
            if prev_status == "cancelled":
                return _row_to_callback_item(dict(row))
            if "cancelled" not in ALLOWED_CALLBACK_TRANSITIONS.get(prev_status, frozenset()):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "callback_not_cancellable", "message": f"Callback in status '{prev_status}' cannot be cancelled."},
                )

            clean_reason = (req.reason or "").strip() or "Cancelled by patient"
            cur.execute(
                """
                UPDATE callback_requests
                SET status = 'cancelled', cancelled_at = now(), outcome_notes = %s, version = version + 1, updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (clean_reason, str(callback_id)),
            )
            updated = dict(cur.fetchone())
            updated["clinic_name"] = row["clinic_name"]
            updated["patient_name"] = row.get("patient_name")
            cur.execute(
                """
                INSERT INTO callback_request_events (
                    callback_id, previous_status, new_status, actor_type, actor_id, action, notes
                )
                VALUES (%s, %s, 'cancelled', 'patient_session', %s, 'patient_cancelled', %s)
                """,
                (str(callback_id), prev_status, str(session["id"]), clean_reason),
            )
            conn.commit()
    return _row_to_callback_item(updated)


def list_staff_callbacks(
    actor: StaffPrincipal,
    *,
    department_queue: Optional[str] = None,
    status_filter: Optional[str] = None,
    priority_filter: Optional[str] = None,
    limit: int = 50,
) -> StaffCallbacksResponse:
    """List callback requests scoped strictly to the staff member's authorized clinic(s)."""
    clauses = ["cb.is_synthetic = true"]
    params: List[Any] = []
    if actor.scope_mode == "single_clinic" and actor.clinic_id is not None:
        clauses.append("cb.clinic_id = %s")
        params.append(str(actor.clinic_id))
    if department_queue:
        clauses.append("cb.department_queue = %s")
        params.append(department_queue.strip().lower())
    if status_filter:
        clauses.append("cb.status = %s")
        params.append(status_filter.strip().lower())
    if priority_filter:
        clauses.append("cb.priority = %s")
        params.append(priority_filter.strip().lower())

    params.append(max(1, min(limit, 100)))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                FROM callback_requests cb
                JOIN clinics c ON c.id = cb.clinic_id
                LEFT JOIN patients p ON p.id = cb.patient_id
                WHERE {' AND '.join(clauses)}
                ORDER BY (cb.priority = 'urgent') DESC, cb.preferred_window_start ASC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()

    items = [_row_to_callback_item(dict(r)) for r in rows]
    overdue_cnt = sum(1 for i in items if i.is_window_overdue)
    return StaffCallbacksResponse(total=len(items), overdue_window_count=overdue_cnt, items=items)


def get_staff_callback_detail(actor: StaffPrincipal, callback_id: UUID) -> StaffCallbackDetailResponse:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT cb.*, c.name AS clinic_name, p.full_name AS patient_name
                FROM callback_requests cb
                JOIN clinics c ON c.id = cb.clinic_id
                LEFT JOIN patients p ON p.id = cb.patient_id
                WHERE cb.id = %s
                """,
                (str(callback_id),),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "callback_not_found"})
            enforce_clinic_scope(actor, row["clinic_id"])

            cur.execute(
                "SELECT * FROM callback_request_events WHERE callback_id = %s ORDER BY created_at ASC",
                (str(callback_id),),
            )
            evs = cur.fetchall()

    history = [
        CallbackEventItem(
            event_id=e["id"],
            callback_id=e["callback_id"],
            previous_status=e.get("previous_status"),
            new_status=e["new_status"],
            previous_owner_id=e.get("previous_owner_id"),
            new_owner_id=e.get("new_owner_id"),
            actor_type=e["actor_type"],
            actor_id=e["actor_id"],
            action=e["action"],
            notes=e.get("notes"),
            created_at_ist=_fmt_ist_ts(e["created_at"]) or "",
        )
        for e in evs
    ]
    return StaffCallbackDetailResponse(callback=_row_to_callback_item(dict(row)), history=history)


def update_staff_callback(
    actor: StaffPrincipal,
    callback_id: UUID,
    req: StaffCallbackUpdateRequest,
) -> StaffCallbackDetailResponse:
    """Update callback status/ownership with clinic isolation, optimistic version & mandatory outcome notes."""
    clean_notes = (req.outcome_notes or "").strip() or None
    if req.new_status == "completed" and not clean_notes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "outcome_notes_required", "message": "Staff-recorded outcome notes are required to complete a callback."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM callback_requests WHERE id = %s FOR UPDATE", (str(callback_id),))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "callback_not_found"})
            enforce_clinic_scope(actor, row["clinic_id"])

            if int(row["version"]) != req.expected_version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "stale_callback_version", "message": "Callback was updated by another staff member. Refresh and retry."},
                )

            prev_owner = row.get("assigned_staff_id")
            if prev_owner is not None and str(prev_owner) != str(actor.user_id) and "reassign_handoff" not in actor.permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "callback_owned_by_other_staff", "message": "Only a supervisor can take over another staff member's callback."},
                )

            prev_status = row["status"]
            if req.new_status not in ALLOWED_CALLBACK_TRANSITIONS.get(prev_status, frozenset()):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "invalid_callback_transition", "message": f"Cannot transition callback from '{prev_status}' to '{req.new_status}'."},
                )

            next_owner = actor.user_id if req.new_status in {"assigned", "acknowledged", "in_progress", "completed", "unable_to_reach"} else prev_owner
            ack_ts = datetime.now(timezone.utc) if req.new_status in {"acknowledged", "in_progress"} and row.get("acknowledged_at") is None else row.get("acknowledged_at")
            comp_ts = datetime.now(timezone.utc) if req.new_status == "completed" else row.get("completed_at")
            can_ts = datetime.now(timezone.utc) if req.new_status == "cancelled" else row.get("cancelled_at")

            cur.execute(
                """
                UPDATE callback_requests
                SET status = %s,
                    assigned_staff_id = %s,
                    acknowledged_at = %s,
                    completed_at = %s,
                    cancelled_at = %s,
                    outcome_notes = coalesce(%s, outcome_notes),
                    version = version + 1,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    req.new_status,
                    str(next_owner) if next_owner else None,
                    ack_ts,
                    comp_ts,
                    can_ts,
                    clean_notes,
                    str(callback_id),
                ),
            )
            cur.execute(
                """
                INSERT INTO callback_request_events (
                    callback_id, previous_status, new_status, previous_owner_id, new_owner_id,
                    actor_type, actor_id, action, notes
                )
                VALUES (%s, %s, %s, %s, %s, 'staff', %s, %s, %s)
                """,
                (
                    str(callback_id),
                    prev_status,
                    req.new_status,
                    str(prev_owner) if prev_owner else None,
                    str(next_owner) if next_owner else None,
                    str(actor.user_id),
                    f"staff_{req.new_status}",
                    clean_notes,
                ),
            )
            record_audit_event(
                conn,
                actor_type="staff",
                actor_id=str(actor.user_id),
                entity_type="callback_request",
                entity_id=str(callback_id),
                action=f"callback_{req.new_status}",
                metadata={"previous_status": prev_status, "new_status": req.new_status},
            )
        conn.commit()

    # Phase 9.5: Best-effort staff callback assignment alert & patient callback status update email
    try:
        from app.core import database as _db_mod
        if _db_mod._pool is not None:
            from app.services.email_notification_service import (
                enqueue_patient_email_job,
                enqueue_staff_alert_email,
            )
            _detail = get_staff_callback_detail(actor, callback_id)
            _cb = _detail.callback
            if req.new_status == "assigned" and next_owner is not None:
                enqueue_staff_alert_email(
                    idempotency_key=f"email:staff_cb_assigned:{callback_id}:{next_owner}:v{_cb.version}",
                    clinic_id=_cb.clinic_id,
                    clinic_name=_cb.clinic_name,
                    staff_recipient_id=next_owner,
                    notification_type="staff_callback_assigned",
                    reference=_cb.callback_reference,
                    queue_label=_cb.department_queue,
                )
            if _cb.patient_id is not None and req.new_status in {"acknowledged", "completed", "unable_to_reach"}:
                enqueue_patient_email_job(
                    idempotency_key=f"email:callback_update:{callback_id}:{req.new_status}:v{_cb.version}",
                    clinic_id=_cb.clinic_id,
                    clinic_name=_cb.clinic_name,
                    patient_id=_cb.patient_id,
                    notification_type="callback_update",
                    reference=_cb.callback_reference,
                    language_code=_cb.preferred_language or "en-IN",
                )
            return _detail
    except Exception:
        pass

    return get_staff_callback_detail(actor, callback_id)
