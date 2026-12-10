# CareLoop AI — Known Manual Acceptance Defects (Round 2 Release)

This document faithfully records confirmed manual acceptance findings and uncompleted manual verifications reserved for the **official 24-hour CODERED 2026 sprint** ([HACKATHON_24HR_BACKLOG.md](./HACKATHON_24HR_BACKLOG.md)). Non-critical items were intentionally frozen rather than redesigned before Round 2 evaluation.

---

### 1. Family registration rejects some valid bare 10-digit phone numbers
- **Observed behavior:** During manual family-member intake, entering a bare 10-digit phone number (without explicit `"mobile"`/`"phone"` prefix cues) is occasionally rejected, whereas explicit phrases like `"phone 9900007722"` succeed.
- **Expected behavior:** When active `REGISTRATION` / missing `phone` context expects a mobile number, valid Indian 10-digit bare numbers (`[6-9]\d{9}`) must normalize consistently whether entered for caller or family member.
- **Severity:** **P0 / High (Intake Blocker)**
- **Reproduction steps:** Switch context to a new family member -> provide name and DOB -> send bare `"9876543210"` -> observe validation failure or prompt loop.
- **Current workaround:** Prepend `"phone "` (e.g. `"phone 9876543210"`) or submit via the structured `Mobile Number` form field.
- **Proposed sprint correction:** Align `conversation_service.py` post-context-switch `expected_field` tracking and `demographic_parser.py` bare-phone extraction under family context.
- **Required acceptance tests:** Integration & unit tests submitting bare 10-digit numbers across English, Hindi, and Kannada family contexts.

### 2. Compound-sentence name extraction retains conversational connector words
- **Observed behavior:** Phrases such as `"Register for my mother Meera and my..."` can leave `"and my"` or `"and her"` inside `full_name`.
- **Expected behavior:** Stop-phrase stripping cleanly trims relationship/conjunction phrases (`"and my"`, `"and her"`, `"and his"`, `"for my"`) before validating/storing `full_name`.
- **Severity:** **P0 / High (Data Quality)**
- **Reproduction steps:** Enter multi-clause registration sentence mentioning two people or `"and my"` in free-text chat during registration.
- **Current workaround:** Enter only the single patient's full name in chat or use the guided `Full Name` input field.
- **Proposed sprint correction:** Add multi-language boundary stop-word stripping in `demographic_parser.py` and reject leftover connector phrases.
- **Required acceptance tests:** Multilingual unit regression suite with compound family utterances.

### 3. Microphone is muted during protected confirmation without convenient voice correction
- **Observed behavior:** When `WAITING_FOR_CONFIRMATION` activates, the microphone pauses automatically for safety and the patient cannot speak `"edit details"` or `"change date"` directly via mic.
- **Expected behavior:** Spoken commitment/confirmation buttons remain strictly click-gated, while offering an optional clear UI/voice escape action (`Edit Details`) without silent submission.
- **Severity:** **P1 / Medium (Voice UX)**
- **Reproduction steps:** Use Voice/Hands-Free mode to reach Registration or Booking Summary -> mic stops and disables until button click.
- **Current workaround:** Tap the localized **Edit Details** / **Reject** button directly to return to voice/text editing.
- **Proposed sprint correction:** Allow safe non-committing **"Request Edit"** voice/quick-control flow that strictly only cancels confirmation (never confirms) in `VoiceControlsBar.tsx` / `StageActionPanel.tsx`.
- **Required acceptance tests:** Frontend voice state machine test proving mic edit request only cancels, never confirms.

