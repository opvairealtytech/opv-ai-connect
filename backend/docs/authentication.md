# Passwordless authentication

Authentication is opt-in (`AUTH_ENABLED=false` by default) and requires
MongoDB schema version 5 and a running delivery worker. It uses six-digit email and SMS one-time passcodes;
there are no passwords, password resets, CAPTCHA, social sign-in or free trials.
Registration requires email, first and last name, ISO country code, company
website, E.164 mobile number and explicit terms acceptance. Marketing consent
defaults to false.

## Registration sequence

```text
Browser                    API                   MongoDB         Worker          Provider
  | POST register/request   |                       |               |                |
  |------------------------>| queue encrypted registration request    |                |
  |                         |---------------------->|               |                |
  |<---- 202 + challenge ---|                       |               |                |
  |                         |                       |<-- claim job --|                |
  |                         |                       |               | resolve/create |
  |                         |                       |               |-- send OTP ---->|
  | POST register/verify    |                       |                    |
  |------------------------>| atomically consume OTP|                    |
  |                         | mark email verified  |                    |
  |<-- access + cookies ----|                       |                    |
  | POST register/request-otp (channel=phone, Bearer access)             |
  |------------------------>| enqueue SMS OTP        |               |                |
  | POST register/verify-otp|                       |                    |
  |------------------------>| atomically consume OTP; mark phone verified|
  |<-- access token --------|                       |                    |
  | complete customer onboarding using the onboarding application       |
```

Email verification moves the account to `pending_phone_verification`; phone
verification moves it to `pending_onboarding`. This API does not complete
customer onboarding or grant dashboard access. Existing protected application
routes must use the completed-onboarding authentication dependency.
Legacy records are not automatically treated as completed or as having accepted
terms; they require a separate reviewed verification/onboarding path before
they become eligible for login.

## Login and session sequence

```text
Browser                    API                   MongoDB          Worker
  | POST login/request-otp  |                       |               |
  |------------------------>| persist encrypted login request          |
  |<---- 202 + challenge ---|                       |               |
  |                         |                       |<-- resolve, issue code, deliver
  | POST login/verify-otp   |                       |
  |------------------------>| consume once; create session
  |<-- access + refresh/CSRF cookies ----------------|
  | POST refresh + CSRF     | rotate refresh token  |
  |------------------------>|---------------------->|
  |<-- new access + cookies |                       |
  | POST logout + CSRF      | revoke session        |
```

Access tokens are signed JWTs using fixed HS256, issuer, audience, expiry,
token type, user ID and session ID claims. Refresh JWTs are only returned in
`HttpOnly`, `Secure`, `SameSite=Strict` cookies; MongoDB stores their keyed
digest, not their raw value. Refresh re-use revokes the associated session.
Refresh and logout require a matching readable CSRF cookie/header and an
exactly configured `Origin`. The browser must send credentials for refresh and
logout requests. Access tokens are returned in JSON and should be held in
memory, not local storage.

## API contract

All paths are below `/api/v1/auth`. Errors use the existing shared
`{"error":{"status":...,"message":"...","request_id":"..."}}` envelope.
Validation failures are HTTP 422; invalid/expired codes and unauthenticated
requests are 400/401; throttles are 429; unavailable auth or delivery
configuration is 503.

### Request a registration email code

`POST /register/request-otp` returns `202 Accepted`.

```json
{
  "email": "casey@example.org",
  "first_name": "Casey",
  "last_name": "Customer",
  "country_code": "GB",
  "company_website": "https://example.org",
  "phone_number": "+447700900123",
  "marketing_consent": false,
  "terms_accepted": true
}
```

Response: `{"status":"accepted","challenge_id":"opaque-id"}`. The response is
queued durably and no provider delivery is awaited. An unverified pending
registration may request another code after the cooldown; verified or otherwise
ineligible records receive the same accepted response, and the worker suppresses
delivery.

### Verify registration email or phone

`POST /register/verify-otp` accepts:

```json
{"challenge_id":"opaque-id","code":"012345"}
```

