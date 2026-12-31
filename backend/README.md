# OPV AI Connect — Authentication Backend

Clean, modular-monolith authentication service built with FastAPI, Pydantic, PyMongo (async), and a single unified background communication worker.

## Architecture

```text
backend/
  app/
    main.py            # FastAPI app, CORS, lifespan (DB init + unified worker)
    run.py             # Single startup command (`python -m app.run`)
    config.py          # Single Settings class loading `.env`
    database.py        # AsyncMongoClient, strict JSON Schema validators, indexes
    dependencies.py    # Bearer JWT + session + step-up dependencies
    auth/
      models.py        # Normalization (email, E.164 phone, country, website)
      security.py      # CSPRNG OTP, HMAC-SHA256, Fernet CryptoBox, JWT, CSRF
      schemas.py       # Strict Pydantic request/response contracts
      repository.py    # Async PyMongo data access
      service.py       # Registration, login, profile, contact changes, sessions
      router.py        # `/api/v1/auth/*` and `/api/v1/health/*`
    communication/
      email.py         # Resend HTTPS transport + MockEmailSender
      sms.py           # 2Factor Custom OTP transport + MockSmsSender
      service.py       # Encrypted outbox enqueueing + provider factories
      worker.py        # Single background worker with atomic lease & retries
      templates/       # Branded HTML/text OTP & security notice emails
  tests/
    unit/              # Fast offline unit tests
    integration/       # Real MongoDB replica-set E2E tests
```

## Quick Start

1. Copy `.env.example` to `.env` and set `MONGODB_URI`, `MONGODB_DATABASE`, and independent secrets (`AUTH_JWT_SECRET`, `AUTH_OTP_SECRET`, `AUTH_DELIVERY_ENCRYPTION_KEY`).
2. Start both the API server and the unified communication worker with one command:

```powershell
.\.venv\Scripts\python.exe -m app.run
```

For offline local testing with in-memory mock email and SMS providers:

```powershell
.\.venv\Scripts\python.exe -m app.run --mock
```

## Verification

```powershell
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m mypy app tests
$env:OPV_RUN_LOCAL_RS_TEST='true'
.\.venv\Scripts\python.exe -m pytest -v
```
