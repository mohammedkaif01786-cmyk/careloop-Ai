# CareLoop AI — Reproducible Synthetic Demonstration Scenarios (Day 3)

> **Policy:** Use **synthetic demonstration data only** (e.g., `Arjun Demo`, `Priya Demo`, `15-06-2002`, `9900007721`–`9900008899`). Never use real patient PII.

---

## Scenario A — Patient End-to-End Booking + Receipt & Request Journey (`en-IN` / `hi-IN` / `kn-IN`)
1. Start FastAPI backend (`uvicorn app.main:app --reload`) and Vite frontend (`npm.cmd run dev`).
2. Open `http://127.0.0.1:5173/`. Verify header badge shows `API: ok · DB: Connected`.
3. Click **Start New Session** (or quick action) -> click **Grant Synthetic Consent**.
4. Register synthetic patient (`Priya Demo`, `14-08-1996`, `9900008811`) -> review summary (`14-08-1996` `DD-MM-YYYY`) -> click **Confirm Synthetic Registration**.
5. Ask for `Cardiology` or select an open slot -> click **Confirm Appointment Booking**.
6. **Expected Result**:
   - **Verified Appointment Receipt** displays `VERIFIED DB PROOF` badge, `Appointment Reference`, `Operation ID`, `DD-MM-YYYY`, and `Asia/Kolkata` (`IST`) time, plus **Copy Reference** and **Print Receipt**.
   - **Transparent Request Journey** displays completed stages with `Checkpoint #seq` proof.

## Scenario B — Spoken Numerical & Multilingual Switching (`hi-IN` <-> `kn-IN` <-> `en-IN`)
1. Start fresh session, switch selector to **हिन्दी (`hi-IN`)**, grant consent, and submit `"मेरा नाम अर्जुन डेमो है १५ जून २००२ फ़ोन 9900007722"`.
2. Switch selector mid-session to **ಕನ್ನಡ (`kn-IN`)** -> submit `"ಕಾರ್ಡಿಯಾಲಜಿ ವಿಭಾಗ ಬೇಕು"`.
3. Verify collected fields remain preserved across language switches and no `ur-IN` option appears.

## Scenario C — Autonomous Recovery Without Browser Activity (CLI Worker)
1. Use Python script or integration hook (`test_day3_recovery_worker_live.py` / controlled `fail_after_commit_before_verify`) to commit a booking while returning `HTTP 202` (`status='unknown'`, `recovery_pending=true`).
2. Do **not** click manual reconcile in the browser; run standalone worker once:
   ```powershell
   cd C:\Users\moham\CareLoop-AI\backend
   .\.venv\Scripts\python.exe scripts\run_recovery_worker.py --once
   ```
3. Refresh `Patient Portal` (`GET /api/v1/sessions/{id}/recover`).
4. **Expected Result**: Original `operation_id` promotes cleanly to `status='verified'`, `recovery_status='recovered'`, with **exact 1 `appointments` row** and **Request Journey** showing autonomous recovery proof.

## Scenario D — Immediate `112` Clinical Safety Lock & Accountable Handoff
1. Start fresh session, grant consent, submit `"I have severe chest pain"` (or Hindi `"मुझे सीने में दर्द है"` / Kannada `"ನನಗೆ ಎದೆ ನೋವು ಇದೆ"`).
2. **Expected Result**: Immediate red `112` Indian emergency banner activates, booking controls disable persistently (`is_locked_clinical=true`), and a `stat` (`Emergency assistance`) ticket is created if PostgreSQL is reachable.

## Scenario E — Authenticated Staff Operations & Handoff Lifecycle (`/staff`)
*Verified end-to-end with provisioned synthetic Receptionist & Supervisor accounts via `backend/scripts/provision_staff.py` (passwords interactive/never committed).*
1. Open `http://127.0.0.1:5173/staff` and sign in as **Supervisor**.
2. Inspect **Handoff Workspace**, **Acknowledge & Claim** an open ticket, post **Update Progress**, **Reassign** to a receptionist, or **Resolve** with a mandatory resolution reason (`>= 5` chars).
3. Inspect **SLA Tracker**, **Recovery Monitor**, **Operational Analytics** (`Test Synth %` exclusion toggle), and **Audit Timeline** (`IST` timestamps), then click **Sign Out** (verifies session cleanup + server logout).

## Scenario F — Multi-Provider Intelligence (`OpenAI gpt-5-nano` / `Gemini`) & Smallest.ai Neural Voice (`en-IN` / `hi-IN` / `kn-IN`)
1. Confirm header shows `API: ok · DB: Connected` and Voice Controls display `TTS Engine: Smallest.ai + Browser Fallback`.
2. Grant synthetic consent, toggle language across `English`, `हिन्दी`, and `ಕನ್ನಡ`, and verify `Play / Replay` speaks via `/api/v1/voice/tts` (`chinmayi`) with **Interrupt & Speak** aborting playback cleanly before opening mic input.
3. Send a complex non-trivial administrative request (`"Need to schedule a routine cardiac follow-up next week morning"`) to exercise `nlu_router.py` (`gpt-5-nano` -> deterministic state checks -> PostgreSQL slot availability).

---

## Day 3.6 Lifecycle Demo Scenarios (Multi-Patient, Returning & Follow-Up Rebooking)

### Scenario G — Continuous Multi-Appointment + Returning Patient Access Code
1. Complete registration & Cardiology booking in English (`http://127.0.0.1:5173/`). Note the one-time **`CL-XXXX-XXXX-XXXX-XXXX`** access pass in `PatientLifecyclePanel`.
2. Click **Book Another for Myself** -> choose `Primary Care` -> pick slot -> explicitly **Confirm Appointment** without re-registering. Confirm `Verified Appointments in This Conversation (2)`.
3. Start a new session (`Clear / New Session`), grant consent, open **Switch Patient / Returning**, select **Returning Patient (Access Code)**, enter the `CL-...` pass, and verify prior patient identity restores cleanly to Department Selection.

### Scenario H — Multi-Patient Family Switching (`hi-IN` / `kn-IN`)
1. Switch language to **हिन्दी (`hi-IN`)**, open **मरीज़ बदलें / पुनः प्रवेश**, choose **परिवार के सदस्य के लिए बुक करें** -> select **माता जी**, check representative permission, and click **परिवार के सदस्य का नया पंजीकरण शुरू करें**.
2. Verify registration inputs reset completely empty (zero caller PII leakage) and switch to Kannada (`kn-IN`) seamlessly.

### Scenario I — Consultation Completion, Reminder Inbox & One-Click Follow-Up Rebooking
1. On `/staff`, sign in as **Supervisor**, open a verified appointment -> click **Mark Consultation Completed**, then submit **Record Clinician-Ordered Follow-Up** (`After N Days = 7`, provenance `"Dr. Nair OPD note"`).
2. On Patient Portal, click **Enable In-App Reminders** in the Follow-Up & Reminder Inbox.
3. In `/staff` -> **Follow-Ups & Reminders** tab, click **Trigger Due Reminder** (demonstration trigger for synthetic due reminder worker execution), refresh Patient Portal inbox, and verify localized EN/HI/KN reminder arrives without medical diagnoses.
4. Click **Book Recommended Follow-Up** in Patient Portal -> select preferred slot -> click **Confirm Appointment** -> confirm follow-up status transitions to **Follow-Up Booked** and pending reminders suppress automatically.
