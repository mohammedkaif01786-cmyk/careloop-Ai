# CareLoop AI — Reminder Scheduler, Worker & Privacy-Preserving Inbox Guide (Day 3.6)

**Worker Script:** `backend/scripts/run_recovery_worker.py` | **Modules:** `notification_service.py`, `reminder_worker.py`

---

## 1. Revocable, Patient-Specific Notification Consent

- **Separate Consent (`patient_notification_preferences`)**: Registration consent does not authorize reminder notifications. Default state is `not_requested`.
- **Opt-Out & Snooze**: Calling `PUT /sessions/{id}/notifications/preferences` with `decline` or `revoke` immediately updates all `scheduled` / `in_progress` `followup_reminder_jobs` to `suppressed` (`patient_opted_out`) without cancelling the underlying `patient_followups` record. `POST /notifications/snooze` defers pending reminders (default 24h).

---

## 2. Bounded Schedule Windows & Privacy-Preserving Copy

- **3d / 1d / 0d Windows (`schedule_reminder_jobs_for_followup_in_tx`)**: Schedules IST `10:00 AM` triggers (`3_days_before`, `1_day_before`, `due_date`), automatically skipping past dates and deduplicating via `uq_reminder_job_idempotent`.
- **Zero Clinical Content in Notifications**: `build_privacy_preserving_notification_copy` outputs standardized EN/HI/KN follow-up visit copy with DD-MM-YYYY target dates only — never diagnoses, medications, lab reports, or private identifiers.

---

## 3. Atomic Reminder Worker & Channel Honesty

- **Unified Background Runner**: `scripts/run_recovery_worker.py` executes `run_recovery_sweep` (appointment recovery + handoff SLA) alongside `run_reminder_sweep` (overdue follow-up sweep + due reminder claims).
- **Concurrency & Crash Safety**: Claims due jobs with `SELECT ... FOR UPDATE SKIP LOCKED`, monotonically incrementing `lease_epoch` and `worker_claim_token`. `InAppNotificationChannel` writes into `patient_notifications` with `ON CONFLICT (reminder_job_id) DO NOTHING`, preventing duplicate notifications across worker crashes or retries. Transient delivery failures schedule exponential backoff up to `MAX_REMINDER_ATTEMPTS = 3` before escalating `requires_staff_intervention = true`.
- **Honest External Channel Boundaries**: `InAppNotificationChannel` persists genuine in-app inbox notifications (`delivery_status = 'in_app_persisted'`). `StubExternalChannelAdapter` records `external_not_sent` unless real sanctioned credentials exist — SMS/WhatsApp delivery is never fabricated.