For email verification, response status is 200 and the response body includes
`access_token`, `token_type`, `expires_in`, `onboarding_status` and `csrf_token`.
The refresh and CSRF cookies are set in response headers. For phone verification,
the request must include `Authorization: Bearer <access_token>` and the same
body; it returns a refreshed access token for the existing session.

Request a phone code with
`POST /register/request-otp`, `Authorization: Bearer <access_token>` and
`{"channel":"phone"}`. The phone number comes from the pending registration,
not from this request.

### Login

`POST /login/request-otp` returns the same 202 response for every accepted
request:

```json
{"channel":"email","email":"casey@example.org"}
```

or

```json
{"channel":"phone","phone_number":"+447700900123"}
```

`POST /login/verify-otp` accepts `{"challenge_id":"opaque-id","code":"012345"}`
and returns the same token response and session cookies as email verification.
Registered, unknown, disabled and ineligible accounts receive the same 202
status and response shape. Login request handling does not query users or call
an OTP provider synchronously. The worker resolves eligibility asynchronously.
Unknown, disabled and ineligible accounts receive an opaque challenge response;
verification will fail generically.

### Refresh, logout and current user

- `POST /refresh`: browser sends cookies, matching `X-CSRF-Token` header and
  configured `Origin`; returns a new access token and rotated cookies.
- `POST /logout`: requires a Bearer access token, cookies, CSRF header and
  configured `Origin`; returns 204 and clears cookies.
- `GET /me`: requires `Authorization: Bearer <access_token>`; returns user ID,
  email, display name, phone number and onboarding status.
- `GET /sessions`: lists active owned sessions with sanitized device summary,
  timestamps and current-session indicator.
- `POST /sessions/{session_id}/revoke`: revokes one owned session.
- `POST /logout-all`: revokes all owned sessions and clears browser cookies.

`GET /me` is available while onboarding is incomplete. Dashboard features must
require `onboarding_status=completed`.

## Storage and security controls

- `auth_otp_active_challenges` stores one active slot per keyed identity,
  channel and purpose. A monotonically increasing generation fences requests,
  worker jobs, verification, attempts and invalidation. Resends atomically
  replace the challenge ID and generation; old queued jobs are suppressed and
  cannot activate or consume the replacement challenge. The OTP value itself
  is stored only as a keyed digest. Explicit expiry and attempt-limit checks
  are applied in every atomic verification update. The worker rechecks the
  generation before calling a provider. A provider call already in flight
  when a resend supersedes it may still complete or arrive late; its code is
  invalid immediately and cannot verify against the new generation.
- `auth_otp_challenges` is retained as a schema-v4 compatibility collection;
  the generation-fenced service no longer writes to it. Do not remove it as
  part of this migration.
- `auth_sessions` stores refresh token digests, rotation generation and a
  keyed fingerprint of the user's email/phone identity. Contact changes
  invalidate sessions, and access/refresh checks reject stale identity
  fingerprints. TTL indexes remove expired challenges, limits and sessions;
  application code also checks expiry.
- `auth_rate_limits` uses atomic MongoDB counters keyed by HMAC'd identity/IP
  and time window. Limits are shared across API instances.
- `auth_audit_events` stores event types, outcome, opaque request ID, user ID
  where known and keyed identity/IP digests. It does not store OTPs, raw tokens,
  authorization headers, message payloads or credentials.
- Email is stripped and case-folded. Phone input must use canonical E.164 form.
- Rate limit defaults: 5 identity requests and 20 IP requests per 15 minutes;
  resend cooldown is 60 seconds; OTP expires in 5 minutes, with at most 5
  attempts. All are configurable.

## Configuration and providers

Set `AUTH_ENABLED=true` only after explicitly applying and verifying schema v5.
Core settings use the `AUTH_` prefix:

| Setting | Purpose |
| --- | --- |
| `AUTH_JWT_SECRET`, `AUTH_OTP_SECRET` | Independent secrets, minimum 32 characters |
| `AUTH_DELIVERY_ENCRYPTION_KEY` | Fernet URL-safe base64 key used to encrypt short-lived outbox identities and OTPs |
| `AUTH_TERMS_VERSION` | Terms version captured with new registration |
| `AUTH_ACCESS_TOKEN_MINUTES`, `AUTH_REFRESH_TOKEN_DAYS` | Access and refresh lifetime |
| `AUTH_IDLE_SESSION_MINUTES` | Idle timeout for access and refresh use |
| `AUTH_COOKIE_SAMESITE` | `strict` by default; use `none` only when the trusted frontend is cross-site (cookies remain Secure and CSRF-checked) |
| `AUTH_OTP_TTL_SECONDS`, `AUTH_OTP_MAX_ATTEMPTS` | Challenge lifetime and guesses |
| `AUTH_OTP_RESEND_COOLDOWN_SECONDS` | Per-identity send cooldown |
| `AUTH_RATE_LIMIT_WINDOW_SECONDS`, `AUTH_RATE_LIMIT_IDENTITY_MAX`, `AUTH_RATE_LIMIT_IP_MAX` | Distributed request throttling |
| `AUTH_DELIVERY_MAX_ATTEMPTS`, `AUTH_DELIVERY_POLL_INTERVAL_SECONDS` | Bounded provider retries and worker polling cadence |
| `AUTH_EMAIL_PROVIDER` | `disabled`, `smtp`, or development/testing `mock` |
| `AUTH_SMS_PROVIDER` | `disabled`, configured generic HTTPS `http` adapter, or development/testing `mock` |
| `AUTH_SMTP_HOST`, `AUTH_SMTP_PORT`, `AUTH_SMTP_USERNAME`, `AUTH_SMTP_PASSWORD`, `AUTH_EMAIL_FROM` | SMTP delivery configuration |
| `AUTH_SMS_URL`, `AUTH_SMS_TOKEN`, `AUTH_SMS_SENDER` | Generic HTTPS JSON SMS adapter configuration |

Staging and production reject mock providers; production requires secrets and configured delivery
providers when auth is enabled, and requires SMTP credentials when using SMTP.
No provider credentials are included in this repository. The SMS HTTP adapter
uses a generic JSON contract (`sender`, `to`, `message`) and may require a
provider-specific adapter before it can be used with a vendor.

## Separate database identities

The API, OTP delivery worker and schema migration must use distinct MongoDB
users and connection URIs. The application never creates these users or
changes Atlas roles. Store each secret in the corresponding deployment secret
store or ignored local file; never copy connection strings into command
history, logs or source control.

| Process | URI setting / local env file | Minimum authentication-related actions |
| --- | --- | --- |
| API | `MONGODB_URI` / `.env` | `find`, `insert`, and `update` only on the collections its routes use: `users`, `auth_otp_active_challenges`, `auth_otp_delivery_outbox`, `auth_sessions`, and `auth_rate_limits`; `insert` on `auth_audit_events`. Add existing application collections needed by non-auth routes, still without DDL or delete actions. |
| OTP worker | `AUTH_WORKER_MONGODB_URI` / `.env.worker` | `find`/`insert` on `users`; `find`/`update` on `auth_otp_active_challenges` and `auth_otp_delivery_outbox`; `insert` on `auth_audit_events`. No session, rate-limit, index, validator, or collection-management privileges. |
| Migration operator | `MONGODB_MIGRATION_URI` / `.env.migration` | Temporary database-scoped `listCollections` and `createCollection`; collection-scoped `listIndexes`, `collMod` and `createIndex` for the migration's validator/index collections; `find`, `insert`, and `update` on `opv_schema_versions`; and `find`/`update` on `users` for idempotent legacy-field backfills. No `dropCollection`, `dropIndex`, or remove privileges. Remove or disable this user after migration. |

`AUTH_WORKER_MONGODB_URI` and `MONGODB_MIGRATION_URI` are explicit
validation aliases. A process started with only `MONGODB_URI` must not fall
back to that credential. The checked-in `.env.worker.example` and
`.env.migration.example` contain placeholders only. Populate local copies
with different database users and verify the assigned role in Atlas before
starting either process. The migration role requires temporary collection
management privileges because versioned initialization creates missing
collections, applies validators with `collMod`, and creates indexes; it does
not require destructive actions.

