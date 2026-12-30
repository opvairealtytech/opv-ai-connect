# MongoDB indexes and schema initialization

## Index definitions

Indexes are declared in versioned code under `app/db/initialization.py`.
Their names are stable so an explicit rerun can idempotently ensure the same
definitions.

| Collection | Index | Keys | Options / purpose |
| --- | --- | --- | --- |
| `users` | `users_normalized_email_uq` | `normalized_email: 1` | Unique, including soft-deleted users. |
| `users` | `users_phone_number_uq` | `phone_number: 1` | Unique when a phone number is present. |
| `organizations` | `organizations_slug_uq` | `slug: 1` | Unique, including soft-deleted organizations. |
| `memberships` | `memberships_org_user_uq` | `organization_id: 1, user_id: 1` | Unique membership per organization/user, regardless of status. |
| `memberships` | `memberships_org_status_created` | `organization_id: 1, status: 1, created_at: -1` | Tenant-scoped status and recent-membership listing. |
| `memberships` | `memberships_org_created` | `organization_id: 1, created_at: -1` | Tenant-scoped recent-membership listing across statuses. |
| `memberships` | `memberships_user_status_org` | `user_id: 1, status: 1, organization_id: 1` | Finds the organizations associated with one user. |
| `roles` | `roles_org_normalized_name_uq` | `organization_id: 1, normalized_name: 1` | Unique role name within an organization. |
| `audit_logs` | `audit_logs_org_created` | `organization_id: 1, created_at: -1` | Tenant-scoped, newest-first audit history. |
| `audit_logs` | `audit_logs_org_actor_created` | `organization_id: 1, actor_user_id: 1, created_at: -1` | Tenant-scoped audit history for an actor. |
| `email_verification_tokens` | `email_verification_tokens_digest_uq` | `token_digest: 1` | Unique verification-token digest. |
| `email_verification_tokens` | `email_verification_tokens_user_created` | `user_id: 1, created_at: -1` | User challenge lookup. |
| `email_verification_tokens` | `email_verification_tokens_expires_ttl` | `expires_at: 1` | TTL expiration. |
| `auth_audit_events` | `auth_audit_events_created` | `created_at: -1` | Newest authentication audit events. |
| `auth_audit_events` | `auth_audit_events_request_created` | `request_id: 1, created_at: -1` | Correlate authentication events. |
| `auth_audit_events` | `auth_audit_events_email_created` | `normalized_email_hash: 1, created_at: -1` | Privacy-conscious email lookup. |
| `auth_rate_limits` | `auth_rate_limits_scope_identifier_window_uq` | `scope: 1, identifier_hash: 1, window_started_at: 1` | Unique atomic fixed-window counter. |
| `auth_rate_limits` | `auth_rate_limits_expires_ttl` | `expires_at: 1` | TTL counter expiration. |
| `auth_otp_challenges` | `auth_otp_challenges_challenge_id_uq` | `challenge_id: 1` | Unique opaque challenge lookup. |
| `auth_otp_challenges` | `auth_otp_challenges_otp_digest_uq` | `otp_digest: 1` | Unique keyed OTP digest. |
| `auth_otp_challenges` | `auth_otp_challenges_user_purpose_channel_created` | `user_id: 1, purpose: 1, channel: 1, created_at: -1` | Per-user challenge invalidation and lookup. |
| `auth_otp_challenges` | `auth_otp_challenges_identity_purpose_channel_created` | `identifier_digest: 1, purpose: 1, channel: 1, created_at: -1` | Invalidate pending login challenges without resolving an account in the request. |
| `auth_otp_challenges` | `auth_otp_challenges_expires_ttl` | `expires_at: 1` | TTL challenge cleanup. |
| `auth_otp_active_challenges` | `auth_otp_active_challenges_identity_purpose_channel_uq` | `identity_digest: 1, purpose: 1, channel: 1` | Unique active slot used to atomically supersede resend generations. |
| `auth_otp_active_challenges` | `auth_otp_active_challenges_challenge_id_uq` | `challenge_id: 1` | Unique opaque challenge lookup. |
| `auth_otp_active_challenges` | `auth_otp_active_challenges_otp_digest_uq` | `otp_digest: 1` | Unique keyed OTP digest; partial index includes only string digests. |
| `auth_otp_active_challenges` | `auth_otp_active_challenges_user_purpose_channel` | `user_id: 1, purpose: 1, channel: 1` | Find active challenges for a user. |
| `auth_otp_active_challenges` | `auth_otp_active_challenges_expires_ttl` | `expires_at: 1` | TTL cleanup of expired active slots. |
| `auth_otp_delivery_outbox` | `auth_otp_delivery_outbox_challenge_uq` | `challenge_id: 1` | One durable job per opaque challenge. |
| `auth_otp_delivery_outbox` | `auth_otp_delivery_outbox_status_available` | `status: 1, available_at: 1` | Worker queue and retry polling. |
| `auth_otp_delivery_outbox` | `auth_otp_delivery_outbox_expires_ttl` | `expires_at: 1` | Remove expired jobs and encrypted payloads. |
| `auth_sessions` | `auth_sessions_refresh_digest_uq` | `refresh_token_digest: 1` | Unique keyed refresh-token digest. |
| `auth_sessions` | `auth_sessions_user_created` | `user_id: 1, created_at: -1` | Session lookup/revocation by user. |
| `auth_sessions` | `auth_sessions_expires_ttl` | `expires_at: 1` | TTL expired session cleanup. |

