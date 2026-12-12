# CareLoop AI — Cloud Scheduler Preflight Plan (Automated Recovery & Reminder Processing)

This document defines the free/low-cost cloud scheduling architecture for running CareLoop AI's autonomous recovery sweeps, SLA overdue checks, crash-recovery email reconciliation, and scheduled reminder/email dispatches **without requiring the owner's laptop to remain switched on**.

> **Status:** Preflight architecture plan only. Hosted scheduling has **not** been activated yet and no cloud database changes have been made.

---

## 1. Existing Worker Architecture & Safety Guarantees

CareLoop's worker cycle (`run_recovery_sweep()` in `backend/app/services/recovery_worker.py`) already executes four bounded, idempotent steps per sweep:
1. **Autonomous Recovery:** `claim_eligible_operations()` uses `FOR UPDATE SKIP LOCKED` with worker leases (`locked_until`, `lease_epoch`) to reconcile uncertain operations safely across concurrent workers.
2. **SLA Overdue Monitoring:** `evaluate_sla_overdue_sweep()` atomically escalates unacknowledged/unresolved handoff tickets and enqueues clinic supervisor email alerts with deterministic idempotency keys.
3. **Crash-Recovery Email Reconciliation:** `reconcile_missing_transactional_emails()` backfills any verified booking/reschedule/cancel operation (24h window) whose post-commit email enqueue was interrupted.
4. **Due Email & Reminder Dispatch:** `dispatch_due_email_jobs()` claims due rows via `FOR UPDATE SKIP LOCKED`, re-verifies live patient consent **and** live appointment/follow-up status right before calling Brevo, logs every attempt in `email_notification_attempts`, and backs off retryable `429`/`5xx` errors (`max_attempts = 3`) while holding timeouts as `uncertain`.

Because every step is already **stateless, bounded (`batch_size <= 25`), lease-locked, and idempotent**, it can be triggered safely by an external HTTP cron scheduler without running a paid 24/7 background worker dyno.

---

## 2. Evaluation of Free / Low-Cost Cloud Scheduling Options

| Option | Cost | Reliability & Limitations | Verdict |
|---|---|---|---|
| **Option A (Recommended): Supabase `pg_cron` + `pg_net` → Authenticated Render Backend Endpoint** | **\$0/month** (included on Supabase Free & Pro) | Runs inside PostgreSQL on a 1–5 minute schedule and posts to `POST https://careloop-ai-api.onrender.com/api/v1/internal/worker/sweep`. Limitation: Render free web services cold-start after 15 min of idle (~30–50s), so `pg_net` timeout should be set to 15s (or pair with a 10-min keepalive/sweep interval). | **Recommended Primary** |
| **Option B (Backup / Zero-DB-Extension): GitHub Actions Scheduled Workflow (`schedule: cron`)** | **\$0/month** (public repos unlimited; private repos 2,000 min/month free) | Calls the same authenticated `POST /api/v1/internal/worker/sweep` via `curl` every 5–15 minutes. Limitation: GitHub Actions cron can experience 3–10 min jitter under load, which is acceptable for 2-hour appointment reminders and 1-day/3-day follow-up reminders. | **Recommended Zero-DB-Config Alternative** |
| **Option C: Render Cron Job Service** | Starts at ~\$1/month (usage-billed, not included in free tier) | Native Render private-network execution, predictable timing, zero cold-start issues. | **Best Low-Cost Paid Upgrade** |

---

## 3. Target Authenticated Endpoint Design (For Phase 10 Deployment)

When approved for hosted activation, expose a single internal, bounded endpoint on the FastAPI backend:

- **Endpoint:** `POST /api/v1/internal/worker/sweep`
- **Authentication:** Dedicated server-side secret `WORKER_CRON_SECRET` verified via constant-time `hmac.compare_digest` on `X-CareLoop-Cron-Secret` header (plus optional HMAC-SHA256 timestamp signature `±300s` replay guard). Never uses Supabase `anon` key or patient session tokens.
- **Execution Bounds:**
  - `batch_size = 20` per sweep (caps total HTTP duration well under 15 seconds).
  - Advisory lock (`pg_try_advisory_lock`) + row-level `FOR UPDATE SKIP LOCKED` prevent overlapping sweeps from double-processing even if two triggers fire simultaneously.
  - Returns a strictly PII-free JSON telemetry summary (`claimed`, `recovered_verified`, `sla_escalated`, `emails_reconciled`, `emails_accepted`, `emails_suppressed`, `emails_failed`, `emails_uncertain`, `duration_ms`).

---

## 4. Rollout Checklist (Deferred Until Hosted Approval)

1. Apply `supabase/migrations/015_email_notifications.sql` to the hosted Supabase project.
2. Add `WORKER_CRON_SECRET` and verified Brevo credentials to Render backend environment variables (`EMAIL_TEST_MODE=true` initially with team allowlist).
3. Deploy `POST /api/v1/internal/worker/sweep` and verify `401` without secret and `200` with secret.
4. Enable Supabase `pg_cron` + `pg_net` (every 5 minutes) or GitHub Actions cron (every 10 minutes), storing the secret in Supabase Vault or GitHub Actions Secrets — never in Git.
5. Verify in Staff Operations Console → **Notifications** that scheduled reminders transition automatically from `pending` → `provider_accepted` while the owner's laptop is powered off.
