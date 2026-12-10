"""Patient-specific notification consent, durable scheduling, privacy-preserving inbox, and channel interfaces."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.schemas.lifecycle import (
    NotificationInboxResponse,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdateRequest,
    PatientNotificationItem,
)
from app.services.recovery_ledger import record_audit_event

IST_TZ = ZoneInfo("Asia/Kolkata")
SEND_HOUR_IST = 10  # 10:00 AM IST polite sending window


class NotificationChannelDispatcher(Protocol):
    """Extensible interface for genuine in-app persistence and future sanctioned external channels."""

    channel_name: str

    def deliver(self, *, cur: Any, job_row: Dict[str, Any], notification_payload: Dict[str, Any]) -> str:
        ...


class InAppNotificationChannel:
    """Genuine durable PostgreSQL in-app notification writer (never claims external SMS/WhatsApp)."""

    channel_name = "in_app"

    def deliver(self, *, cur: Any, job_row: Dict[str, Any], notification_payload: Dict[str, Any]) -> str:
        cur.execute(
            """
            INSERT INTO patient_notifications (
                reminder_job_id, followup_id, patient_id, channel, delivery_status,
                title_en, title_hi, title_kn, body_en, body_hi, body_kn, recommended_date_ist
            )
            VALUES (%s, %s, %s, 'in_app', 'in_app_persisted', %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (reminder_job_id) DO NOTHING
            RETURNING id
            """,
            (
                str(job_row["id"]),
                str(job_row["followup_id"]),
                str(job_row["recipient_patient_id"]),
                notification_payload["title_en"],
                notification_payload["title_hi"],
                notification_payload["title_kn"],
                notification_payload["body_en"],
                notification_payload["body_hi"],
                notification_payload["body_kn"],
                notification_payload.get("recommended_date_ist"),
            ),
        )
        return "in_app_persisted"


class StubExternalChannelAdapter:
    """Explicit placeholder adapter for SMS/WhatsApp/Email/Voice when unpaid/external keys are inactive."""

    def __init__(self, channel_name: str) -> None:
        self.channel_name = channel_name

    def deliver(self, *, cur: Any, job_row: Dict[str, Any], notification_payload: Dict[str, Any]) -> str:
        # Never send real messages to real phone numbers or claim SMS/WhatsApp delivery in prototype mode
        _ = (cur, job_row, notification_payload)
        return "external_not_sent"


def get_notification_preferences_in_tx(cur: Any, patient_id: UUID) -> NotificationPreferenceResponse:
    cur.execute(
        "SELECT * FROM patient_notification_preferences WHERE patient_id = %s",
        (str(patient_id),),
    )
    row = cur.fetchone()
    if row is None:
        return NotificationPreferenceResponse(
            patient_id=patient_id,
            reminder_consent_status="not_requested",
            preferred_channel="in_app",
            browser_push_opt_in=False,
            sms_opt_in=False,
            whatsapp_opt_in=False,
            email_opt_in=False,
        )
    return NotificationPreferenceResponse(
        patient_id=row["patient_id"],
        reminder_consent_status=row["reminder_consent_status"],
        consent_recorded_at=row.get("consent_recorded_at"),
        consent_revoked_at=row.get("consent_revoked_at"),
        preferred_channel=row["preferred_channel"],
        browser_push_opt_in=bool(row["browser_push_opt_in"]),
        sms_opt_in=bool(row["sms_opt_in"]),
        whatsapp_opt_in=bool(row["whatsapp_opt_in"]),
        email_opt_in=bool(row["email_opt_in"]),
        snoozed_until=row.get("snoozed_until"),
    )


def update_notification_preferences(
    *,
    patient_id: UUID,
    session_id: UUID,
    req: NotificationPreferenceUpdateRequest,
) -> NotificationPreferenceResponse:
    """Explicit, patient-specific, revocable reminder consent separate from general registration consent."""
    status_map = {"grant": "granted", "decline": "declined", "revoke": "revoked"}
    next_status = status_map[req.consent_action]

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM patients WHERE id = %s", (str(patient_id),))
            if cur.fetchone() is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "patient_not_found"})

            now_utc = datetime.now(timezone.utc)
            cur.execute(
                """
                INSERT INTO patient_notification_preferences (
                    patient_id, reminder_consent_status, consent_recorded_at, consent_revoked_at,
                    consent_version, preferred_channel, browser_push_opt_in,
                    sms_opt_in, whatsapp_opt_in, email_opt_in, updated_at
                )
                VALUES (%s, %s, %s, %s, 'reminder-v1', %s, %s, %s, %s, %s, now())
                ON CONFLICT (patient_id) DO UPDATE SET
                    reminder_consent_status = EXCLUDED.reminder_consent_status,
                    consent_recorded_at = CASE
                        WHEN EXCLUDED.reminder_consent_status = 'granted' THEN coalesce(patient_notification_preferences.consent_recorded_at, now())
                        ELSE patient_notification_preferences.consent_recorded_at
                    END,
                    consent_revoked_at = CASE
                        WHEN EXCLUDED.reminder_consent_status IN ('declined', 'revoked') THEN now()
                        ELSE NULL
                    END,
                    preferred_channel = EXCLUDED.preferred_channel,
                    browser_push_opt_in = EXCLUDED.browser_push_opt_in,
                    sms_opt_in = EXCLUDED.sms_opt_in,
                    whatsapp_opt_in = EXCLUDED.whatsapp_opt_in,
                    email_opt_in = EXCLUDED.email_opt_in,
                    updated_at = now()
                """,
                (
                    str(patient_id),
                    next_status,
                    now_utc if next_status == "granted" else None,
                    now_utc if next_status in {"declined", "revoked"} else None,
                    req.preferred_channel,
                    req.browser_push_opt_in,
                    req.sms_opt_in,
                    req.whatsapp_opt_in,
                    req.email_opt_in,
                ),
            )
            if next_status in {"declined", "revoked"}:
                # Immediately suppress scheduled reminders without altering follow-up status!
                cur.execute(
                    """
                    UPDATE followup_reminder_jobs
                    SET status = 'suppressed',
                        suppression_reason = 'patient_opted_out',
                        updated_at = now()
                    WHERE recipient_patient_id = %s
                      AND status IN ('scheduled', 'in_progress')
                    """,
                    (str(patient_id),),
                )
            prefs = get_notification_preferences_in_tx(cur, patient_id)

        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(session_id),
            entity_type="patient_notification_preferences",
            entity_id=str(patient_id),
            action=f"reminder_consent_{req.consent_action}",
            new_state=next_status,
            metadata={"channel": req.preferred_channel},
        )
        conn.commit()
    return prefs


def snooze_patient_reminders(
    *,
    patient_id: UUID,
    session_id: UUID,
    snooze_hours: int,
) -> NotificationPreferenceResponse:
    """Defer pending scheduled reminders politely without cancelling recommended follow-ups."""
    until_utc = datetime.now(timezone.utc) + timedelta(hours=snooze_hours)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO patient_notification_preferences (
                    patient_id, reminder_consent_status, snoozed_until, updated_at
                )
                VALUES (%s, 'granted', %s, now())
                ON CONFLICT (patient_id) DO UPDATE SET
                    snoozed_until = EXCLUDED.snoozed_until,
                    updated_at = now()
                """,
                (str(patient_id), until_utc),
            )
            cur.execute(
                """
                UPDATE followup_reminder_jobs
                SET scheduled_for = GREATEST(scheduled_for, %s),
                    updated_at = now()
                WHERE recipient_patient_id = %s
                  AND status = 'scheduled'
                """,
                (until_utc, str(patient_id)),
            )
            prefs = get_notification_preferences_in_tx(cur, patient_id)
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(session_id),
            entity_type="patient_notification_preferences",
            entity_id=str(patient_id),
            action="reminders_snoozed",
            metadata={"snooze_hours": snooze_hours},
        )
        conn.commit()
    return prefs


