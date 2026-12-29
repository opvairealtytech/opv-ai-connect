# OPV AI Connect · Frontend integration reference

Phase G2 · 26 December 2026 · [Readiness audit](g1-readiness.md) · [Generated OpenAPI](openapi-g2.json)

Use this guide alongside the generated schemas. Paths below use the default prefix. Replace brace parameters with opaque IDs, never names or array positions. Object IDs are 24 hexadecimal characters. The service accepts JSON with no extra fields. Times are timezone-aware ISO 8601 strings. Examples use placeholders, never real contacts or credentials.

## Browser contract

Use an explicitly approved origin, HTTPS, and `credentials: "include"` on login, registration verification, refresh and logout. Allow exactly the deployed scheme, host and port in `CORS_ORIGINS`. Browser scripts cannot set Origin. The server accepts GET, POST, PATCH, DELETE and OPTIONS for CORS and permits Authorization, Content-Type, Idempotency-Key and X-CSRF-Token. No DELETE operation is implemented. Read `X-Request-ID` on responses for support. A rejected preflight or a response without CORS headers can surface as a fetch error without a readable HTTP status.

| Access label | What to send |
|---|---|
| Public | No credentials required. Avoid attaching a stale bearer to registration. |
| Registration | Use the short-lived bearer returned after email verification for both phone steps. |
| Full | `Authorization: Bearer <access>` for a completed, active account. |
| Recent | Full bearer and login or step-up within 15 minutes. Refresh does not reset this clock. |
| CSRF | Allowed Origin, matching `opv_csrf` cookie and `X-CSRF-Token`, plus the cookies issued to this session. |
| Named permission | Full bearer plus active membership and the named permission in this path's organization. |

Refresh and CSRF cookies are host-only, Secure, scoped to `/api/v1/auth`, SameSite Strict by default, with the remaining refresh lifetime as Max-Age. Only `opv_refresh` is HttpOnly. Capture `csrf_token` from JSON. A page at another host or outside the cookie path may not read `opv_csrf`. The test client could not read it at its own page path. After reload POST /api/v1/auth/csrf with credentials included and an approved Origin. Both cookies are required. Read csrf_token from the no-store JSON response and call refresh with that header. Bootstrap checks the live session without extending it. Sign in again if either cookie is absent or stale. Avoid storing refresh tokens in JavaScript. Keep access and CSRF values out of logs, analytics, URL parameters and persisted UI state.

Serialize refresh across concurrent requests and tabs. Replace both in-memory values on success. A concurrent stale refresh can revoke the session. Never automatically replay a failed mutation. When a recent-auth action returns 401, distinguish an expired session from a step-up requirement via `GET /auth/me` with a current bearer. If that succeeds, offer step-up. Avoid retry loops.

## Operations

The table lists all 38 application operations. Bodies refer to components in the OpenAPI snapshot or the examples below. Dash means no body. All endpoints can also return generic errors. Common exceptions are listed separately. Paths include the prefix.

