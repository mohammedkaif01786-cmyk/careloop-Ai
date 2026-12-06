"""Informational appointment availability lookup backed by provider_schedules."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID
from zoneinfo import ZoneInfo

from app.core.database import get_db_connection
from app.schemas.bookings import AvailabilityResponse, AvailableSlotItem

IST_TZ = ZoneInfo("Asia/Kolkata")
WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def is_within_clinic_hours(
    slot_start_utc: datetime,
    slot_end_utc: datetime,
    clinic_timezone: str,
    hours_json: Dict[str, Any],
) -> bool:
    """Return True when both slot_start and slot_end fall inside clinic operating hours."""
    tz = ZoneInfo(clinic_timezone or "Asia/Kolkata")
    local_start = slot_start_utc.astimezone(tz)
    local_end = slot_end_utc.astimezone(tz)
    if local_start.date() != local_end.date():
        return False

    day_key = WEEKDAY_KEYS[local_start.weekday()]
    window = (hours_json or {}).get(day_key)
    if not window or len(window) != 2:
        return False

    open_h, open_m = (int(x) for x in window[0].split(":"))
    close_h, close_m = (int(x) for x in window[1].split(":"))
    open_t = time(open_h, open_m)
    close_t = time(close_h, close_m)
    return open_t <= local_start.time() and local_end.time() <= close_t


def format_ist_range(slot_start_utc: datetime, slot_end_utc: datetime) -> tuple[str, str, str]:
    """Format UTC slot bounds into Asia/Kolkata display strings."""
    s_ist = slot_start_utc.astimezone(IST_TZ)
    e_ist = slot_end_utc.astimezone(IST_TZ)
    label = f"{s_ist.strftime('%a %d %b %Y, %I:%M %p')} – {e_ist.strftime('%I:%M %p IST')}"
    return s_ist.isoformat(), e_ist.isoformat(), label


def list_available_slots(
    *,
    specialty: Optional[str] = None,
    provider_id: Optional[UUID] = None,
    date_ist: Optional[date] = None,
    limit: int = 50,
) -> AvailabilityResponse:
    """Retrieve unbooked, unblocked, future slots within active clinic operating hours."""
    conditions = [
        "p.is_active = true",
        "ps.is_blocked = false",
        "ps.slot_start > now()",
        "a.id IS NULL",
    ]
    params: List[Any] = []

    if specialty:
        conditions.append("lower(p.specialty) = lower(%s)")
        params.append(specialty.strip())
    if provider_id:
        conditions.append("p.id = %s")
        params.append(str(provider_id))
    if date_ist:
        day_start_ist = datetime.combine(date_ist, time(0, 0), tzinfo=IST_TZ)
        day_end_ist = datetime.combine(date_ist, time(23, 59, 59), tzinfo=IST_TZ)
        conditions.append("ps.slot_start >= %s AND ps.slot_start <= %s")
        params.extend([day_start_ist.astimezone(timezone.utc), day_end_ist.astimezone(timezone.utc)])

    where_clause = " AND ".join(conditions)
    query = f"""
        SELECT ps.id AS schedule_slot_id,
               ps.slot_start,
               ps.slot_end,
               p.id AS provider_id,
               p.full_name AS provider_name,
               p.specialty,
               c.id AS clinic_id,
               c.name AS clinic_name,
               c.timezone AS clinic_timezone,
               c.hours_json
        FROM provider_schedules ps
        JOIN providers p ON p.id = ps.provider_id
        JOIN clinics c ON c.id = p.clinic_id
        LEFT JOIN appointments a
               ON a.schedule_slot_id = ps.id
              AND a.status IN ('confirmed', 'checked_in')
        WHERE {where_clause}
        ORDER BY ps.slot_start ASC, p.full_name ASC
        LIMIT %s
    """
    params.append(min(max(limit * 3, 50), 300))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()

    items: List[AvailableSlotItem] = []
    for r in rows:
        if not is_within_clinic_hours(
            r["slot_start"],
            r["slot_end"],
            r["clinic_timezone"],
            r["hours_json"],
        ):
            continue
        s_ist, e_ist, label = format_ist_range(r["slot_start"], r["slot_end"])
        items.append(
            AvailableSlotItem(
                schedule_slot_id=r["schedule_slot_id"],
                provider_id=r["provider_id"],
                provider_name=r["provider_name"],
                specialty=r["specialty"],
                clinic_id=r["clinic_id"],
                clinic_name=r["clinic_name"],
                clinic_timezone=r["clinic_timezone"],
                slot_start_utc=r["slot_start"].astimezone(timezone.utc),
                slot_end_utc=r["slot_end"].astimezone(timezone.utc),
                slot_start_ist=s_ist,
                slot_end_ist=e_ist,
                display_label_ist=label,
            )
        )
        if len(items) >= limit:
            break

    return AvailabilityResponse(
        timezone_display="Asia/Kolkata",
        total_available=len(items),
        slots=items,
    )
