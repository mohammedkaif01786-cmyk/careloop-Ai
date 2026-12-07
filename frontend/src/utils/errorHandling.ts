interface ApiErrorLike {
  name?: string;
  status?: number;
  errorCode?: string;
  message?: string;
}

function asApiErrorLike(err: unknown): Required<Pick<ApiErrorLike, "status" | "errorCode" | "message">> | null {
  if (!err || typeof err !== "object") return null;
  const candidate = err as ApiErrorLike;
  if (typeof candidate.status === "number" && typeof candidate.errorCode === "string") {
    return {
      status: candidate.status,
      errorCode: candidate.errorCode,
      message: typeof candidate.message === "string" ? candidate.message : "Request failed.",
    };
  }
  return null;
}

export type TurnFailureKind =
  | "non_retryable_conflict"
  | "concurrent_conflict_recover"
  | "expired_confirmation"
  | "reconcile_and_retry"
  | "validation_or_auth";

export interface ClassifiedTurnFailure {
  kind: TurnFailureKind;
  status: number;
  errorCode: string;
  retryable: boolean;
  shouldRecoverSession: boolean;
  shouldReconcileOperation: boolean;
  clearPendingConfirmation: boolean;
  bannerMessage: string;
  transcriptMessage: string;
}

export function classifyTurnFailure(
  err: unknown,
  pendingOperationId?: string | null,
): ClassifiedTurnFailure {
  const apiErr = asApiErrorLike(err);
  if (!apiErr) {
    const fallbackMsg =
      err instanceof Error ? err.message : "Unexpected error communicating with CareLoop AI backend.";
    return {
      kind: "validation_or_auth",
      status: 0,
      errorCode: "client_error",
      retryable: false,
      shouldRecoverSession: false,
      shouldReconcileOperation: false,
      clearPendingConfirmation: false,
      bannerMessage: fallbackMsg,
      transcriptMessage: `Request could not be submitted: ${fallbackMsg}`,
    };
  }

  const { status, errorCode, message } = apiErr;

  if (status === 409 && errorCode === "idempotency_payload_mismatch") {
    return {
      kind: "non_retryable_conflict",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage:
        "HTTP 409 Conflict (idempotency_payload_mismatch): This confirmation request conflicted with an earlier Idempotency-Key. It was NOT retried automatically; syncing current session state.",
    };
  }

  if (status === 409 && errorCode === "concurrent_turn_conflict") {
    return {
      kind: "concurrent_conflict_recover",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage:
        "HTTP 409 Conflict (concurrent_turn_conflict): Another update modified this session concurrently. Recovering current session state before continuing.",
    };
  }

  if (status === 410 || errorCode === "confirmation_expired") {
    return {
      kind: "expired_confirmation",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: false,
      clearPendingConfirmation: true,
      bannerMessage: `HTTP ${status} (${errorCode}): ${message}`,
      transcriptMessage:
        "Confirmation expired (HTTP 410): This single-use confirmation token is no longer valid. No booking was committed; please select an appointment slot again.",
    };
  }

  if (status === 409 && errorCode === "confirmation_token_already_consumed") {
    return {
      kind: "expired_confirmation",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: true,
      bannerMessage: `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage:
        "Confirmation token already consumed (HTTP 409): Checking session and operation status before proceeding.",
    };
  }

  if (status === 409) {
    return {
      kind: "non_retryable_conflict",
      status,
      errorCode,
      retryable: false,
      shouldRecoverSession: true,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: `HTTP 409 (${errorCode}): ${message}`,
      transcriptMessage: `Request conflict (HTTP 409 · ${errorCode}): ${message}`,
    };
  }

  if (status === 0 || status >= 500) {
    return {
      kind: "reconcile_and_retry",
      status,
      errorCode,
      retryable: true,
      shouldRecoverSession: false,
      shouldReconcileOperation: Boolean(pendingOperationId),
      clearPendingConfirmation: false,
      bannerMessage: `HTTP ${status || "NET"} (${errorCode}): ${message}`,
      transcriptMessage: `Network or server uncertainty (HTTP ${status || "NET"}): Original Idempotency-Key preserved. ${
        pendingOperationId
          ? "Reconcile the existing operation status first before retrying."
          : "You may safely retry this exact request."
      }`,
    };
  }

  return {
    kind: "validation_or_auth",
    status,
    errorCode,
    retryable: false,
    shouldRecoverSession: false,
    shouldReconcileOperation: false,
    clearPendingConfirmation: false,
    bannerMessage: `HTTP ${status} (${errorCode}): ${message}`,
    transcriptMessage: `Request notice (HTTP ${status} · ${errorCode}): ${message}`,
  };
}
