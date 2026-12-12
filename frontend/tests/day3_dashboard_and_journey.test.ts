import assert from "node:assert/strict";
import test from "node:test";
import { buildRequestJourneyStages, formatIstTimestamp } from "../src/utils/requestJourneyModel.ts";
import {
  formatNullSafeDurationSeconds,
  formatNullSafeMetricPercent,
  formatSlaDeadlineCountdown,
  getVisibleStaffTabs,
  hasStaffPermission,
} from "../src/utils/staffPermissions.ts";
import type { StaffProfile } from "../src/types/staff.ts";
import type { BookingOperationResponse, HandoffTicketResult } from "../src/types/api.ts";
import { encodePcm16WavBytes, SmallestAudioTtsPlayer } from "../src/utils/voiceController.ts";
import { getUiCopy } from "../src/utils/i18n.ts";

test("RequestJourneyTimeline builds evidence-backed stages and keeps handoff resolution separate from booking verification", () => {
  const handoffResolved: HandoffTicketResult = {
    delivery_state: "ticket_resolved",
    persisted: true,
    reused_existing: false,
    ticket_id: "t-123",
    session_id: "s-1",
    ticket_status: "resolved",
    destination_queue: "Reception",
    staff_acknowledged: true,
    resolved_at: "2026-12-08T15:00:00Z",
    status_message: "Resolved",
  };
  const stages = buildRequestJourneyStages({
    sessionId: "s-1",
    sessionStatus: {
      session_id: "s-1",
      patient_id: "p-1",
      consent_status: "granted",
      consent_granted_at: "2026-12-08T14:50:00Z",
      fsm_state: "HANDOFF",
      collected_slots: {},
      failure_count: 0,
      is_locked_clinical: false,
      last_checkpoint_seq: 5,
      expires_at: "2026-12-08T18:50:00Z",
    },
    lastResponse: null,
    pendingConfirmation: null,
    bookingResult: null,
    handoffResult: handoffResolved,
  });

  const verifiedStage = stages.find((s) => s.id === "verified_booking");
  const handoffResolveStage = stages.find((s) => s.id === "handoff_resolve");
  // Resolved handoff MUST NOT mark booking verified
  assert.equal(verifiedStage?.status, "pending");
  assert.equal(handoffResolveStage?.status, "completed");

  // Interrupted booking recovered asynchronously shows recovery track with real reference
  const recoveredBooking: BookingOperationResponse = {
    operation_id: "op-999",
    status: "verified",
    verified_post_commit: true,
    appointment_id: "appt-888",
    recovery_pending: false,
    recovery_status: "recovered",
    recovery_attempts: 2,
    message: "Verified",
  };
  const recStages = buildRequestJourneyStages({
    sessionId: "s-1",
    sessionStatus: null,
    lastResponse: null,
    pendingConfirmation: null,
    bookingResult: recoveredBooking,
    handoffResult: null,
  });
  assert.equal(recStages.find((s) => s.id === "recovery_worker")?.status, "completed");
  assert.equal(recStages.find((s) => s.id === "verified_booking")?.referenceId, "appt-888");
  assert.match(formatIstTimestamp("2026-12-08T14:50:00Z") ?? "", /08-12-2026 .* IST/);
});

test("Staff RBAC tab visibility, SLA countdown, and null-safe analytics formatting", () => {
  const recp: StaffProfile = {
    user_id: "u1",
    email: "r@careloop.local",
    full_name: "Recp",
    role: "receptionist",
    is_active: true,
    scope_mode: "single_clinic",
    permissions: ["view_appointments", "view_handoffs", "view_own_workload"],
  };
  const recpTabs = getVisibleStaffTabs(recp).map((t) => t.id);
  assert.equal(recpTabs.includes("analytics"), false);
  assert.equal(recpTabs.includes("audit"), false);
  assert.equal(recpTabs.includes("recoveries"), false);
  assert.equal(hasStaffPermission(recp, "reassign_handoff"), false);

  const sup: StaffProfile = {
    ...recp,
    role: "supervisor",
    permissions: [
      "view_appointments",
      "view_handoffs",
      "view_own_workload",
      "view_recoveries",
      "view_analytics",
      "view_audit_history",
      "reassign_handoff",
    ],
  };
  const supTabs = getVisibleStaffTabs(sup).map((t) => t.id);
  assert.equal(supTabs.includes("analytics"), true);
  assert.equal(supTabs.includes("audit"), true);

  // Phase 6 RBAC least privilege: receptionist sees Conversations & Knowledge read-only, never publish
  const phase6Recp: StaffProfile = {
    ...recp,
    permissions: [
      ...recp.permissions,
      "view_operations_overview",
      "view_conversations_metadata",
      "view_knowledge",
    ],
  };
  const phase6RecpTabs = getVisibleStaffTabs(phase6Recp).map((t) => t.id);
  assert.equal(phase6RecpTabs.includes("conversations"), true);
  assert.equal(phase6RecpTabs.includes("knowledge"), true);
  assert.equal(hasStaffPermission(phase6Recp, "edit_knowledge_draft"), false);
  assert.equal(hasStaffPermission(phase6Recp, "publish_knowledge"), false);
  assert.equal(hasStaffPermission(phase6Recp, "archive_knowledge"), false);

  const phase6Sup: StaffProfile = {
    ...sup,
    permissions: [
      ...sup.permissions,
      "view_operations_overview",
      "view_conversations_metadata",
      "view_knowledge",
      "edit_knowledge_draft",
      "publish_knowledge",
      "archive_knowledge",
    ],
  };
  assert.equal(hasStaffPermission(phase6Sup, "edit_knowledge_draft"), true);
  assert.equal(hasStaffPermission(phase6Sup, "publish_knowledge"), true);
  assert.equal(hasStaffPermission(phase6Sup, "archive_knowledge"), true);

  // Phase 7 null-safe analytics formatting & view_analytics RBAC gating
  assert.equal(formatNullSafeMetricPercent(null), "Insufficient data");
  assert.equal(formatNullSafeMetricPercent(undefined), "Insufficient data");
  assert.equal(formatNullSafeMetricPercent(0.5), "50.0%");
  assert.equal(formatNullSafeDurationSeconds(null), "Insufficient data");
  assert.equal(formatNullSafeDurationSeconds(120), "2.0 min");
  assert.equal(hasStaffPermission(phase6Recp, "view_analytics"), false);
  assert.equal(hasStaffPermission(phase6Sup, "view_analytics"), true);

  // Phase 8 Quality Evaluation tab & review RBAC gating
  assert.equal(getVisibleStaffTabs(phase6Recp).some((t) => t.id === "quality_evaluation"), false);
  const phase8Sup: StaffProfile = {
    ...phase6Sup,
    permissions: [
      ...phase6Sup.permissions,
      "view_quality_evaluation",
      "review_quality_evaluation",
    ],
  };
  assert.equal(getVisibleStaffTabs(phase8Sup).some((t) => t.id === "quality_evaluation"), true);
  assert.equal(hasStaffPermission(phase8Sup, "review_quality_evaluation"), true);
  assert.equal(supTabs.includes("recoveries"), true);

  const overdueCd = formatSlaDeadlineCountdown("2026-12-08T12:00:00Z", new Date("2026-12-08T12:05:30Z").getTime());
  assert.equal(overdueCd.overdue, true);
  assert.match(overdueCd.text, /Overdue by 5m/);

  assert.equal(formatNullSafeMetricPercent(null), "Insufficient data");
  assert.equal(formatNullSafeMetricPercent(0.875), "87.5%");
  assert.equal(formatNullSafeDurationSeconds(null), "Insufficient data");
  assert.equal(formatNullSafeDurationSeconds(42.3), "42.3 s");
});

