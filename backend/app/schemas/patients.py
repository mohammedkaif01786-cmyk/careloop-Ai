"""Pydantic schemas for consent-based synthetic patient registration."""

from datetime import date, datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class PatientRegisterProposeRequest(BaseModel):
    """Structured synthetic patient registration proposal."""

    session_id: UUID
    full_name: str = Field(..., min_length=2, max_length=120)
    dob: date
    phone: str = Field(..., min_length=10, max_length=24)
    email: Optional[str] = Field(default=None, max_length=160)
    preferred_channel: Literal["voice", "text"] = "voice"


class NormalizedPatientSummary(BaseModel):
    """Canonical synthetic patient fields awaiting confirmation."""

    full_name: str
    dob: date
    phone_e164: str
    email: Optional[str] = None
    preferred_channel: Literal["voice", "text"]
    is_synthetic: bool = True


class PatientRegisterProposeResponse(BaseModel):
    """Returned after VAE validation; requires explicit confirmation before DB commit."""

    operation_id: UUID
    status: Literal["awaiting_confirmation"]
    confirmation_token: str
    expires_at: datetime
    patient_summary: NormalizedPatientSummary
    confirmation_prompt: str


class PatientRegisterConfirmRequest(BaseModel):
    """Explicit patient confirmation or rejection of pending registration."""

    session_id: UUID
    confirmation_token: str = Field(..., min_length=16, max_length=128)
    decision: Literal["confirm", "reject"] = "confirm"


class PatientRegisterConfirmResponse(BaseModel):
    """Result of confirmed synthetic patient registration."""

    operation_id: UUID
    status: Literal["verified", "rejected"]
    patient_id: Optional[UUID] = None
    mrn: Optional[str] = None
    consent_given: bool = False
    is_synthetic: bool = True
    synthetic_access_code: Optional[str] = None
    message: str