def schedule_reminder_jobs_for_followup_in_tx(
    cur: Any,
    *,
    followup_id: UUID,
    patient_id: UUID,
    recommended_date_ist: date,
    now_utc: Optional[datetime] = None,
) -> int:
    """Create bounded default reminders (3 days before, 1 day before, due date) skipping stale past windows."""
    ref_utc = now_utc or datetime.now(timezone.utc)
    today_ist = ref_utc.astimezone(IST_TZ).date()
    schedule_offsets = [
        ("3_days_before", -3),
        ("1_day_before", -1),
        ("due_date", 0),
    ]
    inserted = 0
    for rtype, delta_days in schedule_offsets:
        target_day = recommended_date_ist + timedelta(days=delta_days)
        if target_day < today_ist:
            # Never spam outdated reminders if created close to recommended date
            continue
        if target_day == today_ist and rtype != "due_date":
            # Only trigger due_date today instead of emitting multiple reminders the same day
            continue
        sched_ist = datetime.combine(target_day, time(hour=SEND_HOUR_IST, minute=0), tzinfo=IST_TZ)
        sched_utc = sched_ist.astimezone(timezone.utc)
        if target_day == today_ist and sched_utc < ref_utc:
            sched_utc = ref_utc
        occurrence = f"{recommended_date_ist.isoformat()}:{rtype}"
        cur.execute(
            """
            INSERT INTO followup_reminder_jobs (
                followup_id, patient_id, recipient_patient_id,
                reminder_type, schedule_occurrence, scheduled_for, channel, status
            )
            VALUES (%s, %s, %s, %s, %s, %s, 'in_app', 'scheduled')
            ON CONFLICT (followup_id, schedule_occurrence, recipient_patient_id, channel)
            DO NOTHING
            RETURNING id
            """,
            (
                str(followup_id),
                str(patient_id),
                str(patient_id),
                rtype,
                occurrence,
                sched_utc,
            ),
        )
        if cur.fetchone() is not None:
            inserted += 1
    return inserted


