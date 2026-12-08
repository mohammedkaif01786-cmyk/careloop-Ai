"""Supabase Auth GoTrue integration and PostgreSQL staff profile lifecycle helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.database import get_db_connection
from app.core.staff_auth import (
    StaffPrincipal,
    enforce_clinic_scope,
    load_active_staff_principal,
    verify_supabase_staff_jwt,
)
from app.schemas.staff import StaffAuthSessionResponse, StaffProfileResponse
from app.services.recovery_ledger import record_audit_event


def principal_to_profile(staff: StaffPrincipal) -> StaffProfileResponse:
    return StaffProfileResponse(
        user_id=staff.user_id,
        email=staff.email,
        full_name=staff.full_name,
        role=staff.role,
        is_active=staff.is_active,
        clinic_id=staff.clinic_id,
        scope_mode=staff.scope_mode,
        allowed_queues=list(staff.allowed_queues) if staff.allowed_queues else None,
        permissions=sorted(staff.permissions),
    )


def _require_supabase_client_config() -> tuple[str, str]:
    settings = get_settings()
    if not settings.is_supabase_auth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "supabase_auth_not_configured",
                "message": "SUPABASE_URL and SUPABASE_ANON_KEY must be configured for staff login/refresh.",
            },
        )
    return settings.supabase_url.strip().rstrip("/"), settings.supabase_anon_key.strip()


def _parse_gotrue_session(data: Dict[str, Any]) -> StaffAuthSessionResponse:
    access_token = str(data.get("access_token") or "").strip()
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "missing_access_token", "message": "Authentication response lacked access_token."},
        )
    claims = verify_supabase_staff_jwt(access_token)
    principal = load_active_staff_principal(UUID(str(claims["sub"])))
    expires_at_raw = data.get("expires_at")
    expires_at = (
        datetime.fromtimestamp(int(expires_at_raw), tz=timezone.utc)
        if isinstance(expires_at_raw, (int, float))
        else None
    )
    return StaffAuthSessionResponse(
        access_token=access_token,
        refresh_token=data.get("refresh_token"),
        token_type="bearer",
        expires_in=data.get("expires_in"),
        expires_at=expires_at,
        staff=principal_to_profile(principal),
    )


def login_staff_with_supabase(email: str, password: str) -> StaffAuthSessionResponse:
    """Authenticate a staff user via Supabase Auth Password Grant + JWKS + DB membership check."""
    base_url, anon_key = _require_supabase_client_config()
    try:
        resp = httpx.post(
            f"{base_url}/auth/v1/token?grant_type=password",
            headers={"apikey": anon_key, "Content-Type": "application/json"},
            json={"email": email.strip().lower(), "password": password},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "supabase_auth_unreachable", "message": f"Auth provider error: {type(exc).__name__}."},
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_staff_credentials", "message": "Invalid email or password."},
        )
    return _parse_gotrue_session(resp.json())


def refresh_staff_session_with_supabase(refresh_token: str) -> StaffAuthSessionResponse:
    """Refresh Supabase staff session and re-verify DB activation & role."""
    base_url, anon_key = _require_supabase_client_config()
    try:
        resp = httpx.post(
            f"{base_url}/auth/v1/token?grant_type=refresh_token",
            headers={"apikey": anon_key, "Content-Type": "application/json"},
            json={"refresh_token": refresh_token},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "supabase_auth_unreachable", "message": f"Auth provider error: {type(exc).__name__}."},
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_refresh_token", "message": "Session refresh token expired or revoked."},
        )
    return _parse_gotrue_session(resp.json())


def logout_staff_with_supabase(access_token: str, *, scope: str = "local") -> Dict[str, Any]:
    """Revoke Supabase staff session via /auth/v1/logout using the verified Bearer token."""
    base_url, anon_key = _require_supabase_client_config()
    try:
        resp = httpx.post(
            f"{base_url}/auth/v1/logout?scope={scope}",
            headers={"apikey": anon_key, "Authorization": f"Bearer {access_token}"},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "supabase_auth_unreachable", "message": f"Auth logout failed: {type(exc).__name__}."},
        ) from exc

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "logout_rejected", "message": "Token already invalid or expired."},
        )
    return {"logged_out": True, "scope": scope}


def set_staff_active_status(
    *,
    actor: StaffPrincipal,
    target_user_id: UUID,
    is_active: bool,
    reason: str,
) -> StaffProfileResponse:
    """Supervisor/admin activation or deactivation of a staff account within scope."""
    if actor.user_id == target_user_id and not is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "cannot_deactivate_self", "message": "Staff user cannot deactivate their own account."},
        )
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, email, full_name, role, is_active, clinic_id, allowed_queues
                FROM staff_profiles
                WHERE user_id = %s
                FOR UPDATE
                """,
                (str(target_user_id),),
            )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "staff_not_found", "message": "Target staff profile not found."},
                )
            enforce_clinic_scope(actor, row.get("clinic_id"))

            prev_state = "active" if row["is_active"] else "inactive"
            new_state = "active" if is_active else "inactive"
            cur.execute(
                """
                UPDATE staff_profiles
                SET is_active = %s,
                    deactivated_at = CASE WHEN %s THEN NULL ELSE now() END,
                    updated_at = now()
                WHERE user_id = %s
                """,
                (is_active, is_active, str(target_user_id)),
            )
        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(actor.user_id),
            entity_type="staff_profile",
            entity_id=str(target_user_id),
            action="staff_account_activated" if is_active else "staff_account_deactivated",
            metadata={
                "previous_state": prev_state,
                "new_state": new_state,
                "reason": reason.strip(),
                "clinic_id": str(row["clinic_id"]) if row.get("clinic_id") else None,
            },
        )
        conn.commit()

    from app.core.staff_auth import ROLE_PERMISSIONS

    role = str(row["role"])
    perms = sorted(ROLE_PERMISSIONS.get(role, frozenset()))
    raw_q = row.get("allowed_queues")
    return StaffProfileResponse(
        user_id=row["user_id"],
        email=row["email"],
        full_name=row["full_name"],
        role=role,  # type: ignore[arg-type]
        is_active=is_active,
        clinic_id=row.get("clinic_id"),
        scope_mode="single_clinic" if row.get("clinic_id") is not None else "all_clinics",
        allowed_queues=[str(q) for q in raw_q] if isinstance(raw_q, list) and raw_q else None,
        permissions=perms,
    )
