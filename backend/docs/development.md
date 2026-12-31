# Windows development

From the repository root in PowerShell, use Python 3.13. Skip creation if
the existing environment already reports the correct version.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -m pip check
if (!(Test-Path .env)) { Copy-Item .env.example .env }
$env:MONGODB_ENABLED = "false"
$env:AUTH_ENABLED = "false"
.\.venv\Scripts\python.exe -m app.main
```

The explicit process-level overrides are intentional: they prevent a local
`.env` from unexpectedly connecting to MongoDB or enabling authentication.
This health-only mode does not support OTP login. Use Ctrl+C to stop. The
module launcher disables raw access logs to keep query strings out of logs.
In a second terminal run the following checks.

```powershell
.\.venv\Scripts\python.exe -m scripts.health_check
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m pytest
```

## Settings

Process variables override .env. APP_NAME and APP_VERSION set API metadata.
ENVIRONMENT accepts development, testing, staging or production. DEBUG defaults
to false and production rejects true. API_PREFIX defaults to /api/v1.
Set CORS_ORIGINS to a JSON array of exact browser origins without trailing
slashes. It defaults to empty. LOG_LEVEL accepts DEBUG, INFO, WARNING, ERROR
or CRITICAL. HOST and PORT default to 127.0.0.1 and 8000.
Keep .env local. The smoke check uses loopback and the configured port.

MongoDB is disabled by default. To enable it locally, edit only your ignored
`.env`: set `MONGODB_ENABLED=true`, replace `MONGODB_URI` with your own Atlas
connection URI, and leave TLS certificate verification enabled. Never put
credentials in source control, frontend configuration or command history.
Defaults and troubleshooting are documented in [database.md](database.md).

The default test suite uses mocks and requires no MongoDB credentials or
database network access. Live Atlas smoke and development CRUD tests are
separate and skipped unless explicitly opted into; see
[database.md](database.md) for their commands.

Passwordless authentication requires a separately authorized and prepared
local MongoDB deployment, schema version 6, configured delivery providers and
secrets. Do not enable it against a shared or production database without
explicit approval. The API and `python -m scripts.auth_delivery_worker` run as
separate processes.
The API reads `.env` and uses `MONGODB_URI`; the worker reads `.env.worker` and
uses `AUTH_WORKER_MONGODB_URI`. The migration CLI reads `.env.migration` and
uses `MONGODB_MIGRATION_URI`. Keep each URI distinct; see
[authentication.md](authentication.md#separate-database-identities) for
least-privilege scopes and the no-fallback configuration check.
Transactional contact-change and invitation delivery use their own
`.env.notification-worker` and `.env.invitation-worker` settings files and
worker identities; see [transactional-email.md](transactional-email.md).
See [authentication.md](authentication.md) for the settings and API contract.
For the TLS-authenticated, loopback-only communication test database, follow
the [isolated communication pilot](communication-pilot.md), not the disposable
plain replica-set fixture.

## Offline Resend OTP checks

Keep the API and worker disabled or on mock providers during development.
The Resend tests replace the HTTPS connection and use generated synthetic
inputs. They need no provider account or sending credential. Run from backend
with both Atlas opt-ins disabled.

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST = "false"
$env:OPV_RUN_ATLAS_CRUD_TEST = "false"
.\.venv\Scripts\python.exe -m pytest tests/unit/test_resend_otp.py
```

