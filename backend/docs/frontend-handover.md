# Phase G3 Frontend Integration Handover

26 December 2026

This document is the frontend handover. It complements, rather than repeats,
the earlier G1 audit. The final machine-readable contract is
[openapi-g2.json](openapi-g2.json); for development/testing, the running API
also exposes its live generated contract at `/openapi.json`.

## Verification status

The G2 frontend guide and `docs/openapi-g2.json` match the current runtime
application contract: both exports contain 35 paths and 38 application
operations (36 component schemas), and a fresh runtime export from the current
code matched `openapi-g2.json` for `paths`, `components`, `info`, and `servers`
after JSON parsing. The live export was
generated with testing settings and database disabled; database-backed behavior
still depends on the runtime fixtures/configuration described below.

The baseline rerun in this workspace was **351 passed, 2 skipped, 0 failed,
1 warning** (Starlette/FastAPI TestClient httpx deprecation) in 73.45 seconds.
The two skips are the opt-in Atlas smoke and CRUD tests. The local replica-set
tests ran in the focused and full reruns.

## Quick start

Run from the repository root on Windows with Python 3.13.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.lock
Copy-Item .env.example .env  # if no .env exists
.\.venv\Scripts\python.exe -m app.main
```

The API default base URL is `http://127.0.0.1:8000/api/v1`. Swagger UI is
available at `http://127.0.0.1:8000/docs`, ReDoc at
`http://127.0.0.1:8000/redoc`, and the OpenAPI document at
`http://127.0.0.1:8000/openapi.json` in development and testing.
Production disables `/openapi.json`; publish a reviewed copy/deployment
contract separately if production Swagger is required.

Required for normal local backend startup:

- `ENVIRONMENT`
- `API_PREFIX`
- `CORS_ORIGINS`
- `HOST`
- `PORT`
- `MONGODB_ENABLED`

MongoDB/auth-enabled deployments also require as applicable:

- `MONGODB_URI`, `MONGODB_DATABASE`
- `AUTH_ENABLED`
- `AUTH_JWT_SECRET`
- `AUTH_OTP_SECRET`
- `AUTH_DELIVERY_ENCRYPTION_KEY`
- `AUTH_EMAIL_PROVIDER`, `AUTH_SMS_PROVIDER`

Provider-specific settings include `AUTH_SMTP_HOST`, `AUTH_SMTP_PORT`,
`AUTH_SMTP_USERNAME`, `AUTH_SMTP_PASSWORD`, `AUTH_EMAIL_FROM`,
`AUTH_SMS_URL`, `AUTH_SMS_TOKEN`, and `AUTH_SMS_SENDER`. Worker and migration
processes use the separate variables shown in
[`.env.worker.example`](../.env.worker.example),
[`.env.migration.example`](../.env.migration.example), and
[authentication.md](authentication.md). Process variables override `.env`.
Never copy secrets into frontend configuration or source control.

## Browser and API conventions

Set `CORS_ORIGINS` to exact canonical scheme, host and port values, for example
`["http://localhost:5173"]` in local development. Do not use wildcards or
trailing slashes. The `.env.example` default is loopback-compatible, but
deployment-specific frontend origins must be explicitly configured. Preflight
allows `Authorization`, `Content-Type`, `X-CSRF-Token`, and `Idempotency-Key`;
the application has no implemented DELETE operation even though CORS currently
advertises DELETE.

Use `credentials: "include"` for login/registration verification, refresh,
CSRF bootstrap and logout. Attach full-session access tokens as
`Authorization: Bearer <access>` in memory. `opv_refresh` is HttpOnly;
`opv_csrf` is a read-constrained cookie and the JSON CSRF bootstrap value must
be sent as `X-CSRF-Token` on CSRF-protected calls. Cookies are host-only,
Secure in deployed HTTPS, `/api/v1/auth` scoped, and Strict by default
(configurable). Do not store refresh tokens or CSRF values in persistent
browser state or telemetry.

Refresh concurrently via a serialized in-memory refresh; replace session
values only after success and do not automatically replay failed mutations.
POST `/auth/csrf` after reload/bootstrap, then refresh with both cookies and
the returned CSRF header. If the session is lost or stale, clear client auth
and sign in again. For a 401 from a recent-auth action, call `/auth/me`; if
that succeeds, a step-up may be offered.

