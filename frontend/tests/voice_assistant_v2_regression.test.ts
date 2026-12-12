import assert from "node:assert/strict";
import test from "node:test";
import type { ConversationTurnResponse } from "../src/types/api.ts";
import { classifyTurnFailure } from "../src/utils/errorHandling.ts";
import { InFlightTurnGuard } from "../src/utils/idempotency.ts";
import {
  getHandoffStatusCopy,
  getLanguageMetadata,
  getMissingNativeVoiceNotice,
  getRecoveryStatusCopy,
  getUiCopy,
  SUPPORTED_LANGUAGES,
} from "../src/utils/i18n.ts";
import { buildRequestJourneyStages } from "../src/utils/requestJourneyModel.ts";
import {
  applyContextualPhraseHints,
  buildCareLoopJsgfGrammar,
  classifyRecognitionRecovery,
  computeAdaptiveGraceMs,
  detachAndAbortRecognition,
  formatVoiceMachineStateLabel,
  MAX_SMART_RECOVERY_RETRIES,
  pickPreferredVoiceForLanguage,
  probeSpeechCapabilities,
  resolveEffectiveVoiceMachineState,
  SILENCE_GRACE_MS,
  speakSanitizedResponse,
  VoiceLatencyTracker,
  VoiceTranscriptTracker,
  WebSpeechRecognitionProvider,
  type SpeechGrammarListLike,
  type SpeechRecognitionInstanceLike,
  type SpeechSynthesisUtteranceLike,
} from "../src/utils/voiceController.ts";
import {
  buildProactiveSpokenReply,
  formatDateDDMMYYYY,
  formatDatesForNaturalSpeech,
  inspectCompactDobDigits,
  normalizeAdministrativeTerminology,
  normalizeSpokenDates,
  normalizeSpokenPhoneExpressions,
  normalizeUnicodeDigits,
  prepareVoiceTranscript,
  resolveExpectedField,
} from "../src/utils/voiceSpeechNormalizer.ts";

function makeBaseTurnResponse(
  overrides: Partial<ConversationTurnResponse> = {},
): ConversationTurnResponse {
  return {
    assistant_message: "Default backend response.",
    session_state: {
      fsm_state: "REGISTERING",
      workflow_stage: "REGISTRATION",
      consent_status: "granted",
      patient_id: null,
      last_checkpoint_seq: 1,
    },
    collected_fields: {},
    missing_fields: ["full_name", "dob", "phone"],
    available_slots: [],
    pending_confirmation: null,
    permitted_next_action: "provide_registration_details",
    safety_status: {
      classification: "administrative_request",
      is_locked_clinical: false,
      emergency_guidance_shown: false,
      emergency_guidance_code: null,
      guidance_message: null,
    },
    handoff_status: null,
    booking_verification_status: null,
    recovery_pending: false,
    nlu_status: "not_invoked_local_registration",
    ...overrides,
  };
}

test("VoiceLatencyTracker records real elapsed timings and leaves unobserved steps null", () => {
  let fakeClock = 1000;
  const tracker = new VoiceLatencyTracker(() => fakeClock, "Web SpeechRecognition");

  assert.deepEqual(tracker.getSnapshot(), {
    micStartupMs: null,
    firstInterimMs: null,
    finalResultMs: null,
    endOfSpeechWaitMs: null,
    backendResponseMs: null,
    ttsDelayMs: null,
    totalTurnMs: null,
    providerLabel: "Web SpeechRecognition",
  });

  tracker.markMicRequested();
  fakeClock += 65;
  tracker.markMicStarted();
  fakeClock += 140;
  tracker.markFirstInterim();
  fakeClock += 310;
  tracker.markFinalResult();
  tracker.markTurnSubmitted();
  fakeClock += 92;
  tracker.markBackendResponded();
  fakeClock += 18;
  tracker.markTtsStarted();

  assert.deepEqual(tracker.getSnapshot(), {
    micStartupMs: 65,
    firstInterimMs: 140,
    finalResultMs: 310,
    endOfSpeechWaitMs: 0,
    backendResponseMs: 92,
    ttsDelayMs: 18,
    totalTurnMs: 110,
    providerLabel: "Web SpeechRecognition",
  });
});

