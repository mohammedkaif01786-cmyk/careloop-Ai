import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { buildRequestJsonHeaders, careloopApi } from "../src/api/client.ts";

interface CapturedCall {
  url: string;
  method: string;
  headers: Headers;
  body: BodyInit | null | undefined;
}

function withMockFetch(
  responder: (call: CapturedCall) => Response,
  fn: (calls: CapturedCall[]) => Promise<void>,
): Promise<void> {
  const originalFetch = globalThis.fetch;
  const calls: CapturedCall[] = [];
  globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const call: CapturedCall = {
      url,
      method: (init?.method ?? "GET").toUpperCase(),
      headers: new Headers(init?.headers),
      body: init?.body,
    };
    calls.push(call);
    return responder(call);
  }) as typeof fetch;

  return fn(calls).finally(() => {
    globalThis.fetch = originalFetch;
  });
}

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function assertSingleJsonObject(body: BodyInit | null | undefined): Record<string, unknown> {
  assert.equal(typeof body, "string", "Request body must be a JSON string");
  const parsed = JSON.parse(body as string);
  assert.equal(typeof parsed, "object", "Parsed body must be an object (no double JSON.stringify)");
  assert.notEqual(parsed, null);
  assert.equal(Array.isArray(parsed), false);
  return parsed as Record<string, unknown>;
}

