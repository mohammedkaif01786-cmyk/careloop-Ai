"""Focused unit tests for Phase 9 External Integration Readiness (15 required areas)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.staff_auth import ROLE_PERMISSIONS, StaffPrincipal
from app.integrations.external_event_guard import ExternalEventEnvelope, ExternalEventProcessor
from app.integrations.his_adapter import CareLoopPostgresHISAdapter
from app.integrations.notification_adapter import (
    NotificationDispatchRequest,
    SandboxNotificationAdapter,
)
from app.integrations.status_service import get_integration_status_summary
from app.integrations.telephony_adapter import SandboxTelephonyAdapter


def test_phase9_telephony_sandbox_lifecycle_transfer_and_clinical_safety() -> None:
    adapter = SandboxTelephonyAdapter()
    call = adapter.init_incoming_call(external_call_ref="PSTN-SIM-001", clinic_id="clinic-demo", language_code="en-IN")
    assert call.is_sandbox is True
    assert call.state == "active"

    # Administrative turn requires explicit confirmation
    turn_ok = adapter.receive_speech_input(call_id=call.call_id, transcript="I would like to book an appointment")
    assert turn_ok.clinical_safety_triggered is False
    assert turn_ok.requires_explicit_confirmation is True

    # Clinical emergency preserves India 112 guidance and locks call
    turn_emerg = adapter.receive_speech_input(call_id=call.call_id, transcript="I have severe chest pain and cannot breathe")
    assert turn_emerg.clinical_safety_triggered is True
    assert "112" in turn_emerg.spoken_response
    assert call.clinical_lock_active is True

    # Spoken response & sandbox transfer status remain truthfully marked sandbox
    spoken = adapter.send_spoken_response(call_id=call.call_id, text="Please call 112 immediately.")
    assert spoken["delivery_mode"] == "sandbox_simulated"
    transferred = adapter.request_staff_transfer(call_id=call.call_id, target_queue="clinical_assistance", reason="Emergency handoff")
    assert transferred.transfer_state == "sandbox_transfer_requested"

    cb_ev = adapter.record_callback_event(call_id=call.call_id, callback_reference="CB-SIM-01", outcome="queued")
    assert cb_ev["is_sandbox"] is True

    ended = adapter.terminate_call(call_id=call.call_id)
    assert ended.state == "ended"
    with pytest.raises(HTTPException) as exc_end:
        adapter.receive_speech_input(call_id=call.call_id, transcript="Hello?")
    assert exc_end.value.status_code == 409


def test_phase9_notification_consent_dedup_minimization_failure_and_unknown_outcome() -> None:
    adapter = SandboxNotificationAdapter()

    # Unauthorized recipient rejected (403)
    with pytest.raises(HTTPException) as exc_auth:
        adapter.send_notification(
            NotificationDispatchRequest(
                dedup_key="n-unauth",
                channel="sms",
                event_type="appointment_confirmation",
                recipient_ref="PAT-01",
                recipient_authorized=False,
                communication_consent_given=True,
                language_code="en-IN",
                template_summary="Appointment confirmed.",
            )
        )
    assert exc_auth.value.status_code == 403

    # Missing communication consent rejected (422)
    with pytest.raises(HTTPException) as exc_cons:
        adapter.send_notification(
            NotificationDispatchRequest(
                dedup_key="n-noconsent",
                channel="sms",
                event_type="appointment_confirmation",
                recipient_ref="PAT-01",
                recipient_authorized=True,
                communication_consent_given=False,
                language_code="en-IN",
                template_summary="Appointment confirmed.",
            )
        )
    assert exc_cons.value.status_code == 422

    # Data minimization rejects clinical values or tokens (422)
    with pytest.raises(HTTPException) as exc_min:
        adapter.send_notification(
            NotificationDispatchRequest(
                dedup_key="n-min",
                channel="email",
                event_type="authorized_reminder",
                recipient_ref="PAT-01",
                recipient_authorized=True,
                communication_consent_given=True,
                language_code="en-IN",
                template_summary="Your hemoglobin 11.2 report is ready.",
            )
        )
    assert exc_min.value.status_code == 422

    # Sandbox simulation NEVER marks externally_delivered=True or delivery_confirmed
    req = NotificationDispatchRequest(
        dedup_key="n-ok-1",
        channel="sms",
        event_type="appointment_confirmation",
        recipient_ref="PAT-01",
        recipient_authorized=True,
        communication_consent_given=True,
        language_code="en-IN",
        template_summary="Synthetic demo appointment confirmed for 14-12-2026.",
    )
    r1 = adapter.send_notification(req)
    assert r1.delivery_state == "sandbox_simulated"
    assert r1.externally_delivered is False
    assert r1.deduplicated is False

    # Deduplication returns identical notification_id without re-sending
    r2 = adapter.send_notification(req)
    assert r2.notification_id == r1.notification_id
    assert r2.deduplicated is True

    # Provider failure & unknown external outcome handling
    fail_adapter = SandboxNotificationAdapter(simulate_provider_failure=True)
    rf = fail_adapter.send_notification(req)
    assert rf.delivery_state == "delivery_failed"
    assert rf.externally_delivered is False

    unk_adapter = SandboxNotificationAdapter(simulate_unknown_outcome=True)
    ru = unk_adapter.send_notification(req)
    assert ru.delivery_state == "outcome_unknown_reconcile_required"
    assert ru.externally_delivered is False


def test_phase9_external_event_signature_replay_dedup_and_timeout_reconciliation() -> None:
    secret = "synthetic-test-webhook-secret-only"
    now_ts = int(datetime.now(timezone.utc).timestamp())
    payload = b'{"event":"callback_status"}'

    # Unconfigured signing secret fails closed (503)
    unconf_proc = ExternalEventProcessor(allowed_sources={"sandbox_telephony"}, signing_secrets_by_source={})
    with pytest.raises(HTTPException) as exc_unconf:
        unconf_proc.process_event(
            ExternalEventEnvelope(
                external_event_id="ev-unconf",
                source_provider="sandbox_telephony",
                event_type="call.ended",
                timestamp_epoch=now_ts,
                payload_bytes=payload,
                signature_hex="deadbeef",
            ),
            now_epoch=now_ts,
        )
    assert exc_unconf.value.status_code == 503

    proc = ExternalEventProcessor(
        allowed_sources={"sandbox_telephony"},
        signing_secrets_by_source={"sandbox_telephony": secret},
    )

    # Unauthorized source rejected (403)
    with pytest.raises(HTTPException) as exc_src:
        proc.process_event(
            ExternalEventEnvelope(
                external_event_id="ev-badsrc",
                source_provider="unknown_vendor",
                event_type="call.ended",
                timestamp_epoch=now_ts,
                payload_bytes=payload,
                signature_hex="abc",
            ),
            now_epoch=now_ts,
        )
    assert exc_src.value.status_code == 403

    # Replay outside ±300s rejected (400)
    stale_ts = now_ts - 600
    stale_sig = proc.compute_hmac_sha256(secret, stale_ts, payload)
    with pytest.raises(HTTPException) as exc_rep:
        proc.process_event(
            ExternalEventEnvelope(
                external_event_id="ev-stale",
                source_provider="sandbox_telephony",
                event_type="call.ended",
                timestamp_epoch=stale_ts,
                payload_bytes=payload,
                signature_hex=stale_sig,
            ),
            now_epoch=now_ts,
        )
    assert exc_rep.value.status_code == 400

    # Invalid signature rejected (401)
    with pytest.raises(HTTPException) as exc_sig:
        proc.process_event(
            ExternalEventEnvelope(
                external_event_id="ev-badsig",
                source_provider="sandbox_telephony",
                event_type="call.ended",
                timestamp_epoch=now_ts,
                payload_bytes=payload,
                signature_hex="0" * 64,
            ),
            now_epoch=now_ts,
        )
    assert exc_sig.value.status_code == 401

    # Valid signed event accepted, duplicate ignored, timeout marked reconciliation_pending
    valid_sig = proc.compute_hmac_sha256(secret, now_ts, payload)
    env_ok = ExternalEventEnvelope(
        external_event_id="ev-valid-1",
        source_provider="sandbox_telephony",
        event_type="call.ended",
        timestamp_epoch=now_ts,
        payload_bytes=payload,
        signature_hex=valid_sig,
    )
    out1 = proc.process_event(env_ok, now_epoch=now_ts)
    assert out1.state == "accepted"
    out2 = proc.process_event(env_ok, now_epoch=now_ts)
    assert out2.state == "duplicate_ignored"

    env_to = ExternalEventEnvelope(
        external_event_id="ev-timeout-1",
        source_provider="sandbox_telephony",
        event_type="call.ended",
        timestamp_epoch=now_ts,
        payload_bytes=payload,
        signature_hex=valid_sig,
        attempt_number=1,
    )
    out_to = proc.process_event(env_to, now_epoch=now_ts, simulate_downstream_timeout=True)
    assert out_to.state == "reconciliation_pending"
    assert out_to.requires_reconciliation is True
    assert out_to.retry_allowed is True


def test_phase9_his_adapter_authorization_and_truthful_status_excludes_secrets() -> None:
    his = CareLoopPostgresHISAdapter()
    meta = his.get_metadata()
    assert meta.hl7_fhir_conformance_tested is False
    assert meta.mode == "sandbox_only"

    clinic_a, clinic_b = uuid4(), uuid4()
    sup_a = StaffPrincipal(
        user_id=uuid4(),
        email="sup.p9@careloop.local",
        full_name="Synthetic Sup",
        role="supervisor",
        clinic_id=clinic_a,
        allowed_queues=(),
        is_active=True,
        scope_mode="single_clinic",
        permissions=frozenset(ROLE_PERMISSIONS["supervisor"]),
    )
    his.authorize_clinic_operation(actor=sup_a, clinic_id=clinic_a)
    with pytest.raises(HTTPException) as exc_cross:
        his.authorize_clinic_operation(actor=sup_a, clinic_id=clinic_b)
    assert exc_cross.value.status_code == 403

    with pytest.raises(HTTPException) as exc_unver:
        his.list_patient_lab_report_statuses(session={"consent_status": "pending", "patient_id": None})
    assert exc_unver.value.status_code == 403

    # Truthful integration status panel excludes all credentials/keys/URLs
    status_summary = get_integration_status_summary()
    by_key = {i.integration_key: i for i in status_summary.items}
    assert by_key["telephony_pstn"].status == "sandbox_only"
    assert by_key["sms_gateway"].status == "sandbox_only"
    assert by_key["email_gateway"].status in ("not_configured", "configured_unverified", "active")
    assert by_key["external_his_ehr"].status == "not_configured"
    assert by_key["external_lis"].status == "not_configured"
    assert by_key["browser_voice"].status == "active"

    serialized = json.dumps(status_summary.model_dump())
    for secret_marker in ("sk-proj-", "AIzaSy", "sb_secret_", "service_role", "postgresql://"):
        assert secret_marker not in serialized
