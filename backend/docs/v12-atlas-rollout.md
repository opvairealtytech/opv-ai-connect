# Guarded V11-to-V12 Development Atlas Rollout

This document is an operational plan only. No Atlas connection or migration
application is authorized by this repository or local test run.

## Target

- Environment: `development`
- Cluster: `opv-connect-dev.50wow18.mongodb.net`
- Database: `opv_ai_connect_dev`
- Temporary V12 identity: `opv_migration_v12_dev`

`scripts.migrate_v12` rejects wrong cluster, database, identity, auth
database, transport overrides, and URI options. Runtime `MONGODB_URI` must
not be set during migration.

## Schema & RBAC Changes

1. Creates `knowledge_ingestion_jobs` with strict `$jsonSchema` validation
   (`additionalProperties: false`) and three indexes:
   - `knowledge_ingestion_jobs_org_status_avail` (`organization_id`, `status`, `available_at`)
   - `knowledge_ingestion_jobs_org_idempotency_uq` (`organization_id`, `idempotency_key`, unique)
   - `knowledge_ingestion_jobs_expires_ttl` (`expires_at`, `expireAfterSeconds: 0`; set only on terminal jobs)
2. Updates `roles` strict validator via `collMod` to permit `knowledge.read`
   and `knowledge.manage`.
3. Backfills `knowledge.read` / `knowledge.manage` **only** on existing
   system default roles (`is_system_role: true`). Custom roles
   (`is_system_role: false`) are never modified.

## Least-Privilege V12 Migration Permissions (`opv_migration_v12_dev`)

| Scope | Required actions | Explicitly excluded |
|---|---|---|
| `opv_ai_connect_dev` (db-level) | `listCollections` | `dropDatabase`, `grantRole`, `createUser` |
| `opv_schema_versions` | `find`, `update` | `dropCollection`, `remove` |
| `knowledge_ingestion_jobs` | `createCollection`, `createIndex`, `listIndexes` | `dropCollection`, `find`, `insert`, `remove` |
| `roles` | `collMod`, `find`, `update` (`is_system_role: true` only) | `dropCollection`, `insert`, `remove` |

## Rollout Sequence (Offline -> Inspect -> Restore Rehearsal -> Apply)

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_v12 --dry-run
.\.venv\Scripts\python.exe -m scripts.migrate_v12 --inspect --restore opv_v12_restore_<32 hex>
.\.venv\Scripts\python.exe -m scripts.migrate_v12 --apply --restore opv_v12_restore_<32 hex> --confirm-target opv_v12_restore_<32 hex>
```