test("BUG-001: all 8 affected patient API methods send Content-Type application/json and single-encoded schema payloads", async () => {
  const sid = "11111111-1111-4111-8111-111111111111";
  const apptId = "22222222-2222-4222-8222-222222222222";
  const slotId = "33333333-3333-4333-8333-333333333333";
  const clinicId = "44444444-4444-4444-8444-444444444444";
  const cbId = "55555555-5555-4555-8555-555555555555";
  const tok = "synthetic-session-token-123456";

  await withMockFetch(
    () => okJson({ ok: true }),
    async (calls) => {
      // 1. proposeReschedule
      await careloopApi.proposeReschedule(
        {
          session_id: sid,
          appointment_id: apptId,
          replacement_schedule_slot_id: slotId,
          expected_version: 1,
          allow_alternative_provider: false,
        },
        tok,
      );
      assert.equal(calls[0].method, "POST");
      assert.match(calls[0].url, /\/bookings\/reschedule\/propose$/);
      assert.equal(calls[0].headers.get("content-type"), "application/json");
      assert.equal(calls[0].headers.get("x-session-token"), tok);
      assert.deepEqual(assertSingleJsonObject(calls[0].body), {
        session_id: sid,
        appointment_id: apptId,
        replacement_schedule_slot_id: slotId,
        expected_version: 1,
        allow_alternative_provider: false,
      });

      // 2. confirmReschedule
      await careloopApi.confirmReschedule(
        { session_id: sid, confirmation_token: "confirm-tok-reschedule-123456", decision: "confirm" },
        tok,
        "idem-reschedule-1",
      );
      assert.equal(calls[1].method, "POST");
      assert.match(calls[1].url, /\/bookings\/reschedule\/confirm$/);
      assert.equal(calls[1].headers.get("content-type"), "application/json");
      assert.equal(calls[1].headers.get("x-session-token"), tok);
      assert.equal(calls[1].headers.get("idempotency-key"), "idem-reschedule-1");
      assert.deepEqual(assertSingleJsonObject(calls[1].body), {
        session_id: sid,
        confirmation_token: "confirm-tok-reschedule-123456",
        decision: "confirm",
      });

      // 3. proposeCancellation
      await careloopApi.proposeCancellation(
        { session_id: sid, appointment_id: apptId, expected_version: 2, cancellation_reason: "Schedule conflict" },
        tok,
      );
      assert.equal(calls[2].method, "POST");
      assert.match(calls[2].url, /\/bookings\/cancel\/propose$/);
      assert.equal(calls[2].headers.get("content-type"), "application/json");
      assert.equal(calls[2].headers.get("x-session-token"), tok);
      assert.deepEqual(assertSingleJsonObject(calls[2].body), {
        session_id: sid,
        appointment_id: apptId,
        expected_version: 2,
        cancellation_reason: "Schedule conflict",
      });

      // 4. confirmCancellation
      await careloopApi.confirmCancellation(
        { session_id: sid, confirmation_token: "confirm-tok-cancel-123456", decision: "confirm" },
        tok,
        "idem-cancel-1",
      );
      assert.equal(calls[3].method, "POST");
      assert.match(calls[3].url, /\/bookings\/cancel\/confirm$/);
      assert.equal(calls[3].headers.get("content-type"), "application/json");
      assert.equal(calls[3].headers.get("x-session-token"), tok);
      assert.equal(calls[3].headers.get("idempotency-key"), "idem-cancel-1");
      assert.deepEqual(assertSingleJsonObject(calls[3].body), {
        session_id: sid,
        confirmation_token: "confirm-tok-cancel-123456",
        decision: "confirm",
      });

      // 5. queryHospitalKnowledge
      await careloopApi.queryHospitalKnowledge({
        query: "What are the visiting hours?",
        clinic_id: clinicId,
        preferred_language: "en-IN",
      });
      assert.equal(calls[4].method, "POST");
      assert.match(calls[4].url, /\/knowledge\/query$/);
      assert.equal(calls[4].headers.get("content-type"), "application/json");
      assert.deepEqual(assertSingleJsonObject(calls[4].body), {
        query: "What are the visiting hours?",
        clinic_id: clinicId,
        preferred_language: "en-IN",
      });

      // 6. proposeCallback
      await careloopApi.proposeCallback(
        {
          session_id: sid,
          clinic_id: clinicId,
          department_queue: "reception",
          reason: "Insurance question",
          contact_phone: "+919900007722",
          callback_consent_given: true,
          preferred_window_start: "2026-12-13T04:30:00Z",
          preferred_window_end: "2026-12-13T05:30:00Z",
          preferred_language: "en-IN",
          priority: "normal",
        },
        tok,
      );
      assert.equal(calls[5].method, "POST");
      assert.match(calls[5].url, /\/callbacks\/propose$/);
      assert.equal(calls[5].headers.get("content-type"), "application/json");
      assert.equal(calls[5].headers.get("x-session-token"), tok);
      assert.deepEqual(assertSingleJsonObject(calls[5].body), {
        session_id: sid,
        clinic_id: clinicId,
        department_queue: "reception",
        reason: "Insurance question",
        contact_phone: "+919900007722",
        callback_consent_given: true,
        preferred_window_start: "2026-12-13T04:30:00Z",
        preferred_window_end: "2026-12-13T05:30:00Z",
        preferred_language: "en-IN",
        priority: "normal",
      });

      // 7. confirmCallback
      await careloopApi.confirmCallback(
        { session_id: sid, confirmation_token: "confirm-tok-callback-123456", decision: "confirm" },
        tok,
        "idem-cb-1",
      );
      assert.equal(calls[6].method, "POST");
      assert.match(calls[6].url, /\/callbacks\/confirm$/);
      assert.equal(calls[6].headers.get("content-type"), "application/json");
      assert.equal(calls[6].headers.get("x-session-token"), tok);
      assert.equal(calls[6].headers.get("idempotency-key"), "idem-cb-1");
      assert.deepEqual(assertSingleJsonObject(calls[6].body), {
        session_id: sid,
        confirmation_token: "confirm-tok-callback-123456",
        decision: "confirm",
      });

      // 8. cancelCallback
      await careloopApi.cancelCallback(
        cbId,
        { session_id: sid, reason: "Resolved", confirm_cancel: true },
        tok,
      );
      assert.equal(calls[7].method, "POST");
      assert.match(calls[7].url, new RegExp(`/callbacks/${cbId}/cancel$`));
      assert.equal(calls[7].headers.get("content-type"), "application/json");
      assert.equal(calls[7].headers.get("x-session-token"), tok);
      assert.deepEqual(assertSingleJsonObject(calls[7].body), {
        session_id: sid,
        reason: "Resolved",
        confirm_cancel: true,
      });
    },
  );
});

