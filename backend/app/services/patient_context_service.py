"""Patient lifecycle context isolation, returning-patient synthetic verification, and family booking state."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import hash_token
from app.schemas.lifecycle import (
    ActivePatientContextSummary,
    ConversationAppointmentSummaryItem,
    ConversationAppointmentSummaryResponse,
    IssuePatientAccessCredentialResponse,
    SwitchPatientContextRequest,
    SwitchPatientContextResponse,
    VerifyReturningPatientResponse,
)
from app.services.availability_service import format_ist_range
from app.services.clinical_safety import is_session_clinically_locked
from app.services.localization import (
    localize_department,
    localize_department_choices,
    localize_relationship,
    localize_template,
    normalize_language_code,
)
from app.services.recovery_ledger import append_ledger_event, record_audit_event

NON_DISCLOSING_VERIFY_MSG = (
    "Unable to verify that synthetic returning-patient code. For your privacy, "
    "we cannot confirm whether a record exists — please speak with hospital reception staff for assistance."
)


def _normalize_access_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def _safe_preserved_slots(collected: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep only non-demographic session flags when isolating drafts between patient contexts."""
    src = collected or {}
    out: Dict[str, Any] = {}
    if src.get("consent_version"):
        out["consent_version"] = src["consent_version"]
    if src.get("dob_format_established"):
        out["dob_format_established"] = True
    return out


def _check_no_unresolved_booking_op(cur: Any, session_id: Any) -> None:
    cur.execute(
        """
        SELECT operation_id, target_patient_id
        FROM verified_actions
        WHERE session_id = %s
          AND action_type = 'book_appointment'
          AND status IN ('intent_persisted', 'executing', 'committed_unverified', 'unknown')
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (str(session_id),),
    )
    unresolved = cur.fetchone()
    if unresolved is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "unresolved_operation_must_reconcile",
                "operation_id": str(unresolved["operation_id"]),
                "message": (
                    "An earlier appointment verification is still pending recovery. "
                    "Please check or reconcile that operation before switching patients or starting another booking."
                ),
            },
        )


def _supersede_pending_confirmations_in_tx(cur: Any, session_id: Any, reason: str = "context_switched") -> bool:
    cur.execute(
        """
        UPDATE verified_actions
        SET status = 'rejected', rejection_reason = %s
        WHERE session_id = %s
          AND status IN ('proposed', 'awaiting_confirmation')
        RETURNING id
        """,
        (reason, str(session_id)),
    )
    return cur.fetchone() is not None


def ensure_default_self_context_in_tx(
    cur: Any,
    *,
    session_row: Dict[str, Any],
) -> Dict[str, Any]:
    """Ensure session has an active context row aligned with session.patient_id."""
    active_id = session_row.get("active_context_id")
    if active_id:
        cur.execute(
            """
            SELECT * FROM session_patient_contexts
            WHERE id = %s AND session_id = %s
            """,
            (str(active_id), str(session_row["id"])),
        )
        existing = cur.fetchone()
        if existing is not None:
            return dict(existing)

    cur.execute(
        """
        SELECT * FROM session_patient_contexts
        WHERE session_id = %s AND is_active = true
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (str(session_row["id"]),),
    )
    active_row = cur.fetchone()
    if active_row is not None:
        cur.execute(
            "UPDATE conversation_sessions SET active_context_id = %s WHERE id = %s",
            (str(active_row["id"]), str(session_row["id"])),
        )
        return dict(active_row)

    pid = session_row.get("patient_id")
    auth_status = "authorized_self" if pid else "pending"
    cur.execute(
        """
        INSERT INTO session_patient_contexts (
            session_id, patient_id, relationship, patient_mode,
            authorization_status, representative_consent_given, draft_slots, is_active
        )
        VALUES (%s, %s, 'self', 'new', %s, false, '{}'::jsonb, true)
        RETURNING *
        """,
        (str(session_row["id"]), str(pid) if pid else None, auth_status),
    )
    created = dict(cur.fetchone())
    cur.execute(
        """
        UPDATE conversation_sessions
        SET active_context_id = %s,
            caller_patient_id = coalesce(caller_patient_id, patient_id)
        WHERE id = %s
        """,
        (str(created["id"]), str(session_row["id"])),
    )
    return created


