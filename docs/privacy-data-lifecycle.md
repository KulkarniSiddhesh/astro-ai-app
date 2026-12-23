# Privacy export and account erasure

## Export

The authenticated `GET /v1/privacy/export` endpoint returns:
- Account profile and preferences.
- Decrypted birth profiles owned by the account.
- Guruji profile, if the account is a Guruji.
- Bookings, including the user's supplied address/meeting details.
- Prediction journal and habits.
- Account audit activity.
- AI usage totals by UTC date.
- Payment-provider event identifiers, event types, timestamps and payload hashes for the account's bookings.

The export intentionally excludes internal hashed rate-limit buckets and application secrets.

## Erasure

The authenticated `DELETE /v1/privacy/account` endpoint:
- Deletes the user record and cascades birth profiles, Guruji profile, bookings, predictions, habits and AI usage.
- Deletes hashed login/registration/OTP rate-limit buckets associated with the account.
- Unlinks payment event records from booking IDs while retaining provider event IDs and payload hashes for reconciliation/accounting evidence.
- Anonymizes actor/target references in audit logs and records an unlinked `user_account_erased` event.

This is a technical erasure workflow, not a substitute for a documented legal retention schedule. Finance/legal owners must approve retention periods and determine which payment/accounting records must remain. Any retained data must remain unlinked to the deleted account.

## Operational requirements

- Require recent re-authentication or step-up verification before production erasure.
- Send export files through a short-lived, authenticated download flow; do not log or email raw birth data.
- Define deletion completion SLAs for backups, object storage, support tools and connected processors.
- Propagate deletion to LLM, email/SMS, analytics and payment processors where applicable.
- Test backup expiration and restore-time deletion replay.
- Keep a documented legal hold process that is narrowly scoped and auditable.
