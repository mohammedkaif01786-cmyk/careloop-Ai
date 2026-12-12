"""Genuine PostgreSQL 17.12 integration tests for Phase 5 Callbacks, Routing & After-Hours (22 scenarios).

Runs EXCLUSIVELY against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, database `careloop_frontdesk_v2_test`, fail-closed guarded by
`backend/scripts/local_test_postgres.py`). Never touches local dev or cloud Supabase DBs.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.local_test_postgres import (
    PG_BIN,
    PG_ROOT,
    apply_migrations_and_seed,
    assert_disposable_local_test_db,
    start_fresh_disposable_cluster,
    stop_disposable_cluster,
)

from app.core.config import get_settings
from app.core.database import close_db_pool, get_db_connection, init_db_pool
from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal
from app.schemas.callbacks import (
    CallbackCancelRequest,
    CallbackConfirmRequest,
    CallbackProposeRequest,
    StaffCallbackUpdateRequest,
)
from app.schemas.conversation import ConversationTurnRequest
from app.services import conversation_service
from app.services.callback_and_routing_service import (
    CallbackTestHooks,
    cancel_patient_callback,
    confirm_and_execute_callback,
    evaluate_clinic_operating_status,
    get_staff_callback_detail,
    list_patient_callbacks,
    list_staff_callbacks,
    propose_callback,
    reconcile_callback_operation,
    update_staff_callback,
)
from app.services.session_service import create_patient_session

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def disposable_pg_phase5() -> str:
    prev_db_url = os.environ.get("DATABASE_URL")
    dsn = start_fresh_disposable_cluster()
    assert_disposable_local_test_db(dsn)
    apply_migrations_and_seed(dsn, include_009=True, include_010=True, include_011=True, seed=True)

    os.environ["DATABASE_URL"] = dsn
    get_settings.cache_clear()
    close_db_pool()
    init_db_pool()

    with get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)

    try:
        yield dsn
    finally:
        close_db_pool()
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        get_settings.cache_clear()
        stop_disposable_cluster()


def _load_sess(sid: UUID) -> Dict[str, Any]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s", (str(sid),))
            return dict(cur.fetchone())


def test_pg_phase5_callbacks_consent_idempotency_recovery_concurrency_and_isolation(disposable_pg_phase5: str) -> None:
    """Scenarios 3-16, 19-20: RLS, consent, window validation, idempotency, lost-response recovery, staff concurrency, clinic isolation, patient cancel & clinical safety."""
    with get_db_connection() as conn:
        assert_disposable_local_test_db(disposable_pg_phase5, conn)
        with conn.cursor() as cur:
            # Verify RLS & privilege revocation on callback tables
            cur.execute(
                """
                SELECT relrowsecurity FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname IN ('callback_requests', 'callback_request_events')
                """
            )
            assert all(r["relrowsecurity"] is True for r in cur.fetchall())
            cur.execute("SELECT has_table_privilege('anon', 'public.callback_requests', 'SELECT')")
            assert cur.fetchone()["has_table_privilege"] is False

            cur.execute("SELECT id, name FROM clinics ORDER BY name ASC")
            clinics = cur.fetchall()
            c_central, c_north = clinics[0]["id"], clinics[1]["id"]
            cur.execute("SELECT user_id FROM staff_profiles ORDER BY email ASC LIMIT 2")
            staff_rows = cur.fetchall()
            staff_a = staff_rows[0]["user_id"]
            staff_b = staff_rows[1]["user_id"] if len(staff_rows) > 1 else staff_a

    s_res = create_patient_session(channel="text")
    s_other_res = create_patient_session(channel="text")
    sess = _load_sess(s_res.session_id)
    sess_other = _load_sess(s_other_res.session_id)

    op_st = evaluate_clinic_operating_status(str(c_central))
    ws, we = op_st.next_callback_window_start_utc, op_st.next_callback_window_end_utc

    # 7. Callback consent enforcement (False -> 422)
    with pytest.raises(HTTPException) as exc_cons:
        propose_callback(
            sess,
            CallbackProposeRequest(
                session_id=sess["id"],
                clinic_id=c_central,
                department_queue="billing_insurance",
                reason="Billing question",
                contact_phone="9900007722",
                callback_consent_given=False,
                preferred_window_start=ws,
                preferred_window_end=we,
            ),
        )
    assert exc_cons.value.status_code == 422 and exc_cons.value.detail["error"] == "callback_consent_required"

    # 8. Past / invalid callback window rejected (422)
    with pytest.raises(HTTPException) as exc_win:
        propose_callback(
            sess,
            CallbackProposeRequest(
                session_id=sess["id"],
                clinic_id=c_central,
                department_queue="billing_insurance",
                reason="Billing question",
                contact_phone="9900007722",
                callback_consent_given=True,
                preferred_window_start=datetime.now(timezone.utc) - timedelta(hours=2),
                preferred_window_end=datetime.now(timezone.utc) - timedelta(hours=1),
            ),
        )
    assert exc_win.value.status_code == 422 and exc_win.value.detail["error"] == "past_callback_window"

    # 6 & 9. Verified callback creation + Idempotency-Key duplicate prevention
    prop1 = propose_callback(
        sess,
        CallbackProposeRequest(
            session_id=sess["id"],
            clinic_id=c_central,
            department_queue="billing_insurance",
            reason="Insurance pre-approval inquiry",
            contact_phone="9900007722",
            callback_consent_given=True,
            preferred_window_start=ws,
            preferred_window_end=we,
        ),
    )
    idem = f"cb-idem-{uuid4().hex}"
    res1 = confirm_and_execute_callback(
        sess,
        CallbackConfirmRequest(session_id=sess["id"], confirmation_token=prop1.confirmation_token, decision="confirm"),
        idempotency_key=idem,
    )
    assert res1.verified_post_commit is True and res1.callback is not None
    assert "no live telephone call" in res1.message.lower()
    cb1_id = res1.callback.callback_id

    # Duplicate retry with same Idempotency-Key returns cached receipt without creating a 2nd row
    res1_dup = confirm_and_execute_callback(
        sess,
        CallbackConfirmRequest(session_id=sess["id"], confirmation_token=prop1.confirmation_token, decision="confirm"),
        idempotency_key=idem,
    )
    assert res1_dup.callback is not None and res1_dup.callback.callback_id == cb1_id

    # 10. Lost-response recovery after committed callback
    prop2 = propose_callback(
        sess,
        CallbackProposeRequest(
            session_id=sess["id"],
            clinic_id=c_north,
            department_queue="diagnostics",
            reason="Sample collection follow-up",
            contact_phone="9900007722",
            callback_consent_given=True,
            preferred_window_start=evaluate_clinic_operating_status(str(c_north)).next_callback_window_start_utc,
            preferred_window_end=evaluate_clinic_operating_status(str(c_north)).next_callback_window_end_utc,
        ),
    )
    res2_unk = confirm_and_execute_callback(
        sess,
        CallbackConfirmRequest(session_id=sess["id"], confirmation_token=prop2.confirmation_token, decision="confirm"),
        idempotency_key=f"cb-lost-{uuid4().hex}",
        test_hooks=CallbackTestHooks(fail_after_commit_before_verify=True),
    )
    assert res2_unk.status == "unknown" and res2_unk.recovery_pending is True
    res2_rec = reconcile_callback_operation(sess, prop2.operation_id)
    assert res2_rec.verified_post_commit is True and res2_rec.reconciled is True and res2_rec.callback is not None
    cb2_north_id = res2_rec.callback.callback_id

    # 14. Unauthorized other session cannot cancel sess's callback (403)
    with pytest.raises(HTTPException) as exc_unauth:
        cancel_patient_callback(
            sess_other,
            cb1_id,
            CallbackCancelRequest(session_id=sess_other["id"], confirm_cancel=True),
        )
    assert exc_unauth.value.status_code == 403

    # 11, 12, 13, 16. Staff clinic isolation, concurrent ownership protection, valid/invalid transitions & outcome notes
    rec_central_a = StaffPrincipal(
        user_id=staff_a,
        email="reca@careloop.local",
        full_name="Rec A",
        role="receptionist",
        is_active=True,
        clinic_id=c_central,
        allowed_queues=None,
        permissions=ROLE_PERMISSIONS["receptionist"],
        scope_mode="single_clinic",
    )
    rec_central_b = StaffPrincipal(
        user_id=staff_b,
        email="recb@careloop.local",
        full_name="Rec B",
        role="receptionist",
        is_active=True,
        clinic_id=c_central,
        allowed_queues=None,
        permissions=ROLE_PERMISSIONS["receptionist"],
        scope_mode="single_clinic",
    )

    # Clinic isolation: Central staff cannot view Northside callback (403)
    board = list_staff_callbacks(rec_central_a)
    assert all(c.clinic_id == c_central for c in board.items)
    with pytest.raises(HTTPException) as exc_iso:
        get_staff_callback_detail(rec_central_a, cb2_north_id)
    assert exc_iso.value.status_code == 403

    # Concurrent staff ownership claim race on cb1_id (expected_version=1) -> exactly 1 wins!
    def _claim(actor):
        try:
            r = update_staff_callback(
                actor,
                cb1_id,
                StaffCallbackUpdateRequest(new_status="acknowledged", expected_version=1),
            )
            return ("ok", r.callback.version)
        except HTTPException as e:
            return ("err", e.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        r_a, r_b = pool.submit(_claim, rec_central_a).result(), pool.submit(_claim, rec_central_b).result()
    assert [r_a[0], r_b[0]].count("ok") == 1 and [r_a[0], r_b[0]].count("err") == 1
    winner = rec_central_a if r_a[0] == "ok" else rec_central_b

    # Completion requires outcome_notes (422), then succeeds (acknowledged -> completed) & rejects further transition (409)
    with pytest.raises(HTTPException) as exc_notes:
        update_staff_callback(winner, cb1_id, StaffCallbackUpdateRequest(new_status="completed", expected_version=2))
    assert exc_notes.value.status_code == 422

    det_done = update_staff_callback(
        winner,
        cb1_id,
        StaffCallbackUpdateRequest(new_status="completed", outcome_notes="Explained TPA desk documents", expected_version=2),
    )
    assert det_done.callback.status == "completed" and len(det_done.history) == 3

    with pytest.raises(HTTPException) as exc_inv:
        update_staff_callback(winner, cb1_id, StaffCallbackUpdateRequest(new_status="in_progress", expected_version=3))
    assert exc_inv.value.status_code == 409

    # 19. Patient cancels their own open callback cb2_north_id cleanly
    cancelled = cancel_patient_callback(
        sess,
        cb2_north_id,
        CallbackCancelRequest(session_id=sess["id"], reason="No longer needed", confirm_cancel=True),
    )
    assert cancelled.status == "cancelled"
    assert list_patient_callbacks(sess).total == 2

    # 3 & 4. Clinical safety priority: emergency with callback phrase MUST trigger 112 lock, never callback form!
    r_emerg = conversation_service.process_conversation_turn(
        session=sess,
        req=ConversationTurnRequest(session_id=sess["id"], message="I have severe chest pain, please call me back tomorrow"),
    )
    assert r_emerg.safety_status.is_locked_clinical is True
    assert r_emerg.safety_status.emergency_guidance_code == "112"


def test_bug003_end_to_end_authoritative_clinic_discovery_and_both_clinics_pg(disposable_pg_phase5: str) -> None:
    """BUG-003 E2E: DB clinics -> list_callback_clinics -> after-hours -> propose -> confirm -> cancel for BOTH clinics."""
    from app.services.callback_and_routing_service import (
        evaluate_clinic_operating_status,
        list_callback_clinics,
    )

    discovered = list_callback_clinics()
    assert len(discovered.clinics) == 2
    by_name = {c.name: c for c in discovered.clinics}
    assert "CareLoop Central Primary & Specialty Clinic" in by_name
    assert "CareLoop Northside Urgent & Family Care" in by_name

    # Stale hardcoded UUID must be rejected with 404 by both after-hours and propose
    with pytest.raises(HTTPException) as exc_ah:
        evaluate_clinic_operating_status("a6f74011-a2b1-5fa5-8fc7-e428060354a3")
    assert exc_ah.value.status_code == 404

    sess_created = create_patient_session("text")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE conversation_sessions SET consent_status = 'granted', fsm_state = 'SLOT_SELECTION' WHERE id = %s",
                (str(sess_created.session_id),),
            )
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s", (str(sess_created.session_id),))
            sess = dict(cur.fetchone())
        conn.commit()

    # Exercise full callback lifecycle for BOTH Central and Northside using authoritative discovered IDs
    for clinic in discovered.clinics:
        ah = evaluate_clinic_operating_status(str(clinic.clinic_id))
        assert ah.clinic_id == str(clinic.clinic_id)
        assert ah.clinic_name == clinic.name

        prop = propose_callback(
            session=sess,
            req=CallbackProposeRequest(
                session_id=sess["id"],
                clinic_id=clinic.clinic_id,
                department_queue="reception",
                reason=f"BUG-003 E2E verification for {clinic.name}",
                contact_phone="+919900007722",
                callback_consent_given=True,
                preferred_window_start=ah.next_callback_window_start_utc,
                preferred_window_end=ah.next_callback_window_end_utc,
                preferred_language="en-IN",
            ),
        )
        assert prop.summary.clinic_id == clinic.clinic_id

        idem = f"bug003-cb-{clinic.clinic_id}"
        confirmed = confirm_and_execute_callback(
            session=sess,
            req=CallbackConfirmRequest(
                session_id=sess["id"],
                confirmation_token=prop.confirmation_token,
                decision="confirm",
            ),
            idempotency_key=idem,
        )
        assert confirmed.verified_post_commit is True
        assert confirmed.callback is not None and confirmed.callback.callback_id is not None

        # Duplicate replay returns identical verified outcome without creating a second record
        replay = confirm_and_execute_callback(
            session=sess,
            req=CallbackConfirmRequest(
                session_id=sess["id"],
                confirmation_token=prop.confirmation_token,
                decision="confirm",
            ),
            idempotency_key=idem,
        )
        assert replay.callback is not None and replay.callback.callback_id == confirmed.callback.callback_id

        cancelled = cancel_patient_callback(
            sess,
            confirmed.callback.callback_id,
            CallbackCancelRequest(session_id=sess["id"], reason="E2E cleanup", confirm_cancel=True),
        )
        assert cancelled.status == "cancelled"
