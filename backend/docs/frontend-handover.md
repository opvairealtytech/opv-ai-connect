# Backend V11 Frontend Integration Handover

30 December 2026

This document is the current frontend integration handover for branch
`feature/backend-communication-providers`. The machine-readable contract is
[openapi-v11.json](openapi-v11.json) (43 HTTP paths, 43 component schemas); in
`development` and `testing` environments, the running API also serves the live
OpenAPI document at `/openapi.json`, Swagger UI at `/docs`, and ReDoc at
`/redoc` (disabled in `staging` and `production`).

## Verification status

- **Local unit + replica-set suite:** Verified against local MongoDB `rs0`
  with mocked external providers (`ruff check`, `ruff format --check`, `mypy`,
  `pip check`, `scripts.lock` 44/44 pins, and full `pytest`).
- **Live Atlas V11 qualification (RQ3B):** All 11 E2E groups passed against
  development Atlas `opv_ai_connect_dev` (schema V11) with least-privilege
  runtime identities and mocked email/SMS providers.
- **Manual Real-World Atlas V11 + Live Provider Qualification (RQ4A):** Passed
  end-to-end against `opv_ai_connect_dev` (schema V11) using real Resend email
  OTPs and controlled one-shot `2factor_custom_live` (`OPV_PRORTAL`) SMS OTPs
  (registration, email & mobile login, email & mobile contact change,
  old-contact rejection, session refresh & revocation, organization & agent
  create/edit/publish, and restart persistence).

## Quick start & CORS configuration

Run from `backend` on Windows with Python 3.13:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m app.main
```

- **Default base URL:** `http://127.0.0.1:8000/api/v1`
- **CORS (`app/main.py`):**
  - `allow_origins`: Exact browser origins from `CORS_ORIGINS` (JSON array,
    no trailing slashes, e.g. `["http://localhost:3000"]`).
  - `allow_credentials`: `true` (required for `opv_refresh` and `opv_csrf`
    cookies; frontend requests must use `credentials: "include"`).
  - `allow_methods`: `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`.
  - `allow_headers`: `Authorization`, `Content-Type`, `X-CSRF-Token`,
    `Idempotency-Key`.
  - `expose_headers`: `X-Request-ID`.

## Error response format

All `4xx`/`5xx` errors (including `422` validation errors and `503` database
errors) return a sanitized JSON envelope without internal stack traces or
field-level validation details:

```json
{
  "error": {
    "status": 422,
    "message": "Unprocessable Entity",
    "request_id": "a1b2c3d4e5f64789a0b1c2d3e4f5a6b7"
  }
}
```

Validate form fields client-side and surface `error.message` plus
`error.request_id` for support diagnostics.

## Passwordless authentication & onboarding

### Registration (two-stage)

1. `POST /api/v1/auth/register/request-otp` (public):
   `RegistrationEmailOtpRequest` (`channel: "email"`, `email`, `first_name`,
   `last_name`, `country_code`, `company_website`, `phone_number` E.164,
   `marketing_consent`, `terms_accepted: true`) → `202` `OtpAcceptedResponse`
   (`{"status": "accepted", "challenge_id": "..."}`).
2. `POST /api/v1/auth/register/verify-otp` (public):
   `VerifyOtpRequest` (`challenge_id`, `code` 6 digits) → `200`
   `AuthTokenResponse` with `onboarding_status: "pending_phone_verification"`,
   `access_token`, `expires_in`, `csrf_token`, and `opv_refresh`/`opv_csrf`
   cookies.
3. `POST /api/v1/auth/register/request-otp` (Bearer token):
   `RegistrationPhoneOtpRequest` (`{"channel": "phone"}`) → `202`
   `OtpAcceptedResponse`.
4. `POST /api/v1/auth/register/verify-otp` (Bearer token):
   `VerifyOtpRequest` → `200` `AuthTokenResponse` with
   `onboarding_status: "completed"`.

### Passwordless login

1. `POST /api/v1/auth/login/request-otp` (public):
   `LoginEmailOtpRequest` (`channel: "email"`, `email`) or
   `LoginPhoneOtpRequest` (`channel: "phone"`, `phone_number`) → `202`
   `OtpAcceptedResponse`.
2. `POST /api/v1/auth/login/verify-otp` (public):
   `VerifyOtpRequest` → `200` `AuthTokenResponse` + `opv_refresh` (HttpOnly)
   and `opv_csrf` cookies.

### OTP expiration, resend & rate limits

- **TTL (`auth_otp_ttl_seconds`):** `300` seconds default (`60`–`900`).
- **Max attempts (`auth_otp_max_attempts`):** `5` attempts per challenge.
- **Resend cooldown (`auth_otp_resend_cooldown_seconds`):** `60` seconds
  default (`30`–`600`). Re-requesting supersedes prior pending challenges.
- **Rate limits:** `5` per identity and `20` per IP per `900`-second window
  (`429 Too Many Requests`).

### Session & token handling

- Send `Authorization: Bearer <access_token>` (keep in memory, not
  `localStorage`).
- `POST /api/v1/auth/refresh`: Requires `opv_refresh` cookie, `opv_csrf`
  cookie, `Origin` header, and `X-CSRF-Token` matching `opv_csrf`. Rotates
  both cookies on every call.
