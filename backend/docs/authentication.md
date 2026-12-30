# Passwordless authentication

Authentication is opt-in (`AUTH_ENABLED=false` by default) and requires
MongoDB schema version 6 and a running delivery worker. It uses six-digit email and SMS one-time passcodes;
there are no passwords, password resets, CAPTCHA, social sign-in or free trials.
Registration requires email, first and last name, ISO country code, company
website, E.164 mobile number and explicit terms acceptance. Marketing consent
defaults to false.

The current consolidated initializer applies the authentication baseline at
schema version 6. Historical V1-V5 changes are represented by that initializer;
there are no separate V1-V5 operator commands. V7 (organization idempotency),
V8 (invitations), V9 (agent builder), and V10 (persistent knowledge) are
sequential, additive migrations for other features. An isolated communication
pilot needs V6 and must not run V7-V10 unless those features are separately
in scope. See the [schema sequence and local pilot procedure](communication-pilot.md).

## Registration sequence

```text
Browser                    API                   MongoDB         Worker          Provider
  | POST register/request-otp |                       |               |                |
  |------------------------>| queue encrypted registration request    |                |
  |                         |---------------------->|               |                |
  |<---- 202 + challenge ---|                       |               |                |
  |                         |                       |<-- claim job --|                |
  |                         |                       |               | resolve/create |
  |                         |                       |               |-- send OTP ---->|
  | POST register/verify-otp |                       |                    |
  |------------------------>| atomically consume OTP|                    |
  |                         | mark email verified  |                    |
  |<-- registration token --|                       |                    |
  | POST register/request-otp (channel=phone, Bearer access)             |
  |------------------------>| enqueue SMS OTP        |               |                |
  | POST register/verify-otp|                       |                    |
  |------------------------>| atomically consume OTP; mark phone verified|
  |<-- full access + refresh and CSRF cookies ------|                    |
```

Email verification keeps the user pending, moves onboarding to
`pending_phone_verification` and issues a registration-scoped bearer without
refresh cookies. The matching registration bearer is required to request and
verify the mobile challenge. For new registrations the phone verification
update requires the email verification timestamp and sets the user active
and onboarding completed. Full session issuance follows that update.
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

Set `AUTH_ENABLED=true` only after explicitly applying and verifying schema v6.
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
| `AUTH_EMAIL_PROVIDER` | `disabled`, `smtp`, `resend` (OTP only), or development/testing `mock` |
| `AUTH_SMS_PROVIDER` | `disabled`, generic HTTPS `http`, development/testing `mock`, offline fixture `2factor`, or explicitly gated pilot `2factor_live` / `2factor_custom_live` |
| `AUTH_SMTP_HOST`, `AUTH_SMTP_PORT`, `AUTH_SMTP_USERNAME`, `AUTH_SMTP_PASSWORD`, `AUTH_EMAIL_FROM` | SMTP delivery configuration |
| `AUTH_SMS_URL`, `AUTH_SMS_TOKEN`, `AUTH_SMS_SENDER` | Generic HTTPS JSON SMS adapter configuration |

Staging and production reject mock providers; production requires secrets and configured delivery
providers when auth is enabled, and requires SMTP credentials when using SMTP.
No provider credentials are included in this repository. The SMS HTTP adapter
uses a generic JSON contract (`sender`, `to`, `message`) and may require a
provider-specific adapter before it can be used with a vendor.

## Resend email OTP delivery

Use `AUTH_EMAIL_PROVIDER=resend` and
`AUTH_EMAIL_FROM=noreply@opvaiconnect.com` on both the API and the OTP
worker. The transport fixes the display name to OPV AI Connect and rejects
other sender addresses. Keep the existing authentication, SMS and MongoDB
prerequisites. This selection applies only to registration, login, step-up
and both email-change verification stages.

Inject the domain-restricted, sending-only `RESEND_API_KEY` into the
`scripts.auth_delivery_worker` process through a secret manager. The worker
checks the credential format at startup. Actual permission checks require
an approved delivery test. The API only checks routing configuration and
queues work. Monitor the worker separately. The notification launcher also
uses AuthWorkerSettings and reads .env.worker. Isolate the OTP worker's
process environment and working directory from other workers. Keep the
notification launcher on its own mock configuration. Do not put the sending
key in API settings, shell history, templates or a shared environment file.

