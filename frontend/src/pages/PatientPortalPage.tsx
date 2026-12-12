import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClientError, careloopApi } from "../api/client";
import { AppointmentManagementCard } from "../components/AppointmentManagementCard";
import { CallbackAndSupportCard } from "../components/CallbackAndSupportCard";
import { EmergencyGuidanceBanner } from "../components/EmergencyGuidanceBanner";
import { HospitalInfoCard } from "../components/HospitalInfoCard";
import { JourneyProgress } from "../components/JourneyProgress";
import { MyReportsCard } from "../components/MyReportsCard";
import { PatientLifecyclePanel } from "../components/PatientLifecyclePanel";
import { RecoveryAndSessionDrawer } from "../components/RecoveryAndSessionDrawer";
import { RequestJourneyTimeline } from "../components/RequestJourneyTimeline";
import { StageActionPanel, type TurnDispatchOptions } from "../components/StageActionPanel";
import { VoiceControlsBar } from "../components/VoiceControlsBar";
import type {
  ActivePatientContextSummary,
  AvailableSlotItem,
  BookingOperationResponse,
  ChatTranscriptEntry,
  ConversationAppointmentSummaryItem,
  ConversationTurnRequest,
  ConversationTurnResponse,
  EmergencyGuidanceAlert,
  FamilyRelationship,
  HandoffTicketResult,
  NotificationInboxResponse,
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
  buildSafeVerifiedAnnouncementText,
  canUsePulseSttFallback,
  classifyRecognitionRecovery,
  computeAdaptiveGraceMs,
  detachAndAbortRecognition,
  dispatchVerifiedAssistantAnnouncement,
  isMobileSpeechEnvironment,
  isSpeechSynthesisSupported,
  MAX_SMART_RECOVERY_RETRIES,
  MicAudioLevelMonitor,
  NO_TRANSCRIPT_WATCHDOG_MS,
  probeSpeechCapabilities,
  PULSE_UPLOAD_TIMEOUT_MS,
  PulsePcmAudioRecorder,
  resolveBrowserRecognitionOptions,
  resolveEffectiveVoiceMachineState,
  sanitizeTextForSpeech,
  SmallestAudioTtsPlayer,
  speakSanitizedResponse,
  stopRecognitionGracefully,
  VerifiedAnnouncementGuard,
  VoiceLatencyTracker,
  VoiceTranscriptTracker,
  WebSpeechRecognitionProvider,
  type SilenceGracePreset,
  type SpeechLocale,
  type SpeechRecognitionInstanceLike,
  type VerifiedActionKind,
  type VoiceLatencySnapshot,
  type VoiceMachineState,
  type VoiceMode,
} from "../utils/voiceController.ts";
import {
  getLanguageSwitchNotice,
  getMissingNativeVoiceNotice,
  getUiCopy,
} from "../utils/i18n.ts";
import {
  buildProactiveSpokenReply,
  formatDatesForNaturalSpeech,
  prepareVoiceTranscript,
  resolveExpectedField,
} from "../utils/voiceSpeechNormalizer.ts";

function mapFsmToStage(
  fsm: string,
  collected: Record<string, unknown>,
  patientId?: string | null,
): WorkflowStage {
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
      if (!patientId) return "REGISTRATION";
      return collected.specialty ? "SLOT_SELECTION" : "DEPARTMENT_SELECTION";
    default:
      return "GREETING";
  }
}