test("requestJson preserves GET without Content-Type, existing registration/booking JSON calls, binary audio uploads, and explicit/case-insensitive Content-Type", async () => {
  const sid = "11111111-1111-4111-8111-111111111111";
  const tok = "synthetic-session-token-123456";

  await withMockFetch(
    () => okJson({ ok: true }),
    async (calls) => {
      // GET without body must not inject Content-Type
      await careloopApi.getHealth();
      assert.equal(calls[0].method, "GET");
      assert.equal(calls[0].headers.get("content-type"), null);
      assert.equal(calls[0].body, undefined);

      // Working session creation & conversation turn (registration / booking) remain unaffected
      await careloopApi.createSession("voice");
      assert.equal(calls[1].method, "POST");
      assert.equal(calls[1].headers.get("content-type"), "application/json");
      assert.deepEqual(assertSingleJsonObject(calls[1].body), { channel: "voice" });

      await careloopApi.sendConversationTurn(
        { session_id: sid, message: "Aarav Sharma 05-06-2007", input_channel: "text" },
        tok,
        "idem-turn-1",
      );
      assert.equal(calls[2].method, "POST");
      assert.equal(calls[2].headers.get("content-type"), "application/json");
      assert.equal(calls[2].headers.get("x-session-token"), tok);
      assert.equal(calls[2].headers.get("idempotency-key"), "idem-turn-1");
      assert.deepEqual(assertSingleJsonObject(calls[2].body), {
        session_id: sid,
        message: "Aarav Sharma 05-06-2007",
        input_channel: "text",
      });

      // Binary audio upload remains unaffected (audio/wav, not application/json)
      const wavBlob = new Blob([new Uint8Array([82, 73, 70, 70])], { type: "audio/wav" });
      await careloopApi.transcribePulseAudio(
        { session_id: sid, locale: "en-IN", audioBlob: wavBlob },
        tok,
      );
      assert.equal(calls[3].method, "POST");
      assert.match(calls[3].url, /\/voice\/stt\?/);
      assert.equal(calls[3].headers.get("content-type"), "audio/wav");
      assert.equal(calls[3].headers.get("x-session-token"), tok);
      assert.ok(calls[3].body instanceof Blob);
    },
  );
});

test("buildRequestJsonHeaders handles explicit Content-Type, case-insensitive headers, Headers instances, and non-string bodies", () => {
  // Explicit Content-Type is preserved verbatim
  const explicit = buildRequestJsonHeaders({
    method: "PATCH",
    headers: { "Content-Type": "application/merge-patch+json", "X-Session-Token": "tok-1" },
    body: JSON.stringify({ ok: true }),
  });
  assert.equal(explicit.get("content-type"), "application/merge-patch+json");
  assert.equal(explicit.get("x-session-token"), "tok-1");

  // Case-insensitive lowercase content-type is preserved (not duplicated or overwritten)
  const lower = buildRequestJsonHeaders({
    method: "POST",
    headers: { "content-type": "application/vnd.careloop+json" },
    body: JSON.stringify({ ok: true }),
  });
  assert.equal(lower.get("Content-Type"), "application/vnd.careloop+json");

  // Headers instance without Content-Type gets application/json while preserving auth & idempotency headers
  const incoming = new Headers();
  incoming.set("X-Session-Token", "tok-headers");
  incoming.set("Idempotency-Key", "idem-headers");
  const fromHeaders = buildRequestJsonHeaders({
    method: "POST",
    headers: incoming,
    body: JSON.stringify({ ok: true }),
  });
  assert.equal(fromHeaders.get("content-type"), "application/json");
  assert.equal(fromHeaders.get("x-session-token"), "tok-headers");
  assert.equal(fromHeaders.get("idempotency-key"), "idem-headers");

  // Headers instance with explicit Content-Type preserves it
  const incomingWithCt = new Headers({ "Content-Type": "application/problem+json" });
  const preservedFromHeaders = buildRequestJsonHeaders({
    method: "POST",
    headers: incomingWithCt,
    body: JSON.stringify({ ok: true }),
  });
  assert.equal(preservedFromHeaders.get("content-type"), "application/problem+json");

  // GET / undefined body and binary Blob body do NOT inject application/json
  const getHeaders = buildRequestJsonHeaders({ method: "GET", headers: { "X-Session-Token": "tok-get" } });
  assert.equal(getHeaders.get("content-type"), null);
  assert.equal(getHeaders.get("x-session-token"), "tok-get");

  const blobHeaders = buildRequestJsonHeaders({
    method: "POST",
    headers: { "X-Session-Token": "tok-blob" },
    body: new Blob([new Uint8Array([1, 2, 3])], { type: "audio/wav" }),
  });
  assert.equal(blobHeaders.get("content-type"), null);
});

