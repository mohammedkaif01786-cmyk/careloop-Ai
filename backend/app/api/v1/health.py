"""Health check endpoint for CareLoop AI."""

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.database import check_db_health
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Return service, database connectivity, and Gemini configuration status."""
    settings = get_settings()
    db_ok, db_detail = check_db_health()
    overall = "ok" if db_ok else "degraded"
    return HealthResponse(
        status=overall,
        environment=settings.app_env,
        db_ok=db_ok,
        db_detail=db_detail,
        gemini_configured=settings.is_gemini_configured,
    )
