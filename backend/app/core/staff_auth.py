"""Supabase JWKS JWT verification, live staff membership lookup, RBAC, and scope enforcement."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, Literal, Optional
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, status
from jwt import InvalidTokenError, PyJWKClient

from app.core.config import get_settings
from app.core.database import get_db_connection

StaffRole = Literal["receptionist", "supervisor", "nurse", "clinician", "admin"]

RECEPTIONIST_PERMISSIONS: FrozenSet[str] = frozenset(
    {
        "view_appointments",
        "view_handoffs",
        "claim_acknowledge_handoff",
        "manage_owned_handoff",
        "resolve_owned_handoff",
        "escalate_owned_handoff",
        "view_own_workload",
        "view_followups",
        "record_consultation_completion",
        "record_followup_provenance",
        "issue_synthetic_access_code",
        "assist_followup_rebooking",
        "view_lab_reports",
        "view_operations_overview",
        "view_conversations_metadata",
        "view_knowledge",
    }
)

CLINICAL_LAB_PERMISSIONS: FrozenSet[str] = RECEPTIONIST_PERMISSIONS | frozenset(
    {
        "update_lab_report_status",
    }
)

SUPERVISOR_PERMISSIONS: FrozenSet[str] = CLINICAL_LAB_PERMISSIONS | frozenset(
    {
        "view_all_queues",
        "view_recoveries",
        "view_workload",
        "view_analytics",
        "reassign_handoff",
        "escalate_any_handoff",
        "view_audit_history",
        "manage_staff_status",
        "amend_followup",
        "manage_followup_intervention",
        "trigger_demo_reminders",
        "revoke_access_credentials",
        "edit_knowledge_draft",
        "publish_knowledge",
        "archive_knowledge",
        "view_quality_evaluation",
        "review_quality_evaluation",
    }
)

ROLE_PERMISSIONS: Dict[str, FrozenSet[str]] = {
    "receptionist": RECEPTIONIST_PERMISSIONS,
    "nurse": CLINICAL_LAB_PERMISSIONS,
    "clinician": CLINICAL_LAB_PERMISSIONS,
    "supervisor": SUPERVISOR_PERMISSIONS,
    "admin": SUPERVISOR_PERMISSIONS,
}


@dataclass(frozen=True)
class StaffPrincipal:
    """Verified server-controlled staff principal loaded fresh from PostgreSQL."""

    user_id: UUID
    email: str
    full_name: str
    role: StaffRole
    is_active: bool
    clinic_id: Optional[UUID]
    allowed_queues: Optional[tuple[str, ...]]
    permissions: FrozenSet[str]
    scope_mode: Literal["all_clinics", "single_clinic"]


_jwk_client_lock = threading.Lock()
_jwk_client_cache: Dict[str, PyJWKClient] = {}


def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    with _jwk_client_lock:
        client = _jwk_client_cache.get(jwks_url)
        if client is None:
            client = PyJWKClient(
                jwks_url,
                cache_jwk_set=True,
                lifespan=300,
                cache_keys=True,
                timeout=8,
            )
            _jwk_client_cache[jwks_url] = client
        return client


def clear_jwk_cache() -> None:
    """Clear cached JWK set (useful in key-rotation tests)."""
    with _jwk_client_lock:
        _jwk_client_cache.clear()


def verify_supabase_staff_jwt(
    token: str,
    *,
    jwk_client: Optional[PyJWKClient] = None,
) -> Dict[str, Any]:
    """Cryptographically validate a Supabase Auth Bearer JWT (JWKS asymmetric by default)."""
    settings = get_settings()
    jwks_url = settings.effective_jwks_url
    issuer = settings.effective_issuer
    audience = settings.supabase_jwt_audience

    if not token or len(token) > 8192:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "missing_or_malformed_token", "message": "Valid staff Bearer token is required."},
        )

    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_token_header", "message": "Malformed JWT header."},
        ) from exc

    alg = str(header.get("alg") or "").upper()
    if alg in {"NONE", ""}:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "unsupported_jwt_algorithm", "message": "Unsecured JWT algorithm rejected."},
        )

    if jwk_client is not None or jwks_url:
        allowed_algs = [a for a in settings.allowed_jwt_alg_list if a in {"ES256", "RS256", "EdDSA"}]
        if not allowed_algs:
            allowed_algs = ["ES256", "RS256"]
        if alg not in allowed_algs:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": "disallowed_jwt_algorithm", "message": f"Algorithm '{alg}' is not permitted."},
            )
        active_client = jwk_client or _get_jwk_client(jwks_url)
        try:
            signing_key = active_client.get_signing_key_from_jwt(token)
        except Exception:
            # Handle key rotation: refresh JWKS once if kid missed cache before failing cleanly
            try:
                if jwk_client is None:
                    clear_jwk_cache()
                    active_client = _get_jwk_client(jwks_url)
                signing_key = active_client.get_signing_key_from_jwt(token, refresh=True) if hasattr(active_client, "get_signing_key_from_jwt") else active_client.get_signing_key(header.get("kid"))
            except TypeError:
                signing_key = active_client.get_signing_key_from_jwt(token)
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"error": "invalid_signing_key", "message": "JWT signing key could not be verified against JWKS."},
                ) from exc

        decode_kwargs: Dict[str, Any] = {
            "algorithms": allowed_algs,
            "audience": audience,
            "options": {"require": ["exp", "sub", "iss", "aud"]},
        }
        if issuer:
            decode_kwargs["issuer"] = issuer
        try:
            claims = jwt.decode(token, signing_key.key, **decode_kwargs)
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": "invalid_or_expired_token", "message": f"Staff authentication failed: {type(exc).__name__}."},
            ) from exc
    elif settings.supabase_jwt_secret.strip():
        if alg != "HS256":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": "disallowed_jwt_algorithm", "message": "Only HS256 permitted for configured secret fallback."},
            )
        decode_kwargs = {
            "algorithms": ["HS256"],
            "audience": audience,
            "options": {"require": ["exp", "sub"]},
        }
        if issuer:
            decode_kwargs["issuer"] = issuer
        try:
            claims = jwt.decode(token, settings.supabase_jwt_secret.strip(), **decode_kwargs)
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": "invalid_or_expired_token", "message": f"Staff authentication failed: {type(exc).__name__}."},
            ) from exc
    else:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "staff_auth_not_configured", "message": "Supabase JWKS/JWT verification is not configured."},
        )

    sub = claims.get("sub")
    try:
        UUID(str(sub))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_token_subject", "message": "Token subject must be a valid UUID."},
        ) from exc
    return claims


def load_active_staff_principal(user_id: UUID) -> StaffPrincipal:
    """Query PostgreSQL staff_profiles on every request (zero stale permission caching)."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, email, full_name, role, is_active, clinic_id, allowed_queues, deactivated_at
                FROM staff_profiles
                WHERE user_id = %s
                """,
                (str(user_id),),
            )
            row = cur.fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "not_registered_staff", "message": "Authenticated user does not belong to CareLoop staff."},
        )
    if not row["is_active"] or row.get("deactivated_at") is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "staff_account_disabled", "message": "Staff account has been deactivated."},
        )

    role = str(row["role"])
    perms = ROLE_PERMISSIONS.get(role)
    if perms is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "unsupported_staff_role", "message": "Staff role is not authorized."},
        )

    raw_queues = row.get("allowed_queues")
    allowed_queues = tuple(str(q) for q in raw_queues) if isinstance(raw_queues, list) and raw_queues else None
    clinic_id = row.get("clinic_id")
    return StaffPrincipal(
        user_id=row["user_id"],
        email=row["email"],
        full_name=row["full_name"],
        role=role,  # type: ignore[arg-type]
        is_active=True,
        clinic_id=clinic_id,
        allowed_queues=allowed_queues,
        permissions=perms,
        scope_mode="single_clinic" if clinic_id is not None else "all_clinics",
    )


def require_staff_member(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> StaffPrincipal:
    """FastAPI dependency enforcing live JWKS Bearer JWT + active DB staff profile."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "missing_bearer_token", "message": "Authorization: Bearer <token> header is required."},
        )
    token = authorization.split(" ", 1)[1].strip()
    claims = verify_supabase_staff_jwt(token)
    return load_active_staff_principal(UUID(str(claims["sub"])))


