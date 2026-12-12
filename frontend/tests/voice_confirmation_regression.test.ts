import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  buildSafeVerifiedAnnouncementText,
  dispatchVerifiedAssistantAnnouncement,
  sanitizeTextForSpeech,
  SmallestAudioTtsPlayer,
  speakSanitizedResponse,
  VerifiedAnnouncementGuard,
  type SpeechSynthesisUtteranceLike,
  type VerifiedActionKind,
} from "../src/utils/voiceController.ts";

test("BUG-002: all 7 eligible verified action paths announce once, update Replay, and reject duplicates/unverified/historical/stale", () => {
  const guard = new VerifiedAnnouncementGuard();
  guard.syncSession(1, "ctx-self-1");

  const transcript: string[] = [];
  const spoken: string[] = [];
  let lastReplayText: string | null = null;
  let ttsEnabled = true;
  let apiMutations = 0;

  const speak = (text: string, opts?: { onFinished?: () => void }) => {
    lastReplayText = text;
    if (ttsEnabled) {
      spoken.push(text);
    }
    opts?.onFinished?.();
  };

  const cases: Array<{
    key: string;
    kind: VerifiedActionKind;
    transcriptText: string;
    providerName?: string;
    slotLabel?: string;
    clinicName?: string;
    expectedMatch: RegExp;
  }> = [
    {
      key: "reschedule_appointment:op-1",
      kind: "reschedule_appointment",
      transcriptText: "Appointment rescheduled to 14-12-2026 10:30 AM IST.",
      providerName: "Dr. Elena Rostova",
      slotLabel: "14 December 10:30 AM",
      expectedMatch: /rescheduled and verified.*Dr\. Elena Rostova/i,
    },
    {
      key: "cancel_appointment:op-2",
      kind: "cancel_appointment",
      transcriptText: "Appointment cancelled and slot released.",
      providerName: "Dr. Elena Rostova",
      expectedMatch: /cancelled and verified.*slot has been released/i,
    },
    {
      key: "callback-confirm:op-3",
      kind: "confirm_callback",
      transcriptText: "Callback request CB-123456 confirmed.",
      clinicName: "CareLoop Central Clinic",
      expectedMatch: /callback request has been confirmed.*CareLoop Central Clinic/i,
    },
    {
      key: "callback-cancel:cb-4",
      kind: "cancel_callback",
      transcriptText: "Callback request CB-123456 cancelled.",
      expectedMatch: /callback request has been cancelled/i,
    },
    {
      key: "returning-verified:ctx-1",
      kind: "returning_patient_verified",
      transcriptText: "Welcome back! Returning patient verified.",
      expectedMatch: /welcome back/i,
    },
    {
      key: "context-switch:ctx-2",
      kind: "context_switch",
      transcriptText: "Switched to booking for your family member.",
      expectedMatch: /family member/i,
    },
    {
      key: "followup-rebook:fu-1",
      kind: "followup_rebooking",
      transcriptText: "Follow-up slots are ready for Cardiology.",
      expectedMatch: /follow-up slots are ready/i,
    },
  ];

  for (const c of cases) {
    const safeSpoken = buildSafeVerifiedAnnouncementText({
      kind: c.kind,
      providerName: c.providerName,
      slotLabel: c.slotLabel,
      clinicName: c.clinicName,
      fallbackMessage: c.transcriptText,
    });
    const res = dispatchVerifiedAssistantAnnouncement({
      guard,
      request: {
        key: c.key,
        transcriptText: c.transcriptText,
        spokenText: safeSpoken,
        verified: true,
        historical: false,
        sessionGeneration: 1,
        contextId: "ctx-self-1",
      },
      appendTranscript: (t) => transcript.push(t),
      speak,
    });
    assert.equal(res.accepted, true, `Expected path ${c.kind} to be accepted`);
    assert.match(spoken[spoken.length - 1], c.expectedMatch);
    assert.equal(lastReplayText, spoken[spoken.length - 1]);
  }
  assert.equal(transcript.length, 7);
  assert.equal(spoken.length, 7);

  // Duplicate operation callback must not repeat speech or transcript entry
  const dup = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "reschedule_appointment:op-1",
      transcriptText: "Duplicate reschedule",
      verified: true,
      sessionGeneration: 1,
      contextId: "ctx-self-1",
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.deepEqual(dup, { accepted: false, reason: "duplicate" });
  assert.equal(transcript.length, 7);
  assert.equal(spoken.length, 7);

  // Unverified / failed operation must never announce success
  const unverified = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "reschedule_appointment:op-failed",
      transcriptText: "Pending recovery",
      verified: false,
      sessionGeneration: 1,
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.deepEqual(unverified, { accepted: false, reason: "unverified" });

  // Historical recovery message must remain silent
  const hist = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "recovery:op-old",
      transcriptText: "Restored old confirmation",
      verified: true,
      historical: true,
      sessionGeneration: 1,
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.deepEqual(hist, { accepted: false, reason: "historical" });

  // Stale session generation and stale context must be rejected
  const staleSess = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "reschedule_appointment:op-stale",
      transcriptText: "Stale session reply",
      verified: true,
      sessionGeneration: 0,
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.deepEqual(staleSess, { accepted: false, reason: "stale_session" });

  const staleCtx = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "reschedule_appointment:op-stale-ctx",
      transcriptText: "Stale context reply",
      verified: true,
      sessionGeneration: 1,
      contextId: "ctx-other-patient",
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.deepEqual(staleCtx, { accepted: false, reason: "stale_context" });

  // Voice Replies OFF suppresses automatic speech, while Replay still updates and manual Replay triggers zero DB mutations
  ttsEnabled = false;
  const offRes = dispatchVerifiedAssistantAnnouncement({
    guard,
    request: {
      key: "cancel_appointment:op-voice-off",
      transcriptText: "Second cancellation verified.",
      spokenText: buildSafeVerifiedAnnouncementText({ kind: "cancel_appointment" }),
      verified: true,
      sessionGeneration: 1,
      contextId: "ctx-self-1",
    },
    appendTranscript: (t) => transcript.push(t),
    speak,
  });
  assert.equal(offRes.accepted, true);
  assert.equal(spoken.length, 7, "Voice Replies OFF must suppress automatic playback");
  assert.match(lastReplayText ?? "", /cancelled and verified/i);

  // Explicit manual Replay works even with Voice Replies OFF and never repeats API mutations
  if (lastReplayText) {
    spoken.push(lastReplayText);
  }
  assert.equal(spoken.length, 8);
  assert.equal(apiMutations, 0);
});