Schema v5 retains the five legacy `auth_otp_challenges` indexes for
compatibility and adds the five `auth_otp_active_challenges` indexes above.
The active-slot unique index scopes a slot by keyed identity, purpose and
channel; its generation is incremented atomically during resend.

TTL cleanup is asynchronous and is never relied on for authentication
decisions; repositories also check explicit expiry and consumed/revoked
timestamps. The audit collection is not automatically purged. Repository
queries include the organization key even when a compound index could answer a
query using only a suffix field.

## Schema validators

Versioned migrations attach strict MongoDB `$jsonSchema` validators to the
existing tenant collections and the authentication collections. Schema v2
adds registration and lifecycle properties without assuming legacy users
accepted terms. Schema v3 adds OTP challenge and session validators. Schema v4
adds the durable OTP delivery outbox. Schema v5 adds the generation-fenced
active OTP challenge validator and optional outbox generation field.
Login-resolution jobs store an encrypted
identity; delivery jobs store an encrypted OTP only until delivery or terminal
failure. Validators check required
fields, BSON ObjectId/date types and basic scalar shapes. Pydantic models
provide stricter application validation. Cross-collection constraints (for
example, role and membership organization equality) are enforced by
repositories, not MongoDB JSON Schema.

The current consolidated initializer is schema v6. V1-V6 are applied together
by `scripts.initialize_database`; the V5-to-V6 transition is covered by the
dedicated migration rehearsal. V7 through V10 are separate sequential
migrations for organization idempotency, invitations, agent-builder data and
persistent knowledge. The communication pilot uses V6 only; it does not
silently apply or downgrade later schema versions.

## Applying initialization

Application startup never creates collections, applies validators, or modifies
indexes. The migration is an explicit operational action through
`scripts.initialize_database`. Its default mode prints a plan without a
database connection; `--apply` is required to connect and apply versioned
changes. It creates missing collections/indexes and applies validators, but
never drops collections or indexes. Review and back up the target database
before an apply run. A migration record is written only after the version
completes.

Initialization is idempotent: rerunning the current schema ensures the same
validators and index definitions. Existing conflicting data or incompatible
index definitions cause an explicit failure for operator review; no automatic
cleanup or destructive repair is attempted. If a failure occurs after some
validators or indexes were applied, diagnose the reported operation and
collection, resolve the underlying conflict without deleting customer data,
then rerun the explicit apply command. The version record is written only
after all operations succeed, so an incomplete migration can be retried.

The CLI is development-only and requires `ENVIRONMENT=development`,
`MONGODB_ENABLED=true` and `MONGODB_DATABASE=opv_ai_connect_dev`. Default mode
is a no-connect dry run; `--inspect` reads collection/index names and version;
`--apply` is the only mode that changes the development database. Application
startup never applies migrations.
