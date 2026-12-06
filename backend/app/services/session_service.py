"""Secure patient session creation, status, and authorized recovery services."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from app.core.database import get_db_connection
from app.core.security import generate_session_token, hash_token
from app.schemas.sessions import (
    LedgerEventSummary,
    SessionCreateResponse,
    SessionRecoverResponse,
    SessionStatusResponse,
)
from app.services.recovery_ledger import (
    append_ledger_event,
    record_audit_event,
    sanitize_pending_action,
)

SESSION_TTL_HOURS = 4


def create_patient_session(channel: str = "voice") -> SessionCreateResponse:
    """Create a cryptographically protected patient session and return its one-time token."""
    plain_token = generate_session_token()
    token_hash = hash_token(plain_token)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO conversation_sessions (
                    session_token_hash, consent_status, fsm_state, expires_at
                )
                VALUES (%s, 'pending', 'GREETING', %s)
                RETURNING id, fsm_state, consent_status, expires_at
                """,
                (token_hash, expires_at),
            )
            row = cur.fetchone()

        append_ledger_event(
            conn,
            session_id=row["id"],
            event_type="session_started",
            input_channel=channel,
            redacted_summary=f"Session initialized via {channel} channel; consent pending.",
        )
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(row["id"]),
            entity_type="conversation_session",
            entity_id=str(row["id"]),
            action="session_created",
            metadata={"channel": channel},
        )
        conn.commit()

    return SessionCreateResponse(
        session_id=row["id"],
        session_token=plain_token,
        fsm_state=row["fsm_state"],
        consent_status=row["consent_status"],
        expires_at=row["expires_at"],
    )


def build_session_status(session: Dict[str, Any]) -> SessionStatusResponse:
    """Map an authenticated DB session record to a safe response model."""
    return SessionStatusResponse(
        session_id=session["id"],
        patient_id=session.get("patient_id"),
        consent_status=session["consent_status"],
        consent_granted_at=session.get("consent_granted_at"),
        fsm_state=session["fsm_state"],
        collected_slots=session.get("collected_slots") or {},
        pending_action=sanitize_pending_action(session.get("pending_action")),
        failure_count=session.get("failure_count", 0),
        is_locked_clinical=session.get("is_locked_clinical", False),
        last_checkpoint_seq=session.get("last_checkpoint_seq", 0),
        expires_at=session["expires_at"],
    )


def recover_authorized_session(session: Dict[str, Any]) -> SessionRecoverResponse:
    """Load recent minimal recovery ledger events for an already-authenticated session."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT seq, event_type, input_channel, redacted_summary, error_code, created_at
                FROM recovery_ledger_events
                WHERE session_id = %s
                ORDER BY seq DESC
                LIMIT 20
                """,
                (str(session["id"]),),
            )
            rows = cur.fetchall()

    events = [LedgerEventSummary(**dict(r)) for r in reversed(rows)]
    return SessionRecoverResponse(
        session=build_session_status(session),
        recent_events=events,
    )
