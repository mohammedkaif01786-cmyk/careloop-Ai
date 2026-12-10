import assert from "node:assert/strict";
import test from "node:test";
import { ApiClientError } from "../src/api/client.ts";
import { classifyTurnFailure } from "../src/utils/errorHandling.ts";
import {
  ConfirmationPreconditionError,
  InFlightTurnGuard,
  resolveScopedTurnIdempotencyKey,
} from "../src/utils/idempotency.ts";
import {
  formatTicketDeliveryStateLabel,
  hasUnresolvedBookingOperation,
  reconstructHandoffFromClinicalSafety,
} from "../src/utils/safetyAndRecovery.ts";

test("registration confirmation followed by booking confirmation produces distinct scoped keys in same session", () => {
  const cache: Record<string, string> = {};
  let seq = 0;
  const gen = (prefix: string) => `${prefix}-00000000-${++seq}`;
  const sessionId = "e860e2d3-eb36-419c-b207-361a93f094b9";

  const regKey = resolveScopedTurnIdempotencyKey({
    cache,
    sessionId,
    operationId: "f8f15b01-970b-48ac-b97c-99e87b951c8c",
    payload: {
      message: "Confirm",
      input_channel: "text",
      confirmation_token: "reg_tok_1234567890abcdef",
      confirm_decision: "confirm",
    },
    keyGenerator: gen,
  });

  const bookKey = resolveScopedTurnIdempotencyKey({
    cache,
    sessionId,
    operationId: "354d9467-109c-45d7-b7b1-b34f923ac51e",
    payload: {
      message: "Confirm",
      input_channel: "text",
      confirmation_token: "book_tok_1234567890abcdef",
      confirm_decision: "confirm",
    },
    keyGenerator: gen,
  });

  assert.notEqual(regKey, bookKey);
  assert.equal(regKey, "confirm-00000000-1");
  assert.equal(bookKey, "confirm-00000000-2");
});

test("stable idempotency key reused on identical retry and rejects missing operationId or token locally", () => {
  const cache: Record<string, string> = {};
  let seq = 0;
  const gen = (prefix: string) => `${prefix}-retry-${++seq}`;
  const sessionId = "e860e2d3-eb36-419c-b207-361a93f094b9";
  const opId = "354d9467-109c-45d7-b7b1-b34f923ac51e";

  const payload = {
    message: "Confirm",
    input_channel: "text" as const,
    confirmation_token: "book_tok_abcdef1234567890",
    confirm_decision: "confirm" as const,
  };

  const first = resolveScopedTurnIdempotencyKey({
    cache,
    sessionId,
    operationId: opId,
    payload,
    keyGenerator: gen,
  });

  const retrySame = resolveScopedTurnIdempotencyKey({
    cache,
    sessionId,
    operationId: opId,
    payload,
    keyGenerator: gen,
  });
  assert.equal(first, retrySame);

  // Distinct decision ("reject") must produce a distinct key even on same operationId.
  const rejectKey = resolveScopedTurnIdempotencyKey({
    cache,
    sessionId,
    operationId: opId,
    payload: {
      ...payload,
      message: "Reject",
      confirm_decision: "reject",
    },
    keyGenerator: gen,
  });
  assert.notEqual(first, rejectKey);

  // Missing operationId must throw (never fall back to "op:confirm").
  assert.throws(
    () =>
      resolveScopedTurnIdempotencyKey({
        cache,
        sessionId,
        operationId: null,
        payload,
        keyGenerator: gen,
      }),
    ConfirmationPreconditionError,
  );

  // Missing confirmation token must throw.
  assert.throws(
    () =>
      resolveScopedTurnIdempotencyKey({
        cache,
        sessionId,
        operationId: opId,
        payload: {
          message: "Confirm",
          input_channel: "text",
          confirm_decision: "confirm",
        },
        keyGenerator: gen,
      }),
    ConfirmationPreconditionError,
  );
});

test("duplicate click prevention blocks concurrent same-tick submissions until released", () => {
  const guard = new InFlightTurnGuard();
  assert.equal(guard.tryAcquire(), true);
  assert.equal(guard.isLocked(), true);
  assert.equal(guard.tryAcquire(), false);
  guard.release();
  assert.equal(guard.isLocked(), false);
  assert.equal(guard.tryAcquire(), true);
});

test("HTTP 409 idempotency mismatch and concurrent_turn_conflict produce visible transcript errors and safe recovery behavior", () => {
  const opId = "354d9467-109c-45d7-b7b1-b34f923ac51e";

  const mismatchErr = new ApiClientError(
    "Idempotency-Key already used for a different conversation turn.",
    409,
    "idempotency_payload_mismatch",
  );
  const mismatchPlan = classifyTurnFailure(mismatchErr, opId);
  assert.equal(mismatchPlan.kind, "non_retryable_conflict");
  assert.equal(mismatchPlan.retryable, false);
  assert.equal(mismatchPlan.shouldRecoverSession, true);
  assert.match(mismatchPlan.transcriptMessage, /409 Conflict/i);
  assert.match(mismatchPlan.transcriptMessage, /NOT retried automatically/i);

  const concErr = new ApiClientError(
    "Another turn updated this session concurrently.",
    409,
    "concurrent_turn_conflict",
  );
  const concPlan = classifyTurnFailure(concErr, opId);
  assert.equal(concPlan.kind, "concurrent_conflict_recover");
  assert.equal(concPlan.retryable, false);
  assert.equal(concPlan.shouldRecoverSession, true);
  assert.match(concPlan.transcriptMessage, /Recovering current session state/i);
});

