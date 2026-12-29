# G1 backend integration and security audit

26 December 2026 | feature/authentication | working tree, including pre-existing changes

**Decision** — Begin controlled client integration with synthetic accounts. Hold release sign-off and the affected end-to-end workflows below. No critical issue was confirmed in the exercised cases. Severity reflects impact on security, reliability and completion of required flows. High includes integration blockers without an established security exploit.

[Frontend contract](g1-frontend-integration.md) · [OpenAPI snapshot](openapi-g1.json) · [Python source inventory](g1-source-inventory.md)

## Findings and acceptance criteria

| Severity | Evidence and impact | Recommended correction and retest |
|---|---|---|
| High | Chrome rejected approved-origin organization creation with Idempotency-Key. OPTIONS returned 400. `app/main.py` omits this header. Direct HTTP returned 201 twice with the same ID and 409 for changed input. Clients cannot safely retry ambiguous creates across origins. | Allow the header on approved origins. Assert credentialed preflight, same-key replay and payload conflict in a browser. Keep disallowed origins blocked. |
| High | Email contact change verified the current address and sent a new challenge but returned only the operation and stage. The first new code had no client-visible challenge ID. Explicit new-stage resend supplied a usable replacement. See `verify_contact_change` and `_issue_contact_change_new_stage`. | Return an opaque continuation usable for the first verification. Preserve indistinguishable responses for occupied targets. Exercise both contact channels without resend. |
| High | Invitation delivery in `app/api/v1/organization_members.py` supplies a token but acceptance requires organization and invitation IDs too. There is no recipient discovery endpoint. `scripts/invitation_worker.py` is testing-only and `scripts/notification_worker.py` uses mocks in development/testing. Real invitation and security alert delivery is unproven. | Define a recipient handoff carrying all required context with secrets excluded from logs and referrers. Implement approved production delivery with provider deduplication and test using a sandbox before enabling. Never point testing delivery at Atlas. |
| High | Session recovery depends on frontend placement and retained CSRF state. The browser could refresh with the JSON value but could not read the path-scoped cookie from its page. A client losing that value on reload has no bootstrap operation. Missing CSRF yielded 403. | Agree on deployment topology and safe CSRF recovery or require reauthentication. Verify cold reload, multiple tabs and expiry over deployed HTTPS without relaxing Origin checks or exposing refresh tokens. |
| Medium | PATCH of an organization to another existing slug yielded 500 with no Access-Control-Allow-Origin. Chrome reported a fetch failure. `update_document` translates duplicate keys but `update_organization` leaves this conflict unmapped. Source also shows separate update and audit writes, allowing partial success if audit insertion fails. | Map duplicate slug to 409, preserve CORS on errors, transact the update and audit. Test simultaneous collisions and inject audit failure. |
| Medium | A forced notification failure produced six provider calls with five recorded retries. Operators relying on this field for total sends will undercount. A crash after provider acceptance can also repeat delivery. | Specify attempts versus retries, expose separate metrics, bound total calls and test provider acceptance followed by process termination. |
| Medium | Member lists provide IDs without profile expansion or a dedicated effective-permission response. No public unsuspend flow. Existing membership can prevent rejoining after removal. Organization, member and invitation lists lack pagination. | Decide lifecycle and scale requirements before building management screens. Test rejoin policy and large tenants. Keep authorization server-side. |
| Medium | OpenAPI advertises FastAPI validation bodies instead of observed generic errors and omits conditional authentication, CSRF, some failure statuses and detailed object fields. Earlier API conventions describe narrower CORS behavior. | Reconcile schema and documentation with HTTP responses and add contract checks before relying on generated clients. |
| Low | Team audit events in `invitation_service.py` generate request IDs independently of the incoming request. | Propagate the trusted correlation ID and verify a trace from response to event without logging secrets. |

Browser context follows [MDN preflight behavior](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CORS) and [cookie Path and SameSite rules](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie). Different ports on loopback exercise cross-origin requests within one site. Separate sites, reverse proxies, real TLS, Safari and Firefox remain untested.

## HTTP and security evidence

The temporary client used headless Chrome with a clean profile, two loopback origins, Uvicorn, testing settings, a disposable replica-set fixture and mocked delivery. The database dependency pointed to the fixture. The harness consumed synthetic challenges in memory. Direct HTTP controls isolated browser enforcement. The temporary client was not shipped. No actual frontend or live provider was used.

| Probe | Observed result |
|---|---|
| OPTIONS and headers | Approved Authorization, Content-Type and X-CSRF-Token preflight 200. Rejected origin 400 without allow-origin. See key exception above. Health 200. |
| Registration | Extra roles field 422 with generic error and request ID, no reflected contact. Email request/verify 202/200, limited bearer denied by me (401). Phone continuation 202/200, full bearer accepted (200). Anonymous me 401. |
| Login and sessions | Email and phone login each 202/200. Sessions 200. History limit 1 offset 0 succeeded, limit 101 gave 422. Step-up 202/200. Refresh 200 rotated CSRF. Logout 204, old bearer 401, subsequent refresh 403. Logout-all 204 on active session. |
| Contact replacement | Request and existing verification 200. New-stage resend and verification 200. Previous session rejected with 401. Two mock alerts delivered. Mobile replacement did not receive the same browser walkthrough. |
| Organization context | Two creates 201, list, switch, valid PATCH, roles and members 200. Invitation creation and cancellation 200. Acceptance and races covered by replica-set tests. |

