# Resend transactional email

The transactional notification and invitation workers use the existing
encrypted MongoDB outboxes and fixed-origin `ResendTransport`. The API never
receives a Resend API key. Both workers default to `mock`; their provider
selectors and worker credentials are independent:

| Worker | Settings file | Provider selector | Worker-only key |
| --- | --- | --- | --- |
| Account security notifications | `.env.notification-worker` | `NOTIFICATION_EMAIL_PROVIDER` | `NOTIFICATION_RESEND_API_KEY` |
| Organization invitations | `.env.invitation-worker` | `INVITATION_EMAIL_PROVIDER` | `INVITATION_RESEND_API_KEY` |

`TRANSACTIONAL_SUPPORT_EMAIL` is a public configuration value. Set the same
approved address in the API and the relevant worker settings. Resend worker
configuration is rejected unless this address and a correctly formatted key
are present. In development/testing it also requires exactly one lowercase
recipient in the worker-specific allowlist. Production/staging may omit that
test allowlist, but must explicitly select Resend; mock transactional delivery
is rejected in staging/production so jobs cannot be marked sent without being
delivered. Do not copy real credentials into example files or source control.
The SMTP OTP provider uses the shared HTML and plain-text rendering when a
challenge context is supplied. Its message ID and TLS settings are unchanged.
Neither transactional worker selects SMTP.

## Event coverage

- A completed email-address change creates the existing atomic notification
  intents for both the previous and newly verified addresses. Resend renders a
  purpose-specific security notice for each recipient without including either
  address in the message.
- Organization invitation creation and resend continue to create the
  invitation and encrypted outbox record transactionally. The message includes
  the existing application-origin acceptance URL, invitation expiration and
  configured support contact.
- OTP messages remain on the authentication delivery path. Passwordless
  authentication and mandatory email/mobile registration verification are
  unchanged.

## Account security events (COM-5B)

| Operation | Notification policy |
| --- | --- |
| Completed email change | One email to each distinct old and newly verified address. |
| Completed mobile change | Keep both old and new mobile SMS intents. Add one email to the verified account address. Production SMS delivery for these intents remains unsupported. |
| Explicit session revocation | One email for an owned, unexpired session that transitions to revoked. |
| Logout-all | One email for the operation if at least one unexpired session was revoked, regardless of session count. |
| Refresh-token reuse | One email only when an authenticated refresh context fails rotation and an active session is actually revoked. The refresh request still returns 401. Concurrent requests can trigger this protection. |
| Session revocation during contact replacement | Covered by the contact notices. No extra session email. |
| Normal sign-in, refresh, individual logout, idle timeout or expiry | No security email. A requested sign-in code remains a separate authentication message. |
| Registration, verification, resend and step-up | Keep existing challenge messages. No additional account security email on success or failure. |
| Contact request, intermediate verification, cancellation, conflict or failed verification | No completion notice. Existing verification challenges follow the authentication workflow. |
| Invalid or unauthorized requests, expired tokens, already revoked sessions, rate limits | No security email. Existing audit and rejection paths still apply. |
| Delivery success or failure | Worker audit only. Never recursively notify. |
| Suspicious activity, new device detection, account recovery and password events | No independent notification source. The suspicious-activity audit enum alone does not trigger mail. Authentication remains passwordless. |
| Organization invitations, role and membership changes | Invitations retain their separate worker. No new tenant or role alerts. |

New account emails use the verified normalized address of the active, undeleted
user read inside the transaction. No request field chooses an email destination.
Recipients are snapshots at event time. The worker does not re-read users or
acquire tenant permissions. Security copy contains no contact values, device
details, tokens or session identifiers. The configured support mailbox is public.

Contact jobs still require a completed operation for the same user. Recovery
verifies the original operation and identities and reuses the deterministic
notification IDs. A duplicate check precedes transactional inserts because a
MongoDB duplicate-key error aborts a transaction. The unique index remains
the final guard. Deduplication is bounded by outbox retention.