def build_active_context_summary_in_tx(
    cur: Any,
    session_row: Dict[str, Any],
) -> ActivePatientContextSummary:
    """Return UI-safe summary of the currently active patient context inside a conversation."""
    ctx = ensure_default_self_context_in_tx(cur, session_row=session_row)
    pid = ctx.get("patient_id") or session_row.get("patient_id")
    display_name: Optional[str] = None
    mrn: Optional[str] = None
    if pid:
        cur.execute("SELECT full_name, mrn FROM patients WHERE id = %s", (str(pid),))
        prow = cur.fetchone()
        if prow:
            display_name = prow["full_name"]
            mrn = prow["mrn"]
    elif isinstance(session_row.get("collected_slots"), dict) and session_row["collected_slots"].get("full_name"):
        display_name = str(session_row["collected_slots"]["full_name"])

    slots = session_row.get("collected_slots") or {}
    req_label = None
    if slots.get("specialty"):
        req_label = str(slots["specialty"])
    followup_id = None
    if slots.get("followup_id"):
        try:
            followup_id = UUID(str(slots["followup_id"]))
        except Exception:
            followup_id = None

    return ActivePatientContextSummary(
        context_id=ctx["id"],
        session_id=session_row["id"],
        patient_id=pid,
        caller_patient_id=session_row.get("caller_patient_id"),
        relationship=ctx["relationship"],
        patient_mode=ctx["patient_mode"],
        authorization_status=ctx["authorization_status"],
        representative_consent_given=bool(ctx.get("representative_consent_given")),
        minor_guardian_confirmed=bool(ctx.get("minor_guardian_confirmed")),
        display_name=display_name,
        mrn=mrn,
        active_request_label=req_label,
        active_followup_id=followup_id,
    )


