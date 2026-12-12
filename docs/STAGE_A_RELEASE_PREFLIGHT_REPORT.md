# CareLoop AI — Final Deployment Stage A: Release Preflight Report

- **Project:** CareLoop AI — Team Crimson Codex (CODERED ’26, Cassette Labs Track)
- **Active Branch:** `feature/frontdesk-alignment-v2`
- **Release Candidate Inspected:** `e8b0dc7`
- **Stage A Posture:** Strictly read-only on hosted targets. Zero remote pushes, zero cloud DB writes/migrations, zero Render env changes, zero scheduler activations, zero additional live emails.

---

## 1. Release Candidate & Git Hygiene Verification (Task 1)

| Check | Result | Evidence |
|---|---|---|
| Active Branch & Commit | **PASS** | `feature/frontdesk-alignment-v2` (`e8b0dc7`) |
| Working Tree | **PASS** | Clean before Stage A local doc/lock hardening |
| Private GitHub Remote | **PASS** | `https://github.com/mohammedkaif01786-cmyk/careloop-Ai.git` |
| Frozen Round 2 Branch & Tag | **PASS** | `release/codered-round2` (`51c8893`), tag `codered26-round2-mvp` (`7df8d9d`) untouched |
| Tracked `.env` / `.dump` / `.bak` Files | **PASS** | `TRACKED_SENSITIVE_FILES=0` |
| Tracked Secret Patterns (`xkeysib-`, `sk-proj-`, `AIzaSy`, JWTs) | **PASS** | `TRACKED_SECRET_PATTERN_HITS=0` |
| Root `.env` Untouched | **PASS** | `LastWriteTime = 2026-12-09T00:23:18.7593592+05:30` |

---

## 2. Read-Only Hosted Target Verification (Task 2)

| Hosted Target | Status | Observed Read-Only Evidence |
|---|---|---|
| **Render Backend** (`https://careloop-ai-api.onrender.com/api/v1/health`) | **PASS (Live)** | `{"status":"ok","environment":"production","db_ok":true,"db_detail":"connected","gemini_configured":true}` (empirical cold-start wake latency: ~55 seconds) |
| **Render Frontend** (`https://careloop-ai-frontend.onrender.com`) | **PASS (Live)** | `HTTP 200` |
| **Cloud Supabase** (`yoiuazoqofwsgnfieefr`) | **PASS (Read-Only Verified)** | `PostgreSQL 17.12 on aarch64-unknown-linux-gnu` — matches local isolated PG 17.12 exact version |
| **Cloud Schema State** | **Confirmed `001`–`008` only** | 20 public tables; `PRESENT_009_TO_015_TABLES=NONE` |
| **Pre-Migration Baseline Row Counts** | **Recorded** | `clinics=2`, `providers=5`, `patients=30`, `appointments=8`, `handoff_tickets=3`, `patient_followups=1`, `staff_profiles=5`, `verified_actions=11` |
| **Supabase Scheduler Extensions** | **Available (Free Tier)** | Installed: `pgcrypto 1.3`, `supabase_vault 0.3.2`. Available to install: `pg_cron 1.6.4`, `pg_net 0.20.4` |

---

## 3. Task 3 Release Blocker & Security Disposition

| # | Requirement | Status | Honest Evidence / Disposition |
|---|---|---|---|
| 1 | Email recipient ownership verification | **Controlled for Demo (Non-Blocking)** | Patients enter/update email inside an authenticated consented session; `EMAIL_TEST_MODE=true` + `EMAIL_ALLOWED_RECIPIENTS` strictly blocks non-team recipients during hackathon demo. Full standalone double-opt-in verification-link click is honestly documented as a post-hackathon production prerequisite. |
| 2 | Functional authenticated unsubscribe & preferences | **PASS** | `#email-preferences` UI in `PatientPortalPage.tsx` wired to `PATCH /api/v1/sessions/{session_id}/email-preferences`; immediately suppresses pending jobs on withdrawal. |
| 3 | Cancellation ordering & concurrent dispatch safety | **PASS** | `dispatch_due_email_jobs()` re-checks live `appointments.status` and `patient_followups.status` right before Brevo submission. External email recall after Brevo HTTP `201` is impossible and honestly disclosed. |
| 4 | Verified operations older than 7 days | **PASS** | `reconcile_missing_transactional_emails()` covers 7 days (`168h`) automatically to prevent spamming stale >7d confirmations while avoiding silent short-outage loss. |
| 5 | Scheduler advisory lock release on failure / disconnect | **PASS (Hardened in Stage A)** | Added `lock_conn.rollback()` before `pg_advisory_unlock(842901)` in `internal_worker.py` `finally:` block; PostgreSQL automatically releases session advisory locks on connection drop. |
| 6 | No overlapping laptop worker & hosted scheduler | **PASS** | Both share `FOR UPDATE SKIP LOCKED` + unique `idempotency_key`; deployment checklist explicitly stops any local cloud-connected worker at Stage K before activating the hosted scheduler. |
| 7 | Provider timeouts & uncertain sends | **PASS** | Brevo timeouts transition to `uncertain` (never blindly duplicated); HTTP `201` stays `provider_accepted` (never falsely `delivered`). |
| 8 | No unintended live email recipients | **PASS** | `EMAIL_TEST_MODE=true` + `EMAIL_ALLOWED_RECIPIENTS` kept active throughout the hackathon demo. |
| 9 | Synthetic-only patient data enforcement | **PASS** | Synthetic demo banners and synthetic-only test data enforced; approval-gated privacy cleanup procedure documented in `FINAL_SECURITY_AUDIT.md`. |
| 10 | Backward compatibility of migrations `009`–`015` with deployed Round 2 (`51c8893`) | **PASS** | All 7 migrations are strictly additive with defaults on added columns and preserve all `001`–`008` CHECK constraint values. |