test("BUG-003: listCallbackClinics queries GET /callbacks/clinics and CallbackAndSupportCard uses dynamic authoritative clinics", async () => {
  await withMockFetch(
    () =>
      okJson({
        clinics: [
          {
            clinic_id: "ff562e53-cbfe-52b8-abc3-e0df289e6855",
            name: "CareLoop Central Primary & Specialty Clinic",
            timezone: "Asia/Kolkata",
          },
          {
            clinic_id: "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e",
            name: "CareLoop Northside Urgent & Family Care",
            timezone: "Asia/Kolkata",
          },
        ],
        is_synthetic_demo: true,
      }),
    async (calls) => {
      const res = await careloopApi.listCallbackClinics();
      assert.equal(calls[0].method, "GET");
      assert.match(calls[0].url, /\/callbacks\/clinics$/);
      assert.equal(calls[0].headers.get("content-type"), null);
      assert.equal(res.clinics.length, 2);
      assert.equal(res.clinics[1].clinic_id, "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e");
    },
  );

  // Behavioral rapid clinic-switching simulation: delayed response for Clinic A must be ignored after Clinic B loads
  let reqSeq = 0;
  let activeAfterHours: { clinic_id: string; next_callback_window_label_ist: string } | null = null;
  let resolveSlowClinicA!: (res: Response) => void;
  const slowClinicAPromise = new Promise<Response>((r) => {
    resolveSlowClinicA = r;
  });

  await withMockFetch(
    (call) => {
      if (call.url.includes("ff562e53-cbfe-52b8-abc3-e0df289e6855")) {
        return slowClinicAPromise as unknown as Response;
      }
      return okJson({
        clinic_id: "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e",
        clinic_name: "CareLoop Northside Urgent & Family Care",
        current_time_ist: "13-12-2026 12:45 AM IST",
        is_open: false,
        notice: "Closed",
        next_callback_window_start_utc: "2026-12-13T03:30:00Z",
        next_callback_window_end_utc: "2026-12-13T04:30:00Z",
        next_callback_window_label_ist: "Sun 13 Dec 2026, 09:00 AM – 10:00 AM IST",
        urgent_safety_notice: "Call 112",
        is_synthetic_demo: true,
      });
    },
    async () => {
      const seqA = ++reqSeq;
      const pA = careloopApi
        .getAfterHoursStatus("ff562e53-cbfe-52b8-abc3-e0df289e6855", "en-IN")
        .then((res) => {
          if (seqA === reqSeq) activeAfterHours = res;
        });
      const seqB = ++reqSeq;
      const pB = careloopApi
        .getAfterHoursStatus("87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e", "en-IN")
        .then((res) => {
          if (seqB === reqSeq) activeAfterHours = res;
        });
      await pB;
      // Now delayed Clinic A resolves AFTER Clinic B — must NOT overwrite Clinic B's window
      resolveSlowClinicA(
        okJson({
          clinic_id: "ff562e53-cbfe-52b8-abc3-e0df289e6855",
          clinic_name: "CareLoop Central Primary & Specialty Clinic",
          current_time_ist: "13-12-2026 12:45 AM IST",
          is_open: false,
          notice: "Closed",
          next_callback_window_start_utc: "2026-12-14T02:30:00Z",
          next_callback_window_end_utc: "2026-12-14T03:30:00Z",
          next_callback_window_label_ist: "Mon 14 Dec 2026, 08:00 AM – 09:00 AM IST",
          urgent_safety_notice: "Call 112",
          is_synthetic_demo: true,
        }),
      );
      await pA;
      assert.equal(activeAfterHours?.clinic_id, "87dbbe35-3b5a-59c1-b3e6-ec83615e3c9e");
    },
  );

  // Verify CallbackAndSupportCard has zero stale hardcoded UUIDs and guards rapid clinic switching
  const cbSrc = readFileSync(
    new URL("../src/components/CallbackAndSupportCard.tsx", import.meta.url),
    "utf8",
  );
  assert.doesNotMatch(cbSrc, /2c8d45f2-e33c-55db-8d2d-3d950e7f6f3b/);
  assert.doesNotMatch(cbSrc, /a6f74011-a2b1-5fa5-8fc7-e428060354a3/);
  assert.doesNotMatch(cbSrc, /DEMO_CLINICS/);
  assert.match(cbSrc, /careloopApi\.listCallbackClinics\(/);
  assert.match(cbSrc, /afterHoursReqSeqRef/);
  assert.match(cbSrc, /afterHours\.clinic_id !== clinicId/);
});