test("SmallestAudioTtsPlayer aborts cleanly without overlapping or triggering fallback when stopped", async () => {
  const player = new SmallestAudioTtsPlayer();
  let abortedObserved = false;
  let fallbackCalled = false;

  const origWindow = (globalThis as { window?: unknown }).window;
  const origAudio = (globalThis as { Audio?: unknown }).Audio;
  try {
    (globalThis as { window?: unknown }).window = {};
    (globalThis as { Audio?: unknown }).Audio = function FakeAudio() {
      return { play: () => Promise.resolve() };
    };
    const playPromise = player.playFromFetcher(
      (signal) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => {
            abortedObserved = true;
            reject(new Error("aborted"));
          });
        }),
      {
        onFallback: () => {
          fallbackCalled = true;
        },
      },
    );
    player.stop();
    const res = await playPromise;
    assert.equal(res, false);
    assert.equal(abortedObserved, true);
    assert.equal(fallbackCalled, false);
  } finally {
    (globalThis as { window?: unknown }).window = origWindow;
    (globalThis as { Audio?: unknown }).Audio = origAudio;
  }
});

test("encodePcm16WavBytes outputs valid RIFF WAVE header and 16-bit sample byte length", () => {
  const samples = new Float32Array([0.0, 0.5, -0.5, 1.0]);
  const wav = encodePcm16WavBytes(samples, 16000);
  assert.equal(wav.byteLength, 44 + 8);
  assert.equal(String.fromCharCode(wav[0], wav[1], wav[2], wav[3]), "RIFF");
  assert.equal(String.fromCharCode(wav[8], wav[9], wav[10], wav[11]), "WAVE");
});

test("Day 3.6 followups tab respects view_followups RBAC permission", () => {
  const withoutFollowups: StaffProfile = {
    user_id: "u-no-fu",
    email: "limited@example.com",
    full_name: "Limited",
    role: "receptionist",
    is_active: true,
    clinic_id: "c1",
    scope_mode: "single_clinic",
    allowed_queues: null,
    permissions: ["view_appointments", "view_handoffs"],
  };
  const withFollowups: StaffProfile = {
    ...withoutFollowups,
    user_id: "u-with-fu",
    permissions: ["view_appointments", "view_followups", "manage_followups"],
  };
  assert.equal(
    getVisibleStaffTabs(withoutFollowups).some((t) => t.id === "followups"),
    false,
  );
  assert.equal(
    getVisibleStaffTabs(withFollowups).some((t) => t.id === "followups"),
    true,
  );
});

test("Day 3.6 lifecycle UI copy covers EN/HI/KN completely without empty placeholders", () => {
  for (const loc of ["en-IN", "hi-IN", "kn-IN"] as const) {
    const ui = getUiCopy(loc);
    assert.ok(ui.lifecycle.currentlyBookingFor.length > 0);
    assert.ok(ui.lifecycle.switchPatientBtn.length > 0);
    assert.ok(ui.lifecycle.bookAnotherSelfBtn.length > 0);
    assert.ok(ui.lifecycle.familyMemberModeBtn.length > 0);
    assert.ok(ui.lifecycle.returningPatientModeBtn.length > 0);
    assert.ok(ui.lifecycle.bookFollowupBtn.length > 0);
    assert.ok(ui.lifecycle.grantRemindersBtn.length > 0);
    assert.ok(ui.lifecycle.relationships.mother.length > 0);
    assert.ok(ui.lifecycle.authStatuses.authorized_representative.length > 0);
  }
});
