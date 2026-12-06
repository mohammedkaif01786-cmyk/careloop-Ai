"""Cryptographic session credentials, hashing, and authorization guards."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from typing import Any, Dict
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, status

from app.core.database import get_db_connection

MAX_JSON_BODY_BYTES = 16 * 1024  # 16 KB abuse limit for intake endpoints


def generate_session_token() -> str:
    """Generate a 256-bit cryptographically random session token."""
    return secrets.token_urlsafe(32)


def generate_confirmation_token() -> str:
    """Generate a high-entropy single-use confirmation token."""
    return secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    """Return SHA-256 hex digest of a secret token for safe DB storage."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token_hash(plain_token: str, stored_hash: str) -> bool:
    """Constant-time verification of a presented token against its stored SHA-256 hash."""
    if not plain_token or not stored_hash:
        return False
    return hmac.compare_digest(hash_token(plain_token), stored_hash)


def canonical_request_hash(payload: Dict[str, Any]) -> str:
    """Return deterministic SHA-256 hash over canonical JSON payload."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


async def enforce_request_size_limit(request: Request) -> None:
    """Reject oversized JSON bodies before parsing to mitigate payload abuse."""
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_JSON_BODY_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail={"error": "payload_too_large", "message": "Request body exceeds 16 KB limit."},
                )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "invalid_content_length", "message": "Invalid Content-Length header."},
            ) from exc
    body = await request.body()
    if len(body) > MAX_JSON_BODY_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={"error": "payload_too_large", "message": "Request body exceeds 16 KB limit."},
        )


def require_patient_session(
    session_id: UUID,
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> Dict[str, Any]:
    """Authenticate session ownership via X-Session-Token and enforce expiration.

    Security invariant: session_id (UUID) alone NEVER authorizes access.
    """
    if not x_session_token or len(x_session_token.strip()) < 16:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "missing_session_token", "message": "Valid X-Session-Token header is required."},
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, session_token_hash, patient_id, consent_status, consent_granted_at,
                       fsm_state, collected_slots, pending_action, failure_count,
                       is_locked_clinical, last_checkpoint_seq, expires_at, created_at, updated_at
                FROM conversation_sessions
                WHERE id = %s
                """,
                (str(session_id),),
            )
            session = cur.fetchone()

    if session is None or not verify_token_hash(x_session_token.strip(), session["session_token_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_session_credentials", "message": "Invalid session credentials."},
        )

    expires_at = session["expires_at"]
    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "session_expired", "message": "Session has expired. Please start a new session."},
        )

    safe_session = dict(session)
    safe_session.pop("session_token_hash", None)
    return safe_session


def require_session_from_body_factory():
    """Dependency helper for endpoints passing session_id in the request body."""
    # Handled explicitly in route handlers via validate_session_ownership()
    return Depends(enforce_request_size_limit)


def validate_session_ownership(
    session_id: UUID,
    x_session_token: str | None,
) -> Dict[str, Any]:
    """Direct call helper mirroring require_patient_session for body-supplied session_id."""
    return require_patient_session(session_id=session_id, x_session_token=x_session_token)