**Release Blockers Found:** **0 hard blockers** preventing Stage B backup and controlled staged deployment.

---

## 4. Cloud Scheduler Cold-Start Validation (Task 5)

- Empirical Stage A probe confirmed Render Free Web Service cold-start latency is **~55 seconds** after 15 minutes of inactivity.
- **Implication:** A single Supabase `pg_net` call with a short timeout can time out if Render is asleep.
- **Recommended Free-Tier Strategy (\$0/mo):**
  - **Primary (Cold-Start Resilient):** GitHub Actions scheduled workflow (`*/10 * * * *`) using `curl --max-time 90 --retry 1` with `X-CareLoop-Cron-Secret` stored in GitHub Secrets, OR
  - **Supabase `pg_cron` + `pg_net` (`*/10 * * * *`, `timeout_milliseconds := 15000`)** with Vault secret + daily `cron.job_run_details` pruning (keeps Render warm inside its 15-min window once awake; inspect `net._http_response` for status monitoring).
- **Cutover Rule:** Stop any local laptop cloud-connected worker before activating Stage K.

---

## 5. Stage B Verified Database Backup Plan (Prepared — Not Executed Yet)

Script created outside Git at `%LOCALAPPDATA%\CareLoop\backup_cloud_db_stage_b.ps1`:
- Fails closed unless `DATABASE_URL` in `%LOCALAPPDATA%\CareLoop-cloud.env` targets `yoiuazoqofwsgnfieefr`.
- Exports `public` schema + data via PostgreSQL 17.12 `pg_dump --format=custom --no-owner --no-acl` into `%LOCALAPPDATA%\CareLoop\backups\`.
- Verifies archive integrity via `pg_restore --list` and outputs byte size, TOC entry count, and SHA-256 hash without printing credentials or private rows.
- Can be test-restored into the isolated local PostgreSQL 17.12 test server (`127.0.0.1:55432`) if needed before touching production.

---

## 6. Ordered Deployment Checklist (Stages A–M)

- [x] **Stage A:** Release preflight & read-only hosted verification (complete).
- [ ] **Stage B:** Run verified logical backup of `yoiuazoqofwsgnfieefr` (owner approval required).
- [ ] **Stage C:** Push dedicated enhanced release branch (`feature/frontdesk-alignment-v2`) to private GitHub repo (preserving `release/codered-round2` and `codered26-round2-mvp`).
- [ ] **Stage D:** Apply additive migrations `009`–`015` in order to `yoiuazoqofwsgnfieefr` and verify RLS/grants + preserved baseline row counts.
- [ ] **Stage E:** Configure Render backend environment variables (`PORTAL_BASE_URL` HTTPS, Brevo server-side vars, `EMAIL_TEST_MODE=true`, `EMAIL_ALLOWED_RECIPIENTS`, `WORKER_CRON_SECRET`).
- [ ] **Stage F:** Deploy backend on Render from `feature/frontdesk-alignment-v2`.
- [ ] **Stage G:** Verify backend `/api/v1/health` (`db_ok: true`) and `/api/v1/internal/worker/sweep` auth (`401` without header, `200` with secret).
- [ ] **Stage H:** Deploy frontend on Render from `feature/frontdesk-alignment-v2`.
- [ ] **Stage I:** Run hosted synthetic patient & staff workflow smoke tests.
- [ ] **Stage J:** Verify Brevo test-mode email delivery (allowlisted team inbox only) and Staff Notifications tab.
- [ ] **Stage K:** Stop any local laptop worker and activate cloud scheduler (`docs/CLOUD_SCHEDULER_SETUP.md`).
- [ ] **Stage L:** Verify unattended scheduled reminder processing while laptop is idle/off.
- [ ] **Stage M:** Complete physical desktop & Android Chrome mobile acceptance (`docs/FINAL_RELEASE_CHECKLIST.md`).
