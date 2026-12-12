# CareLoop AI — Final Release & Physical Acceptance Checklist

## 1. Automated Pre-Release Gates (Observed PASS on `feature/frontdesk-alignment-v2`)
- [x] Backend unit tests: **91 passed**, 0 failed
- [x] Frontend regression tests: **39 passed**, 0 failed
- [x] TypeScript validation (`tsc --noEmit`): **PASS**
- [x] Vite production build (`npm run build`): **PASS**
- [x] Frontend bundle secret scan (`DIST_SECRET_HITS=0`): **PASS**
- [x] Isolated PostgreSQL 17.12 integration suite (Phases 3–10): **11 passed**, 0 failed
- [x] Live Brevo transactional email acceptance (Stage 1 + Stage 2): **Owner-confirmed Gmail receipt** (10 distinct Brevo `messageId`s)
- [x] Root `.env`, local dev DB, cloud Supabase (`yoiuazoqofwsgnfieefr`), frozen Round 2 release (`release/codered-round2` / `codered26-round2-mvp`), and Render deployment preserved untouched

---

## 2. Deployment Approval Gate (Requires Explicit Owner Approval)
- [ ] Backup cloud Supabase `yoiuazoqofwsgnfieefr` before applying migrations
- [ ] Apply additive migrations `009`–`015` to `yoiuazoqofwsgnfieefr` in order
- [ ] Verify RLS enabled & `anon`/`authenticated` grants revoked on all new tables
- [ ] Configure Render backend environment variables (`PORTAL_BASE_URL` HTTPS, Brevo server-side vars, `EMAIL_TEST_MODE=true`, `EMAIL_ALLOWED_RECIPIENTS`, `WORKER_CRON_SECRET`)
- [ ] Push `feature/frontdesk-alignment-v2` (or merge approved release branch) and deploy frontend + backend on Render
- [ ] Activate cloud scheduler (`docs/CLOUD_SCHEDULER_SETUP.md`) and confirm `200 OK` on `/api/v1/internal/worker/health`

---

## 3. Physical Desktop & Mobile Post-Deployment Acceptance Checklist (Manual)
- [ ] **Desktop Chrome / Edge:** English, Hindi, and Kannada voice intake, editable transcript preview, explicit booking confirmation, and verified receipt.
- [ ] **Android Chrome Mobile STT:** Microphone activation, single-utterance `continuous=false` capture, Smallest.ai Pulse fallback notice & consent, Manual Voice + Hands-Free modes.
- [ ] **Live Transactional Email:** Patient saves optional email in `#email-preferences`, books appointment, receives responsive `[CareLoop AI Demo]` email, and clicks unsubscribe/withdraw to suppress pending reminders.
- [ ] **Clinical Safety:** Spoken/typed English & Hindi emergency phrases trigger immediate India `112` guidance and lock booking mutations.
- [ ] **Staff Operations Console:** Sign in as `husen.demo@careloop.local`, inspect Overview, Handoffs, Callbacks, Lab Reports, Knowledge Base, Analytics, Quality Evaluation, Integrations Status, and **Notifications** tab (masked recipients, Brevo `messageId`, zero secrets).