| Method and path | Access | Request | Success |
|---|---|---|---|
| GET /api/v1/health | Public | - | 200 `{"status":"ok"}` |
| GET /api/v1/health/live | Public | - | 200 `{"status":"alive"}` |
| GET /api/v1/health/database | Public | - | 200 connected, 503 disabled or unavailable, all in `status` |
| POST /api/v1/auth/register/request-otp | Public email / Registration phone | RegistrationEmailOtpRequest or RegistrationPhoneOtpRequest | 202 OtpAcceptedResponse |
| POST /api/v1/auth/register/verify-otp | Public email / Registration phone | VerifyOtpRequest | 200 AuthTokenResponse |
| POST /api/v1/auth/login/request-otp | Public | LoginEmailOtpRequest or LoginPhoneOtpRequest | 202 OtpAcceptedResponse |
| POST /api/v1/auth/login/verify-otp | Public | VerifyOtpRequest | 200 AuthTokenResponse |
| POST /api/v1/auth/csrf | Approved Origin + both cookies | - | 200 CsrfResponse |
| POST /api/v1/auth/refresh | CSRF | - | 200 AuthTokenResponse |
| POST /api/v1/auth/logout | Full + CSRF | - | 204 |
| GET /api/v1/auth/me | Full | - | 200 CurrentUserResponse |
| GET /api/v1/auth/sessions | Full | - | 200 SessionListResponse |
| POST /api/v1/auth/sessions/{session_id}/revoke | Full, own session | - | 204 |
| POST /api/v1/auth/logout-all | Full | - | 204 |
| GET /api/v1/auth/login-history | Full | Query `limit=20&offset=0` | 200 LoginHistoryResponse |
| POST /api/v1/auth/contact-change/request | Recent | ContactChangeRequest | 200 ContactChangeResponse |
| POST /api/v1/auth/contact-change/verify | Recent | ContactChangeVerifyRequest | 200 NewChallenge or CompletedChange |
| POST /api/v1/auth/contact-change/resend | Recent | ContactChangeResendRequest | 200 ContactChangeResponse |
| POST /api/v1/auth/contact-change/cancel | Recent | Required query `operation_id`, no body | 204 |
| POST /api/v1/auth/step-up/request-otp | Full | StepUpOtpRequest | 202 OtpAcceptedResponse |
| POST /api/v1/auth/step-up/verify-otp | Full | VerifyOtpRequest | 200 StepUpVerifiedResponse |
| POST /api/v1/organizations | Full | OrganizationCreate, optional Idempotency-Key | 201 OrganizationResponse |
| GET /api/v1/organizations | Full | - | 200 OrganizationResponse[] |
| GET /api/v1/organizations/{organization_id} | organization.read | - | 200 OrganizationResponse |
| PATCH /api/v1/organizations/{organization_id} | organization.update | OrganizationUpdate | 200 OrganizationResponse |
| POST /api/v1/organizations/{organization_id}/switch | organization.read | - | 200 OrganizationResponse |
| POST /api/v1/organizations/{organization_id}/invitations | members.invite | InvitationCreate | 200 InvitationResponse |
| GET /api/v1/organizations/{organization_id}/invitations | members.read | - | 200 InvitationResponse[] |
| POST /api/v1/organizations/{organization_id}/invitations/{invitation_id}/accept | Full, matching verified recipient | InvitationAccept | 200 `{"id":"<invite>","status":"accepted"}` |
| POST /api/v1/organizations/{organization_id}/invitations/{invitation_id}/resend | members.invite | - | 200 `{"status":"resent"}` |
| POST /api/v1/organizations/{organization_id}/invitations/{invitation_id}/cancel | members.manage | - | 200 `{"status":"cancelled"}` |
| GET /api/v1/organizations/{organization_id}/members | members.read | - | 200 member array |
| PATCH /api/v1/organizations/{organization_id}/members/{membership_id} | members.manage | MemberRoleUpdate | 200 `{"status":"updated"}` |
| POST /api/v1/organizations/{organization_id}/members/{membership_id}/suspend | members.manage | - | 200 `{"status":"suspended"}` |
| POST /api/v1/organizations/{organization_id}/members/{membership_id}/remove | members.manage | - | 200 `{"status":"removed"}` |
| GET /api/v1/organizations/{organization_id}/permissions | Full + active membership | - | 200 sorted permission strings |
| POST /api/v1/organizations/{organization_id}/members/{membership_id}/reactivate | members.manage | - | 200 status active |
| GET /api/v1/organizations/{organization_id}/roles | roles.read | - | 200 role array |

## Registration, login and recovery of browser state

1. Submit the email registration example. Supply a two-letter ISO country and its matching valid international phone number, HTTP(S) website, names and affirmative terms acceptance. Marketing consent defaults to false. The channel discriminator is required.
2. A 202 acknowledges intake only. Save the challenge ID. Verify using the six-character numeric string supplied by the recipient. Do not convert it to a number. A registration session has a limited bearer and no refresh cookie. The CSRF field may be empty. It cannot call `/me` or tenant endpoints.
3. Send `{"channel":"phone"}` to the registration request route with that bearer. Verify the new challenge with that same bearer. The server uses the registered phone number. Success completes onboarding and issues the full session.
4. For returning users start login with one of the login bodies and verify via the login route. Use the newest challenge only. Resend by repeating the relevant request after cooldown. Show the same acknowledgement regardless of account existence.
5. Use the full token for `/me`. Default access lifetime is 600 seconds. Refresh before expiry with CSRF and cookies. The default absolute refresh lifetime is 14 days, idle cutoff 60 minutes. A refresh response can omit a meaningful onboarding state. Re-fetch `/me`.
6. Current logout clears both cookies and revokes the current session. Logout-all uses the bearer, clears cookies and revokes all sessions. Revoking an individual session uses its session ID and does not clear local cookies. Clear application state on logout or session loss. Never parse a 204 as JSON.

Example request bodies in order for registration, verification, email login and phone login. Each line is a separate template.

~~~jsonl
{"channel":"email","email":"<email>","first_name":"<given>","last_name":"<family>","country_code":"GB","company_website":"https://example.org","phone_number":"<valid matching E.164>","terms_accepted":true,"marketing_consent":false}
{"challenge_id":"<32 to 64 URL-safe characters>","code":"<six digits>"}
{"channel":"email","email":"<verified email>"}
{"channel":"phone","phone_number":"<verified E.164>"}
~~~

