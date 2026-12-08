"""Persistent Recovery Ledger and minimal audit trail helpers."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional
from uuid import UUID

import psycopg


def sha256_text(value: str) -> str:
    """Return SHA-256 hex digest without storing raw input text."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def append_ledger_event(
    conn: psycopg.Connection,
    *,
    session_id: UUID | str,
    event_type: str,
    input_channel: str = "system",
    redacted_summary: Optional[str] = None,
    checkpoint_snapshot: Optional[Dict[str, Any]] = None,
    nlu_intent_payload: Optional[Dict[str, Any]] = None,
    error_code: Optional[str] = None,
    transcript_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Atomically increment session checkpoint sequence and append a ledger event."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE conversation_sessions
            SET last_checkpoint_seq = last_checkpoint_seq + 1,
                updated_at = now()
            WHERE id = %s
            RETURNING last_checkpoint_seq, fsm_state, consent_status, patient_id, is_locked_clinical
            """,
            (str(session_id),),
        )
        sess_row = cur.fetchone()
        if sess_row is None:
            raise RuntimeError(f"Session {session_id} not found while appending ledger event.")

        seq = sess_row["last_checkpoint_seq"]
        snapshot = checkpoint_snapshot or {
            "fsm_state": sess_row["fsm_state"],
            "consent_status": sess_row["consent_status"],
            "patient_id": str(sess_row["patient_id"]) if sess_row["patient_id"] else None,
            "is_locked_clinical": sess_row["is_locked_clinical"],
            "seq": seq,
        }

        cur.execute(
            """
            INSERT INTO recovery_ledger_events (
                session_id, seq, event_type, input_channel,
                transcript_sha256, redacted_summary, nlu_intent_payload,
                checkpoint_snapshot, error_code
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
            RETURNING id, seq, event_type, input_channel, redacted_summary, error_code, created_at
            """,
            (
                str(session_id),
                seq,
                event_type,
                input_channel,
                transcript_sha256,
                redacted_summary,
                json.dumps(nlu_intent_payload) if nlu_intent_payload is not None else None,
                json.dumps(snapshot, default=str),
                error_code,
            ),
        )
        return dict(cur.fetchone())


def record_audit_event(
    conn: psycopg.Connection,
    *,
    actor_type: str,
    actor_id: str,
    entity_type: str,
    entity_id: str,
    action: str,
    metadata: Optional[Dict[str, Any]] = None,
    previous_state: Optional[str] = None,
    new_state: Optional[str] = None,
    reason: Optional[str] = None,
    operation_id: Optional[UUID | str] = None,
    ticket_id: Optional[UUID | str] = None,
    clinic_id: Optional[UUID | str] = None,
) -> None:
    """Persist minimal accountability event (no raw transcripts, secrets, or excess PII)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO audit_events (
                actor_type, actor_id, entity_type, entity_id, action, metadata,
                previous_state, new_state, reason, operation_id, ticket_id, clinic_id
            )
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s)
            """,
            (
                actor_type,
                actor_id,
                entity_type,
                entity_id,
                action,
                json.dumps(metadata or {}, default=str),
                previous_state,
                new_state,
                reason,
                str(operation_id) if operation_id else None,
                str(ticket_id) if ticket_id else None,
                str(clinic_id) if clinic_id else None,
            ),
        )


def sanitize_pending_action(pending_action: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Strip any sensitive hash fields from pending_action before returning to clients."""
    if not pending_action:
        return None
    return {
        k: v
        for k, v in pending_action.items()
        if "token" not in k.lower() and "secret" not in k.lower() and "hash" not in k.lower()
    }