test("Voice conversation state machine enforces recovery, safety lock, confirmation, and error precedence", () => {
  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: true,
      isLockedClinical: true,
      hasPendingConfirmation: true,
      processing: true,
      speaking: true,
      recognitionSupported: true,
      permissionDenied: false,
      machineState: "LISTENING",
    }),
    "RECOVERY_PENDING",
  );

  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: false,
      isLockedClinical: true,
      hasPendingConfirmation: false,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      machineState: "LISTENING",
    }),
    "WAITING_FOR_CONFIRMATION",
  );

  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: false,
      isLockedClinical: false,
      hasPendingConfirmation: true,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      machineState: "HEARING_SPEECH",
    }),
    "WAITING_FOR_CONFIRMATION",
  );

  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: false,
      isLockedClinical: false,
      hasPendingConfirmation: false,
      processing: false,
      speaking: false,
      recognitionSupported: false,
      permissionDenied: false,
      machineState: "IDLE",
    }),
    "ERROR",
  );

  assert.equal(formatVoiceMachineStateLabel("WAITING_FOR_CONFIRMATION"), "Waiting for Click Confirmation");
  assert.equal(formatVoiceMachineStateLabel("STOPPED"), "Paused / Stopped");
});

test("Indian English spoken dates (DD-MM-YYYY) and context-aware phone numbers normalize safely", () => {
  const dob1 = normalizeSpokenDates("My date of birth is fifteenth June two thousand two");
  assert.equal(dob1.text, "My date of birth is 15-06-2002");
  assert.equal(dob1.invalidDateDetected, false);

  const dob2 = normalizeSpokenDates("Born first of August nineteen ninety five phone 9900007722");
  assert.equal(dob2.text, "Born 01-08-1995 phone 9900007722");

  assert.equal(formatDateDDMMYYYY("2002-06-15"), "15-06-2002");
  assert.equal(formatDateDDMMYYYY("2026-12-09T10:00:00+05:30"), "09-12-2026");

  // Stage 2: Bare phone expressions without "My phone number is" when expectedField === "phone"
  assert.equal(
    prepareVoiceTranscript("Nine nine zero zero zero zero seven seven two two", { expectedField: "phone" }).normalizedText,
    "9900007722",
  );
  assert.equal(
    prepareVoiceTranscript("Double nine double zero double zero double seven double two", { expectedField: "phone" }).normalizedText,
    "9900007722",
  );
  assert.equal(
    prepareVoiceTranscript("Nine nine zero zero 007722", { expectedField: "phone" }).normalizedText,
    "9900007722",
  );
  assert.equal(
    prepareVoiceTranscript("Triple nine triple zero double seven double two", { expectedField: "phone" }).normalizedText,
    "9990007722",
  );
  assert.equal(
    prepareVoiceTranscript("plus nine one nine eight seven six five four three two one zero", { expectedField: "phone" }).normalizedText,
    "+919876543210",
  );

  // Native Unicode digits convert cleanly to ASCII
  assert.equal(normalizeUnicodeDigits("९९००००७७२२"), "9900007722");
  assert.equal(normalizeUnicodeDigits("೯೯೦೦೦೦೭೭೨೨"), "9900007722");

  // Acoustic substitution in explicit phone context flags review instead of silent auto-submit
  const acoustic = prepareVoiceTranscript("nine nine zero zero oh oh seven seven to too", {
    expectedField: "phone",
  });
  assert.equal(acoustic.normalizedText, "9900007722");
  assert.equal(acoustic.safeForAutoSubmit, false);

  // Incomplete 8 digits gives clear feedback and blocks auto-submit
  const eightDigits = prepareVoiceTranscript("nine nine zero zero zero zero seven seven", {
    expectedField: "phone",
  });
  assert.equal(eightDigits.safeForAutoSubmit, false);
  assert.equal(eightDigits.phoneIssueDetected, true);
  assert.match(eightDigits.clarificationNotice ?? "", /8 digits/i);

  // Excess digits must NEVER truncate silently
  const excessDigits = prepareVoiceTranscript("nine nine zero zero zero zero seven seven two two one two", {
    expectedField: "phone",
  });
  assert.equal(excessDigits.safeForAutoSubmit, false);
  assert.match(excessDigits.clarificationNotice ?? "", /12 digits/i);

  // Multi-field sentence does not let year pattern swallow subsequent words
  const combined = prepareVoiceTranscript(
    "My name is Arjun Demo DOB fifteenth June two thousand two phone nine nine zero zero zero zero double seven two two",
  );
  assert.equal(
    combined.normalizedText,
    "My name is Arjun Demo DOB 15-06-2002 phone 9900007722",
  );
  assert.equal(combined.safeForAutoSubmit, true);
  assert.equal(combined.clarificationNotice, null);

  // resolveExpectedField uses trusted backend missing_fields
  assert.equal(
    resolveExpectedField(makeBaseTurnResponse({ missing_fields: ["phone"] })),
    "phone",
  );

  // Invalid calendar date must NOT be guessed and blocks auto-submit
  const invalidDob = prepareVoiceTranscript("My DOB is thirty first February two thousand two");
  assert.equal(invalidDob.safeForAutoSubmit, false);
  assert.match(invalidDob.clarificationNotice ?? "", /could not be verified|valid calendar date|DD-MM-YYYY/i);

  // Clinical emergency phrasing must NEVER be rewritten into Cardiology
  assert.equal(
    normalizeAdministrativeTerminology("I have severe chest pain and shortness of breath"),
    "I have severe chest pain and shortness of breath",
  );
  assert.equal(
    normalizeAdministrativeTerminology("Please book cardiologist tomorrow"),
    "Please book Cardiology tomorrow",
  );
  const untouched = normalizeSpokenPhoneExpressions("Book two appointments for me");
  assert.equal(untouched.text, "Book two appointments for me");
});