The API and worker roles should be custom, database-scoped roles on the
intended application database. For production, adapt the API permissions to
the existing non-authentication features instead of granting built-in
`readWrite` to every database. Verify privileges in Atlas's Users and Roles
screens, rotate the credentials independently, and revoke the migration
identity after the approved migration window.

The `auth_otp_delivery_outbox` persists registration and login resolution plus
delivery jobs. Registration fields and login identities are Fernet-encrypted
at rest; HMAC digests remain the only OTP values used for verification. Public
registration and login request paths do not look up or create users. A separate
worker resolves registration requests, creates eligible pending users, and
claims jobs with
atomic expiring leases, applies bounded exponential retries, rechecks account
eligibility before delivery, and marks terminal jobs without exposing provider
errors. Jobs and encrypted payloads expire with the OTP TTL. Configure a
stable key and run `python -m scripts.auth_delivery_worker` alongside the API.
Provider errors do not change the generic 202 response. If all delivery
attempts fail, the challenge is invalidated and a privacy-safe audit event is
recorded; a new request can be made after the cooldown.

The worker supplies the challenge ID as the provider idempotency key. The
generic SMS adapter forwards `Idempotency-Key`; an SMS vendor must honor it for
provider-side deduplication. SMTP uses a stable Message-ID but SMTP does not
guarantee idempotent delivery: a timeout after acceptance can still produce a
duplicate message on retry. OTPs are single-use, so duplicate messages do not
create additional valid challenges. Exactly-once external delivery cannot be
guaranteed across a database/provider boundary.

For local development or automated tests, use mock providers and isolated
random secrets; the mock captures messages in process memory and never sends
them. Do not use mock providers in staging or production. Apply migrations only through
the documented explicit database initialization command; application startup
does not migrate the database. Schema v5 introduces the active challenge
collection and generation fencing. Deploy the schema before code that depends
on it; no migration is applied automatically.

## Frontend integration and operational limitations

Configure `CORS_ORIGINS` with exact browser origins (no trailing slash). The
frontend must send `credentials: "include"` for refresh/logout, retain the
CSRF cookie, and echo it in `X-CSRF-Token`. Keep the access token in memory and
attach it as a Bearer token to protected requests. Treat all 202 OTP request
responses identically and display a generic message. `SameSite=Strict` works
for same-site frontends; set `AUTH_COOKIE_SAMESITE=none` for a trusted
cross-site frontend, and retain HTTPS, exact-origin checks and the CSRF header.

Automated tests use mocks and do not deliver real messages. Run the separate
delivery worker in each environment with auth enabled; it uses the same
MongoDB target, provider configuration, HMAC secret and delivery encryption
key as the API. Rotate the delivery key only after draining or allowing all
queued jobs to expire, since pending encrypted payloads use the current key.

Two live Atlas integration tests remain opt-in (`OPV_RUN_ATLAS_SMOKE_TEST` and
`OPV_RUN_ATLAS_CRUD_TEST`) and must not be enabled for offline authentication
checks. Production readiness still requires provider-specific SMS integration,
real MongoDB multi-request concurrency verification, secret management/rotation,
delivery monitoring and end-to-end browser tests. Login request handling does
not perform account lookups or provider calls, so account-dependent response
latency is removed rather than masked with sleeps.
No mobile OTP or refresh flow has been tested against a live provider or Atlas
in this change.
- `GET /login-history?limit=20&offset=0`: owner-only paginated authentication
  history. Events contain timestamp, outcome, channel and sanitized device
  summary only; IP addresses, OTPs, tokens, digests and secrets are not
  returned. `limit` is 1–100 and `offset` is non-negative.

### Phase B permission difference