test("expired HTTP 410 confirmation clears pending confirmation and prompts fresh slot selection without retry", () => {
  const expiredErr = new ApiClientError(
    "Booking confirmation token has expired.",
    410,
    "confirmation_expired",
  );
  const expiredPlan = classifyTurnFailure(expiredErr, "354d9467-109c-45d7-b7b1-b34f923ac51e");
  assert.equal(expiredPlan.kind, "expired_confirmation");
  assert.equal(expiredPlan.retryable, false);
  assert.equal(expiredPlan.clearPendingConfirmation, true);
  assert.equal(expiredPlan.shouldRecoverSession, true);
  assert.match(expiredPlan.transcriptMessage, /expired/i);

  // Network/5xx preserves retry AND asks to reconcile existing operation first.
  const netErr = new ApiClientError("Network timeout", 0, "network_error");
  const netPlan = classifyTurnFailure(netErr, "354d9467-109c-45d7-b7b1-b34f923ac51e");
  assert.equal(netPlan.retryable, true);
  assert.equal(netPlan.shouldReconcileOperation, true);
  assert.match(netPlan.transcriptMessage, /Reconcile the existing operation status/i);
});

test("clinical safety ticket states distinguish pending, acknowledged, resolved, and failed without false claims", () => {
  const pendingLabel = formatTicketDeliveryStateLabel("ticket_created_staff_acknowledgement_pending");
  const ackLabel = formatTicketDeliveryStateLabel("staff_acknowledged");
  const resolvedLabel = formatTicketDeliveryStateLabel("ticket_resolved");
  const failedLabel = formatTicketDeliveryStateLabel("ticket_persistence_failed");

  assert.match(pendingLabel, /Pending/i);
  assert.match(ackLabel, /Acknowledged/i);
  assert.match(resolvedLabel, /Resolved/i);
  assert.match(failedLabel, /Failed/i);

  const recoveredPending = reconstructHandoffFromClinicalSafety("sess-1", {
    is_locked_clinical: true,
    emergency_guidance_code: "112",
    guidance_message: "Call 112 immediately.",
    active_handoff_ticket_id: "ticket-123",
    handoff_delivery_state: "ticket_created_staff_acknowledgement_pending",
    destination_queue: "Emergency assistance",
  });
  assert.ok(recoveredPending);
  assert.equal(recoveredPending.persisted, true);
  assert.equal(recoveredPending.staff_acknowledged, false);
  assert.equal(recoveredPending.destination_queue, "Emergency assistance");

  const recoveredFailed = reconstructHandoffFromClinicalSafety("sess-2", {
    is_locked_clinical: true,
    emergency_guidance_code: "112",
    handoff_delivery_state: "ticket_persistence_failed",
    destination_queue: "Emergency assistance",
  });
  assert.ok(recoveredFailed);
  assert.equal(recoveredFailed.persisted, false);
  assert.equal(recoveredFailed.staff_acknowledged, false);
});

test("unresolved HTTP 202 recovery_pending blocks new mutations until reconciled", () => {
  assert.equal(
    hasUnresolvedBookingOperation(
      {
        operation_id: "op-202",
        status: "unknown",
        verified_post_commit: false,
        recovery_pending: true,
        message: "Outcome unknown",
      },
      null,
    ),
    true,
  );

  assert.equal(
    hasUnresolvedBookingOperation(
      {
        operation_id: "op-202",
        status: "verified",
        verified_post_commit: true,
        appointment_id: "appt-1",
        recovery_pending: false,
        message: "Verified",
      },
      null,
    ),
    false,
  );

  assert.equal(hasUnresolvedBookingOperation(null, { operationId: "op-retry" }), true);
});

test("HTTP 401 session expiry clears pending confirmation without session sync loop while HTTP 403 syncs workflow", () => {
  const err401 = new ApiClientError("Session expired.", 401, "session_expired");
  const plan401 = classifyTurnFailure(err401, null, "kn-IN");
  assert.equal(plan401.clearPendingConfirmation, true);
  assert.equal(plan401.shouldRecoverSession, false);
  assert.match(plan401.bannerMessage, /ಅವಧಿ ಮುಗಿದಿದೆ|ಸೆಷನ್/);

  const err403Reg = new ApiClientError(
    "Patient registration is required before booking.",
    403,
    "registration_required",
  );
  const plan403 = classifyTurnFailure(err403Reg, null, "kn-IN");
  assert.equal(plan403.clearPendingConfirmation, true);
  assert.equal(plan403.shouldRecoverSession, true);
  assert.match(plan403.bannerMessage, /ನೋಂದಣಿ/);
  assert.doesNotMatch(plan403.bannerMessage, /ಅವಧಿ ಮುಗಿದಿದೆ/);
});
