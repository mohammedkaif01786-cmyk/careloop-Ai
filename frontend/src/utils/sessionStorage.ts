/**
 * Demonstration session credential persistence in browser sessionStorage.
 *
 * Security Limitations (Documented for CODERED '26 Prototype):
 * - sessionStorage is scoped to a single browser tab/origin and clears when the tab closes.
 * - Storing bearer tokens in Web Storage would be exposed to XSS if third-party scripts ran on the origin.
 * - Production clinical deployments should use HttpOnly, Secure, SameSite cookies with rotating refresh tokens.
 */

export interface StoredSessionCredentials {
  sessionId: string;
  sessionToken: string;
  expiresAt: string;
  lastOperationId?: string;
}

const STORAGE_KEY = "careloop_ai_demo_session_v1";

export function loadStoredSession(): StoredSessionCredentials | null {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredSessionCredentials>;
    if (!parsed.sessionId || !parsed.sessionToken) return null;
    return {
      sessionId: parsed.sessionId,
      sessionToken: parsed.sessionToken,
      expiresAt: parsed.expiresAt ?? "",
      lastOperationId: parsed.lastOperationId,
    };
  } catch {
    return null;
  }
}

export function saveStoredSession(creds: StoredSessionCredentials): void {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(creds));
  } catch {
    // Ignore storage quota or restricted context failures without crashing UI.
  }
}

export function clearStoredSession(): void {
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // No-op
  }
}

export function generateIdempotencyKey(prefix = "turn"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}