`RESEND_TIMEOUT_SECONDS` defaults to 10 and accepts 1 through 15 seconds.
The transport sends one HTTPS request per authorized attempt to
`api.resend.com/emails`. Redirects are rejected. Disable open and click
tracking for the sending domain in Resend before real delivery. The HTML
and text templates contain no remote resources and show the original UTC
expiry. Never log HTTP headers, bodies, addresses or challenge identifiers.

For a controlled run configure the worker with `RESEND_ALLOWED_RECIPIENTS`,
a JSON array of 1?10 exact lowercase addresses. No wildcards. Pilot with
one consenting recipient. Use `--resend-once` in an interactive terminal.
The worker matches a single challenge, email channel and allowlisted identity
digest in the atomic claim, then checks the final recipient before HTTPS.
It may resolve the job and attempt one submission. It cannot poll the queue
continuously in Resend mode. A normal exit alone does not prove acceptance.

The worker derives an opaque, namespaced key from the random challenge ID.
It schedules transient failures and ambiguous outcomes for a later invocation
with the same challenge and identical content,
subject to the attempt budget and original expiration. OTP lifetime is at most
900 seconds, within Resend's 24-hour idempotency window. Drain or expire
in-flight jobs before changing provider, template content or sender settings.
An idempotency payload conflict terminates the job. Authorization failures
and exhausted daily or monthly quotas require operator review.

A validated provider UUID indicates acceptance. The OTP outbox then records
`sent` with `delivered_at` unset and clears encrypted delivery material.
The UUID is discarded. There is no receipt reconciliation here. Only the
existing backend verification flow can consume an OTP or verify an identity.

## 2Factor OTP transports