| Process | Existing | Additional for login history/session metadata | Collection/actions |
|---|---|---|---|
| API | insert auth_audit_events | find auth_audit_events for owner-scoped history reads | auth_audit_events: find, insert |
| API | find/update auth_sessions | No additional session action; device fields are stored in existing session writes | auth_sessions: find, insert, update |
| OTP worker | find/update sessions? | No change for login history; existing worker audit insert remains | auth_audit_events: insert |
| Migration | collMod auth_audit_events/auth_sessions | V6 adds optional audit/session device fields | collMod plus existing migration actions |

- `POST /contact-change/request`: authenticated, active, full-scope account
  request for email or mobile change. It starts existing-contact verification
  and queues the later new-contact stage.
- `POST /contact-change/verify`: submit an existing/new stage challenge.
- `POST /contact-change/cancel`: cancel both stages for an operation.

### Contact-change notification atomicity, recovery and provider idempotency

When contact-change verification completes the `new` stage, `AuthService` runs
contact replacement, session revocation, completion marking, persistence of
both security notification intents (old and new contact), and the
`contact_change_succeeded` audit event inside a MongoDB multi-document
transaction when supported by the deployment (`session.with_transaction`).
If contact replacement fails or any write in the transaction raises, the
transaction aborts so no success notifications, completion marks, or success
audit events are committed.

Each notification intent uses a deterministic 64-hex HMAC identifier derived
from `(operation_id, user_id, role)` (`role` in `{"old", "new"}`). Re-running
enqueue or recovery suppresses duplicates against `notification_outbox`'s
unique `notification_id` index. Multi-document transaction support is required:
if transactions are unavailable (e.g. standalone MongoDB error code `20`),
contact replacement and `new`-stage creation fail safely with HTTP `503` so no
partial state or unverified notification is committed. Partial states can be
reconciled with `AuthService.recover_contact_change(...)`, which runs inside a
transaction and verifies both stages are consumed, at least one is marked
`completed_at`, identity hashes match, and the user holds the target contact.

Real-provider idempotency limitations:

- Mock delivery providers remain in use for local development and automated
  tests; they deduplicate in memory by `idempotency_key`.
- Deterministic `notification_id` values guarantee duplicate suppression inside
  `notification_outbox` and are passed as `idempotency_key` to providers, but
  real external providers do not universally guarantee exactly-once delivery.
- SMTP `Message-ID` headers are advisory and do not prevent duplicate delivery
  when a connection times out after server acceptance.
- HTTP SMS and email APIs vary in `Idempotency-Key` support and retention
  windows; a vendor retry after the window expires or without vendor-side
  deduplication can deliver duplicate messages.
- Across a database-to-provider boundary, delivery is therefore at-least-once
  unless a vendor-specific adapter enforces strong idempotency guarantees.
  Provider-specific adapters must be validated before production rollout.

### Trusted-proxy IP handling and SMS abuse controls

- `_client_ip(request)` reads `request.client.host` directly. Application code
  must **never** trust raw `X-Forwarded-For` headers from arbitrary clients,
  because spoofing allows rate-limit bypass.
- When running behind a reverse proxy or load balancer, enable ASGI proxy
  header parsing with an explicit allowlist of trusted proxy IPs/CIDRs (for
  example Uvicorn `--proxy-headers --forwarded-allow-ips=<proxy-ip-or-cidr>`),
  and configure the edge proxy to overwrite or strip untrusted forwarded
  headers.
- SMS delivery workers enforce configurable hourly and daily quotas per
  destination and account, a global hourly/daily SMS circuit breaker, and an
  optional ISO alpha-2 destination country allowlist
  (`AUTH_SMS_ALLOWED_COUNTRIES`) across every send attempt including retries.
  `AUTH_AUDIT_RATE_LIMIT_MAX_PER_WINDOW` bounds redundant
  `rate_limit_exceeded` audit writes during sustained floods while keeping
  initial and periodic security evidence.

### Step-up authentication and session age

- `POST /step-up/request-otp` (`{"channel":"email"|"phone"}`) and
  `POST /step-up/verify-otp` (`{"challenge_id":"...","code":"012345"}`)
  reauthenticate an active `full`-scope session using the existing
  generation-fenced OTP outbox and worker.