Session revocation, audit and outbox creation commit together. A failed write
rolls back the transaction. A provider failure after commit cannot reverse a
revocation. The existing V6 field `contact_change_id` holds an opaque
`session:`-prefixed operation ID for session jobs. The prefix cannot occur in
contact operation IDs. Both session ciphertexts authenticate the operation and
account in addition to the notification ID and channel. The worker accepts
only a matching encrypted session event in this namespace. No synthetic contact
records, database migration, new indexes or additional worker grants are needed.

Deploy the updated worker before enabling new producers. Older workers cannot
interpret the new envelopes. API access to the notification outbox must include
find and insert. The narrowly scoped communication pilot is separate from the
application replica set and its permissions have not been expanded.

The worker uses the existing one-day job deadline, lease checks, five-attempt
limit, stable provider key and encrypted rendered payload. Terminal completion
clears the encrypted recipient and message. Expired jobs are removed by TTL.

Templates include responsive HTML and plain text, use no tracking pixels or
external images, and escape all dynamic HTML. Invitation URLs come only from
the configured CORS origin and backend-generated invitation identifiers and
tokens; no request-controlled redirect is used. The sender is fixed to
`OPV AI Connect <noreply@opvaiconnect.com>`.

For invitations and security notices, the API stores the rendered template
in the existing encrypted outbox payload.
Retries therefore reuse identical subject, text, HTML, and reply-to values.
Resend idempotency keys are opaque hashes of stable outbox IDs. Resend retains
keys for 24 hours; the transport stops submitting after a conservative
23-hour window measured from outbox creation. Invitation attempts beyond that
window fail closed instead of risking duplicate mail. A provider acceptance
is not proof of inbox receipt. Ambiguous submissions are not automatically
retried, and terminal outcomes clear encrypted payloads.

The notification worker selects only email records when configured for
Resend; it does not claim or consume the separate SMS notification records.
Those records remain under the existing mock-only path. Keep SMS delivery
disabled until its separate provider gate is approved.

## COM-5A offline review

From `backend`, run `.\.venv\Scripts\python.exe -m scripts.preview_emails` and
open [the local gallery](../previews/com5a/index.html). The gallery embeds nine
fictional messages. Select a message, width and appearance to review HTML or
plain text. Each adjacent HTML file contains one standalone email. These files
use fixed dates, a dummy code and reserved example domains. Generation reads
no provider settings and makes no delivery requests.

The shared layout uses the OPV violet, deep violet, lavender and neutral
colors from `frontend/src/styles/tokens.css` and system fonts. The product
name is live text. No logo, hosted font, pixel or remote image is needed.
Base styling is inline. Narrow-screen and dark-mode overrides depend on
client support. Real inbox rendering can differ from browser previews.

Set the same approved `TRANSACTIONAL_SUPPORT_EMAIL` for the authentication
worker if a public contact address should appear in OTP messages. Without it,
the footer directs readers to their organization administrator. OTP support
text has no links. Invitation and notification reply-to settings are unchanged.

OTP retries use the original challenge expiration in UTC to the second.
Keep the renderer version and public support address stable for the lifetime
of pending OTP deliveries. Drain previous OTP jobs before changing them.
Already serialized invitation and notification payloads retain their original
content. No gallery data is used by the workers.

## Offline validation

