# CareLoop AI — Patient Lifecycle & Context Isolation Architecture (Day 3.6)

**Branch:** `day3.6-patient-lifecycle` | **Migration:** `supabase/migrations/007_patient_lifecycle_and_context.sql`

---

## 1. Conversation Session vs Active Patient Context Separation

A single conversation (`conversation_sessions`) now tracks:
- `caller_patient_id`: Initial registered/verified caller patient ID.
- `active_context_id`: Foreign key to the currently active `session_patient_contexts` row.
- Enforced by PostgreSQL partial unique index `uq_active_session_patient_context` (`WHERE is_active = true`), guaranteeing at most one active patient profile per session turn.

### Context Modes & Authorization States (`session_patient_contexts`)
- `self` (`authorized_self`): Caller's own new registration or subsequent bookings (`mode = "self_new_booking"`). Preserves `caller_patient_id` without re-registering.
- `new_family_member` (`authorized_representative` or `authorized_guardian`): Requires explicit `representative_consent_given = true`; minor relationship (`child`) additionally enforces `minor_guardian_confirmed = true` (`HTTP 403 guardian_confirmation_required` if omitted). Declining consent records `authorization_status = 'declined'` and keeps `patient_id = NULL`.
- `returning_patient` (`authorized_returning`): Grants access strictly after high-entropy synthetic credential verification (`verify_returning_patient_credential`), never via unverified phone/name lookup alone.

---

## 2. Returning-Patient Synthetic Verification & Privacy Safeguards

- **Format & Storage (`patient_access_credentials`)**: 64-bit random high-entropy codes (`CL-XXXX-XXXX-XXXX-XXXX`), stored exclusively as SHA-256 digests (`credential_code_hash`) with `code_prefix`, `scope` (`self_only`, `returning_and_representative`, `guardian`), expiry (`expires_at`), `failed_attempts` lockout (5 failed checks), and `revoked_at`.
- **Non-Enumerating Rejection**: Invalid, missing, or revoked credentials return a uniform `HTTP 401` (`NON_DISCLOSING_VERIFY_MSG`) without revealing whether any patient record exists.
- **Immediate Revocation**: `revoke_patient_access_credential` marks `revoked_at` and immediately marks matching `session_patient_contexts` rows `'revoked'`.

---

## 3. Cross-Patient Isolation & Unresolved Operation Guards

- **Demographic Draft Isolation**: Switching context clears `draft_slots`, `pending_action`, `available_slots`, and supersedes unconfirmed `verified_actions` tokens (`status = 'rejected', rejection_reason = 'context_switched'`).
- **Stale Token Rejection**: Replaying an earlier patient's `confirmation_token` after switching context is rejected (`HTTP 409 stale_patient_context_token`).
- **Clinical Lock Preservation**: Switching patient context cannot clear `is_locked_clinical` or bypass `112` emergency locks (`HTTP 409 clinical_lock_active`).
- **Unresolved Operation Guard (`_check_no_unresolved_booking_op`)**: Sessions with in-flight/unverified bookings (`intent_persisted`, `executing`, `committed_unverified`, `unknown`) block context switching (`HTTP 409 unresolved_operation_must_reconcile`).
- **Patient-Specific Autonomous Recovery**: `recovery_worker.py` binds operations to `target_patient_id` and `patient_context_id`; recovering Patient A's background booking never overwrites a switched session pointing to Patient B.
