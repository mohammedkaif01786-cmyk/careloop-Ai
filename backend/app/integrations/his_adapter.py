"""Phase 9: Provider-independent Hospital Information System (HIS / EHR / LIS) Adapter.

Uses CareLoop's existing PostgreSQL-backed services as the working local adapter implementation
without weakening transactional integrity or claiming untested HL7/FHIR conformance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol
from uuid import UUID

from fastapi import HTTPException, status

from app.core.staff_auth import StaffPrincipal, enforce_clinic_scope
from app.services.lab_report_service import list_authorized_patient_reports


@dataclass
class HISCapabilityMetadata:
    adapter_name: str
    mode: str
    hl7_fhir_conformance_tested: bool
    description: str


class HospitalSystemAdapter(Protocol):
    """Provider-independent contract for future authorized HIS / EHR / LIS integrations."""

    def get_metadata(self) -> HISCapabilityMetadata: ...

    def list_patient_lab_report_statuses(self, *, session: Dict[str, Any]) -> List[Dict[str, Any]]: ...

    def authorize_clinic_operation(self, *, actor: StaffPrincipal, clinic_id: UUID) -> None: ...


class CareLoopPostgresHISAdapter:
    """Working local PostgreSQL-backed HIS adapter wrapping existing verified CareLoop services."""

    def get_metadata(self) -> HISCapabilityMetadata:
        return HISCapabilityMetadata(
            adapter_name="careloop_local_postgres_his",
            mode="sandbox_only",
            hl7_fhir_conformance_tested=False,
            description=(
                "Delegates to CareLoop's verified PostgreSQL appointment, schedule, and synthetic "
                "laboratory status tables. External hospital HIS/EHR/LIS connectors are not configured "
                "and HL7/FHIR conformance has not been tested."
            ),
        )

    def authorize_clinic_operation(self, *, actor: StaffPrincipal, clinic_id: UUID) -> None:
        if not actor.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "staff_account_disabled", "message": "Staff account is inactive."},
            )
        enforce_clinic_scope(actor, clinic_id)

    def list_patient_lab_report_statuses(self, *, session: Dict[str, Any]) -> List[Dict[str, Any]]:
        if session.get("consent_status") != "granted" or not session.get("patient_id"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "patient_authorization_required",
                    "message": "Verified patient identity and consent are required for HIS/LIS status lookup.",
                },
            )
        res = list_authorized_patient_reports(session)
        return [r.model_dump() for r in res.reports]
