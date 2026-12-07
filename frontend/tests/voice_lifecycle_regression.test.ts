import assert from "node:assert/strict";
import test from "node:test";
import {
  extractTranscriptParts,
  formatVoiceStatusLabel,
  getSpeechRecognitionCtor,
  isSpeechSynthesisSupported,
  mapRecognitionError,
  pickPreferredEnglishVoice,
  resolveEffectiveVoiceStatus,
  sanitizeTextForSpeech,
  speakSanitizedResponse,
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