def require_staff_permission(permission: str) -> Callable[[StaffPrincipal], StaffPrincipal]:
    """Dependency factory enforcing an explicit server-side permission from ROLE_PERMISSIONS."""

    def _dependency(staff: StaffPrincipal = Depends(require_staff_member)) -> StaffPrincipal:
        if permission not in staff.permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "insufficient_staff_permission",
                    "message": f"Role '{staff.role}' lacks permission '{permission}'.",
                },
            )
        return staff

    return _dependency


def enforce_clinic_scope(staff: StaffPrincipal, record_clinic_id: Optional[UUID]) -> None:
    """Reject cross-hospital/cross-clinic IDOR reads or mutations cleanly with HTTP 403."""
    if staff.clinic_id is not None:
        if record_clinic_id is None or record_clinic_id != staff.clinic_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "cross_scope_access_denied",
                    "message": "Staff account is not authorized for this clinic/hospital scope.",
                },
            )


def enforce_queue_scope(staff: StaffPrincipal, queue_name: Optional[str]) -> None:
    """Reject access to unauthorized queues (e.g. receptionist limited to Reception queue)."""
    if staff.allowed_queues is not None and "view_all_queues" not in staff.permissions:
        if not queue_name or queue_name not in staff.allowed_queues:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "queue_access_denied",
                    "message": "Staff account is not permitted to access this handoff queue.",
                },
            )
