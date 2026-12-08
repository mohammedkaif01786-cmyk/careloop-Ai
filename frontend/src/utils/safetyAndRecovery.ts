import type {
  BookingOperationResponse,
  ClinicalSafetyStatusSummary,
  HandoffTicketResult,
  TicketDeliveryState,
} from "../types/api";

const DELIVERY_STATE_LABELS: Record<TicketDeliveryState, string> = {
  ticket_created_staff_acknowledgement_pending:
    "Ticket Created — Staff Acknowledgement Pending (not yet acknowledged)",
  staff_acknowledged: "Staff Acknowledged (verified in database)",
  ticket_resolved: "Ticket Resolved",
  ticket_persistence_failed: "Ticket Persistence Failed — Call 112 Directly",
  not_requested: "No Ticket Requested",
};

export function formatTicketDeliveryStateLabel(state: TicketDeliveryState): string {
  return DELIVERY_STATE_LABELS[state] ?? state;
}

export function reconstructHandoffFromClinicalSafety(
  sessionId: string,
  safety?: ClinicalSafetyStatusSummary | null,
): HandoffTicketResult | null {
  if (!safety) return null;
  if (
    !safety.handoff_delivery_state &&
    !safety.active_handoff_ticket_id &&
    !safety.destination_queue
  ) {
    return null;
  }

  const rawState = safety.handoff_delivery_state ?? "not_requested";
  const deliveryState: TicketDeliveryState = (
    rawState in DELIVERY_STATE_LABELS ? rawState : "not_requested"
  ) as TicketDeliveryState;
  const persisted =
    Boolean(safety.active_handoff_ticket_id) &&
    deliveryState !== "ticket_persistence_failed" &&
    deliveryState !== "not_requested";
  const staffAck =
    deliveryState === "staff_acknowledged" || deliveryState === "ticket_resolved";

  return {
    delivery_state: deliveryState,
    persisted,
    reused_existing: true,
    ticket_id: safety.active_handoff_ticket_id ?? null,
    session_id: sessionId,
    reason_code: "clinical_escalation",
    priority: "stat",
    destination_queue: safety.destination_queue ?? null,
    ticket_status:
      safety.handoff_ticket_status === "open" ||
      safety.handoff_ticket_status === "acknowledged" ||
      safety.handoff_ticket_status === "in_progress" ||
      safety.handoff_ticket_status === "resolved"
        ? safety.handoff_ticket_status
        : deliveryState === "ticket_resolved"
        ? "resolved"
        : deliveryState === "staff_acknowledged"
        ? "acknowledged"
        : persisted
        ? "open"
        : null,
    staff_acknowledged: staffAck,
    status_message: DELIVERY_STATE_LABELS[deliveryState],
  };
}

export function hasUnresolvedBookingOperation(
  bookingResult: BookingOperationResponse | null,
  pendingRetry?: { operationId?: string | null } | null,
): boolean {
  if (bookingResult && (bookingResult.recovery_pending || bookingResult.status === "unknown")) {
    return true;
  }
  if (pendingRetry && pendingRetry.operationId) {
    return true;
  }
  return false;
}
