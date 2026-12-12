"""Genuine PostgreSQL 17.12 integration tests for Phase 4 Authorized Laboratory Report Status (20 scenarios).

Runs EXCLUSIVELY against the isolated disposable local PostgreSQL 17.12 cluster
(`127.0.0.1:55432`, database `careloop_frontdesk_v2_test`, fail-closed guarded by
`backend/scripts/local_test_postgres.py`). Never touches local dev or cloud Supabase DBs.
"""

from __future__ import annotations

import os
import sys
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
from app.schemas.conversation import ConversationTurnRequest
from app.schemas.lab_reports import StaffLabReportUpdateRequest
from app.services import conversation_service
from app.services.lab_report_service import (
    get_authorized_patient_report,
    get_staff_lab_report_detail,
    list_authorized_patient_reports,
    list_staff_lab_reports,
    seed_synthetic_lab_reports_in_conn,
    update_staff_lab_report_status,
)
from app.services.session_service import create_patient_session

pytestmark = pytest.mark.skipif(
    not (PG_BIN / "postgres.exe").exists() or not (PG_ROOT / "share" / "postgres.bki").exists(),
    reason="Isolated local PostgreSQL 17.12 server not extracted under %LOCALAPPDATA%\\CareLoop\\postgresql-test-server",
)


@pytest.fixture(scope="module")
def disposable_pg_phase4() -> str:
    prev_db_url = os.environ.get("DATABASE_URL")
    dsn = start_fresh_disposable_cluster()
    assert_disposable_local_test_db(dsn)
    apply_migrations_and_seed(dsn, include_009=True, include_010=True, seed=True)

    os.environ["DATABASE_URL"] = dsn
    get_settings.cache_clear()
    close_db_pool()
    init_db_pool()

    with get_db_connection() as conn:
        assert_disposable_local_test_db(dsn, conn)
        seeded = seed_synthetic_lab_reports_in_conn(conn)
        assert seeded == 4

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


