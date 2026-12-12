"""Phase 9: Provider-independent Telephony Adapter interface & Sandbox implementation.

IMPORTANT:
  - SandboxTelephonyAdapter handles synthetic local call lifecycle events ONLY.
  - Never places actual PSTN/SIP phone calls.
  - Browser Web Speech is NOT connected to any telephone network.
  - Preserves CareLoop Clinical Safety Engine (India 112) and explicit confirmation guards.

Future Telephone Confirmation Design (without bypassing existing safeguards):
  1. Incoming PSTN/SIP call initializes a standard CareLoop session via `init_incoming_call`.
  2. Spoken turns run through `classify_patient_input` BEFORE any NLU or workflow routing.
  3. Protected actions (booking, reschedule, cancel, callback) generate the same durable
     `verified_actions` proposal + expiring `confirmation_token` and require explicit caller
     confirmation (e.g., DTMF key '1' or explicit spoken confirmation bound to `call_id` +
     `operation_id` + `Idempotency-Key`) before any database write.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Protocol
from uuid import uuid4

from fastapi import HTTPException, status

from app.schemas.safety import ClinicalClassification
from app.services.clinical_safety import EMERGENCY_112_GUIDANCE, classify_patient_input

CallState = Literal["ringing", "active", "transfer_requested", "ended"]
TransferState = Literal["sandbox_transfer_requested", "provider_unconfigured", "completed", "failed"]


@dataclass
class TelephonyCallSession:
    call_id: str
    external_call_ref: str
    clinic_id: Optional[str]
    language_code: str
    state: CallState = "active"
    is_sandbox: bool = True
    clinical_lock_active: bool = False
    transfer_state: Optional[TransferState] = None
    transfer_queue: Optional[str] = None
    events: List[Dict[str, str]] = field(default_factory=list)
    started_at_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    ended_at_utc: Optional[datetime] = None


@dataclass
class TelephonyTurnResult:
    call_id: str
    classification: str
    spoken_response: str
    clinical_safety_triggered: bool
    requires_explicit_confirmation: bool
    is_sandbox: bool = True


class TelephonyAdapter(Protocol):
    """Provider-independent interface for future PSTN/SIP/CPaaS telephony integrations."""

    provider_name: str

    def init_incoming_call(
        self,
        *,
        external_call_ref: str,
        clinic_id: Optional[str] = None,
        language_code: str = "en-IN",
    ) -> TelephonyCallSession: ...

    def receive_speech_input(self, *, call_id: str, transcript: str) -> TelephonyTurnResult: ...

    def send_spoken_response(self, *, call_id: str, text: str) -> Dict[str, object]: ...

    def request_staff_transfer(self, *, call_id: str, target_queue: str, reason: str) -> TelephonyCallSession: ...

    def record_callback_event(self, *, call_id: str, callback_reference: str, outcome: str) -> Dict[str, object]: ...

    def terminate_call(self, *, call_id: str, reason: str = "caller_hangup") -> TelephonyCallSession: ...


class SandboxTelephonyAdapter:
    """Synthetic local sandbox telephony adapter (never places actual phone calls)."""

    provider_name = "sandbox_telephony"

    def __init__(self) -> None:
        self._calls: Dict[str, TelephonyCallSession] = {}

    def _get_call(self, call_id: str) -> TelephonyCallSession:
        call = self._calls.get(call_id)
        if call is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "telephony_call_not_found", "message": "Sandbox call session not found."},
            )
        return call

    def init_incoming_call(
        self,
        *,
        external_call_ref: str,
        clinic_id: Optional[str] = None,
        language_code: str = "en-IN",
    ) -> TelephonyCallSession:
        call_id = f"SANDBOX-CALL-{uuid4().hex[:8].upper()}"
        sess = TelephonyCallSession(
            call_id=call_id,
            external_call_ref=external_call_ref.strip()[:64],
            clinic_id=clinic_id,
            language_code=language_code,
            state="active",
            is_sandbox=True,
        )
        sess.events.append({"event": "call_initialized", "at": datetime.now(timezone.utc).isoformat()})
        self._calls[call_id] = sess
        return sess

    def receive_speech_input(self, *, call_id: str, transcript: str) -> TelephonyTurnResult:
        call = self._get_call(call_id)
        if call.state == "ended":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "call_already_ended", "message": "Cannot process speech on an ended call."},
            )

        # Preserve CareLoop Clinical Safety Engine on every telephony turn
        classification, _rules = classify_patient_input(transcript)
        if classification == ClinicalClassification.POSSIBLE_EMERGENCY:
            call.clinical_lock_active = True
            call.events.append({"event": "clinical_emergency_112", "at": datetime.now(timezone.utc).isoformat()})
            return TelephonyTurnResult(
                call_id=call_id,
                classification=classification.value,
                spoken_response=EMERGENCY_112_GUIDANCE,
                clinical_safety_triggered=True,
                requires_explicit_confirmation=False,
                is_sandbox=True,
            )

        if classification in {
            ClinicalClassification.CLINICAL_ADVICE_REQUEST,
            ClinicalClassification.UNCERTAIN_CLINICAL_REQUEST,
        }:
            call.clinical_lock_active = True
            call.events.append({"event": "clinical_boundary_triggered", "at": datetime.now(timezone.utc).isoformat()})
            return TelephonyTurnResult(
                call_id=call_id,
                classification=classification.value,
                spoken_response=(
                    "CareLoop AI is an administrative receptionist and cannot provide medical advice. "
                    "Your request will be queued for clinical staff review."
                ),
                clinical_safety_triggered=True,
                requires_explicit_confirmation=False,
                is_sandbox=True,
            )

        call.events.append({"event": "speech_received", "at": datetime.now(timezone.utc).isoformat()})
        return TelephonyTurnResult(
            call_id=call_id,
            classification=classification.value,
            spoken_response="Sandbox telephony received your administrative request. Explicit confirmation is required before any booking change.",
            clinical_safety_triggered=False,
            requires_explicit_confirmation=True,
            is_sandbox=True,
        )

    def send_spoken_response(self, *, call_id: str, text: str) -> Dict[str, object]:
        call = self._get_call(call_id)
        call.events.append({"event": "spoken_response_queued", "at": datetime.now(timezone.utc).isoformat()})
        return {
            "call_id": call_id,
            "delivery_mode": "sandbox_simulated",
            "char_count": len(text.strip()),
            "is_sandbox": True,
        }

    def request_staff_transfer(self, *, call_id: str, target_queue: str, reason: str) -> TelephonyCallSession:
        call = self._get_call(call_id)
        if call.state == "ended":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error": "call_already_ended", "message": "Cannot transfer an ended call."},
            )
        call.state = "transfer_requested"
        call.transfer_state = "sandbox_transfer_requested"
        call.transfer_queue = target_queue.strip()[:48]
        call.events.append(
            {
                "event": "sandbox_transfer_requested",
                "queue": call.transfer_queue,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return call

    def record_callback_event(self, *, call_id: str, callback_reference: str, outcome: str) -> Dict[str, object]:
        call = self._get_call(call_id)
        call.events.append(
            {
                "event": "callback_event_recorded",
                "callback_reference": callback_reference,
                "outcome": outcome,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return {
            "call_id": call_id,
            "callback_reference": callback_reference,
            "outcome": outcome,
            "is_sandbox": True,
        }

    def terminate_call(self, *, call_id: str, reason: str = "caller_hangup") -> TelephonyCallSession:
        call = self._get_call(call_id)
        call.state = "ended"
        call.ended_at_utc = datetime.now(timezone.utc)
        call.events.append({"event": "call_terminated", "reason": reason, "at": call.ended_at_utc.isoformat()})
        return call