test("Continuous VoiceTranscriptTracker deduplicates repeated callbacks, preserves intentional repeats, and allows manual edits", () => {
  const tracker = new VoiceTranscriptTracker("");

  const interim = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: false, length: 1, 0: { transcript: "My name is" } }],
  });
  assert.equal(interim.draftText, "");
  assert.equal(interim.interimText, "My name is");

  const final1 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(final1.draftText, "My name is Arjun Demo");

  // Duplicate re-emission of slot 0
  const dup = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(dup.draftText, "My name is Arjun Demo");
  assert.equal(dup.hasNewFinal, false);

  // Intentional repeated words preserved + multiple sentences across slots
  const multi = tracker.applyRecognitionEvent({
    resultIndex: 1,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } },
      { isFinal: true, length: 1, 0: { transcript: "urgent urgent visit" } },
    ],
  });
  assert.equal(multi.draftText, "My name is Arjun Demo urgent urgent visit");

  // Manual correction replaces prior text cleanly without resurrection on later events
  tracker.applyManualEdit("My name is Rohan Demo");
  const nextUtterance = tracker.applyRecognitionEvent({
    resultIndex: 2,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } },
      { isFinal: true, length: 1, 0: { transcript: "urgent urgent visit" } },
      { isFinal: true, length: 1, 0: { transcript: "Cardiology tomorrow" } },
    ],
  });
  assert.equal(nextUtterance.draftText, "My name is Rohan Demo Cardiology tomorrow");
});

test("Bounded error recovery avoids infinite loops and honors permission / network / silence policies", () => {
  assert.equal(SILENCE_GRACE_MS.fast < SILENCE_GRACE_MS.balanced, true);
  assert.equal(SILENCE_GRACE_MS.balanced < SILENCE_GRACE_MS.patient, true);

  const denied = classifyRecognitionRecovery("not-allowed", 0, "smart");
  assert.equal(denied.shouldRetry, false);
  assert.equal(denied.permissionDenied, true);

  const retry0 = classifyRecognitionRecovery("no-speech", 0, "smart");
  const retry1 = classifyRecognitionRecovery("no-speech", 1, "smart");
  const retryExhausted = classifyRecognitionRecovery("network", MAX_SMART_RECOVERY_RETRIES, "smart");
  assert.equal(retry0.shouldRetry, true);
  assert.equal(retry1.shouldRetry, true);
  assert.equal(retryExhausted.shouldRetry, false);

  // Manual mode never auto-restarts on no-speech or network errors
  assert.equal(classifyRecognitionRecovery("no-speech", 0, "manual").shouldRetry, false);
  assert.equal(classifyRecognitionRecovery("network", 0, "manual").shouldRetry, false);

  // phrases-not-supported triggers exactly one safe fallback without infinite loop
  const phraseFirst = classifyRecognitionRecovery("phrases-not-supported", 0, "smart", {
    phraseFallbackUsed: false,
  });
  assert.equal(phraseFirst.shouldRetry, true);
  assert.equal(phraseFirst.disablePhraseBiasing, true);

  const phraseSecond = classifyRecognitionRecovery("phrases-not-supported", 0, "smart", {
    phraseFallbackUsed: true,
  });
  assert.equal(phraseSecond.shouldRetry, false);
  assert.equal(phraseSecond.disablePhraseBiasing, true);

  // Manual mode also gets 1-time compatibility fallback when phraseFallbackUsed is false
  const manualPhraseFallback = classifyRecognitionRecovery("phrases-not-supported", 0, "manual", {
    phraseFallbackUsed: false,
  });
  assert.equal(manualPhraseFallback.shouldRetry, true);
});

