"""Consent management and verified synthetic patient registration services."""

from __future__ import annotations

import json
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

import psycopg
from fastapi import HTTPException, status

from app.core.database import get_db_connection
from app.core.security import (
    canonical_request_hash,
    generate_confirmation_token,
    hash_token,
    verify_token_hash,
)
from app.schemas.patients import (
    NormalizedPatientSummary,
    PatientRegisterConfirmRequest,
    PatientRegisterConfirmResponse,
    PatientRegisterProposeRequest,
    PatientRegisterProposeResponse,
)
from app.schemas.sessions import ConsentActionRequest, ConsentActionResponse
from app.services.clinical_safety import is_session_clinically_locked
from app.services.recovery_ledger import append_ledger_event, record_audit_event

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
E164_PATTERN = re.compile(r"^\+[1-9]\d{9,14}$")
CONFIRMATION_TTL_MINUTES = 15


def _is_name_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat.startswith(("L", "M")) or ch in " -'."


def normalize_full_name(raw_name: str) -> str:
    """Normalize whitespace and validate synthetic patient full name (supports Unicode letters & marks)."""
    cleaned = " ".join(raw_name.strip().split())
    if (
        len(cleaned) < 2
        or len(cleaned) > 120
        or not unicodedata.category(cleaned[0]).startswith("L")
        or not all(_is_name_char(ch) for ch in cleaned)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "invalid_full_name",
                "message": "Full name must contain 2-120 alphabetic characters (spaces, hyphens, apostrophes allowed).",
            },
        )
    return cleaned


def validate_dob(dob_val: date) -> date:
    """Reject future or implausible dates of birth."""
    today = datetime.now(timezone.utc).date()
    if dob_val > today or dob_val < date(1900, 1, 1):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "error": "invalid_dob",
                "message": "Date of birth must be between 1900-01-01 and today.",
            },
        )
    return dob_val


def normalize_synthetic_phone(raw_phone: str) -> str:
    """Normalize phone into E.164 format, supporting Indian 10-digit, 0-prefix, 91, and +91 formats.

    Rejects invalid, incomplete, or extra-digit numbers without silently truncating or guessing.
    """
    cleaned = raw_phone.strip()
    # Strip trailing sentence punctuation produced by voice transcription (e.g. "9900007722.")
    cleaned = re.sub(r"[.,!?]+$", "", cleaned).strip()
    stripped = re.sub(r"[\s\-().]", "", cleaned)
    had_international_prefix = stripped.startswith("+") or stripped.startswith("00")
    if stripped.startswith("00"):
        stripped = f"+{stripped[2:]}"
    if stripped.startswith("+910") and len(stripped) == 14:
        stripped = f"+91{stripped[4:]}"

    invalid_detail = {
        "error": "invalid_phone",
        "message": "Please provide a valid 10-digit or +91 Indian contact number (for example: 9900007722 or +91 99000 07722).",
    }

    if had_international_prefix:
        if stripped.startswith("+91"):
            if not re.fullmatch(r"\+91[6-9]\d{9}", stripped):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=invalid_detail,
                )
        elif stripped.startswith("+1"):
            if not re.fullmatch(r"\+1\d{10}", stripped):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=invalid_detail,
                )
        elif not E164_PATTERN.match(stripped):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=invalid_detail,
            )
    else:
        if re.fullmatch(r"0[6-9]\d{9}", stripped):
            stripped = f"+91{stripped[1:]}"
        elif re.fullmatch(r"91[6-9]\d{9}", stripped):
            stripped = f"+{stripped}"
        elif re.fullmatch(r"555\d{7}", stripped):
            # Preserve synthetic US 555 test range
            stripped = f"+1{stripped}"
        elif re.fullmatch(r"[6-9]\d{9}", stripped):
            stripped = f"+91{stripped}"
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=invalid_detail,
            )

    if not E164_PATTERN.match(stripped):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=invalid_detail,
        )
    return stripped


def normalize_email(raw_email: Optional[str]) -> Optional[str]:
    """Validate optional email address."""
    if raw_email is None or not raw_email.strip():
        return None
    cleaned = raw_email.strip().lower()
    if not EMAIL_PATTERN.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"error": "invalid_email", "message": "Email address format is invalid."},
        )
    return cleaned