Example response shapes for request, full verification, current user, sessions and history.

~~~jsonl
{"status":"accepted","challenge_id":"<challenge>"}
{"access_token":"<access>","token_type":"Bearer","expires_in":600,"onboarding_status":"completed","csrf_token":"<csrf>"}
{"id":"<user>","email":"<email>","full_name":"<name>","phone_number":null,"onboarding_status":"completed"}
{"sessions":[{"id":"<session>","created_at":"<UTC>","last_used_at":"<UTC>","expires_at":"<UTC>","current":true,"device_type":"desktop","browser_name":null,"browser_version":null,"os_name":null,"os_version":null}]}
{"items":[{"event_type":"login_succeeded","outcome":"success","channel":"email","timestamp":"<UTC>","device_type":null,"browser_name":null,"browser_version":null,"os_name":null,"os_version":null}],"limit":20,"offset":0}
~~~

Login history accepts integer limit 1–100 and offset ≥0. It returns newest first, with no total count. Advance by rows received. The default history window is 365 days. Sessions are unrevoked and unexpired by absolute time. Idle eligibility is checked separately. Organization, member, invitation and role arrays accept limit (1 to 100, default 100) and offset (default 0, nonnegative). Organizations sort by name then ID, others by ID. Stop at a short page. Concurrent edits can shift offsets. Sessions remain unpaged.

## Step-up and contact change

Request step-up with `{"channel":"email"}` or `{"channel":"phone"}`. Verify with VerifyOtpRequest. Expect `{"status":"verified","last_reauthenticated_at":"<UTC>"}`. This updates the current session. A step-up is not a new login.

For an email or mobile change keep the same bearer. Use `email` or `mobile` for purpose, unlike OTP channel `phone`. Example flow:

~~~jsonl
{"purpose":"email","new_identity":"<new email>"}
{"operation_id":"<operation>","challenge_id":"<existing challenge>","stage":"existing","status":"accepted"}
{"operation_id":"<operation>","challenge_id":"<existing challenge>","code":"<six digits>"}
{"operation_id":"<operation>","stage":"new","challenge_id":"<replacement challenge>"}
{"operation_id":"<operation>","challenge_id":"<replacement challenge>","code":"<six digits>"}
{"operation_id":"<operation>","stage":"completed"}
~~~

Use the challenge_id from the first verify response directly. Resend is optional. Resend may be throttled and supersedes the previously delivered code. Never infer availability of a new contact from the response. Support cancellation by query parameter, and redact query strings from telemetry. Completion revokes sessions and queues notifications for the old and new contacts. Clear local authentication and sign in again.

## Organization workflows and permissions

1. After login fetch organizations. An empty array is valid. The list is scoped to active memberships and active, nondeleted organizations sorted by name. Create with `{"name":"Sample Team","slug":"sample-team"}`. Names are 1–200 characters. Use a lowercase alphanumeric slug, 2–63 characters, with single internal hyphens. Optional fields are shown below. Use valid ISO country codes, IANA zones or UTC and HTTP(S) websites.
2. On create send a stable opaque Idempotency-Key of 1–128 characters for the same actor and payload, with a fresh key per new intent. Same key and payload replays the 201 result. A changed payload returns 409. Approved cross-origin browser requests support this header. Do not silently remove it for a retry.
3. Switching returns the selected organization. It does not issue a new bearer or set a server-wide active organization. Keep selected IDs in client state, scope cached data by account and organization and discard stale responses on switching or losing access. PATCH with only changed fields, e.g. `{"timezone":"UTC"}`. At least one is required. Name, slug and timezone cannot be cleared. Never submit owner, status, timestamps or actor IDs.
4. Read the permissions subresource to render controls for the selected tenant. Re-fetch after switching or membership changes. Treat the server as authoritative on every action.
5. Select a tenant role and create an invitation. Only the pending, unexpired list is exposed. A second pending invitation for the same normalized email conflicts. Resend rotates the token, preserves the original seven-day expiry and is limited to five resends at least 60 seconds apart. Cancel with the invitation ID. Do not use the outbox as a frontend API.
6. Acceptance requires organization ID, invitation ID and token, and the recipient must be fully authenticated with matching verified email. The mock worker sends /accept-invitation#organization_id=<org>&invitation_id=<invite>&token=<secret> on its first configured CORS origin (loopback port 5173 by default). Parse the fragment before loading third-party scripts, immediately remove it with history.replaceState, keep context in memory through registration or login, and require explicit acceptance. Reopen the link if state is lost. Never log the URL or include it in redirects or analytics. Only use the body for the token. On acceptance refresh organizations and select the new tenant. A changed role definition, revoked inviter authority, cancelled or consumed invitation, expired token or active or suspended membership prevents joining.
7. Use the membership ID for modification. Send `{"role_id":"<role>"}` to PATCH. Suspend and remove take no body. Refresh permissions and lists after changes. Owner assignment and modification, self-modification, foreign roles and grants exceeding the actor's permissions are denied. Removed and suspended memberships cannot regain access by replaying an invitation. Reactivate a suspended member using the bodyless reactivate operation. A removed member needs a fresh invitation created strictly after removal. Rejoining reuses the membership ID with the newly authorized role. There is no ownership transfer.

