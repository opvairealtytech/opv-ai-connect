# Organization management proposed schema V7

The applied schema V6 migration is unchanged.

Organization creation currently uses the existing `organizations`, `roles`,
`memberships`, and `audit_logs` collections plus a
`organization_creation_requests` collection for durable create idempotency.
The collection should be deployed only by a future unapplied V7 migration after
review.

Proposed V7 additions:

- `organization_creation_requests` validator requiring `actor_user_id`,
  `idempotency_key`, `payload_hash`, `organization_id`, and `created_at`.
- Unique compound index
  `{actor_user_id: 1, idempotency_key: 1}` on
  `organization_creation_requests`.
- Index `{organization_id: 1, user_id: 1, status: 1}` on `memberships` if not
  already equivalent.

MongoDB transactions require a replica set or sharded deployment and a database
role that can read and write all collections used by initialization:
`organizations`, `roles`, `memberships`, `audit_logs`, and
`organization_creation_requests`, plus `users` for active-account checks.
Creation should use separate least-privilege application and migration identities.
The application identity should not have migration, index-management, user
administration or Atlas administrative privileges.

## Exact application collection actions

Organization management API/application identity should receive only:

| Collection | Actions | Reason |
|---|---|---|
| `users` | `find` | Active/completed account and tenant principal checks |
| `organizations` | `find`, `insert`, `update` | Organization creation and permitted profile updates |
| `roles` | `find`, `insert` | RBAC resolution and transactional default-role creation |
| `memberships` | `find`, `insert` | Listing, switching, RBAC and transactional Owner membership |
| `audit_logs` | `find`, `insert` | Audit reads/writes for authorized organization activity |
| `organization_creation_requests` | `find`, `insert` | Durable create idempotency |
| `opv_schema_versions` | `find` | Fail-closed V7 capability check |

Do not grant `remove`, `bypassDocumentValidation`, `collMod`, `createIndex`,
`dropDatabase`, `dropCollection`, `userAdmin`, `dbAdmin`, `clusterAdmin`,
Atlas administration, or broad database-level read/write roles to the API
identity. Migration credentials are separate and should receive migration
actions only for an explicitly approved migration window.