[2Factor's public API guide](https://www.2factor.in/v4/services/bulk-sms-api.html)
documents a POST to `https://2factor.in/API/V1/OTP/SEND` with `X-API-Key` and
JSON fields `to`, `template_name` and `var1`. The existing `2factor` provider
remains an offline fixture only. The offline adapter is created only for
`AuthWorkerSettings`; the normal worker launcher refuses it before database
access, and its connection class refuses before DNS. Only mocked tests exercise
its request construction. Keep normal development on mock.

Offline settings require `ENVIRONMENT=testing`, `AUTH_SMS_PROVIDER=2factor`,
`AUTH_SMS_ALLOWED_COUNTRIES=["IN"]` and the enabled SMS circuit breaker.
Omit generic HTTP URL and token settings. Tests generate a synthetic
`TWOFACTOR_TEST_KEY` with an offline_ prefix and 16 to 64 URL-safe suffix
characters. Never supply a real credential. `TWOFACTOR_TIMEOUT_SECONDS`
defaults to 10 and accepts 1 through 15 seconds.

### Provisional contract and outcomes

- Preserve the complete Indian E.164 number including the plus sign.
  Set `TWOFACTOR_TEMPLATE_NAME` explicitly on the test worker. Use a synthetic
  name of 1?64 ASCII letters, digits, underscores or hyphens. The worker
  places the existing six-digit string in `var1`, including leading zeroes.
  No shared account template is selected by default.
-   The offline fixture requires HTTP 200, Status set to Success and Details
  containing a nonzero canonical UUID. This conservative response shape
  requires account confirmation. The worker discards the reference, records
  acceptance as sent and leaves `delivered_at` unset.
- HTTP 200 with Error is a terminal rejection. Authorization and redirect
  failures are configuration failures. Only HTTP 429 with an explicit Error
  response is modeled as a retryable refusal. A timeout, 5xx, malformed
  success or uncertain outcome fails closed. Confirm rejection semantics
  before using any retry in production.
- No provider idempotency guarantee is assumed. The existing SMS quota
  transaction, lease, generation check and crash marker protect each
  submission. Never replay an ambiguous SMS or switch transports on timeout.

### Header-authenticated live transport

The existing header-based transport remains available only through the explicit
`AUTH_SMS_PROVIDER=2factor_live` selection. It uses POST
`/API/V1/OTP/SEND`, `X-API-Key`, and JSON fields `to`, `template_name`, and
`var1`. It is independent of the Custom OTP transport below; neither transport
falls back to the other.

Its fixed HTTPS host, default certificate/hostname verification, bounded
timeout, response limit, and redirect rejection remain unchanged. Only HTTP 200
with `{"status":"sent","session_id":"..."}` is provider acceptance. It is not
proof of handset receipt. Failures are terminal for this one-shot path.

### Custom OTP URL transport (disabled by default)

The separate `AUTH_SMS_PROVIDER=2factor_custom_live` mode implements the
account's dashboard-provided Custom OTP contract:

```text
GET https://2factor.in/API/V1/:api_key/SMS/:phone_number/:otp_value/:otp_template_name
```

The provider host is fixed to `2factor.in`. The API key, canonical Indian E.164
mobile (including `+91`), backend-generated six-digit OTP and configured
template are individually percent-encoded as path segments; the `+` is sent as
`%2B`. `OPV_PRORTAL` is the approved temporary template name supplied for this
pilot. `AUTOGEN` and provider-side OTP verification are not used.

The adapter verifies TLS certificates and hostname, uses the configured
1–15-second timeout and bounded response, does not follow redirects, and accepts
only HTTP 200 with exactly `{"Status":"Success","Details":"<session-id>"}`.
Malformed or ambiguous outcomes are terminal; the worker never automatically
retries this transport or switches to the header-based API. The provider
reference is discarded and terminal outbox payload cleanup remains in effect.

**URL logging risk:** this API places the credential, phone number and OTP in
the HTTPS request path. The client disables HTTP debug output and does not
include the request target in application exceptions or logs. HTTPS protects
the path in transit, but cannot prevent 2Factor, its edge infrastructure, or
any provider-side proxy/WAF/APM/access-log system from recording it. Before any
live use, obtain provider confirmation of path redaction and retention controls.
If the provider cannot confirm suitable protections, do not use this transport;
prefer the header-based route.

Both live transports are development/testing pilot-only and require the same
worker-only key, exactly one canonical Indian mobile in
`TWOFACTOR_ALLOWED_NUMBERS`, India-only country scope, circuit breaker,
account/template confirmation flags, one selected challenge, and interactive
`SEND ONE 2FACTOR SMS` approval. Credentials are absent from API configuration.
The live flags default to false. SMS quotas, encrypted outbox, lease ownership,
generation checks, replay prevention and ambiguous-outcome handling remain in
the shared worker path.

Select one transport explicitly. For the new Custom OTP route, use:

```powershell
.\.venv\Scripts\python.exe -m scripts.communication_pilot verify
.\.venv\Scripts\python.exe -m scripts.communication_pilot run-api --twofactor-custom-sms-queue
```

Complete and verify the registration email step first. Request the phone OTP
through the authenticated registration-phone route. Only after separate
approval for that exact SMS, use a worker terminal and inject the key without
writing it into a file or command history:

```powershell
$secureKey = Read-Host -Prompt '2Factor API key (hidden)' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
try {
    $env:TWOFACTOR_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    $secureKey.Dispose()
}
$env:TWOFACTOR_ALLOWED_NUMBERS = '["+91<approved-mobile>"]'
$env:TWOFACTOR_TEMPLATE_NAME = 'OPV_PRORTAL'
$env:TWOFACTOR_LIVE_ENABLED = 'true'
$env:TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED = 'true'
$env:TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED = 'true'
try {
    .\.venv\Scripts\python.exe -m scripts.communication_pilot run-twofactor-custom-once
    if ($LASTEXITCODE) { throw 'The one-shot worker did not complete successfully.' }
} finally {
    Remove-Item Env:\TWOFACTOR_API_KEY -ErrorAction SilentlyContinue
}
```

The launcher passes the key only to the worker subprocess and removes it from
its own process environment after that subprocess exits. The PowerShell
`finally` block removes it from the terminal process environment as well. The
worker prompts for the selected challenge ID without echo and requires the
typed one-send confirmation before database access. Verify receipt privately,
then verify the OTP through the existing backend endpoint; do not ask the
provider to verify it. Check terminal outbox cleanup and pending-mobile
registration status. Do not retry or request a replacement after any uncertain
provider outcome without new approval.

The header-based transport remains available via
`run-api --twofactor-sms-queue` and `run-twofactor-once`; those commands do not
select the Custom OTP route.

The mode requires all of the following worker settings:

- `AUTH_SMS_PROVIDER=2factor_live` or `2factor_custom_live`,
  `AUTH_SMS_ALLOWED_COUNTRIES=["IN"]` and
  `AUTH_SMS_CIRCUIT_BREAKER_ENABLED=true`.
- `TWOFACTOR_LIVE_ENABLED=true` only for an explicitly approved one-shot.
- `TWOFACTOR_API_KEY`, injected only into the worker process by secret
  management. Never put it in API settings, source, command history or shared
  environment files.
- `TWOFACTOR_ALLOWED_NUMBERS` as a JSON list containing exactly one canonical
  `+91` mobile number. It is not a wildcard or a country-wide allowlist.
- `TWOFACTOR_TEMPLATE_NAME`, configurable by environment. `OPV_PRORTAL` is
  the dashboard-provided approved temporary template for this pilot. The
  implementation cannot independently verify account-side template state.
- `TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED=true` and
  `TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED=true` only after written,
  account-specific confirmation. These flags are operator attestations, not
  provider verification. All live and confirmation flags default to false.

No real key or provider request was used to implement or test either live
transport. Confirm account-specific DLT, sender/template, variable mapping,
billing, rejection semantics, fallback behavior and delivery reporting before
controlled delivery. Keep email mocked/disabled for SMS-only tests, preserve
the existing quota limits and circuit breaker, and maintain mandatory
email-then-mobile registration verification.

### Gate before a controlled live pilot

1. Retain the dashboard approval for the exact Connect template and confirm the
   product-specific sender header, template text, variable position, service
   category, operator chain and applicable consent. Do not reuse another
   product's template or assume approval transfers.
2. Obtain written confirmation of this account's selected route (header or
   Custom OTP), E.164 format, response schema, definite rejection signals,
   billing, fallback channels and delivery reports. Block provider-generated
   fallback OTP.
