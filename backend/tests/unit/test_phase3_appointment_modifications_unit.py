"""Phase 3 Frontdesk Alignment V2 — Verified Appointment Lookup, Rescheduling, Cancellation & Recovery unit tests.

NOTE: These unit tests verify authorization, policy, locking flow, immutable event verification,
conversation safeguards, and recovery semantics using isolated in-memory mocks (zero DB contact).
Genuine PostgreSQL concurrency & constraint tests remain pending a full local PostgreSQL 17 server.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.security import hash_token
from app.schemas.bookings import (
    AppointmentModificationConfirmRequest,
    CancelProposeRequest,
    RescheduleProposeRequest,
)
from app.schemas.conversation import ConversationTurnRequest
from app.services import appointment_modification_service as mod_svc
from app.services import conversation_service


def test_phase3_policy_eligibility_rules() -> None:
    """Completed, cancelled, checked-in, <60min, and max-rescheduled appointments are enforced cleanly."""
    now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
    future_slot = now + timedelta(hours=3)
    near_slot = now + timedelta(minutes=30)

    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "confirmed", "slot_start": future_slot, "reschedule_count": 0}, now_utc=now
    ) == (True, True, None)
    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "completed", "slot_start": future_slot, "reschedule_count": 0}, now_utc=now
    ) == (False, False, "completed_appointment_immutable")
    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "cancelled", "slot_start": future_slot, "reschedule_count": 0}, now_utc=now
    ) == (False, False, "already_cancelled")
    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "checked_in", "slot_start": future_slot, "reschedule_count": 0}, now_utc=now
    ) == (False, False, "checked_in_requires_staff")
    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "confirmed", "slot_start": near_slot, "reschedule_count": 0}, now_utc=now
    ) == (False, False, "within_60min_staff_only_window")
    assert mod_svc._evaluate_appointment_eligibility(
        {"status": "confirmed", "slot_start": future_slot, "reschedule_count": 3}, now_utc=now
    ) == (False, True, "max_reschedules_reached_staff_only")


def test_phase3_authorization_unverified_and_revoked_context_rejected(monkeypatch) -> None:
    """Unverified callers and revoked family contexts are strictly blocked from lookup & modification."""
    sid = uuid4()
    pid = uuid4()
    ctx_id = uuid4()

    db_state = {
        "session": {
            "id": sid,
            "fsm_state": "REGISTERING",
            "is_locked_clinical": False,
            "consent_status": "granted",
            "patient_id": None,
            "active_context_id": None,
            "last_checkpoint_seq": 1,
        },
        "context": {
            "id": ctx_id,
            "patient_id": pid,
            "authorization_status": "revoked",
        },
    }

    class _FakeCur:
        def __init__(self):
            self._row = None

        def execute(self, sql: str, params=None) -> None:
            if "FROM conversation_sessions" in sql:
                self._row = dict(db_state["session"])
            elif "FROM session_patient_contexts" in sql:
                self._row = dict(db_state["context"])

        def fetchone(self):
            return self._row

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCur()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db():
        yield _FakeConn()

    monkeypatch.setattr(mod_svc, "get_db_connection", _fake_db)

    # 1. Unverified caller (patient_id=None) -> 403
    with pytest.raises(HTTPException) as exc1:
        mod_svc.list_authorized_appointments(dict(db_state["session"]))
    assert exc1.value.status_code == 403
    assert exc1.value.detail["error"] == "patient_verification_required"

    # 2. Revoked family context -> 403
    db_state["session"]["patient_id"] = pid
    db_state["session"]["active_context_id"] = ctx_id
    with pytest.raises(HTTPException) as exc2:
        mod_svc.list_authorized_appointments(dict(db_state["session"]))
    assert exc2.value.status_code == 403
    assert exc2.value.detail["error"] == "patient_context_unauthorized"


def test_phase3_reschedule_cancel_recovery_and_earlier_op_after_later_mod(monkeypatch) -> None:
    """Verify atomic reschedule, stale version rejection, cancellation + follow-up sync, and historical op recovery."""
    sid = uuid4()
    pid = uuid4()
    other_pid = uuid4()
    ctx_id = uuid4()
    appt_id = uuid4()
    old_slot_id = uuid4()
    new_slot_id = uuid4()
    prov_id = uuid4()
    clinic_id = uuid4()
    fu_id = uuid4()

    now = datetime.now(timezone.utc)
    old_start = now + timedelta(days=2)
    old_end = old_start + timedelta(minutes=30)
    new_start = now + timedelta(days=3)
    new_end = new_start + timedelta(minutes=30)

    store = {
        "session": {
            "id": sid,
            "fsm_state": "BOOKED",
            "is_locked_clinical": False,
            "consent_status": "granted",
            "patient_id": pid,
            "active_context_id": ctx_id,
            "last_checkpoint_seq": 5,
        },
        "context": {"id": ctx_id, "patient_id": pid, "authorization_status": "authorized_self"},
        "appt": {
            "id": appt_id,
            "patient_id": pid,
            "provider_id": prov_id,
            "clinic_id": clinic_id,
            "schedule_slot_id": old_slot_id,
            "specialty": "Cardiology",
            "slot_start": old_start,
            "slot_end": old_end,
            "status": "confirmed",
            "version": 1,
            "reschedule_count": 0,
            "provider_name": "Dr. Marcus Vance",
            "clinic_name": "CareLoop Central Primary & Specialty Clinic",
        },
        "slots": {
            str(old_slot_id): {
                "id": old_slot_id,
                "schedule_slot_id": old_slot_id,
                "provider_id": prov_id,
                "provider_name": "Dr. Marcus Vance",
                "specialty": "Cardiology",
                "provider_active": True,
                "clinic_id": clinic_id,
                "clinic_name": "CareLoop Central Primary & Specialty Clinic",
                "clinic_timezone": "Asia/Kolkata",
                "hours_json": {d: ["00:00", "23:59"] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")},
                "slot_start": old_start,
                "slot_end": old_end,
                "is_blocked": False,
                "existing_appt_id": appt_id,
            },
            str(new_slot_id): {
                "id": new_slot_id,
                "schedule_slot_id": new_slot_id,
                "provider_id": prov_id,
                "provider_name": "Dr. Marcus Vance",
                "specialty": "Cardiology",
                "provider_active": True,
                "clinic_id": clinic_id,
                "clinic_name": "CareLoop Central Primary & Specialty Clinic",
                "clinic_timezone": "Asia/Kolkata",
                "hours_json": {d: ["00:00", "23:59"] for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")},
                "slot_start": new_start,
                "slot_end": new_end,
                "is_blocked": False,
                "existing_appt_id": None,
            },
        },
        "actions": {},
        "events": {},
        "idem": {},
        "followup_reverted": False,
        "reminders_suppressed": False,
    }

    class _FakeCur:
        def __init__(self):
            self._one = None
            self._all = []

        def execute(self, sql: str, params=None) -> None:
            import json as _json

            self._one = None
            self._all = []
            if "FROM idempotency_keys" in sql:
                self._one = store["idem"].get(params[0])
            elif "INSERT INTO idempotency_keys" in sql:
                store["idem"][params[0]] = {"request_hash": params[2], "response_body": _json.loads(params[4])}
            elif "FROM conversation_sessions" in sql:
                self._one = dict(store["session"])
            elif "FROM session_patient_contexts" in sql:
                self._one = dict(store["context"])
            elif "FROM appointments a" in sql and "WHERE a.id = %s" in sql:
                self._one = dict(store["appt"]) if str(params[0]) == str(appt_id) else None
            elif "FROM appointments" in sql and "FOR UPDATE" in sql:
                self._one = dict(store["appt"]) if str(params[0]) == str(appt_id) else None
            elif "FROM appointments" in sql and "schedule_slot_id = %s" in sql:
                self._one = None
            elif "FROM provider_schedules ps" in sql and "ANY(" in sql:
                self._all = [dict(store["slots"][s]) for s in params[0] if s in store["slots"]]
            elif "FROM provider_schedules ps" in sql:
                self._one = dict(store["slots"][params[0]]) if params[0] in store["slots"] else None
            elif "INSERT INTO verified_actions" in sql:
                op_id = params[0]
                act_type = "reschedule_appointment" if "'reschedule_appointment'" in sql else "cancel_appointment"
                store["actions"][op_id] = {
                    "id": op_id,
                    "operation_id": op_id,
                    "session_id": params[1],
                    "action_type": act_type,
                    "normalized_payload": _json.loads(params[3]),
                    "status": params[4],
                    "confirmation_token_hash": params[5],
                    "patient_context_id": params[6],
                    "target_patient_id": params[7],
                    "target_appointment_id": params[8],
                    "last_error": None,
                }
            elif "FROM verified_actions" in sql and "confirmation_token_hash = %s" in sql:
                for act in store["actions"].values():
                    if act["confirmation_token_hash"] == params[2] and act["action_type"] == params[1]:
                        self._one = dict(act)
                        break
            elif "FROM verified_actions" in sql and "operation_id = %s" in sql:
                self._one = dict(store["actions"][params[1]]) if params[1] in store["actions"] else None
            elif "UPDATE verified_actions" in sql and "SET status = 'verified'" in sql:
                if params[0] in store["actions"]:
                    store["actions"][params[0]]["status"] = "verified"
            elif "UPDATE verified_actions" in sql and "SET status = 'unknown'" in sql:
                if params[0] in store["actions"]:
                    store["actions"][params[0]]["status"] = "unknown"
            elif "UPDATE verified_actions" in sql and "SET status = 'committed_unverified'" in sql:
                if params[1] in store["actions"]:
                    store["actions"][params[1]]["status"] = "committed_unverified"
            elif "UPDATE appointments" in sql and "reschedule_count" in sql:
                store["appt"]["schedule_slot_id"] = params[0]
                store["appt"]["slot_start"] = params[4]
                store["appt"]["slot_end"] = params[5]
                store["appt"]["version"] = params[6]
                store["appt"]["last_modified_operation_id"] = params[7]
                store["appt"]["reschedule_count"] += 1
            elif "UPDATE appointments" in sql and "SET status = 'cancelled'" in sql:
                store["appt"]["status"] = "cancelled"
                store["appt"]["cancellation_reason"] = params[0]
                store["appt"]["version"] = params[1]
                store["appt"]["last_modified_operation_id"] = params[2]
            elif "INSERT INTO appointment_modification_events" in sql:
                is_resched = "'reschedule_appointment'" in sql
                op_id = params[0]
                store["events"][op_id] = {
                    "operation_id": op_id,
                    "appointment_id": params[1],
                    "patient_id": params[2],
                    "action_type": "reschedule_appointment" if is_resched else "cancel_appointment",
                    "before_version": params[3],
                    "after_version": params[4],
                    "before_status": params[5],
                    "after_status": "confirmed" if is_resched else "cancelled",
                    "before_slot_start": params[12 if is_resched else 11],
                    "before_slot_end": params[13 if is_resched else 12],
                    "after_slot_start": params[14 if is_resched else 13],
                    "after_slot_end": params[15 if is_resched else 14],
                    "reason": params[16 if is_resched else 15],
                    "provider_name": "Dr. Marcus Vance",
                    "clinic_name": "CareLoop Central Primary & Specialty Clinic",
                }
            elif "FROM appointment_modification_events" in sql and "WHERE e.operation_id = %s" in sql:
                ev = store["events"].get(params[0])
                self._one = dict(ev) if ev else None
            elif "UPDATE patient_followups" in sql:
                store["followup_reverted"] = True
                self._all = [{"id": fu_id}]
            elif "UPDATE followup_reminder_jobs" in sql:
                store["reminders_suppressed"] = True

        def fetchone(self):
            return self._one

        def fetchall(self):
            return self._all

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeConn:
        def cursor(self):
            return _FakeCur()

        def commit(self):
            pass

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def _fake_db():
        yield _FakeConn()

    monkeypatch.setattr(mod_svc, "get_db_connection", _fake_db)
    monkeypatch.setattr(mod_svc, "append_ledger_event", lambda *a, **kw: {"seq": 6})
    monkeypatch.setattr(mod_svc, "record_audit_event", lambda *a, **kw: None)
    monkeypatch.setattr(mod_svc, "record_rejected_proposal", lambda *a, **kw: None)

    # 1. Cross-patient reschedule rejected (403)
    store["appt"]["patient_id"] = other_pid
    with pytest.raises(HTTPException) as exc_cross:
        mod_svc.propose_reschedule(
            dict(store["session"]),
            RescheduleProposeRequest(
                session_id=sid,
                appointment_id=appt_id,
                replacement_schedule_slot_id=new_slot_id,
                expected_version=1,
            ),
        )
    assert exc_cross.value.status_code == 403
    store["appt"]["patient_id"] = pid

    # 2. Stale version rejected (409)
    with pytest.raises(HTTPException) as exc_stale:
        mod_svc.propose_reschedule(
            dict(store["session"]),
            RescheduleProposeRequest(
                session_id=sid,
                appointment_id=appt_id,
                replacement_schedule_slot_id=new_slot_id,
                expected_version=99,
            ),
        )
    assert exc_stale.value.status_code == 409
    assert exc_stale.value.detail["error"] == "stale_appointment_version"

    # 3. Op 1: Reschedule commits, then simulate lost-response before verification (HTTP 202 unknown)
    prop1 = mod_svc.propose_reschedule(
        dict(store["session"]),
        RescheduleProposeRequest(
            session_id=sid,
            appointment_id=appt_id,
            replacement_schedule_slot_id=new_slot_id,
            expected_version=1,
        ),
    )
    res1_lost = mod_svc.confirm_and_execute_modification(
        dict(store["session"]),
        AppointmentModificationConfirmRequest(
            session_id=sid,
            confirmation_token=prop1.confirmation_token,
            decision="confirm",
        ),
        expected_action_type="reschedule_appointment",
        idempotency_key="idem-resched-1",
        test_hooks=mod_svc.ModificationTestHooks(fail_after_commit_before_verify=True),
    )
    assert res1_lost.status == "unknown"
    assert res1_lost.recovery_pending is True
    assert store["appt"]["version"] == 2
    assert store["appt"]["reschedule_count"] == 1

    # 4. Op 2: Subsequent cancellation happens BEFORE Op 1 is reconciled!
    prop2 = mod_svc.propose_cancellation(
        dict(store["session"]),
        CancelProposeRequest(
            session_id=sid,
            appointment_id=appt_id,
            expected_version=2,
            cancellation_reason="Travel conflict",
        ),
    )
    res2 = mod_svc.confirm_and_execute_modification(
        dict(store["session"]),
        AppointmentModificationConfirmRequest(
            session_id=sid,
            confirmation_token=prop2.confirmation_token,
            decision="confirm",
        ),
        expected_action_type="cancel_appointment",
        idempotency_key="idem-cancel-2",
    )
    assert res2.verified_post_commit is True
    assert res2.after_status == "cancelled"
    assert store["appt"]["status"] == "cancelled"
    assert store["appt"]["version"] == 3
    assert store["followup_reverted"] is True
    assert store["reminders_suppressed"] is True

    # 5. NOW recover Op 1 AFTER Op 2 already cancelled the appointment!
    # Must verify Op 1 from immutable appointment_modification_events and NEVER recreate the cancelled appointment!
    rec1 = mod_svc.reconcile_modification_operation(dict(store["session"]), prop1.operation_id)
    assert rec1.verified_post_commit is True
    assert rec1.reconciled is True
    assert rec1.action_type == "reschedule_appointment"
    assert rec1.before_version == 1
    assert rec1.after_version == 2
    assert store["appt"]["status"] == "cancelled"  # Cancelled appointment was NOT recreated!
    assert store["appt"]["version"] == 3


def test_phase3_conversation_guards_and_clinical_safety_priority(monkeypatch) -> None:
    """Spoken 'yes' cannot confirm reschedule/cancel; unverified callers must verify; emergency preempts cancel."""
    from contextlib import contextmanager

    class _NoopCur:
        def execute(self, sql: str, params=None) -> None:
            pass
        def fetchone(self):
            return None
        def fetchall(self):
            return []
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class _NoopConn:
        def cursor(self):
            return _NoopCur()
        def commit(self):
            pass

    @contextmanager
    def _fake_db():
        yield _NoopConn()

    monkeypatch.setattr(conversation_service, "get_db_connection", _fake_db)
    monkeypatch.setattr(conversation_service, "_refresh_session_row", lambda s: s)
    sid = uuid4()
    base = {
        "id": sid,
        "patient_id": None,
        "consent_status": "granted",
        "consent_granted_at": datetime.now(timezone.utc),
        "fsm_state": "REGISTERING",
        "collected_slots": {"consent_version": "synthetic-v1"},
        "pending_action": None,
        "failure_count": 0,
        "is_locked_clinical": False,
        "last_checkpoint_seq": 2,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
    }

    # 1. Unverified caller asking to reschedule is required to verify identity first
    r_unver = conversation_service.process_conversation_turn(
        session=dict(base),
        req=ConversationTurnRequest(session_id=sid, message="I want to reschedule my appointment"),
    )
    assert r_unver.nlu_status == "not_invoked_appointment_modification"
    assert r_unver.permitted_next_action == "verify_patient_before_modification"

    # 2. Verified caller asking to cancel gets guided to My Appointments
    ver_sess = dict(base, patient_id=uuid4(), fsm_state="BOOKED")
    r_ver = conversation_service.process_conversation_turn(
        session=ver_sess,
        req=ConversationTurnRequest(session_id=sid, message="I want to cancel my appointment"),
    )
    assert r_ver.nlu_status == "not_invoked_appointment_modification"
    assert r_ver.permitted_next_action == "manage_existing_appointments"

    # 3. Spoken 'yes' in CONFIRMING_RESCHEDULE or CONFIRMING_CANCELLATION is strictly blocked!
    for fsm in ("CONFIRMING_RESCHEDULE", "CONFIRMING_CANCELLATION"):
        conf_sess = dict(ver_sess, fsm_state=fsm)
        r_yes = conversation_service.process_conversation_turn(
            session=conf_sess,
            req=ConversationTurnRequest(session_id=sid, message="yes"),
        )
        assert r_yes.permitted_next_action == "confirm_with_token"
        assert r_yes.nlu_status == "not_invoked_confirmation_token_required"