def build_privacy_preserving_notification_copy(recommended_date_ist: Optional[date]) -> Dict[str, Any]:
    """Strictly avoid leaking diagnoses, prescribed meds, lab results, or private names in notifications."""
    ddmmyyyy = recommended_date_ist.strftime("%d-%m-%Y") if recommended_date_ist else ""
    date_note_en = f" (target date {ddmmyyyy})" if ddmmyyyy else ""
    date_note_hi = f" (लक्ष्य तिथि {ddmmyyyy})" if ddmmyyyy else ""
    date_note_kn = f" (ನಿಗದಿತ ದಿನಾಂಕ {ddmmyyyy})" if ddmmyyyy else ""

    return {
        "title_en": "Follow-Up Visit Reminder",
        "title_hi": "फॉलो-अप विज़िट रिमाइंडर",
        "title_kn": "ಫಾಲೋ-ಅಪ್ ಭೇಟಿ ಜ್ಞಾಪನೆ",
        "body_en": (
            f"Your recommended follow-up visit is approaching{date_note_en}. "
            "Verify your CareLoop session to review details and arrange your next appointment."
        ),
        "body_hi": (
            f"आपकी अनुशंसित फॉलो-अप विज़िट निकट आ रही है{date_note_hi}। "
            "विवरण देखने और अगला अपॉइंटमेंट बुक करने के लिए अपना CareLoop सत्र सत्यापित करें।"
        ),
        "body_kn": (
            f"ನಿಮ್ಮ ಶಿಫಾರಸು ಮಾಡಲಾದ ಫಾಲೋ-ಅಪ್ ಭೇಟಿ ಹತ್ತಿರವಾಗುತ್ತಿದೆ{date_note_kn}. "
            "ವಿವರಗಳನ್ನು ನೋಡಲು ಮತ್ತು ಮುಂದಿನ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಲು ನಿಮ್ಮ CareLoop ಸೆಷನ್ ಪರಿಶೀಲಿಸಿ."
        ),
        "recommended_date_ist": recommended_date_ist,
    }


def list_patient_notifications_inbox(*, patient_id: UUID) -> NotificationInboxResponse:
    """Return authorized patient notification inbox, preferences, and eligible follow-ups."""
    from app.services.followup_service import list_patient_followups_for_authorized_patient

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            prefs = get_notification_preferences_in_tx(cur, patient_id)
            cur.execute(
                """
                SELECT pn.*,
                       f.status AS followup_status,
                       f.specialty,
                       pr.full_name AS provider_name
                FROM patient_notifications pn
                JOIN patient_followups f ON f.id = pn.followup_id
                JOIN providers pr ON pr.id = f.provider_id
                WHERE pn.patient_id = %s
                ORDER BY pn.created_at DESC
                LIMIT 30
                """,
                (str(patient_id),),
            )
            rows = cur.fetchall()

    items: List[PatientNotificationItem] = []
    unread = 0
    for r in rows:
        if not r["is_read"]:
            unread += 1
        rec_dt = r.get("recommended_date_ist")
        items.append(
            PatientNotificationItem(
                id=r["id"],
                followup_id=r["followup_id"],
                patient_id=r["patient_id"],
                channel=r["channel"],
                delivery_status=r["delivery_status"],
                title_en=r["title_en"],
                title_hi=r["title_hi"],
                title_kn=r["title_kn"],
                body_en=r["body_en"],
                body_hi=r["body_hi"],
                body_kn=r["body_kn"],
                recommended_date_ist=rec_dt,
                recommended_date_display=rec_dt.strftime("%d-%m-%Y") if rec_dt else None,
                followup_status=r.get("followup_status"),
                specialty=r.get("specialty"),
                provider_name=r.get("provider_name"),
                is_read=bool(r["is_read"]),
                read_at=r.get("read_at"),
                created_at=r["created_at"],
            )
        )

    followups = list_patient_followups_for_authorized_patient(patient_id=patient_id)
    return NotificationInboxResponse(
        patient_id=patient_id,
        unread_count=unread,
        notifications=items,
        preferences=prefs,
        followups=followups,
    )


def mark_patient_notification_read(*, notification_id: UUID, patient_id: UUID) -> PatientNotificationItem:
    """Mark one in-app notification read strictly after verifying patient ownership."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE patient_notifications
                SET is_read = true, read_at = coalesce(read_at, now())
                WHERE id = %s AND patient_id = %s
                RETURNING id
                """,
                (str(notification_id), str(patient_id)),
            )
            if cur.fetchone() is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "notification_not_found", "message": "Notification not found for active patient."},
                )
        conn.commit()
    inbox = list_patient_notifications_inbox(patient_id=patient_id)
    for item in inbox.notifications:
        if item.id == notification_id:
            return item
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "notification_not_found"})
