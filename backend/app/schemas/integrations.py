"""Pydantic schemas for Phase 9: External Integration Readiness & Truthful Capability Status."""

from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field

IntegrationCapabilityState = Literal[
    "active",
    "configured_unverified",
    "sandbox_only",
    "not_configured",
    "unavailable",
]


class IntegrationCapabilityItem(BaseModel):
    """Truthful status of a single internal or external integration capability (zero secrets)."""

    integration_key: str
    label: str
    category: str
    status: IntegrationCapabilityState
    truthful_note: str


class IntegrationStatusResponse(BaseModel):
    """Authorized read-only integration capability overview."""

    refreshed_at_ist: str
    disclosure: str
    items: List[IntegrationCapabilityItem] = Field(default_factory=list)
