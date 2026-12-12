# CareLoop AI — Brevo Transactional Email Setup Guide

This guide explains how to safely configure and test real transactional emails using **Brevo's HTTPS API** (`POST https://api.brevo.com/v3/smtp/email`) without exposing secrets or risking unintended sends.

---

## 1. Security & Default Safety Posture

- **Disabled by default:** `EMAIL_ENABLED=false` prevents any outbound email calls.
- **Test-mode allowlist:** When `EMAIL_TEST_MODE=true`, CareLoop suppresses any recipient not explicitly listed in `EMAIL_ALLOWED_RECIPIENTS`.
- **Backend-only credentials:** `BREVO_API_KEY` is read exclusively by the FastAPI backend / worker. Never place it in `VITE_*` variables, frontend code, logs, or Git.
- **Trusted portal URLs:** In hosted/production environments (`APP_ENV != development`), CareLoop enforces `https://` for `PORTAL_BASE_URL` and rejects `http://localhost`, `http://127.0.0.1`, or non-HTTP(S) schemes.
- **Truthful delivery status:** A Brevo HTTP `201` response is recorded as `provider_accepted` (with Brevo's `messageId`), never as confirmed `delivered` until delivery webhooks are configured.
- **Unsubscribe & preference management:** Every patient email includes a localized preference management link (`{PORTAL_BASE_URL}/?tab=preferences#email-preferences`) backed by `PATCH /api/v1/sessions/{session_id}/email-preferences`, which updates `patient_notification_preferences` and immediately suppresses pending reminder jobs.
- **Automated cloud execution:** See `docs/CLOUD_SCHEDULER_PLAN.md` for running scheduled reminders and crash-recovery sweeps without requiring a local laptop.

---

## 2. Brevo Account Preparation

1. Sign in to your Brevo dashboard and verify a sender email address (or authenticate a custom domain via SPF/DKIM).
2. Navigate to **SMTP & API → API Keys** and generate a dedicated API key for CareLoop AI.
3. Copy the API key securely into your local or hosted environment store (never commit it to Git).

---

## 3. Required Server-Side Environment Variables

Add these values to your private server environment (or Render backend environment variables) only when you are ready for controlled testing:

```env
EMAIL_PROVIDER=brevo
EMAIL_ENABLED=true
BREVO_API_KEY=<your-brevo-api-key>
EMAIL_FROM_ADDRESS=<your-verified-sender@yourdomain.com>
EMAIL_FROM_NAME=CareLoop AI Hospital Desk
EMAIL_TEST_MODE=true
EMAIL_ALLOWED_RECIPIENTS=your.test.inbox@example.com
EMAIL_TIMEOUT_MS=8000
PORTAL_BASE_URL=https://careloop-ai-frontend.onrender.com
```

> **Note:** Keep `EMAIL_TEST_MODE=true` and `EMAIL_ALLOWED_RECIPIENTS` set to your own test inbox(es) during hackathon demonstrations.

---

## 4. Database Migration Prerequisite

Before enabling live email queuing on a target database, apply migration `supabase/migrations/015_email_notifications.sql` to create:
- `patient_notification_preferences` email opt-in columns (`appointment_email_opt_in`, `followup_email_opt_in`, `email_verified`, `representative_contact_email`)
- `public.email_notification_jobs` (RLS enabled, `anon`/`authenticated` grants revoked)
- `public.email_notification_attempts` (RLS enabled, `anon`/`authenticated` grants revoked)

---

## 5. Controlled Allowlisted Test Checklist

1. Confirm `GET /api/v1/staff/integrations/status` reports `email_gateway` as `configured_unverified` or `active` without exposing any key values.
2. In a consented synthetic patient session, call `PATCH /api/v1/sessions/{session_id}/email-preferences` with your allowlisted test address and `appointment_email_opt_in: true`.
3. Complete a verified synthetic booking and run `dispatch_due_email_jobs()` from the backend worker.
4. Verify in the Staff Operations Console → **Notifications** tab:
   - Recipient is masked (`yo***@example.com`).
   - Status transitions from `pending` → `provider_accepted` with a Brevo `messageId`.
   - Email contains only the booking reference, clinic name, IST slot, and portal link (zero clinical measurements, diagnoses, or access codes).
5. Test consent withdrawal (`withdraw_all_email_consent: true`) and confirm any pending reminder jobs immediately transition to `suppressed`.