- `POST /api/v1/auth/csrf`: Bootstraps/refreshes `opv_csrf` and returns
  `{"csrf_token": "..."}`.
- `GET /api/v1/auth/me`, `GET /api/v1/auth/sessions`,
  `POST /api/v1/auth/sessions/{session_id}/revoke`,
  `GET /api/v1/auth/login-history`, `POST /api/v1/auth/logout`,
  `POST /api/v1/auth/logout-all`.

### Step-up & contact-change workflows

1. `POST /api/v1/auth/step-up/request-otp` (`{"channel": "email" | "phone"}`)
   and `POST /api/v1/auth/step-up/verify-otp` (`VerifyOtpRequest`) → `200`
   `StepUpVerifiedResponse`.
2. `POST /api/v1/auth/contact-change/request` (`purpose: "email" | "mobile"`,
   `new_identity`) → `200` `ContactChangeResponse` (`stage: "existing"`).
3. `POST /api/v1/auth/contact-change/verify` (`operation_id`, `challenge_id`,
   `code`) for `"existing"`, then again for `"new"` → `"completed"`.
4. `POST /api/v1/auth/contact-change/resend` and `/cancel`.

## Organizations, RBAC, invitations & agents

- **Organizations:** `POST /api/v1/organizations` (supports `Idempotency-Key`
  header), `GET /api/v1/organizations`, `GET/PATCH /api/v1/organizations/{id}`,
  `GET /api/v1/organizations/{id}/permissions`,
  `POST /api/v1/organizations/{id}/switch`.
- **Invitations & Members:** `POST/GET /api/v1/organizations/{id}/invitations`,
  `POST .../invitations/{invitation_id}/accept`, `/resend`, `/cancel`;
  `GET /api/v1/organizations/{id}/members`,
  `PATCH .../members/{membership_id}`, `POST .../suspend`, `/reactivate`,
  `/remove`; `GET /api/v1/organizations/{id}/roles`.
- **Built-in roles (`app/modules/roles/templates.py`):**
  - **Owner / Administrator:** `organization.read`, `organization.update`,
    `organization.delete` (Owner only), `members.read`, `members.invite`,
    `members.manage`, `roles.read`, `roles.manage`, `audit_logs.read`.
  - **Manager:** `organization.read`, `members.read`, `members.invite`,
    `roles.read`, `audit_logs.read`.
  - **Agent:** `organization.read`, `members.read`.
  - **Viewer:** `organization.read`, `members.read`, `audit_logs.read`.
- **AI Agents:** `POST/GET /api/v1/organizations/{id}/agents`,
  `GET/PUT .../agents/{agent_id}`, `POST .../publish` (query `?revision=`),
  `GET .../versions`, `GET .../versions/{version_id}`, `POST .../restore`,
  `POST .../archive`.
- **Backend-only webhook:** `POST /api/v1/webhooks/resend` (Svix HMAC-SHA256
  signed; not called by frontend).

## Staged passwordless registration

The registration UI is staged and mobile-number collection occurs only after
email verification:

1. `POST /api/v1/auth/register/check-email` checks whether an email is eligible
   without creating an account.
2. `POST /api/v1/auth/register/request-otp` accepts staged email registration
   details or `{channel:"phone",country_code,phone_number}` with the
   registration bearer.
3. `POST /api/v1/auth/register/verify-otp` verifies email or mobile and issues
   the registration bearer or full session respectively.
4. `POST /api/v1/auth/register/change-email` accepts a challenge ID and
   corrected email before email verification.
5. `POST /api/v1/auth/register/change-phone` accepts `{country_code,
   phone_number}` with the registration bearer before mobile verification.
6. `GET /api/v1/auth/register/status` returns the current registration state
   and active challenge IDs to a registration bearer.

The frontend stores the challenge ID explicitly through the staged flow and
uses a registration bearer between email and mobile verification. It does not
store OTP codes or passwords. Refresh-safe status uses the existing registration
session and refresh cookie contract.

Legacy initial registration requests that include `phone_number` remain
accepted for compatibility. New UI submissions use staged email-only details.
The backend preserves existing OTP cooldowns, rate limits, outbox leases,
challenge generation fencing and encrypted payload cleanup.

## Unavailable / incomplete features

Do not build frontend screens against these yet—their backend module
directories are currently empty stubs with no HTTP endpoints:
- `analytics`, `api_keys`, `billing`, `calling`, `campaigns`, `contacts`,
  `whatsapp`, and public/unauthenticated agent runtime chat endpoints.
- Knowledge base HTTP management endpoints (`knowledge` currently exposes
  repository/eligibility primitives only, pinned via agent configuration).

## Production readiness limitations

1. **SMS provider:** `2factor_custom_live` embeds the API key in the URL path
   and is restricted to `environment == "development"`. Production requires
   `2factor_live` (header-authenticated + approved DLT template) or another
   production SMS provider. Live 2Factor status polling/webhooks remain disabled.
2. **Resend & secrets:** Production Resend domain, API keys, and
   `RESEND_WEBHOOK_SECRET` must be provisioned per environment via secret
   management.
3. **Deployment & QA:** Production HTTPS/reverse-proxy `SameSite`/cookie
   topology, deployed `CORS_ORIGINS`, live-provider load/concurrency tests, and
   cross-browser E2E tests remain pending before production cutover.