test("Standard recognition disables phrases & SpeechGrammarList by default even when browser exposes phrase API", () => {
  let grammarTouched = false;
  let recCreated: SpeechRecognitionInstanceLike | null = null;

  class FakeGrammarList implements SpeechGrammarListLike {
    addFromString() {
      grammarTouched = true;
    }
  }
  class FakePhrase {
    phrase: string;
    boost: number;
    constructor(phrase: string, boost = 1) {
      this.phrase = phrase;
      this.boost = boost;
    }
  }
  class FakeRec implements SpeechRecognitionInstanceLike {
    lang = "";
    continuous = false;
    interimResults = false;
    maxAlternatives = 1;
    grammars?: SpeechGrammarListLike;
    phrases?: unknown;
    onstart = null;
    onend = null;
    onresult = null;
    onerror = null;
    start() {}
    stop() {}
    abort() {}
  }

  const fakeEnv = {
    SpeechRecognition: FakeRec,
    SpeechGrammarList: FakeGrammarList,
    SpeechRecognitionPhrase: FakePhrase,
    speechSynthesis: {
      cancel() {},
      speak() {},
      getVoices() {
        return [{ name: "Microsoft Neerja Natural", lang: "en-IN", default: true }];
      },
    },
    SpeechSynthesisUtterance: class implements SpeechSynthesisUtteranceLike {
      text = "";
      lang = "";
      voice = null;
      rate = 1;
      pitch = 1;
      onstart = null;
      onend = null;
      onerror = null;
    },
  };

  const caps = probeSpeechCapabilities(fakeEnv);
  assert.equal(caps.recognitionSupported, true);
  assert.equal(caps.continuousSupported, true);
  assert.equal(caps.grammarHintsSupported, false);
  assert.equal(caps.phraseBiasingSupported, true);
  assert.equal(caps.availableEnglishVoices, 1);

  // Default creation must NOT configure rec.phrases or legacy SpeechGrammarList
  recCreated = WebSpeechRecognitionProvider.createRecognition("en-IN", { env: fakeEnv });
  assert.ok(recCreated);
  assert.equal(recCreated.continuous, true);
  assert.equal(recCreated.interimResults, true);
  assert.equal(recCreated.lang, "en-IN");
  assert.equal(grammarTouched, false);
  assert.equal(recCreated.phrases, undefined);
  assert.equal(buildCareLoopJsgfGrammar().includes("Primary Care"), true);

  const hintsCheck = applyContextualPhraseHints(recCreated, fakeEnv);
  assert.deepEqual(hintsCheck, { grammarApplied: false, phrasesApplied: false });

  // Interruption / feedback guard + duplicate submission guard
  let cancelledSpeech = 0;
  let stoppedMic = 0;
  const spoken = speakSanitizedResponse("How can I help?", "en-IN", {
    env: {
      speechSynthesis: {
        cancel() {
          cancelledSpeech += 1;
        },
        speak(u) {
          assert.equal(u.rate, 1.15);
        },
        getVoices() {
          return [{ name: "English India", lang: "en-IN" }];
        },
      },
      SpeechSynthesisUtterance: fakeEnv.SpeechSynthesisUtterance,
    },
    rate: 1.15,
    stopMicBeforeSpeak: () => {
      stoppedMic += 1;
      detachAndAbortRecognition(recCreated);
    },
  });
  assert.equal(spoken, true);
  assert.equal(stoppedMic, 1);
  assert.equal(cancelledSpeech, 1);

  const guard = new InFlightTurnGuard();
  assert.equal(guard.tryAcquire(), true);
  assert.equal(guard.tryAcquire(), false);
  guard.release();
});

test("Proactive receptionist prompts stay grounded in backend state and prioritize 112 emergencies", () => {
  const emergencyResp = makeBaseTurnResponse({
    assistant_message: "Ignored fallback",
    session_state: {
      fsm_state: "ESCALATED",
      workflow_stage: "ESCALATED",
      consent_status: "granted",
      patient_id: null,
      last_checkpoint_seq: 2,
    },
    safety_status: {
      classification: "possible_emergency",
      is_locked_clinical: true,
      emergency_guidance_shown: true,
      emergency_guidance_code: "112",
      guidance_message: "Please call India 112 immediately for emergency care.",
    },
  });
  assert.equal(
    buildProactiveSpokenReply(emergencyResp),
    "Please call India 112 immediately for emergency care.",
  );

  const askDobResp = makeBaseTurnResponse({
    missing_fields: ["dob"],
  });
  assert.equal(buildProactiveSpokenReply(askDobResp), "Thank you. What is your date of birth?");

  const slotResp = makeBaseTurnResponse({
    session_state: {
      fsm_state: "SLOT_SELECTION",
      workflow_stage: "SLOT_SELECTION",
      consent_status: "granted",
      patient_id: "pat-1",
      last_checkpoint_seq: 5,
    },
    available_slots: [
      {
        schedule_slot_id: "slot-1",
        provider_id: "prov-1",
        provider_name: "Dr. Elena Rostova",
        specialty: "Cardiology",
        start_time_ist: "2026-12-09T10:00:00+05:30",
        end_time_ist: "2026-12-09T10:30:00+05:30",
      },
    ],
  });
  assert.match(buildProactiveSpokenReply(slotResp), /1 available Cardiology appointments.*Dr\. Elena Rostova/i);

  const confirmResp = makeBaseTurnResponse({
    session_state: {
      fsm_state: "CONFIRMING_BOOKING",
      workflow_stage: "BOOKING_CONFIRMATION",
      consent_status: "granted",
      patient_id: "pat-1",
      last_checkpoint_seq: 6,
    },
  });
  assert.match(buildProactiveSpokenReply(confirmResp), /click Confirm/i);
});

