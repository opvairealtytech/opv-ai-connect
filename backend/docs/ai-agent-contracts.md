# H0 proposed contracts and data lifecycle

[Master design](ai-agent-architecture.md) · [Security](ai-agent-security.md). Design examples only. No G2 endpoint changes.

## Control plane

All paths below are relative to `/api/v1/organizations/{organization_id}`. Reuse the existing completed bearer principal, active organization resolution and server-generated request ID. Reject extra fields. Tenant, actor, environment, status, price, grant and version number are server-derived. Require recent authentication for publish, bind, grant, disable and budget changes. Keep the G2 cookie refresh and CSRF rules unchanged.

| Method and suffix | Proposed grant | Body or query → success |
|---|---|---|
| POST `/agents` | agents.edit | name, default_locale → 201 ID and draft revision |
| GET `/agents` or `/agents/{id}` | agents.read | limit 1–100 default 25, offset ≥0 on lists → 200 array or safe detail with ETag |
| PUT `/agents/{id}/draft` | agents.edit | complete draft and If-Match → 200 new revision |
| POST `/agents/{id}/versions` | agents.publish | draft_revision, review_id → 201 immutable version ID, ordinal and hash |
| GET `/agents/{id}/versions` | agents.read | same paging, newest ordinal first → 200 release summaries |
| PUT `/agents/{id}/deployments/{binding_id}` | agents.deploy | version_id, enabled and If-Match → 200 route revision |
| POST `/agents/{id}/simulations` | agents.test | version_id, synthetic scenario_id → 202 run ID, mock-only |
| GET `/agent-sessions/{id}` | sessions.read | 200 state, version, duration and sanitized reason |
| GET `/agent-usage` | usage.read | from, to in UTC, max 31 days → 200 settled and reserved units by currency |
| PUT `/agent-budgets/{period}` | budgets.manage | integer cap, currency, concurrency and If-Match → 200 revision |
| PUT `/agent-grants/{membership_id}` | Owner only | explicit scopes, expiry and If-Match → 200 grant revision |

Use `Idempotency-Key` on every mutation, ≤128 characters. Persist a keyed digest scoped to tenant, actor and operation with canonical body, path and precondition digest. Authenticate and authorize before replay. A matching retry returns the recorded safe result, including after a lost commit response. Different input returns 409. Look up replay before rejecting a changed revision. Require unique operation keys for business effects beyond the HTTP replay window.

Use the G2 generic error envelope and X-Request-ID. 400 malformed key, 401 invalid session or recent auth required, 403 denied, 404 absent tenant-scoped object, 409 conflict, 412 stale revision, 422 invalid schema, 428 missing precondition, 429 capacity or spend limit, 503 fail-closed dependency. If-Match and ETag require explicit future CORS allow/expose changes and credentialed browser tests. Never accept a browser-selected provider key or transfer URI.

Example draft and release result, with symbolic IDs standing for BSON ObjectIds.

~~~json
{"name":"Reception","default_locale":"hi-IN","locales":["hi-IN","en-IN"],"channels":["voice"],"knowledge_release":"<reviewed-release>","schedule_ref":"<schedule>","tools":["handoff"],"route_policy":"india-standard","voice_profile":"approved-1","max_seconds":300}
~~~

~~~json
{"version_id":"<version>","ordinal":3,"config_sha256":"<digest>","draft_revision":8}
~~~

Use strict length, enum and cross-field checks, including supported locale intersections, deadlines within plan limits and approved destination ownership. Hash canonical serialized snapshots including scripts, reviewed facts, calendar, tool schema revisions, policy revisions and adapter revision references. Keep credentials out. A mutable alias alone cannot define a release. Record the resolved provider build when available and flag unpinnable aliases for requalification.

```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Draft: compare and swap revision
  Draft --> Reviewed: approval bound to digest
  Reviewed --> Draft: any change invalidates review
  Reviewed --> Published: insert immutable snapshot and audit
  Published --> Bound: activate pointer
  Bound --> Bound: switch pointer to approved version
  Bound --> Disabled: stop new calls
  Disabled --> Bound: reauthorize
  Disabled --> Archived: retention checks
```

Bound and disabled describe the deployment pointer. Never edit the published document. Editing begins another draft. Within a transaction check current grants, digest and revision, reserve the next ordinal, insert snapshot, audit and replay result. Compare-and-swap route pointers separately. Existing calls stay pinned unless a safety revocation terminates them.

## Proposed additive storage

Use existing MongoDocument, MongoObjectId, UTCDateTime and strict InputModel conventions. Every row has _id, organization_id and created_at. Mutable rows also have updated_at and a revision or owner fence. In the table **O** means organization_id, **U** unique and **T** single-field expireAfterSeconds=0. Include tenant in every business query, join and write. No unscoped lookup by public object ID.

| Proposed collection | Required data and lifecycle | Principal indexes in key order |
|---|---|---|
| agent_definitions | name, draft, revision, next_ordinal, archived_at | U(O, normalized_name), (O, _id) |
| agent_versions | agent_id, ordinal, config, hash, reviewer, release time, embedded bounded facts | U(O, agent_id, ordinal), (O, agent_id, hash) |
| agent_deployments | binding_id, channel, account_ref, address_digest, agent_id, version_id, enabled, revision | U(O, binding_id), U(account_ref, channel, address_digest) |
| agent_grants | membership_id, role_id, scopes, expires_at, revision | U(O, membership_id), T(expires_at) |
| agent_sessions | provider_account, external_call_digest, deployment, version, consent, state, owner_epoch, lease_until, next_seq, deadline, hold, expiry | U(O, provider_account, external_call_digest), (state, lease_until), (O, created_at, _id), T(purge_at) |
| agent_operations | kind, scope_digest, request_digest, state, lease, safe_result, expiry. Includes command replay, webhook inbox and tool intents | U(O, kind, scope_digest), (state, available_at), T(purge_at) |
| agent_events | session_id or control resource, sequence, type, request_id, actor kind, safe metadata, delivery state | U(O, stream_id, sequence), (O, created_at), T(purge_at) |
| agent_budgets | period, currency, cap, reserved, spent, active_count, concurrency_limit, revision | U(O, period, currency) |
| agent_usage | session_id, source, source_key, units, rate revision, integer amount, currency, observation time, correction reference | U(O, source, source_key), (O, session_id, created_at) |

