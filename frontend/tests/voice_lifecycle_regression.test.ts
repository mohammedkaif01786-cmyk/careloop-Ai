import assert from "node:assert/strict";
import test from "node:test";
import {
  detachAndAbortRecognition,
  extractTranscriptParts,
  formatVoiceStatusLabel,
  getSpeechRecognitionCtor,
  isSpeechSynthesisSupported,
  mapRecognitionError,
  pickPreferredEnglishVoice,
  resolveEffectiveVoiceStatus,
  sanitizeTextForSpeech,
  speakSanitizedResponse,
  VoiceTranscriptTracker,
  type SpeechRecognitionEventLike,
  type SpeechRecognitionInstanceLike,
  type SpeechSynthesisUtteranceLike,
} from "../src/utils/voiceController.ts";

test("unsupported browser detection falls back gracefully to mic_unavailable", () => {
  assert.equal(getSpeechRecognitionCtor({}), null);
  assert.equal(isSpeechSynthesisSupported({}), false);

  const status = resolveEffectiveVoiceStatus({
    hasUnresolvedOperation: false,
    processing: false,
    speaking: false,
    recognitionSupported: false,
    permissionDenied: false,
    listening: false,
  });
  assert.equal(status, "mic_unavailable");
  assert.equal(formatVoiceStatusLabel(status), "Microphone unavailable");
});

test("webkitSpeechRecognition detection works and maps permission-denied and no-speech errors", () => {
  class FakeRec {
    lang = "en-IN";
    continuous = false;
    interimResults = true;
    onstart = null;
    onend = null;
    onresult = null;
    onerror = null;
    start() {}
    stop() {}
    abort() {}
  }

  const ctor = getSpeechRecognitionCtor({ webkitSpeechRecognition: FakeRec });
  assert.equal(ctor, FakeRec);

  const denied = mapRecognitionError("not-allowed");
  assert.equal(denied.permissionDenied, true);
  assert.match(denied.message, /denied/i);

  const noSpeech = mapRecognitionError("no-speech");
  assert.equal(noSpeech.permissionDenied, false);
  assert.match(noSpeech.message, /no speech/i);

  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: false,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: true,
      listening: false,
    }),
    "permission_denied",
  );
});

test("extractTranscriptParts handles interim, final, and empty transcripts cleanly", () => {
  const empty = extractTranscriptParts({ resultIndex: 0, results: [] });
  assert.deepEqual(empty, { finalText: "", interimText: "" });

  const mixed = extractTranscriptParts({
    resultIndex: 0,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "I want to book" } },
      { isFinal: false, length: 1, 0: { transcript: "Cardiology tomorrow" } },
    ],
  });
  assert.deepEqual(mixed, {
    finalText: "I want to book",
    interimText: "Cardiology tomorrow",
  });
});

test("TTS playback sanitizes UUIDs and PII, selects English voice, cancels previous speech, and stops mic", () => {
  const events: string[] = [];
  let spokenUtterance: SpeechSynthesisUtteranceLike | null = null;

  class FakeUtterance implements SpeechSynthesisUtteranceLike {
    text: string;
    lang = "";
    voice = null;
    rate = 1;
    pitch = 1;
    onstart = null;
    onend = null;
    onerror = null;
    constructor(text = "") {
      this.text = text;
    }
  }

  const fakeEnv = {
    speechSynthesis: {
      cancel() {
        events.push("cancel");
      },
      speak(u: SpeechSynthesisUtteranceLike) {
        events.push("speak");
        spokenUtterance = u;
        u.onstart?.();
        u.onend?.();
      },
      getVoices() {
        return [
          { name: "Hindi Standard", lang: "hi-IN" },
          { name: "Google US English", lang: "en-US" },
          { name: "Microsoft Neerja Natural (India)", lang: "en-IN", localService: true },
        ];
      },
    },
    SpeechSynthesisUtterance: FakeUtterance,
  };

  assert.equal(isSpeechSynthesisSupported(fakeEnv), true);

  const ok = speakSanitizedResponse(
    "Appointment verified (Reference 6e9405ba-1ad8-45d3-983b-c04a8c1461c1) for SYN-CE0EAC5A phone +919900007722.",
    "en-IN",
    {
      env: fakeEnv,
      stopMicBeforeSpeak: () => events.push("stop_mic"),
      callbacks: {
        onStart: () => events.push("on_start"),
        onEnd: () => events.push("on_end"),
      },
    },
  );

  assert.equal(ok, true);
  assert.deepEqual(events, ["stop_mic", "cancel", "speak", "on_start", "on_end"]);
  assert.ok(spokenUtterance);
  const spoken = (spokenUtterance as FakeUtterance).text;
  assert.ok(!spoken.includes("6e9405ba-1ad8-45d3-983b-c04a8c1461c1"));
  assert.ok(!spoken.includes("SYN-CE0EAC5A"));
  assert.ok(!spoken.includes("+919900007722"));
  assert.equal((spokenUtterance as FakeUtterance).voice?.lang, "en-IN");

  // Emergency 112 message must remain clearly intact
  const emergencySpoken = sanitizeTextForSpeech(
    "Possible medical emergency detected. Call 112 immediately or go to the nearest emergency department.",
  );
  assert.match(emergencySpoken, /112/);
  assert.match(emergencySpoken, /emergency/i);

  // Voice fallback chooses en-US if en-IN unavailable
  const fallbackVoice = pickPreferredEnglishVoice(
    [
      { name: "French", lang: "fr-FR" },
      { name: "US English", lang: "en-US" },
    ],
    "en-IN",
  );
  assert.equal(fallbackVoice?.lang, "en-US");
});

