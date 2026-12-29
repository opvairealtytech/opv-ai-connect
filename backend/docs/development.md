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
local MongoDB deployment, schema version 5, configured delivery providers and
secrets. Do not enable it against a shared or production database without
explicit approval. The API and `python -m scripts.auth_delivery_worker` run as
separate processes.
The API reads `.env` and uses `MONGODB_URI`; the worker reads `.env.worker` and
uses `AUTH_WORKER_MONGODB_URI`. The migration CLI reads `.env.migration` and
uses `MONGODB_MIGRATION_URI`. Keep each URI distinct; see
[authentication.md](authentication.md#separate-database-identities) for
least-privilege scopes and the no-fallback configuration check.
See [authentication.md](authentication.md) for the settings and API contract.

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