From `backend`, with Atlas opt-ins disabled, the unit tests mock the fixed
Resend HTTPS endpoint. The local integration suite uses only the existing
loopback `opv-local-rs` disposable test replica set at `127.0.0.1:27017`;
it does not connect to the separate communication pilot or Atlas.

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST = 'false'
$env:OPV_RUN_ATLAS_CRUD_TEST = 'false'
$env:OPV_RUN_LOCAL_RS_TEST = 'true'
$env:OPV_LOCAL_RS_URI = 'mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_transactional_email.py tests/unit/test_resend_otp.py
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_local_replica_set.py -k 'invitation or contact_replacement'
```

No live delivery is authorized by these commands. The provider remains mock
unless a worker-only environment explicitly selects Resend.

## Future controlled single-message test

Only after separate written approval, prepare the isolated TLS pilot, API,
worker database identities, exact test recipient allowlist, and support address.
Use a fresh non-customer queue with only the intended test record. Do not use
Atlas, an existing shared worker, or the real OTP key settings. SMS remains
mock/disabled. The one-shot command asks for a hidden outbox ID and a typed
confirmation, then claims only that email record. Resend is never enabled in
the API process.

Set the worker-specific selector, support address and single-recipient JSON
allowlist in the ignored worker environment (or protected process settings).
Keep the API support address identical. Inject the actual key only into the
selected worker process through a secret manager. If interactive PowerShell
entry is the approved secret method, the key can be read without echo and
removed from the process environment afterward:

```powershell
$secret = Read-Host -Prompt 'Resend API key (hidden)' -AsSecureString
$ptr = [IntPtr]::Zero
$plain = $null
try {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    $env:NOTIFICATION_RESEND_API_KEY = $plain
    .\.venv\Scripts\python.exe -m scripts.notification_worker --resend-once
    if ($LASTEXITCODE -ne 0) { throw 'Notification worker failed.' }
}
finally {
    Remove-Item Env:NOTIFICATION_RESEND_API_KEY -ErrorAction SilentlyContinue
    $plain = $null
    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
    $secret.Dispose()
}
```

For an invitation, use the invitation worker's separate key and command:

```powershell
$secret = Read-Host -Prompt 'Resend API key (hidden)' -AsSecureString
$ptr = [IntPtr]::Zero
$plain = $null
try {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    $env:INVITATION_RESEND_API_KEY = $plain
    .\.venv\Scripts\python.exe -m scripts.invitation_worker --resend-once
    if ($LASTEXITCODE -ne 0) { throw 'Invitation worker failed.' }
}
finally {
    Remove-Item Env:INVITATION_RESEND_API_KEY -ErrorAction SilentlyContinue
    $plain = $null
    if ($ptr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
    $secret.Dispose()
}
```

The worker prompts for the opaque delivery ID and requires the exact phrase
`SEND ONE INVITATION EMAIL`. The notification worker requires
`SEND ONE TRANSACTIONAL EMAIL`. Never put the key, recipient, invitation token,
email body or provider response in command history or logs.

After an approved test, verify provider acceptance and inbox receipt separately,
check sender/content and the recipient's link without exposing its token, then
verify that the record has terminal status and empty encrypted payload fields.
Do not manually replay an ambiguous delivery. Stop after the authorized
message; a second message requires separate approval.

## COM-6 secure provider delivery status

The API exposes `POST /api/v1/webhooks/resend`. Configure an independently scoped
`RESEND_WEBHOOK_SECRET` in the API process. The endpoint verifies the original
raw HTTP body against the Svix `svix-id`, `svix-timestamp` and
`svix-signature` headers, rejects stale timestamps and limits the body to
`RESEND_WEBHOOK_MAX_BODY_BYTES`. Supported events are acceptance (`email.sent`),
actual delivery (`email.delivered`), temporary delay
(`email.delivery_delayed`), permanent bounce (`email.bounced`), complaint
(`email.complained`) and provider failure (`email.failed`).

The endpoint stores only provider event metadata and a SHA-256 payload digest.
It never persists the raw webhook body, recipient, subject or provider
diagnostic text. Provider references are correlated to existing encrypted
outbox records without exposing tenant identifiers. Event IDs are deduplicated
and provider event ranks prevent stale delayed events from overwriting actual
delivery or terminal outcomes. Rejected signatures, malformed events and
unknown references are reported only as sanitized metrics.

A Resend acceptance remains distinct from actual delivery. Authentication OTP
verification is unchanged by mail delivery events, and a webhook failure never
creates or resubmits an authentication OTP. 2Factor live status integration
remains disabled: the current implementation verifies only provider submission
acceptance and no sufficiently verified signed status contract or live
delivery-report contract is enabled.