test("all 7 voice UI status states follow safe precedence", () => {
  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: true,
      processing: true,
      speaking: true,
      recognitionSupported: true,
      permissionDenied: false,
      listening: true,
    }),
    "recovery_pending",
  );
  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: false,
      processing: true,
      speaking: true,
      recognitionSupported: true,
      permissionDenied: false,
      listening: true,
    }),
    "processing",
  );
  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: false,
      processing: false,
      speaking: true,
      recognitionSupported: true,
      permissionDenied: false,
      listening: true,
    }),
    "speaking",
  );
  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: false,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      listening: true,
    }),
    "listening",
  );
  assert.equal(
    resolveEffectiveVoiceStatus({
      hasUnresolvedOperation: false,
      processing: false,
      speaking: false,
      recognitionSupported: true,
      permissionDenied: false,
      listening: false,
    }),
    "ready",
  );
});

test("VoiceTranscriptTracker handles single sentence with multiple interims -> final without duplication", () => {
  const tracker = new VoiceTranscriptTracker("");

  const interim1 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: false, length: 1, 0: { transcript: "My name is" } }],
  });
  assert.equal(interim1.interimText, "My name is");
  assert.equal(interim1.draftText, "");
  assert.equal(interim1.hasNewFinal, false);

  const interim2 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: false, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(interim2.interimText, "My name is Arjun Demo");
  assert.equal(interim2.draftText, "");
  assert.equal(interim2.hasNewFinal, false);

  const final1 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(final1.interimText, "");
  assert.equal(final1.draftText, "My name is Arjun Demo");
  assert.equal(final1.hasNewFinal, true);

  // Repeated callback from Web Speech API with the exact same finalized index must NOT duplicate
  const repeatedFinal = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(repeatedFinal.interimText, "");
  assert.equal(repeatedFinal.draftText, "My name is Arjun Demo");
  assert.equal(repeatedFinal.hasNewFinal, false);
});

test("VoiceTranscriptTracker handles multiple sentences and cumulative callbacks without duplicating earlier sentences", () => {
  const tracker = new VoiceTranscriptTracker("");

  const s1 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(s1.draftText, "My name is Arjun Demo");
  assert.equal(s1.hasNewFinal, true);

  // Second callback includes both finalized index 0 and finalized index 1
  const s2 = tracker.applyRecognitionEvent({
    resultIndex: 1,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } },
      { isFinal: true, length: 1, 0: { transcript: "My phone is 9876543210" } },
    ],
  });
  assert.equal(s2.draftText, "My name is Arjun Demo My phone is 9876543210");
  assert.equal(s2.hasNewFinal, true);

  // Re-emitted callback starting at resultIndex 0 leaves both intact with no duplicates
  const s3 = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } },
      { isFinal: true, length: 1, 0: { transcript: "My phone is 9876543210" } },
    ],
  });
  assert.equal(s3.draftText, "My name is Arjun Demo My phone is 9876543210");
  assert.equal(s3.hasNewFinal, false);
});