def record_patient_consent(
    session: Dict[str, Any],
    req: ConsentActionRequest,
    *,
    target_fsm_override: Optional[str] = None,
) -> ConsentActionResponse:
    """Persist explicit consent grant, decline, or withdrawal for an authorized session."""
    if is_session_clinically_locked(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )

    now_utc = datetime.now(timezone.utc)
    if req.action == "grant":
        new_consent_status = "granted"
        granted_at = now_utc
        new_fsm = target_fsm_override or (
            "IDENTIFYING" if not session.get("patient_id") else "SLOT_SELECTION"
        )
        msg = "Explicit consent recorded. You may proceed with synthetic registration or booking."
        event_type = "consent_granted"
    else:
        new_consent_status = "declined"
        granted_at = None
        new_fsm = "CONSENT"
        msg = (
            "Consent declined or withdrawn. No demographic registration or booking will proceed."
        )
        event_type = "consent_withdrawn" if req.action == "withdraw" else "consent_declined"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT fsm_state, is_locked_clinical
                FROM conversation_sessions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(session["id"]),),
            )
            fresh_sess = cur.fetchone()
            if fresh_sess is None or is_session_clinically_locked(fresh_sess):
                conn.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
                )

            cur.execute(
                """
                UPDATE conversation_sessions
                SET consent_status = %s,
                    consent_granted_at = %s,
                    fsm_state = %s,
                    pending_action = CASE WHEN %s = 'declined' THEN NULL ELSE pending_action END,
                    collected_slots = jsonb_set(
                        coalesce(collected_slots, '{}'::jsonb),
                        '{consent_version}',
                        to_jsonb(%s::text),
                        true
                    ),
                    updated_at = now()
                WHERE id = %s
                  AND NOT is_locked_clinical
                  AND fsm_state <> 'ESCALATED'
                """,
                (
                    new_consent_status,
                    granted_at,
                    new_fsm,
                    new_consent_status,
                    req.consent_version,
                    str(session["id"]),
                ),
            )
            if new_consent_status == "declined":
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'rejected',
                        rejection_reason = %s
                    WHERE session_id = %s
                      AND status = 'awaiting_confirmation'
                    """,
                    (event_type, str(session["id"])),
                )

        append_ledger_event(
            conn,
            session_id=session["id"],
            event_type=event_type,
            input_channel="system",
            redacted_summary=f"Consent action '{req.action}' recorded (version={req.consent_version}).",
        )
        record_audit_event(
            conn,
            actor_type="patient_session",
            actor_id=str(session["id"]),
            entity_type="conversation_session",
            entity_id=str(session["id"]),
            action=event_type,
            metadata={"consent_version": req.consent_version},
        )
        conn.commit()

    return ConsentActionResponse(
        session_id=session["id"],
        consent_status=new_consent_status,
        consent_granted_at=granted_at,
        fsm_state=new_fsm,
        message=msg,
    )


def propose_patient_registration(
    session: Dict[str, Any],
    req: PatientRegisterProposeRequest,
) -> PatientRegisterProposeResponse:
    """Validate synthetic patient registration details and issue single-use confirmation token."""
    if is_session_clinically_locked(session):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
        )
    if session.get("consent_status") != "granted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "consent_required",
                "message": "Explicit patient consent must be granted before registration.",
            },
        )

    full_name = normalize_full_name(req.full_name)
    dob = validate_dob(req.dob)
    phone_e164 = normalize_synthetic_phone(req.phone)
    email = normalize_email(req.email)

    operation_id = uuid4()
    conf_token = generate_confirmation_token()
    conf_hash = hash_token(conf_token)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

    normalized_payload = {
        "full_name": full_name,
        "full_name_normalized": full_name.lower(),
        "dob": dob.isoformat(),
        "phone_e164": phone_e164,
        "email": email,
        "preferred_channel": req.preferred_channel,
        "consent_version": (session.get("collected_slots") or {}).get("consent_version", "synthetic-v1"),
        "is_synthetic": True,
        "expires_at": expires_at.isoformat(),
    }

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT active_context_id FROM conversation_sessions WHERE id = %s",
                (str(session["id"]),),
            )
            ctx_lookup = cur.fetchone()
            active_ctx_id = ctx_lookup["active_context_id"] if ctx_lookup else session.get("active_context_id")
            if active_ctx_id:
                cur.execute(
                    "SELECT authorization_status FROM session_patient_contexts WHERE id = %s",
                    (str(active_ctx_id),),
                )
                ctx_state = cur.fetchone()
                if ctx_state and ctx_state["authorization_status"] in {"declined", "revoked"}:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "error": "representative_consent_required",
                            "message": "Family representative consent is required before registering on their behalf.",
                        },
                    )
            # Supersede any prior unconfirmed registration proposals for this session
            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'rejected', rejection_reason = 'superseded'
                WHERE session_id = %s
                  AND action_type = 'register_patient'
                  AND status = 'awaiting_confirmation'
                """,
                (str(session["id"]),),
            )
            cur.execute(
                """
                INSERT INTO verified_actions (
                    operation_id, session_id, action_type, proposed_payload,
                    normalized_payload, status, confirmation_token_hash, patient_context_id
                )
                VALUES (%s, %s, 'register_patient', %s::jsonb, %s::jsonb, 'awaiting_confirmation', %s, %s)
                """,
                (
                    str(operation_id),
                    str(session["id"]),
                    json.dumps(req.model_dump(mode="json")),
                    json.dumps(normalized_payload),
                    conf_hash,
                    str(active_ctx_id) if active_ctx_id else None,
                ),
            )
            pending_summary = {
                "operation_id": str(operation_id),
                "action_type": "register_patient",
                "expires_at": expires_at.isoformat(),
            }
            cur.execute(
                """
                UPDATE conversation_sessions
                SET fsm_state = 'CONFIRMING_REGISTRATION',
                    pending_action = %s::jsonb,
                    updated_at = now()
                WHERE id = %s
                """,
                (json.dumps(pending_summary), str(session["id"])),
            )

        append_ledger_event(
            conn,
            session_id=session["id"],
            event_type="registration_proposed",
            input_channel=req.preferred_channel,
            redacted_summary="Synthetic registration validated; awaiting explicit confirmation.",
        )
        conn.commit()

    summary = NormalizedPatientSummary(
        full_name=full_name,
        dob=dob,
        phone_e164=phone_e164,
        email=email,
        preferred_channel=req.preferred_channel,
        is_synthetic=True,
    )
    return PatientRegisterProposeResponse(
        operation_id=operation_id,
        status="awaiting_confirmation",
        confirmation_token=conf_token,
        expires_at=expires_at,
        patient_summary=summary,
        confirmation_prompt=(
            f"Please confirm synthetic registration for {full_name} "
            f"(DOB {dob.strftime('%d-%m-%Y')}, contact {phone_e164})."
        ),
    )


