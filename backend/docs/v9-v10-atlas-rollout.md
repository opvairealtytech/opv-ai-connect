# Guarded V9 and V10 development Atlas rollout

This document is an operational plan only. No Atlas connection or migration
application is authorized by this repository/test run.

## Target

- Environment: development
- Cluster: `opv-connect-dev.50wow18.mongodb.net`
- Database: `opv_ai_connect_dev`
- V9 identity: `opv_migration_v9_dev`
- V10 identity: `opv_migration_v10_dev`

The runners reject wrong cluster, database, identity, auth database,
transport overrides and URI options. Runtime `MONGODB_URI` must not be set.

## Backup and restore

Use an approved MongoDB backup tool outside application code. Record:

```powershell
$backup = "v8-<UTC timestamp>"
# Create fresh V8 backup using the approved backup procedure.
Get-FileHash ".\backups\$backup.archive" -Algorithm SHA256
```

Restore into an isolated local/disposable database and rehearse the migrations:

```powershell
& .\.venv\Scripts\python.exe -m scripts.rehearse_migration_v9 --inspect --database <fixture>
& .\.venv\Scripts\python.exe -m scripts.rehearse_migration_v10 --inspect --database <fixture>
```

The runner restore modes accept explicit `opv_v9_restore_<32 hex>` and
`opv_v10_restore_<32 hex>` local names.

## Temporary Atlas identities

Create two separate custom Atlas database users/roles. V9 and V10 migration
roles must not be shared. Exact least privilege must be verified against the
actual cluster's custom-role behavior before credential use.

## Offline and read-only

```powershell
& .\.venv\Scripts\python.exe -m scripts.migrate_v9 --dry-run
& .\.venv\Scripts\python.exe -m scripts.migrate_v10 --dry-run
```

Set exactly one dedicated URI and inspect:

```powershell
$env:MIGRATION_V9_MONGODB_URI = "<approved-v9-uri>"
& .\.venv\Scripts\python.exe -m scripts.migrate_v9 --inspect
Remove-Item Env:MIGRATION_V9_MONGODB_URI

$env:MIGRATION_V10_MONGODB_URI = "<approved-v10-uri>"
& .\.venv\Scripts\python.exe -m scripts.migrate_v10 --inspect
Remove-Item Env:MIGRATION_V10_MONGODB_URI
```

## Individually approved Atlas apply

Apply V9 only after fresh backup/checksum and isolated restore:

```powershell
$env:MIGRATION_V9_MONGODB_URI = "<approved-v9-uri>"
& .\.venv\Scripts\python.exe -m scripts.migrate_v9 --apply `
  --confirm-target opv_ai_connect_dev `
  --backup-and-restore-verified `
  --backup-sha256 <64 hex>
& .\.venv\Scripts\python.exe -m scripts.migrate_v9 --inspect
Remove-Item Env:MIGRATION_V9_MONGODB_URI
```

Apply V10 only after V9 is verified:

```powershell
$env:MIGRATION_V10_MONGODB_URI = "<approved-v10-uri>"
& .\.venv\Scripts\python.exe -m scripts.migrate_v10 --apply `
  --confirm-target opv_ai_connect_dev `
  --backup-and-restore-verified `
  --backup-sha256 <64 hex>
& .\.venv\Scripts\python.exe -m scripts.migrate_v10 --inspect
Remove-Item Env:MIGRATION_V10_MONGODB_URI
```

## Revocation

After both operations and independent post-check, revoke/delete both temporary
Atlas users or rotate them immediately. Preserve audit records and checksum
attestation; do not log credentials or URIs.

## Remaining blockers

- No live Atlas role export or database command-privilege verification was
  performed in this pass.
- Atlas custom-role exact actions must be independently approved and tested.
- Backup/restore commands are environment-specific and must use approved
  tooling; this repository does not claim a backup is valid until restore
  rehearsal succeeds.

## Derived permission matrix

This matrix is derived from migration/repository code operations, not a claim
of assigned Atlas roles.

| Identity/workflow | Collections | Required actions | Explicitly excluded |
|---|---|---|---|
| V9 migration operator | V9 collections and `opv_schema_versions` | `listCollections`, `createCollection`, `createIndex`, find/update marker | collection/index drop, validator replacement, unrelated collections |
| V10 migration operator | V10 collections and `opv_schema_versions` | `listCollections`, `createCollection`, `createIndex`, find/update marker | `collMod`, collection/index drop, unrelated collections |
| Read-only inspector | schema marker and required V8/V9/V10 collections | `find`, `listIndexes`, `listCollections` | writes, DDL |
| Knowledge ingestion runtime | `knowledge_sources`, `knowledge_revisions`, `knowledge_chunks` | find/insert/update source/revision/chunk operations required by repository transactions | DDL, marker, drop |
| Knowledge retrieval runtime | approved sources/revisions/chunks | find only, tenant/source constrained in application | insert/update/delete, DDL |
| Agent/API runtime | Agent/V9 collections plus tenant authorization collections needed by loader | find/update according to actual Builder/runtime workflows | migration DDL, marker update, knowledge DDL |
| H2.1-C pinned loader/revocation | Agent V9 snapshots plus approved V10 source/revision/chunks | find of pinned records and revocation-state records; application-defined scoped update for approved revocation workflow | arbitrary revision selection, cross-tenant records, DDL |

The V9 and V10 runners do not grant roles. Exact Atlas custom-role names,
command actions and privilege inheritance remain a separately approved Atlas
operation and must be verified against the target cluster.
