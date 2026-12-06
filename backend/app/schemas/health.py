"""Health check response schema."""

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Service readiness payload."""

    status: str
    environment: str
    db_ok: bool
    db_detail: str
    gemini_configured: bool