Application errors normally use
`{"error":{"status":...,"message":"...","request_id":"..."}}`.
Correlation IDs are `X-Request-ID`/`request_id`; do not branch on exception
text. Use status classes as follows: 400 invalid/expired input or key,
401 missing/limited/expired/revoked/recent-auth state, 403 authorization/CSRF,
404 unavailable resource, 409 conflict, 422 request validation, 429 throttling,
500 unexpected failure, 503 unavailable dependencies/configuration.

Organization/member/invitation/role arrays paginate with `limit` (1–100,
default 100) and `offset`; stop on a short page and account for concurrent
mutation shifts. Login history is offset-paged and has no total count.
Sessions are not paged. There is no reliable retry countdown in the generic
envelope.

## Frontend workflows

### Registration and login

1. Submit email or phone registration/login OTP request. All 202 responses
   should be presented with the same privacy-safe acknowledgement.
2. Save only the short-lived challenge context needed for the verify call.
   Verify email/phone OTP using the challenge ID and digit string (never convert
   it to a number).
3. Registration phone continuation uses the limited bearer returned after email
   verification. Full registration/login verification returns a full access
   token and session cookies. Registration and login restricted bearer scopes
   are not tenant-capable.
4. Fetch `/auth/me` and `/organizations`; default access lifetime is 10
   minutes. Refresh or reauthenticate as above.
5. Sessions/history: `/auth/sessions`, `/auth/login-history`;
   `/auth/sessions/{session_id}/revoke`, `/auth/logout`, and
   `/auth/logout-all`.

### Account settings and security

- Read `/auth/me`.
- Recent-auth contact changes use `/auth/contact-change/request`,
  `/verify`, `/resend`, and `/cancel`.
- `GET /auth/me` may distinguish a usable full session from a recent-auth
  requirement; request OTP step-up via `/auth/step-up/request-otp` and verify
  via `/auth/step-up/verify-otp`.
- Step-up updates recent authentication in the current session; it is not a
  login.
- Contact-change completion revokes sessions; clear client auth and require a
  fresh login.

### Organizations

- List with `GET /organizations`, create with `POST /organizations`, and
  read/update/switch by organization ID.
- Creation retries should send a stable `Idempotency-Key`; replay the same key
  and payload for ambiguity, and do not silently drop the header. A changed
  payload for the same key returns 409.
- Switching selects tenant context in client state; it does not issue a new
  bearer or establish a server-wide active tenant. Scope cached data by
  user and organization and discard stale results on switch.
- Fetch `/organizations/{id}/permissions` after switch or membership change;
  treat it as display guidance and every mutation as server-authorized.

### Invitations

- `members.invite` creates/resends invitations; `members.manage` cancels.
- Create with recipient email and role ID. Pending, unexpired invitations are
  listed with `members.read`.
- Acceptance requires matching authenticated, fully verified recipient, plus
  organization ID, invitation ID, and opaque token in the body.
- The mock invitation worker uses a fragment link on the first configured CORS
  origin. Frontends must parse it before third-party scripts, remove it with
  `history.replaceState`, keep minimal context in memory, require explicit
  acceptance, and never log/referrer/analytics/redirect the secret.

### Members and effective permissions

- List with `/organizations/{id}/members`; use membership ID (not user ID) for
  role change, suspend, remove, and reactivate.
- Role change, suspension/removal/reactivation require server permissions;
  refresh members and effective permissions after success.
- Effective permissions are `GET /organizations/{id}/permissions`, returned
  as sorted strings for an active membership.
- Member profiles are not expanded and no public ownership-transfer or profile
  contact-detail workflow is implemented.

## Screen-to-API mapping

| Screen/feature | Primary APIs |
|---|---|
| Health/diagnostics | `GET /health`, `/health/live`, `/health/database` |
| Registration request/verify | `POST /auth/register/request-otp`, `/auth/register/verify-otp` |
| Phone continuation | `POST /auth/register/request-otp`, `/auth/register/verify-otp` with registration bearer |
| Login request/verify/recover | `POST /auth/login/request-otp`, `/auth/login/verify-otp`; refresh/CSRF bootstrap |
| Account menu/current account | `GET /auth/me` |
| Session/security settings | `GET /auth/sessions`, revoke/logout, `/auth/logout-all`, `/auth/login-history` |
| Step-up/reauth modal | `/auth/step-up/request-otp`, `/auth/step-up/verify-otp` |
| Email/mobile change | `/auth/contact-change/request`, `/verify`, `/resend`, `/cancel` |
| Organization switcher | `GET /organizations`, `POST /organizations/{id}/switch` |
| Create organization | `POST /organizations` + `Idempotency-Key` |
| Organization settings | `GET/PATCH /organizations/{id}` |
| Invitations | create/list/resend/cancel under `/organizations/{id}/invitations` |
| Invitation acceptance | `POST /organizations/{id}/invitations/{invitation_id}/accept` |
| Member directory | `GET /organizations/{id}/members` |
| Role/member actions | PATCH member role; suspend/remove/reactivate member |
| Roles/permission controls | `GET /organizations/{id}/roles`, `/permissions` |
| Forbidden/unauthorized state | React to 401/403 and refetch session/context/permissions |