### 4. Some post-booking registration requests produce HTTP 409 `slot_already_booked`
- **Observed behavior:** Triggering certain follow-on registration/intake paths right after booking can hit `HTTP 409 slot_already_booked` if old `schedule_slot_id` or stale operation context lingers.
- **Expected behavior:** Post-booking intake or context reset must clear consumed `schedule_slot_id` and old slot proposals cleanly so no stale slot is re-proposed.
- **Severity:** **P0 / High (Workflow Blocker)**
- **Reproduction steps:** Complete verified booking -> trigger subsequent post-booking turn in the same session before explicitly clicking **Book Another for Myself**.
- **Current workaround:** Use the **Book Another for Myself** or **Switch Patient / Returning** controls in `PatientLifecyclePanel` (which explicitly clear `schedule_slot_id` and `bookingResult`), or start a new session.
- **Proposed sprint correction:** Audit all `BOOKED` -> next-turn transitions in `conversation_service.py` to strip consumed `schedule_slot_id` automatically before routing.
- **Required acceptance tests:** End-to-end sequential booking test without manual UI switch button.

### 5. Intermittent HTTP 503 observed during family registration
- **Observed behavior:** Occasional `HTTP 503` occurred during manual family registration; exact root cause (pool connection transient vs external NLU timeout) remains unconfirmed.
- **Expected behavior:** Registration turns use deterministic local extraction and pool retries safely without intermittent `503`.
- **Severity:** **P0 / High (Reliability)**
- **Reproduction steps:** Rapidly switch family contexts and submit family registration turns under remote pooler latency.
- **Current workaround:** Retry turn using the UI **Try Again** button (preserves `Idempotency-Key`).
- **Proposed sprint correction:** Instrument `family` registration trace timing, add connection-pool retry on transient TLS EOF, and enforce bounded non-blocking handling.
- **Required acceptance tests:** Stress test of 20 sequential family switches/registrations with request logging.

### 6. Staff appointment `View` button appears unresponsive during manual testing
- **Observed behavior:** Clicking **View** on rows in `/staff` -> Appointments tab was reported unresponsive in manual exploratory testing (potentially scrolled out of viewport or obscured below table).
- **Expected behavior:** Clicking **View** reliably displays/scrolls to or opens a modal with full appointment details, consultation completion, returning pass issuance, and follow-up controls.
- **Severity:** **P0 / High (Staff Usability)**
- **Reproduction steps:** Sign into `/staff` -> Appointments -> click **View** on a table row when table is tall.
- **Current workaround:** Scroll down below the appointments table where `.stage-box.receipt-verified` currently renders inline.
- **Proposed sprint correction:** Convert selected appointment inspection into a clean drawer/modal or auto-scroll into view with focus management in `StaffDashboardPage.tsx`.
- **Required acceptance tests:** Rendered Chromium QA test clicking **View** and verifying visible detail drawer within viewport.

### 7. Family demographic prompts sometimes refer to the caller instead of active family patient
- **Observed behavior:** Certain default registration prompt templates still use second-person phrasing (`"your full name"`) instead of third-person relationship phrasing (`"your mother's full name"`).
- **Expected behavior:** Prompts dynamically reflect `active_context.relationship` in EN/HI/KN whenever assisting a family member.
- **Severity:** **P1 / Medium (Conversational Clarity)**
- **Reproduction steps:** Switch context to `mother` -> submit partial/missing field turn -> inspect prompt wording.
- **Current workaround:** Check active patient indicator pill (`Currently assisting: Mother`) above form.
- **Proposed sprint correction:** Pass `active_context.relationship` into `_format_patient_registration_prompt` across EN/HI/KN templates.
- **Required acceptance tests:** Unit + integration assertions on localized relationship-aware registration prompts.

### 8. Administrative handoff continuation and resolution require additional verification
- **Observed behavior:** Automated concurrency/ack/resolve tests pass, but interactive end-to-end manual continuation from patient escalation -> staff resolution -> patient portal status synchronization needs deeper manual walkthroughs.
- **Expected behavior:** Seamless end-to-end handoff ticket lifecycle visible coherently on both Staff Dashboard and Patient Request Journey timeline.
- **Severity:** **P0 / P1 (Operational Continuity)**
- **Reproduction steps:** Escalate unclear turn -> resolve on `/staff` -> reload/poll Patient Portal Request Journey.
- **Current workaround:** Use explicit **Refresh Status** / **Recover Session** in Patient Portal.
- **Proposed sprint correction:** Run structured dual-tab Playwright + human QA across Patient + Staff handoff resolution.
- **Required acceptance tests:** End-to-end browser QA syncing patient journey after staff ticket resolution.

