# CareLoop AI — Cloud Deployment Runbook (Approval Gate Ready)

> **DO NOT EXECUTE** hosted migrations, Render environment changes, or remote pushes until the project owner explicitly approves deployment.

- **Target Cloud Supabase Project:** `yoiuazoqofwsgnfieefr` (currently at migrations `001`–`008`)
- **Target Hosted Frontend:** `https://careloop-ai-frontend.onrender.com`
- **Target Hosted Backend:** `https://careloop-ai-api.onrender.com`
- **Preserved Fallback:** Frozen Round 2 release (`release/codered-round2`, tag `codered26-round2-mvp`) remains untouched as instant rollback target.

---

## 1. Pre-Deployment Backup & Safety Verification

1. **Verify Target Database Identity:** Confirm `%LOCALAPPDATA%\CareLoop-cloud.env` points exclusively to `yoiuazoqofwsgnfieefr` (never the local dev DB).
2. **Logical Backup Before Migration:** Take a schema + data backup of `yoiuazoqofwsgnfieefr` using Supabase Dashboard manual backup (if on Pro) or `pg_dump --format=custom --no-owner --no-acl` against the Session Pooler DSN into `%LOCALAPPDATA%\CareLoop\backups\pre_phase10_yoiuazoqofwsgnfieefr.dump`.
3. **Record Pre-Migration Row Counts:** Capture counts for `patients`, `appointments`, `handoff_tickets`, `patient_followups`, and `staff_profiles` to verify zero data loss post-migration.

---

## 2. Exact Cloud Database Migration Order (`009`–`015`)

All 7 migrations are **strictly additive** (no table drops, no destructive column removals, no truncation of existing appointments or operations):

1. `supabase/migrations/009_appointment_modifications.sql` — appointment reschedule/cancel versioning, `appointment_modification_events`, extended `verified_actions` CHECK constraints (preserves all `001`–`008` values).
2. `supabase/migrations/010_lab_report_status.sql` — `lab_reports` & `lab_report_status_events` with RLS enabled and `anon`/`authenticated` grants revoked.
3. `supabase/migrations/011_handoffs_callbacks_routing.sql` — `callback_requests` & `callback_request_events` with RLS + revoked grants.
4. `supabase/migrations/012_staff_ops_and_versioned_kb.sql` — `hospital_knowledge_revisions` & `hospital_knowledge_audit_events` with RLS + revoked grants.
5. `supabase/migrations/013_operational_analytics.sql` — read-optimized indexes and analytics views/events with RLS + revoked grants.
6. `supabase/migrations/014_quality_evaluation.sql` — `quality_evaluation_runs`, `quality_evaluation_results`, `quality_evaluation_reviews` with RLS + revoked grants.
7. `supabase/migrations/015_email_notifications.sql` — `patient_notification_preferences` email opt-in columns, `email_notification_jobs`, `email_notification_attempts` with RLS enabled and `anon`/`authenticated` grants revoked.

### Post-Migration Verification Queries
- Confirm `relrowsecurity = true` on all new tables (`009`–`015`).
- Confirm `0` table grants to `anon` or `authenticated` on all new operational tables.
- Confirm existing `appointments`, `patients`, `staff_profiles`, and `handoff_tickets` counts are unchanged.

---

## 3. Exact Hosted Environment Variable Checklist

### Backend (`careloop-ai-api` on Render — Server-Side Only)
- `APP_ENV=production`
- `CORS_ORIGINS=https://careloop-ai-frontend.onrender.com`
- `DATABASE_URL=<yoiuazoqofwsgnfieefr session pooler TLS DSN>`
- `DB_SSLMODE=require`
- `SUPABASE_URL=https://yoiuazoqofwsgnfieefr.supabase.co`
- `SUPABASE_ANON_KEY=<cloud anon key>`
- `OPENAI_API_KEY=<server key>` / `OPENAI_MODEL=gpt-5-nano` / `PRIMARY_NLU_PROVIDER=openai`
- `GEMINI_API_KEY=<optional fallback>`
- `SMALLEST_API_KEY=<server key>` / `SMALLEST_TTS_MODEL=lightning-v3.1` / `SMALLEST_STT_MODEL=pulse`
- `PORTAL_BASE_URL=https://careloop-ai-frontend.onrender.com` (HTTPS strictly enforced in production)
- `EMAIL_PROVIDER=brevo`
- `EMAIL_ENABLED=true`
- `BREVO_API_KEY=<restricted transactional Brevo key>`
- `EMAIL_FROM_ADDRESS=<verified Brevo sender>`
- `EMAIL_FROM_NAME=CareLoop AI Hospital Desk`
- `EMAIL_TEST_MODE=true` (keep active for hackathon demo!)
- `EMAIL_ALLOWED_RECIPIENTS=<team-owned demo inbox(es)>`
- `WORKER_CRON_SECRET=<32+ char random secret>` (for `X-CareLoop-Cron-Secret` header only)
- `RECOVERY_WORKER_EMBEDDED_ENABLED=false` (driven by cloud scheduler)

### Frontend (`careloop-ai-frontend` on Render — Public Safe Only)
- `VITE_API_BASE_URL=https://careloop-ai-api.onrender.com/api/v1`
- `VITE_SUPABASE_URL=https://yoiuazoqofwsgnfieefr.supabase.co`
- `VITE_SUPABASE_ANON_KEY=<cloud anon key>`
- **NEVER** set `BREVO_API_KEY`, `OPENAI_API_KEY`, `SMALLEST_API_KEY`, `DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, or `WORKER_CRON_SECRET` in frontend variables.

---

## 4. Rollback & Forward-Fix Strategy

- **Application Rollback (Instant):** Switch Render frontend & backend back to frozen branch `release/codered-round2` (`51c8893` / tag `codered26-round2-mvp`). Because migrations `009`–`015` are strictly additive, Round 2 code remains schema-compatible without needing destructive DB rollbacks.
- **Database Forward-Fix:** Never `DROP TABLE` on live data; apply targeted additive fixes or restore from `pre_phase10_yoiuazoqofwsgnfieefr.dump` only in an emergency.

---

## 5. Post-Deployment Smoke Tests

1. `GET https://careloop-ai-api.onrender.com/api/v1/health` → `200 OK` (`db_connected: true`).
2. `POST https://careloop-ai-api.onrender.com/api/v1/internal/worker/sweep` without header → `401`; with `X-CareLoop-Cron-Secret` → `200 OK`.
3. Staff login (`husen.demo@careloop.local`) → verify Operations Overview, Integrations Status, and Notifications tab (masked recipients, zero secrets).
4. Synthetic patient registration + email preference save + verified booking → confirm `provider_accepted` in Staff Notifications tab and inbox receipt.
