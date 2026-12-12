# CareLoop AI — Cloud Scheduler Setup Guide

This guide configures automated, laptop-independent execution of CareLoop AI's bounded worker sweep (`POST /api/v1/internal/worker/sweep`), covering autonomous recovery, SLA overdue escalation, 7-day crash-recovery email reconciliation, and due transactional email/reminder dispatch.

> **Status:** Local endpoint implemented and verified against isolated PostgreSQL 17.12 (`test_phase10_scheduler_unit.py` + `test_phase10_scheduler_pg_live.py`). **Not yet activated on hosted cloud.**

---

## 1. Implemented Worker Endpoint Security & Reliability

- **Sweep Endpoint:** `POST /api/v1/internal/worker/sweep`
- **Health Endpoint:** `GET /api/v1/internal/worker/health`
- **Authentication:** Constant-time `hmac.compare_digest` check on `X-CareLoop-Cron-Secret` header against `WORKER_CRON_SECRET`.
  - Fails closed (`503`) if `WORKER_CRON_SECRET` is unset or `< 16` chars.
  - Rejects (`400`) any credentials leaked into URL query parameters (`?secret=`, `?token=`, `?api_key=`).
  - Returns `401` on missing or mismatched header.
- **Concurrency & Locking:** Acquires PostgreSQL session advisory lock `pg_try_advisory_lock(842901)`. Overlapping triggers return `200` with `skipped_concurrent_run: true` instead of double-processing. Row-level operations additionally use `FOR UPDATE SKIP LOCKED`.
- **Bounded Execution:** `batch_size` capped at `1..25` per HTTP invocation.

---

## 2. Recommended Free-Tier Option A: Supabase `pg_cron` + `pg_net` (\$0/month)

1. In Supabase Dashboard (`yoiuazoqofwsgnfieefr`) → **Database → Extensions**, enable `pg_cron` and `pg_net`.
2. Store `WORKER_CRON_SECRET` in **Supabase Vault** (never hardcode in Git):
   ```sql
   SELECT vault.create_secret('<32-char-random-secret>', 'careloop_worker_cron_secret');
   ```
3. Schedule a 10-minute bounded sweep (keeps Render warm during active windows while staying well within Supabase 5 GB egress):
   ```sql
   SELECT cron.schedule(
     'careloop-worker-sweep-10m',
     '*/10 * * * *',
     $$
     SELECT net.http_post(
       url := 'https://careloop-ai-api.onrender.com/api/v1/internal/worker/sweep',
       headers := jsonb_build_object(
         'Content-Type', 'application/json',
         'X-CareLoop-Cron-Secret', (SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'careloop_worker_cron_secret' LIMIT 1)
       ),
       body := '{"batch_size": 15, "trigger_source": "supabase_pg_cron"}'::jsonb,
       timeout_milliseconds := 15000
     );
     $$
   );
   ```
4. Schedule a daily log-pruning job to protect the Supabase Free Tier 500 MB database limit:
   ```sql
   SELECT cron.schedule(
     'careloop-prune-cron-logs',
     '0 3 * * *',
     $$DELETE FROM cron.job_run_details WHERE end_time < now() - interval '7 days';$$
   );
   ```

---

## 3. Zero-DB-Config Alternative Option B: GitHub Actions Cron (\$0/month)

If Render free-tier cold starts exceed `pg_net`'s timeout, use a GitHub Actions workflow (`schedule: '*/10 * * * *'`) with `curl --max-time 60 --retry 1` and `WORKER_CRON_SECRET` stored in **GitHub Repository Secrets**.

---

## 4. Honest Free-Tier Limitations Disclosure

- **Render Free Web Services** spin down after **15 minutes** of no inbound HTTP traffic (~30–90s cold start) and share **750 free instance hours/month**.
- **Supabase Free Projects** pause after **7 days** of zero user/API activity (`pg_cron` alone does not prevent inactivity pause).
- For uninterrupted 24/7 hospital production SLA, upgrade Render backend to Starter (\$7/mo) and Supabase to Pro (\$25/mo).