def confirm_patient_registration(
    session: Dict[str, Any],
    req: PatientRegisterConfirmRequest,
    idempotency_key: str,
) -> PatientRegisterConfirmResponse:
    """Confirm or reject a pending synthetic patient registration atomically."""
    if not idempotency_key or len(idempotency_key.strip()) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "missing_idempotency_key", "message": "Idempotency-Key header is required."},
        )

    scoped_idem_key = f"reg:{session['id']}:{idempotency_key.strip()}"
    req_hash = canonical_request_hash(
        {
            "endpoint": "patients/register/confirm",
            "session_id": str(session["id"]),
            "confirmation_token": req.confirmation_token,
            "decision": req.decision,
        }
    )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # 1. Check session-bound idempotency cache
            cur.execute(
                """
                SELECT request_hash, response_status, response_body
                FROM idempotency_keys
                WHERE key = %s AND expires_at > now()
                """,
                (scoped_idem_key,),
            )
            cached = cur.fetchone()
            if cached is not None:
                if cached["request_hash"] != req_hash:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "idempotency_payload_mismatch",
                            "message": "Idempotency-Key was already used with a different payload.",
                        },
                    )
                return PatientRegisterConfirmResponse(**cached["response_body"])

            # 2. Re-verify session consent & clinical lock inside transaction
            cur.execute(
                """
                SELECT id, patient_id, caller_patient_id, active_context_id, consent_status,
                       consent_granted_at, is_locked_clinical, fsm_state
                FROM conversation_sessions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(session["id"]),),
            )
            fresh_sess = cur.fetchone()
            if fresh_sess is None or is_session_clinically_locked(fresh_sess):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"error": "clinical_lock_active", "message": "Session is locked for clinical escalation."},
                )
            if fresh_sess["consent_status"] != "granted":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "consent_required", "message": "Active patient consent is required."},
                )

            # 3. Validate confirmation token for this session & patient context
            conf_hash = hash_token(req.confirmation_token)
            cur.execute(
                """
                SELECT id, operation_id, normalized_payload, status, confirmation_token_hash, patient_context_id
                FROM verified_actions
                WHERE session_id = %s
                  AND action_type = 'register_patient'
                  AND confirmation_token_hash = %s
                FOR UPDATE
                """,
                (str(session["id"]), conf_hash),
            )
            action = cur.fetchone()
            if action is None or not verify_token_hash(req.confirmation_token, action["confirmation_token_hash"]):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": "invalid_confirmation_token", "message": "Invalid registration confirmation token."},
                )
            if (
                action.get("patient_context_id")
                and fresh_sess.get("active_context_id")
                and str(action["patient_context_id"]) != str(fresh_sess["active_context_id"])
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "stale_patient_context_token",
                        "message": "This confirmation belongs to a different patient context. Please confirm for the active patient.",
                    },
                )

            if action["status"] != "awaiting_confirmation":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "error": "confirmation_token_already_consumed",
                        "message": f"Registration proposal is already in '{action['status']}' state.",
                    },
                )

            payload = action["normalized_payload"]
            expires_at = datetime.fromisoformat(payload["expires_at"])
            if expires_at <= datetime.now(timezone.utc):
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'rejected', rejection_reason = 'confirmation_expired'
                    WHERE id = %s
                    """,
                    (str(action["id"]),),
                )
                conn.commit()
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail={"error": "confirmation_expired", "message": "Registration confirmation token expired."},
                )

            if req.decision == "reject":
                cur.execute(
                    """
                    UPDATE verified_actions
                    SET status = 'rejected', rejection_reason = 'patient_declined', idempotency_key = %s
                    WHERE id = %s
                    """,
                    (scoped_idem_key, str(action["id"])),
                )
                cur.execute(
                    """
                    UPDATE conversation_sessions
                    SET fsm_state = 'REGISTERING', pending_action = NULL, updated_at = now()
                    WHERE id = %s
                      AND NOT is_locked_clinical
                      AND fsm_state <> 'ESCALATED'
                    """,
                    (str(session["id"]),),
                )
                resp_obj = PatientRegisterConfirmResponse(
                    operation_id=action["operation_id"],
                    status="rejected",
                    consent_given=True,
                    is_synthetic=True,
                    message="Registration cancelled before saving. You may submit updated details.",
                )
                cur.execute(
                    """
                    INSERT INTO idempotency_keys (key, endpoint, request_hash, operation_id, response_status, response_body, expires_at)
                    VALUES (%s, %s, %s, %s, 200, %s::jsonb, now() + interval '24 hours')
                    """,
                    (
                        scoped_idem_key,
                        "patients/register/confirm",
                        req_hash,
                        str(action["operation_id"]),
                        json.dumps(resp_obj.model_dump(mode="json")),
                    ),
                )
                append_ledger_event(
                    conn,
                    session_id=session["id"],
                    event_type="registration_rejected",
                    redacted_summary="Patient declined registration confirmation; zero records created.",
                )
                conn.commit()
                return resp_obj

            # 4. Anti-enumeration duplicate protection + synthetic insert
            cur.execute(
                """
                SELECT id, mrn
                FROM patients
                WHERE full_name_normalized = %s AND dob = %s AND phone_e164 = %s
                """,
                (payload["full_name_normalized"], payload["dob"], payload["phone_e164"]),
            )
            existing_patient = cur.fetchone()

            if existing_patient is not None:
                # Only allow if THIS SAME authenticated session already owns/linked this patient record
                if fresh_sess["patient_id"] == existing_patient["id"]:
                    patient_id = existing_patient["id"]
                    mrn = existing_patient["mrn"]
                else:
                    # Security invariant: prevent duplicate record AND never disclose existing patient details
                    cur.execute(
                        """
                        UPDATE verified_actions
                        SET status = 'rejected', rejection_reason = 'duplicate_identity_protected'
                        WHERE id = %s
                        """,
                        (str(action["id"]),),
                    )
                    cur.execute(
                        """
                        UPDATE conversation_sessions
                        SET fsm_state = CASE
                                WHEN patient_id IS NULL THEN 'REGISTERING'
                                ELSE fsm_state
                            END,
                            pending_action = NULL,
                            updated_at = now()
                        WHERE id = %s
                          AND NOT is_locked_clinical
                          AND fsm_state <> 'ESCALATED'
                        """,
                        (str(session["id"]),),
                    )
                    record_audit_event(
                        conn,
                        actor_type="patient_session",
                        actor_id=str(session["id"]),
                        entity_type="verified_action",
                        entity_id=str(action["operation_id"]),
                        action="duplicate_registration_blocked",
                        metadata={"reason": "matching_identity_not_exposed"},
                    )
                    conn.commit()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "duplicate_identity_protected",
                            "message": (
                                "A matching patient profile already exists. For your privacy, "
                                "existing records cannot be accessed without staff verification."
                            ),
                        },
                    )
            else:
                mrn = f"SYN-{secrets.token_hex(4).upper()}"
                consent_ts = fresh_sess["consent_granted_at"] or datetime.now(timezone.utc)
                try:
                    cur.execute(
                        """
                        INSERT INTO patients (
                            mrn, full_name, full_name_normalized, dob, phone_e164, email,
                            preferred_channel, consent_given, consent_timestamp, consent_version, is_synthetic
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, true, %s, %s, true)
                        RETURNING id, mrn
                        """,
                        (
                            mrn,
                            payload["full_name"],
                            payload["full_name_normalized"],
                            payload["dob"],
                            payload["phone_e164"],
                            payload.get("email"),
                            payload["preferred_channel"],
                            consent_ts,
                            payload.get("consent_version", "synthetic-v1"),
                        ),
                    )
                    inserted = cur.fetchone()
                    patient_id = inserted["id"]
                    mrn = inserted["mrn"]
                except psycopg.errors.UniqueViolation as exc:
                    conn.rollback()
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "error": "duplicate_identity_protected",
                            "message": "A matching patient profile already exists; please verify with staff.",
                        },
                    ) from exc

            cur.execute(
                """
                UPDATE conversation_sessions
                SET patient_id = %s,
                    caller_patient_id = coalesce(caller_patient_id, %s),
                    fsm_state = 'SLOT_SELECTION',
                    pending_action = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (str(patient_id), str(patient_id), str(session["id"])),
            )
            active_ctx_id = fresh_sess.get("active_context_id")
            if active_ctx_id:
                cur.execute(
                    """
                    UPDATE session_patient_contexts
                    SET patient_id = %s,
                        authorization_status = CASE
                            WHEN relationship = 'self' THEN 'authorized_self'
                            WHEN authorization_status = 'pending' THEN 'authorized_representative'
                            ELSE authorization_status
                        END,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (str(patient_id), str(active_ctx_id)),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO session_patient_contexts (
                        session_id, patient_id, relationship, patient_mode, authorization_status, is_active
                    )
                    VALUES (%s, %s, 'self', 'new', 'authorized_self', true)
                    RETURNING id
                    """,
                    (str(session["id"]), str(patient_id)),
                )
                created_ctx_id = cur.fetchone()["id"]
                cur.execute(
                    "UPDATE conversation_sessions SET active_context_id = %s WHERE id = %s",
                    (str(created_ctx_id), str(session["id"])),
                )

            cur.execute(
                """
                UPDATE verified_actions
                SET status = 'verified',
                    target_patient_id = %s,
                    idempotency_key = %s,
                    executed_at = now(),
                    post_commit_verified_at = now()
                WHERE id = %s
                """,
                (str(patient_id), scoped_idem_key, str(action["id"])),
            )

            from app.services.patient_context_service import issue_patient_access_credential_in_tx

            issued_cred = issue_patient_access_credential_in_tx(
                conn,
                patient_id=patient_id,
                scope="returning_and_representative",
            )

            resp_obj = PatientRegisterConfirmResponse(
                operation_id=action["operation_id"],
                status="verified",
                patient_id=patient_id,
                mrn=mrn,
                consent_given=True,
                is_synthetic=True,
                synthetic_access_code=issued_cred.access_code,
                message=f"Synthetic patient profile verified and registered (MRN {mrn}).",
            )
            cur.execute(
                """
                INSERT INTO idempotency_keys (key, endpoint, request_hash, operation_id, response_status, response_body, expires_at)
                VALUES (%s, %s, %s, %s, 200, %s::jsonb, now() + interval '24 hours')
                """,
                (
                    scoped_idem_key,
                    "patients/register/confirm",
                    req_hash,
                    str(action["operation_id"]),
                    json.dumps(resp_obj.model_dump(mode="json")),
                ),
            )
            append_ledger_event(
                conn,
                session_id=session["id"],
                event_type="registration_verified",
                input_channel=payload["preferred_channel"],
                redacted_summary=f"Synthetic patient registered with consent (MRN {mrn}).",
            )
            record_audit_event(
                conn,
                actor_type="patient_session",
                actor_id=str(session["id"]),
                entity_type="patient",
                entity_id=str(patient_id),
                action="synthetic_patient_registered",
                metadata={"mrn": mrn, "operation_id": str(action["operation_id"])},
            )
            conn.commit()
            return resp_obj
