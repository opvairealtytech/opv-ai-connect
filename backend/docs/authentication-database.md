# Passwordless authentication database foundation

This phase defines database models and repositories for customer registration
and email verification. It does not add public authentication routes, email
delivery, OTP login, sessions, passwords or provider authentication.

## Registration data

The `users` collection retains the existing identity, status, timestamp and
soft-deletion fields. Registration adds:

- `first_name`
- `last_name`
- `country_code`
- `company_website`
- `marketing_consent`
- `marketing_consent_at`
- `terms_accepted_at`
- `terms_version`
- `onboarding_status`

New registrations use `pending_email_verification`. Existing records use
`legacy` by default; their absence of new fields does not imply terms
acceptance or email verification.

`email_verified_at`, `phone_verified_at`, account status and timestamps are
not client-settable. Marketing consent defaults to false. A registration
schema requires explicit terms acceptance.

## Onboarding lifecycle

The typed lifecycle is:

- `pending_email_verification`
- `pending_phone_verification`
- `pending_onboarding`
- `completed`
- `legacy`

Only a verified and completed account may be treated as a fully onboarded
customer. `pending_phone_verification` is reserved for the later mobile OTP
phase.

Successful email verification transitions:
`pending_email_verification` -> `pending_phone_verification`. It is conditional
on an active, non-deleted account that is not already verified and is still in
the email-verification state. Repeated verification attempts do not overwrite
the timestamp or lifecycle state.

## Verification tokens

`email_verification_tokens` stores an HMAC-SHA256 digest of the opaque token,
never the raw token or its full link. Records include purpose, creation,
expiration, consumption and invalidation timestamps.

Verification uses an explicit expiration predicate and an atomic
`find_one_and_update` operation that sets `consumed_at` only if the record is
unexpired and not consumed or invalidated. This prevents concurrent consumers
from both succeeding. Real concurrency must be verified against a MongoDB
deployment.

Invalidating a challenge updates only unconsumed, uninvalidation records for
the user and purpose.

## Authentication audit events

`auth_audit_events` is intentionally outside organization membership. It
supports registration, verification, resend and rate-limit outcomes.

It stores only allowlisted event fields, request IDs and HMAC-SHA256 hashes of
normalized emails and IP addresses. Raw tokens, OTP values, credentials,
authorization headers, sessions and request payloads are forbidden.

## Rate limits

`auth_rate_limits` stores a scope, a privacy-conscious identifier hash, fixed
window start, expiration and atomic counter. The compound unique index prevents
duplicate counters for the same scope, identifier and window.

Callers must provide HMAC-hashed identifiers. Raw email addresses and IP
addresses must not be written to the collection.

## Schema version 2

Version 2:

- safely adds optional user profile and onboarding properties;
- adds `email_verification_tokens`;
- adds `auth_audit_events`;
- adds `auth_rate_limits`;
- adds unique digest, lookup, audit and TTL indexes;
- does not drop existing collections or indexes;
- does not change existing customer permissions or lifecycle state.

The migration rejects an existing future version greater than 2.

## Migration procedure

Plan only:

```powershell
python -m scripts.initialize_database
```

Operators may explicitly apply version 2 only in the existing development
database safeguards:

```powershell
python -m scripts.initialize_database --apply
```

No live Atlas connection or migration apply is performed by tests or the
normal dry run.

## Recovery

Initialization is idempotent and writes the schema version record only after
collection validators and indexes complete. If a partial failure occurs:

1. Review the returned MongoDB error.
2. Restore network or operator permissions.
3. Rerun the migration.
4. Existing collections and indexes are retained.
5. Do not drop conflicting auth collections or indexes as an automatic repair.

## Read-only database inspection

To inspect collection names, index names and the recorded schema version without
changing records or indexes:

```powershell
python -m scripts.initialize_database --inspect
```

Inspection requires the development database safeguards:
`ENVIRONMENT=development`, `MONGODB_DATABASE=opv_ai_connect_dev` and
`MONGODB_ENABLED=true`. It never prints documents, credentials or database URIs.

## Migration failure diagnostics

A migration failure reports the failed operation, collection, optional index,
MongoDB error code and code name, plus a redacted bounded message.

Common interpretations:

- `Unauthorized` or `not authorized`: verify database-user permissions for
  `collMod`, collection creation, index creation and the schema-version update.
- `IndexOptionsConflict` or `IndexKeySpecsConflict`: an existing index uses the
  same name or key pattern with incompatible options.
- `CannotFindIndex`: a `collMod` index option refers to an index that does not
  exist.
- Validator conflicts: existing documents do not satisfy the strict schema or
  BSON types.

Atlas Free and Dedicated clusters support `collMod`, TTL indexes and normal
schema initialization when the database user has the required privileges.
The migration never drops or rewrites conflicting indexes.

## Future integration

The future OTP and session phases reuse the auth audit and rate-limit
foundations. Token and OTP values remain hashed, and session identifiers remain
opaque and absent from audit events. Organization creation remains a separate,
tenant-scoped onboarding step.
