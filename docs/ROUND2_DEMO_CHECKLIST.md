# CareLoop AI — Round 2 Demonstration Checklist

**Target Track:** CODERED 2026 — Cassette Labs (Team Crimson Codex)
**Supported Languages:** English (`en-IN`), Hindi (`hi-IN`), Kannada (`kn-IN`) — synthetic data only.

---

## Pre-Demo Verification
1. Start FastAPI backend (`http://127.0.0.1:8000`) and Vite frontend (`http://127.0.0.1:5173`).
2. Confirm top-right health pill reads `API: ok · DB: Connected`.
3. Open **Voice Diagnostics** in the Patient Portal to display live `performance.now()` timings (`Mic Startup`, `First Interim`, `Final Result`, `End-of-Speech Wait`, `Backend Turn`, `TTS Startup`, `Total Turn`).

---

## Reproducible Demonstration Scenarios

1. **Successful English Voice-Assisted Appointment Booking (`en-IN`)**:
   - Click **Book Appointment** → **Grant Synthetic Consent** (or click **Start Conversation** in Smart Conversation Mode after consent).
   - Dictate `"My name is Arjun Demo"`, `"Fifteenth June two thousand two"` (verifies `15-06-2002` `DD-MM-YYYY`), and bare digits `"Nine nine zero zero zero zero seven seven two two"` (`9900007722`).
   - Use **Send Now** or allow adaptive grace submit, then click **Confirm Synthetic Registration** (never voice-bypassable).
   - Speak `"Cardiology tomorrow"` (if `tomorrow` has `0` slots, CareLoop reports the exact date status and proactively offers the next open `Cardiology` slots from PostgreSQL), select an `IST` slot, click **Confirm Appointment**, and show `status=verified` receipt.

2. **Hindi & Hinglish Conversation (`hi-IN`)**:
   - Start fresh session (**Clear Tab Session**), switch selector to **हिन्दी · hi-IN**, say `"हाँ मैं सहमत हूँ"`, `"मेरा नाम अर्जुन डेमो है 15-06-2002 9900007722"` (or `"mera naam Arjun Demo hai"`), verify Hindi guidance & `DD-MM-YYYY`. If OS lacks a native `hi*` TTS voice, point out the honest localized notice (no English-voice spoofing).

3. **Kannada Conversation (`kn-IN`)**:
   - Switch to **ಕನ್ನಡ · kn-IN**, grant consent (`"ಹೌದು ನಾನು ಒಪ್ಪುತ್ತೇನೆ"`), register (`"ನನ್ನ ಹೆಸರು ಅರ್ಜುನ್ ಡೆಮೋ 15-06-2002 9900007723"`), ask `"ಕಾರ್ಡಿಯಾಲಜಿ ವಿಭಾಗ ಬೇಕು"`, and verify open PostgreSQL slots.

4. **Language Switching With Session Preservation (plus `ur-IN` Legacy Fallback Check)**:
   - Collect consent + name in `hi-IN`, switch selector to `kn-IN`, submit DOB `15-06-2002`, and show `full_name` and `consent_status` remain preserved cleanly in Recovery Ledger / UI without data loss. Legacy `ur-IN` API payloads fall back to `en-IN` safely without HTTP 422.

5. **Controlled Booking Uncertainty & Reconciliation (`HTTP 202 recovery_pending`)**:
   - Trigger lost-response simulation via `tests/integration/test_day2_phase4b2_controlled_failures_live.py` or `BookingTestHooks` (`inject_lost_response`), verify UI blocks duplicate bookings and **Check Operation Status** reconciles `operation_id` to exact single row verification.

6. **Duplicate Booking Prevention**:
   - Submit repeated confirmation (`Idempotency-Key` replay / concurrent double-click guard / PostgreSQL `uq_active_schedule_slot` + `excl_patient_overlapping_appointment`) — verified `1` appointment row only.

7. **Simulated Clinical Emergency & Persistent `112` Safety Lock**:
   - Enter/speak `"I have severe chest pain"` (or Hindi `"मुझे सीने में दर्द है"`, Kannada `"ನನಗೆ ಎದೆ ನೋವು ಇದೆ"`).
   - Verify immediate **112** Emergency Guidance Banner, persistent `ESCALATED` lock blocking further bookings while keeping existing confirmed appointments intact, and read-only reconciliation still accessible.

8. **Gemini Quota Exhaustion & Deterministic Fallback**:
   - With Gemini unavailable or throttled (`429` cooldown circuit breaker), verify administrative prompts (`"Cardiology tomorrow"`, registration, `"Repeat"`, slot booking) complete cleanly via `not_invoked_deterministic_route` / deterministic fallback without failing the patient journey.
