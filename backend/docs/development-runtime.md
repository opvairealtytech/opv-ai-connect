# Persistent development runtime on Windows

Run these commands in PowerShell from the backend directory with Docker Desktop
running. The pinned Python 3.13 environment and the local mongo:8.0 image are
required. See [development](development.md) for the Python setup. No command
in the startup or check sections sends a message. Worker commands that can
deliver are listed separately.

## Normal development

Use a new PowerShell tab for each long-running process. The usual app.main
command loads .env, so remove old health-only overrides from that shell first.
The profile launcher below instead ignores inherited application settings in
its own process.

~~~powershell
Set-Location C:\Users\manda\opv-ai-connect\backend
.\.venv\Scripts\python.exe -m scripts.dev_replica
.\.venv\Scripts\python.exe -m scripts.dev_runtime check
.\.venv\Scripts\python.exe -m scripts.dev_runtime run api
~~~

For a unified isolated mock startup, use:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime start
~~~

This starts the API and OTP, notification and invitation mock workers as
separate child processes, waits for local API health, and terminates all
four processes on Ctrl+C or process failure. It never enables live providers
and never reads or accepts provider keys.

The normal API binds to 127.0.0.1 on port 8000. Alternatively, in a clean
shell with no overrides, run:

~~~powershell
.\.venv\Scripts\python.exe -m app.main
~~~

The profiles on this machine are already installed. For initial local setup
with an existing private .env containing the three real persistent auth
secrets and a placeholder database URI, run scripts.dev_replica first and then:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime local
~~~

The installer preserves AUTH_JWT_SECRET, AUTH_OTP_SECRET and
AUTH_DELIVERY_ENCRYPTION_KEY. It refuses to silently switch an existing
remote URI to local. The normal API queues Resend and 2Factor custom OTP
jobs. It holds no sending key. The .env.worker base disables both providers.
A bare worker cannot drain the queue. Check OTP worker connectivity with:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.auth_delivery_worker --check
~~~

Readiness checks authenticate and read the schema marker or a nonmatching
outbox ID. They never claim jobs. API health in a second terminal:

~~~powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/database
~~~

The local service uses its own project, named volumes, loopback port 27020,
authenticated rs0 and a private CA. It initializes the V6-V11
authentication, organization, agent and communication database schemas.
No test, communication-pilot or Atlas database is initialized here.
Keep .docker/dev-runtime and the Docker volumes together. Do not remove
volumes or keys to troubleshoot. The bootstrap admin is dropped after setup.
Run scripts.dev_replica again to start the service after restarting Docker.
Stop only this service with:

~~~powershell
docker compose --env-file NUL --project-name opv-dev-runtime -f docker-compose.dev-runtime.yml stop
~~~

## Frontend developer with mocked delivery

Do not share private files. On another Windows workstation install the locked
backend dependencies, use the approved local Docker image, and run these
commands from its backend directory. No normal .env or Atlas login is needed.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_replica
.\.venv\Scripts\python.exe -m scripts.dev_runtime local --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime check --mock
~~~

Run each of these four commands in a separate terminal:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime run api --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run otp --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run notification --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run invitation --mock
~~~

Use http://127.0.0.1:8001/api/v1 with the developer UI on
http://127.0.0.1:3000 or http://localhost:3000. Prefer matching hostnames for
cookie tests. Use fictional data. The mock profile has its own persistent
auth secrets, separate database and scoped identities on the local replica.
Mock deliveries stay in worker memory. There is no OTP log, inbox endpoint,
fixed code or verification bypass. Use the mock-provider integration tests
for automated verification flows. Stop each process with Ctrl+C.

## Atlas development setup

Only use the approved development cluster. Atlas credentials must come from
the authorized database administrator. Request four distinct scoped users
for API, OTP, invitation and notification with the [documented role grants](authentication.md).
Keep schema migration credentials separate. Require TLS and restrict network
access to the approved development IP. Never paste a password, URI or key into
a shell command, chat, issue, sample file or frontend configuration.

Stop the normal API and workers before changing their settings. The following
command switches the normal profile to the pinned development Atlas target.
It prompts privately for each username and raw password, URL-encodes credentials
and asks for the public support address. No provider keys are requested.
It does not connect to Atlas, create users, grant permissions or migrate data.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime atlas
~~~

