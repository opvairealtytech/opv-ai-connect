# Isolated secure communication pilot

This procedure prepares a disposable local MongoDB replica set for passwordless
authentication tests. It does not configure Atlas, send email or SMS, or enable
2Factor live delivery. Keep the existing `opv-local-rs` and
`opv-runtime-qual-rs` containers unchanged; the pilot uses only the new
`opv-communication-pilot-rs` container.

## Schema versions and migration sequence

The current auth schema requirement is **V6**, not V5. The earlier V5 statements
in the authentication and development guides were stale. `app.db.initialization`
is the consolidated V1-V6 initializer and rejects a database marked with a
version newer than 6. There are no separate V1-V5 CLI runners.

| Version | Current implementation |
| --- | --- |
| V1 | Original application collections; no standalone V1 migration runner is present. |
| V2 | Registration profile/lifecycle fields, email verification tokens, audit events, rate limits and indexes. |
| V3 | OTP challenge and session validators. |
| V4 | Durable OTP delivery outbox. |
| V5 | Generation-fenced active OTP challenges and outbox generation. |
| V6 | Current consolidated auth/application baseline; explicit V5-to-V6 migration tests cover the backfill and version marker. |
| V7 | Organization-create idempotency (`migrate_v7`). |
| V8 | Organization invitations and delivery outbox (`migrate_v8`). |
| V9 | Agent-builder collections (`migrate_v9`). |
| V10 | Persistent agent knowledge collections (`migrate_v10`). |

The V7-V10 migrations advance the same marker in order, V6 → V7 → V8 → V9 →
V10. They are additive feature migrations, not prerequisites for the
email-registration OTP pilot. The pilot intentionally initializes only V6;
do not apply V7-V10 or use the V6 initializer against a database already at a
later version. A full-platform database requires its own reviewed migration
sequence and operators.

## Local isolation and certificate handling

`docker-compose.communication-pilot.yml` defines only the pilot service:

- MongoDB 8.0, single-member `rs0`, with transaction support.
- Host port `27018` published only on `127.0.0.1`.
- A dedicated bridge network with outbound IP masquerading disabled.
- `--auth`, a generated internal keyfile, `--tlsMode requireTLS`, and a local
  server certificate. No TLS bypass is configured.
- `/data/db`, `/data/configdb`, and the internal keyfile use container tmpfs;
  no database volume or customer data is mounted.

`scripts.communication_pilot prepare` creates a local CA and server
certificate with IP SAN `127.0.0.1` and DNS SAN `localhost`. The CA private key,
server private key, generated database credentials and auth secrets are stored
only in the ignored `backend/.docker/communication-pilot` directory. The
Windows ACL is restricted to the current user and LocalSystem. The container
mounts the server bundle and public CA read-only; the CA private key is not
mounted. The bootstrap root account is removed after provisioning the three
scoped database identities. The setup command refuses port conflicts and
containers it does not own.

MongoDB verifies the server certificate against the local CA and requires
database authentication. Client certificates are not required. The Docker
bridge has no outbound masquerading; only `127.0.0.1:27018` is published on
the host.

Do not copy the generated private files, credentials, or MongoDB URIs into
source control, command history, logs, or shared environment files. The
database data is ephemeral: `stop` removes the container and discards tmpfs
data, while the local certificate/credential directory remains for this
user-only pilot. Removing or rotating those files requires stopping only the
pilot container and preparing a new isolated instance.

## Database identities

All users authenticate against `admin`; their custom roles are scoped to
`opv_ai_connect_dev`. The bootstrap identity is temporary.

| Identity | Scope |
| --- | --- |
| API | `users`, active OTP challenges, OTP delivery outbox, sessions, rate limits and audit events. No schema DDL, role management or delete actions. |
| Authentication worker | Read/insert users; read/update active challenges, delivery outbox and rate limits; insert audit events. No session or DDL rights. |
| Migration operator | V6-only `listCollections`, collection creation, validators/indexes, schema marker update, and required user backfill. No remove/drop, user/role administration, or validation bypass. |

The role definitions are generated from the V6 validator/index declarations
and are tested for database scoping and forbidden actions. The operator is
used for initialization and schema/permission verification. Normal API and
worker readiness checks use their own identities.

## Prepare, initialize, verify

From `backend`, use Python 3.13 and the locked environment. These commands do
not read or modify `.env`, `.env.worker`, or any other existing private env
file. They do not contact Atlas or a provider.

```powershell
.\.venv\Scripts\python.exe -m scripts.communication_pilot prepare
.\.venv\Scripts\python.exe -m scripts.communication_pilot initialize
.\.venv\Scripts\python.exe -m scripts.communication_pilot verify
```