- Each step-up challenge is bound to `(user_id, session_id, purpose)` and
  cannot be redeemed on another session, by another user, or for login/contact
  changes.
- Successful verification sets `auth_sessions.last_reauthenticated_at`. Token
  refresh (`POST /refresh`) never resets `created_at` or
  `last_reauthenticated_at`.
- Sensitive operations enforce recent authentication via
  `require_recent_auth(max_age_minutes=15)` (or
  `AuthService._require_recent_auth`). Emergency `POST /logout`,
  `POST /sessions/{session_id}/revoke`, and `POST /logout-all` remain
  accessible without recent authentication.

### Account recovery policy (no unsafe admin bypass)

- Self-service recovery is strictly limited to:
  1. Passwordless login via a still-verified email or phone channel.
  2. Dual-channel contact replacement (verifying the existing contact before
     issuing or accepting a challenge for the new contact), which atomically
     replaces the contact, revokes all active sessions, and queues security
     notifications to both old and new contacts.
- There is **no** administrative endpoint or support bypass that disables
  OTP verification, replaces a user's contact without dual-channel proof, or
  issues sessions on a user's behalf.
- If a user loses access to **both** their verified email and verified phone:
  - Do not perform ad-hoc database edits or bypass verification checks.
  - Escalate through a documented, out-of-band legal/identity-verification
    process requiring dual operator approval, independent verification of
    account/organization ownership, mandatory audit-log recording, forced
    revocation of all active sessions, and a cooling-off notification period
    to the previously registered contacts before any contact replacement is
    performed.
- For privileged accounts (`Owner` / `Administrator`), treat unexpected
  contact-change requests or repeated `step_up_failed` events as high-priority
  security incidents.

### Required Atlas database permission changes for V6

Grant least-privilege, database-scoped actions only (no `dropCollection`,
`dropIndex`, or broad `readWriteAnyDatabase`):

| Process | Collection | V6 Actions Required | Notes |
| --- | --- | --- | --- |
| API (`MONGODB_URI`) | `users` | `find`, `insert`, `update` | Unchanged |
| API | `auth_otp_active_challenges` | `find`, `insert`, `update` | Adds `session_id` and `step_up_*` purposes |
| API | `auth_otp_delivery_outbox` | `find`, `insert`, `update` | Adds `session_id` and `step_up_*` purposes |
| API | `auth_sessions` | `find`, `insert`, `update` | Adds `last_reauthenticated_at` and device fields |
| API | `auth_rate_limits` | `find`, `insert`, `update` | Also stores SMS quota & audit-throttle counters |
| API | `auth_audit_events` | `find`, `insert` | `find` required for `GET /login-history` and audit dedup |
| API | `auth_contact_change_challenges` | `find`, `insert`, `update` | Adds `completed_at` and strict digest patterns |
| API | `notification_outbox` | `find`, `insert` | Atomic notification intent enqueue |
| API | `organizations`, `memberships`, `roles` | `find` | Required for Phase E1 `OrganizationContext` & RBAC (add write actions only when management endpoints ship) |
| OTP / Notification worker (`AUTH_WORKER_MONGODB_URI`) | `users` | `find`, `insert` | Unchanged |
| Worker | `auth_otp_active_challenges`, `auth_otp_delivery_outbox` | `find`, `update` | Unchanged |
| Worker | `auth_contact_change_challenges` | `find` | Verifies `completed_at` before sending notifications |
| Worker | `notification_outbox` | `find`, `update` | Claims leases and marks terminal delivery status |
| Worker | `auth_rate_limits` | `find`, `insert`, `update` | Required for `SmsDeliveryGuard` hourly/daily/global quotas |
| Worker | `auth_audit_events` | `insert` | Unchanged |
| Migration operator (`MONGODB_MIGRATION_URI`) | Database + V6 collections | `listCollections`, `createCollection`, `listIndexes`, `collMod`, `createIndex`, plus `find`/`insert`/`update` on `opv_schema_versions` and `find`/`update` on `users` | Temporary; revoke after V6 migration completes |
