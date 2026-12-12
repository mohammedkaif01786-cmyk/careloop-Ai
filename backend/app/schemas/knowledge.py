"""Pydantic schemas for grounded CareLoop AI Hospital Knowledge Base & Approved Answers."""

from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

KnowledgeCategory = Literal[
    "directions",
    "visiting_hours",
    "billing",
    "insurance",
    "test_preparation",
    "sample_collection",
    "policies",
]

KnowledgeResolutionStatus = Literal[
    "answered",
    "clarification_needed",
    "clinical_prep_escalated",
    "patient_specific_restricted",
    "unknown_escalated",
    "clinical_safety_blocked",
]


class KnowledgeClinicSummary(BaseModel):
    """Synthetic demo clinic metadata."""

    clinic_id: str
    clinic_key: str
    clinic_name: str
    departments: List[str] = Field(default_factory=list)
    is_synthetic_demo: bool = True


class KnowledgeEntrySummary(BaseModel):
    """Read-only staff-visible representation of a versioned hospital knowledge entry."""

    entry_id: str
    clinic_id: str
    clinic_name: str
    department: str
    category: KnowledgeCategory
    aliases: List[str] = Field(default_factory=list)
    supported_languages: List[str] = Field(default_factory=list)
    source_reference: str
    version: str
    review_status: str
    effective_date: str
    escalation_destination: str
    is_synthetic_demo: bool = True


class KnowledgeAnswerMetadata(BaseModel):
    """Structured provenance attached to grounded knowledge answers."""

    status: KnowledgeResolutionStatus
    entry_id: Optional[str] = None
    clinic_id: Optional[str] = None
    clinic_name: Optional[str] = None
    department: Optional[str] = None
    category: Optional[KnowledgeCategory] = None
    source_reference: Optional[str] = None
    version: str
    review_status: str = "synthetic_demo_fixture"
    effective_date: Optional[str] = None
    escalation_destination: Optional[str] = None
    is_synthetic_demo: bool = True
    translation_fallback_used: bool = False
    answered_language: str = "en-IN"
    clarification_options: List[str] = Field(default_factory=list)


class KnowledgeQueryRequest(BaseModel):
    """Public read-only hospital information query."""

    query: str = Field(..., min_length=2, max_length=600)
    clinic_id: Optional[str] = Field(default=None, max_length=80)
    preferred_language: str = Field(default="en-IN", max_length=16)


class KnowledgeQueryResponse(BaseModel):
    """Grounded hospital knowledge response with provenance and safety boundary."""

    answer: str
    metadata: KnowledgeAnswerMetadata
    safety_blocked: bool = False
    emergency_guidance_code: Optional[str] = None


class KnowledgeCategoriesResponse(BaseModel):
    """Public read-only catalog of supported knowledge categories and demo clinics."""

    kb_version: str
    effective_date: str
    is_synthetic_demo: bool = True
    synthetic_demo_notice: str
    categories: List[str]
    clinics: List[KnowledgeClinicSummary]


class StaffKnowledgeCatalogResponse(BaseModel):
    """Authenticated read-only staff visibility of the hospital knowledge base."""

    kb_version: str
    effective_date: str
    is_synthetic_demo: bool = True
    review_status: str
    categories: List[str]
    clinics: List[KnowledgeClinicSummary]
    total_entries: int
    entries: List[KnowledgeEntrySummary]
