import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import { EmergencyGuidanceBanner } from "../components/EmergencyGuidanceBanner";
import { JourneyProgress } from "../components/JourneyProgress";
import { RecoveryAndSessionDrawer } from "../components/RecoveryAndSessionDrawer";
import { RequestJourneyTimeline } from "../components/RequestJourneyTimeline";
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
  VoiceCapabilitiesResponse,
  VoiceProviderMode,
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
  classifyRecognitionRecovery,
  computeAdaptiveGraceMs,
  detachAndAbortRecognition,
  isSpeechSynthesisSupported,
  MAX_SMART_RECOVERY_RETRIES,
  MicAudioLevelMonitor,
  probeSpeechCapabilities,
  resolveEffectiveVoiceMachineState,
  SmallestAudioTtsPlayer,
  speakSanitizedResponse,
  VoiceLatencyTracker,
  VoiceTranscriptTracker,
  WebSpeechRecognitionProvider,
  type SilenceGracePreset,
  type SpeechLocale,
  type SpeechRecognitionInstanceLike,
  type VoiceLatencySnapshot,
  type VoiceMachineState,
  type VoiceMode,
} from "../utils/voiceController.ts";
import {
  getLanguageSwitchNotice,
  getMissingNativeVoiceNotice,
} from "../utils/i18n.ts";
import {
  buildProactiveSpokenReply,
  formatDatesForNaturalSpeech,
  prepareVoiceTranscript,
  resolveExpectedField,
} from "../utils/voiceSpeechNormalizer.ts";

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

  // Phase 5 / Voice Assistant 2.0 state
  const capabilities = probeSpeechCapabilities();
  const recognitionSupported = capabilities.recognitionSupported;
  const ttsSupported = isSpeechSynthesisSupported();
  const [speechLocale, setSpeechLocale] = useState<SpeechLocale>("en-IN");
  const [voiceMode, setVoiceMode] = useState<VoiceMode>("manual");
  const [smartConversationActive, setSmartConversationActive] = useState(false);
  const [machineState, setMachineState] = useState<VoiceMachineState>(() =>
    recognitionSupported ? "IDLE" : "ERROR",
  );
  const [listening, setListening] = useState(false);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [voiceRate, setVoiceRate] = useState<number>(1.05);
  const [silenceGracePreset, setSilenceGracePreset] = useState<SilenceGracePreset>("balanced");
  const [interimTranscript, setInterimTranscript] = useState("");
  const [autoSubmitPending, setAutoSubmitPending] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [audioMeterActive, setAudioMeterActive] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [voiceCapabilities, setVoiceCapabilities] = useState<VoiceCapabilitiesResponse | null>(null);
  const [voiceProviderMode, setVoiceProviderMode] = useState<VoiceProviderMode>("auto");
  const [activeTtsProviderLabel, setActiveTtsProviderLabel] = useState<string | null>(null);
  const [inputChannelForDraft, setInputChannelForDraft] = useState<"voice" | "text">("text");
  const [lastLiveAssistantReply, setLastLiveAssistantReply] = useState<string | null>(null);

  const latencyTrackerRef = useRef(new VoiceLatencyTracker(() => performance.now(), capabilities.providerLabel));
  const [latencyMetrics, setLatencyMetrics] = useState<VoiceLatencySnapshot>(() =>
    latencyTrackerRef.current.getSnapshot(),
  );

  const recognitionRef = useRef<SpeechRecognitionInstanceLike | null>(null);
  const audioMonitorRef = useRef(new MicAudioLevelMonitor());
  const smallestPlayerRef = useRef(new SmallestAudioTtsPlayer());
  const activeMicSessionIdRef = useRef(0);
  const transcriptTrackerRef = useRef<VoiceTranscriptTracker | null>(null);
  const autoSubmitTimerRef = useRef<number | null>(null);
  const recoveryTimerRef = useRef<number | null>(null);
  const ttsResumeTimerRef = useRef<number | null>(null);
  const smartRecoveryAttemptsRef = useRef(0);
  const failedPhoneVoiceAttemptsRef = useRef(0);
  const phraseFallbackUsedRef = useRef(false);
  const enablePhraseBiasingRef = useRef(false);
  const lastSubmittedVoiceDigestRef = useRef<string | null>(null);

  const expectedField = resolveExpectedField(lastTurnResponse);
  const expectedFieldRef = useRef(expectedField);
  expectedFieldRef.current = expectedField;

  const consentGranted =
    (lastTurnResponse?.session_state.consent_status ?? sessionStatus?.consent_status) === "granted";
  const consentGrantedRef = useRef(consentGranted);
  consentGrantedRef.current = consentGranted;
  const isLockedClinicalRef = useRef(isLockedClinical);
  isLockedClinicalRef.current = isLockedClinical;
  const busyRef = useRef(busy);
  busyRef.current = busy;
  const speakingRef = useRef(speaking);
  speakingRef.current = speaking;
  const draftMessageRef = useRef(draftMessage);
  draftMessageRef.current = draftMessage;
  const ttsEnabledRef = useRef(ttsEnabled);
  ttsEnabledRef.current = ttsEnabled;
  const speechLocaleRef = useRef(speechLocale);
  speechLocaleRef.current = speechLocale;
  const voiceRateRef = useRef(voiceRate);
  voiceRateRef.current = voiceRate;
  const voiceModeRef = useRef(voiceMode);
  voiceModeRef.current = voiceMode;
  const smartWantedRef = useRef(smartConversationActive);
  smartWantedRef.current = smartConversationActive;
  const silenceGraceRef = useRef(silenceGracePreset);
  silenceGraceRef.current = silenceGracePreset;
  const autoSubmitPendingRef = useRef(autoSubmitPending);
  autoSubmitPendingRef.current = autoSubmitPending;
  const hasUnresolvedOpState = hasUnresolvedBookingOperation(bookingResult, pendingRetry);
  const hasUnresolvedOpRef = useRef(hasUnresolvedOpState);
  hasUnresolvedOpRef.current = hasUnresolvedOpState;
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;
  const sessionTokenRef = useRef(sessionToken);
  sessionTokenRef.current = sessionToken;
  const voiceCapabilitiesRef = useRef(voiceCapabilities);
  voiceCapabilitiesRef.current = voiceCapabilities;
  const voiceProviderModeRef = useRef(voiceProviderMode);
  voiceProviderModeRef.current = voiceProviderMode;

  const cancelPendingAutoSubmit = useCallback(() => {
    if (autoSubmitTimerRef.current !== null) {
      window.clearTimeout(autoSubmitTimerRef.current);
      autoSubmitTimerRef.current = null;
    }
    setAutoSubmitPending(false);
  }, []);

  const clearVoiceTimers = useCallback(() => {
    cancelPendingAutoSubmit();
    if (recoveryTimerRef.current !== null) {
      window.clearTimeout(recoveryTimerRef.current);
      recoveryTimerRef.current = null;
    }
    if (ttsResumeTimerRef.current !== null) {
      window.clearTimeout(ttsResumeTimerRef.current);
      ttsResumeTimerRef.current = null;
    }
  }, [cancelPendingAutoSubmit]);

  const stopListening = useCallback(() => {
    clearVoiceTimers();
    activeMicSessionIdRef.current += 1;
    const rec = recognitionRef.current;
    recognitionRef.current = null;
    transcriptTrackerRef.current = null;
    detachAndAbortRecognition(rec);
    audioMonitorRef.current.stop();
    setAudioMeterActive(false);
    setAudioLevel(0);
    setListening(false);
    setInterimTranscript("");
  }, [clearVoiceTimers]);

  const stopSpeaking = useCallback(() => {
    if (ttsResumeTimerRef.current !== null) {
      window.clearTimeout(ttsResumeTimerRef.current);
      ttsResumeTimerRef.current = null;
    }
    smallestPlayerRef.current.stop();
    if (typeof window !== "undefined" && window.speechSynthesis) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore
      }
    }
    setSpeaking(false);
  }, []);

  const startListeningRef = useRef<((opts?: { disablePhraseBiasing?: boolean }) => void) | null>(null);
  const submitVoiceTurnRef = useRef<((text: string) => Promise<void>) | null>(null);

  useEffect(() => {
    let active = true;
    careloopApi
      .getVoiceCapabilities()
      .then((caps) => {
        if (active) setVoiceCapabilities(caps);
      })
      .catch(() => {
        // Offline or unreachable: keep browser Web Speech fallback cleanly
      });
    return () => {
      active = false;
    };
  }, []);

  const speakAssistantReply = useCallback(
    (
      text: string,
      options?: { forceSpeak?: boolean; onFinished?: () => void },
    ) => {
      if (!text.trim()) {
        options?.onFinished?.();
        return;
      }
      setLastLiveAssistantReply(text);
      const shouldSpeak = Boolean(options?.forceSpeak) || ttsEnabledRef.current;
      if (!shouldSpeak) {
        options?.onFinished?.();
        return;
      }

      const naturalSpeechText = formatDatesForNaturalSpeech(text, speechLocaleRef.current);

      const playBrowserFallback = (fallbackReason?: string) => {
        if (fallbackReason) {
          setVoiceNotice(fallbackReason);
        }
        setActiveTtsProviderLabel("Browser Web Speech");
        const started = speakSanitizedResponse(naturalSpeechText, speechLocaleRef.current, {
          rate: voiceRateRef.current,
          stopMicBeforeSpeak: stopListening,
          onNativeVoiceUnavailable: () => {
            setVoiceNotice(getMissingNativeVoiceNotice(speechLocaleRef.current));
          },
          callbacks: {
            onStart: () => {
              setSpeaking(true);
              latencyTrackerRef.current.markTtsStarted();
              setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
            },
            onEnd: () => {
              setSpeaking(false);
              options?.onFinished?.();
            },
            onError: () => {
              setSpeaking(false);
              options?.onFinished?.();
            },
          },
        });
        if (!started) {
          options?.onFinished?.();
        }
      };

      const caps = voiceCapabilitiesRef.current;
      const activeSid = sessionIdRef.current;
      const activeTok = sessionTokenRef.current;
      const useSmallest =
        voiceProviderModeRef.current === "auto" &&
        Boolean(caps?.smallest_tts_available) &&
        Boolean(activeSid && activeTok);

      if (useSmallest && activeSid && activeTok) {
        void smallestPlayerRef.current.playFromFetcher(
          (signal) =>
            careloopApi.synthesizeSpeechAudio(
              {
                session_id: activeSid,
                text: naturalSpeechText,
                locale: speechLocaleRef.current,
                speed: voiceRateRef.current,
              },
              activeTok,
              signal,
            ),
          {
            stopMicBeforeSpeak: stopListening,
            onStart: (voiceId) => {
              setSpeaking(true);
              setActiveTtsProviderLabel(
                `Smallest.ai (${caps?.tts_model ?? "lightning-v3.1"} · ${voiceId ?? "chinmayi"})`,
              );
              latencyTrackerRef.current.markTtsStarted();
              setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
            },
            onEnd: () => {
              setSpeaking(false);
              options?.onFinished?.();
            },
            onFallback: () => {
              playBrowserFallback(
                "Smallest.ai voice stream unavailable; switched cleanly to browser voice.",
              );
            },
          },
        );
        return;
      }

      playBrowserFallback();
    },
    [stopListening],
  );

  const handleLocaleChange = useCallback(
    (nextLocale: SpeechLocale) => {
      if (nextLocale === speechLocaleRef.current) return;
      const wasListening = listening || Boolean(recognitionRef.current);
      stopListening();
      stopSpeaking();
      setSpeechLocale(nextLocale);
      speechLocaleRef.current = nextLocale;
      setVoiceNotice(getLanguageSwitchNotice(nextLocale));
      if (
        wasListening &&
        voiceModeRef.current === "smart" &&
        smartWantedRef.current &&
        consentGrantedRef.current &&
        !isLockedClinicalRef.current &&
        !pendingConfirmationRef.current &&
        !hasUnresolvedOpRef.current
      ) {
        window.setTimeout(() => {
          startListeningRef.current?.();
        }, 120);
      }
    },
    [listening, stopListening, stopSpeaking],
  );

  useEffect(() => {
    const monitor = audioMonitorRef.current;
    return () => {
      stopListening();
      stopSpeaking();
      monitor.stop();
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
          : s.latest_recovery_operation?.operation_id ?? fallbackOperationId;
      if (opId) {
        setOperationIdInput(opId);
      }
      if (s.latest_recovery_operation) {
        setBookingResult(s.latest_recovery_operation);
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
        booking_verification_status:
          s.latest_recovery_operation ?? prev?.booking_verification_status ?? null,
        recovery_pending:
          s.latest_recovery_operation?.recovery_pending ?? prev?.recovery_pending ?? false,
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

  const recoveryPollSeqRef = useRef(0);

  // Bounded, visibility-aware polling for unresolved/pending booking recovery operations
  useEffect(() => {
    if (!sessionId || !sessionToken || !bookingResult?.operation_id) return;
    if (expiresAt && new Date(expiresAt).getTime() <= Date.now()) return;
    const rs = bookingResult.recovery_status;
    const isTerminal =
      (bookingResult.verified_post_commit && bookingResult.status === "verified") ||
      Boolean(bookingResult.requires_staff_escalation) ||
      rs === "escalated" ||
      rs === "recovered" ||
      rs === "terminal_failed" ||
      rs === "ineligible" ||
      bookingResult.status === "rejected" ||
      bookingResult.status === "failed";
    const needsPoll =
      !isTerminal &&
      (bookingResult.recovery_pending ||
        bookingResult.status === "unknown" ||
        bookingResult.status === "committed_unverified" ||
        bookingResult.status === "intent_persisted" ||
        bookingResult.status === "executing" ||
        rs === "pending" ||
        rs === "scheduled" ||
        rs === "in_progress");
    if (!needsPoll) return;

    const opId = bookingResult.operation_id;
    const BACKOFF_MS = [5000, 8000, 12000, 15000];
    const MAX_POLLS = 10;
    let cancelled = false;
    let attempts = 0;
    let timerId: number | null = null;

    const clearTimer = () => {
      if (timerId !== null) {
        window.clearTimeout(timerId);
        timerId = null;
      }
    };

    const scheduleNext = () => {
      clearTimer();
      if (cancelled || attempts >= MAX_POLLS) return;
      if (typeof document !== "undefined" && document.hidden) return;
      if (expiresAt && new Date(expiresAt).getTime() <= Date.now()) return;
      const delay = BACKOFF_MS[Math.min(attempts, BACKOFF_MS.length - 1)];
      timerId = window.setTimeout(async () => {
        if (cancelled) return;
        if (typeof document !== "undefined" && document.hidden) return;
        attempts += 1;
        const seq = ++recoveryPollSeqRef.current;
        try {
          const updated = await careloopApi.getBookingOperationStatus(
            opId,
            sessionId,
            sessionToken,
          );
          if (cancelled || seq !== recoveryPollSeqRef.current) return;
          setBookingResult(updated);
          if (updated.verified_post_commit && updated.status === "verified") {
            appendMessage({
              role: "system",
              text: `Recovery completed: Appointment ${updated.appointment_id ?? opId} verified in PostgreSQL.`,
            });
            return;
          }
          if (updated.requires_staff_escalation || updated.recovery_status === "escalated") {
            appendMessage({
              role: "system",
              text: `Operation ${opId.slice(0, 8)}… escalated for human assistance.`,
            });
            return;
          }
        } catch {
          // Transient polling errors back off silently without wiping persisted operation state.
        }
        scheduleNext();
      }, delay);
    };

    const handleVisibility = () => {
      if (typeof document !== "undefined" && !document.hidden) {
        scheduleNext();
      } else {
        clearTimer();
      }
    };

    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }
    scheduleNext();

    return () => {
      cancelled = true;
      clearTimer();
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
    };
  }, [
    appendMessage,
    bookingResult?.operation_id,
    bookingResult?.recovery_pending,
    bookingResult?.recovery_status,
    bookingResult?.requires_staff_escalation,
    bookingResult?.status,
    bookingResult?.verified_post_commit,
    expiresAt,
    sessionId,
    sessionToken,
  ]);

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
          latencyTrackerRef.current.markTurnSubmitted();
          const { httpStatus, data } = await careloopApi.sendConversationTurn(
            {
              ...turnPayload,
              preferred_language: turnPayload.preferred_language ?? speechLocaleRef.current,
              session_id: creds.id,
            },
            creds.token,
            idemKey,
          );
          latencyTrackerRef.current.markBackendResponded();
          setLatencyMetrics(latencyTrackerRef.current.getSnapshot());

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

          const bookedComplete = Boolean(
            data.session_state.workflow_stage === "VERIFIED_BOOKING" &&
              data.booking_verification_status?.verified_post_commit,
          );
          if (bookedComplete || data.safety_status.is_locked_clinical) {
            setSmartConversationActive(false);
          }

          appendMessage({
            role: "assistant",
            text: data.assistant_message,
            httpStatus,
            workflowStage: data.session_state.workflow_stage,
            nluStatus: data.nlu_status,
          });

          const canAutoResumeNextTurn =
            smartWantedRef.current &&
            voiceModeRef.current === "smart" &&
            data.session_state.consent_status === "granted" &&
            !data.safety_status.is_locked_clinical &&
            !data.pending_confirmation &&
            !data.recovery_pending &&
            !bookedComplete &&
            !(typeof document !== "undefined" && document.hidden);

          const spokenText = buildProactiveSpokenReply(data);

          // Non-blocking status refresh avoids adding serial latency before TTS or mic resume.
          void careloopApi
            .getSessionStatus(creds.id, creds.token)
            .then((updatedStatus) => setSessionStatus(updatedStatus))
            .catch(() => {
              // Non-fatal if lightweight sync fails right after turn success.
            });

          speakAssistantReply(spokenText, {
            forceSpeak: data.safety_status.emergency_guidance_shown,
            onFinished: () => {
              if (!canAutoResumeNextTurn) return;
              if (ttsResumeTimerRef.current !== null) {
                window.clearTimeout(ttsResumeTimerRef.current);
              }
              ttsResumeTimerRef.current = window.setTimeout(() => {
                ttsResumeTimerRef.current = null;
                if (
                  smartWantedRef.current &&
                  voiceModeRef.current === "smart" &&
                  consentGrantedRef.current &&
                  !isLockedClinicalRef.current &&
                  !pendingConfirmationRef.current &&
                  !hasUnresolvedOpRef.current &&
                  !busyRef.current &&
                  !(typeof document !== "undefined" && document.hidden)
                ) {
                  smartRecoveryAttemptsRef.current = 0;
                  startListeningRef.current?.();
                }
              }, 180);
            },
          });
        } catch (err) {
          if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
            setSmartConversationActive(false);
            stopListening();
            setMachineState("STOPPED");
          }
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
    [
      appendMessage,
      applyRecoveredState,
      ensureSession,
      expiresAt,
      handleError,
      speakAssistantReply,
      stopListening,
    ],
  );

  submitVoiceTurnRef.current = async (voiceText: string) => {
    const trimmed = voiceText.trim();
    if (!trimmed || busyRef.current) return;
    if (lastSubmittedVoiceDigestRef.current === `${trimmed}:${transcript.length}`) {
      return;
    }
    lastSubmittedVoiceDigestRef.current = `${trimmed}:${transcript.length}`;
    stopListening();
    setDraftMessage("");
    setInputChannelForDraft("text");
    setVoiceNotice(null);
    await executeTurn({ message: trimmed, input_channel: "voice" });
  };

  const scheduleSmartAutoSubmit = useCallback(
    (finalText: string) => {
      cancelPendingAutoSubmit();
      if (
        voiceModeRef.current !== "smart" ||
        !smartWantedRef.current ||
        !consentGrantedRef.current ||
        isLockedClinicalRef.current ||
        pendingConfirmationRef.current ||
        hasUnresolvedOpRef.current ||
        busyRef.current
      ) {
        return;
      }
      const trimmed = finalText.trim();
      if (!trimmed) return;
      const delayMs = computeAdaptiveGraceMs(
        silenceGraceRef.current,
        trimmed,
        expectedFieldRef.current,
      );
      setAutoSubmitPending(true);
      setMachineState("FINALIZING");
      autoSubmitTimerRef.current = window.setTimeout(() => {
        autoSubmitTimerRef.current = null;
        setAutoSubmitPending(false);
        const latestDraft = draftMessageRef.current.trim();
        if (!latestDraft || busyRef.current || !smartWantedRef.current) return;
        void submitVoiceTurnRef.current?.(latestDraft);
      }, delayMs);
    },
    [cancelPendingAutoSubmit],
  );

  const handleSendAutoSubmitNow = useCallback(() => {
    cancelPendingAutoSubmit();
    const latestDraft = draftMessageRef.current.trim();
    if (!latestDraft || busyRef.current) {
      setMachineState(listening ? "LISTENING" : "IDLE");
      return;
    }
    void submitVoiceTurnRef.current?.(latestDraft);
  }, [cancelPendingAutoSubmit, listening]);

  const startListening = useCallback((opts?: { disablePhraseBiasing?: boolean }) => {
    if (listening || recognitionRef.current) {
      return;
    }
    if (
      !capabilities.recognitionSupported ||
      busyRef.current ||
      speakingRef.current ||
      isLockedClinicalRef.current ||
      pendingConfirmationRef.current ||
      hasUnresolvedOpRef.current
    ) {
      return;
    }
    if (typeof document !== "undefined" && document.hidden) {
      setMachineState("STOPPED");
      return;
    }

    clearVoiceTimers();
    stopSpeaking();
    setVoiceNotice(null);

    const rec = WebSpeechRecognitionProvider.createRecognition(speechLocaleRef.current, {
      continuous: true,
      interimResults: true,
      enablePhraseBiasing: opts?.disablePhraseBiasing ? false : enablePhraseBiasingRef.current,
    });
    if (!rec) return;

    const sessionId = ++activeMicSessionIdRef.current;
    const tracker = new VoiceTranscriptTracker(draftMessageRef.current, 1000);
    transcriptTrackerRef.current = tracker;
    latencyTrackerRef.current.markMicRequested();
    setMachineState("STARTING");

    const isActiveSession = (): boolean =>
      activeMicSessionIdRef.current === sessionId && recognitionRef.current === rec;

    rec.onstart = () => {
      if (!isActiveSession()) return;
      latencyTrackerRef.current.markMicStarted();
      setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
      setListening(true);
      setPermissionDenied(false);
      setInterimTranscript("");
      setMachineState("LISTENING");
      void audioMonitorRef.current
        .start(
          (lvl) => {
            if (isActiveSession()) setAudioLevel(lvl);
          },
          () => {
            if (isActiveSession()) setAudioMeterActive(false);
          },
        )
        .then((started) => {
          if (isActiveSession()) setAudioMeterActive(started);
        });
    };

    rec.onspeechstart = () => {
      if (!isActiveSession()) return;
      latencyTrackerRef.current.markUtteranceBoundary();
      setMachineState("HEARING_SPEECH");
    };

    rec.onresult = (ev) => {
      if (!isActiveSession()) return;
      const activeTracker = transcriptTrackerRef.current;
      if (!activeTracker) return;
      smartRecoveryAttemptsRef.current = 0;

      const update = activeTracker.applyRecognitionEvent(ev);
      if (update.interimText) {
        cancelPendingAutoSubmit();
        latencyTrackerRef.current.markFirstInterim();
        setInterimTranscript(update.interimText);
        setMachineState("HEARING_SPEECH");
        setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
      } else {
        setInterimTranscript("");
      }

      if (update.hasNewFinal) {
        latencyTrackerRef.current.markFinalResult();
        const prepared = prepareVoiceTranscript(update.draftText, {
          expectedField: expectedFieldRef.current,
        });
        if (prepared.normalizedText !== update.draftText) {
          activeTracker.rebaseCleanDraft(prepared.normalizedText);
        }
        // Populate editable draft ONLY — never auto-confirm or bypass explicit confirmation tokens.
        setDraftMessage(prepared.normalizedText);
        setInputChannelForDraft("voice");
        setLatencyMetrics(latencyTrackerRef.current.getSnapshot());

        if (prepared.clarificationNotice) {
          cancelPendingAutoSubmit();
          if (prepared.phoneIssueDetected) {
            failedPhoneVoiceAttemptsRef.current += 1;
            const structuredHint =
              failedPhoneVoiceAttemptsRef.current >= 2
                ? " You can also enter your 10-digit number directly in the Synthetic Phone box above."
                : "";
            setVoiceNotice(`${prepared.clarificationNotice}${structuredHint}`);
          } else {
            setVoiceNotice(prepared.clarificationNotice);
          }
          setMachineState("LISTENING");
        } else {
          if (expectedFieldRef.current === "phone") {
            failedPhoneVoiceAttemptsRef.current = 0;
          }
          if (prepared.normalizedText !== prepared.originalText) {
            setVoiceNotice(`Recognized: "${prepared.originalText}" → Normalized for review.`);
          }
          if (
            voiceModeRef.current === "smart" &&
            smartWantedRef.current &&
            !update.interimText
          ) {
            scheduleSmartAutoSubmit(prepared.normalizedText);
          } else if (!update.interimText) {
            setMachineState("LISTENING");
          }
        }
      }
    };

    rec.onerror = (ev) => {
      if (!isActiveSession()) return;
      audioMonitorRef.current.stop();
      setAudioMeterActive(false);
      setAudioLevel(0);
      recognitionRef.current = null;
      transcriptTrackerRef.current = null;
      detachAndAbortRecognition(rec);
      setListening(false);
      setInterimTranscript("");
      cancelPendingAutoSubmit();

      const decision = classifyRecognitionRecovery(
        ev.error,
        smartRecoveryAttemptsRef.current,
        voiceModeRef.current,
        { phraseFallbackUsed: phraseFallbackUsedRef.current },
      );
      if (decision.disablePhraseBiasing) {
        enablePhraseBiasingRef.current = false;
      }

      if (decision.permissionDenied) {
        setPermissionDenied(true);
        setSmartConversationActive(false);
        setVoiceNotice(decision.message);
        setMachineState("ERROR");
        return;
      }

      const safeForFallback =
        !isLockedClinicalRef.current &&
        !pendingConfirmationRef.current &&
        !hasUnresolvedOpRef.current &&
        !(typeof document !== "undefined" && document.hidden);

      if (
        decision.disablePhraseBiasing &&
        decision.shouldRetry &&
        !phraseFallbackUsedRef.current &&
        safeForFallback &&
        (voiceModeRef.current !== "smart" || smartWantedRef.current)
      ) {
        phraseFallbackUsedRef.current = true;
        setVoiceNotice(decision.message);
        setMachineState("STARTING");
        recoveryTimerRef.current = window.setTimeout(() => {
          recoveryTimerRef.current = null;
          startListeningRef.current?.({ disablePhraseBiasing: true });
        }, decision.delayMs);
        return;
      }

      if (
        decision.shouldRetry &&
        smartWantedRef.current &&
        consentGrantedRef.current &&
        safeForFallback
      ) {
        smartRecoveryAttemptsRef.current += 1;
        setVoiceNotice(decision.message);
        setMachineState("STARTING");
        recoveryTimerRef.current = window.setTimeout(() => {
          recoveryTimerRef.current = null;
          startListeningRef.current?.();
        }, decision.delayMs);
        return;
      }

      if ((ev.error ?? "").toLowerCase() === "network" || (ev.error ?? "").toLowerCase() === "audio-capture") {
        setSmartConversationActive(false);
        setMachineState("ERROR");
      } else {
        setMachineState((ev.error ?? "").toLowerCase() === "aborted" ? "STOPPED" : "ERROR");
      }
      setVoiceNotice(decision.message);
    };

    rec.onend = () => {
      if (!isActiveSession()) return;
      audioMonitorRef.current.stop();
      setAudioMeterActive(false);
      setAudioLevel(0);
      recognitionRef.current = null;
      transcriptTrackerRef.current = null;
      setListening(false);
      setInterimTranscript("");

      if (
        smartWantedRef.current &&
        voiceModeRef.current === "smart" &&
        consentGrantedRef.current &&
        !busyRef.current &&
        !speakingRef.current &&
        !isLockedClinicalRef.current &&
        !pendingConfirmationRef.current &&
        !hasUnresolvedOpRef.current &&
        !autoSubmitPendingRef.current &&
        !(typeof document !== "undefined" && document.hidden) &&
        smartRecoveryAttemptsRef.current < MAX_SMART_RECOVERY_RETRIES
      ) {
        smartRecoveryAttemptsRef.current += 1;
        recoveryTimerRef.current = window.setTimeout(() => {
          recoveryTimerRef.current = null;
          startListeningRef.current?.();
        }, 250);
      } else if (!autoSubmitPendingRef.current && !busyRef.current) {
        setMachineState("IDLE");
      }
    };

    recognitionRef.current = rec;
    try {
      rec.start();
    } catch {
      if (isActiveSession()) {
        recognitionRef.current = null;
        transcriptTrackerRef.current = null;
        audioMonitorRef.current.stop();
        setListening(false);
        setSmartConversationActive(false);
        setMachineState("ERROR");
        setVoiceNotice(
          "Unable to start browser voice recognition. Please type your request below.",
        );
      }
    }
  }, [
    cancelPendingAutoSubmit,
    capabilities.recognitionSupported,
    clearVoiceTimers,
    listening,
    scheduleSmartAutoSubmit,
    stopSpeaking,
  ]);

  startListeningRef.current = startListening;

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
    if (listening || recognitionRef.current) {
      stopListening();
      setMachineState("STOPPED");
      return;
    }
    startListening();
  }, [listening, startListening, stopListening]);

  const handleVoiceModeChange = useCallback(
    (nextMode: VoiceMode) => {
      if (nextMode === "smart" && !consentGrantedRef.current) {
        setVoiceMode("smart");
        setSmartConversationActive(false);
        setVoiceNotice(
          "Grant synthetic data consent first before starting hands-free Smart Conversation Mode.",
        );
        return;
      }
      if (nextMode === "manual") {
        setSmartConversationActive(false);
        stopListening();
        setMachineState("IDLE");
      }
      setVoiceMode(nextMode);
    },
    [stopListening],
  );

  const handleStartConversation = useCallback(() => {
    if (!capabilities.recognitionSupported) {
      setMachineState("ERROR");
      setVoiceNotice("Speech recognition is not supported in this browser; please type below.");
      return;
    }
    if (!consentGrantedRef.current) {
      setVoiceNotice(
        "Please grant synthetic data consent first before activating Smart Conversation Mode.",
      );
      return;
    }
    if (isLockedClinicalRef.current || pendingConfirmationRef.current || hasUnresolvedOpRef.current) {
      setVoiceNotice(
        "Smart Conversation Mode pauses automatically during confirmation, clinical lock, or recovery.",
      );
      return;
    }
    smartRecoveryAttemptsRef.current = 0;
    setVoiceMode("smart");
    setSmartConversationActive(true);
    setVoiceNotice(null);
    startListening();
  }, [capabilities.recognitionSupported, startListening]);

  const handlePauseConversation = useCallback(() => {
    setSmartConversationActive(false);
    stopListening();
    setMachineState("STOPPED");
    setVoiceNotice("Conversation paused. Click Start Conversation or edit text below to continue.");
  }, [stopListening]);

  const handleEndConversation = useCallback(() => {
    setSmartConversationActive(false);
    setVoiceMode("manual");
    stopListening();
    stopSpeaking();
    setMachineState("STOPPED");
    setVoiceNotice("Voice conversation ended. You can switch to text input or restart anytime.");
  }, [stopListening, stopSpeaking]);

  const handleInterruptAndSpeak = useCallback(() => {
    stopSpeaking();
    cancelPendingAutoSubmit();
    window.setTimeout(() => {
      if (
        !busyRef.current &&
        !isLockedClinicalRef.current &&
        !pendingConfirmationRef.current &&
        !hasUnresolvedOpRef.current
      ) {
        startListeningRef.current?.();
      }
    }, 120);
  }, [cancelPendingAutoSubmit, stopSpeaking]);

  useEffect(() => {
    if (isLockedClinical || pendingConfirmation || hasUnresolvedOpState) {
      if (listening || recognitionRef.current || autoSubmitPending) {
        stopListening();
      }
    }
  }, [
    autoSubmitPending,
    hasUnresolvedOpState,
    isLockedClinical,
    listening,
    pendingConfirmation,
    stopListening,
  ]);

  useEffect(() => {
    if (typeof document === "undefined") return undefined;
    const onVisChange = () => {
      if (document.hidden && (smartWantedRef.current || recognitionRef.current || speakingRef.current)) {
        setSmartConversationActive(false);
        stopListening();
        stopSpeaking();
        setMachineState("STOPPED");
        setVoiceNotice("Voice listening paused automatically while the browser tab was hidden.");
      }
    };
    document.addEventListener("visibilitychange", onVisChange);
    return () => document.removeEventListener("visibilitychange", onVisChange);
  }, [stopListening, stopSpeaking]);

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
    setSmartConversationActive(false);
    setVoiceMode("manual");
    stopListening();
    stopSpeaking();
    clearStoredSession();
    setMachineState(recognitionSupported ? "IDLE" : "ERROR");
    setPermissionDenied(false);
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

  const hasUnresolvedOperation = hasUnresolvedOpState;
  const effectiveMachineState = resolveEffectiveVoiceMachineState({
    hasUnresolvedOperation,
    isLockedClinical,
    hasPendingConfirmation: Boolean(pendingConfirmation),
    processing: busy,
    speaking,
    recognitionSupported,
    permissionDenied,
    machineState,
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
            locale={speechLocale}
            stageError={stageError}
            isLockedClinical={isLockedClinical}
            hasUnresolvedOperation={hasUnresolvedOperation}
            busy={busy}
            onSendTurn={(payload, opts) => executeTurn(payload, opts)}
            onCheckOperation={handleCheckOperation}
          />

          <RequestJourneyTimeline
            sessionId={sessionId}
            sessionStatus={sessionStatus}
            recoveryData={recoveryData}
            lastResponse={lastTurnResponse}
            pendingConfirmation={pendingConfirmation}
            bookingResult={bookingResult}
            handoffResult={handoffResult}
          />

          {/* Conversation Transcript & Text Composer */}
          <section
            className="card chat-card"
            aria-label="Conversation transcript"
          >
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
              machineState={effectiveMachineState}
              voiceMode={voiceMode}
              onVoiceModeChange={handleVoiceModeChange}
              smartConversationActive={smartConversationActive}
              consentGranted={consentGranted}
              isLockedClinical={isLockedClinical}
              hasPendingConfirmation={Boolean(pendingConfirmation)}
              hasUnresolvedOperation={hasUnresolvedOperation}
              locale={speechLocale}
              onLocaleChange={handleLocaleChange}
              voiceRate={voiceRate}
              onVoiceRateChange={setVoiceRate}
              silenceGracePreset={silenceGracePreset}
              onSilenceGraceChange={setSilenceGracePreset}
              capabilities={capabilities}
              ttsSupported={ttsSupported}
              listening={listening}
              speaking={speaking}
              ttsEnabled={ttsEnabled}
              busy={busy}
              hasLastAssistantReply={Boolean(lastLiveAssistantReply)}
              interimTranscript={interimTranscript}
              autoSubmitPending={autoSubmitPending}
              audioLevel={audioLevel}
              audioMeterActive={audioMeterActive}
              voiceNotice={voiceNotice}
              latencyMetrics={latencyMetrics}
              voiceCapabilities={voiceCapabilities}
              voiceProviderMode={voiceProviderMode}
              onVoiceProviderModeChange={(mode) => {
                stopSpeaking();
                setVoiceProviderMode(mode);
              }}
              activeTtsProviderLabel={activeTtsProviderLabel}
              onStartConversation={handleStartConversation}
              onPauseConversation={handlePauseConversation}
              onEndConversation={handleEndConversation}
              onToggleManualListening={handleToggleListening}
              onInterruptAndSpeak={handleInterruptAndSpeak}
              onCancelAutoSubmit={() => {
                cancelPendingAutoSubmit();
                setMachineState(listening ? "LISTENING" : "IDLE");
              }}
              onSendAutoSubmitNow={handleSendAutoSubmitNow}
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
                  speakAssistantReply(lastLiveAssistantReply, { forceSpeak: true });
                }
              }}
            />

            <form onSubmit={handleSendText} className="composer-form">
              <div className="composer-input-row">
                <input
                  type="text"
                  inputMode={expectedField === "phone" ? "numeric" : "text"}
                  value={draftMessage}
                  maxLength={1000}
                  onChange={(e) => {
                    const nextVal = e.target.value;
                    cancelPendingAutoSubmit();
                    transcriptTrackerRef.current?.applyManualEdit(nextVal);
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
                  disabled={
                    !recognitionSupported ||
                    busy ||
                    speaking ||
                    hasUnresolvedOperation ||
                    isLockedClinical ||
                    Boolean(pendingConfirmation)
                  }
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
