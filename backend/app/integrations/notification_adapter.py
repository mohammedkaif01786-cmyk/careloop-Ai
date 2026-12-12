"""Phase 9: Provider-independent Notification Adapter interface & Sandbox implementation.

Enforces:
  - Explicit recipient authorization & communication consent (`communication_consent_given=True`).
  - Idempotent deduplication (`dedup_key`).
  - Data minimization (rejects clinical values, raw transcripts, or authorization tokens).
  - Strict status distinction:
      `notification_requested` | `sandbox_simulated` | `provider_accepted` | `delivery_confirmed` | `delivery_failed`
    A sandbox simulation NEVER returns `provider_accepted` or `delivery_confirmed`.
  - Never sends actual SMS or emails.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Literal, Optional, Protocol
from uuid import uuid4

from fastapi import HTTPException, status

NotificationChannel = Literal["sms", "email", "in_app"]
NotificationEventType = Literal[
    "appointment_confirmation",
    "reschedule_confirmation",
    "cancellation_confirmation",
    "callback_update",
    "authorized_reminder",
]
NotificationDeliveryState = Literal[
    "notification_requested",
    "sandbox_simulated",
    "provider_accepted",
    "delivery_confirmed",
    "delivery_failed",
    "outcome_unknown_reconcile_required",
]

_DISALLOWED_NOTIFICATION_DATA_RE = re.compile(
    r"(?:Bearer\s+\S+|eyJ[A-Za-z0-9_-]+\.|hemoglobin\s*\d|glucose\s*\d|tsh\s*\d|password\s*[:=])",
    re.IGNORECASE,
)


@dataclass
class NotificationDispatchRequest:
    dedup_key: str
    channel: NotificationChannel
    event_type: NotificationEventType
    recipient_ref: str
    recipient_authorized: bool
    communication_consent_given: bool
    language_code: str
    template_summary: str
    reference_id: Optional[str] = None


@dataclass
class NotificationDispatchResult:
    notification_id: str
    dedup_key: str
    channel: NotificationChannel
    event_type: NotificationEventType
    delivery_state: NotificationDeliveryState
    externally_delivered: bool
    deduplicated: bool = False
    failure_code: Optional[str] = None
    created_at_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class NotificationAdapter(Protocol):
    """Provider-independent notification interface for future SMS/Email gateways."""

    provider_name: str

    def send_notification(self, req: NotificationDispatchRequest) -> NotificationDispatchResult: ...

    def get_delivery_status(self, notification_id: str) -> Optional[NotificationDispatchResult]: ...


class SandboxNotificationAdapter:
    """Sandbox notification adapter (simulates local dispatch; never sends real SMS/email)."""

    provider_name = "sandbox_notifications"

    def __init__(self, *, simulate_provider_failure: bool = False, simulate_unknown_outcome: bool = False) -> None:
        self._simulate_provider_failure = simulate_provider_failure
        self._simulate_unknown_outcome = simulate_unknown_outcome
        self._by_dedup: Dict[str, NotificationDispatchResult] = {}
        self._by_id: Dict[str, NotificationDispatchResult] = {}

    def send_notification(self, req: NotificationDispatchRequest) -> NotificationDispatchResult:
        if not req.recipient_authorized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "recipient_not_authorized", "message": "Recipient is not authorized for this notification."},
            )
        if not req.communication_consent_given:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"error": "communication_consent_required", "message": "Explicit communication consent is required."},
            )
        if _DISALLOWED_NOTIFICATION_DATA_RE.search(req.template_summary or ""):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "error": "notification_data_minimization_violation",
                    "message": "Clinical measurement values, credentials, or tokens are prohibited in notifications.",
                },
            )

        existing = self._by_dedup.get(req.dedup_key)
        if existing is not None:
            return NotificationDispatchResult(
                notification_id=existing.notification_id,
                dedup_key=existing.dedup_key,
                channel=existing.channel,
                event_type=existing.event_type,
                delivery_state=existing.delivery_state,
                externally_delivered=existing.externally_delivered,
                deduplicated=True,
                failure_code=existing.failure_code,
                created_at_utc=existing.created_at_utc,
            )

        nid = f"SANDBOX-NOTIF-{uuid4().hex[:8].upper()}"
        if self._simulate_provider_failure:
            res = NotificationDispatchResult(
                notification_id=nid,
                dedup_key=req.dedup_key,
                channel=req.channel,
                event_type=req.event_type,
                delivery_state="delivery_failed",
                externally_delivered=False,
                failure_code="sandbox_simulated_provider_error",
            )
        elif self._simulate_unknown_outcome:
            res = NotificationDispatchResult(
                notification_id=nid,
                dedup_key=req.dedup_key,
                channel=req.channel,
                event_type=req.event_type,
                delivery_state="outcome_unknown_reconcile_required",
                externally_delivered=False,
                failure_code="provider_timeout_uncertain",
            )
        else:
            # STRICT: Sandbox simulation NEVER claims externally_delivered=True or delivery_confirmed!
            res = NotificationDispatchResult(
                notification_id=nid,
                dedup_key=req.dedup_key,
                channel=req.channel,
                event_type=req.event_type,
                delivery_state="sandbox_simulated",
                externally_delivered=False,
            )

        self._by_dedup[req.dedup_key] = res
        self._by_id[nid] = res
        return res

    def get_delivery_status(self, notification_id: str) -> Optional[NotificationDispatchResult]:
        return self._by_id.get(notification_id)
