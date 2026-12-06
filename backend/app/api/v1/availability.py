"""Informational appointment availability API."""

from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Query

from app.schemas.bookings import AvailabilityResponse
from app.services.availability_service import list_available_slots

router = APIRouter(prefix="/availability", tags=["availability"])


@router.get("", response_model=AvailabilityResponse)
def get_availability_endpoint(
    specialty: Optional[str] = Query(default=None, max_length=80),
    provider_id: Optional[UUID] = Query(default=None),
    date_ist: Optional[date] = Query(default=None, description="Date in Asia/Kolkata (YYYY-MM-DD)"),
    limit: int = Query(default=25, ge=1, le=100),
) -> AvailabilityResponse:
    """Retrieve unbooked future slots within active clinic hours (Asia/Kolkata display + UTC internal)."""
    return list_available_slots(
        specialty=specialty,
        provider_id=provider_id,
        date_ist=date_ist,
        limit=limit,
    )
