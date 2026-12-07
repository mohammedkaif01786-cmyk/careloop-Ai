import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import { EmergencyGuidanceBanner } from "../components/EmergencyGuidanceBanner";
import { JourneyProgress } from "../components/JourneyProgress";
import { RecoveryAndSessionDrawer } from "../components/RecoveryAndSessionDrawer";
import { StageActionPanel, type TurnDispatchOptions } from "../components/StageActionPanel";
import { VoiceControlsBar } from "../components/VoiceControlsBar";
import type {
  AvailableSlotItem,
  BookingOperationResponse,
  ChatTranscriptEntry,
  ConversationTurnRequest,
  ConversationTurnResponse,
  EmergencyGuidanceAlert,
  HandoffTicketResult,
  PendingConfirmationPayload,
  SessionRecoverResponse,
  SessionStatusResponse,
  WorkflowStage,
} from "../types/api";
import { classifyTurnFailure } from "../utils/errorHandling";
import {
  ConfirmationPreconditionError,
  InFlightTurnGuard,
  resolveScopedTurnIdempotencyKey,
} from "../utils/idempotency";
import {
  clearStoredSession,
  loadStoredSession,
  saveStoredSession,
} from "../utils/sessionStorage";
import {
  hasUnresolvedBookingOperation,
  reconstructHandoffFromClinicalSafety,
} from "../utils/safetyAndRecovery.ts";
import {
  extractTranscriptParts,
  getSpeechRecognitionCtor,
  isSpeechSynthesisSupported,
  mapRecognitionError,
  resolveEffectiveVoiceStatus,
  speakSanitizedResponse,
  type SpeechLocale,
  type SpeechRecognitionInstanceLike,
} from "../utils/voiceController.ts";

function mapFsmToStage(fsm: string, collected: Record<string, unknown>): WorkflowStage {
  switch (fsm) {
    case "GREETING":
      return "GREETING";
    case "CONSENT":
      return "CONSENT";
    case "IDENTIFYING":
    case "REGISTERING":
      return "REGISTRATION";
    case "CONFIRMING_REGISTRATION":
      return "REGISTRATION_CONFIRMATION";
    case "CONFIRMING_BOOKING":
      return "BOOKING_CONFIRMATION";
    case "BOOKED":
      return "VERIFIED_BOOKING";
    case "ESCALATED":
      return "ESCALATED";
    case "HANDOFF":
      return "HANDOFF";
    case "SLOT_SELECTION":
      return collected.specialty ? "SLOT_SELECTION" : "DEPARTMENT_SELECTION";
    default:
      return "GREETING";
  }
}

