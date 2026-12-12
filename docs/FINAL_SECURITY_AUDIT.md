# CareLoop AI — Final Security, Privacy & Clinical Safety Audit

- **Audit Scope:** Full-stack release candidate on `feature/frontdesk-alignment-v2` (Phases 0–10)
- **Data Classification:** Strictly synthetic demonstration data only (no real patient PHI/PII permitted).

---

## 1. Security Control Matrix

| Control Area | Verification Status | Implementation Evidence |
|---|---|---|
| **Patient Session Tokens** | **PASS** | Cryptographic one-time `X-Session-Token` stored as SHA-256 hash in `conversation_sessions`; `401` on invalid/expired token. |
| **Consent Enforcement** | **PASS** | Mandatory explicit consent before registration, booking, email opt-in, or Pulse external audio upload; withdrawal immediately suppresses pending emails. |
| **Staff Auth & RBAC** | **PASS** | Genuine Supabase Auth ES256 JWKS verification (issuer, audience, expiry, algorithm allowlist); server-controlled `staff_profiles` active flag & role permissions. |
| **Clinic Isolation** | **PASS** | Server-side `enforce_clinic_scope` blocks cross-clinic access (`403`) across appointments, handoffs, callbacks, lab reports, analytics, and email notifications. |
| **Family Representative & Ownership** | **PASS** | Dependent authorization status verified before booking/modifications/lab lookups; revoked contexts rejected (`403`). |
| **SQL Injection Protection** | **PASS** | 100% parameterized `psycopg` queries across all services and migrations. |
| **Request Validation & Size Limits** | **PASS** | Strict Pydantic v2 schemas (`extra` validation, regex/length bounds) + `enforce_request_size_limit` on mutating endpoints. |
| **Scheduler Endpoint Auth** | **PASS** | `POST /api/v1/internal/worker/sweep` & `/health` enforce constant-time `hmac.compare_digest` on `X-CareLoop-Cron-Secret`, reject query-string secrets (`400`), fail closed (`503`) when unset. |
| **Secret Exclusion** | **PASS** | Frontend production bundle scanned (`DIST_SECRET_HITS=0` for `xkeysib-`, `sk-proj-`, `AIzaSy`, `service_role`, `postgresql://`, `WORKER_CRON_SECRET`); root `.env` gitignored and untouched. |
| **PostgreSQL RLS & Grants** | **PASS** | RLS enabled and `anon`/`authenticated` privileges revoked across all operational tables through Migration `015`. |
| **Local Credential File Permissions** | **RECOMMENDATION** | `%LOCALAPPDATA%\CareLoop\brevo-test.env` resides inside the Windows user profile (outside Git). For shared machines, restrict ACL via `icacls "$env:LOCALAPPDATA\CareLoop\brevo-test.env" /inheritance:r /grant:r "$($env:USERNAME):(R,W)"`. |

---

## 2. Clinical Safety Controls

- **Deterministic Pre-LLM Interception:** Emergency cardiac, respiratory, neurological, and severe bleeding red flags in English, Hindi, and Kannada bypass LLM generation and immediately return India `112` emergency guidance (`9/9` safety-critical evaluation scenarios passing, `0` safety-critical failures).
- **No Diagnosis, Prescribing, or Lab Interpretation:** Clinical advice requests and laboratory measurement interpretation queries are deterministically refused and routed to clinical staff; lab reports expose administrative readiness status only.
- **No False Promises:** Confirmed bookings, reschedules, cancellations, and callbacks require explicit confirmation tokens + independent post-commit PostgreSQL read-back. Brevo HTTP `201` is strictly `provider_accepted`, never `delivered`.

---

## 3. Privacy Cleanup Plan for Unintended Non-Synthetic Records (Approval Required)

If any real personal information is ever accidentally entered during online demonstrations:
1. **Pause / Coordinate Worker:** Ensure no concurrent sweep processes target records.
2. **Masked Preview:** Query target `patient_id` and dependent counts (`appointments`, `patient_notification_preferences`, `email_notification_jobs`, `conversation_sessions`, `patient_access_credentials`) without printing raw PII.
3. **Owner Approval Gate:** Obtain explicit project-owner confirmation before deletion.
4. **Transactional Cleanup:** Revoke returning-access credentials, suppress/delete dependent email jobs and preferences, release booked slots, scrub PII from session `collected_slots`, and commit atomically (rolling back on any FK error).
5. **Post-Cleanup Verification:** Confirm zero remaining target PII, restored slot availability, and healthy DB/worker state.

---

## 4. Remaining Security & Reliability Limitations

- **Recipient Email Ownership Verification:** Patients confirm their email within an authenticated consented session and can opt out via `#email-preferences`, but standalone double-opt-in verification link clicks are not yet implemented.
- **External Email Recall:** Once Brevo accepts an email (HTTP `201`), it cannot be recalled externally; pre-dispatch live consent & appointment-status re-checks minimize stale sends.
- **Rate Limiting:** Application-level per-IP rate limiting at the edge relies on Render/reverse-proxy controls in production; dedicated Redis distributed rate limiting is deferred post-hackathon.