3. Keep a separate Connect credential, database and quota policy. The
   owner-reported shared balance is not a Connect allocation. Neither the
   account balance nor a second product's usage is visible to the local
   guard. Confirm provider-side subaccount or spending isolation and an
   approved Connect budget before any pilot. Do not raise local caps based
   on the shared credit balance. Preserve the circuit breaker, destination
   and account limits, and the OTP slot reserved in each window.
4. Keep live flags false until every item is confirmed and the owner separately
   approves the exact recipient and single send. See
   [the combined pilot](development.md#combined-delivery-pilot) for offline
   validation.

## Separate database identities

The API, OTP delivery worker, notification worker, invitation worker and schema
migration must use distinct MongoDB users and connection URIs. The application
never creates these users or changes database roles. Store each secret in the
corresponding deployment secret store or ignored local file; never copy
connection strings into command history, logs or source control.

| Process | URI setting / local env file | Minimum authentication-related actions |
| --- | --- | --- |
| API | `MONGODB_URI` / `.env` | `find`, `insert`, and `update` only on the collections its routes use: `users`, `auth_otp_active_challenges`, `auth_otp_delivery_outbox`, `auth_sessions`, and `auth_rate_limits`; `insert` on `auth_audit_events`. Add existing application collections needed by non-auth routes, still without DDL or delete actions. |
| OTP worker | `AUTH_WORKER_MONGODB_URI` / `.env.worker` | `find`/`insert` on `users`; `find`/`update` on `auth_otp_active_challenges` and `auth_otp_delivery_outbox`; `insert` on `auth_audit_events`. No session, rate-limit, index, validator, or collection-management privileges. |
| Contact-change notification worker | `NOTIFICATION_WORKER_MONGODB_URI` / `.env.notification-worker` | `find`/`update` on `notification_outbox`; `find` on `auth_contact_change_challenges`; `insert` on `auth_audit_events`. Add `auth_rate_limits` actions only when processing the existing SMS notification channel. |
| Invitation worker | `INVITATION_WORKER_MONGODB_URI` / `.env.invitation-worker` | See the resource-level invitation worker table in [organization-invitations-v8.md](organization-invitations-v8.md#database-identities-and-exact-actions). |
| Migration operator | `MONGODB_MIGRATION_URI` / `.env.migration` | Temporary database-scoped `listCollections` and `createCollection`; collection-scoped `listIndexes`, `collMod` and `createIndex` for the migration's validator/index collections; `find`, `insert`, and `update` on `opv_schema_versions`; and `find`/`update` on `users` for idempotent legacy-field backfills. No `dropCollection`, `dropIndex`, or remove privileges. Remove or disable this user after migration. |

Worker and migration URI settings are explicit validation aliases. A worker
started with only `MONGODB_URI` must not fall back to that credential. The
checked-in `.env.worker.example`, `.env.notification-worker.example`,
`.env.invitation-worker.example` and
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
stable key. Use the scoped command above for Resend. For mock delivery run
`python -m scripts.auth_delivery_worker` alongside the API.
Provider errors do not change the generic 202 response. If all delivery
attempts fail, the challenge is invalidated and a privacy-safe audit event is
recorded; a new request can be made after the cooldown.

The worker supplies the challenge ID to the adapter for idempotency. The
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
old and new contact notices, the verified-account email for mobile changes, and the
`contact_change_succeeded` audit event inside a MongoDB multi-document
transaction when supported by the deployment (`session.with_transaction`).
If contact replacement fails or any write in the transaction raises, the
transaction aborts so no success notifications, completion marks, or success
audit events are committed.

Each old/new notification intent uses a deterministic 64-hex HMAC identifier derived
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
- A successful provider call means acceptance. It does not establish handset
  or mailbox delivery. Workers distinguish acceptance, retryable rejection,
  permanent failure, configuration failure and ambiguous submission in memory.
  Existing MongoDB statuses and error codes are unchanged.
- Before SMS I/O the worker sets the processing record's `available_at` to
  `expires_at` in the quota reservation transaction. Only a known retryable
  rejection reopens the job. A timeout, unknown exception or recovery of a
  marked job fails closed. A crash between reservation and submission may
  therefore lose a message. Request a fresh challenge through the normal
  cooldown and rate limits. Never replay an uncertain submission manually.
- Workers require a current lease token with over 30 seconds left before
  dispatch. Completion, retry and deferral require an unexpired owned lease.
  A timeout cannot recall a request already handed to an external provider.
  Stop old workers before deploying this behavior. Older workers do not
  understand the SMS recovery marker.

### Resend transactional email notices

The encrypted notification outbox sends completed email-change notices to both
the old and newly verified addresses. Resend uses the existing fixed-origin
transport; its key is held only by the separately configured notification
worker. The API stores rendered content encrypted so retries retain an identical
payload. A completed mobile change keeps the old and new mobile intents and
adds one email to the active account's verified address. The contact-change
transaction already ends sessions, so this produces no extra session email.

Explicit session revocation, logout-all and refresh-token reuse that actually
revokes a session enqueue a security email in the same transaction as the
revocation and audit record. The session write checks ownership and only a
winning update can enqueue. Routine logout remains separate. The account
must be active, undeleted and have a verified email address to receive a
notice. Session notifications require MongoDB transaction support.

See [the account security event matrix](transactional-email.md#account-security-events-com-5b)
for recipient selection, intentional exclusions and worker rollout.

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
  destination and account, plus the configured global hourly/daily SMS
  circuit breaker. Set `AUTH_SMS_ALLOWED_COUNTRIES` on both API and worker
  for HTTP SMS, for example `["IN"]` for an India-only deployment. Mock and
  disabled configurations allow an empty list. Only canonical E.164 numbers
  resolving to exactly one recognized region pass the delivery guard.
- SMS requires a transaction-capable MongoDB deployment. Delivery reservations
  debit all applicable UTC windows and fence the outbox together. A denied
  reservation rolls back. Request abuse counters and OTP attempt limits
  remain independent. Provider I/O happens outside the transaction.
- Notifications leave one slot per applicable window for OTPs and defer to
  the blocking window's reset. A limit of one reserves that entire window
  for OTPs. Notification expiry still applies. Each authorized retry takes
  a new quota reservation.
- `AUTH_AUDIT_RATE_LIMIT_MAX_PER_WINDOW` bounds redundant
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
| OTP worker (`AUTH_WORKER_MONGODB_URI`) | `users` | `find`, `insert` | Unchanged |
| OTP worker | `auth_otp_active_challenges`, `auth_otp_delivery_outbox` | `find`, `update` | Unchanged |
| Notification worker (`NOTIFICATION_WORKER_MONGODB_URI`) | `auth_contact_change_challenges` | `find` | Verifies completion before sending notices |
| Notification worker | `notification_outbox` | `find`, `update` | Claims leases and marks terminal delivery status |
| Notification worker, when processing SMS | `auth_rate_limits` | `find`, `insert`, `update` | Required for `SmsDeliveryGuard` quotas |
| OTP and notification workers | `auth_audit_events` | `insert` | Sanitized delivery audit events |
| Migration operator (`MONGODB_MIGRATION_URI`) | Database + V6 collections | `listCollections`, `createCollection`, `listIndexes`, `collMod`, `createIndex`, plus `find`/`insert`/`update` on `opv_schema_versions` and `find`/`update` on `users` | Temporary; revoke after V6 migration completes |
