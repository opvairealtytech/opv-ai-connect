# OPV AI Connect — Authentication & Development Guide

## 1. Architecture
A single-process FastAPI modular monolith (`backend/app/`) paired with the Next.js App Router frontend (`frontend/src/`):
- **Backend**:
  - `app/main.py` — FastAPI app, explicit CORS, lifespan (DB schema init + unified `CommunicationWorker`).
  - `app/run.py` — Single startup command (`python -m app.run`).
  - `app/config.py` — Single `Settings` model loading `backend/.env`.
  - `app/database.py` — `MongoDatabase` (TLS + transactions) and idempotent `ensure_auth_schema()`.
  - `app/dependencies.py` — `get_current_principal` and `require_recent_auth`.
  - `app/auth/` — `models.py`, `security.py`, `schemas.py`, `repository.py`, `service.py`, `router.py`.
  - `app/communication/` — `email.py` (Resend + Mock), `sms.py` (2Factor + Mock), `service.py`, `worker.py`, `templates/email.py`.

## 2. Environment Configuration
Only two environment files exist per side:
- Backend: `backend/.env` and `backend/.env.example`
- Frontend: `frontend/.env.local` and `frontend/.env.example`

Required backend variables (no secret values shown):
- `MONGODB_ENABLED`, `MONGODB_URI`, `MONGODB_DATABASE` (plus optional `AUTH_WORKER_MONGODB_URI` for a least-privilege worker identity)
- `AUTH_JWT_SECRET`, `AUTH_OTP_SECRET`, `AUTH_DELIVERY_ENCRYPTION_KEY`
- `CORS_ORIGINS`, `HOST`, `PORT`
- `COMMUNICATION_WORKER_ENABLED`, `AUTH_EMAIL_PROVIDER` (`mock` | `resend`), `AUTH_SMS_PROVIDER` (`mock` | `2factor`)
- Live provider credentials when enabled: `RESEND_API_KEY`, `RESEND_ALLOWED_RECIPIENTS`, `TWOFACTOR_API_KEY`, `TWOFACTOR_TEMPLATE_NAME`, `TWOFACTOR_ALLOWED_NUMBERS`

## 3. Database Collections (MongoDB)
Initialized automatically with strict `$jsonSchema` validators and indexes:
- `users` (unique `email_hash`, unique `phone_hash`)
- `pending_registrations` (unique `registration_token_hash`, TTL on `expires_at`)
- `otp_challenges` (TTL on `expires_at`, lookup indexes)
- `sessions` (unique `refresh_token_hash`, user lookup, TTL on `expires_at`)
- `contact_change_requests` (user lookup, TTL on `expires_at`)
- `communication_outbox` (unique `idempotency_key`, poll index, partial TTL on `sent`/`failed`)
- `auth_audit_events` (user + event history indexes)
- `rate_limits` (unique `key`, TTL on `expires_at`)

## 4. API Endpoints (`/api/v1`)
- Health: `GET /health/live`, `GET /health/database`
- Registration: `POST /auth/register/check-email`, `POST /auth/register/start`, `GET|POST /auth/register/resume`, `POST /auth/register/verify-email`, `PUT /auth/register/details`, `POST /auth/register/change-email`, `POST /auth/register/phone`, `POST /auth/register/change-phone`, `POST /auth/register/resend`, `POST /auth/register/verify-phone`
- Login & Session: `POST /auth/login/request-otp`, `POST /auth/login/verify-otp`, `POST /auth/csrf`, `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/logout-all`
- Profile & Security: `GET /auth/me`, `PUT|PATCH /auth/me`, `GET /auth/sessions`, `POST /auth/sessions/{session_id}/revoke`, `GET /auth/login-history`, `POST /auth/step-up/request-otp`, `POST /auth/step-up/verify-otp`, `POST /auth/contact-change/request`, `POST /auth/contact-change/verify`, `POST /auth/contact-change/cancel`

## 5. Startup Commands
Backend (API + unified communication worker):
```powershell
Set-Location C:\Users\manda\opv-ai-connect\backend
.\.venv\Scripts\python.exe -m app.run
# Or with mock providers:
.\.venv\Scripts\python.exe -m app.run --mock
```
Frontend:
```powershell
Set-Location C:\Users\manda\opv-ai-connect\frontend
npm run dev
```

## 6. Automated & Real-World Testing
Backend:
```powershell
Set-Location C:\Users\manda\opv-ai-connect\backend
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m mypy app tests
$env:OPV_RUN_LOCAL_RS_TEST='true'
.\.venv\Scripts\python.exe -m pytest -v
```
Frontend:
```powershell
Set-Location C:\Users\manda\opv-ai-connect\frontend
npm run lint
npm run typecheck
npm run test:unit
npx playwright test --project=chromium
```
For controlled real-world testing, configure `RESEND_API_KEY`, `RESEND_ALLOWED_RECIPIENTS`, `TWOFACTOR_API_KEY`, `TWOFACTOR_TEMPLATE_NAME`, and `TWOFACTOR_ALLOWED_NUMBERS` in `backend/.env`, set `AUTH_EMAIL_PROVIDER=resend` and `AUTH_SMS_PROVIDER=2factor`, and start both backend and frontend.
