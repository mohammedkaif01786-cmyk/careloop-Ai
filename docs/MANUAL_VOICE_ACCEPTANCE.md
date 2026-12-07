# CareLoop AI — Physical Browser Acceptance Guide (Day 2)

Use **Google Chrome** or **Microsoft Edge** on Windows with an active microphone and speakers at:
- **Frontend**: `http://127.0.0.1:5173/`
- **Backend**: `http://127.0.0.1:8000/`

> Use **synthetic demonstration data only** (never real patient PII).

---

## 1. English End-to-End Voice-Assisted Booking (`en-IN`)

1. Open `http://127.0.0.1:5173/` and open **Voice Diagnostics** in the voice panel.
2. Click **Book Appointment** → click **Grant Synthetic Consent**.
3. Switch to **Smart Conversation** and click **Start Conversation**.
   - **Check**: `phases-not-supported` does **not** occur; state moves `STARTING` → `LISTENING`; **Mic Level** bar moves with speech.
4. Speak: `"My name is Arjun Demo"` → **Check**: interim text renders live, sent once after grace pause, receptionist asks `"Thank you. What is your date of birth?"`.
5. Speak: `"Fifteenth June two thousand two"` → **Check**: composer normalizes to `15-06-2002` (`DD-MM-YYYY`), receptionist asks for your 10-digit phone number.
6. Speak bare digits (without saying "my phone number is"): `"Nine nine zero zero zero zero seven seven two two"` → **Check**: composer shows `9900007722` (not English words) and raw recognition notice `"Recognized: ... → Normalized for review"`.
7. **Check Confirmation Guard**: When Registration Summary appears (`WAITING_FOR_CONFIRMATION`), voice listening stops automatically; DOB displays as `15-06-2002`. Try speaking `"Confirm"` — verify it cannot bypass click confirmation.
8. Click **Confirm Synthetic Registration** → **Check**: voice speaks follow-up department question and automatically resumes listening.
9. Speak `"Cardiology tomorrow"` → select an open PostgreSQL IST slot → click **Confirm Appointment**.
   - **Check**: Verified Appointment Receipt displays `DD-MM-YYYY` date, `IST` time, `Appointment Reference`, `Operation ID`, `status=verified`, and TTS announces confirmation cleanly without reading UUIDs.

## 2. Numerical Edge Cases & Manual Editing

- Test `"Double nine double zero double zero double seven double two"` → expects `9900007722`.
- Test incomplete `"Nine nine zero zero zero zero seven seven"` → expects notice `"I recognized 8 digits. Please provide all 10 digits..."` without auto-submitting.
- Test **Cancel Auto-Send & Edit** during countdown and **Interrupt & Speak** while TTS is speaking.

## 3. Hindi (`hi-IN`) & Kannada (`kn-IN`) Verification

1. Start a fresh session (**Clear Tab Session**), switch language selector to **हिन्दी · hi-IN**, grant consent, and test:
   - Administrative prompt: `"मुझे डॉक्टर से अपॉइंटमेंट लेना है"` → Hindi response.
   - Spoken digits: `"नौ नौ शून्य शून्य शून्य शून्य सात सात दो दो"` → `9900007722`.
   - Emergency phrase in a fresh session: `"मुझे सीने में दर्द है"` → Hindi `112` guidance + clinical lock.
   - Verify whether browser has native Hindi TTS installed (if absent, confirm CareLoop displays the honest missing-voice notice + localized text rather than speaking Hindi in an English voice).
2. Repeat with **ಕನ್ನಡ · kn-IN** (`"ನನಗೆ ವೈದ್ಯರ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬೇಕು"`, `"ಒಂಬತ್ತು ಒಂಬತ್ತು ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು ಏಳು ಎರಡು ಎರಡು"`, `"ನನಗೆ ಎದೆ ನೋವು ಇದೆ"`).

## 4. Safety, Recovery & Text Fallback

- Verify **Pause Conversation**, **End Conversation**, **Voice Replies: Off**, and manual text fallback.
- Refresh page mid-session → verify session recovery, `DD-MM-YYYY` display, and clinical lock persistence.
- Observe `Voice Diagnostics` (`Mic Startup`, `First Interim`, `Final Result`, `Backend Turn`) with real `performance.now()` timings.
