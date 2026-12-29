# H2-B · V9 local migration and permission matrix

[Agent Builder](h2-ai-agent-builder.md) · [Local replica set](local-mongodb-replica-set.md) · [Migration](../app/db/migration_v9.py) · [Runner](../scripts/rehearse_migration_v9.py)

**Scope is disposable loopback fixtures only.** Development Atlas remains at its reported V8 baseline. This runner has no Atlas mode. It never seeds a database, deletes a database, drops an index, replaces a validator or repairs an applied marker.

## Reproduce the rehearsal

From the repository root with the existing single-node rs0 running, use PowerShell. The dry run imports the plan without constructing a MongoDB client. The tests create unique V8 fixtures through the established local fixture, apply V9 and clean up only their own fixture databases.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.rehearse_migration_v9 --dry-run
$env:OPV_RUN_ATLAS_SMOKE_TEST = 'false'
$env:OPV_RUN_ATLAS_CRUD_TEST = 'false'
$env:OPV_RUN_LOCAL_RS_TEST = 'true'
$env:OPV_LOCAL_RS_URI = 'mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_v9_target.py tests/integration/test_v9_migration.py
.\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider
~~~

For a separately prepared **disposable V8 fixture only**, use its exact existing name. The two accepted forms are `opv_v9_rehearse_` plus 32 lowercase hex digits and the test fixture convention `opv_local_rs_test_` plus 12 lowercase hex digits. Never point at an active test, an application database or an independent restore. There is no target default. A new empty database will fail preflight. The automated `test_runner_round_trip` exercises these operations without requiring manual preparation.

~~~powershell
$db = Read-Host 'Existing isolated V8 fixture name'
.\.venv\Scripts\python.exe -m scripts.rehearse_migration_v9 --inspect --database $db
if ($LASTEXITCODE -ne 0) { throw 'Inspection failed' }
$confirm = Read-Host 'Retype the inspected disposable name to apply'
.\.venv\Scripts\python.exe -m scripts.rehearse_migration_v9 --apply --database $db --confirm-target $confirm
if ($LASTEXITCODE -ne 0) { throw 'Stop and inspect the existing fixture' }
.\.venv\Scripts\python.exe -m scripts.rehearse_migration_v9 --inspect --database $db
~~~

The CLI pins 127.0.0.1 port 27017, directConnection=true and replicaSet=rs0. No credentials, environment database settings, alternate URI options, SRV or multi-host seeds are accepted. The library also permits loopback ports 27018 and 27019 for authenticated rehearsals. The server must report exactly one writable rs0 member advertised as 127.0.0.1:27017 or 127.0.0.1:27019. The pre-command check uses the pinned PyMongo driver's internal seed list. Re-test this guard on driver upgrades. Apply requires matching confirmation at both the command and library boundaries. Keep the database quiescent and use one operator. MongoDB DDL and the final marker update are separate operations.

## Expected definitions

All four collections use the unchanged H2-A JSON Schema definitions with strict validation and error action. The common schema permits additional fields. This migration does not claim complete field-level enforcement beyond those schemas. Every explicit index below is ascending and unique with no partial filter or TTL. Each collection also has its default _id index.

| Collection | Name | Keys in order |
|---|---|---|
| agent_definitions | agent_definitions_org_name_uq | organization_id, normalized_name |
| agent_versions | agent_versions_org_agent_ordinal_uq | organization_id, agent_id, ordinal |
| agent_versions | agent_versions_org_agent_hash_uq | organization_id, agent_id, configuration_hash |
| agent_create_requests | agent_create_idempotency_uq | organization_id, actor_user_id, operation, idempotency_key |
| agent_publish_requests | agent_publish_idempotency_uq | organization_id, actor_user_id, agent_id, operation, idempotency_key |

The hash invariant preserves historical republication. Reactivating a restored snapshot updates the parent pointer, not the version record or ordinal.

## Preflight, interruption and recovery

1. Require an integer marker 8 or 9. Enumerate full collection metadata without a server filter and match exact names locally. Verify all 18 inherited collections including schema metadata, their existing options and 66 indexes. Compare ordered keys and all returned index options except the server index format version. This includes partial filters, uniqueness and TTL. Unrelated namespaces are outside the plan.
2. With marker 8, require every existing V9 collection to be empty with matching options, _id index and an exact subset of its named indexes. Bare collections from the earlier prototype lacking validators require review. Never guess ownership or run collMod. Fail before DDL for mismatches, unexpected indexes or agent data.
3. Create only absent collections with validators attached in the create command. Recheck absence without filters and disable the driver's filtered existence check. Add only missing indexes. Inspect the entire result again while the marker is still 8. Conditional update changes only version 8 to 9, checks the modified count and verifies all definitions again.
4. With marker 9, perform read-only verification. Missing definitions or drift fail closed. No automatic repair, reindex, data scan of live agent content or marker rewrite occurs. Older V6 and V8 paths reject V9, and the V7 path returns without writes.
5. On interruption, stop concurrent activity, inspect the same name, and resume only if the resulting plan passes. If the marker changed, inspect again before deciding. Do not force version values, discard records or overwrite conflicts. For an incompatible disposable fixture preserve evidence and start a separate clean rehearsal. No rollback or deployment command is provided.

