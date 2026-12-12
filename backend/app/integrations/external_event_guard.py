"""Phase 9: Secure External Event Reliability & Replay Protection Guard.

Provides reusable verification primitives for future provider webhooks/callbacks without
exposing unnecessary public webhook endpoints today:
  - Allowlisted authorized source validation.
  - HMAC-SHA256 signature verification (fails closed when signing secret is unconfigured!).
  - Timestamp replay-window protection (±300s).
  - Duplicate event ID deduplication.
  - Bounded retry tracking & unknown-outcome reconciliation state.
  - Structured audit evidence without storing secrets or raw payloads.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Set

from fastapi import HTTPException, status

ExternalEventState = Literal[
    "accepted",
    "duplicate_ignored",
    "reconciliation_pending",
    "rejected_unconfigured_signature",
    "rejected_invalid_signature",
    "rejected_replay_window",
    "rejected_unauthorized_source",
]


@dataclass
class ExternalEventEnvelope:
    external_event_id: str
    source_provider: str
    event_type: str
    timestamp_epoch: int
    payload_bytes: bytes
    signature_hex: Optional[str] = None
    attempt_number: int = 1


@dataclass
class ExternalEventOutcome:
    external_event_id: str
    source_provider: str
    state: ExternalEventState
    requires_reconciliation: bool = False
    retry_allowed: bool = False
    audit_note: str = ""
    processed_at_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class ExternalEventProcessor:
    """Fail-closed external event verifier with replay protection, deduplication & bounded retries."""

    MAX_REPLAY_SKEW_SECONDS = 300
    MAX_RETRY_ATTEMPTS = 3

    def __init__(
        self,
        *,
        allowed_sources: Set[str],
        signing_secrets_by_source: Optional[Dict[str, str]] = None,
    ) -> None:
        self._allowed_sources = {s.lower() for s in allowed_sources}
        self._secrets = {k.lower(): v for k, v in (signing_secrets_by_source or {}).items() if v}
        self._seen_event_ids: Set[str] = set()
        self.audit_log: List[ExternalEventOutcome] = []

    @staticmethod
    def compute_hmac_sha256(secret: str, timestamp_epoch: int, payload_bytes: bytes) -> str:
        msg = f"{timestamp_epoch}.".encode("utf-8") + payload_bytes
        return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def process_event(
        self,
        env: ExternalEventEnvelope,
        *,
        now_epoch: Optional[int] = None,
        simulate_downstream_timeout: bool = False,
    ) -> ExternalEventOutcome:
        src = env.source_provider.strip().lower()
        now_ts = int(now_epoch if now_epoch is not None else datetime.now(timezone.utc).timestamp())

        if src not in self._allowed_sources:
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="rejected_unauthorized_source",
                audit_note="Source provider is not in allowlist.",
            )
            self.audit_log.append(out)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": out.state})

        secret = self._secrets.get(src)
        if not secret:
            # Fail closed: never accept unsigned external events when credentials are unconfigured!
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="rejected_unconfigured_signature",
                audit_note="Provider signing secret is not configured; capability unconfigured.",
            )
            self.audit_log.append(out)
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"error": out.state})

        if abs(now_ts - int(env.timestamp_epoch)) > self.MAX_REPLAY_SKEW_SECONDS:
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="rejected_replay_window",
                audit_note="Event timestamp outside ±300s replay protection window.",
            )
            self.audit_log.append(out)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": out.state})

        expected_sig = self.compute_hmac_sha256(secret, env.timestamp_epoch, env.payload_bytes)
        if not env.signature_hex or not hmac.compare_digest(expected_sig, env.signature_hex.strip().lower()):
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="rejected_invalid_signature",
                audit_note="HMAC-SHA256 signature verification failed.",
            )
            self.audit_log.append(out)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail={"error": out.state})

        if env.external_event_id in self._seen_event_ids:
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="duplicate_ignored",
                audit_note="Duplicate external_event_id deduplicated safely.",
            )
            self.audit_log.append(out)
            return out

        if simulate_downstream_timeout:
            out = ExternalEventOutcome(
                external_event_id=env.external_event_id,
                source_provider=src,
                state="reconciliation_pending",
                requires_reconciliation=True,
                retry_allowed=env.attempt_number < self.MAX_RETRY_ATTEMPTS,
                audit_note="Downstream timeout; marked for bounded retry and unknown-outcome reconciliation.",
            )
            self.audit_log.append(out)
            return out

        self._seen_event_ids.add(env.external_event_id)
        out = ExternalEventOutcome(
            external_event_id=env.external_event_id,
            source_provider=src,
            state="accepted",
            audit_note=f"Verified external event '{env.event_type}' accepted.",
        )
        self.audit_log.append(out)
        return out