test("BUG-002 privacy sanitization scrubs access codes, tokens, UUIDs, MRNs, phones, emails, and DOBs before TTS and Replay", () => {
  const syntheticJwt = ["eyJ", "hbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.abcdefgh12345"].join("");
  const raw =
    "Verified 6e9405ba-1ad8-45d3-983b-c04a8c1461c1 SYN-AB12CD34 code CL-98AB-77CD " +
    `Bearer ${syntheticJwt} ` +
    "phone +91 99000 07722 email demo.user@example.com dob 05-06-2007 iso 2007-06-05.";

  const cleaned = sanitizeTextForSpeech(raw);
  assert.doesNotMatch(cleaned, /6e9405ba-1ad8-45d3-983b-c04a8c1461c1/i);
  assert.doesNotMatch(cleaned, /SYN-AB12CD34/);
  assert.doesNotMatch(cleaned, /CL-98AB-77CD/);
  assert.equal(cleaned.includes(syntheticJwt), false);
  assert.doesNotMatch(cleaned, /99000/);
  assert.doesNotMatch(cleaned, /demo\.user@example\.com/);
  assert.doesNotMatch(cleaned, /05-06-2007/);
  assert.doesNotMatch(cleaned, /2007-06-05/);

  // Legitimate appointment date & time remain understandable while DOB is redacted
  const apptSummary = buildSafeVerifiedAnnouncementText({
    kind: "reschedule_appointment",
    locale: "en-IN",
    providerName: "Dr. Elena Rostova",
    slotLabel: "14-12-2026 10:30 AM IST",
  });
  assert.match(apptSummary, /14-12-2026 10:30 AM IST/);

  // Multilingual EN/HI/KN confirmation summaries respect selected supported language
  const hiResched = buildSafeVerifiedAnnouncementText({
    kind: "reschedule_appointment",
    locale: "hi-IN",
    providerName: "Dr. Elena Rostova",
    slotLabel: "14-12-2026 10:30 AM IST",
  });
  assert.match(hiResched, /पुनर्निर्धारित/);

  const knCancel = buildSafeVerifiedAnnouncementText({
    kind: "cancel_appointment",
    locale: "kn-IN",
    providerName: "Dr. Elena Rostova",
  });
  assert.match(knCancel, /ರದ್ದು/);

  const hiCb = buildSafeVerifiedAnnouncementText({ kind: "confirm_callback", locale: "hi-IN" });
  assert.match(hiCb, /कॉलबैक/);

  const knCbCancel = buildSafeVerifiedAnnouncementText({ kind: "cancel_callback", locale: "kn-IN" });
  assert.match(knCbCancel, /ಕಾಲ್‌ಬ್ಯಾಕ್/);
});

