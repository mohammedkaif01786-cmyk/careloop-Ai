# CareLoop AI — Physical Browser Acceptance Guide (Round 2 MVP)

Use **Google Chrome** or **Microsoft Edge** on Windows with an active microphone and speakers at:
- **Frontend**: `http://127.0.0.1:5173/`
- **Backend**: `http://127.0.0.1:8000/`

> Use **synthetic demonstration data only** (never real patient PII). Live microphone and speaker checks remain **PENDING** until completed manually on physical hardware.

---

## 1. English End-to-End Voice-Assisted Booking (`en-IN`)

1. Open `http://127.0.0.1:5173/` and expand **Voice Diagnostics**.
2. Click **Book Appointment** → click **Grant Synthetic Consent**.
3. Switch to **Smart Conversation** and click **Start Conversation**.
   - **Check**: `phrases-not-supported` does **not** occur; state moves `STARTING` → `LISTENING`; **Mic Level** bar moves with speech.
4. Speak: `"My name is Arjun Demo"` → **Check**: adaptive grace auto-submits cleanly (or click **Send Now** for zero-wait submit).
5. Speak: `"Fifteenth June two thousand two"` → **Check**: composer normalizes to `15-06-2002` (`DD-MM-YYYY`), receptionist asks for your 10-digit synthetic mobile number.
6. Speak bare digits: `"Nine nine zero zero zero zero seven seven two two"` → **Check**: composer shows `9900007722` and normalization notice `"Recognized: ... → Normalized for review"`.
7. **Check Confirmation Guard**: When Registration Summary appears (`WAITING_FOR_CONFIRMATION`), voice listening stops automatically; DOB shows `15-06-2002`. Try speaking `"Confirm"` — verify it cannot bypass click confirmation.
8. Click **Confirm Synthetic Registration** → **Check**: voice speaks follow-up department question and automatically resumes listening.
9. Speak `"Cardiology tomorrow"` → select an open PostgreSQL IST slot (or verify proactive upcoming-slot notice if tomorrow has 0 open slots) → click **Confirm Appointment**.
   - **Check**: Verified Appointment Receipt displays `DD-MM-YYYY` date, `IST` time, `Appointment Reference`, `Operation ID`, `status=verified`, and TTS announces confirmation cleanly without reading UUIDs.

## 2. Numerical Edge Cases, Controls & Repeat Help

- Test `"Double nine double zero double zero double seven double two"` → expects `9900007722`.
- Test incomplete `"Nine nine zero zero zero zero seven seven"` → expects notice `"I recognized 8 digits. Please provide all 10 digits..."` without auto-submitting.
- Test **Send Now** and **Cancel Auto-Send & Edit** during finalizing countdown, **Interrupt & Speak** while TTS speaks, and speaking `"Repeat"` to replay the current stage guidance without invoking Gemini.

## 3. Hindi (`hi-IN`) & Kannada (`kn-IN`) Verification

1. Verify language selector lists **strictly three languages**: `English (India) · en-IN`, `हिन्दी · hi-IN`, and `ಕನ್ನಡ · kn-IN` (no `ur-IN`).
2. Start a fresh session (**Clear Tab Session**), select **हिन्दी · hi-IN**, grant consent, and test:
   - `"मुझे डॉक्टर से अपॉइंटमेंट लेना है"` → Hindi response.
   - `"नौ नौ शून्य शून्य शून्य शून्य सात सात दो दो"` → `9900007722`.
   - Switch selector mid-session to **ಕನ್ನಡ · kn-IN** → verify collected fields stay intact (`"ನನ್ನ ಹುಟ್ಟಿದ ದಿನಾಂಕ 15-06-2002"`, `"ಒಂಬತ್ತು ಒಂಬತ್ತು ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು ಏಳು ಎರಡು ಎರಡು"`).
   - Check native TTS availability (if OS lacks `hi*` or `kn*` voice, confirm CareLoop shows the localized missing-voice notice rather than speaking English-accented non-English text).

## 4. Safety, Recovery & Diagnostics

- Test fresh session emergency (`"मुझे सीने में दर्द है"` / `"ನನಗೆ ಎದೆ ನೋವು ಇದೆ"` / `"I have severe chest pain"`) → `112` Emergency Guidance Banner + persistent lock.
- Refresh page mid-session → verify session recovery, `DD-MM-YYYY` display, and clinical lock persistence.
- Inspect `Voice Diagnostics` (`Mic Startup`, `First Interim`, `Final Result`, `End-of-Speech Wait`, `Backend Turn`, `TTS Startup`, `Total Turn`) confirming real `performance.now()` values and `—` for unobserved stages.
- Inspect Day 3 **Transparent Request Journey**, **Verified Appointment Receipt** (`VERIFIED DB PROOF` vs `NOT YET VERIFIED`, Print Receipt, Copy Reference), and responsive rendering across `360px`, `768px`, `1280px`, and `1440px` viewports (**PENDING** live Chrome DevTools inspection).

## 5. Staff Portal Live Sign-In Acceptance (`PENDING` External Key Setup)

- Once `SUPABASE_ANON_KEY` (and `SUPABASE_SERVICE_ROLE_KEY` for CLI provisioning) are populated in `.env` and synthetic Receptionist/Supervisor accounts are created via `backend/scripts/provision_staff.py`, open `http://127.0.0.1:5173/staff`, verify real Supabase login, Handoff acknowledgement/claim/resolution, SLA escalation visibility, Operational Analytics filtering, and Sign Out cleanup.