## Remaining Atlas/runtime permission requirements

This is a source-based review against the current implementation, not a verified
export of assigned Atlas roles. No Atlas inspection write, migration, grant or
permission change was performed.

The runtime API source references the following application collections:
`users`, `organizations`, `memberships`, `roles`, `organization_creation_requests`,
`organization_invitations`, `organization_invitation_outbox`, `audit_logs`,
`auth_sessions`,
`auth_otp_active_challenges`, `auth_otp_challenges`,
`auth_otp_delivery_outbox`, `auth_contact_change_challenges`,
`auth_rate_limits`, `auth_audit_events`, `notification_outbox`,
`email_verification_tokens`, and `opv_schema_versions`.
Before granting, compare this list to the exact V8 initialization/schema and
remove collections/jobs that are not deployed or used.

At a minimum:

- API routes require collection find and the writes used by implemented
  flows (notably insert/update for auth, organization and membership
  collections); audit repository reads also require find only if the route/job
  actually uses them.
- OTP delivery worker requires find/insert/update on its challenge/outbox/user
  scope and audit insert as documented, not API-wide rights.
- Notification worker requires notification outbox find/update and contact
  challenge find, subject to deployed code paths.
- Invitation worker requires find on organizations/users/roles/memberships/
  invitations, find/update on invitation outbox, and audit insert.
- Migration operator is temporary and needs migration DDL/validator/index
  actions only; it should be revoked after migration.

No runtime identity requires DDL or destructive actions. The remaining blocker
is verification of assigned Atlas roles and the V8 `listIndexes` error reported
in prior evidence (Atlas error 8000); it was not established and should not be
papered over or widened. Inspect with an already authorized read-only identity,
including exact collection/index definitions, before sign-off.

## Transient failure investigation

The available `.pytest_cache/v/cache/lastfailed` records four stale node IDs
from older test names. The names in that cache no longer exist exactly as
stored (contact-change test names have changed). Consequently, cache contents
alone do not establish a test, cause, or reproducible failure.

The bounded rerun available in this workspace selected the corresponding
current tests:

- 2 contact-change unit tests: passed.
- 2 organization creation local replica-set tests: passed on a focused rerun
  with `OPV_RUN_LOCAL_RS_TEST=true` and the local rs0 URI.

The complete rerun with the local replica set enabled was 351 passed, 2 skipped,
0 failed. Therefore, no cause for the previously reported transient failure can
be asserted from the available evidence. There is no confirmed root cause,
timing, or environmental dependency. Preserve CI artifacts and reproduce in
the original failing environment before attributing it to a code/test defect.

## Deferred production readiness

Remaining blockers include:

- real, configured email/SMS and notification providers, with provider
  idempotency and timeout/failure verification;
- production HTTPS deployment, trusted reverse-proxy/cookie/SameSite topology,
  exact deployed CORS origins and browser cold-reload/session recovery tests;
- secret management/rotation, independent MongoDB Atlas role verification,
  monitoring and delivery/lease/runbook verification;
- independent security testing and penetration assessment;
- live-provider and live-Atlas end-to-end tests, load/concurrency testing, and
  Safari/Firefox/other-site browser verification;
- migration backup/operator approval and post-migration read-only verification.

These items are deferred and require operational authorization. This handover
does not grant permissions, modify Atlas, run migrations, or perform writes.

## Handover readiness

Frontend integration documentation and the generated G2 contract are aligned,
and the 38-operation contract is suitable as a controlled frontend development
baseline. Readiness is conditional, not production sign-off: Atlas assigned-role
and V8 index verification, real-provider/HTTPS/browser deployment evidence,
and independent security testing remain blockers. The earlier G1 audit findings
should be tracked in the readiness process rather than copied wholesale here.
