# Multi-tenant data isolation

## Trust boundary

`OrganizationContext` is an internal value constructed by trusted backend
code after identity and membership checks. It contains an organization ObjectId
and actor ObjectId. No HTTP route accepts it from request JSON, query
parameters, or headers. Authentication and context construction are not
implemented in this phase; repository methods must not be exposed through an
unauthenticated endpoint.

Tenant creation schemas do not accept `organization_id`, `created_by`,
`invited_by`, or `actor_user_id`. Repositories derive those fields from the
trusted context. Tenant-scoped methods require `OrganizationContext` and add
its organization ObjectId to every database query and write.

## Repository rules

- Organizations are addressed by their trusted context and queried using
  `_id == context.organization_id`.
- Membership and role reads/updates include both the document ID and
  `organization_id == context.organization_id`. No match returns not-found,
  avoiding disclosure of another tenant's record.
- Membership creation verifies the organization, active user, actor, and a
  role whose `_id` and `organization_id` both match the request context.
- Membership role updates perform the same organization-qualified role check.
  A role from another tenant is treated as an invalid reference.
- Audit append derives tenant and actor from context. Audit reads always
  filter by the context organization.
- User repository methods operate only on a global user ID/email. They do not
  provide organization-owned data.
- Duplicate keys are mapped to a generic `DuplicateRecordError` without
  returning database values or user-supplied identifiers.

The unique membership index permits the same user in different organizations
but prevents duplicate membership pairs within one organization. A user's
memberships are independent; there is no global `user_id` uniqueness rule on
the membership collection.

## Soft deletion and audit safety

User/organization reads exclude soft-deleted records. Their unique email and
slug indexes continue reserving values after deletion. Membership removal
changes status rather than deleting the relationship. Audit repositories only
append and read; safe metadata is allowlisted, and credentials, OTPs, API keys,
access tokens and request bodies are never accepted as audit data.

Repository checks and MongoDB schema validators do not replace authentication,
authorization, Atlas network access controls, or least-privilege database
credentials. Before adding HTTP operations, derive context from verified
identity, authorize every action, test cross-tenant read/write/update/delete
attempts, and grant the application database user only the operations needed.

## API authorization and RBAC foundation (Phase E1)

`app/modules/auth/authorization.py` provides the reusable tenant authorization
layer:

- `resolve_organization_principal(database, principal, organization_id)`
  verifies that the caller has a `full`-scope session, an active non-deleted
  completed user account, an active non-deleted organization, an `active`
  membership in that organization, and a role whose `organization_id` matches
  the organization. It rejects ineligible users, inactive organizations,
  invited/suspended/removed memberships, and cross-tenant role references with
  a generic HTTP `403`.
- `get_organization_principal` and `require_permission(permission)` are
  reusable FastAPI dependencies that derive `OrganizationContext` and
  permissions strictly from verified database records — never from
  client-supplied roles, permissions, or actor fields.
- `assert_can_grant_permissions` and `assert_can_assign_role` prevent privilege
  escalation (a caller cannot grant permissions they do not hold, e.g., an
  Administrator cannot assign Owner-only `organization.delete`, and foreign
  tenant roles are always denied).

No new collections, indexes, or schema migrations are required for Phase E1;
it reuses `organizations`, `memberships`, `roles`, and `DEFAULT_ROLE_TEMPLATES`.
When tenant HTTP endpoints are added, grant the API database user `find` on
`organizations`, `memberships`, and `roles` (plus write actions only for the
specific endpoints exposed).