def get_active_context_summary(session: Dict[str, Any]) -> ActivePatientContextSummary:
    """Read or initialize the active patient context summary for an authenticated session."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s", (str(session["id"]),))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
            summary = build_active_context_summary_in_tx(cur, dict(row))
        conn.commit()
    return summary


def issue_patient_access_credential_in_tx(
    conn: Any,
    *,
    patient_id: UUID,
    issued_by_staff_id: Optional[UUID] = None,
    scope: str = "returning_and_representative",
    expires_days: int = 30,
) -> IssuePatientAccessCredentialResponse:
    """Generate and store SHA-256 hashed high-entropy synthetic access code for a verified synthetic patient."""
    raw_hex = secrets.token_hex(8).upper()  # 64-bit random synthetic pass
    formatted = f"CL-{raw_hex[:4]}-{raw_hex[4:8]}-{raw_hex[8:12]}-{raw_hex[12:16]}"
    norm = _normalize_access_code(formatted)
    code_hash = hash_token(norm)
    prefix = formatted[:7]
    expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days)

    with conn.cursor() as cur:
        cur.execute("SELECT id, is_synthetic FROM patients WHERE id = %s", (str(patient_id),))
        prow = cur.fetchone()
        if prow is None or not prow["is_synthetic"]:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "patient_not_found"})

        cur.execute(
            """
            INSERT INTO patient_access_credentials (
                patient_id, credential_code_hash, code_prefix, issued_by_staff_id, scope, expires_at
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, patient_id, code_prefix, scope, expires_at
            """,
            (
                str(patient_id),
                code_hash,
                prefix,
                str(issued_by_staff_id) if issued_by_staff_id else None,
                scope,
                expires_at,
            ),
        )
        row = cur.fetchone()

    record_audit_event(
        conn,
        actor_type="staff" if issued_by_staff_id else "system",
        actor_id=str(issued_by_staff_id or "registration"),
        entity_type="patient_access_credential",
        entity_id=str(row["id"]),
        action="synthetic_access_credential_issued",
        metadata={"patient_id": str(patient_id), "code_prefix": prefix, "scope": scope},
    )
    return IssuePatientAccessCredentialResponse(
        credential_id=row["id"],
        patient_id=row["patient_id"],
        code_prefix=row["code_prefix"],
        access_code=formatted,
        scope=row["scope"],
        expires_at=row["expires_at"],
    )


def revoke_patient_access_credential(
    *,
    credential_id: UUID,
    staff_id: UUID,
    reason: str,
) -> Dict[str, Any]:
    """Revoke synthetic access credential immediately and drop active returning/rep contexts bound to it."""
    clean_reason = " ".join(reason.strip().split())
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE patient_access_credentials
                SET revoked_at = now(), revoked_reason = %s
                WHERE id = %s AND revoked_at IS NULL
                RETURNING id, patient_id
                """,
                (clean_reason, str(credential_id)),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "credential_not_found_or_revoked", "message": "Active credential not found."},
                )

            # Immediately invalidate any active session context relying on this revoked credential
            cur.execute(
                """
                UPDATE session_patient_contexts
                SET authorization_status = 'revoked', is_active = false, updated_at = now()
                WHERE verified_credential_id = %s
                RETURNING session_id
                """,
                (str(credential_id),),
            )
            revoked_sessions = [r["session_id"] for r in cur.fetchall()]
            for sid in revoked_sessions:
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET patient_id = CASE
                            WHEN caller_patient_id IS NOT NULL AND caller_patient_id <> %s THEN caller_patient_id
                            ELSE NULL
                        END,
                        fsm_state = CASE
                            WHEN is_locked_clinical OR fsm_state = 'ESCALATED' THEN fsm_state
                            ELSE 'REGISTERING'
                        END,
                        pending_action = NULL,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (str(row["patient_id"]), str(sid)),
                )
                _supersede_pending_confirmations_in_tx(cur, sid, reason="credential_revoked")

        record_audit_event(
            conn,
            actor_type="staff",
            actor_id=str(staff_id),
            entity_type="patient_access_credential",
            entity_id=str(credential_id),
            action="synthetic_access_credential_revoked",
            reason=clean_reason,
            metadata={"patient_id": str(row["patient_id"]), "affected_sessions": len(revoked_sessions)},
        )
        conn.commit()
    return {"revoked": True, "credential_id": str(credential_id), "affected_sessions": len(revoked_sessions)}