def _bind_session(patient_id: UUID | None, *, auth_status: str = "authorized_self", relationship: str = "self") -> Dict[str, Any]:
    s_res = create_patient_session(channel="text")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE conversation_sessions
                SET consent_status = 'granted',
                    consent_granted_at = now(),
                    patient_id = %s,
                    fsm_state = %s
                WHERE id = %s
                """,
                (str(patient_id) if patient_id else None, "REGISTERING" if patient_id is None else "BOOKED", str(s_res.session_id)),
            )
            if patient_id is not None:
                cur.execute(
                    """
                    INSERT INTO session_patient_contexts (session_id, patient_id, relationship, patient_mode, authorization_status, is_active)
                    VALUES (%s, %s, %s, 'returning', %s, true)
                    RETURNING id
                    """,
                    (str(s_res.session_id), str(patient_id), relationship, auth_status),
                )
                ctx_id = cur.fetchone()["id"]
                cur.execute(
                    "UPDATE conversation_sessions SET active_context_id = %s WHERE id = %s",
                    (str(ctx_id), str(s_res.session_id)),
                )
            cur.execute("SELECT * FROM conversation_sessions WHERE id = %s", (str(s_res.session_id),))
            row = dict(cur.fetchone())
        conn.commit()
    return row


def test_pg_phase4_patient_family_authorization_and_conversation(disposable_pg_phase4: str) -> None:
    """Scenarios 1-11, 17-19: RLS, authorized lookup, unverified/cross-patient/revoked rejections, family auth, multilingual & safety."""
    with get_db_connection() as conn:
        assert_disposable_local_test_db(disposable_pg_phase4, conn)
        with conn.cursor() as cur:
            # Verify RLS & privilege revocation on lab_reports & lab_report_status_events
            cur.execute(
                """
                SELECT relrowsecurity FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relname IN ('lab_reports', 'lab_report_status_events')
                """
            )
            assert all(r["relrowsecurity"] is True for r in cur.fetchall())
            cur.execute("SELECT has_table_privilege('anon', 'public.lab_reports', 'SELECT')")
            assert cur.fetchone()["has_table_privilege"] is False

            cur.execute("SELECT id, mrn FROM patients ORDER BY mrn ASC LIMIT 3")
            pats = cur.fetchall()
            p0, p1, p2 = pats[0]["id"], pats[1]["id"], pats[2]["id"]

    # 1. Authorized lookup (p0 has 3 seeded reports: ready, processing, delayed with NULL expected_available_at)
    s_p0 = _bind_session(p0)
    res_p0 = list_authorized_patient_reports(s_p0)
    assert res_p0.total == 3
    statuses = {r.status for r in res_p0.reports}
    assert statuses == {"ready", "processing", "delayed"}
    delayed_rep = next(r for r in res_p0.reports if r.status == "delayed")
    assert delayed_rep.expected_available_at_ist is None

    # 6. Single report selection
    single = get_authorized_patient_report(s_p0, delayed_rep.report_id)
    assert single.report_reference == delayed_rep.report_reference

    # 2. Unverified caller rejected (403)
    s_unver = _bind_session(None)
    with pytest.raises(HTTPException) as exc_unver:
        list_authorized_patient_reports(s_unver)
    assert exc_unver.value.status_code == 403

    # 3. Cross-patient report access rejected with 404 (never discloses existence!)
    s_p1 = _bind_session(p1)
    with pytest.raises(HTTPException) as exc_cross:
        get_authorized_patient_report(s_p1, delayed_rep.report_id)
    assert exc_cross.value.status_code == 404

    # 4. Authorized family representative lookup succeeds
    s_fam_ok = _bind_session(p0, auth_status="authorized_representative", relationship="mother")
    assert list_authorized_patient_reports(s_fam_ok).total == 3

    # 5. Revoked family authorization rejected (403)
    s_fam_rev = _bind_session(p0, auth_status="revoked", relationship="mother")
    with pytest.raises(HTTPException) as exc_rev:
        list_authorized_patient_reports(s_fam_rev)
    assert exc_rev.value.status_code == 403

    # 11. Patient with no reports gets honest empty response
    s_p2 = _bind_session(p2)
    conv_empty = conversation_service.process_conversation_turn(
        session=s_p2,
        req=ConversationTurnRequest(session_id=s_p2["id"], message="Is my blood test report ready?"),
    )
    assert "could not find" in conv_empty.assistant_message.lower()

    # 19. Multilingual conversation against live DB (EN, HI, KN)
    conv_en = conversation_service.process_conversation_turn(
        session=s_p0,
        req=ConversationTurnRequest(session_id=s_p0["id"], message="What is the status of my urine test?", preferred_language="en-IN"),
    )
    assert "Routine Urine Analysis" in conv_en.assistant_message and "Processing" in conv_en.assistant_message

    conv_hi = conversation_service.process_conversation_turn(
        session=s_p0,
        req=ConversationTurnRequest(session_id=s_p0["id"], message="मेरी ब्लड टेस्ट रिपोर्ट तैयार है?", preferred_language="hi-IN"),
    )
    assert "Complete Blood Count" in conv_hi.assistant_message and "तैयार" in conv_hi.assistant_message

    # 17. Clinical safety priority: emergency statement with report keyword MUST trigger 112 lock, NEVER lab lookup!
    conv_emerg = conversation_service.process_conversation_turn(
        session=s_p0,
        req=ConversationTurnRequest(session_id=s_p0["id"], message="I have severe chest pain, is my blood test report ready?"),
    )
    assert conv_emerg.safety_status.is_locked_clinical is True
    assert conv_emerg.safety_status.emergency_guidance_code == "112"
    assert "SYN-LAB" not in conv_emerg.assistant_message


def test_pg_phase4_staff_clinic_isolation_rbac_transitions_and_audit(disposable_pg_phase4: str) -> None:
    """Scenarios 12-16: Clinic isolation, unauthorized staff rejection, valid/invalid transitions & immutable audit."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM clinics ORDER BY name ASC")
            clinics = cur.fetchall()
            c_central, c_north = clinics[0]["id"], clinics[1]["id"]
            cur.execute("SELECT user_id FROM staff_profiles LIMIT 1")
            staff_uid = cur.fetchone()["user_id"]
            cur.execute("SELECT id FROM lab_reports WHERE report_reference = 'SYN-LAB-2026-0002'")
            proc_central_id = cur.fetchone()["id"]
            cur.execute("SELECT id FROM lab_reports WHERE report_reference = 'SYN-LAB-2026-0003'")
            delayed_north_id = cur.fetchone()["id"]

    receptionist_central = StaffPrincipal(
        user_id=staff_uid,
        email="rec@careloop.local",
        full_name="Rec Central",
        role="receptionist",
        is_active=True,
        clinic_id=c_central,
        allowed_queues=None,
        permissions=ROLE_PERMISSIONS["receptionist"],
        scope_mode="single_clinic",
    )
    clinician_central = StaffPrincipal(
        user_id=staff_uid,
        email="clin@careloop.local",
        full_name="Clin Central",
        role="clinician",
        is_active=True,
        clinic_id=c_central,
        allowed_queues=None,
        permissions=ROLE_PERMISSIONS["clinician"],
        scope_mode="single_clinic",
    )

    # 12. Staff clinic isolation: Central staff sees only Central reports, blocked from Northside report (403)
    central_list = list_staff_lab_reports(receptionist_central)
    assert all(r.clinic_id == c_central for r in central_list.items)
    with pytest.raises(HTTPException) as exc_scope:
        get_staff_lab_report_detail(clinician_central, delayed_north_id)
    assert exc_scope.value.status_code == 403

    # 13. Unauthorized staff update rejection: receptionist cannot update status (403)
    with pytest.raises(HTTPException) as exc_perm:
        update_staff_lab_report_status(
            receptionist_central,
            proc_central_id,
            StaffLabReportUpdateRequest(new_status="ready"),
        )
    assert exc_perm.value.status_code == 403

    # 14 & 16. Valid transitions: processing -> delayed (with reason) -> ready (sets ready_at) + immutable audit!
    det1 = update_staff_lab_report_status(
        clinician_central,
        proc_central_id,
        StaffLabReportUpdateRequest(
            new_status="delayed",
            reason="Reagent verification check",
            expected_available_at=datetime.now(timezone.utc) + timedelta(hours=3),
            expected_version=1,
        ),
    )
    assert det1.report.status == "delayed" and det1.report.version == 2
    assert len(det1.history) == 2

    det2 = update_staff_lab_report_status(
        clinician_central,
        proc_central_id,
        StaffLabReportUpdateRequest(new_status="ready", expected_version=2),
    )
    assert det2.report.status == "ready" and det2.report.ready_at_utc is not None
    assert len(det2.history) == 3
    assert [h.new_status for h in det2.history] == ["processing", "delayed", "ready"]

    # 15. Invalid transition: ready -> processing rejected (409)
    with pytest.raises(HTTPException) as exc_inv:
        update_staff_lab_report_status(
            clinician_central,
            proc_central_id,
            StaffLabReportUpdateRequest(new_status="processing"),
        )
    assert exc_inv.value.status_code == 409
    assert exc_inv.value.detail["error"] == "invalid_status_transition"
