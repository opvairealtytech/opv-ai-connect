# Phase E1.2 organization invitations and team management

V8 follows V7. The additive migration is implemented in
`app.db.migration_v8`; deploy and verify the schema before enabling these
handlers or workers. Existing experimental invitation records without
role_digest, generation or invited_by need separate operator review. There is
no automatic backfill. Serialize migration runs. V6 rejects newer versions and
V7 skips them before DDL.

## Database identities and exact actions

Keep existing authentication permissions separate. The table covers the
combined V7 organization and V8 invitation/team API. The API delta is
memberships update, invitation find/insert/update and outbox insert.
V7 creation also checks collection and index metadata at runtime.

| Resource | Organization and team API | Invitation worker |
| --- | --- | --- |
| Database | listCollections | none |
| opv_schema_versions | find | none |
| organization_creation_requests | find, insert, listIndexes | none |
| users | find | find |
| organizations | find, insert, update | find |
| memberships | find, insert, update | find |
| roles | find, insert | find |
| audit_logs | find, insert | insert |
| organization_invitations | find, insert, update | find |
| organization_invitation_outbox | insert | find, update |

Use distinct identities. Neither runtime identity needs deletes, DDL,
validation bypass, broad database roles or administrator privileges.

## Guarded V8 rollout

Only `scripts.migrate_v8` is the deployment runner. Do not use
`initialize_database` or the earlier rehearsal scripts for an Atlas upgrade.
Run from the backend root in PowerShell with Python 3.13. Stop on any nonzero
exit code. Review the plan and obtain explicit operator approval before apply.

### Temporary operator

Scope the dedicated user `opv_migration_v8_dev` to the approved development
cluster `opv-connect-dev.50wow18.mongodb.net` and database `opv_ai_connect_dev`.
Use the following MongoDB actions. The runner never creates identities.

| Resource | Inspection and verification | Additional actions for apply |
| --- | --- | --- |
| Database | listCollections | none |
| opv_schema_versions | find | update |
| organization_creation_requests | listIndexes | none |
| organization_invitations | listIndexes, find | createCollection, createIndex |
| organization_invitation_outbox | listIndexes, find | createCollection, createIndex |

The V7 partial-state check reads only an _id projection to detect data.
The marker update requires an existing V7 record and never upserts.
No collMod, insert, remove, drop, validation bypass, user administration
or broad database roles are required. Keep restore privileges separate.
Keep all application writers, workers and competing migration operators
stopped throughout migration and verification. DDL spans multiple commands.

### Offline plan

~~~powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m scripts.migrate_v8 --dry-run
~~~

With no arguments this also prints the plan without loading credentials
or connecting. The plan lists both collections and seven index names.

### Mandatory backup and isolated restore

Before any Atlas migration take a fresh, consistent V7 backup with the
existing read-only backup identity into the existing protected directory
outside Git. Record UTC, checksum, tool versions, counts, validators and
indexes. Verify the checksum before restoring. Keep the dump and restored
data restricted to authorized operators. Do not use the backup identity
for writes. Keep application/provider access to the restore disabled.

Generate the name once. Use that same value for the entire rehearsal.
Use the approved restore workflow to map only `opv_ai_connect_dev.*` to
`$restore.*` on the isolated loopback rs0. Verify the destination is
absent before restoring. Never restore over an existing database.
For a gzip mongodump archive, the following is an example after checksum
verification. Use the existing approved restore tooling for other formats.

~~~powershell
$restore = 'opv_v8_restore_' + [guid]::NewGuid().ToString('N')
$local = 'mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
$archive = Read-Host 'Full path to verified protected V7 gzip archive'
mongorestore --uri $local --archive="$archive" --gzip --stopOnError --nsInclude 'opv_ai_connect_dev.*' --nsFrom 'opv_ai_connect_dev.*' --nsTo "$restore.*"
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
& $python -m scripts.migrate_v8 --restore $restore --inspect
if ($LASTEXITCODE -ne 0) { throw 'Restore inspection failed' }
~~~

Check V7, the backup manifest and expected TTL differences. Inspect
the plan before proceeding. The runner only accepts this name pattern
and the hardcoded direct loopback replica set. It never restores, seeds
or deletes that database. Use the approved disposal process afterward.

~~~powershell
& $python -m scripts.migrate_v8 --restore $restore --apply --confirm-target $restore
if ($LASTEXITCODE -ne 0) { throw 'Rehearsal failed' }
& $python -m scripts.migrate_v8 --restore $restore --inspect
if ($LASTEXITCODE -ne 0) { throw 'Rehearsal verification failed' }
~~~

Repeat the local apply command to confirm a verified V8 no-op. Check V7
organization creation, Owner protection and authentication in isolation
using test accounts and mocks. Retain the evidence with the change record.
A synthetic fixture or empty rehearsal does not establish backup recoverability.

### Atlas inspection and separately authorized apply