def verify_returning_patient_credential(
    session: Dict[str, Any],
    *,
    access_code: str,
    relationship: str = "self",
    representative_consent_given: Optional[bool] = None,
    minor_guardian_confirmed: Optional[bool] = None,
    preferred_language: str = "en-IN",
) -> VerifyReturningPatientResponse:
    """Verify a high-entropy revocable synthetic access code without enumerating patient records."""
    lang = normalize_language_code(preferred_language)
    norm_code = _normalize_access_code(access_code)
    if len(norm_code) < 8:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "returning_verification_failed", "message": NON_DISCLOSING_VERIFY_MSG},
        )
    code_hash = hash_token(norm_code)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT * FROM conversation_sessions WHERE id = %s FOR UPDATE
                """,
                (str(session["id"]),),
            )
            fresh = cur.fetchone()
            if fresh is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
            if is_session_clinically_locked(fresh):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session is clinically locked."},
                )
            if fresh["consent_status"] != "granted":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "consent_required", "message": "Active consent is required first."},
                )
            _check_no_unresolved_booking_op(cur, fresh["id"])

            cur.execute(
                """
                SELECT * FROM patient_access_credentials
                WHERE credential_code_hash = %s
                FOR UPDATE
                """,
                (code_hash,),
            )
            cred = cur.fetchone()
            now_utc = datetime.now(timezone.utc)
            if cred is None:
                record_audit_event(
                    conn,
                    actor_type="patient_session",
                    actor_id=str(session["id"]),
                    entity_type="patient_access_credential",
                    entity_id="unknown",
                    action="returning_verification_failed",
                    metadata={"reason": "invalid_code"},
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"error": "returning_verification_failed", "message": NON_DISCLOSING_VERIFY_MSG},
                )

            if cred["revoked_at"] is not None or cred["expires_at"] <= now_utc:
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"error": "returning_verification_failed", "message": NON_DISCLOSING_VERIFY_MSG},
                )

            if cred["locked_until"] is not None and cred["locked_until"] > now_utc:
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={"error": "returning_verification_rate_limited", "message": NON_DISCLOSING_VERIFY_MSG},
                )

            # Enforce relationship consent requirements before disclosing existing record
            is_rep = relationship != "self"
            if is_rep:
                if cred["scope"] == "self_only":
                    cur.execute(
                        """
                        UPDATE patient_access_credentials
                        SET failed_attempts = failed_attempts + 1,
                            locked_until = CASE
                                WHEN failed_attempts + 1 >= max_attempts THEN now() + interval '15 minutes'
                                ELSE locked_until
                            END
                        WHERE id = %s
                        """,
                        (str(cred["id"]),),
                    )
                    conn.commit()
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "representative_not_permitted", "message": NON_DISCLOSING_VERIFY_MSG},
                    )
                if representative_consent_given is not True:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "error": "representative_consent_required",
                            "message": "Explicit permission from or for the family member is required before accessing their record.",
                        },
                    )
                if relationship == "child" and minor_guardian_confirmed is not True:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "error": "guardian_confirmation_required",
                            "message": "Parent or guardian authorization is required for booking on behalf of a child.",
                        },
                    )

            cur.execute(
                """
                UPDATE patient_access_credentials
                SET failed_attempts = 0, locked_until = NULL, last_used_at = now()
                WHERE id = %s
                """,
                (str(cred["id"]),),
            )
            _supersede_pending_confirmations_in_tx(cur, fresh["id"], reason="returning_context_activated")
            cur.execute(
                "UPDATE session_patient_contexts SET is_active = false, updated_at = now() WHERE session_id = %s AND is_active = true",
                (str(fresh["id"]),),
            )
            auth_status = (
                "authorized_guardian"
                if (relationship == "child" and minor_guardian_confirmed)
                else ("authorized_representative" if is_rep else "authorized_returning")
            )
            cur.execute(
                """
                INSERT INTO session_patient_contexts (
                    session_id, patient_id, relationship, patient_mode, authorization_status,
                    representative_consent_given, representative_consent_at, minor_guardian_confirmed,
                    verified_credential_id, draft_slots, is_active
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, '{}'::jsonb, true)
                RETURNING *
                """,
                (
                    str(fresh["id"]),
                    str(cred["patient_id"]),
                    relationship,
                    "authorized_family" if is_rep else "returning",
                    auth_status,
                    bool(representative_consent_given),
                    now_utc if representative_consent_given else None,
                    bool(minor_guardian_confirmed),
                    str(cred["id"]),
                ),
            )
            new_ctx = dict(cur.fetchone())
            clean_slots = _safe_preserved_slots(fresh.get("collected_slots"))
            caller_pid = fresh.get("caller_patient_id") or (cred["patient_id"] if relationship == "self" else None)

            cur.execute(
                """
                UPDATE conversation_sessions
                SET patient_id = %s,
                    caller_patient_id = coalesce(caller_patient_id, %s),
                    active_context_id = %s,
                    fsm_state = 'SLOT_SELECTION',
                    collected_slots = %s::jsonb,
                    pending_action = NULL,
                    conversation_closed = false,
                    updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (
                    str(cred["patient_id"]),
                    str(caller_pid) if caller_pid else None,
                    str(new_ctx["id"]),
                    json.dumps(clean_slots),
                    str(fresh["id"]),
                ),
            )
            updated_sess = dict(cur.fetchone())
            summary = build_active_context_summary_in_tx(cur, updated_sess)

        append_ledger_event(
            conn,
            session_id=fresh["id"],
            event_type="returning_patient_verified",
            input_channel="system",
            redacted_summary=f"Authorized returning patient context ({relationship}) activated cleanly.",
        )
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(fresh["id"]),
            entity_type="patient",
            entity_id=str(cred["patient_id"]),
            action="returning_patient_authorized",
            metadata={"relationship": relationship, "credential_id": str(cred["id"])},
        )
        conn.commit()

    appts = list_session_verified_appointments(session).appointments
    from app.services.followup_service import list_patient_followups_for_authorized_patient

    followups = list_patient_followups_for_authorized_patient(patient_id=summary.patient_id)
    dept_choices = localize_department_choices(lang)
    msg = (
        localize_template(
            lang,
            "returning_verified",
            patient_name=summary.display_name or "",
            departments=dept_choices,
        )
        or f"Verified access for {summary.display_name}. Would you like a new appointment or follow-up? Available departments: {dept_choices}."
    )
    return VerifyReturningPatientResponse(
        verified=True,
        active_context=summary,
        fsm_state="SLOT_SELECTION",
        workflow_stage="DEPARTMENT_SELECTION",
        appointments=appts,
        followups=followups,
        message=msg,
    )