export function PatientPortalPage({
  locale: externalLocale,
  onLocaleChange: externalOnLocaleChange,
}: {
  locale?: SpeechLocale;
  onLocaleChange?: (next: SpeechLocale) => void;
} = {}) {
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
  const [activeContext, setActiveContext] = useState<ActivePatientContextSummary | null>(null);
  const [sessionAppointments, setSessionAppointments] = useState<
    ConversationAppointmentSummaryItem[]
  >([]);
  const [notificationInbox, setNotificationInbox] = useState<NotificationInboxResponse | null>(null);
  const [syntheticAccessCode, setSyntheticAccessCode] = useState<string | null>(null);
  const [activeFollowupId, setActiveFollowupId] = useState<string | null>(null);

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
  const sessionGenerationRef = useRef(0);
  const confirmIdemKeysRef = useRef<Record<string, string>>({});
  const inFlightGuardRef = useRef(new InFlightTurnGuard());
  const pendingConfirmationRef = useRef<PendingConfirmationPayload | null>(null);
  pendingConfirmationRef.current = pendingConfirmation;

  // Phase 5 / Voice Assistant 2.0 state
  const capabilities = probeSpeechCapabilities();
  const recognitionSupported = capabilities.recognitionSupported;
  const ttsSupported = isSpeechSynthesisSupported();
  const [internalSpeechLocale, setInternalSpeechLocale] = useState<SpeechLocale>("en-IN");
  const speechLocale = externalLocale ?? internalSpeechLocale;
  const setSpeechLocale = useCallback(
    (next: SpeechLocale) => {
      setInternalSpeechLocale(next);
      externalOnLocaleChange?.(next);
    },
    [externalOnLocaleChange],
  );
  const ui = getUiCopy(speechLocale);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>("manual");
  const [smartConversationActive, setSmartConversationActive] = useState(false);
  const [machineState, setMachineState] = useState<VoiceMachineState>(() =>
    recognitionSupported ? "IDLE" : "ERROR",
  );
  const [listening, setListening] = useState(false);
  const [pulseTranscribing, setPulseTranscribing] = useState(false);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [voiceRate, setVoiceRate] = useState<number>(1.05);
  const [silenceGracePreset, setSilenceGracePreset] = useState<SilenceGracePreset>("balanced");
  const [interimTranscript, setInterimTranscript] = useState("");
  const [autoSubmitPending, setAutoSubmitPending] = useState(false);
  const [emailPrefInput, setEmailPrefInput] = useState("");
  const [emailApptOptIn, setEmailApptOptIn] = useState(false);
  const [emailFollowupOptIn, setEmailFollowupOptIn] = useState(false);
  const [emailPrefBusy, setEmailPrefBusy] = useState(false);
  const [emailPrefNotice, setEmailPrefNotice] = useState<string | null>(null);
  const [emailPrefError, setEmailPrefError] = useState<string | null>(null);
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
  const pulseRecorderRef = useRef(new PulsePcmAudioRecorder());
  const smallestPlayerRef = useRef(new SmallestAudioTtsPlayer());
  const verifiedAnnouncementGuardRef = useRef(new VerifiedAnnouncementGuard());
  const speakEpochRef = useRef(0);
  const activeMicSessionIdRef = useRef(0);
  const transcriptTrackerRef = useRef<VoiceTranscriptTracker | null>(null);
  const autoSubmitTimerRef = useRef<number | null>(null);
  const recoveryTimerRef = useRef<number | null>(null);
  const ttsResumeTimerRef = useRef<number | null>(null);
  const noTranscriptWatchdogRef = useRef<number | null>(null);
  const gracefulStopTimerRef = useRef<number | null>(null);
  const pulseYieldTimerRef = useRef<number | null>(null);
  const pulseUploadAbortRef = useRef<AbortController | null>(null);
  const pulseActiveRef = useRef(false);
  const preferPulseSttRef = useRef(false);
  const hasTranscriptInMicSessionRef = useRef(false);
  const audioActivityStartedRef = useRef(false);
  const manualStopRequestedRef = useRef(false);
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
  const pulseSttReady = canUsePulseSttFallback({
    consentGranted,
    hasSession: Boolean(sessionId && sessionToken),
    smallestSttAvailable: Boolean(voiceCapabilities?.smallest_stt_available),
    supportedLanguages: voiceCapabilities?.supported_languages,
    locale: speechLocale,
  });
  const anySttSupported = recognitionSupported || pulseSttReady;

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
    if (noTranscriptWatchdogRef.current !== null) {
      window.clearTimeout(noTranscriptWatchdogRef.current);
      noTranscriptWatchdogRef.current = null;
    }
    if (gracefulStopTimerRef.current !== null) {
      window.clearTimeout(gracefulStopTimerRef.current);
      gracefulStopTimerRef.current = null;
    }
    if (pulseYieldTimerRef.current !== null) {
      window.clearTimeout(pulseYieldTimerRef.current);
      pulseYieldTimerRef.current = null;
    }
  }, [cancelPendingAutoSubmit]);

  const stopListening = useCallback(() => {
    clearVoiceTimers();
    activeMicSessionIdRef.current += 1;
    hasTranscriptInMicSessionRef.current = false;
    audioActivityStartedRef.current = false;
    manualStopRequestedRef.current = false;
    pulseActiveRef.current = false;
    if (pulseUploadAbortRef.current) {
      try {
        pulseUploadAbortRef.current.abort();
      } catch {
        // Ignore abort errors
      }
      pulseUploadAbortRef.current = null;
    }
    setPulseTranscribing(false);
    const rec = recognitionRef.current;
    recognitionRef.current = null;
    transcriptTrackerRef.current = null;
    detachAndAbortRecognition(rec);
    pulseRecorderRef.current.abort();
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
      const naturalSpeechText = formatDatesForNaturalSpeech(text, speechLocaleRef.current);
      const sanitizedSpeechText = sanitizeTextForSpeech(naturalSpeechText);
      if (!sanitizedSpeechText) {
        options?.onFinished?.();
        return;
      }
      setLastLiveAssistantReply(sanitizedSpeechText);
      const shouldSpeak = Boolean(options?.forceSpeak) || ttsEnabledRef.current;
      if (!shouldSpeak) {
        options?.onFinished?.();
        return;
      }

      const speakEpoch = ++speakEpochRef.current;
      const speakGen = sessionGenerationRef.current;
      const isCurrentPlayback = (): boolean =>
        speakEpoch === speakEpochRef.current && speakGen === sessionGenerationRef.current;

      const playBrowserFallback = (fallbackReason?: string) => {
        if (!isCurrentPlayback()) return;
        if (fallbackReason) {
          setVoiceNotice(fallbackReason);
        }
        setActiveTtsProviderLabel("Browser Web Speech");
        const started = speakSanitizedResponse(sanitizedSpeechText, speechLocaleRef.current, {
          rate: voiceRateRef.current,
          stopMicBeforeSpeak: stopListening,
          onNativeVoiceUnavailable: () => {
            if (isCurrentPlayback()) {
              setVoiceNotice(getMissingNativeVoiceNotice(speechLocaleRef.current));
            }
          },
          callbacks: {
            onStart: () => {
              if (!isCurrentPlayback()) return;
              setSpeaking(true);
              latencyTrackerRef.current.markTtsStarted();
              setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
            },
            onEnd: () => {
              if (!isCurrentPlayback()) return;
              setSpeaking(false);
              options?.onFinished?.();
            },
            onError: () => {
              if (!isCurrentPlayback()) return;
              setSpeaking(false);
              options?.onFinished?.();
            },
          },
        });
        if (!started && isCurrentPlayback()) {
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
            careloopApi
              .synthesizeSpeechAudio(
                {
                  session_id: activeSid,
                  text: sanitizedSpeechText,
                  locale: speechLocaleRef.current,
                  speed: voiceRateRef.current,
                },
                activeTok,
                signal,
              )
              .catch((err) => {
                if (err instanceof ApiClientError && (err.status === 503 || err.status === 401)) {
                  setVoiceCapabilities((prev) =>
                    prev
                      ? {
                          ...prev,
                          smallest_tts_available: false,
                          smallest_stt_available: false,
                          cooldown_active: true,
                        }
                      : prev,
                  );
                  preferPulseSttRef.current = false;
                }
                throw err;
              }),
          {
            stopMicBeforeSpeak: stopListening,
            onStart: (voiceId) => {
              if (!isCurrentPlayback()) return;
              setSpeaking(true);
              setActiveTtsProviderLabel(
                `Smallest.ai (${caps?.tts_model ?? "lightning-v3.1"} · ${voiceId ?? "chinmayi"})`,
              );
              latencyTrackerRef.current.markTtsStarted();
              setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
            },
            onEnd: () => {
              if (!isCurrentPlayback()) return;
              setSpeaking(false);
              options?.onFinished?.();
            },
            onFallback: () => {
              if (!isCurrentPlayback()) return;
              playBrowserFallback(getUiCopy(speechLocaleRef.current).notices.smallAiFallback);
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

  const announceVerifiedAssistantMessage = useCallback(
    (params: {
      key: string;
      kind: VerifiedActionKind;
      transcriptText: string;
      verified: boolean;
      sessionGeneration: number;
      workflowStage?: WorkflowStage;
      providerName?: string | null;
      slotLabel?: string | null;
      clinicName?: string | null;
      contextId?: string | null;
    }) => {
      verifiedAnnouncementGuardRef.current.syncSession(
        sessionGenerationRef.current,
        activeContext?.context_id ?? null,
      );
      const safeSpokenText = buildSafeVerifiedAnnouncementText({
        kind: params.kind,
        locale: speechLocaleRef.current,
        providerName: params.providerName,
        slotLabel: params.slotLabel,
        clinicName: params.clinicName,
        fallbackMessage: params.transcriptText,
      });
      const expectedGen = params.sessionGeneration;
      dispatchVerifiedAssistantAnnouncement({
        guard: verifiedAnnouncementGuardRef.current,
        request: {
          key: params.key,
          transcriptText: params.transcriptText,
          spokenText: safeSpokenText,
          verified: params.verified,
          historical: false,
          sessionGeneration: expectedGen,
          contextId: params.contextId,
        },
        appendTranscript: (text) => {
          appendMessage({
            role: "assistant",
            text,
            workflowStage: params.workflowStage,
          });
        },
        speak: (spokenText, opts) => {
          speakAssistantReply(spokenText, opts);
        },
        onAfterSpeak: () => {
          if (expectedGen !== sessionGenerationRef.current) return;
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
            if (ttsResumeTimerRef.current !== null) {
              window.clearTimeout(ttsResumeTimerRef.current);
            }
            ttsResumeTimerRef.current = window.setTimeout(() => {
              ttsResumeTimerRef.current = null;
              if (
                expectedGen === sessionGenerationRef.current &&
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
          }
        },
      });
    },
    [activeContext?.context_id, appendMessage, speakAssistantReply],
  );

  const syncLifecycleState = useCallback(async (sid: string, tok: string) => {
    const genAtSync = sessionGenerationRef.current;
    try {
      const [ctxRes, apptsRes] = await Promise.all([
        careloopApi.getActiveContext(sid, tok).catch(() => null),
        careloopApi.getSessionAppointments(sid, tok).catch(() => null),
      ]);
      if (genAtSync !== sessionGenerationRef.current) return;
      if (ctxRes) {
        setActiveContext(ctxRes);
      }
      if (apptsRes?.appointments) {
        setSessionAppointments(apptsRes.appointments);
      }
      if (ctxRes?.patient_id) {
        const inboxRes = await careloopApi.getNotificationInbox(sid, tok).catch(() => null);
        if (genAtSync === sessionGenerationRef.current && inboxRes) {
          setNotificationInbox(inboxRes);
        }
      } else {
        setNotificationInbox(null);
      }
    } catch {
      // Non-fatal lifecycle sync
    }
  }, []);

  const applyRecoveredState = useCallback(
    (rec: SessionRecoverResponse, token: string, fallbackOperationId?: string) => {
      const s = rec.session;
      setSessionId(s.session_id);
      setSessionToken(token);
      setExpiresAt(s.expires_at);
      setSessionStatus(s);
      setRecoveryData(rec);
      setErrorBanner(null);
      setStageError(null);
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

      const stage = mapFsmToStage(s.fsm_state, s.collected_slots ?? {}, s.patient_id ?? null);
      const hasBackendPendingConfirm = Boolean(
        s.pending_action &&
          (s.fsm_state === "CONFIRMING_REGISTRATION" || s.fsm_state === "CONFIRMING_BOOKING"),
      );
      if (!hasBackendPendingConfirm) {
        setPendingConfirmation(null);
      }
      const recoveredSlots = Array.isArray(rec.available_slots) ? rec.available_slots : [];
      if (stage === "SLOT_SELECTION" && recoveredSlots.length > 0) {
        setAvailableSlots(recoveredSlots);
      } else if (stage !== "SLOT_SELECTION" && stage !== "BOOKING_CONFIRMATION") {
        setAvailableSlots([]);
      }

      const recUi = getUiCopy(speechLocaleRef.current);
      const friendlyStage =
        recUi.journey.stageNames[stage as keyof typeof recUi.journey.stageNames] ?? stage;
      setLastTurnResponse((prev) => ({
        assistant_message:
          prev?.assistant_message ?? recUi.notices.manualRecovered(friendlyStage),
        session_state: {
          fsm_state: s.fsm_state,
          workflow_stage: stage,
          consent_status: s.consent_status,
          patient_id: s.patient_id ?? null,
          last_checkpoint_seq: s.last_checkpoint_seq,
        },
        collected_fields: s.collected_slots ?? {},
        missing_fields: [],
        available_slots:
          stage === "SLOT_SELECTION"
            ? recoveredSlots.length > 0
              ? recoveredSlots
              : prev?.available_slots ?? []
            : stage === "BOOKING_CONFIRMATION"
            ? prev?.available_slots ?? []
            : [],
        pending_confirmation: hasBackendPendingConfirm ? prev?.pending_confirmation ?? null : null,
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
      void syncLifecycleState(s.session_id, token);
      return opId;
    },
    [syncLifecycleState],
  );

  const invalidateExpiredSession = useCallback(
    (bannerMsg: string) => {
      sessionGenerationRef.current += 1;
    speakEpochRef.current += 1;
    verifiedAnnouncementGuardRef.current.reset(sessionGenerationRef.current);
      setSmartConversationActive(false);
      stopListening();
      stopSpeaking();
      setMachineState("STOPPED");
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
      setPendingRetry(null);
      setOperationIdInput("");
      setActiveContext(null);
      setSessionAppointments([]);
      setNotificationInbox(null);
      setSyntheticAccessCode(null);
      setActiveFollowupId(null);
      confirmIdemKeysRef.current = {};
      setErrorBanner(bannerMsg);
      setStageError(bannerMsg);
    },
    [stopListening, stopSpeaking],
  );

  // Recover active tab session automatically on page refresh (including clinical safety & operation reconciliation)
  useEffect(() => {
    const stored = loadStoredSession();
    if (!stored) return;
    if (stored.lastOperationId) {
      setOperationIdInput(stored.lastOperationId);
    }

    const genAtStart = sessionGenerationRef.current;
    let active = true;
    setBusy(true);
    careloopApi
      .recoverSession(stored.sessionId, stored.sessionToken)
      .then(async (rec) => {
        if (!active || genAtStart !== sessionGenerationRef.current) return;
        const opId = applyRecoveredState(rec, stored.sessionToken, stored.lastOperationId);
        const recUi = getUiCopy(speechLocaleRef.current);
        const friendlyState =
          recUi.journey.stageNames[
            rec.session.fsm_state as keyof typeof recUi.journey.stageNames
          ] ?? recUi.session.activeFallback;
        appendMessage({
          role: "system",
          text: recUi.notices.manualRecovered(friendlyState),
        });

        if (opId) {
          try {
            const op = await careloopApi.getBookingOperationStatus(
              opId,
              rec.session.session_id,
              stored.sessionToken,
            );
            if (!active || genAtStart !== sessionGenerationRef.current) return;
            setBookingResult(op);
            appendMessage({
              role: "system",
              text: recUi.notices.statusUpdated(op.verified_post_commit ? recUi.receipt.verifiedSeal : op.status),
            });
          } catch {
            // Non-booking operation IDs (e.g. registration) are safely ignored here.
          }
        }
      })
      .catch((err: unknown) => {
        if (!active || genAtStart !== sessionGenerationRef.current) return;
        if (err instanceof ApiClientError) {
          if (err.emergencyGuidance) {
            setEmergencyAlert(err.emergencyGuidance);
            setIsLockedClinical(true);
          }
          const classified = classifyTurnFailure(err, null, speechLocaleRef.current);
          if (err.status === 401 || err.status === 404) {
            invalidateExpiredSession(classified.bannerMessage);
          } else {
            setErrorBanner(classified.bannerMessage);
          }
          appendMessage({
            role: "system",
            text: classified.transcriptMessage,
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
  }, [appendMessage, applyRecoveredState, invalidateExpiredSession]);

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
          const pollUi = getUiCopy(speechLocaleRef.current);
          if (updated.verified_post_commit && updated.status === "verified") {
            appendMessage({
              role: "system",
              text: pollUi.notices.statusUpdated(pollUi.receipt.verifiedSeal),
            });
            return;
          }
          if (updated.requires_staff_escalation || updated.recovery_status === "escalated") {
            appendMessage({
              role: "system",
              text: pollUi.notices.statusUpdated(pollUi.journey.handoffQueued),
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
      text: getUiCopy(speechLocaleRef.current).notices.sessionStarted,
    });
    return { id: created.session_id, token: created.session_token };
  }, [appendMessage, sessionId, sessionToken]);

  const handleError = useCallback((err: unknown, opId?: string | null) => {
    if (err instanceof ApiClientError && err.emergencyGuidance) {
      // Emergency guidance always takes priority over ordinary errors.
      setEmergencyAlert(err.emergencyGuidance);
      setIsLockedClinical(true);
    }
    const classified = classifyTurnFailure(err, opId, speechLocaleRef.current);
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

      const genAtStart = sessionGenerationRef.current;

      try {
        const creds = await ensureSession();
        if (genAtStart !== sessionGenerationRef.current) return;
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
          if (genAtStart !== sessionGenerationRef.current) return;
          latencyTrackerRef.current.markBackendResponded();
          setLatencyMetrics(latencyTrackerRef.current.getSnapshot());

          setPendingRetry(null);
          const isKnowledgeTurn = data.nlu_status === "not_invoked_hospital_knowledge";
          setLastTurnResponse((prev) =>
            isKnowledgeTurn && prev
              ? {
                  ...prev,
                  assistant_message: data.assistant_message,
                  nlu_status: data.nlu_status,
                  knowledge_answer: data.knowledge_answer ?? null,
                }
              : data,
          );
          if (!isKnowledgeTurn) {
            setAvailableSlots(data.available_slots ?? []);
            setPendingConfirmation(data.pending_confirmation ?? null);
          }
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

          if (data.active_context) {
            setActiveContext(data.active_context);
          }
          if (data.session_appointments) {
            setSessionAppointments(data.session_appointments);
          }
          if (data.synthetic_access_code) {
            setSyntheticAccessCode(data.synthetic_access_code);
          }
          if (data.booking_verification_status?.verified_post_commit) {
            setActiveFollowupId(null);
          }
          if (data.session_state.patient_id) {
            void careloopApi
              .getNotificationInbox(creds.id, creds.token)
              .then((inboxRes) => {
                if (genAtStart === sessionGenerationRef.current) {
                  setNotificationInbox(inboxRes);
                }
              })
              .catch(() => {
                // Non-fatal inbox sync
              });
          } else {
            setNotificationInbox(null);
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
            .then((updatedStatus) => {
              if (genAtStart === sessionGenerationRef.current) {
                setSessionStatus(updatedStatus);
              }
            })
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
          if (genAtStart !== sessionGenerationRef.current) return;
          const classified = handleError(err, resolvedOpId);
          if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
            invalidateExpiredSession(classified.bannerMessage);
            return;
          }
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
              if (genAtStart === sessionGenerationRef.current) {
                applyRecoveredState(rec, creds.token);
                // Keep helpful context banner if recovery cleared invalid controls
                if (err instanceof ApiClientError && err.status === 403) {
                  setErrorBanner(classified.bannerMessage);
                  setStageError(classified.bannerMessage);
                }
              }
            } catch (recErr) {
              if (
                recErr instanceof ApiClientError &&
                (recErr.status === 401 || recErr.status === 404) &&
                genAtStart === sessionGenerationRef.current
              ) {
                const recClassified = classifyTurnFailure(recErr, null, speechLocaleRef.current);
                invalidateExpiredSession(recClassified.bannerMessage);
              }
            }
          }
          if (classified.shouldReconcileOperation && resolvedOpId) {
            try {
              const op = await careloopApi.getBookingOperationStatus(
                resolvedOpId,
                creds.id,
                creds.token,
              );
              if (genAtStart === sessionGenerationRef.current) {
                setBookingResult(op);
              }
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
      invalidateExpiredSession,
      speakAssistantReply,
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

  const applyPreparedVoiceDraft = useCallback(
    (
      rawDraftText: string,
      opts?: {
        hasInterim?: boolean;
        activeTracker?: VoiceTranscriptTracker | null;
        defaultNotice?: string | null;
      },
    ) => {
      const curLocale = speechLocaleRef.current;
      const curUi = getUiCopy(curLocale);
      const prepared = prepareVoiceTranscript(rawDraftText, {
        expectedField: expectedFieldRef.current,
        locale: curLocale,
      });
      if (opts?.activeTracker && prepared.normalizedText !== rawDraftText) {
        opts.activeTracker.rebaseCleanDraft(prepared.normalizedText);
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
            failedPhoneVoiceAttemptsRef.current >= 2 ? curUi.notices.phoneFormHint : "";
          setVoiceNotice(`${prepared.clarificationNotice}${structuredHint}`);
        } else {
          setVoiceNotice(prepared.clarificationNotice);
        }
        setMachineState(listening ? "LISTENING" : "IDLE");
        return;
      }

      if (expectedFieldRef.current === "phone") {
        failedPhoneVoiceAttemptsRef.current = 0;
      }
      if (prepared.normalizedText !== prepared.originalText) {
        setVoiceNotice(curUi.notices.recognizedPrefix(prepared.originalText));
      } else if (opts?.defaultNotice !== undefined) {
        setVoiceNotice(opts.defaultNotice);
      }

      if (
        voiceModeRef.current === "smart" &&
        smartWantedRef.current &&
        !opts?.hasInterim &&
        prepared.safeForAutoSubmit
      ) {
        scheduleSmartAutoSubmit(prepared.normalizedText);
      } else if (!opts?.hasInterim) {
        setMachineState(listening ? "LISTENING" : "IDLE");
      }
    },
    [cancelPendingAutoSubmit, listening, scheduleSmartAutoSubmit],
  );

  const transcribePulseWav = useCallback(
    async (wavBlob: Blob | null, capturedSessionId: number) => {
      if (activeMicSessionIdRef.current !== capturedSessionId) return;
      pulseActiveRef.current = false;
      setListening(false);
      setAudioMeterActive(false);
      setAudioLevel(0);
      setInterimTranscript("");

      const curLocale = speechLocaleRef.current;
      const curUi = getUiCopy(curLocale);
      const activeSid = sessionIdRef.current;
      const activeTok = sessionTokenRef.current;
      const caps = voiceCapabilitiesRef.current;

      if (
        !canUsePulseSttFallback({
          consentGranted: consentGrantedRef.current,
          hasSession: Boolean(activeSid && activeTok),
          smallestSttAvailable: Boolean(caps?.smallest_stt_available),
          supportedLanguages: caps?.supported_languages,
          locale: curLocale,
        }) ||
        !activeSid ||
        !activeTok
      ) {
        setMachineState("STOPPED");
        setVoiceNotice(curUi.notices.pulseConsentRequired);
        return;
      }

      if (!wavBlob || wavBlob.size < 64) {
        setMachineState("STOPPED");
        setVoiceNotice(curUi.notices.speechTooShort);
        return;
      }

      const controller = new AbortController();
      pulseUploadAbortRef.current = controller;
      const timeoutId = window.setTimeout(() => controller.abort(), PULSE_UPLOAD_TIMEOUT_MS);
      setPulseTranscribing(true);
      setMachineState("PROCESSING");
      setVoiceNotice(curUi.notices.pulseTranscribing);

      try {
        const res = await careloopApi.transcribePulseAudio(
          { session_id: activeSid, locale: curLocale, audioBlob: wavBlob },
          activeTok,
          controller.signal,
        );
        if (activeMicSessionIdRef.current !== capturedSessionId) return;
        latencyTrackerRef.current.markFinalResult();

        const spoken = (res.transcript || "").trim();
        if (!spoken) {
          preferPulseSttRef.current = false;
          setMachineState("STOPPED");
          setVoiceNotice(curUi.notices.noTranscriptDetected);
          return;
        }
        const existing = draftMessageRef.current.trim();
        const combined = existing ? `${existing} ${spoken}`.slice(0, 1000) : spoken.slice(0, 1000);
        applyPreparedVoiceDraft(combined, {
          hasInterim: false,
          defaultNotice: res.requires_emergency_112 ? curUi.notices.speechTooShort : null,
        });
      } catch (err) {
        if (controller.signal.aborted && activeMicSessionIdRef.current !== capturedSessionId) {
          return;
        }
        if (err instanceof ApiClientError) {
          if (err.status === 401 || err.status === 404) {
            invalidateExpiredSession(err.message);
            return;
          }
          if (err.status === 403) {
            setMachineState("STOPPED");
            setVoiceNotice(curUi.notices.pulseConsentRequired);
            return;
          }
          if (err.status === 503) {
            setVoiceCapabilities((prev) =>
              prev
                ? {
                    ...prev,
                    smallest_stt_available: false,
                    smallest_tts_available: false,
                    cooldown_active: true,
                  }
                : prev,
            );
            preferPulseSttRef.current = false;
          }
        }
        setSmartConversationActive(false);
        setMachineState("ERROR");
        setVoiceNotice(curUi.notices.pulseErrorFallback);
      } finally {
        window.clearTimeout(timeoutId);
        if (pulseUploadAbortRef.current === controller) {
          pulseUploadAbortRef.current = null;
        }
        setPulseTranscribing(false);
      }
    },
    [applyPreparedVoiceDraft, invalidateExpiredSession],
  );

  const startPulseCapture = useCallback(
    (initialNotice?: string) => {
      if (
        pulseActiveRef.current ||
        recognitionRef.current ||
        busyRef.current ||
        speakingRef.current ||
        isLockedClinicalRef.current ||
        pendingConfirmationRef.current ||
        hasUnresolvedOpRef.current
      ) {
        return;
      }
      const curLocale = speechLocaleRef.current;
      const curUi = getUiCopy(curLocale);
      const caps = voiceCapabilitiesRef.current;
      if (
        !canUsePulseSttFallback({
          consentGranted: consentGrantedRef.current,
          hasSession: Boolean(sessionIdRef.current && sessionTokenRef.current),
          smallestSttAvailable: Boolean(caps?.smallest_stt_available),
          supportedLanguages: caps?.supported_languages,
          locale: curLocale,
        })
      ) {
        setMachineState("STOPPED");
        setVoiceNotice(curUi.notices.pulseConsentRequired);
        return;
      }

      clearVoiceTimers();
      stopSpeaking();
      const micSessionId = ++activeMicSessionIdRef.current;
      pulseActiveRef.current = true;
      latencyTrackerRef.current.setProviderLabel("Smallest.ai Pulse (Fallback)");
      latencyTrackerRef.current.markMicRequested();
      setMachineState("STARTING");
      setVoiceNotice(initialNotice ?? curUi.notices.pulseRecordingActive);

      void pulseRecorderRef.current
        .start({
          autoStopOnSilence: voiceModeRef.current === "smart" && smartWantedRef.current,
          onLevel: (lvl) => {
            if (activeMicSessionIdRef.current === micSessionId && pulseActiveRef.current) {
              setAudioLevel(lvl);
            }
          },
          onSpeechDetected: () => {
            if (activeMicSessionIdRef.current === micSessionId && pulseActiveRef.current) {
              latencyTrackerRef.current.markUtteranceBoundary();
              setMachineState("HEARING_SPEECH");
            }
          },
          onAutoFinish: (wavBlob) => {
            if (activeMicSessionIdRef.current === micSessionId && pulseActiveRef.current) {
              void transcribePulseWav(wavBlob, micSessionId);
            }
          },
          onError: (errCode) => {
            if (activeMicSessionIdRef.current !== micSessionId) return;
            pulseActiveRef.current = false;
            setListening(false);
            setAudioMeterActive(false);
            setAudioLevel(0);
            if (errCode === "not-allowed") {
              setPermissionDenied(true);
            }
            setSmartConversationActive(false);
            setMachineState("ERROR");
            setVoiceNotice(curUi.notices.pulseErrorFallback);
          },
        })
        .then((started) => {
          if (activeMicSessionIdRef.current !== micSessionId) {
            if (started) pulseRecorderRef.current.abort();
            return;
          }
          if (started) {
            latencyTrackerRef.current.markMicStarted();
            setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
            setListening(true);
            setAudioMeterActive(true);
            setPermissionDenied(false);
            setMachineState("LISTENING");
          } else {
            pulseActiveRef.current = false;
          }
        });
    },
    [clearVoiceTimers, stopSpeaking, transcribePulseWav],
  );

  const fallbackToPulseOrNotify = useCallback(
    (fallbackReasonNotice: string) => {
      // Ensure browser SpeechRecognition releases the microphone completely before Pulse captures.
      stopListening();
      const curLocale = speechLocaleRef.current;
      const curUi = getUiCopy(curLocale);
      const caps = voiceCapabilitiesRef.current;
      if (
        canUsePulseSttFallback({
          consentGranted: consentGrantedRef.current,
          hasSession: Boolean(sessionIdRef.current && sessionTokenRef.current),
          smallestSttAvailable: Boolean(caps?.smallest_stt_available),
          supportedLanguages: caps?.supported_languages,
          locale: curLocale,
        })
      ) {
        preferPulseSttRef.current = true;
        setMachineState("STARTING");
        setVoiceNotice(curUi.notices.pulseSwitchedFallback);
        const expectedSessionGen = sessionGenerationRef.current;
        pulseYieldTimerRef.current = window.setTimeout(() => {
          pulseYieldTimerRef.current = null;
          if (expectedSessionGen !== sessionGenerationRef.current) return;
          startPulseCapture(curUi.notices.pulseSwitchedFallback);
        }, 140);
        return;
      }
      setSmartConversationActive(false);
      setMachineState("STOPPED");
      setVoiceNotice(
        consentGrantedRef.current ? fallbackReasonNotice : curUi.notices.pulseConsentRequired,
      );
    },
    [startPulseCapture, stopListening],
  );

  const startListening = useCallback((opts?: { disablePhraseBiasing?: boolean }) => {
    if (listening || recognitionRef.current || pulseActiveRef.current) {
      return;
    }
    if (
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

    const curLocale = speechLocaleRef.current;
    const curUi = getUiCopy(curLocale);
    const caps = voiceCapabilitiesRef.current;
    const canPulse = canUsePulseSttFallback({
      consentGranted: consentGrantedRef.current,
      hasSession: Boolean(sessionIdRef.current && sessionTokenRef.current),
      smallestSttAvailable: Boolean(caps?.smallest_stt_available),
      supportedLanguages: caps?.supported_languages,
      locale: curLocale,
    });

    if ((!capabilities.recognitionSupported || preferPulseSttRef.current) && canPulse) {
      startPulseCapture();
      return;
    }
    if (!capabilities.recognitionSupported) {
      setMachineState("ERROR");
      setVoiceNotice(curUi.notices.pulseConsentRequired);
      return;
    }

    clearVoiceTimers();
    stopSpeaking();
    setVoiceNotice(null);
    latencyTrackerRef.current.setProviderLabel(capabilities.providerLabel);

    const recOptions = resolveBrowserRecognitionOptions({
      isMobile: isMobileSpeechEnvironment(),
    });
    const rec = WebSpeechRecognitionProvider.createRecognition(speechLocaleRef.current, {
      continuous: recOptions.continuous,
      interimResults: recOptions.interimResults,
      enablePhraseBiasing: opts?.disablePhraseBiasing ? false : enablePhraseBiasingRef.current,
    });
    if (!rec) return;

    const sessionId = ++activeMicSessionIdRef.current;
    hasTranscriptInMicSessionRef.current = false;
    audioActivityStartedRef.current = false;
    manualStopRequestedRef.current = false;
    const tracker = new VoiceTranscriptTracker(draftMessageRef.current, 1000);
    transcriptTrackerRef.current = tracker;
    latencyTrackerRef.current.markMicRequested();
    setMachineState("STARTING");

    const isActiveSession = (): boolean =>
      activeMicSessionIdRef.current === sessionId && recognitionRef.current === rec;

    const armNoTranscriptWatchdog = () => {
      if (noTranscriptWatchdogRef.current !== null) {
        window.clearTimeout(noTranscriptWatchdogRef.current);
      }
      noTranscriptWatchdogRef.current = window.setTimeout(() => {
        noTranscriptWatchdogRef.current = null;
        if (!isActiveSession() || hasTranscriptInMicSessionRef.current) return;
        const curNotice = getUiCopy(speechLocaleRef.current).notices.noTranscriptDetected;
        fallbackToPulseOrNotify(curNotice);
      }, NO_TRANSCRIPT_WATCHDOG_MS);
    };

    rec.onstart = () => {
      if (!isActiveSession()) return;
      latencyTrackerRef.current.markMicStarted();
      setLatencyMetrics(latencyTrackerRef.current.getSnapshot());
      setListening(true);
      setPermissionDenied(false);
      setInterimTranscript("");
      setMachineState("LISTENING");
      armNoTranscriptWatchdog();
      // Never open concurrent WebAudio getUserMedia on mobile/Android during browser SpeechRecognition.
      if (!recOptions.disableAudioMeterDuringRecognition) {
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
      }
    };

    rec.onaudiostart = () => {
      if (!isActiveSession()) return;
      audioActivityStartedRef.current = true;
      if (recOptions.disableAudioMeterDuringRecognition) {
        setAudioLevel(0.28);
      }
    };

    rec.onsoundstart = () => {
      if (!isActiveSession()) return;
      audioActivityStartedRef.current = true;
      if (recOptions.disableAudioMeterDuringRecognition) {
        setAudioLevel(0.45);
      }
    };

    rec.onspeechstart = () => {
      if (!isActiveSession()) return;
      audioActivityStartedRef.current = true;
      if (recOptions.disableAudioMeterDuringRecognition) {
        setAudioLevel(0.68);
      }
      // Extend no-transcript watchdog once active speech is detected so longer utterances aren't cut off.
      armNoTranscriptWatchdog();
      latencyTrackerRef.current.markUtteranceBoundary();
      setMachineState("HEARING_SPEECH");
    };

    rec.onnomatch = () => {
      if (!isActiveSession()) return;
      setVoiceNotice(getUiCopy(speechLocaleRef.current).notices.speechNoMatch);
    };

    rec.onresult = (ev) => {
      if (!isActiveSession()) return;
      const activeTracker = transcriptTrackerRef.current;
      if (!activeTracker) return;
      smartRecoveryAttemptsRef.current = 0;

      const update = activeTracker.applyRecognitionEvent(ev);
      if (update.hasAnySpeechInEvent || update.interimText || update.hasNewFinal) {
        hasTranscriptInMicSessionRef.current = true;
        if (noTranscriptWatchdogRef.current !== null) {
          window.clearTimeout(noTranscriptWatchdogRef.current);
          noTranscriptWatchdogRef.current = null;
        }
      }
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
        applyPreparedVoiceDraft(update.draftText, {
          hasInterim: Boolean(update.interimText),
          activeTracker,
        });
      }
    };

    rec.onerror = (ev) => {
      if (!isActiveSession()) return;
      if (noTranscriptWatchdogRef.current !== null) {
        window.clearTimeout(noTranscriptWatchdogRef.current);
        noTranscriptWatchdogRef.current = null;
      }
      if (gracefulStopTimerRef.current !== null) {
        window.clearTimeout(gracefulStopTimerRef.current);
        gracefulStopTimerRef.current = null;
      }
      manualStopRequestedRef.current = false;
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

      const errNorm = (ev.error ?? "").toLowerCase();
      if (
        (errNorm === "network" ||
          errNorm === "audio-capture" ||
          errNorm === "no-speech" ||
          errNorm === "no-match" ||
          errNorm === "nomatch") &&
        safeForFallback
      ) {
        fallbackToPulseOrNotify(decision.message);
        return;
      }

      setMachineState(errNorm === "aborted" ? "STOPPED" : "ERROR");
      setVoiceNotice(decision.message);
    };

    rec.onend = () => {
      if (!isActiveSession()) return;
      if (noTranscriptWatchdogRef.current !== null) {
        window.clearTimeout(noTranscriptWatchdogRef.current);
        noTranscriptWatchdogRef.current = null;
      }
      if (gracefulStopTimerRef.current !== null) {
        window.clearTimeout(gracefulStopTimerRef.current);
        gracefulStopTimerRef.current = null;
      }
      const receivedTranscript = hasTranscriptInMicSessionRef.current;
      const hadAudio = audioActivityStartedRef.current;
      const wasManualStop = manualStopRequestedRef.current;
      manualStopRequestedRef.current = false;

      audioMonitorRef.current.stop();
      setAudioMeterActive(false);
      setAudioLevel(0);
      recognitionRef.current = null;
      transcriptTrackerRef.current = null;
      setListening(false);
      setInterimTranscript("");

      if (wasManualStop) {
        if (!receivedTranscript && hadAudio) {
          fallbackToPulseOrNotify(getUiCopy(speechLocaleRef.current).notices.noTranscriptDetected);
          return;
        }
        if (!autoSubmitPendingRef.current && !busyRef.current) {
          setMachineState("STOPPED");
        }
        return;
      }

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
        (receivedTranscript || smartRecoveryAttemptsRef.current < MAX_SMART_RECOVERY_RETRIES)
      ) {
        if (!receivedTranscript) {
          smartRecoveryAttemptsRef.current += 1;
        }
        recoveryTimerRef.current = window.setTimeout(() => {
          recoveryTimerRef.current = null;
          startListeningRef.current?.();
        }, 250);
      } else if (!receivedTranscript && (hadAudio || smartWantedRef.current)) {
        fallbackToPulseOrNotify(getUiCopy(speechLocaleRef.current).notices.noTranscriptDetected);
      } else if (!autoSubmitPendingRef.current && !busyRef.current) {
        setMachineState("IDLE");
      }
    };

    recognitionRef.current = rec;
    try {
      rec.start();
    } catch {
      if (isActiveSession()) {
        fallbackToPulseOrNotify(
          "Unable to start browser voice recognition. Please type your request below.",
        );
      }
    }
  }, [
    applyPreparedVoiceDraft,
    cancelPendingAutoSubmit,
    capabilities.providerLabel,
    capabilities.recognitionSupported,
    clearVoiceTimers,
    fallbackToPulseOrNotify,
    listening,
    startPulseCapture,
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
    if (pulseActiveRef.current) {
      const wavBlob = pulseRecorderRef.current.stopAndBuildWav();
      void transcribePulseWav(wavBlob, activeMicSessionIdRef.current);
      return;
    }
    const rec = recognitionRef.current;
    if (listening || rec) {
      if (!rec) {
        stopListening();
        setMachineState("STOPPED");
        return;
      }
      if (manualStopRequestedRef.current) {
        stopListening();
        setMachineState("STOPPED");
        return;
      }
      if (noTranscriptWatchdogRef.current !== null) {
        window.clearTimeout(noTranscriptWatchdogRef.current);
        noTranscriptWatchdogRef.current = null;
      }
      manualStopRequestedRef.current = true;
      setMachineState("FINALIZING");
      const capturedSessionId = activeMicSessionIdRef.current;
      gracefulStopTimerRef.current = stopRecognitionGracefully(rec, () => {
        gracefulStopTimerRef.current = null;
        if (activeMicSessionIdRef.current === capturedSessionId && recognitionRef.current === rec) {
          const hadNoTranscript = !hasTranscriptInMicSessionRef.current && audioActivityStartedRef.current;
          if (hadNoTranscript) {
            fallbackToPulseOrNotify(getUiCopy(speechLocaleRef.current).notices.noTranscriptDetected);
          } else {
            stopListening();
            setMachineState("STOPPED");
          }
        }
      });
      return;
    }
    startListening();
  }, [fallbackToPulseOrNotify, listening, startListening, stopListening, transcribePulseWav]);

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
        smartWantedRef.current = false;
        voiceModeRef.current = "manual";
        setSmartConversationActive(false);
        stopListening();
        setMachineState("IDLE");
      } else {
        voiceModeRef.current = nextMode;
      }
      setVoiceMode(nextMode);
    },
    [stopListening],
  );

  const handleStartConversation = useCallback(() => {
    if (!anySttSupported) {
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
    voiceModeRef.current = "smart";
    smartWantedRef.current = true;
    setVoiceMode("smart");
    setSmartConversationActive(true);
    setVoiceNotice(null);
    if (typeof window !== "undefined" && window.speechSynthesis) {
      try {
        window.speechSynthesis.getVoices();
      } catch {
        // Ignore
      }
    }
    startListening();
  }, [anySttSupported, startListening]);

  const handlePauseConversation = useCallback(() => {
    smartWantedRef.current = false;
    setSmartConversationActive(false);
    stopListening();
    setMachineState("STOPPED");
    setVoiceNotice("Conversation paused. Click Start Conversation or edit text below to continue.");
  }, [stopListening]);

  const handleEndConversation = useCallback(() => {
    smartWantedRef.current = false;
    voiceModeRef.current = "manual";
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
      if (listening || recognitionRef.current || pulseActiveRef.current || autoSubmitPending) {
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
      if (
        document.hidden &&
        (smartWantedRef.current ||
          recognitionRef.current ||
          pulseActiveRef.current ||
          speakingRef.current)
      ) {
        setSmartConversationActive(false);
        stopListening();
        stopSpeaking();
        setMachineState("STOPPED");
        setVoiceNotice(getUiCopy(speechLocaleRef.current).notices.tabHiddenPaused);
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
    const genAtStart = sessionGenerationRef.current;
    setBusy(true);
    setErrorBanner(null);
    try {
      const s = await careloopApi.getSessionStatus(sessionId, sessionToken);
      if (genAtStart !== sessionGenerationRef.current) return;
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
      if (genAtStart !== sessionGenerationRef.current) return;
      const classified = handleError(err);
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
        invalidateExpiredSession(classified.bannerMessage);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleRecoverSession = async () => {
    if (!sessionId || !sessionToken || busy) return;
    const genAtStart = sessionGenerationRef.current;
    setBusy(true);
    setErrorBanner(null);
    try {
      const rec = await careloopApi.recoverSession(sessionId, sessionToken);
      if (genAtStart !== sessionGenerationRef.current) return;
      applyRecoveredState(rec, sessionToken);
    } catch (err) {
      if (genAtStart !== sessionGenerationRef.current) return;
      const classified = handleError(err);
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
        invalidateExpiredSession(classified.bannerMessage);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleResumeManual = async (manualSessionId: string, manualToken: string) => {
    const genAtStart = sessionGenerationRef.current;
    setBusy(true);
    setErrorBanner(null);
    try {
      const rec = await careloopApi.recoverSession(manualSessionId, manualToken);
      if (genAtStart !== sessionGenerationRef.current) return;
      applyRecoveredState(rec, manualToken);
      const curUi = getUiCopy(speechLocaleRef.current);
      const friendlyState =
        curUi.journey.stageNames[
          rec.session.fsm_state as keyof typeof curUi.journey.stageNames
        ] ?? curUi.session.activeFallback;
      appendMessage({
        role: "system",
        text: curUi.notices.manualRecovered(friendlyState),
      });
    } catch (err) {
      if (genAtStart !== sessionGenerationRef.current) return;
      const classified = handleError(err);
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
        invalidateExpiredSession(classified.bannerMessage);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleCheckOperation = async (operationId: string) => {
    if (!sessionId || !sessionToken || !operationId || busy) return;
    const genAtStart = sessionGenerationRef.current;
    setBusy(true);
    setErrorBanner(null);
    try {
      const op = await careloopApi.getBookingOperationStatus(operationId, sessionId, sessionToken);
      if (genAtStart !== sessionGenerationRef.current) return;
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
      const curUi = getUiCopy(speechLocaleRef.current);
      if (op.verified_post_commit) {
        setActiveFollowupId(null);
        void syncLifecycleState(sessionId, sessionToken);
      }
      appendMessage({
        role: "system",
        text: curUi.notices.statusUpdated(
          op.verified_post_commit ? curUi.receipt.verifiedSeal : op.status,
        ),
      });
    } catch (err) {
      if (genAtStart !== sessionGenerationRef.current) return;
      const classified = handleError(err);
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 404)) {
        invalidateExpiredSession(classified.bannerMessage);
      }
    } finally {
      setBusy(false);
    }
  };

  const handleResetSession = () => {
    if (hasUnresolvedBookingOperation(bookingResult, pendingRetry)) {
      setErrorBanner(getUiCopy(speechLocaleRef.current).notices.clearBlocked);
      return;
    }
    sessionGenerationRef.current += 1;
    speakEpochRef.current += 1;
    verifiedAnnouncementGuardRef.current.reset(sessionGenerationRef.current);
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
    setActiveContext(null);
    setSessionAppointments([]);
    setNotificationInbox(null);
    setSyntheticAccessCode(null);
    setActiveFollowupId(null);
    confirmIdemKeysRef.current = {};
    setTranscript([]);
  };

  const applyContextSwitchResult = useCallback(
    async (
      sid: string,
      tok: string,
      res: {
        active_context: ActivePatientContextSummary;
        fsm_state: string;
        workflow_stage: WorkflowStage;
        collected_fields: Record<string, unknown>;
        message: string;
      },
      originSessionGen = sessionGenerationRef.current,
    ) => {
      if (originSessionGen !== sessionGenerationRef.current) return;
      setActiveContext(res.active_context);
      setPendingConfirmation(null);
      setBookingResult(null);
      setHandoffResult(null);
      setAvailableSlots([]);
      setActiveFollowupId(res.active_context.active_followup_id ?? null);
      setLastLiveAssistantReply(null);
      setLastTurnResponse((prev) => ({
        assistant_message: res.message,
        session_state: {
          fsm_state: res.fsm_state,
          workflow_stage: res.workflow_stage,
          consent_status: prev?.session_state.consent_status ?? sessionStatus?.consent_status ?? "granted",
          patient_id: res.active_context.patient_id ?? null,
          last_checkpoint_seq: (prev?.session_state.last_checkpoint_seq ?? 0) + 1,
        },
        collected_fields: res.collected_fields ?? {},
        missing_fields: [],
        available_slots: [],
        pending_confirmation: null,
        permitted_next_action: "continue",
        safety_status: prev?.safety_status ?? {
          classification: "administrative_request",
          is_locked_clinical: isLockedClinical,
          emergency_guidance_shown: Boolean(emergencyAlert),
          emergency_guidance_code: emergencyAlert?.code ?? null,
          guidance_message: emergencyAlert?.message ?? null,
        },
        handoff_status: null,
        booking_verification_status: null,
        recovery_pending: false,
        nlu_status: "lifecycle_context_switch",
        active_context: res.active_context,
      }));
      announceVerifiedAssistantMessage({
        key: `context-switch:${res.active_context.context_id}:${res.fsm_state}:${Date.now()}`,
        kind: "context_switch",
        transcriptText: res.message,
        verified: true,
        sessionGeneration: originSessionGen,
        workflowStage: res.workflow_stage,
      });
      await syncLifecycleState(sid, tok);
    },
    [announceVerifiedAssistantMessage, emergencyAlert, isLockedClinical, sessionStatus?.consent_status, syncLifecycleState],
  );

  const handleBookAnotherSelf = useCallback(async () => {
    if (busy) return;
    const genAtStart = sessionGenerationRef.current;
    setBusy(true);
    setErrorBanner(null);
    setStageError(null);
    try {
      const creds = await ensureSession();
      const res = await careloopApi.switchPatientContext(
        creds.id,
        {
          mode: "self_new_booking",
          relationship: "self",
          preferred_language: speechLocaleRef.current,
        },
        creds.token,
      );
      await applyContextSwitchResult(creds.id, creds.token, res, genAtStart);
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  }, [applyContextSwitchResult, busy, ensureSession, handleError]);

  const handleSwitchNewFamily = useCallback(
    async (params: {
      relationship: FamilyRelationship;
      representativeConsent: boolean;
      minorGuardianConsent: boolean;
    }) => {
      if (busy) return;
      const genAtStart = sessionGenerationRef.current;
      setBusy(true);
      setErrorBanner(null);
      setStageError(null);
      try {
        const creds = await ensureSession();
        const res = await careloopApi.switchPatientContext(
          creds.id,
          {
            mode: "new_family_member",
            relationship: params.relationship,
            representative_consent_given: params.representativeConsent,
            minor_guardian_confirmed: params.minorGuardianConsent,
            preferred_language: speechLocaleRef.current,
          },
          creds.token,
        );
        await applyContextSwitchResult(creds.id, creds.token, res, genAtStart);
      } catch (err) {
        handleError(err);
      } finally {
        setBusy(false);
      }
    },
    [applyContextSwitchResult, busy, ensureSession, handleError],
  );

  const handleVerifyReturning = useCallback(
    async (params: {
      accessCode: string;
      relationship: FamilyRelationship;
      representativeConsent?: boolean;
      minorGuardianConsent?: boolean;
    }) => {
      if (busy) return;
      const genAtStart = sessionGenerationRef.current;
      setBusy(true);
      setErrorBanner(null);
      setStageError(null);
      try {
        const creds = await ensureSession();
        const res = await careloopApi.verifyReturningPatient(
          creds.id,
          {
            access_code: params.accessCode,
            relationship: params.relationship,
            representative_consent_given: params.representativeConsent,
            minor_guardian_confirmed: params.minorGuardianConsent,
          },
          creds.token,
        );
        if (genAtStart !== sessionGenerationRef.current) return;
        setActiveContext(res.active_context);
        setSessionAppointments(res.appointments ?? []);
        setPendingConfirmation(null);
        setBookingResult(null);
        setHandoffResult(null);
        setAvailableSlots([]);
        setActiveFollowupId(null);
        setLastLiveAssistantReply(null);
        setLastTurnResponse((prev) => ({
          assistant_message: res.message,
          session_state: {
            fsm_state: res.fsm_state,
            workflow_stage: res.workflow_stage,
            consent_status: prev?.session_state.consent_status ?? sessionStatus?.consent_status ?? "granted",
            patient_id: res.active_context.patient_id ?? null,
            last_checkpoint_seq: (prev?.session_state.last_checkpoint_seq ?? 0) + 1,
          },
          collected_fields: {
            full_name: res.active_context.display_name ?? undefined,
          },
          missing_fields: [],
          available_slots: [],
          pending_confirmation: null,
          permitted_next_action: "select_department",
          safety_status: prev?.safety_status ?? {
            classification: "administrative_request",
            is_locked_clinical: isLockedClinical,
            emergency_guidance_shown: Boolean(emergencyAlert),
            emergency_guidance_code: emergencyAlert?.code ?? null,
            guidance_message: emergencyAlert?.message ?? null,
          },
          handoff_status: null,
          booking_verification_status: null,
          recovery_pending: false,
          nlu_status: "returning_patient_verified",
          active_context: res.active_context,
          session_appointments: res.appointments ?? [],
        }));
        announceVerifiedAssistantMessage({
          key: `returning-verified:${res.active_context.context_id}:${res.active_context.patient_id ?? "none"}`,
          kind: "returning_patient_verified",
          transcriptText: res.message,
          verified: true,
          sessionGeneration: genAtStart,
          workflowStage: res.workflow_stage,
        });
        await syncLifecycleState(creds.id, creds.token);
      } catch (err) {
        handleError(err);
      } finally {
        setBusy(false);
      }
    },
    [announceVerifiedAssistantMessage, busy, emergencyAlert, ensureSession, handleError, isLockedClinical, sessionStatus?.consent_status, syncLifecycleState],
  );

  const handleStartFollowupRebooking = useCallback(
    async (followupId: string) => {
      if (!sessionId || !sessionToken || busy) return;
      const genAtStart = sessionGenerationRef.current;
      setBusy(true);
      setErrorBanner(null);
      setStageError(null);
      try {
        const res = await careloopApi.startFollowupRebooking(sessionId, followupId, sessionToken);
        if (genAtStart !== sessionGenerationRef.current) return;
        const slotsToShow = res.slots.length > 0 ? res.slots : res.alternative_slots;
        setActiveFollowupId(followupId);
        setBookingResult(null);
        setPendingConfirmation(null);
        setHandoffResult(null);
        setAvailableSlots(slotsToShow);
        setLastTurnResponse((prev) => ({
          assistant_message: res.availability_notice,
          session_state: {
            fsm_state: "SLOT_SELECTION",
            workflow_stage: slotsToShow.length > 0 ? "SLOT_SELECTION" : "HANDOFF",
            consent_status: prev?.session_state.consent_status ?? sessionStatus?.consent_status ?? "granted",
            patient_id: res.followup.patient_id,
            last_checkpoint_seq: (prev?.session_state.last_checkpoint_seq ?? 0) + 1,
          },
          collected_fields: {
            ...(prev?.collected_fields ?? {}),
            specialty: res.followup.specialty,
            full_name: res.followup.patient_name,
          },
          missing_fields: [],
          available_slots: slotsToShow,
          pending_confirmation: null,
          permitted_next_action: slotsToShow.length > 0 ? "select_slot" : "request_handoff",
          safety_status: prev?.safety_status ?? {
            classification: "administrative_request",
            is_locked_clinical: isLockedClinical,
            emergency_guidance_shown: false,
            emergency_guidance_code: null,
            guidance_message: null,
          },
          handoff_status: null,
          booking_verification_status: null,
          recovery_pending: false,
          nlu_status: "followup_rebooking_slots",
        }));
        announceVerifiedAssistantMessage({
          key: `followup-rebook:${followupId}:${slotsToShow.length}`,
          kind: "followup_rebooking",
          transcriptText: res.availability_notice,
          verified: true,
          sessionGeneration: genAtStart,
          workflowStage: slotsToShow.length > 0 ? "SLOT_SELECTION" : "HANDOFF",
        });
        await syncLifecycleState(sessionId, sessionToken);
      } catch (err) {
        handleError(err);
      } finally {
        setBusy(false);
      }
    },
    [announceVerifiedAssistantMessage, busy, handleError, isLockedClinical, sessionId, sessionStatus?.consent_status, sessionToken, syncLifecycleState],
  );

  const handleReportConditionalReady = useCallback(
    async (followupId: string) => {
      if (!sessionId || !sessionToken || busy) return;
      setBusy(true);
      setErrorBanner(null);
      try {
        await careloopApi.reportConditionalFollowupReady(sessionId, followupId, sessionToken);
        await syncLifecycleState(sessionId, sessionToken);
      } catch (err) {
        handleError(err);
      } finally {
        setBusy(false);
      }
    },
    [busy, handleError, sessionId, sessionToken, syncLifecycleState],
  );

  const handleUpdateReminderPreferences = useCallback(
    async (action: "grant" | "decline" | "revoke") => {
      if (!sessionId || !sessionToken || busy) return;
      setBusy(true);
      setErrorBanner(null);
      try {
        await careloopApi.updateNotificationPreferences(
          sessionId,
          { consent_action: action, preferred_channel: "in_app" },
          sessionToken,
        );
        await syncLifecycleState(sessionId, sessionToken);
      } catch (err) {
        handleError(err);
      } finally {
        setBusy(false);
      }
    },
    [busy, handleError, sessionId, sessionToken, syncLifecycleState],
  );

  const handleSnoozeReminders = useCallback(async () => {
    if (!sessionId || !sessionToken || busy) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      await careloopApi.snoozeReminders(sessionId, 24, sessionToken);
      await syncLifecycleState(sessionId, sessionToken);
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  }, [busy, handleError, sessionId, sessionToken, syncLifecycleState]);

  const handleMarkNotificationRead = useCallback(
    async (notificationId: string) => {
      if (!sessionId || !sessionToken) return;
      try {
        await careloopApi.markNotificationRead(sessionId, notificationId, sessionToken);
        await syncLifecycleState(sessionId, sessionToken);
      } catch (err) {
        handleError(err);
      }
    },
    [handleError, sessionId, sessionToken, syncLifecycleState],
  );

  const handleCloseConversationLifecycle = useCallback(async () => {
    if (!sessionId || !sessionToken || busy) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      await careloopApi.endConversation(sessionId, sessionToken);
      handleEndConversation();
      appendMessage({
        role: "system",
        text: getUiCopy(speechLocaleRef.current).lifecycle.endConversationMsg,
      });
    } catch (err) {
      handleError(err);
    } finally {
      setBusy(false);
    }
  }, [appendMessage, busy, handleEndConversation, handleError, sessionId, sessionToken]);

  const hasUnresolvedOperation = hasUnresolvedOpState;
  const effectiveMachineState = resolveEffectiveVoiceMachineState({
    hasUnresolvedOperation,
    isLockedClinical,
    hasPendingConfirmation: Boolean(pendingConfirmation),
    processing: busy || pulseTranscribing,
    speaking,
    recognitionSupported: anySttSupported,
    permissionDenied,
    machineState,
  });

  return (
    <div className="portal-stack">
      {/* Persistent Demo Disclosure */}
      <div className="synthetic-notice" role="note">
        <strong>{ui.hero.demoBadge}</strong> {ui.hero.demoBody}
      </div>

      {/* Priority 1: Emergency Guidance Banner (overrides ordinary errors visually) */}
      {emergencyAlert && (
        <EmergencyGuidanceBanner
          emergency={emergencyAlert}
          isLockedClinical={isLockedClinical}
          handoff={handoffResult}
          locale={speechLocale}
        />
      )}

      {/* Priority 2: HTTP / Validation / Outage Error Alert */}
      {errorBanner && (
        <div className="error-banner" role="alert">
          <div>
            <strong>{ui.chat.requestNoticeTitle}</strong> {errorBanner}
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
                  {ui.actions.checkOpStatusBtn}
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
                {ui.chat.retrySameBtn}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Hero Welcome & Quick Actions */}
      <section className="welcome-hero">
        <div className="hero-text">
          <h1>{ui.hero.heading}</h1>
          <p>{ui.hero.subtitle}</p>
        </div>
        <div className="quick-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || isLockedClinical || hasUnresolvedOperation}
            onClick={() => handleQuickAction(ui.hero.quickBookMsg)}
          >
            {ui.hero.quickBook}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy || isLockedClinical || hasUnresolvedOperation}
            onClick={() => handleQuickAction(ui.hero.quickRegisterMsg)}
          >
            {ui.hero.quickRegister}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy || !sessionId}
            onClick={handleRecoverSession}
          >
            {ui.hero.quickResume}
          </button>
          <button
            type="button"
            className="btn btn-navy-outline"
            disabled={busy || isLockedClinical}
            onClick={() => handleQuickAction(ui.hero.quickHandoffMsg)}
          >
            {ui.hero.quickHandoff}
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
        locale={speechLocale}
      />

      {/* Main Responsive Two-Column Workspace */}
      <div className="workspace-grid">
        <div className="workspace-primary">
          <PatientLifecyclePanel
            sessionId={sessionId}
            stage={lastTurnResponse?.session_state.workflow_stage ?? null}
            consentGranted={consentGranted}
            isLockedClinical={isLockedClinical}
            hasUnresolvedOperation={hasUnresolvedOperation}
            busy={busy}
            locale={speechLocale}
            activeContext={activeContext}
            sessionAppointments={sessionAppointments}
            inbox={notificationInbox}
            syntheticAccessCode={syntheticAccessCode}
            onDismissAccessCode={() => setSyntheticAccessCode(null)}
            onBookAnotherSelf={handleBookAnotherSelf}
            onSwitchNewFamily={handleSwitchNewFamily}
            onVerifyReturning={handleVerifyReturning}
            onStartFollowupRebooking={handleStartFollowupRebooking}
            onReportConditionalReady={handleReportConditionalReady}
            onUpdateReminderPreferences={handleUpdateReminderPreferences}
            onSnoozeReminders={handleSnoozeReminders}
            onMarkNotificationRead={handleMarkNotificationRead}
            onQuickMessage={handleQuickAction}
            onEndConversation={handleCloseConversationLifecycle}
          />

          {/* Human Assistance, Verified Callbacks & After-Hours Support */}
          <CallbackAndSupportCard
            sessionId={sessionId}
            sessionToken={sessionToken}
            locale={speechLocale}
            isLockedClinical={isLockedClinical}
            onRequestHumanAssistance={() => {
              void executeTurn({
                message: "I would like to speak with a human receptionist please.",
                input_channel: "text",
              });
            }}
            onCallbackVerified={(cbEvent) => {
              announceVerifiedAssistantMessage({
                key: cbEvent.key,
                kind: cbEvent.kind === "confirm" ? "confirm_callback" : "cancel_callback",
                transcriptText: cbEvent.message,
                verified: true,
                sessionGeneration: sessionGenerationRef.current,
                clinicName: cbEvent.clinicName,
              });
            }}
          />

          {/* Compact Hospital Information & Reception Services */}
          <HospitalInfoCard
            locale={speechLocale}
            busy={busy}
            isLockedClinical={isLockedClinical}
            latestKnowledgeAnswer={lastTurnResponse?.knowledge_answer ?? null}
            onAskQuestion={(query, clinicId) =>
              executeTurn({
                message: query,
                input_channel: "text",
                clinic_id: clinicId,
              })
            }
          />

          {/* Authorized My Appointments: Verified Rescheduling & Cancellation */}
          <AppointmentManagementCard
            sessionId={sessionId}
            sessionToken={sessionToken}
            patientId={
              lastTurnResponse?.session_state.patient_id ??
              activeContext?.patient_id ??
              sessionStatus?.patient_id ??
              null
            }
            activeContextId={activeContext?.context_id ?? null}
            isLockedClinical={isLockedClinical}
            onModificationVerified={(modReceipt) => {
              announceVerifiedAssistantMessage({
                key: `${modReceipt.action_type}:${modReceipt.operation_id}`,
                kind:
                  modReceipt.action_type === "reschedule_appointment"
                    ? "reschedule_appointment"
                    : "cancel_appointment",
                transcriptText: modReceipt.message,
                verified: Boolean(modReceipt.verified_post_commit),
                sessionGeneration: sessionGenerationRef.current,
                providerName: modReceipt.provider_name,
                slotLabel: modReceipt.after_slot_label_ist,
                clinicName: modReceipt.clinic_name,
                contextId: activeContext?.context_id ?? null,
              });
            }}
          />

          {/* Authorized My Reports (Synthetic Laboratory Status) */}
          <MyReportsCard
            sessionId={sessionId}
            sessionToken={sessionToken}
            patientId={
              lastTurnResponse?.session_state.patient_id ??
              activeContext?.patient_id ??
              sessionStatus?.patient_id ??
              null
            }
            activeContextId={activeContext?.context_id ?? null}
            locale={speechLocale}
            isLockedClinical={isLockedClinical}
          />

          {/* Guided Action Cards (Consent, Registration, Slots, Confirmation, Receipt) */}
          <StageActionPanel
            key={`${sessionId ?? "none"}-${activeContext?.context_id ?? "default"}`}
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
            activeFollowupId={activeFollowupId}
            activeContextId={activeContext?.context_id ?? null}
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
            locale={speechLocale}
          />

          {/* Conversation Transcript & Text Composer */}
          <section className="card chat-card" aria-label={ui.chat.heading}>
            <div className="panel-header-row">
              <h2 className="section-heading">{ui.chat.heading}</h2>
              <span className="muted-caption">
                {busy ? ui.chat.processingText : ui.chat.readyText}
              </span>
            </div>

            <div className="chat-log" aria-live="polite">
              {transcript.length === 0 ? (
                <div className="chat-empty">{ui.chat.emptyPrompt}</div>
              ) : (
                transcript.map((item) => (
                  <div key={item.id} className={`chat-bubble bubble-${item.role}`}>
                    <div className="bubble-meta">
                      <span className="bubble-author">
                        {item.role === "patient"
                          ? ui.chat.patientAuthor
                          : item.role === "assistant"
                          ? ui.chat.assistantAuthor
                          : ui.chat.systemAuthor}
                      </span>
                      <span>{item.timestamp}</span>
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
              busy={busy || pulseTranscribing}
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
              pulseSttAvailable={pulseSttReady}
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
                  placeholder={ui.chat.inputPlaceholder}
                  disabled={busy || hasUnresolvedOperation}
                  aria-label={ui.chat.inputAria}
                />
                <button
                  type="button"
                  className={`btn ${
                    !anySttSupported
                      ? "btn-mic-disabled"
                      : listening
                      ? "btn-listening-active"
                      : "btn-secondary"
                  }`}
                  disabled={
                    !anySttSupported ||
                    busy ||
                    pulseTranscribing ||
                    speaking ||
                    hasUnresolvedOperation ||
                    isLockedClinical ||
                    Boolean(pendingConfirmation)
                  }
                  aria-pressed={listening}
                  aria-label={listening ? ui.chat.stopMicBtn : ui.chat.micBtn}
                  onClick={handleToggleListening}
                >
                  {!anySttSupported
                    ? ui.chat.micUnavailable
                    : listening
                    ? ui.chat.stopMicBtn
                    : ui.chat.micBtn}
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busy || hasUnresolvedOperation || !draftMessage.trim()}
                >
                  {busy ? ui.chat.sendingBtn : ui.chat.sendBtn}
                </button>
              </div>
              <div className="composer-footer">
                <span>
                  {draftMessage.length}
                  {ui.chat.charCountSuffix} ·{" "}
                  {inputChannelForDraft === "voice"
                    ? ui.chat.channelVoice
                    : ui.chat.channelText}
                </span>
                <span>
                  {recognitionSupported ? ui.chat.voiceReviewHint : ui.chat.textOnlyHint}
                </span>
              </div>
            </form>
          </section>

          {/* Phase 10: Authenticated Email Notification Preferences & Unsubscribe Control */}
          {sessionId && sessionToken && consentGranted && sessionStatus?.patient_id && (
            <section id="email-preferences" className="card" style={{ marginTop: "0.75rem" }}>
              <h3 style={{ marginTop: 0, fontSize: "1rem" }}>
                {speechLocale === "hi-IN"
                  ? "ईमेल सूचना प्राथमिकताएं (वैकल्पिक)"
                  : speechLocale === "kn-IN"
                    ? "ಇಮೇಲ್ ಅಧಿಸೂಚನೆ ಆದ್ಯತೆಗಳು (ಐಚ್ಛಿಕ)"
                    : "Email Notification Preferences (Optional)"}
              </h3>
              <p className="muted-copy" style={{ marginTop: "0.25rem", fontSize: "0.85rem" }}>
                {speechLocale === "hi-IN"
                  ? "ईमेल वैकल्पिक है। आपकी गोपनीयता के लिए निदान या लैब मान ईमेल में नहीं भेजे जाते।"
                  : speechLocale === "kn-IN"
                    ? "ಇಮೇಲ್ ಐಚ್ಛಿಕವಾಗಿದೆ. ಗೌಪ್ಯತೆಗಾಗಿ ರೋಗನಿರ್ಣಯ ಅಥವಾ ಲ್ಯಾಬ್ ಮೌಲ್ಯಗಳನ್ನು ಇಮೇಲ್‌ನಲ್ಲಿ ಕಳುಹಿಸುವುದಿಲ್ಲ."
                    : "Email is optional. For your privacy, diagnoses, lab values, and access codes are never emailed."}
              </p>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.5rem" }}>
                <input
                  type="email"
                  value={emailPrefInput}
                  onChange={(e) => setEmailPrefInput(e.target.value)}
                  placeholder="name@example.com"
                  disabled={emailPrefBusy}
                  style={{ flex: "1 1 220px" }}
                />
                <label style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", fontSize: "0.85rem" }}>
                  <input
                    type="checkbox"
                    checked={emailApptOptIn}
                    onChange={(e) => setEmailApptOptIn(e.target.checked)}
                    disabled={emailPrefBusy}
                  />
                  {speechLocale === "hi-IN"
                    ? "अपॉइंटमेंट ईमेल"
                    : speechLocale === "kn-IN"
                      ? "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಇಮೇಲ್"
                      : "Appointment emails"}
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", fontSize: "0.85rem" }}>
                  <input
                    type="checkbox"
                    checked={emailFollowupOptIn}
                    onChange={(e) => setEmailFollowupOptIn(e.target.checked)}
                    disabled={emailPrefBusy}
                  />
                  {speechLocale === "hi-IN"
                    ? "फॉलो-अप रिमाइंडर ईमेल"
                    : speechLocale === "kn-IN"
                      ? "ಫಾಲೋ-ಅಪ್ ಜ್ಞಾಪನೆ ಇಮೇಲ್"
                      : "Follow-up reminder emails"}
                </label>
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.6rem" }}>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={emailPrefBusy}
                  onClick={async () => {
                    if (!sessionId || !sessionToken) return;
                    setEmailPrefBusy(true);
                    setEmailPrefError(null);
                    setEmailPrefNotice(null);
                    try {
                      const res = await careloopApi.updateEmailPreferences(
                        sessionId,
                        {
                          email: emailPrefInput.trim() || null,
                          appointment_email_opt_in: emailApptOptIn,
                          followup_email_opt_in: emailFollowupOptIn,
                          withdraw_all_email_consent: false,
                        },
                        sessionToken,
                      );
                      setEmailPrefNotice(
                        `Saved email preferences${res.email_masked ? ` (${res.email_masked})` : ""}. Appointment emails: ${res.appointment_email_opt_in ? "On" : "Off"} · Follow-up emails: ${res.followup_email_opt_in ? "On" : "Off"}.`,
                      );
                    } catch (err) {
                      setEmailPrefError(
                        err instanceof Error ? err.message : "Could not update email preferences.",
                      );
                    } finally {
                      setEmailPrefBusy(false);
                    }
                  }}
                >
                  {speechLocale === "hi-IN"
                    ? "प्राथमिकताएं सहेजें"
                    : speechLocale === "kn-IN"
                      ? "ಆದ್ಯತೆಗಳನ್ನು ಉಳಿಸಿ"
                      : "Save Email Preferences"}
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={emailPrefBusy}
                  onClick={async () => {
                    if (!sessionId || !sessionToken) return;
                    setEmailPrefBusy(true);
                    setEmailPrefError(null);
                    setEmailPrefNotice(null);
                    try {
                      const res = await careloopApi.updateEmailPreferences(
                        sessionId,
                        { withdraw_all_email_consent: true },
                        sessionToken,
                      );
                      setEmailApptOptIn(false);
                      setEmailFollowupOptIn(false);
                      setEmailPrefNotice(
                        `Email consent withdrawn. Suppressed ${res.suppressed_pending_jobs} pending email job(s).`,
                      );
                    } catch (err) {
                      setEmailPrefError(
                        err instanceof Error ? err.message : "Could not withdraw email consent.",
                      );
                    } finally {
                      setEmailPrefBusy(false);
                    }
                  }}
                >
                  {speechLocale === "hi-IN"
                    ? "ईमेल सदस्यता समाप्त करें"
                    : speechLocale === "kn-IN"
                      ? "ಇಮೇಲ್ ಅನ್‌ಸಬ್‌ಸ್ಕ್ರೈಬ್ ಮಾಡಿ"
                      : "Unsubscribe / Withdraw Email Consent"}
                </button>
              </div>
              {emailPrefNotice && (
                <p className="muted-copy" style={{ marginTop: "0.45rem", color: "#0f766e" }}>
                  {emailPrefNotice}
                </p>
              )}
              {emailPrefError && (
                <p className="muted-copy" style={{ marginTop: "0.45rem", color: "#b91c1c" }}>
                  {emailPrefError}
                </p>
              )}
            </section>
          )}

          {/* Collapsible Advanced Technical Diagnostics (hidden from simple patient view by default) */}
          <details className="card tech-details">
            <summary>{ui.chat.advancedDiagnosticsTitle}</summary>
            {lastTurnResponse || bookingResult ? (
              <dl className="summary-grid compact-tech" style={{ marginTop: "0.75rem" }}>
                <div className="summary-row">
                  <dt>{ui.chat.diagLastHttp}</dt>
                  <dd>
                    <code>
                      {[...transcript].reverse().find((m) => m.httpStatus)?.httpStatus ?? "200"}
                    </code>
                  </dd>
                </div>
                <div className="summary-row">
                  <dt>{ui.chat.diagWorkflowEnum}</dt>
                  <dd>
                    <code>{lastTurnResponse?.session_state.workflow_stage ?? "—"}</code>
                  </dd>
                </div>
                <div className="summary-row">
                  <dt>{ui.chat.diagEngineRoute}</dt>
                  <dd>
                    <code>{lastTurnResponse?.nlu_status ?? "—"}</code>
                  </dd>
                </div>
                {(bookingResult?.operation_id || pendingConfirmation?.operation_id) && (
                  <div className="summary-row">
                    <dt>{ui.chat.diagPendingOp}</dt>
                    <dd>
                      <code>
                        {bookingResult?.operation_id ?? pendingConfirmation?.operation_id}
                      </code>
                    </dd>
                  </div>
                )}
              </dl>
            ) : (
              <p className="muted-copy" style={{ marginTop: "0.5rem" }}>
                {ui.chat.advancedDiagnosticsEmpty}
              </p>
            )}
          </details>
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
          locale={speechLocale}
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