The preservation test records complete metadata, BSON index specifications and ordered BSON records in memory. It seeds users, sessions, an organization, memberships, roles, an invitation and its delivery intent, a notification, audit events and schema metadata. The observed baseline was 16 documents across 18 collections. The test allows exactly the version field change and checks all original documents and definitions, then verifies an identical second snapshot. It also monitors migration commands for filtered listCollections and prohibited writes. Expected result is 22 collections and 75 indexes including _id indexes. No synthetic contents or credentials are written to documentation.

## Least-privilege grants

Scope every resource to the single target database. Database-level `listCollections` is needed for unfiltered metadata enumeration. Use individual named collection resources for the remaining actions. No cluster-wide privileges, wildcard data access or listDatabases privilege are required. Separate the runtime, inspector and operator.

### API

The **incremental V9 grants** are the first four rows. The remaining rows describe existing prerequisites for the H2 HTTP lifecycle with a previously authenticated user. Retain separately approved [authentication](authentication.md) and [V7/V8 organization grants](organization-invitations-v8.md) for other routes.

| Resource | Actions | Reason |
|---|---|---|
| agent_definitions | find, insert, update | Read and create drafts, compare-and-set, archive, restore and move current pointer |
| agent_versions | find, insert | Snapshot lookup, ordinal allocation and immutable insertion |
| agent_create_requests | find, insert | Create replay |
| agent_publish_requests | find, insert | Publish replay |
| Target database | listCollections | Runtime readiness checks names only |
| opv_schema_versions | find | Read V9 marker |
| users, organizations, roles, memberships | find | Resolve authenticated user, tenant authorization and audit references |
| auth_sessions | find, update | Authenticate and touch the live session |
| audit_logs | insert | Transactional creation and publication audit |

The API needs no H2 listIndexes, DDL, version updates or removal privileges. Existing V7 organization creation has its own separate listIndexes requirement. Workers for OTPs, notifications and invitations have **no V9 permission delta**. No H2 runtime worker is introduced.

### Read-only inspection and temporary operator

| Resource | Read-only inspector | Temporary operator |
|---|---|---|
| Target database | listCollections | listCollections |
| opv_schema_versions | find, listIndexes | find, listIndexes, update |
| 17 inherited business collections listed below | listIndexes | listIndexes |
| Each of the four V9 collections | listIndexes, find | listIndexes, find, createCollection, createIndex |

The 17 inherited business collections are `users`, `organizations`, `memberships`, `roles`, `audit_logs`, `email_verification_tokens`, `auth_audit_events`, `auth_rate_limits`, `auth_otp_challenges`, `auth_otp_delivery_outbox`, `auth_otp_active_challenges`, `notification_outbox`, `auth_sessions`, `auth_contact_change_challenges`, `organization_creation_requests`, `organization_invitations` and `organization_invitation_outbox`.

V9 find grants support the pre-marker emptiness check using an _id-only projection. For applied-only V9 verification those four find grants can be omitted. MongoDB grants access at collection granularity. A projection does not restrict what another query using the same credential could read. Never assign operator credentials to the API. No collMod, drop, bypassDocumentValidation, role administration or insert into the marker collection is required.

### Enforcement evidence and limits

The normal local replica set establishes functional correctness only. A separate temporary MongoDB 8.0 replica set on loopback port 27018 used authentication, an internal keyfile, memory-backed data and three custom roles matching the tables. A separate bootstrap identity created synthetic V8 data, a session and the roles. The inspector verified V8, the operator applied V9 and the inspector completed the already-applied path. The API identity completed the H2 lifecycle including historical republication. Independent fixture assertions used bootstrap reads.

Seven negative checks returned MongoDB Unauthorized (13). The inspector could not update the marker. The operator could not read users or modify their validator. The API could not list version indexes, update a published version, change the marker or create an unrelated collection. The ephemeral container was removed. This was a separate local experiment, not a test of Atlas custom roles or every possible omitted action.

A future Atlas phase requires independent approval, a fresh backup and isolated restore rehearsal, verification of actual inherited definitions and role mappings, a separately guarded deployment path and post-operation revocation of temporary credentials. No Atlas inspection, permission change or migration is part of H2-B.