Use ignored `.env.migration` or protected process variables. Explicitly set
`ENVIRONMENT=development`, `MONGODB_ENABLED=true`,
`MONGODB_DATABASE=opv_ai_connect_dev` and `MONGODB_MIGRATION_URI`.
The URI must use mongodb+srv, the pinned username and hostname above,
and a nonempty percent-encoded password (leave unreserved characters literal).
Use an empty database path or /opv_ai_connect_dev. Omit query options or
use exactly `retryWrites=true&w=majority`. The client uses TLS, admin
authentication and majority writes. Never pass credentials on the command line.
The following commands connect to Atlas and require separate authorization.

~~~powershell
& $python -m scripts.migrate_v8 --inspect
if ($LASTEXITCODE -ne 0) { throw 'Atlas preflight failed' }
~~~

Require a V7 source, verified backup and restored-data rehearsal, unchanged
source data since backup, and manual approval. The flag records an operator
attestation in the invocation. It cannot verify backup contents independently.

~~~powershell
& $python -m scripts.migrate_v8 --apply --confirm-target opv_ai_connect_dev --backup-and-restore-verified
if ($LASTEXITCODE -ne 0) { throw 'Stop and inspect before any retry' }
& $python -m scripts.migrate_v8 --inspect
if ($LASTEXITCODE -ne 0) { throw 'Post-migration verification failed' }
~~~

### Verification and recovery

Confirm V8, strict/error validators, five invitation and four outbox indexes
including _id_, and unchanged V7 metadata. The runner checks ordered keys,
names, uniqueness, partial filters and TTL against app/db/migration_v8.py
before advancing the marker and again afterward. Record the completion time
separately. The existing applied_at is preserved.

On interruption keep writes paused and rerun inspection on the same target.
At V7, only absent objects and matching empty partial collections are
resumable. After review repeat the same approved apply command. A valid V8
is read-only even on apply. Any other version, unexpected data, conflicting
definition or incomplete V8 requires investigation in isolation. Never
force a marker, drop a conflicting index, or run an older initializer.
For recovery restore the verified backup to a new isolated target, reconcile
changes since backup, and obtain approval before cutover. Revoke temporary
operator and restore grants, clear temporary credentials and network access,
and retain the protected backup and receipts according to retention policy.

## Synthetic local rehearsal

From the repository root in PowerShell, the first command prints the plan
offline. The second accepts only the fixed local rs0 endpoint on
127.0.0.1 port 27017, checks for a name collision, creates a disposable
database, runs V6, V7 and V8 twice at the V8 step, verifies indexes and
drops only the scratch database. These commands do not deploy a live schema.

~~~powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m scripts.rehearse_migration_v8
& $python -m scripts.rehearse_migration_v8 --apply
$env:OPV_RUN_ATLAS_CRUD_TEST = 'false'
$env:OPV_RUN_ATLAS_SMOKE_TEST = 'false'
$env:OPV_RUN_LOCAL_RS_TEST = 'true'
$env:OPV_LOCAL_RS_URI = 'mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
& $python -m pytest -rs
~~~

## Invitation worker

Use the ignored `.env.invitation-worker` or protected process settings, based
on `.env.invitation-worker.example`. The default `INVITATION_EMAIL_PROVIDER`
is `mock`. Keep this provider for ordinary development and automated tests.
The worker uses its separate `INVITATION_WORKER_MONGODB_URI` identity and the
same test-only `AUTH_DELIVERY_ENCRYPTION_KEY` as the API. Its database
connection requires certificate verification. Never reuse deployed signing
secrets. See [Resend transactional email](transactional-email.md) for the
worker-only Resend key, exact allowlist, separate one-shot mode and support
address requirements.

~~~powershell
& $python -m scripts.invitation_worker --once
& $python -m scripts.invitation_worker
~~~

The first command polls once. Stop the continuous mock worker with Ctrl+C.
In development/testing, Resend is restricted to `--resend-once`, a hidden
opaque delivery-ID prompt, a configured single-recipient allowlist and explicit
typed confirmation. A production/staging Resend worker requires an explicit
provider selection and worker-only key; the default remains mock. The provider
is email-only and does not send SMS. Monitor counts by status, expired
processing leases and the sanitized
`organization.invitation_delivery_pending`, `_sent` and `_failed` audit actions.
Avoid logging documents, ciphertext, recipient details, tokens or provider errors.

Invitations expire after seven days. Resend rotates the token, increments
resend_count and queues that generation without extending expiry. A unique
invitation_id and generation pair prevents duplicate jobs. Allow at most five
resends separated by 60 seconds. A role definition change requires a new invitation.
Suspended or removed memberships cannot be reactivated by accepting a token.

Workers claim a five-minute lease and allow up to five provider attempts with
a 30-second timeout and delays of 30, 60, 120 and 240 seconds. Expired leases
are reclaimable. Terminal jobs clear both ciphertext fields. Rendered subject,
text, HTML, and reply-to are encrypted at enqueue time and reused unchanged on
retry. Resend submissions stop after the 23-hour safety window within its
24-hour idempotency retention. Investigate failed jobs before issuing a fresh
invitation or authorized resend. Never reset attempts or replay stored payloads
manually. Cancellation and rotation invalidate queued generations. A send
already handed to a provider cannot be recalled. Resend deduplicates by the
stable opaque delivery ID; a crash after provider acceptance can precede the
MongoDB completion transaction.