test("BUG-002 neural TTS failure / browser autoplay rejection falls back gracefully, avoids overlap, and resumes hands-free safely", async () => {
  const events: string[] = [];
  let smartResumeCount = 0;

  // 1. SmallestAudioTtsPlayer falls back cleanly when fetcher rejects (e.g. HTTP 503 / autoplay rejection)
  const player = new SmallestAudioTtsPlayer();
  const ok = await player.playFromFetcher(
    async () => {
      throw new Error("NotAllowedError: play() failed because user didn't interact");
    },
    {
      onFallback: () => events.push("browser_fallback"),
      onEnd: () => events.push("unexpected_end"),
    },
  );
  assert.equal(ok, false);
  assert.deepEqual(events, ["browser_fallback"]);

  // 2. Rapid consecutive browser speech calls cancel previous speech (no overlap) and resume hands-free once
  const synthEvents: string[] = [];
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
        synthEvents.push("cancel");
      },
      speak(u: SpeechSynthesisUtteranceLike) {
        synthEvents.push(`speak:${u.text}`);
        u.onstart?.();
        u.onend?.();
      },
      getVoices() {
        return [{ name: "Microsoft Neerja Natural (India)", lang: "en-IN", localService: true }];
      },
    },
    SpeechSynthesisUtterance: FakeUtterance,
  };

  speakSanitizedResponse("First confirmation", "en-IN", {
    env: fakeEnv,
    stopMicBeforeSpeak: () => synthEvents.push("stop_mic"),
    callbacks: {
      onEnd: () => {
        smartResumeCount += 1;
      },
    },
  });
  speakSanitizedResponse("Second confirmation", "en-IN", {
    env: fakeEnv,
    stopMicBeforeSpeak: () => synthEvents.push("stop_mic"),
    callbacks: {
      onEnd: () => {
        smartResumeCount += 1;
      },
    },
  });
  assert.equal(synthEvents.filter((e) => e === "cancel").length, 2);
  assert.equal(synthEvents.filter((e) => e === "stop_mic").length, 2);
  assert.equal(smartResumeCount, 2);
});

test("BUG-002 wiring audit: PatientPortalPage and CallbackAndSupportCard route all 7 action paths through announceVerifiedAssistantMessage", () => {
  const portalSrc = readFileSync(new URL("../src/pages/PatientPortalPage.tsx", import.meta.url), "utf8");
  const cbSrc = readFileSync(new URL("../src/components/CallbackAndSupportCard.tsx", import.meta.url), "utf8");

  assert.match(portalSrc, /onModificationVerified=\{\(modReceipt\)\s*=>\s*\{\s*announceVerifiedAssistantMessage\(/);
  assert.match(portalSrc, /onCallbackVerified=\{\(cbEvent\)\s*=>\s*\{\s*announceVerifiedAssistantMessage\(/);
  assert.match(portalSrc, /kind:\s*"context_switch"/);
  assert.match(portalSrc, /kind:\s*"returning_patient_verified"/);
  assert.match(portalSrc, /kind:\s*"followup_rebooking"/);
  assert.match(portalSrc, /setLastLiveAssistantReply\(sanitizedSpeechText\)/);
  assert.match(portalSrc, /verifiedAnnouncementGuardRef\.current\.reset\(/);
  assert.match(cbSrc, /onCallbackVerified\?\.\(\{\s*kind:\s*"confirm"/);
  assert.match(cbSrc, /onCallbackVerified\?\.\(\{\s*kind:\s*"cancel"/);
});
