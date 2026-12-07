import type {
  BookingOperationResponse,
  ConversationTurnRequest,
  ConversationTurnResponse,
  EmergencyGuidanceAlert,
  HealthStatus,
  SessionCreateRequest,
  SessionCreateResponse,
  SessionRecoverResponse,
  SessionStatusResponse,
} from "../types/api";

const ENV_BASE = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_API_BASE_URL;

export const API_BASE_URL = (ENV_BASE ?? "http://127.0.0.1:8000/api/v1").replace(/\/+$/, "");

export class ApiClientError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly emergencyGuidance: EmergencyGuidanceAlert | null;
  readonly rawDetail: unknown;

  constructor(
    message: string,
    status: number,
    errorCode: string,
    emergencyGuidance: EmergencyGuidanceAlert | null = null,
    rawDetail: unknown = null,
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.errorCode = errorCode;
    this.emergencyGuidance = emergencyGuidance;
    this.rawDetail = rawDetail;
  }
}

function extractEmergencyFromDetail(detail: unknown): EmergencyGuidanceAlert | null {
  if (!detail || typeof detail !== "object") return null;
  const record = detail as Record<string, unknown>;
  if (record.emergency_guidance_shown === true || record.emergency_guidance_code) {
    return {
      code: String(record.emergency_guidance_code ?? "112"),
      message: String(
        record.emergency_guidance ??
          "Possible medical emergency detected. Call 112 immediately or go to the nearest emergency department.",
      ),
      scopeNotice: typeof record.scope_notice === "string" ? record.scope_notice : undefined,
    };
  }
  return null;
}

function formatHttpErrorMessage(status: number, detail: unknown): { code: string; message: string } {
  if (detail && typeof detail === "object") {
    const obj = detail as Record<string, unknown>;
    const code = typeof obj.error === "string" ? obj.error : `http_${status}`;
    if (typeof obj.message === "string") {
      return { code, message: obj.message };
    }
    if (Array.isArray(obj)) {
      const joined = obj
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as Record<string, unknown>).msg)
            : JSON.stringify(item),
        )
        .join("; ");
      return { code: "validation_error", message: joined || `Validation error (${status})` };
    }
  }
  if (typeof detail === "string" && detail.trim()) {
    return { code: `http_${status}`, message: detail };
  }

  switch (status) {
    case 400:
      return { code: "bad_request", message: "Request rejected (missing Idempotency-Key or invalid parameters)." };
    case 401:
      return {
        code: "unauthorized",
        message: "Session credentials are invalid or expired. Please start a new session or provide your token.",
      };
    case 409:
      return {
        code: "conflict",
        message: "Session state conflict or modified Idempotency-Key reuse detected. Recovering latest state is recommended.",
      };
    case 410:
      return {
        code: "confirmation_expired",
        message: "This confirmation token has expired. Please select a slot again to create a fresh proposal.",
      };
    case 413:
      return { code: "payload_too_large", message: "Request exceeds the 16 KB security limit." };
    case 422:
      return {
        code: "validation_error",
        message: "Input validation failed (check message length <= 1000 characters and field formats).",
      };
    case 503:
      return {
        code: "service_unavailable",
        message: "Hospital database temporarily unavailable; request safely failed closed.",
      };
    default:
      return { code: `http_${status}`, message: `Unexpected server error (HTTP ${status}).` };
  }
}

async function parseJsonSafe(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
): Promise<{ status: number; data: T }> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch (err) {
    throw new ApiClientError(
      err instanceof Error
        ? `Network error contacting CareLoop API: ${err.message}`
        : "Network error contacting CareLoop API.",
      0,
      "network_error",
    );
  }

  const body = await parseJsonSafe(response);
  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in (body as Record<string, unknown>)
        ? (body as Record<string, unknown>).detail
        : body;
    const emergency = extractEmergencyFromDetail(detail);
    const parsed = formatHttpErrorMessage(response.status, detail);
    throw new ApiClientError(parsed.message, response.status, parsed.code, emergency, detail);
  }

  return { status: response.status, data: body as T };
}

export const careloopApi = {
  async getHealth(): Promise<HealthStatus> {
    const { data } = await requestJson<HealthStatus>("/health", { method: "GET" });
    return data;
  },

  async createSession(channel: SessionCreateRequest["channel"] = "text"): Promise<SessionCreateResponse> {
    const { data } = await requestJson<SessionCreateResponse>("/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channel }),
    });
    return data;
  },

  async getSessionStatus(sessionId: string, sessionToken: string): Promise<SessionStatusResponse> {
    const { data } = await requestJson<SessionStatusResponse>(`/sessions/${sessionId}`, {
      method: "GET",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async recoverSession(sessionId: string, sessionToken: string): Promise<SessionRecoverResponse> {
    const { data } = await requestJson<SessionRecoverResponse>(`/sessions/${sessionId}/recover`, {
      method: "GET",
      headers: { "X-Session-Token": sessionToken },
    });
    return data;
  },

  async sendConversationTurn(
    payload: ConversationTurnRequest,
    sessionToken: string,
    idempotencyKey: string,
  ): Promise<{ httpStatus: number; data: ConversationTurnResponse }> {
    const { status, data } = await requestJson<ConversationTurnResponse>("/conversation/turn", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session-Token": sessionToken,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify(payload),
    });
    return { httpStatus: status, data };
  },

  async getBookingOperationStatus(
    operationId: string,
    sessionId: string,
    sessionToken: string,
  ): Promise<BookingOperationResponse> {
    const query = new URLSearchParams({ session_id: sessionId });
    const { data } = await requestJson<BookingOperationResponse>(
      `/bookings/operations/${operationId}?${query.toString()}`,
      {
        method: "GET",
        headers: { "X-Session-Token": sessionToken },
      },
    );
    return data;
  },
};