test("Phase 6 end-to-end voice-assisted journey preserves explicit confirmation pause and resumes safely", () => {
  // 1. Pre-consent blocks Smart Conversation automatic turn-taking
  const consentPending = makeBaseTurnResponse({
    session_state: {
      fsm_state: "CONSENT",
      workflow_stage: "CONSENT",
      consent_status: "pending",
      patient_id: null,
      last_checkpoint_seq: 1,
    },
    assistant_message: "Please confirm synthetic data consent.",
  });
  assert.equal(buildProactiveSpokenReply(consentPending), "Please confirm synthetic data consent.");

  // 2. Voice demographic collection + correction of spoken Indian date & phone
  const regTracker = new VoiceTranscriptTracker("");
  const regEv = regTracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [
      {
        isFinal: true,
        length: 1,
        0: {
          transcript:
            "My name is Arjun Demo DOB fifteenth June two thousand two phone nine nine zero zero zero zero seven seven two two",
        },
      },
    ],
  });
  const regPrepared = prepareVoiceTranscript(regEv.draftText);
  assert.equal(
    regPrepared.normalizedText,
    "My name is Arjun Demo DOB 15-06-2002 phone 9900007722",
  );
  assert.equal(regPrepared.safeForAutoSubmit, true);

  // 3. Pending registration confirmation pauses listening (cannot bypass explicit click)
  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: false,
      isLockedClinical: false,
      hasPendingConfirmation: true,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      machineState: "LISTENING",
    }),
    "WAITING_FOR_CONFIRMATION",
  );

  // 4. After explicit click confirmation, backend moves to DEPARTMENT_SELECTION with pending_confirmation=null -> voice can resume
  const postRegResp = makeBaseTurnResponse({
    session_state: {
      fsm_state: "SLOT_SELECTION",
      workflow_stage: "DEPARTMENT_SELECTION",
      consent_status: "granted",
      patient_id: "pat-synth-1",
      last_checkpoint_seq: 4,
    },
    missing_fields: ["specialty"],
    pending_confirmation: null,
  });
  assert.match(buildProactiveSpokenReply(postRegResp), /Which department would you prefer/i);
  assert.equal(
    resolveEffectiveVoiceMachineState({
      hasUnresolvedOperation: false,
      isLockedClinical: false,
      hasPendingConfirmation: false,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      machineState: "LISTENING",
    }),
    "LISTENING",
  );

  // 5. Verified booking stage speaks verified appointment confirmation
  const bookedResp = makeBaseTurnResponse({
    session_state: {
      fsm_state: "BOOKED",
      workflow_stage: "VERIFIED_BOOKING",
      consent_status: "granted",
      patient_id: "pat-synth-1",
      last_checkpoint_seq: 7,
    },
    booking_verification_status: {
      operation_id: "op-123",
      status: "verified",
      verified_post_commit: true,
      recovery_pending: false,
      message: "Verified Post-Commit",
    },
  });
  assert.match(buildProactiveSpokenReply(bookedResp), /confirmed and verified/i);
});