### 9. Some UI-triggered conversation replies lack clear action-history entries
- **Observed behavior:** Quick UI actions (like post-booking continuation triggers or inbox clicks) do not always emit unified structured audit/chat history markers.
- **Expected behavior:** Every patient-facing action produces consistent transcript & timeline events without losing turn context.
- **Severity:** **P2 / Low (Observability UX)**
- **Reproduction steps:** Trigger lifecycle panel quick buttons repeatedly and inspect `RequestJourneyTimeline` + chat log.
- **Current workaround:** Inspect `RequestJourneyTimeline` checkpoints and backend `audit_events`.
- **Proposed sprint correction:** Standardize client-side transcript/ledger event emission for lifecycle panel actions.
- **Required acceptance tests:** Frontend timeline unit test covering lifecycle action transitions.

### 10. Follow-up reminder generation and rebooking lack completed personal manual acceptance
- **Observed behavior:** Automated PostgreSQL integration tests pass (`test_day36_followup_and_reminders_live.py`), but end-to-end human interactive acceptance (UI completion -> follow-up -> reminder trigger -> inbox -> one-click rebooking) has not been signed off manually by a human operator.
- **Expected behavior:** Complete human interactive sign-off across EN/HI/KN follow-up lifecycle.
- **Severity:** **P1 / High (Sprint Verification)**
- **Reproduction steps:** Exercise Scenario I in [DEMO_SCENARIOS.md](./DEMO_SCENARIOS.md) manually end-to-end.
- **Current workaround:** Demonstrated via verified automated live integration suite and `/staff` UI workflow.
- **Proposed sprint correction:** Execute full manual staff+patient follow-up walkthrough early in the 24-hour sprint.
- **Required acceptance tests:** Signed manual QA checklist in `DAY3_6_ACCEPTANCE_TESTS.md`.

### 11. Physical microphone accuracy, speaker playback, interruption handling & acoustic latency unverified
- **Observed behavior:** Headless browser checks cannot test real microphone acoustic capture, Smallest.ai speaker audio clarity, room barge-in (`Interrupt & Speak`), or real hardware STT latency.
- **Expected behavior:** Live human speech test across noisy/normal laptop hardware in English, Hindi, and Kannada meets acceptable conversational latency and accuracy.
- **Severity:** **P1 / High (Hardware Acceptance)**
- **Reproduction steps:** Run physical laptop checklist in [MANUAL_VOICE_ACCEPTANCE.md](./MANUAL_VOICE_ACCEPTANCE.md).
- **Current workaround:** Demo reliably with typed text / structured forms alongside live neural TTS playback check when audio is verified on demo hardware.
- **Proposed sprint correction:** Dedicate live room hardware calibration and tune Smart Conversation silence thresholds during sprint.
- **Required acceptance tests:** Completed human hardware acceptance sign-off sheet.

### 12. External SMS, WhatsApp, and Email notification delivery not implemented
- **Observed behavior:** `StubExternalChannelAdapter` strictly records `external_not_sent`; only durable in-app notifications (`patient_notifications`) are active.
- **Expected behavior:** Optional integration with sanctioned gateway credentials (explicitly out-of-scope for unapproved/unpaid Round 2 demo).
- **Severity:** **P2 / Informational Boundary**
- **Reproduction steps:** Inspect `notification_service.py` (`StubExternalChannelAdapter`).
- **Current workaround:** Use persistent in-app Follow-Up & Reminder Inbox in `PatientLifecyclePanel`.
- **Proposed sprint correction:** Add optional webhook/Twilio adapter strictly if approved and within hackathon scope; keep consent gate & privacy-preserving payloads mandatory.
- **Required acceptance tests:** Provider-sandboxed dispatch unit tests preserving `external_not_sent` fallback.
