# Guarded V10-to-V11 Development Atlas Rollout

This document is an operational plan only. No Atlas connection or migration
application is authorized by this repository or local test run.

## Target

- Environment: `development`
- Cluster: `opv-connect-dev.50wow18.mongodb.net`
- Database: `opv_ai_connect_dev`
- Temporary V11 identity: `opv_migration_v11_dev`

`scripts.migrate_v11` rejects wrong cluster, database, identity, auth
database, transport overrides, and URI options. Runtime `MONGODB_URI` must
not be set during migration.

## Backup and isolated restore rehearsal

1. Create a fresh V10 backup using approved MongoDB backup tooling outside
   application code and record its SHA-256 checksum:

```powershell
$backup = "v10-<UTC timestamp>"
# Create fresh V10 backup using approved Atlas/mongodump tooling.
Get-FileHash ".\backups\$backup.archive" -Algorithm SHA256
```

2. Restore into an isolated local disposable database named
   `opv_v11_restore_<32 lowercase hex>` and rehearse the migration:

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --inspect --restore opv_v11_restore_<32 hex>
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --apply --restore opv_v11_restore_<32 hex> --confirm-target opv_v11_restore_<32 hex>
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --inspect --restore opv_v11_restore_<32 hex>
```

## Least-privilege permissions

### V11 migration operator (`opv_migration_v11_dev`)

| Scope | Required actions | Explicitly excluded |
|---|---|---|
| `opv_ai_connect_dev` (db-level) | `listCollections` | `dropDatabase`, `grantRole`, `createUser` |
| `opv_schema_versions` | `find`, `update` (marker only) | `dropCollection`, `remove` |
| `provider_webhook_events` | `createCollection`, `createIndex`, `listIndexes` | `dropCollection`, `find`, `insert`, `remove` |
| `auth_otp_delivery_outbox`, `notification_outbox`, `organization_invitation_outbox` | `collMod` (strict validator update only) | `dropCollection`, `find`, `insert`, `update`, `remove` |

### Runtime API & webhook processing (`MONGODB_URI`)

| Scope | Required actions | Explicitly excluded |
|---|---|---|
| `provider_webhook_events` | `find`, `insert` (for `/api/v1/webhooks/resend` dedup) | `update`, `remove`, DDL, `collMod` |
| `auth_otp_delivery_outbox`, `notification_outbox`, `organization_invitation_outbox` | `find`, `insert`, `update` (for outbox + webhook status correlation) | `remove`, DDL, `collMod` |
| `opv_schema_versions` | `find` | `insert`, `update`, `remove`, DDL |

### Delivery workers (`AUTH_WORKER_MONGODB_URI`, notification, invitation)

- Each worker retains its existing scoped outbox/audit/rate-limit permissions;
  no worker requires access to `provider_webhook_events` or DDL/`collMod`.

## Controlled Atlas rollout sequence

1. **Offline dry-run:**

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --dry-run
```

2. **Read-only preflight inspection (with `MIGRATION_V11_MONGODB_URI` set, `MONGODB_URI` unset):**

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --inspect
```

3. **Guarded apply (only after fresh backup, checksum, isolated restore rehearsal, and explicit approval):**

```powershell
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --apply `
  --confirm-target opv_ai_connect_dev `
  --backup-and-restore-verified `
  --backup-sha256 <64 hex>
.\.venv\Scripts\python.exe -m scripts.migrate_v11 --inspect
```

4. **Revocation:** Immediately revoke/delete `opv_migration_v11_dev` after post-apply `--inspect` confirms `Verified source V11.` with zero missing components.