Only when Atlas access is authorized, check the four development connections
and then start the API. With Atlas profiles, `python -m scripts.dev_runtime check`
validates all four files offline, including distinct database identities and
matching authentication secrets. Only `check-atlas` probes Atlas readiness.
Local profiles still use `check` for local database readiness.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime check-atlas
.\.venv\Scripts\python.exe -m scripts.dev_runtime run api
~~~

Managed files are .env, .env.worker, .env.runtime-invitation and
.env.runtime-notification. The mock equivalents start with .env.frontend.
They are Git-ignored and restricted by Windows ACLs. They contain plaintext
local settings. Restrict workstation access and use disk encryption. Never
copy these files into another checkout. No provider key is stored in them.

## Provider credential setup

Do not place Resend or 2Factor credentials in `.env`, `.env.worker`,
`.env.runtime-notification`, or `.env.runtime-invitation`. Those files contain
provider-independent runtime settings only. The live delivery wrapper keeps
each key process-local and clears it after the one-shot command exits.

For a base profile, first verify all four database identities:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime check-atlas
~~~

Resend credentials are required only in the single worker process that will
send the explicitly selected job. The wrapper prompts privately for the exact
lowercase recipient and key, and enforces one recipient for the OTP, invitation
or notification worker. Use these commands only after separate approval for
one existing job:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime email otp
.\.venv\Scripts\python.exe -m scripts.dev_runtime email notification
.\.venv\Scripts\python.exe -m scripts.dev_runtime email invitation
~~~

The OTP command requires an existing challenge ID. The notification command
requires an existing notification ID. The invitation command requires an
existing invitation delivery ID. Each command requires an explicit typed
confirmation and exits after the selected attempt. It does not continuously
drain a queue.

For 2Factor, use only the existing custom-live, account-compatible, one-shot
SMS restriction:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime sms otp
~~~

The command requires:

- The exact approved `+91` Indian mobile twice.
- A separate explicit approval string.
- The approved `OPV_PRORTAL` template and account compatibility.
- A hidden 2Factor key.
- The existing challenge ID and final `SEND ONE 2FACTOR SMS` confirmation.

It never starts a continuous live SMS worker. Ambiguous outcomes require
manual status review before another attempt.

## Worker readiness without delivery

Verify only database and configuration readiness before starting normal
workers. These read-only checks do not claim, retry or send existing pending
jobs:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime check-atlas
.\.venv\Scripts\python.exe -m scripts.auth_delivery_worker --check
.\.venv\Scripts\python.exe -m scripts.notification_worker --check
.\.venv\Scripts\python.exe -m scripts.invitation_worker --check
~~~

For local mock workers, run each process in a separate terminal:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime run api --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run otp --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run notification --mock
.\.venv\Scripts\python.exe -m scripts.dev_runtime run invitation --mock
~~~

## Approved delivery only

For the normal local profile set the approved public support address before
queuing notification or invitation messages, then restart the API. Atlas
setup already collects this address.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime support
~~~

The following commands can send a real message. Run only the single command
for an explicitly authorized job. No live worker runs continuously.

~~~powershell
.\.venv\Scripts\python.exe -m scripts.dev_runtime email otp
.\.venv\Scripts\python.exe -m scripts.dev_runtime email notification
.\.venv\Scripts\python.exe -m scripts.dev_runtime email invitation
.\.venv\Scripts\python.exe -m scripts.dev_runtime sms otp
~~~

Use an interactive terminal. Hidden prompts may show nothing. Confirm the
exact authorized lowercase email or Indian E.164 mobile twice. Enter the
appropriate restricted worker key only at its hidden prompt. Select the
existing challenge ID, notification ID or invitation delivery ID privately.
Approve only that submission. Do not use shell history, command arguments or
persistent environment variables for keys. Exit clears process-local settings.

SMS uses development-only 2factor_custom_live, OPV_PRORTAL, the India guard,
one mobile, quota controls, circuit breaker and the existing one-shot
confirmation. Verify provider-side access-log redaction and current account
and template approval before use. The custom transport includes sensitive
values in the provider request path. Never enable HTTP tracing. On ambiguous
outcomes inspect status before any further action.
