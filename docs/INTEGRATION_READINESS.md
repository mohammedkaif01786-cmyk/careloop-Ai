# CareLoop AI — External Integration Readiness Matrix (CODERED '26)

**Team Crimson Codex · Cassette Labs Track · Honest Capability Classification**

## 1. Integration Capability Matrix

| Capability | Current Status | Implementation | External Calls / Requirements |
|---|---|---|---|
| PostgreSQL Transactional Core | **Active** | Verified bookings, recovery ledger, callbacks, analytics | Isolated local PG 17.12 / Cloud Supabase TLS |
| Supabase Staff Auth (ES256 JWKS) | **Active** | Server-verified JWT + clinic-scoped RBAC | Supabase Auth JWKS |
| Browser Web Speech (STT / TTS) | **Active** | Client-side browser voice UI (EN/HI/KN) | Browser-only (NOT a telephone network) |
| OpenAI NLU Provider | **Configured (Unverified)** | Adapter implemented with deterministic fallback | Live paid API benchmark pending approval |
| Google Gemini NLU Provider | **Configured (Unverified)** | Adapter implemented with deterministic fallback | Live paid API benchmark pending approval |
| Smallest.ai Pulse STT / Lightning TTS | **Configured (Unverified)** | Explicit-consent fallback behind browser voice | Requires API key & explicit audio consent |
| Telephony (PSTN / SIP / CPaaS) | **Sandbox Only** | `TelephonyAdapter` + `SandboxTelephonyAdapter` | Requires CPaaS/SIP trunk, call-control webhook signing secret, DTMF confirmation binding |
| External SMS Gateway | **Sandbox Only** | `NotificationAdapter` + `SandboxNotificationAdapter` | Requires DLT/TRAI template approval (India), SMS provider credentials, delivery webhook secret |
| External Email Gateway | **Sandbox Only** | `NotificationAdapter` + `SandboxNotificationAdapter` | Requires verified hospital domain (SPF/DKIM/DMARC) & SMTP/API credentials |
| External Hospital HIS / EHR | **Not Configured** | `HospitalSystemAdapter` wraps local PostgreSQL | Requires hospital BA/authorization, VPN/mTLS, and tested HL7v2/FHIR R4 conformance |
| External Laboratory LIS | **Not Configured** | Synthetic local `lab_reports` statuses only | Requires LIS API contract, patient identity federation, and strict zero-clinical-value filter |

## 2. Security & Reliability Requirements for Future Production Connectors

- **Future Telephone Confirmation**: Incoming PSTN/SIP calls initialize a standard CareLoop session, run `classify_patient_input` (India `112`) on every turn, stage a durable `verified_actions` proposal, and require explicit DTMF/spoken confirmation bound to `call_id + operation_id + Idempotency-Key` before committing.
- **External Webhook & Event Security**: `ExternalEventProcessor` enforces allowlisted sources, fail-closed HMAC-SHA256 signatures (rejects with `503` when unconfigured), `±300s` replay protection, `external_event_id` deduplication, bounded retries, and `reconciliation_pending` state on timeouts.
- **Hospital Authorization & Data Minimization**: All future HIS/LIS/Notification connectors must enforce clinic scoping, verified patient identity, explicit communication consent, and strict exclusion of raw transcripts, audio, tokens, and numeric laboratory measurements.