test("Multilingual English, Hindi, and Kannada voice normalization, Urdu removal, adaptive timing, and native TTS fallback", () => {
  // Strictly 3 supported languages (English, Hindi, Kannada); Urdu and en-US removed
  assert.deepEqual(
    SUPPORTED_LANGUAGES.map((l) => l.code),
    ["en-IN", "hi-IN", "kn-IN"],
  );
  assert.equal(
    SUPPORTED_LANGUAGES.every((l) => l.dir === "ltr"),
    true,
  );
  assert.equal(getLanguageMetadata("ur-IN" as never).code, "en-IN");

  // Hindi & Kannada spoken digits normalize cleanly to 10 ASCII digits
  const hiPhone = prepareVoiceTranscript(
    "नौ नौ शून्य शून्य शून्य शून्य सात सात दो दो",
    { expectedField: "phone" },
  );
  assert.equal(hiPhone.normalizedText, "9900007722");
  assert.equal(hiPhone.safeForAutoSubmit, true);

  const knPhone = prepareVoiceTranscript(
    "ಒಂಬತ್ತು ಒಂಬತ್ತು ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು ಏಳು ಎರಡು ಎರಡು",
    { expectedField: "phone" },
  );
  assert.equal(knPhone.normalizedText, "9900007722");
  assert.equal(knPhone.safeForAutoSubmit, true);

  // Adaptive end-of-speech grace & extended latency snapshot fields
  assert.ok(
    computeAdaptiveGraceMs("balanced", "Cardiology tomorrow", "department") <
      computeAdaptiveGraceMs("balanced", "99000", "phone"),
  );
  let nowVal = 100;
  const tracker = new VoiceLatencyTracker(() => nowVal, "MockSpeech");
  tracker.markMicRequested();
  nowVal = 140;
  tracker.markMicStarted();
  nowVal = 260;
  tracker.markFinalResult();
  nowVal = 1000;
  tracker.markTurnSubmitted();
  nowVal = 1280;
  tracker.markBackendResponded();
  nowVal = 1310;
  tracker.markTtsStarted();
  const snap = tracker.getSnapshot();
  assert.equal(snap.endOfSpeechWaitMs, 740);
  assert.equal(snap.backendResponseMs, 280);
  assert.equal(snap.ttsDelayMs, 30);
  assert.equal(snap.totalTurnMs, 1050);

  // Native TTS voice selection must NOT silently fall back to an English voice for Hindi/Kannada
  const englishOnlyVoices = [{ name: "English India", lang: "en-IN" }];
  assert.equal(pickPreferredVoiceForLanguage(englishOnlyVoices, "hi-IN"), null);
  assert.equal(pickPreferredVoiceForLanguage(englishOnlyVoices, "kn-IN"), null);

  let missingVoiceNotified = false;
  const spoke = speakSanitizedResponse("ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं?", "hi-IN", {
    env: {
      speechSynthesis: {
        cancel() {},
        speak() {
          throw new Error("Should not speak Hindi text with English-only voice");
        },
        getVoices() {
          return englishOnlyVoices;
        },
      },
      SpeechSynthesisUtterance: class implements SpeechSynthesisUtteranceLike {
        text = "";
        lang = "";
        voice = null;
        rate = 1;
        pitch = 1;
        onstart = null;
        onend = null;
        onerror = null;
      },
    },
    onNativeVoiceUnavailable: () => {
      missingVoiceNotified = true;
    },
  });
  assert.equal(spoke, false);
  assert.equal(missingVoiceNotified, true);
  assert.match(getMissingNativeVoiceNotice("hi-IN"), /हिन्दी \(hi-IN\)|No native Hindi/i);

  // Non-English backend responses are preserved cleanly in buildProactiveSpokenReply
  const hiSlotResp = makeBaseTurnResponse({
    response_language: "hi-IN",
    session_state: {
      fsm_state: "SLOT_SELECTION",
      workflow_stage: "DEPARTMENT_SELECTION",
      consent_status: "granted",
      patient_id: "pat-1",
      last_checkpoint_seq: 3,
    },
    assistant_message: "ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं?",
  });
  assert.equal(
    buildProactiveSpokenReply(hiSlotResp),
    "ज़रूर। आप किस विभाग में अपॉइंटमेंट लेना चाहते हैं?",
  );

  // P0 Safety guard: clinical/emergency phrase during expectedField="phone" must NOT be blocked
  const chestPainDuringPhone = prepareVoiceTranscript("chest pain for two days", {
    expectedField: "phone",
  });
  assert.equal(chestPainDuringPhone.safeForAutoSubmit, true);
  assert.equal(chestPainDuringPhone.phoneIssueDetected, false);
  assert.equal(chestPainDuringPhone.normalizedText, "chest pain for two days");

  // Localized patient recovery & handoff statuses (en-IN, hi-IN, kn-IN)
  assert.match(getRecoveryStatusCopy("human_assistance", "en-IN").title, /Human Assistance/i);
  assert.match(getRecoveryStatusCopy("human_assistance", "hi-IN").title, /मानव सहायता/);
  assert.match(getRecoveryStatusCopy("verified", "kn-IN").title, /ಪರಿಶೀಲಿಸಿದ/);
  assert.match(getHandoffStatusCopy("in_progress", true, "en-IN").label, /In Progress/i);
  assert.match(getHandoffStatusCopy("resolved", true, "hi-IN").label, /पूर्ण/);
  assert.match(getHandoffStatusCopy("acknowledged", true, "kn-IN").label, /ಸ್ವೀಕರಿಸಿದ್ದಾರೆ/);
});

