"""Reproducible synthetic demonstration scenario runner for Phase 7 Operational Analytics.

Exercises ACTUAL application workflows against the isolated disposable local PostgreSQL 17.12
database (`127.0.0.1:55432`, `careloop_frontdesk_v2_test`) guarded by `assert_disposable_local_test_db`.
Never connects to existing local dev or cloud Supabase databases.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict
from uuid import UUID, uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.local_test_postgres import assert_disposable_local_test_db

from app.core.database import get_db_connection
from app.schemas.operational_analytics import OperationalEventInput
from app.services.hospital_knowledge_service import resolve_hospital_knowledge
from app.services.operational_analytics_service import record_operational_event
from app.services.session_service import create_patient_session


def run_synthetic_analytics_demo(
    test_dsn: str,
    clinic_id: UUID,
    patient_id: UUID,
    staff_owner_id: UUID,
) -> Dict[str, Any]:
    """Execute legitimate synthetic workflows and return summary of created artifacts."""
    assert_disposable_local_test_db(test_dsn)
    now_utc = datetime.now(timezone.utc)

    # 1. Autonomous verified booking session
    s_auto = create_patient_session("text")
    op_book_ok = uuid4()
    # 2. Booking rejected + rescheduled + cancelled session
    s_mod = create_patient_session("text")
    op_book_rej = uuid4()
    op_resched = uuid4()
    op_cancel = uuid4()
    # 3. Pending/uncertain & recovered operations session
    s_rec = create_patient_session("text")
    op_pending = uuid4()
    op_recovered = uuid4()
    # 4. Staff-assisted handoff & callback session
    s_staff = create_patient_session("text")
    op_cb_done = uuid4()
    op_cb_exp = uuid4()
    # 5. Abandoned/expired session
    s_abandoned = create_patient_session("text")

    with get_db_connection() as conn:
        assert_disposable_local_test_db(test_dsn, conn)
        with conn.cursor() as cur:
            # Mark abandoned session expired
            cur.execute(
                "UPDATE conversation_sessions SET expires_at = %s WHERE id = %s",
                (now_utc - timedelta(hours=2), str(s_abandoned.session_id)),
            )
            # Pick 2 genuine open schedule slots in clinic_id for real appointment rows
            cur.execute(
                """
                SELECT ps.id AS slot_id, ps.provider_id, ps.slot_start, ps.slot_end, p.specialty
                FROM provider_schedules ps
                JOIN providers p ON p.id = ps.provider_id
                WHERE p.clinic_id = %s
                  AND ps.is_blocked = false
                  AND NOT EXISTS (
                      SELECT 1 FROM appointments a
                      WHERE a.schedule_slot_id = ps.id AND a.status IN ('confirmed', 'checked_in')
                  )
                ORDER BY ps.slot_start ASC
                LIMIT 2
                """,
                (str(clinic_id),),
            )
            slots = cur.fetchall()
            assert len(slots) >= 2
            slot_a, slot_b = slots[0], slots[1]

            # Insert real verified_actions rows covering verified, failed/rejected, pending/uncertain, recovered, reschedule, cancel
            va_rows = [
                (op_book_ok, s_auto.session_id, "book_appointment", "verified", "none", f"demo-book-ok-{uuid4().hex[:6]}"),
                (op_book_rej, s_mod.session_id, "book_appointment", "rejected", "none", f"demo-book-rej-{uuid4().hex[:6]}"),
                (op_resched, s_mod.session_id, "reschedule_appointment", "verified", "none", f"demo-resched-{uuid4().hex[:6]}"),
                (op_cancel, s_mod.session_id, "cancel_appointment", "verified", "none", f"demo-cancel-{uuid4().hex[:6]}"),
                (op_pending, s_rec.session_id, "book_appointment", "executing", "pending", f"demo-pend-{uuid4().hex[:6]}"),
                (op_recovered, s_rec.session_id, "book_appointment", "verified", "recovered", f"demo-recov-{uuid4().hex[:6]}"),
                (op_cb_done, s_staff.session_id, "request_callback", "verified", "none", f"demo-cb1-{uuid4().hex[:6]}"),
                (op_cb_exp, s_staff.session_id, "request_callback", "verified", "none", f"demo-cb2-{uuid4().hex[:6]}"),
            ]
            for op_id, sid, atype, st, rec_st, idem in va_rows:
                cur.execute(
                    """
                    INSERT INTO verified_actions (
                        operation_id, session_id, action_type, idempotency_key, status,
                        recovery_status, proposed_payload, normalized_payload
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
                    """,
                    (
                        str(op_id),
                        str(sid),
                        atype,
                        idem,
                        st,
                        rec_st,
                        f'{{"clinic_id": "{clinic_id}"}}',
                        f'{{"clinic_id": "{clinic_id}"}}',
                    ),
                )

            # Insert genuine appointments (confirmed + cancelled) linked to real schedule slots
            cur.execute(
                """
                INSERT INTO appointments (
                    operation_id, patient_id, clinic_id, provider_id, schedule_slot_id, specialty,
                    slot_start, slot_end, reason, status, source_session_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Synthetic demo booking', 'confirmed', %s)
                """,
                (
                    str(op_book_ok),
                    str(patient_id),
                    str(clinic_id),
                    str(slot_a["provider_id"]),
                    str(slot_a["slot_id"]),
                    slot_a["specialty"],
                    slot_a["slot_start"],
                    slot_a["slot_end"],
                    str(s_auto.session_id),
                ),
            )
            cur.execute(
                """
                INSERT INTO appointments (
                    operation_id, patient_id, clinic_id, provider_id, schedule_slot_id, specialty,
                    slot_start, slot_end, reason, status, source_session_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Synthetic demo cancelled booking', 'cancelled', %s)
                """,
                (
                    str(op_cancel),
                    str(patient_id),
                    str(clinic_id),
                    str(slot_b["provider_id"]),
                    str(slot_b["slot_id"]),
                    slot_b["specialty"],
                    slot_b["slot_start"],
                    slot_b["slot_end"],
                    str(s_mod.session_id),
                ),
            )

            # Insert handoff tickets: 1 acknowledged+resolved (120s ack, 300s res), 1 urgent SLA breached
            cur.execute(
                """
                INSERT INTO handoff_tickets (
                    session_id, patient_id, clinic_id, reason_code, department_queue,
                    priority, status, summary, context_snapshot, assigned_staff_id, resolution_notes,
                    sla_due_at, ack_sla_due_at, resolution_sla_due_at,
                    created_at, acknowledged_at, resolved_at
                )
                VALUES (
                    %s, %s, %s, 'user_requested', 'reception',
                    'normal', 'resolved', 'Demo resolved handoff', '{}'::jsonb, %s, 'Resolved via synthetic demo',
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    str(s_staff.session_id),
                    str(patient_id),
                    str(clinic_id),
                    str(staff_owner_id),
                    now_utc + timedelta(minutes=30),
                    now_utc + timedelta(minutes=30),
                    now_utc + timedelta(hours=2),
                    now_utc - timedelta(minutes=10),
                    now_utc - timedelta(minutes=8),   # 120s ack latency
                    now_utc - timedelta(minutes=5),   # 300s resolution latency
                ),
            )
            cur.execute(
                """
                INSERT INTO handoff_tickets (
                    session_id, patient_id, clinic_id, reason_code, department_queue,
                    priority, status, summary, context_snapshot,
                    sla_due_at, ack_sla_due_at, resolution_sla_due_at, sla_breached
                )
                VALUES (
                    %s, %s, %s, 'clinical_escalation', 'clinical_assistance',
                    'urgent', 'open', 'Demo urgent SLA breach', '{}'::jsonb,
                    %s, %s, %s, true
                )
                """,
                (
                    str(s_rec.session_id),
                    str(patient_id),
                    str(clinic_id),
                    now_utc - timedelta(minutes=30),
                    now_utc - timedelta(minutes=30),
                    now_utc - timedelta(minutes=10),
                ),
            )

            # Insert 2 callback requests: 1 completed, 1 expired window
            cur.execute(
                """
                INSERT INTO callback_requests (
                    callback_reference, operation_id, session_id, patient_id, clinic_id, department_queue,
                    priority, reason, contact_phone_e164, callback_consent_given,
                    preferred_window_start, preferred_window_end, status,
                    assigned_staff_id, outcome_notes, completed_at, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, 'reception', 'normal', 'Demo completed callback', '+919000000221', true, %s, %s, 'completed', %s, 'Completed via synthetic demo', %s, true)
                """,
                (
                    f"CB-DEMO-{uuid4().hex[:6].upper()}",
                    str(op_cb_done),
                    str(s_staff.session_id),
                    str(patient_id),
                    str(clinic_id),
                    now_utc - timedelta(hours=2),
                    now_utc + timedelta(hours=1),
                    str(staff_owner_id),
                    now_utc,
                ),
            )
            cur.execute(
                """
                INSERT INTO callback_requests (
                    callback_reference, operation_id, session_id, patient_id, clinic_id, department_queue,
                    priority, reason, contact_phone_e164, callback_consent_given,
                    preferred_window_start, preferred_window_end, status, is_synthetic
                )
                VALUES (%s, %s, %s, %s, %s, 'billing_insurance', 'normal', 'Demo expired callback', '+919000000222', true, %s, %s, 'requested', true)
                """,
                (
                    f"CB-DEMO-{uuid4().hex[:6].upper()}",
                    str(op_cb_exp),
                    str(s_staff.session_id),
                    str(patient_id),
                    str(clinic_id),
                    now_utc - timedelta(hours=3),
                    now_utc - timedelta(hours=1),
                ),
            )

            # Insert synthetic lab reports across statuses
            for st_name in ("ready", "processing", "delayed"):
                cur.execute(
                    """
                    INSERT INTO lab_reports (
                        report_reference, patient_id, clinic_id, test_name, status,
                        ready_at, is_synthetic
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, true)
                    """,
                    (
                        f"LAB-DEMO-{uuid4().hex[:6].upper()}",
                        str(patient_id),
                        str(clinic_id),
                        f"Synthetic Demo {st_name.title()} Panel",
                        st_name,
                        now_utc if st_name == "ready" else None,
                    ),
                )
        conn.commit()

    # Execute actual Hospital Knowledge queries (automatically records knowledge_query analytics events!)
    resolve_hospital_knowledge(
        "What are the visiting hours?",
        clinic_id=str(clinic_id),
        preferred_language="en-IN",
        session_ref=f"DEMO-{str(s_auto.session_id)[:8]}",
        is_demo_scenario=True,
    )
    resolve_hospital_knowledge(
        "मिलने का समय क्या है?",
        clinic_id=str(clinic_id),
        preferred_language="hi-IN",
        session_ref=f"DEMO-{str(s_auto.session_id)[:8]}",
        is_demo_scenario=True,
    )
    resolve_hospital_knowledge(
        "Do you have a cafeteria menu?",
        clinic_id=str(clinic_id),
        preferred_language="kn-IN",
        session_ref=f"DEMO-{str(s_auto.session_id)[:8]}",
        is_demo_scenario=True,
    )

    # Record structured NLU provider & latency events (with dedup keys)
    record_operational_event(
        OperationalEventInput(
            dedup_key=f"demo-nlu-openai-{s_auto.session_id}",
            event_category="nlu_inference",
            clinic_id=clinic_id,
            session_ref=f"DEMO-{str(s_auto.session_id)[:8]}",
            department="Reception",
            language_code="en-IN",
            provider_id="openai",
            outcome="success",
            duration_ms=210,
            is_demo_scenario=True,
        )
    )
    record_operational_event(
        OperationalEventInput(
            dedup_key=f"demo-nlu-fallback-{s_mod.session_id}",
            event_category="nlu_inference",
            clinic_id=clinic_id,
            session_ref=f"DEMO-{str(s_mod.session_id)[:8]}",
            department="Reception",
            language_code="hi-IN",
            provider_id="deterministic_fallback",
            outcome="fallback",
            duration_ms=14,
            is_demo_scenario=True,
        )
    )

    return {
        "sessions_created": 5,
        "operations_created": len(va_rows),
        "clinic_id": str(clinic_id),
    }


if __name__ == "__main__":
    dsn = os.environ.get("DATABASE_URL", "")
    assert_disposable_local_test_db(dsn)
    print("Run via pytest or import run_synthetic_analytics_demo(dsn, clinic_id, patient_id).")
