"""Public read-only Hospital Knowledge Base API endpoints (Phase 2).

No authentication or patient registration is required for general synthetic demo
hospital information. Clinical safety screening always runs first, and no
patient-specific data is ever accessed or disclosed.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.security import enforce_request_size_limit
from app.schemas.knowledge import (
    KnowledgeCategoriesResponse,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
)
from app.services.hospital_knowledge_service import (
    get_knowledge_categories_catalog,
    resolve_hospital_knowledge,
)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.get("/categories", response_model=KnowledgeCategoriesResponse)
def list_knowledge_categories() -> KnowledgeCategoriesResponse:
    """Return read-only catalog of supported hospital information categories and demo clinics."""
    return get_knowledge_categories_catalog()


@router.post(
    "/query",
    response_model=KnowledgeQueryResponse,
    dependencies=[Depends(enforce_request_size_limit)],
)
def query_hospital_knowledge(payload: KnowledgeQueryRequest) -> KnowledgeQueryResponse:
    """Answer a general hospital information question strictly from grounded demo policy records."""
    return resolve_hospital_knowledge(
        payload.query,
        clinic_id=payload.clinic_id,
        preferred_language=payload.preferred_language,
        run_clinical_safety_screen=True,
    )