Example organization, role and member responses, followed by invitation create body, response and acceptance body:

~~~jsonl
{"id":"<org>","name":"Sample Team","legal_name":null,"slug":"sample-team","industry":null,"business_email":null,"business_phone":null,"website":null,"country":null,"timezone":"UTC","status":"active","created_at":"<UTC>","updated_at":"<UTC>"}
[{"id":"<role>","name":"Agent","permissions":["organization.read","members.read"]}]
[{"id":"<membership>","user_id":"<user>","role_id":"<role>","status":"active"}]
{"email":"<recipient>","role_id":"<role>"}
{"id":"<invite>","email":"<recipient>","role_id":"<role>","status":"pending","expires_at":"<UTC>","resend_count":0,"created_at":"<UTC>"}
{"token":"<opaque invitation token, 32 to 256 characters>"}
~~~

Default role capabilities for implemented organization routes:

| Role | Organization read / switch | Update | Member and invitation lists | Invite / resend | Manage / cancel | Role list |
|---|---|---|---|---|---|---|
| Owner | Yes | Yes | Yes | Yes | Yes | Yes |
| Administrator | Yes | Yes | Yes | Yes | Yes | Yes |
| Manager | Yes | No | Yes | Yes | No | Yes |
| Agent | Yes | No | Yes | No | No | No |
| Viewer | Yes | No | Yes | No | No | No |

Some role permissions, including organization.delete, roles.manage and audit_logs.read, do not have matching public handlers. There is no member profile expansion. Do not infer contact details from user IDs.

## Failure contract

Application errors normally look like `{"error":{"status":403,"message":"Forbidden","request_id":"<correlation>"}}`. The message is a generic HTTP phrase. Do not expect field-level errors or branch on server exception text. Database health, preflight failures and responses blocked by the browser differ.

| Code | Interpretation and client action |
|---|---|
| 400 | Invalid/expired challenge, operation or create key. Ask for fresh input. Browser preflight may also fail with 400. |
| 401 | Missing, limited, expired, idle or revoked session, or recent authentication required. Refresh once only if appropriate. |
| 403 | Tenant/role, recipient, token or CSRF rejection. Recheck allowed actions and request context. |
| 404 | Unavailable resource, TTL-cleaned invitation or unknown/revoked session. Refresh lists. |
| 405 | Wrong method. Check the Allow header. |
| 409 | Conflict, such as duplicate slug on creation or PATCH, reused key with changed payload, existing membership or nonpending invitation. Reconcile before retry. |
| 410 | Expired invitation still present. TTL removal may instead yield 404. |
| 422 | JSON, path, pagination or contact validation failed. Invalid organization path length can yield 422 while invalid identifier syntax can yield 403. |
| 429 | Cooldown, quota or attempt policy. No reliable retry countdown in the generic envelope. |
| 500 | Unexpected error. Check server state before any retry. |
| 503 | Database, authentication, transaction or provider configuration unavailable. Check readiness. |

Default OTP lifetime is 300 seconds, with five verification attempts and a 60-second request cooldown. Default scoped limits are five per identity and twenty per IP per 900-second window, with additional SMS and operation-specific controls. Treat the server as authoritative. No client-side timer guarantees acceptance.

## G2 upgrade notes

- Existing arrays retain their shape but now return at most 100 organizations, invitations, members or roles by default. Page through all results.
- Pre-G2 random CSRF cookies do not satisfy the new refresh-bound check. Require a fresh login on upgrade. Never persist refresh tokens in browser storage.
- Contact verification at the new stage adds challenge_id. Duplicate PATCH slugs now produce 409. The mock invitation message now carries a fragment link.
- The G2 OpenAPI export describes error envelopes, optional registration credentials and typed responses. Cookie and Origin requirements are described on each affected operation. Authorization and recent authentication remain conditional on workflow state. Development/testing expose /docs, /redoc and /openapi.json. The original G1 export is historical.
- Delivery uses the existing NotificationProvider interface and mocks only. Five total notification send reservations include the first call and at most four retries. A crash after reservation consumes that attempt. Completion and quota deferrals before reservation consume none. Provider idempotency and production delivery still need independent verification.