export function PatientPortalPage() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessionToken, setSessionToken] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);

  const [sessionStatus, setSessionStatus] = useState<SessionStatusResponse | null>(null);
  const [recoveryData, setRecoveryData] = useState<SessionRecoverResponse | null>(null);
  const [lastTurnResponse, setLastTurnResponse] = useState<ConversationTurnResponse | null>(null);
  const [pendingConfirmation, setPendingConfirmation] =
    useState<PendingConfirmationPayload | null>(null);
  const [availableSlots, setAvailableSlots] = useState<AvailableSlotItem[]>([]);
  const [bookingResult, setBookingResult] = useState<BookingOperationResponse | null>(null);
  const [handoffResult, setHandoffResult] = useState<HandoffTicketResult | null>(null);
  const [operationIdInput, setOperationIdInput] = useState("");

  const [emergencyAlert, setEmergencyAlert] = useState<EmergencyGuidanceAlert | null>(null);
  const [isLockedClinical, setIsLockedClinical] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [stageError, setStageError] = useState<string | null>(null);

  const [transcript, setTranscript] = useState<ChatTranscriptEntry[]>([]);
  const [draftMessage, setDraftMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingRetry, setPendingRetry] = useState<{
    payload: Omit<ConversationTurnRequest, "session_id">;
    idempotencyKey: string;
    operationId?: string | null;
  } | null>(null);

  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const confirmIdemKeysRef = useRef<Record<string, string>>({});
  const inFlightGuardRef = useRef(new InFlightTurnGuard());
  const pendingConfirmationRef = useRef<PendingConfirmationPayload | null>(null);
  pendingConfirmationRef.current = pendingConfirmation;

  // Phase 5 Voice state
  const recognitionCtor = getSpeechRecognitionCtor();
  const recognitionSupported = Boolean(recognitionCtor);
  const ttsSupported = isSpeechSynthesisSupported();
  const [speechLocale, setSpeechLocale] = useState<SpeechLocale>("en-IN");
  const [listening, setListening] = useState(false);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [interimTranscript, setInterimTranscript] = useState("");
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [inputChannelForDraft, setInputChannelForDraft] = useState<"voice" | "text">("text");
  const [lastLiveAssistantReply, setLastLiveAssistantReply] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionInstanceLike | null>(null);
  const ttsEnabledRef = useRef(ttsEnabled);
  ttsEnabledRef.current = ttsEnabled;
  const speechLocaleRef = useRef(speechLocale);
  speechLocaleRef.current = speechLocale;

  const stopListening = useCallback(() => {
    const rec = recognitionRef.current;
    if (rec) {
      recognitionRef.current = null;
      try {
        rec.abort();
      } catch {
        // Ignore browser abort errors
      }
    }
    setListening(false);
    setInterimTranscript("");
  }, []);

  const stopSpeaking = useCallback(() => {
    if (typeof window !== "undefined" && window.speechSynthesis) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore
      }
    }
    setSpeaking(false);
  }, []);

  const speakAssistantReply = useCallback(
    (text: string, forceSpeak = false) => {
      if (!text.trim()) return;
      setLastLiveAssistantReply(text);
      if (!forceSpeak && !ttsEnabledRef.current) return;
      speakSanitizedResponse(text, speechLocaleRef.current, {
        stopMicBeforeSpeak: stopListening,
        callbacks: {
          onStart: () => setSpeaking(true),
          onEnd: () => setSpeaking(false),
          onError: () => setSpeaking(false),
        },
      });
    },
    [stopListening],
  );

  useEffect(() => {
    return () => {
      stopListening();
      stopSpeaking();
    };
  }, [stopListening, stopSpeaking]);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [transcript]);

  const appendMessage = useCallback(
    (entry: Omit<ChatTranscriptEntry, "id" | "timestamp">) => {
      setTranscript((prev) => [
        ...prev,
        {
          ...entry,
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          timestamp: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
        },
      ]);
    },
    [],
  );

  const applyRecoveredState = useCallback(
    (rec: SessionRecoverResponse, token: string, fallbackOperationId?: string) => {
      const s = rec.session;
      setSessionId(s.session_id);
      setSessionToken(token);
      setExpiresAt(s.expires_at);
      setSessionStatus(s);
      setRecoveryData(rec);
      const locked = Boolean(s.is_locked_clinical || s.fsm_state === "ESCALATED");
      setIsLockedClinical(locked);

      const opId =
        s.pending_action && typeof s.pending_action.operation_id === "string"
          ? s.pending_action.operation_id
          : fallbackOperationId;
      if (opId) {
        setOperationIdInput(opId);
      }

      saveStoredSession({
        sessionId: s.session_id,
        sessionToken: token,
        expiresAt: s.expires_at,
        lastOperationId: opId,
      });

      const recoveredHandoff = reconstructHandoffFromClinicalSafety(
        s.session_id,
        s.clinical_safety,
      );
      if (recoveredHandoff) {
        setHandoffResult(recoveredHandoff);
      }

      if (locked || s.clinical_safety?.emergency_guidance_code) {
        setEmergencyAlert({
          code: s.clinical_safety?.emergency_guidance_code ?? "112",
          message:
            s.clinical_safety?.guidance_message ??
            "Clinical safety escalation is active for this session. Call 112 immediately for emergencies.",
        });
      }

      const stage = mapFsmToStage(s.fsm_state, s.collected_slots ?? {});
      setLastTurnResponse((prev) => ({
        assistant_message:
          prev?.assistant_message ??
          `Recovered session in stage ${stage} (checkpoint #${s.last_checkpoint_seq}).`,
        session_state: {
          fsm_state: s.fsm_state,
          workflow_stage: stage,
          consent_status: s.consent_status,
          patient_id: s.patient_id ?? null,
          last_checkpoint_seq: s.last_checkpoint_seq,
        },
        collected_fields: s.collected_slots ?? {},
        missing_fields: [],
        available_slots: prev?.available_slots ?? [],
        pending_confirmation: prev?.pending_confirmation ?? null,
        permitted_next_action: locked ? "call_112_emergency_services" : "continue",
        safety_status: {
          classification: locked ? "possible_emergency" : "administrative_request",
          is_locked_clinical: locked,
          emergency_guidance_shown: Boolean(locked || s.clinical_safety?.emergency_guidance_code),
          emergency_guidance_code: s.clinical_safety?.emergency_guidance_code ?? (locked ? "112" : null),
          guidance_message: s.clinical_safety?.guidance_message ?? null,
        },
        handoff_status: recoveredHandoff ?? prev?.handoff_status ?? null,
        booking_verification_status: prev?.booking_verification_status ?? null,
        recovery_pending: prev?.recovery_pending ?? false,
        nlu_status: "recovered_from_ledger",
      }));
      return opId;
    },
    [],
  );

  // Recover active tab session automatically on page refresh (including clinical safety & operation reconciliation)
  useEffect(() => {
    const stored = loadStoredSession();
    if (!stored) return;
    if (stored.lastOperationId) {
      setOperationIdInput(stored.lastOperationId);
    }

    let active = true;
    setBusy(true);
    careloopApi
      .recoverSession(stored.sessionId, stored.sessionToken)
      .then(async (rec) => {
        if (!active) return;
        const opId = applyRecoveredState(rec, stored.sessionToken, stored.lastOperationId);
        appendMessage({
          role: "system",
          text: `Session recovered after page refresh (state: ${rec.session.fsm_state}, checkpoint #${rec.session.last_checkpoint_seq}).`,
        });

        if (opId) {
          try {
            const op = await careloopApi.getBookingOperationStatus(
              opId,
              rec.session.session_id,
              stored.sessionToken,
            );
            if (!active) return;
            setBookingResult(op);
            appendMessage({
              role: "system",
              text: `Reconciled operation ${opId.slice(0, 8)}…: ${op.status} (verified_post_commit=${op.verified_post_commit}).`,
            });
          } catch {
            // Non-booking operation IDs (e.g. registration) are safely ignored here.
          }
        }
      })
      .catch((err: unknown) => {
        if (!active) return;
        if (err instanceof ApiClientError) {
          if (err.emergencyGuidance) {
            setEmergencyAlert(err.emergencyGuidance);
            setIsLockedClinical(true);
          }
          if (err.status === 401 || err.status === 404) {
            clearStoredSession();
          }
          const expiredMsg =
            err.status === 401
              ? `Session expired or unauthorized (HTTP 401): ${err.message}`
              : err.message;
          setErrorBanner(expiredMsg);
          appendMessage({
            role: "system",
            text: expiredMsg,
            httpStatus: err.status || undefined,
          });
        }
      })
      .finally(() => {
        if (active) setBusy(false);
      });

    return () => {
      active = false;
    };
  }, [appendMessage, applyRecoveredState]);

  const ensureSession = useCallback(async (): Promise<{ id: string; token: string }> => {
    if (sessionId && sessionToken) {
      return { id: sessionId, token: sessionToken };
    }
    const created = await careloopApi.createSession("text");
    setSessionId(created.session_id);
    setSessionToken(created.session_token);
    setExpiresAt(created.expires_at);
    setEmergencyAlert(null);
    setIsLockedClinical(false);
    setErrorBanner(null);
    setBookingResult(null);
    setHandoffResult(null);
    setPendingConfirmation(null);
    setAvailableSlots([]);
    saveStoredSession({
      sessionId: created.session_id,
      sessionToken: created.session_token,
      expiresAt: created.expires_at,
    });
    appendMessage({
      role: "system",
      text: `Secure synthetic session created (${created.session_id.slice(0, 8)}…).`,
    });
    return { id: created.session_id, token: created.session_token };
  }, [appendMessage, sessionId, sessionToken]);

  const handleError = useCallback((err: unknown, opId?: string | null) => {
    if (err instanceof ApiClientError && err.emergencyGuidance) {
      // Emergency guidance always takes priority over ordinary errors.
      setEmergencyAlert(err.emergencyGuidance);
      setIsLockedClinical(true);
    }
    const classified = classifyTurnFailure(err, opId);
    setErrorBanner(classified.bannerMessage);
    setStageError(classified.bannerMessage);
    appendMessage({
      role: "system",
      text: classified.transcriptMessage,
      httpStatus: classified.status || undefined,
    });
    return classified;
  }, [appendMessage]);

  const executeTurn = useCallback(
    async (
      turnPayload: Omit<ConversationTurnRequest, "session_id">,
      options?: TurnDispatchOptions & {
        existingIdempotencyKey?: string;
        suppressEcho?: boolean;
      },
    ) => {
      if (!inFlightGuardRef.current.tryAcquire()) {
        return;
      }
      setBusy(true);
      setErrorBanner(null);
      setStageError(null);

      const resolvedOpId =
        options?.operationId ?? pendingConfirmationRef.current?.operation_id ?? null;

      try {
        const creds = await ensureSession();
        const idemKey = resolveScopedTurnIdempotencyKey({
          cache: confirmIdemKeysRef.current,
          sessionId: creds.id,
          operationId: resolvedOpId,
          payload: turnPayload,
          existingKey: options?.existingIdempotencyKey,
        });

        if (!options?.suppressEcho) {
          appendMessage({
            role: "patient",
            text: turnPayload.message,
          });
        }

        try {
          const { httpStatus, data } = await careloopApi.sendConversationTurn(
            {
              ...turnPayload,
              session_id: creds.id,
            },
            creds.token,
            idemKey,
          );

          setPendingRetry(null);
          setLastTurnResponse(data);
          setAvailableSlots(data.available_slots ?? []);
          setPendingConfirmation(data.pending_confirmation ?? null);
          if (data.handoff_status) {
            setHandoffResult(data.handoff_status);
          }
          if (data.booking_verification_status) {
            setBookingResult(data.booking_verification_status);
            setOperationIdInput(data.booking_verification_status.operation_id);
            saveStoredSession({
              sessionId: creds.id,
              sessionToken: creds.token,
              expiresAt: expiresAt ?? "",
              lastOperationId: data.booking_verification_status.operation_id,
            });
          } else if (data.pending_confirmation?.operation_id) {
            setOperationIdInput(data.pending_confirmation.operation_id);
            saveStoredSession({
              sessionId: creds.id,
              sessionToken: creds.token,
              expiresAt: expiresAt ?? "",
              lastOperationId: data.pending_confirmation.operation_id,
            });
          }

          if (data.safety_status.emergency_guidance_shown) {
            setEmergencyAlert({
              code: data.safety_status.emergency_guidance_code ?? "112",
              message: data.safety_status.guidance_message ?? data.assistant_message,
            });
          }
          if (data.safety_status.is_locked_clinical) {
            setIsLockedClinical(true);
          }

          appendMessage({
            role: "assistant",
            text: data.assistant_message,
            httpStatus,
            workflowStage: data.session_state.workflow_stage,
            nluStatus: data.nlu_status,
          });

          // Speak emergency guidance promptly or standard receptionist reply (never on refresh recovery).
          if (data.safety_status.emergency_guidance_shown) {
            speakAssistantReply(
              data.safety_status.guidance_message ?? data.assistant_message,
            );
          } else {
            speakAssistantReply(data.assistant_message);
          }

          try {
            const updatedStatus = await careloopApi.getSessionStatus(creds.id, creds.token);
            setSessionStatus(updatedStatus);
          } catch {
            // Non-fatal if lightweight sync fails right after turn success.
          }
        } catch (err) {
          const classified = handleError(err, resolvedOpId);
          if (classified.clearPendingConfirmation) {
            setPendingConfirmation(null);
          }
          if (classified.retryable) {
            setPendingRetry({
              payload: turnPayload,
              idempotencyKey: idemKey,
              operationId: resolvedOpId,
            });
          } else {
            setPendingRetry(null);
          }

          if (classified.shouldRecoverSession) {
            try {
              const rec = await careloopApi.recoverSession(creds.id, creds.token);
              applyRecoveredState(rec, creds.token);
            } catch {
              // Recovery failure already surfaced if session expired.
            }
          }
          if (classified.shouldReconcileOperation && resolvedOpId) {
            try {
              const op = await careloopApi.getBookingOperationStatus(
                resolvedOpId,
                creds.id,
                creds.token,
              );
              setBookingResult(op);
            } catch {
              // Ignore reconciliation error when operation was registration or not yet persisted.
            }
          }
        }
      } catch (err) {
        if (err instanceof ConfirmationPreconditionError) {
          setErrorBanner(err.message);
          setStageError(err.message);
          appendMessage({
            role: "system",
            text: err.message,
          });
        } else {
          handleError(err, resolvedOpId);
        }
      } finally {
        inFlightGuardRef.current.release();
        setBusy(false);
      }
    },
    [appendMessage, applyRecoveredState, ensureSession, expiresAt, handleError, pendingConfirmation],
  );

  const handleSendText = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = draftMessage.trim();
    if (!trimmed || busy) return;
    stopListening();
    const channelToSend = inputChannelForDraft;
    setDraftMessage("");
    setInputChannelForDraft("text");
    setVoiceNotice(null);
    await executeTurn({ message: trimmed, input_channel: channelToSend });
  };

  const handleToggleListening = useCallback(() => {
    if (listening) {
      stopListening();
      return;
    }
    if (!recognitionCtor || busy || speaking) {
      return;
    }

    stopSpeaking();
    setVoiceNotice(null);

    const rec = new recognitionCtor();
    rec.lang = speechLocale;
    rec.continuous = false;
    rec.interimResults = true;

    rec.onstart = () => {
      setListening(true);
      setPermissionDenied(false);
      setInterimTranscript("");
    };

    rec.onresult = (ev) => {
      const { finalText, interimText } = extractTranscriptParts(ev);
      setInterimTranscript(interimText);
      if (finalText) {
        // Populate editable draft ONLY — never auto-confirm or bypass explicit confirmation tokens.
        setDraftMessage((prev) =>
          (prev.trim() ? `${prev.trim()} ${finalText}` : finalText).slice(0, 1000),
        );
        setInputChannelForDraft("voice");
        setInterimTranscript("");
      }
    };

    rec.onerror = (ev) => {
      const mapped = mapRecognitionError(ev.error);
      if (mapped.permissionDenied) {
        setPermissionDenied(true);
      }
      setVoiceNotice(mapped.message);
      setListening(false);
      setInterimTranscript("");
      recognitionRef.current = null;
    };

    rec.onend = () => {
      recognitionRef.current = null;
      setListening(false);
      setInterimTranscript("");
    };

    recognitionRef.current = rec;
    try {
      rec.start();
    } catch {
      recognitionRef.current = null;
      setListening(false);
      setVoiceNotice(
        "Unable to start browser voice recognition. Please type your request below.",
      );
    }
  }, [busy, listening, recognitionCtor, speaking, speechLocale, stopListening, stopSpeaking]);

  const handleQuickAction = async (message: string) => {
    if (busy) return;
    await executeTurn({ message, input_channel: "text" });
  };

  const handleRefreshStatus = async () => {
    if (!sessionId || !sessionToken || busy) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const s = await careloopApi.getSessionStatus(sessionId, sessionToken);
      setSessionStatus(s);
      if (s.clinical_safety?.is_locked_clinical || s.clinical_safety?.emergency_guidance_code) {
        setEmergencyAlert({
          code: s.clinical_safety.emergency_guidance_code ?? "112",
          message:
            s.clinical_safety.guidance_message ??
            "Clinical escalation lock is active on this session.",
        });
        setIsLockedClinical(true);
      }
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  };

  const handleRecoverSession = async () => {
    if (!sessionId || !sessionToken || busy) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const rec = await careloopApi.recoverSession(sessionId, sessionToken);
      applyRecoveredState(rec, sessionToken);
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  };

  const handleResumeManual = async (manualSessionId: string, manualToken: string) => {
    setBusy(true);
    setErrorBanner(null);
    try {
      const rec = await careloopApi.recoverSession(manualSessionId, manualToken);
      applyRecoveredState(rec, manualToken);
      appendMessage({
        role: "system",
        text: `Authenticated and recovered session ${manualSessionId.slice(0, 8)}… (${rec.session.fsm_state}).`,
      });
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  };

  const handleCheckOperation = async (operationId: string) => {
    if (!sessionId || !sessionToken || !operationId || busy) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const op = await careloopApi.getBookingOperationStatus(operationId, sessionId, sessionToken);
      setBookingResult(op);
      if (op.operation_id) {
        saveStoredSession({
          sessionId,
          sessionToken,
          expiresAt: expiresAt ?? "",
          lastOperationId: op.operation_id,
        });
      }
      if (!op.recovery_pending && op.status !== "unknown") {
        setPendingRetry((prev) =>
          prev?.operationId === op.operation_id ? null : prev,
        );
      }
      appendMessage({
        role: "system",
        text: `Operation ${operationId.slice(0, 8)}… status: ${op.status} (verified_post_commit=${op.verified_post_commit}).`,
      });
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  };

  const handleResetSession = () => {
    if (hasUnresolvedBookingOperation(bookingResult, pendingRetry)) {
      setErrorBanner(
        "Cannot clear an unresolved booking session before reconciling the pending operation.",
      );
      return;
    }
    stopListening();
    stopSpeaking();
    clearStoredSession();
    setSessionId(null);
    setSessionToken(null);
    setExpiresAt(null);
    setSessionStatus(null);
    setRecoveryData(null);
    setLastTurnResponse(null);
    setPendingConfirmation(null);
    setAvailableSlots([]);
    setBookingResult(null);
    setHandoffResult(null);
    setOperationIdInput("");
    setEmergencyAlert(null);
    setIsLockedClinical(false);
    setErrorBanner(null);
    setStageError(null);
    setPendingRetry(null);
    setLastLiveAssistantReply(null);
    setVoiceNotice(null);
    setInputChannelForDraft("text");
    confirmIdemKeysRef.current = {};
    setTranscript([]);
  };

  const hasUnresolvedOperation = hasUnresolvedBookingOperation(bookingResult, pendingRetry);
  const voiceStatus = resolveEffectiveVoiceStatus({
    hasUnresolvedOperation,
    processing: busy,
    speaking,
    recognitionSupported,
    permissionDenied,
    listening,
  });

  return (
    <div className="portal-stack">
      {/* Synthetic Notice */}
      <div className="synthetic-notice" role="note">
        <strong>Synthetic Demonstration Only:</strong> Enter synthetic patient details only (no real
        health records or PII). CareLoop AI performs administrative appointment scheduling and
        deterministic safety screening — not clinical diagnosis.
      </div>

      {/* Priority 1: Emergency Guidance Banner (overrides ordinary errors visually) */}
      {emergencyAlert && (
        <EmergencyGuidanceBanner
          emergency={emergencyAlert}
          isLockedClinical={isLockedClinical}
          handoff={handoffResult}
        />
      )}

      {/* Priority 2: HTTP / Validation / Outage Error Alert */}
      {errorBanner && (
        <div className="error-banner" role="alert">
          <div>
            <strong>Request Notice:</strong> {errorBanner}
          </div>
          {pendingRetry && (
            <div className="button-row compact">
              {pendingRetry.operationId && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy}
                  onClick={() => handleCheckOperation(pendingRetry.operationId!)}
                >
                  Check Existing Operation Status
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() =>
                  executeTurn(pendingRetry.payload, {
                    operationId: pendingRetry.operationId ?? undefined,
                    existingIdempotencyKey: pendingRetry.idempotencyKey,
                    suppressEcho: true,
                  })
                }
              >
                Retry Same Request
              </button>
            </div>
          )}
        </div>
      )}

      {/* Hero Welcome & Quick Actions */}
      <section className="welcome-hero">
        <div className="hero-text">
          <h1>Autonomous Patient Reception &amp; Verified Booking</h1>
          <p>
            Start an explicit-consent synthetic intake, browse real hospital slots in{" "}
            <strong>Asia/Kolkata (IST)</strong>, and confirm appointments backed by PostgreSQL
            post-commit verification.
          </p>
        </div>
        <div className="quick-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || isLockedClinical || hasUnresolvedOperation}
            onClick={() => handleQuickAction("I want to book an appointment")}
          >
            Book Appointment
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy || isLockedClinical || hasUnresolvedOperation}
            onClick={() => handleQuickAction("I want to register as a new patient")}
          >
            New Patient Registration
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy || !sessionId}
            onClick={handleRecoverSession}
          >
            Resume Session
          </button>
          <button
            type="button"
            className="btn btn-navy-outline"
            disabled={busy || isLockedClinical}
            onClick={() => handleQuickAction("Connect me to a human receptionist")}
          >
            Human Assistance
          </button>
        </div>
      </section>

      {/* Journey Stepper */}
      <JourneyProgress
        workflowStage={lastTurnResponse?.session_state.workflow_stage ?? null}
        consentStatus={
          lastTurnResponse?.session_state.consent_status ??
          sessionStatus?.consent_status ??
          "pending"
        }
        isLockedClinical={isLockedClinical}
      />

      {/* Main Responsive Two-Column Workspace */}
      <div className="workspace-grid">
        <div className="workspace-primary">
          {/* Guided Action Cards (Consent, Registration, Slots, Confirmation, Receipt) */}
          <StageActionPanel
            sessionId={sessionId}
            lastResponse={lastTurnResponse}
            pendingConfirmation={pendingConfirmation}
            pendingActionOpId={
              sessionStatus?.pending_action &&
              typeof sessionStatus.pending_action.operation_id === "string"
                ? sessionStatus.pending_action.operation_id
                : operationIdInput || null
            }
            bookingResult={bookingResult}
            availableSlots={availableSlots}
            handoffResult={handoffResult}
            stageError={stageError}
            isLockedClinical={isLockedClinical}
            hasUnresolvedOperation={hasUnresolvedOperation}
            busy={busy}
            onSendTurn={(payload, opts) => executeTurn(payload, opts)}
            onCheckOperation={handleCheckOperation}
          />

          {/* Conversation Transcript & Text Composer */}
          <section className="card chat-card" aria-label="Conversation transcript">
            <div className="panel-header-row">
              <h2 className="section-heading">Reception Conversation</h2>
              <span className="muted-caption">
                {busy ? "Processing turn…" : "Connected to /api/v1/conversation/turn"}
              </span>
            </div>

            <div className="chat-log" aria-live="polite">
              {transcript.length === 0 ? (
                <div className="chat-empty">
                  Send a message below (e.g., <em>&ldquo;I want to book a Cardiology appointment tomorrow&rdquo;</em>)
                  or click a quick action above to begin.
                </div>
              ) : (
                transcript.map((item) => (
                  <div key={item.id} className={`chat-bubble bubble-${item.role}`}>
                    <div className="bubble-meta">
                      <span className="bubble-author">
                        {item.role === "patient"
                          ? "Patient (Synthetic)"
                          : item.role === "assistant"
                          ? "CareLoop Reception"
                          : "System"}
                      </span>
                      <span>
                        {item.timestamp}
                        {item.httpStatus ? ` · HTTP ${item.httpStatus}` : ""}
                        {item.workflowStage ? ` · ${item.workflowStage}` : ""}
                      </span>
                    </div>
                    <div className="bubble-text">{item.text}</div>
                  </div>
                ))
              )}
              <div ref={transcriptEndRef} />
            </div>

            <VoiceControlsBar
              voiceStatus={voiceStatus}
              locale={speechLocale}
              onLocaleChange={setSpeechLocale}
              recognitionSupported={recognitionSupported}
              ttsSupported={ttsSupported}
              listening={listening}
              speaking={speaking}
              ttsEnabled={ttsEnabled}
              busy={busy}
              hasUnresolvedOperation={hasUnresolvedOperation}
              hasLastAssistantReply={Boolean(lastLiveAssistantReply)}
              interimTranscript={interimTranscript}
              voiceNotice={voiceNotice}
              onToggleListening={handleToggleListening}
              onToggleTts={() => {
                setTtsEnabled((prev) => {
                  const next = !prev;
                  if (!next) stopSpeaking();
                  return next;
                });
              }}
              onStopSpeaking={stopSpeaking}
              onReplayLastReply={() => {
                if (lastLiveAssistantReply) {
                  speakAssistantReply(lastLiveAssistantReply, true);
                }
              }}
            />

            <form onSubmit={handleSendText} className="composer-form">
              <div className="composer-input-row">
                <input
                  type="text"
                  value={draftMessage}
                  maxLength={1000}
                  onChange={(e) => {
                    const nextVal = e.target.value;
                    setDraftMessage(nextVal);
                    if (!nextVal.trim()) {
                      setInputChannelForDraft("text");
                    }
                  }}
                  placeholder="Type or dictate your administrative request (editable before sending, max 1000 chars)…"
                  disabled={busy || hasUnresolvedOperation}
                  aria-label="Patient message input"
                />
                <button
                  type="button"
                  className={`btn ${
                    !recognitionSupported
                      ? "btn-mic-disabled"
                      : listening
                      ? "btn-listening-active"
                      : "btn-secondary"
                  }`}
                  disabled={!recognitionSupported || busy || speaking || hasUnresolvedOperation}
                  aria-pressed={listening}
                  aria-label={listening ? "Stop microphone" : "Use microphone"}
                  onClick={handleToggleListening}
                >
                  {!recognitionSupported
                    ? "Mic Unavailable"
                    : listening
                    ? "Stop Mic"
                    : "Mic"}
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busy || hasUnresolvedOperation || !draftMessage.trim()}
                >
                  {busy ? "Sending…" : "Send"}
                </button>
              </div>
              <div className="composer-footer">
                <span>
                  {draftMessage.length}/1000 characters · Channel: {inputChannelForDraft}
                </span>
                <span>
                  {recognitionSupported
                    ? "Review or edit speech transcript before clicking Send"
                    : "Speech recognition unavailable in this browser — use text input"}
                </span>
              </div>
            </form>
          </section>
        </div>

        <RecoveryAndSessionDrawer
          sessionId={sessionId}
          expiresAt={expiresAt}
          sessionStatus={sessionStatus}
          recoveryData={recoveryData}
          operationIdInput={operationIdInput}
          onOperationIdChange={setOperationIdInput}
          hasUnresolvedOperation={hasUnresolvedOperation}
          busy={busy}
          onRefreshStatus={handleRefreshStatus}
          onRecoverSession={handleRecoverSession}
          onResumeManual={handleResumeManual}
          onCheckOperation={handleCheckOperation}
          onResetSession={handleResetSession}
        />
      </div>
    </div>
  );
}