```mermaid
erDiagram
    ORGANIZATION ||--o{ AGENT_DEFINITION : owns
    MEMBERSHIP ||--o| AGENT_GRANT : limits
    AGENT_DEFINITION ||--o{ AGENT_VERSION : publishes
    AGENT_VERSION ||--o{ AGENT_DEPLOYMENT : serves
    AGENT_DEPLOYMENT ||--o{ AGENT_SESSION : admits
    AGENT_VERSION ||--o{ AGENT_SESSION : pins
    AGENT_SESSION ||--o{ AGENT_USAGE : incurs
    ORGANIZATION ||--o{ AGENT_BUDGET : funds
    ORGANIZATION ||--o{ AGENT_OPERATION : scopes
    ORGANIZATION ||--o{ AGENT_EVENT : records
```

Global route uniqueness prevents duplicate number claims within a provider account. Only the verified ingress resolver can perform the initial account and address lookup. Use a restricted projection. Global lease scans return claim IDs only, then bind tenant context. Use append-only events and separate operation rows for delivery progress. Event delivery state records the initial disposition only. Cap embedded knowledge at 100 cards and total snapshot at 256 KiB for the MVP. Add a separate knowledge store only after measured need.

Define future JSON Schema validators with required BSON types, no unknown properties, bounded arrays and strings, nonnegative counters, allowed states, typed dates and required tenant references. Verify referenced objects and legal transitions in domain transactions. Store money as signed 64-bit micro-units with checked arithmetic, reject negative reservations, and allow negative corrections only through settlement. No TTL on unsettled work. Enforce expiry at read time.

## Webhooks, stream binding and events

Proposed machine ingress `POST /hooks/v1/voice/{integration_id}/{answer|status}` and `WSS /media/v1/voice` are separate from browser auth. The integration ID resolves a platform account and key ring only. Accept bounded signed requests over TLS. Reject unsigned traffic before business parsing. Reconstruct the exact public URL from pinned configuration and trusted proxy policy. Follow the [carrier signature specification](https://docs.plivo.com/docs/voice/concepts/signature-validation) for canonicalization, method, parameters, signature variant and nonce. Preserve raw bytes for verification without logging them. Reject ambiguous duplicate parameters. Validate signed timestamps when provided. A nonce alone is not a clock. Retain replay digests and business event identity independently.

Map verified account and called address to an enabled binding. Enforce event schema and state transition. Atomically persist inbox identity and admission decision before acknowledging. Key by provider account and event ID, or verified call ID plus event kind and stable sequence. Deduplicate retransmission even with a new signature. Return the same safe carrier response for a valid retry. Reject inconsistent payloads, never regress terminal state. If a carrier cannot supply a stable discriminator, prohibit sensitive effects for that event. Return provider-specific answer markup or a safe rejection, 2xx for durable status receipt, 4xx invalid input and 503 on transient storage failure. No model work in callbacks.

Issue a single-use opaque stream grant, digest stored with tenant, call, account, expiry ≤30 seconds and session epoch. Require authenticated handshake or supported private start metadata, consume atomically before processing frames, and match start identifiers. Never place secrets in query strings. Reject second connections, oversized frames, unknown streams and media before start. Prove carrier support before selection. A failed attachment requires a fresh authenticated decision.

~~~json
{"schema":1,"event_id":"<opaque>","type":"turn.completed","organization_id":"<tenant>","stream_id":"<session>","sequence":17,"epoch":2,"turn":4,"occurred_at":"2026-12-26T10:00:00Z","request_id":"<server-id>","payload":{"result":"grounded","locale":"hi-IN","duration_ms":1260}}
~~~

Internal events include session.admitted, consent.recorded, turn.completed, speech.interrupted, tool.requested, tool.resolved, usage.observed, session.closed and settlement.completed. No audio, model text or credentials. Allocate sequence transactionally per stream. Consumers deduplicate event IDs, detect gaps and replay durable events. Unsupported major schemas quarantine. Outbound customer webhooks are deferred. Require verified HTTPS destinations, egress filtering, timestamped signatures over exact bytes, secret rotation, stable IDs, bounded retries and a dead-letter review queue before enabling.

## Migration approval boundary

Candidate V9 for control collections and subsequent additive versions for runtime and accounting, subject to approval. Never advertise live readiness before all required groups exist. Preserve V6–V8 history. Reuse guarded dry-run, exact version allowlist, unfiltered metadata enumeration with local matching, fresh backup and isolated restore rehearsal. Verify all legacy and proposed validators, index options, role parsing and compatibility of older startup checks. Reject unexpected nonempty partial state. Resume only exact matches with known provenance. Compare-and-set the marker last. Test rerun, concurrent operator rejection and downgrade prevention. Roll back by disabling admission and reverting compatible application or route pointers. Never force a marker or drop data. No changes are authorized here.
