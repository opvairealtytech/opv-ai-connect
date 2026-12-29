# H2 AI Agent Builder

See [H2-C published agent simulations](h2-published-runtime.md) for the internal runtime contract.

H2-A exercises the nine Agent Builder routes against disposable loopback
replica-set databases. Routes require the V9 collections and a V9 or V10
marker. [Persistent knowledge selections](h21c-persistent-agent-knowledge.md)
require V10.

## Scope

The H2 module defines tenant-scoped agent drafts and immutable published
versions. Runtime execution continues to use H1's shared
`ConversationEngine`; H2 does not add an intelligence engine or public live
channel execution.

Collections proposed for V9:

- `agent_definitions`: one stable agent identity and editable draft.
- `agent_versions`: immutable published configuration snapshots.
- `agent_create_requests`: tenant/actor scoped create replay records.
- `agent_publish_requests`: publish replay records.

No proposed collection or migration is applied automatically.

## Lifecycle

Creation returns 201 with an active draft at revision 1. The definition,
optional create replay row and required `agent.created` audit commit together.
The same normalized name within an organization conflicts (409). The same
name in another organization is independent. Invalid purpose or extra fields
such as organization_id in the request model fail validation (422).

PUT takes a full replacement in `data` plus the expected `revision`. Publish,
restore and archive take the expected revision in the query. Restore also
requires `version_id`. Every successful mutation of an existing agent
increments its revision once. Refresh the agent after publish to obtain
its current revision. Stale writes return 409. An unknown or foreign
agent or version returns 404 for an otherwise authorized caller.

Publication uses one transaction. It checks for a scoped replay, validates
the active draft and conditionally advances the parent revision and version
pointer before allocating a new ordinal. It inserts the immutable snapshot
for a new configuration, optional replay record and required
`agent.published` audit in the same transaction. Required audit write
failure aborts the transaction (503). Update, restore and archive each use
one tenant-scoped atomic compare-and-set on the definition.

The V9 unique hash and ordinal indexes remain intact. Restore copies the
configuration into the draft without changing the published pointer.
Publishing a restored configuration that differs from the current release
reactivates its original version, preserving ID, ordinal and publication time.
This writes a publication audit but no duplicate snapshot. Publishing the
already current configuration with a fresh request returns 409. The next
distinct configuration uses the highest historical ordinal plus one.

Archive is terminal. Reads and history remain available. A new update,
restore, publication or repeated archive returns 409. A previously committed
keyed replay performs no mutation. Different publications or a publication
and archive racing on the same revision have one winning mutation and
one 409. Two identical keyed publications can both return 200 for the
same version, with only one committed transition and audit.

### Replay contract

Create and publish accept an optional `Idempotency-Key` of 1 to 128 characters.
Use a different opaque key per intent. Keys are scoped to organization,
actor and operation, plus agent for publish. Create retries with the same
configuration return the same agent in its current state. Publish retries
for the same revision return the original immutable version even after
later edits. A different create payload or publish revision under that key
returns 409. Authorization is evaluated again before replay.

### Local verification

[HTTP integration tests](../tests/integration/test_h2_agents_http.py) reuse
the opt-in V8 replica-set fixture and call the existing local V9 migration.
They inject an additional restrictive MongoDB audit validator only in the
disposable database. The application uses real authentication and tenant
dependencies with the fixture database. See the [H2 contract](openapi-h2.json).

Follow [local replica-set setup](local-mongodb-replica-set.md), disable both
Atlas test flags and enable the local replica-set flag before running
`python -m pytest -q tests/integration/test_h2_agents_http.py tests/unit/test_h2_agents.py`.
The runtime checks for marker 9 and all four collections before agent
operations. It never provisions missing collections. Index and validator
verification remains a migration responsibility.

## Permission compatibility

H2 explicit capabilities are policy names, mapped onto existing closed role
permissions until a separately approved V9 grant model exists:

| Agent capability | Existing ceiling |
|---|---|
| `agents.read`, `agents.versions.read` | `organization.read` |
| `agents.create`, `agents.update` | `organization.update` |
| `agents.publish`, `agents.restore`, `agents.archive` | `organization.update` plus Owner or Administrator role |

This avoids inserting new permission strings into V8 roles and does not
introduce an independent authorization mechanism. A final H2 grant model may
require additive V9 role/grant work and separate approval.

This compatibility mapping is intentionally narrower for privileged lifecycle
operations: Managers and Agents cannot publish, restore or archive even if
future custom roles gain organization.update. It does not yet provide
independent agent-specific permission IDs; adding those is an authorized V9
role/grant change, not a reinterpretation of V8 roles.

## Routes

All routes are organization-scoped:

- `POST /api/v1/organizations/{organization_id}/agents`
- `GET .../agents`
- `GET .../agents/{agent_id}`
- `PUT .../agents/{agent_id}`
- `POST .../agents/{agent_id}/publish`
- `GET .../agents/{agent_id}/versions`
- `GET .../agents/{agent_id}/versions/{version_id}`
- `POST .../agents/{agent_id}/restore`
- `POST .../agents/{agent_id}/archive`

Missing Builder collections or an unsupported marker return 503.
Publishing does not activate a live communication channel.

## V9 migration

Use the [local V9 migration runbook and permission matrix](v9-migration.md).
The runner requires an existing disposable V8 database, an exact target
confirmation for apply and a direct loopback replica set. It retains the
fixture for inspection. V9 deployment and Atlas connections remain disabled.

## Unsupported in H2

- live channels/providers,
- public H1 execution endpoints,
- deployment of V9 to existing databases,
- independent grants,
- vector knowledge,
- external embeddings,
- voice/telephony operations,
- real notifications or calls.