With the disposable loopback rs0 fixture running and its local opt-in set,
the integration cases in `tests/integration/test_local_replica_set.py` can
be selected with `-k resend_otp_outbox`. They exercise the encrypted queue,
retry, lease loss, expiration and terminal cleanup with mocked HTTPS.
See [Resend email OTP delivery](authentication.md#resend-email-otp-delivery)
for the separate controlled-delivery configuration.

## Offline 2Factor checks

The offline SMS fixture and the distinct live pilot have separate gates. The
live path is disabled by default; all tests use generated fixtures and mocked
HTTPS. Do not edit private environment files or use provider credentials. From
backend, with the existing disposable loopback rs0 running, use:

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST = "false"
$env:OPV_RUN_ATLAS_CRUD_TEST = "false"
$env:OPV_RUN_LOCAL_RS_TEST = "true"
$env:OPV_LOCAL_RS_URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
.\.venv\Scripts\python.exe -m pytest tests/unit/test_twofactor_otp.py
.\.venv\Scripts\python.exe -m pytest tests/unit/test_twofactor_live.py
.\.venv\Scripts\python.exe -m pytest tests/unit/test_twofactor_custom_live.py
.\.venv\Scripts\python.exe -m pytest tests/integration/test_local_replica_set.py -k twofactor
```

See the [2Factor security gate](authentication.md#2factor-custom-sms-otps)
before planning any controlled delivery.

## Transactional email workers

The notification and invitation workers use separate settings files and
provider selectors. Both default to mock delivery; the API does not receive
their Resend credentials. See [Resend transactional email](transactional-email.md)
for the supported event scope, encrypted retry payloads, focused tests and
the approval-gated one-message procedure.

## Combined delivery pilot

Run from `backend` with the existing disposable loopback rs0 ready. The
integration tests create isolated databases, use synthetic credentials and
mock both HTTPS connections. No running app or worker process is needed.

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST = "false"
$env:OPV_RUN_ATLAS_CRUD_TEST = "false"
$env:OPV_RUN_LOCAL_RS_TEST = "true"
$env:OPV_LOCAL_RS_URI = "mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_local_replica_set.py -k "combined_otp_pilot or resend_claim_is_scoped or twofactor_otp_outbox or twofactor_live"
```

### Future approved email-only pilot

Do not execute with a real credential until approved. Use a dedicated,
already provisioned non-customer TLS MongoDB replica set, never live Atlas
or the plain test fixture. The application forces TLS. Use separate API and
worker identities scoped to this isolated database. Start with empty queues
and no other worker. Keep provider tracking and HTTP payload tracing off.
Use fresh process environments supplied by a secret manager. Do not put
secrets in commands, shared environment files or history.

Both processes need `ENVIRONMENT=development`, `DEBUG=false`, `AUTH_ENABLED=true`,
`MONGODB_ENABLED=true`, the same isolated `MONGODB_DATABASE`, distinct
`AUTH_JWT_SECRET` and `AUTH_OTP_SECRET` (each at least 32 characters),
and a valid `AUTH_DELIVERY_ENCRYPTION_KEY`. Share these authentication
values between the two processes. Set `AUTH_EMAIL_PROVIDER=resend`,
`AUTH_EMAIL_FROM=noreply@opvaiconnect.com` and `AUTH_SMS_PROVIDER=disabled`.
Use `MONGODB_URI` only for the API and `AUTH_WORKER_MONGODB_URI` only for
the worker. Supply only the worker with `RESEND_API_KEY` and
`RESEND_ALLOWED_RECIPIENTS`. Set the latter to a JSON array with the single
consenting address. Keep `RESEND_TIMEOUT_SECONDS=10` initially.

In the API terminal use the loopback listener, and a trusted HTTPS proxy for
browser cookie checks. Keep the approved browser origin in `CORS_ORIGINS`.

```powershell
$env:HOST = "127.0.0.1"
$env:PORT = "8000"
.\.venv\Scripts\python.exe -m app.main
```

Request one email OTP. In a separate worker terminal run the command below
and enter only that response's challenge ID at the hidden prompt.

```powershell
.\.venv\Scripts\python.exe -m scripts.auth_delivery_worker --resend-once
```

Check sanitized job status, provider acceptance and actual inbox receipt
separately. Confirm the approved sender, expiry, no tracking, no sensitive
telemetry and terminal cleanup. A retry requires selecting the same job
after its scheduled delay within its original TTL. Investigate uncertainty
before any further test. Stop the API with Ctrl+C and remove pilot access.
The email-only registration test stops at the registration bearer.

### End-to-end acceptance sequence

Run this sequence offline now. A real combined run additionally requires
the [SMS gate](authentication.md#gate-before-a-controlled-live-pilot),
separate approval and a reviewed live implementation. Use the versioned
`/api/v1/auth` prefix, a consenting test identity and a client that does
not log bodies, cookies or token headers.

1. POST `/register/request-otp` for email with the registration fields and
   explicit terms acceptance. POST `/register/verify-otp` with challenge ID
   and code. Confirm pending status, registration-only access and no refresh.
2. Use the registration bearer for both registration routes with phone
   request channel `phone`. Confirm verification without that bearer fails.
   Only successful mobile verification after email verification activates
   the user and issues full access with secure refresh and CSRF cookies.
3. Exercise `/login/request-otp` and `/login/verify-otp` separately with
   email and phone. Reject replay and expiration. Verify immediate repeats
   within the cooldown window return 429 without a second submission.
   Test quota exhaustion, lease loss and uncertain responses offline only.
4. POST `/refresh` with the approved Origin, both cookies and matching
   `X-CSRF-Token`. Check token rotation, reject reuse and log out. Inspect
   only safe status flags for cleared ciphertext, digest and lease fields.
   The combined automated test exercises the service layer. Browser cookie
   behavior and actual carrier delivery still require separate validation.

## Updating the dependency lock

Edit project.dependencies or project.optional-dependencies.dev in pyproject.toml.
Use Python 3.13 on Windows to include Windows-specific dependencies such as
colorama. The resolver needs package index access. It ignores installed packages
and uses existing pins as constraints. For an intentional upgrade, remove only
the affected pins before resolving. Review any resolver conflict before changing
additional constraints. Avoid pip freeze, which snapshots the current environment
and can silently omit declared dependencies.

From the repository root, choose an unused temporary environment name.

```powershell
py -3.13 -m venv .venv-lock
$python = ".\.venv-lock\Scripts\python.exe"
& $python scripts/lock.py --write
if ($LASTEXITCODE) { throw "Resolution failed" }
git diff -- requirements.lock
& $python -m pip install --only-binary=:all: -r requirements.lock
if ($LASTEXITCODE) { throw "Installation failed" }
& $python -m pip check
& $python scripts/lock.py
& $python -c "import fastapi, pydantic_settings"
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m mypy
& $python -m pytest
```

Review the diff and submit the lock with the declaration changes. CI resolves
the declared graph on both systems and rejects missing or incompatible pins.
Windows also rejects unused pins. Linux permits extra Windows-only packages.
Remove only the temporary environment you created after verification.

## Persistent authenticated development

See [the local runtime guide](development-runtime.md) for normal startup, isolated frontend mocks, Atlas credential entry and one-shot workers.
