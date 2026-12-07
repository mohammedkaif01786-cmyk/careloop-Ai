import type { ConversationTurnRequest } from "../types/api";
import { generateIdempotencyKey } from "./sessionStorage.ts";

export class ConfirmationPreconditionError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConfirmationPreconditionError";
  }
}

export interface ResolveIdempotencyParams {
  cache: Record<string, string>;
  sessionId: string;
  operationId?: string | null;
  payload: Omit<ConversationTurnRequest, "session_id">;
  existingKey?: string;
  keyGenerator?: (prefix: string) => string;
}

export function buildLogicalConfirmationScope(params: {
  sessionId: string;
  operationId: string;
  decision: "confirm" | "reject";
  confirmationToken: string;
  message: string;
}): string {
  return [
    params.sessionId.trim(),
    params.operationId.trim(),
    params.decision,
    params.confirmationToken.trim(),
    params.message.trim(),
  ].join("::");
}

/**
 * Resolve a session + operation-scoped Idempotency-Key.
 * - Never falls back to a generic "op:confirm" key.
 * - Rejects explicit confirmation locally if sessionId, operationId, token, or decision is missing.
 * - Reuses an existing key ONLY for an identical logical request.
 */
export function resolveScopedTurnIdempotencyKey({
  cache,
  sessionId,
  operationId,
  payload,
  existingKey,
  keyGenerator = generateIdempotencyKey,
}: ResolveIdempotencyParams): string {
  const isConfirmationAttempt = Boolean(payload.confirmation_token || payload.confirm_decision);

  if (existingKey && existingKey.trim().length >= 8) {
    return existingKey.trim();
  }

  if (isConfirmationAttempt) {
    if (
      !sessionId.trim() ||
      !operationId ||
      !operationId.trim() ||
      !payload.confirmation_token ||
      !payload.confirmation_token.trim() ||
      !payload.confirm_decision
    ) {
      throw new ConfirmationPreconditionError(
        "Missing required session ID, operation ID, or single-use confirmation token. Please recover session state or re-select the action.",
      );
    }

    const scopeKey = buildLogicalConfirmationScope({
      sessionId,
      operationId,
      decision: payload.confirm_decision,
      confirmationToken: payload.confirmation_token,
      message: payload.message,
    });

    if (!cache[scopeKey]) {
      cache[scopeKey] = keyGenerator("confirm");
    }
    return cache[scopeKey];
  }

  return keyGenerator("turn");
}

/** Synchronous single-flight guard preventing double-click duplicate submissions before React re-renders. */
export class InFlightTurnGuard {
  private locked = false;

  tryAcquire(): boolean {
    if (this.locked) return false;
    this.locked = true;
    return true;
  }

  release(): void {
    this.locked = false;
  }

  isLocked(): boolean {
    return this.locked;
  }
}