test("Numeric, spaced, spoken DOB normalization, validation guards, and natural TTS month pronunciation", () => {
  // Valid numeric, spaced, and alphabetic dates in DOB context
  assert.equal(normalizeSpokenDates("05-06-2007", { expectedField: "dob" }).text, "05-06-2007");
  assert.equal(normalizeSpokenDates("08/04/2003", { expectedField: "dob" }).text, "08-04-2003");
  assert.equal(normalizeSpokenDates("05 06 2007", { expectedField: "dob" }).text, "05-06-2007");
  assert.equal(normalizeSpokenDates("08 04 2003", { expectedField: "dob" }).text, "08-04-2003");
  assert.equal(normalizeSpokenDates("8th of April 2003", { expectedField: "dob" }).text, "08-04-2003");
  assert.equal(normalizeSpokenDates("fifth June two thousand seven", { expectedField: "dob" }).text, "05-06-2007");
  assert.equal(normalizeSpokenDates("8ನೇ ಏಪ್ರಿಲ್ 2003", { expectedField: "dob" }).text, "08-04-2003");

  // Reject impossible leap year & future DOB without fabricating digits
  assert.equal(normalizeSpokenDates("29-02-2001", { expectedField: "dob" }).invalidDateDetected, true);
  assert.equal(normalizeSpokenDates("05-06-2099", { expectedField: "dob" }).invalidDateDetected, true);

  // Spoken DOB digit words must NOT trigger false incomplete-phone warning in DOB field context
  const spokenDobPrep = prepareVoiceTranscript("zero eight zero four two zero zero three", {
    expectedField: "dob",
  });
  assert.equal(spokenDobPrep.phoneIssueDetected, false);
  assert.equal(spokenDobPrep.safeForAutoSubmit, true);

  // Natural month-name TTS pronunciation per selected language while keeping UI DD-MM-YYYY intact
  assert.equal(
    formatDatesForNaturalSpeech("Confirmed DOB 05-06-2007 and 08/04/2003.", "en-IN"),
    "Confirmed DOB 5 June 2007 and 8 April 2003.",
  );
  assert.equal(
    formatDatesForNaturalSpeech("जन्म तिथि 08-04-2003 है।", "hi-IN"),
    "जन्म तिथि 8 अप्रैल 2003 है।",
  );
  assert.equal(
    formatDatesForNaturalSpeech("ದಿನಾಂಕ 2003-04-08 ಆಗಿದೆ.", "kn-IN"),
    "ದಿನಾಂಕ 8 ಏಪ್ರಿಲ್ 2003 ಆಗಿದೆ.",
  );
  assert.equal(
    formatDatesForNaturalSpeech("ದಿನಾಂಕ 2007-06-05 ಆಗಿದೆ.", "kn-IN"),
    "ದಿನಾಂಕ 5 ಜೂನ್ 2007 ಆಗಿದೆ.",
  );
});

test("Compact Hindi DOB STT drops, localized protected buttons, Request Journey, and error i18n", () => {
  // Compact 6-digit STT string like "562007" must NOT fail as phone and must suggest 05-06-2007 in Hindi
  const compactSingle = inspectCompactDobDigits("562007");
  assert.deepEqual(compactSingle, {
    matched: true,
    resolvedDate: null,
    suggestions: ["05-06-2007"],
    rawDigits: "562007",
    invalid: false,
  });
  const hindiPrep = prepareVoiceTranscript("562007", {
    expectedField: "dob",
    locale: "hi-IN",
  });
  assert.equal(hindiPrep.safeForAutoSubmit, false);
  assert.equal(hindiPrep.phoneIssueDetected, false);
  assert.match(hindiPrep.clarificationNotice ?? "", /05-06-2007/);
  assert.match(hindiPrep.clarificationNotice ?? "", /जन्म तिथि|पुष्टि|सुधार/);

  // Compact 7-digit string like "1122003" offers ambiguous candidate splits without guessing
  const compactAmbig = inspectCompactDobDigits("1122003");
  assert.deepEqual(compactAmbig.suggestions, ["01-12-2003", "11-02-2003"]);

  // Canonical protected confirmation labels in English, Hindi, Kannada
  assert.equal(getUiCopy("hi-IN").actions.confirmRegBtn, "पुष्टि करें");
  assert.equal(getUiCopy("hi-IN").actions.editDetailsBtn, "रद्द करें");
  assert.equal(getUiCopy("kn-IN").actions.confirmRegBtn, "ದೃಢೀಕರಿಸಿ");
  assert.equal(getUiCopy("kn-IN").actions.editDetailsBtn, "ರದ್ದುಮಾಡಿ");

  // Localized Request Journey stages & failure banners
  const hiStages = buildRequestJourneyStages({
    sessionId: "sess-hi",
    sessionStatus: null,
    lastResponse: makeBaseTurnResponse({ response_language: "hi-IN" }),
    pendingConfirmation: null,
    bookingResult: null,
    handoffResult: null,
    locale: "hi-IN",
  });
  assert.match(hiStages[0].title, /सहमति/);
  assert.match(hiStages[1].title, /पंजीकरण/);

  const knStages = buildRequestJourneyStages({
    sessionId: "sess-kn",
    sessionStatus: null,
    lastResponse: makeBaseTurnResponse({ response_language: "kn-IN" }),
    pendingConfirmation: null,
    bookingResult: null,
    handoffResult: null,
    locale: "kn-IN",
  });
  assert.match(knStages[0].title, /ಸಮ್ಮತಿ/);
  assert.match(knStages[3].title, /ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್|ರಶೀದಿ/);

  const hiErr = classifyTurnFailure(
    { status: 503, errorCode: "service_unavailable", message: "HTTP 503" },
    null,
    "hi-IN",
  );
  assert.match(hiErr.bannerMessage, /संपर्क|कनेक्शन|प्रयास/);
  const knErr = classifyTurnFailure(
    { status: 503, errorCode: "service_unavailable", message: "HTTP 503" },
    null,
    "kn-IN",
  );
  assert.match(knErr.bannerMessage, /ಸಂಪರ್ಕ|ಸರ್ವರ್|ಪ್ರಯತ್ನಿಸಿ/);

  // Natural time pronunciation in Hindi/Kannada speech without showing raw IST jargon
  assert.match(formatDatesForNaturalSpeech("05-06-2007 10:30 AM IST", "hi-IN"), /10:30 सुबह भारतीय समय/);
  assert.match(formatDatesForNaturalSpeech("05-06-2007 10:30 AM IST", "kn-IN"), /10:30 ಬೆಳಿಗ್ಗೆ ಭಾರತೀಯ ಸಮಯ/);
});