`prepare` starts only the named pilot container, establishes `rs0`, and creates
the three generated least-privilege users. `initialize` invokes the existing
development-only `scripts.initialize_database --apply` code path with the
pilot migration URI and fixed `opv_ai_connect_dev` target. `verify` then:

1. Connects as all three users over TLS using the generated CA and verifies the
   server certificate/hostname, replica-set primary, and database
   authentication. It confirms anonymous and wrong-password access plus TLS-off
   connections fail.
2. Checks the recorded V6 marker, strict validators and every declared V6
   index and option.
3. Commits a synthetic, non-identifying rate-limit write transaction; the
   record has a short TTL and no customer identity.
4. Requires MongoDB Unauthorized (13) for API schema-marker writes, worker
   user updates, and migration deletes.
5. Starts the API with mock email and SMS disabled, and checks its database and
   liveness endpoints.
6. Runs the worker’s non-polling `--check` mode with mock email and SMS
   disabled. It connects and constructs the worker but does not claim or send
   any job.

The pilot worker does not use the Resend key during readiness verification.
Resend’s exact-recipient allowlist and the existing `--resend-once` flow remain
unchanged. 2Factor is disabled in this readiness configuration. Its explicit header-based
and dashboard Custom OTP URL transports require account/template confirmation,
a one-number allowlist, explicit worker flags and interactive one-shot
confirmation documented in
[authentication.md](authentication.md#2factor-custom-sms-otps). Do not enable
it as part of pilot preparation or readiness verification. The Custom OTP URL
contains the API key, destination and OTP; do not use it unless provider-side
request-path logging and retention are confirmed acceptable.

To leave the prepared database running for a separately approved test, do
nothing after verification. To stop only the pilot and discard its database:

```powershell
.\.venv\Scripts\python.exe -m scripts.communication_pilot stop
```

## Controlled real email OTP test (approval required)

Do not run this section without separate explicit approval for each email, one
consenting recipient, an approved domain-restricted sending-only Resend key,
and disabled open/click tracking. One approval does not authorize later sends.
Keep the API, worker and migration identities separate.
Use a secret manager to inject the Resend key and allowlist into the **worker
terminal only**; the launcher never stores them in the pilot credentials file.
Use only a single exact lowercase recipient in the JSON array. Do not start a
continuous Resend worker.

1. Start the API in one terminal. The wrapper supplies the API URI and auth
   secrets from the ACL-protected pilot directory and strips worker-only
   credentials:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.communication_pilot run-api --resend
   ```

2. From another terminal, POST `/api/v1/auth/register/request-otp` on
   `http://127.0.0.1:8000` with `channel: "email"`, a consenting email, the
   required registration fields, E.164 mobile number, and explicit terms
   acceptance. Keep the challenge ID only in local memory/console; do not
   transcript or log response bodies, IDs, OTPs, tokens, cookies, or headers.
3. In the worker terminal, have the secret manager inject `RESEND_API_KEY` and
   `RESEND_ALLOWED_RECIPIENTS`, then invoke the one-job wrapper. It prompts
   for that challenge ID with hidden input:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.communication_pilot run-resend-once
   ```

4. Check provider acceptance and inbox receipt separately. A normal worker
   exit means neither that the email reached the inbox nor that the OTP was
   verified.
5. The pilot OTP TTL is 120 seconds from challenge creation, when the
   registration request is queued; delivery does not start or reset the TTL.
   Provider latency consumes the challenge lifetime. The email's displayed
   expiration timestamp reflects that deadline. For an expiry case, submit the
   emailed code to `/api/v1/auth/register/verify-otp` after that timestamp and
   expect HTTP 400. If delivery arrives expired or too close to expiry, record
   the delivery delay and do not send a replacement without separate approval.
6. To test successful verification and replay rejection, request a fresh
   challenge after the 60-second resend cooldown, obtain separate approval for
   that email, and verify it before its displayed deadline. Re-submit the same
   challenge/code and expect rejection. An expiry test and a successful
   verification/replay test require separate delivered challenges. Do not
   print or persist the code or registration bearer.
7. Confirm a successfully email-verified registration remains
   `pending_phone_verification`. Do not request mobile delivery during this
   email-only pilot. Account activation and full access still require
   successful mobile verification.
8. Stop the API and revoke/remove pilot access after the approved test. If the
   pilot database is no longer needed, stop the pilot container to discard its
   tmpfs data. Investigate uncertain delivery outcomes before another send.

For the API contract, mandatory mobile-registration stage, resend behavior,
and passwordless invariants, see [authentication.md](authentication.md).
