# CareLoop AI — Clinician-Recommended Follow-Up Management Guide (Day 3.6)

**Migration:** `supabase/migrations/008_followup_management_and_notifications.sql` | **Service:** `backend/app/services/followup_service.py`

---

## 1. Clinical Provenance & Consultation Completion Rules

1. **Booking != Completed Consultation**: Follow-up creation checks `appointments.attendance_status == 'consultation_completed'`. Attempting to schedule a follow-up on a newly booked (`scheduled`) appointment returns `HTTP 409 consultation_not_completed`.
2. **Clinician Provenance Required**: Receptionists/supervisors recording a follow-up (`POST /api/v1/staff/followups`) must supply non-empty `clinician_instruction_provenance` (e.g., OPD slip / doctor note). CareLoop AI never infers follow-ups automatically from booking or symptoms.
3. **One Active Follow-Up Per Source Appointment**: Enforced by PostgreSQL partial unique index `uq_active_followup_per_source_appt` (`WHERE status NOT IN ('withdrawn', 'cancelled')`).

---

## 2. IST Date Arithmetic & Instruction Types

All date computations anchor on `consultation_completed_at` converted to `Asia/Kolkata` (`IST`):
- `specific_date`: Explicit target date (rejects dates earlier than `consult_ist` with `422 followup_date_before_consultation`).
- `after_days`: `consult_ist + timedelta(days=interval_value)`.
- `after_weeks`: `consult_ist + timedelta(weeks=interval_value)`.
- `after_months`: True calendar-month addition (`add_calendar_months` using `calendar.monthrange`, accurately clamping month-ends such as `31-01-2026 + 1m -> 28-02-2026` and leap years `31-01-2028 + 1m -> 29-02-2028`).
- `conditional`: Sets `recommended_date_ist = NULL` and `status = 'awaiting_clarification'` — never invents dates or creates premature reminders. Patients can signal readiness (`POST /sessions/{id}/followups/{fid}/ready`), flagging `requires_staff_intervention = true` for staff review.

---

## 3. Authorized One-Click Rebooking & Linked Suppression

- **Cross-Patient 403 Isolation**: Patient endpoints (`POST /sessions/{id}/followups/{fid}/rebook`, `.../ready`) verify `followup.patient_id == session.patient_id`.
- **Same-Doctor Preference & Safe Alternative**: `prepare_followup_rebooking` checks open future slots for the originating `provider_id` first; if unavailable, exposes alternatives cleanly ONLY if `allow_alternative_provider = true` or flags staff intervention without auto-switching doctors silently.
- **Explicit Confirmation & Atomic Linkage**: Booking requires the standard `Selected Slot -> Explicit Click Confirmation` token flow. On verified commit (and in `recovery_worker.py` + manual reconciliation), `_finalize_followup_link_and_suppress_reminders_in_tx` sets `patient_followups.status = 'appointment_booked'`, records `linked_appointment_id`, and suppresses pending future `followup_reminder_jobs` (`suppression_reason = 'followup_appointment_booked'`).