test("VoiceTranscriptTracker preserves intentional repeated words", () => {
  const tracker = new VoiceTranscriptTracker("");
  const res = tracker.applyRecognitionEvent({
    resultIndex: 0,
    results: [
      {
        isFinal: true,
        length: 1,
        0: { transcript: "Please book urgent urgent Cardiology appointment zero zero nine" },
      },
    ],
  });
  assert.equal(res.draftText, "Please book urgent urgent Cardiology appointment zero zero nine");
  assert.equal(res.hasNewFinal, true);
});

test("VoiceTranscriptTracker preserves manually typed prefix, consecutive mic sessions, and in-session manual edits", () => {
  // User typed prefix before starting mic session 1
  const session1 = new VoiceTranscriptTracker("Patient details:");
  const r1 = session1.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(r1.draftText, "Patient details: My name is Arjun Demo");

  // User edits text manually while session 1 is still active
  session1.applyManualEdit("Patient details: Rohan Demo");
  const r2 = session1.applyRecognitionEvent({
    resultIndex: 1,
    results: [
      { isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } },
      { isFinal: true, length: 1, 0: { transcript: "DOB 15 June 2002" } },
    ],
  });
  assert.equal(r2.draftText, "Patient details: Rohan Demo DOB 15 June 2002");

  // Session 2 starts from current draft without duplicating session 1
  const session2 = new VoiceTranscriptTracker(r2.draftText);
  const r3 = session2.applyRecognitionEvent({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "Phone 9876543210" } }],
  });
  assert.equal(r3.draftText, "Patient details: Rohan Demo DOB 15 June 2002 Phone 9876543210");
});

test("detachAndAbortRecognition detaches handlers to drop stale callbacks across stop/restart and TTS playback", () => {
  const calls: string[] = [];
  let draft = "";

  class MockRec implements SpeechRecognitionInstanceLike {
    lang = "en-IN";
    continuous = false;
    interimResults = true;
    onstart: (() => void) | null = null;
    onend: (() => void) | null = null;
    onresult: ((ev: SpeechRecognitionEventLike) => void) | null = null;
    onerror: (() => void) | null = null;
    start() {
      calls.push("start");
    }
    stop() {
      calls.push("stop");
    }
    abort() {
      calls.push("abort");
    }
  }

  let activeSessionId = 0;
  let activeRec: MockRec | null = null;

  const startSession = () => {
    detachAndAbortRecognition(activeRec);
    const sid = ++activeSessionId;
    const tracker = new VoiceTranscriptTracker(draft);
    const rec = new MockRec();
    activeRec = rec;
    rec.onresult = (ev) => {
      if (sid !== activeSessionId || activeRec !== rec) return;
      const update = tracker.applyRecognitionEvent(ev);
      if (update.hasNewFinal) {
        draft = update.draftText;
      }
    };
    rec.start();
    return { rec, staleTrigger: rec.onresult };
  };

  const first = startSession();
  // Restart quickly: old recognition handlers detached & aborted
  const second = startSession();
  assert.equal(first.rec.onresult, null);
  assert.ok(calls.includes("abort"));

  // Even if a saved callback reference from first fires, session ID guard drops it
  first.staleTrigger?.({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "Stale duplicate" } }],
  });
  assert.equal(draft, "");

  second.rec.onresult?.({
    resultIndex: 0,
    results: [{ isFinal: true, length: 1, 0: { transcript: "My name is Arjun Demo" } }],
  });
  assert.equal(draft, "My name is Arjun Demo");

  // Starting TTS stops active mic before speaking so speaker audio isn't captured
  let micStoppedBeforeSpeak = false;
  const spoken = speakSanitizedResponse("Hello Rohan", "en-IN", {
    env: {
      speechSynthesis: {
        cancel() {},
        speak() {},
        getVoices() {
          return [{ name: "English India", lang: "en-IN" }];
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
    stopMicBeforeSpeak: () => {
      micStoppedBeforeSpeak = true;
      activeSessionId += 1;
      detachAndAbortRecognition(activeRec);
      activeRec = null;
    },
  });
  assert.equal(spoken, true);
  assert.equal(micStoppedBeforeSpeak, true);
  assert.equal(activeRec, null);
});