def switch_patient_context(
    session: Dict[str, Any],
    req: SwitchPatientContextRequest,
) -> SwitchPatientContextResponse:
    """Safely switch active patient context within one conversation without leaking drafts or stale tokens."""
    lang = normalize_language_code(req.preferred_language)
    if req.mode == "returning_patient":
        if not req.access_code:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "access_code_required", "message": "Synthetic returning access code is required."},
            )
        ver = verify_returning_patient_credential(
            session,
            access_code=req.access_code,
            relationship=req.relationship,
            representative_consent_given=req.representative_consent_given,
            minor_guardian_confirmed=req.minor_guardian_confirmed,
            preferred_language=lang,
        )
        return SwitchPatientContextResponse(
            active_context=ver.active_context,
            fsm_state=ver.fsm_state,
            workflow_stage=ver.workflow_stage,
            collected_fields={},
            pending_confirmation_cleared=True,
            message=ver.message,
        )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s FOR UPDATE", (str(session["id"]),))
            fresh = cur.fetchone()
            if fresh is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "session_not_found"})
            if is_session_clinically_locked(fresh):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Clinical safety lock remains active across patient switching."},
                )
            if fresh["consent_status"] != "granted":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "consent_required", "message": "Grant session consent before switching or adding patients."},
                )
            _check_no_unresolved_booking_op(cur, fresh["id"])

            cleared = _supersede_pending_confirmations_in_tx(cur, fresh["id"], reason="context_switched")
            clean_slots = _safe_preserved_slots(fresh.get("collected_slots"))
            now_utc = datetime.now(timezone.utc)

            if req.mode == "self_new_booking":
                self_pid = fresh.get("caller_patient_id") or fresh.get("patient_id")
                if not self_pid:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "caller_registration_required", "message": "Register or verify your patient profile first."},
                    )
                cur.execute(
                    "UPDATE session_patient_contexts SET is_active = false, updated_at = now() WHERE session_id = %s AND is_active = true",
                    (str(fresh["id"]),),
                )
                cur.execute(
                    """
                    INSERT INTO session_patient_contexts (
                        session_id, patient_id, relationship, patient_mode,
                        authorization_status, draft_slots, is_active
                    )
                    VALUES (%s, %s, 'self', 'returning', 'authorized_self', '{}'::jsonb, true)
                    RETURNING *
                    """,
                    (str(fresh["id"]), str(self_pid)),
                )
                new_ctx = dict(cur.fetchone())
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET patient_id = %s,
                        caller_patient_id = coalesce(caller_patient_id, %s),
                        active_context_id = %s,
                        fsm_state = 'SLOT_SELECTION',
                        collected_slots = %s::jsonb,
                        pending_action = NULL,
                        conversation_closed = false,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING *
                    """,
                    (str(self_pid), str(self_pid), str(new_ctx["id"]), json.dumps(clean_slots), str(fresh["id"])),
                )
                updated_sess = dict(cur.fetchone())
                summary = build_active_context_summary_in_tx(cur, updated_sess)
                append_ledger_event(
                    conn,
                    session_id=fresh["id"],
                    event_type="patient_context_switched",
                    input_channel="system",
                    redacted_summary="Started new appointment context for verified caller.",
                )
                conn.commit()
                dept_choices = localize_department_choices(lang)
                msg = (
                    localize_template(lang, "self_next_booking", departments=dept_choices)
                    or f"Certainly! I'll keep your existing profile — which department would you like to book ({dept_choices})?"
                )
                return SwitchPatientContextResponse(
                    active_context=summary,
                    fsm_state="SLOT_SELECTION",
                    workflow_stage="DEPARTMENT_SELECTION",
                    collected_fields={},
                    pending_confirmation_cleared=True,
                    message=msg,
                )

            # mode == "new_family_member"
            if req.relationship == "self":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": "invalid_family_relationship", "message": "Select a family member relationship."},
                )
            if req.representative_consent_given is not True:
                cur.execute(
                    "UPDATE session_patient_contexts SET is_active = false, updated_at = now() WHERE session_id = %s AND is_active = true",
                    (str(fresh["id"]),),
                )
                cur.execute(
                    """
                    INSERT INTO session_patient_contexts (
                        session_id, patient_id, relationship, patient_mode,
                        authorization_status, representative_consent_given, draft_slots, is_active
                    )
                    VALUES (%s, NULL, %s, 'new', 'declined', false, '{}'::jsonb, true)
                    RETURNING *
                    """,
                    (str(fresh["id"]), req.relationship),
                )
                dec_ctx = dict(cur.fetchone())
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET caller_patient_id = coalesce(caller_patient_id, patient_id),
                        patient_id = NULL,
                        active_context_id = %s,
                        fsm_state = 'REGISTERING',
                        collected_slots = %s::jsonb,
                        pending_action = NULL,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING *
                    """,
                    (str(dec_ctx["id"]), json.dumps(clean_slots), str(fresh["id"])),
                )
                updated_sess = dict(cur.fetchone())
                summary = build_active_context_summary_in_tx(cur, updated_sess)
                conn.commit()
                msg = (
                    localize_template(lang, "rep_consent_required", relationship=localize_relationship(req.relationship, lang))
                    or "Permission on behalf of your family member is required before registering or booking for them."
                )
                return SwitchPatientContextResponse(
                    active_context=summary,
                    fsm_state="REGISTERING",
                    workflow_stage="REGISTRATION",
                    collected_fields={},
                    pending_confirmation_cleared=cleared,
                    message=msg,
                )

            if req.relationship == "child" and req.minor_guardian_confirmed is not True:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error": "guardian_confirmation_required",
                        "message": "Parent or legal guardian authorization is required for synthetic child registration.",
                    },
                )

            auth_status = "authorized_guardian" if req.relationship == "child" else "authorized_representative"
            cur.execute(
                "UPDATE session_patient_contexts SET is_active = false, updated_at = now() WHERE session_id = %s AND is_active = true",
                (str(fresh["id"]),),
            )
            cur.execute(
                """
                INSERT INTO session_patient_contexts (
                    session_id, patient_id, relationship, patient_mode, authorization_status,
                    representative_consent_given, representative_consent_at, minor_guardian_confirmed,
                    draft_slots, is_active
                )
                VALUES (%s, NULL, %s, 'new', %s, true, %s, %s, '{}'::jsonb, true)
                RETURNING *
                """,
                (
                    str(fresh["id"]),
                    req.relationship,
                    auth_status,
                    now_utc,
                    bool(req.minor_guardian_confirmed),
                ),
            )
            new_ctx = dict(cur.fetchone())
            clean_slots["dob_format_established"] = True
            cur.execute(
                """
                UPDATE conversation_sessions
                SET caller_patient_id = coalesce(caller_patient_id, patient_id),
                    patient_id = NULL,
                    active_context_id = %s,
                    fsm_state = 'REGISTERING',
                    collected_slots = %s::jsonb,
                    pending_action = NULL,
                    conversation_closed = false,
                    updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (str(new_ctx["id"]), json.dumps(clean_slots), str(fresh["id"])),
            )
            updated_sess = dict(cur.fetchone())
            summary = build_active_context_summary_in_tx(cur, updated_sess)

        append_ledger_event(
            conn,
            session_id=fresh["id"],
            event_type="family_context_started",
            input_channel="system",
            redacted_summary=f"Isolated family booking context started ({req.relationship}).",
        )
        conn.commit()

    msg = (
        localize_template(lang, "family_reg_prompt", relationship=localize_relationship(req.relationship, lang))
        or f"Certainly! Please provide the full name, date of birth (DD-MM-YYYY), and 10-digit mobile number for your {req.relationship}."
    )
    return SwitchPatientContextResponse(
        active_context=summary,
        fsm_state="REGISTERING",
        workflow_stage="REGISTRATION",
        collected_fields={},
        pending_confirmation_cleared=True,
        message=msg,
    )


def list_session_verified_appointments(session: Dict[str, Any]) -> ConversationAppointmentSummaryResponse:
    """List separately verified appointments strictly within the session's authorized patient scope."""
    sid = str(session["id"])
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT patient_id
                FROM session_patient_contexts
                WHERE session_id = %s
                  AND patient_id IS NOT NULL
                  AND authorization_status IN (
                      'authorized_self',
                      'authorized_representative',
                      'authorized_guardian',
                      'authorized_returning'
                  )
                """,
                (sid,),
            )
            authorized_pids = [str(r["patient_id"]) for r in cur.fetchall()]
            active_pid = str(session["patient_id"]) if session.get("patient_id") else None
            if active_pid and active_pid not in authorized_pids:
                authorized_pids.append(active_pid)

            if not authorized_pids:
                return ConversationAppointmentSummaryResponse(
                    session_id=session["id"],
                    active_patient_id=session.get("patient_id"),
                    caller_patient_id=session.get("caller_patient_id"),
                    total_verified=0,
                    appointments=[],
                )

            cur.execute(
                """
                SELECT a.id, a.operation_id, a.patient_id, a.provider_id, a.clinic_id,
                       a.specialty, a.slot_start, a.slot_end, a.status, a.attendance_status,
                       a.followup_id,
                       p.full_name AS patient_name,
                       pr.full_name AS provider_name,
                       c.name AS clinic_name,
                       coalesce(ctx.relationship, 'self') AS relationship
                FROM appointments a
                JOIN patients p ON p.id = a.patient_id
                JOIN providers pr ON pr.id = a.provider_id
                JOIN clinics c ON c.id = a.clinic_id
                LEFT JOIN session_patient_contexts ctx ON ctx.id = a.source_context_id
                WHERE (a.source_session_id = %s OR a.patient_id = ANY(%s::uuid[]))
                  AND a.patient_id = ANY(%s::uuid[])
                  AND a.status IN ('confirmed', 'checked_in', 'completed')
                ORDER BY a.created_at DESC
                LIMIT 25
                """,
                (sid, authorized_pids, authorized_pids),
            )
            rows = cur.fetchall()

    items: List[ConversationAppointmentSummaryItem] = []
    for r in rows:
        start_utc = r["slot_start"].astimezone(timezone.utc)
        end_utc = r["slot_end"].astimezone(timezone.utc)
        start_ist, _, label_ist = format_ist_range(start_utc, end_utc)
        items.append(
            ConversationAppointmentSummaryItem(
                appointment_id=r["id"],
                operation_id=r["operation_id"],
                patient_id=r["patient_id"],
                patient_name=r["patient_name"],
                relationship=r["relationship"],
                provider_id=r["provider_id"],
                provider_name=r["provider_name"],
                specialty=r["specialty"],
                clinic_id=r["clinic_id"],
                clinic_name=r["clinic_name"],
                slot_start_utc=start_utc,
                slot_end_utc=end_utc,
                slot_start_ist=start_ist,
                slot_label_ist=label_ist,
                status=r["status"],
                attendance_status=r.get("attendance_status") or "scheduled",
                followup_id=r.get("followup_id"),
                verified_post_commit=True,
            )
        )

    return ConversationAppointmentSummaryResponse(
        session_id=session["id"],
        active_patient_id=session.get("patient_id"),
        caller_patient_id=session.get("caller_patient_id"),
        total_verified=len(items),
        appointments=items,
    )
