# Database models and tenant isolation

This document describes the tenant collections, shared user identity and
repository-level invariants. Models and repositories are backend-only; schema
initialization remains explicit and application startup does not create
collections. Passwordless authentication collections and HTTP contracts are
described in [authentication.md](authentication.md).

## Entity relationships

```text
User 1 ─── * Membership * ─── 1 Organization
                 │
                 └── 1 Role (must belong to the same Organization)

Organization 1 ─── * Role
Organization 1 ─── * AuditLog
User 1 ─── * AuditLog (actor)
User 1 ─── * Organization (created_by)
```

Users are global identities. Memberships are the organization boundary and
allow one user to belong to multiple organizations. Roles are organization
owned; a membership's role must have the same `organization_id` as that
membership. Organization and user references are checked by repositories.
MongoDB collection validators enforce document shape and BSON types, but do
not replace repository reference checks.

All stored dates are timezone-aware UTC. Repositories set `created_at` and
`updated_at`; callers cannot set timestamps through creation or update
schemas. Pydantic persistence models serialize MongoDB ObjectIds to strings in
JSON and retain BSON ObjectIds in database documents.

## Collections and fields

### `users`

| Field | Type | Description |
| --- | --- | --- |
| `_id` | ObjectId | Stable user identity. |
| `email` | string | Validated email as supplied, whitespace trimmed. |
| `normalized_email` | string | Trimmed, case-folded email used for uniqueness and lookup. |
| `full_name` | string | Required display name. |
| `first_name` | string or null | Registration first name. |
| `last_name` | string or null | Registration last name. |
| `country_code` | string or null | Two-letter registration country code. |
| `company_website` | URL or null | Registration company website. |
| `marketing_consent` | boolean | Defaults to false. |
| `marketing_consent_at` | UTC datetime or null | Set only when consent is true. |
| `terms_accepted_at` | UTC datetime or null | Set only by a verified registration flow. |
| `terms_version` | string or null | Version of the accepted terms. |
| `phone_number` | string or null | Optional E.164 phone number for legacy users; required for new registrations. |
| `avatar_url` | URL or null | Optional HTTP(S) avatar URL. |
| `email_verified_at` | UTC datetime or null | Set only by successful atomic email OTP verification. |
| `phone_verified_at` | UTC datetime or null | Set only by successful atomic phone OTP verification. |
| `status` | enum | `active`, `suspended`, or `deactivated`. |
| `onboarding_status` | enum | Passwordless registration lifecycle; legacy records default to `legacy`. |
| `last_login_at` | UTC datetime or null | Updated after successful OTP login. |
| `created_at`, `updated_at` | UTC datetime | Repository-managed timestamps. |
| `deleted_at` | UTC datetime or null | Soft-deletion timestamp. |

There is deliberately no password or credential field. `normalized_email` is
derived by the repository, never accepted from a creation schema. Account
status and onboarding status are independent; only completed onboarding is
eligible for returning-customer login.

### `organizations`

| Field | Type | Description |
| --- | --- | --- |
| `_id` | ObjectId | Tenant identifier. |
| `name` | string | Required display name. |
| `legal_name` | string or null | Optional registered legal name. |
| `slug` | string | Lowercase URL-safe organization identifier. |
| `industry` | string or null | Optional industry label. |
| `business_email`, `business_phone` | string or null | Optional business contacts. |
| `website` | URL or null | Optional HTTP(S) website. |
| `country` | two-letter code or null | Optional ISO-style country code. |
| `timezone` | IANA zone | Defaults to `UTC`. |
| `status` | enum | `active`, `suspended`, or `closed`. |
| `created_by` | ObjectId | Existing user who created the organization. |
| `created_at`, `updated_at` | UTC datetime | Repository-managed timestamps. |
| `deleted_at` | UTC datetime or null | Soft-deletion timestamp. |

The create schema contains no `_id`, `created_by`, timestamps, or tenant
ownership field. The repository receives the creator from trusted application
context.

### `memberships`

| Field | Type | Description |
| --- | --- | --- |
| `_id` | ObjectId | Membership identifier. |
| `organization_id` | ObjectId | Set from trusted organization context. |
| `user_id` | ObjectId | Existing, non-deleted user. |
| `role_id` | ObjectId | Existing role in the same organization. |
| `status` | enum | `invited`, `active`, `suspended`, or `removed`. |
| `invited_by` | ObjectId or null | Actor from trusted context, not request input. |
| `joined_at` | UTC datetime or null | Set by the repository on activation. |
| `created_at`, `updated_at` | UTC datetime | Repository-managed timestamps. |

The unique organization/user pair is retained for every membership status.
Reactivation updates the existing membership rather than creating a duplicate.

### `roles`

| Field | Type | Description |
| --- | --- | --- |
| `_id` | ObjectId | Role identifier. |
| `organization_id` | ObjectId | Set from trusted organization context. |
| `name` | string | Required display name. |
| `normalized_name` | string | Repository-derived, case-folded unique name. |
| `description` | string or null | Optional description. |
| `permissions` | array of identifiers | Explicit permission IDs; no wildcard grants. |
| `is_system_role` | boolean | Identifies a role instantiated from a default template. |
| `created_at`, `updated_at` | UTC datetime | Repository-managed timestamps. |

Proposed default templates are declared in code but are not inserted
automatically:

| Template | Proposed permissions |
| --- | --- |
| Owner | `organization.read`, `organization.update`, `organization.delete`, `members.read`, `members.invite`, `members.manage`, `roles.read`, `roles.manage`, `audit_logs.read` |
| Administrator | `organization.read`, `organization.update`, `members.read`, `members.invite`, `members.manage`, `roles.read`, `roles.manage`, `audit_logs.read` |
| Manager | `organization.read`, `members.read`, `members.invite`, `roles.read`, `audit_logs.read` |
| Agent | `organization.read`, `members.read` |
| Viewer | `organization.read`, `members.read`, `audit_logs.read` |

These templates are proposals for authorization design, not active
authorization policy. Authentication dependencies validate account and
session state; organization authorization continues to require the existing
tenant-scoped controls.

### `audit_logs`

| Field | Type | Description |
| --- | --- | --- |
| `_id` | ObjectId | Audit event identifier. |
| `organization_id` | ObjectId | Set from trusted organization context. |
| `actor_user_id` | ObjectId | Existing actor from trusted context. |
| `action` | identifier | Lowercase action code, not free-form request text. |
| `resource_type` | enum | `user`, `organization`, `membership`, or `role`. |
| `resource_id` | ObjectId | Resource identifier. |
| `request_id` | string | Correlation identifier; never a credential. |
| `sanitized_metadata` | object | Allowlisted structured metadata only. |
| `created_at` | UTC datetime | Repository-managed event timestamp. |

Audit metadata accepts only safe fields such as source, result, reason code,
and changed field names; it does not accept arbitrary request payloads.
Sensitive keys and nested values are excluded before persistence. The
repository exposes append and tenant-scoped read operations only; it has no
update or delete method. Atlas database privileges should also deny update and
delete on this collection when deployment credentials are provisioned.

## Soft deletion and uniqueness

Users and organizations are soft deleted with `deleted_at`; their unique
normalized email or slug remains reserved. This prevents identity or tenant
slug reuse from silently referring to old records. Memberships are retained
with status `removed`, and their organization/user uniqueness remains in force.
Roles are not physically deleted through the repository. Audit events are
append-only. Any future purge or identity-reuse policy requires an explicit,
reviewed migration; no purge is implemented here.