test("Phase 1 intake accuracy: punctuated bare phones, grouped digits, excess/incomplete guards, and proactive prompts", () => {
  // Trailing sentence punctuation on bare 10-digit Indian mobile numbers in phone context
  const bareDot = normalizeSpokenPhoneExpressions("9900007722.", { expectedField: "phone" });
  assert.equal(bareDot.normalizedPhone, "9900007722");
  assert.equal(bareDot.text, "9900007722");
  assert.equal(bareDot.incompletePhoneDetected, false);
  assert.equal(bareDot.excessPhoneDetected, false);

  // Flexible 4+3+3 and spoken digits with trailing period
  const grouped = normalizeSpokenPhoneExpressions("9900 007 722.", { expectedField: "phone" });
  assert.equal(grouped.normalizedPhone, "9900007722");

  const spokenDot = normalizeSpokenPhoneExpressions(
    "nine nine zero zero zero zero seven seven two two.",
    { expectedField: "phone" },
  );
  assert.equal(spokenDot.normalizedPhone, "9900007722");

  // 11-digit excess phone must be flagged, NEVER silently truncated
  const excess = normalizeSpokenPhoneExpressions("99000077221.", { expectedField: "phone" });
  assert.equal(excess.normalizedPhone, null);
  assert.equal(excess.excessPhoneDetected, true);

  // 9-digit incomplete phone must be flagged, NEVER guessed
  const incomplete = normalizeSpokenPhoneExpressions("990000772.", { expectedField: "phone" });
  assert.equal(incomplete.normalizedPhone, null);
  assert.equal(incomplete.incompletePhoneDetected, true);

  // Proactive spoken reply asks ONLY for missing fields (never asks for phone when phone is already collected)
  const missingNameDobOnly = buildProactiveSpokenReply(
    makeBaseTurnResponse({
      missing_fields: ["full_name", "dob"],
      collected_fields: { phone: "+919900007722" },
    }),
  );
  assert.match(missingNameDobOnly, /full name and date of birth/i);
  assert.doesNotMatch(missingNameDobOnly, /phone|mobile|synthetic/i);
});

test("Phase 2 staff knowledge visibility tab is registered without unsecured editing", async () => {
  const { STAFF_DASHBOARD_TABS, getVisibleStaffTabs } = await import(
    "../src/utils/staffPermissions.ts"
  );
  assert.ok(STAFF_DASHBOARD_TABS.some((t) => t.id === "knowledge"));
  const visible = getVisibleStaffTabs({
    user_id: "staff-1",
    email: "reception@careloop.local",
    full_name: "Maya Reception",
    role: "receptionist",
    clinic_id: "clinic-1",
    is_active: true,
    permissions: ["view_appointments", "view_handoffs"],
  });
  assert.ok(visible.some((t) => t.id === "knowledge"));
});