The local suite exercised concurrent OTP verification and refresh reuse, rate limits, step-up, session revocation, contact replacement atomicity, malformed users, wrong and unverified invitation recipients, expiry, cancellation, duplicate invitations, replay, concurrent acceptance, cooldown, inviter revocation, role escalation, Owner protection, suspension, removal and tenant isolation. Repeated login requests also reached 429 in the harness. Membership checks use current tenant context. UI selection alone grants no access.

Evidence includes `tests/integration/test_local_replica_set.py`, particularly `test_invite_races_and_team_access`, `test_resend_rollback_and_generation`, `test_administrator_cannot_change_owner_or_cross_tenants`, `test_rs_cross_tenant_authorization` and `test_rs_session_refresh_concurrency_revokes_on_reuse`. Unit coverage includes legacy user validation, contact-change abuse protection, step-up and tenant RBAC. Generic responses and sampled errors reduced disclosure in tested cases. Timing-based enumeration, exhaustive object/role combinations, sustained load and independent penetration testing remain unverified.

Permission names alone do not imply a public operation. Role editing, organization deletion and audit browsing lack matching routes. Calling, messaging channels beyond the implemented auth flows, contacts, campaigns, analytics, billing, API keys and webhooks have no corresponding application workflows in this snapshot.

## Delivery evidence

- OTP uses encrypted payloads bound to challenge context, current-generation eligibility, 60-second leases and bounded backoff. Advancing due times under mock email failure yielded five provider attempts, terminal failure and cleared ciphertext. A reclaimed lease rejected stale completion. Forced SMS failure ended in suppression before the cap. The precise suppression trigger was not isolated.
- Security notifications check completed contact changes and use encrypted payloads and unique IDs. A second active claim failed. Expired lease recovery succeeded, stale completion failed and terminal failure cleared the payload. These events use completion checks instead of invitation generations.
- Invitation tests exercised encrypted outbox delivery, generation and recipient checks, cancellation after claim, retry, stale leases, duplicate suppression, audit rollback and worker startup. Source sets five-minute leases, 30-second provider timeout, five attempts and delays of 30, 60, 120 and 240 seconds. See `test_invitation_worker_leases_and_retry`, `test_cancellation_after_claim` and `test_worker_audit_failure_and_recovery`.
- Lease expiry simulated recovery. No live process was killed between external acceptance and local acknowledgment. Provider idempotency and exactly-once receipt remain unverified. SMTP Message-ID alone provides no such guarantee.

## V8 and database access

Local synthetic fixtures verified schema 8, 18 collections, 66 indexes including seven explicit invitation indexes, strict validators, transactions, rollback, idempotency and interrupted setup handling. The suite initializes and removes its own disposable databases, including historical schema tests. No deployment migration command ran.

Read-only development Atlas metadata checks with the existing API identity confirmed version 8, 18 collections, the V7 creation-request validator and unique index, and both exact V8 strict/error validators. **Both V8 listIndexes calls returned Atlas error 8000.** The cause was not established. Verify all seven definitions independently using an already approved inspection identity before sign-off. No application record contents were sampled or permissions changed. Do not widen runtime grants for this inspection.

Use [V8 permission tables](organization-invitations-v8.md) for organization grants and [authentication tables](authentication.md) for auth collections. The earlier read-only organization row in auth documentation predates management writes. Separate identities by job. The following is a source-based access review, not a verified export of assigned roles. See [MongoDB privilege actions](https://www.mongodb.com/docs/manual/reference/privilege-actions/).

- API needs database listCollections, schema marker find and creation-request find/insert/listIndexes. Organizations, memberships and invitations need find/insert/update, roles find/insert, invitation outbox insert and audit_logs insert. The documented audit repository also lists find. Verify need before granting audit reads.
- Auth API needs find/insert/update on users, sessions, active challenges, OTP outbox, contact challenges and rate limits, plus find/insert on auth audit events and notification outbox.
- OTP worker needs user find/insert, active challenge and OTP outbox find/update and contact challenge find. Notification worker needs notification outbox find/update and contact challenge find. Scope rate-limit find/insert/update and auth audit insert to the jobs using them.
- Invitation worker needs find on organizations, users, roles, memberships and invitations, find/update on invitation outbox and insert on audit_logs. No runtime identity requires migration DDL. Worker grants were not exercised on Atlas.

## Reproduction and checks

Python 3.13.17, local Docker rs0, synthetic data only. Run from the repository root in PowerShell with the pinned environment.

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST='false'
$env:OPV_RUN_ATLAS_CRUD_TEST='false'
$env:OPV_RUN_LOCAL_RS_TEST='true'
$env:OPV_LOCAL_RS_URI='mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
.venv/Scripts/python -m pytest -q --tb=short -rs -p no:cacheprovider
.venv/Scripts/python -m ruff check . --output-format concise
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
.venv/Scripts/python -m pip check
.venv/Scripts/python -c "from importlib.metadata import version; from pathlib import Path; pins=[x.split('==') for x in Path('requirements.lock').read_text().splitlines() if x.strip() and not x.startswith('#')]; assert all(version(n)==v for n,v in pins); print(len(pins),'lockfile pins matched')"
git diff --check
git diff --cached --check
```

342 passed, 2 skipped (Atlas smoke and CRUD), 0 failed in 85.39 seconds. One Starlette TestClient/httpx deprecation warning. Ruff clean, 151 formatted files, mypy clean across 134 files, pip check clean and 43 installed versions matched the lock. No package artifact hash verification was performed. Both diff checks passed with a line-ending advisory for requirements.lock. The new documentation was checked separately. A fresh testing-mode application with database disabled reproduced the OpenAPI export, 35 operations and 29 component schemas. All operation paths matched the guide and local schema references resolved. Example parsing checks JSON syntax only.
