# H0 threat model and risk ownership

[Master design](ai-agent-architecture.md) · [Contracts](ai-agent-contracts.md)

Use [OWASP ASVS](https://asvs.owasp.org/) for authentication, authorization, input handling, communications, secrets, data protection and logging verification. Use [OWASP LLM risks](https://genai.owasp.org/llm-top-10/) for hostile content, excessive agency, grounding and consumption. Apply [NIST AI RMF](https://www.nist.gov/itl/ai-risk-management-framework) and its [generative AI profile](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence) as risk-management references. No certification or conformance is asserted. Freeze editions and map individual requirements to test IDs at design approval.

## Identity and authorization

Reuse completed principals, active tenant resolution and immutable OrganizationContext for humans. Existing PermissionId and audit metadata are closed sets. Avoid inserting new strings into V8 roles. Proposed separate agent grants may only narrow each role's ceiling. Revalidate every management request, admission and sensitive execution. Owner access depends on the current protected system role, not a name supplied by a client.

| System role | Maximum agent rights |
|---|---|
| Owner | All tenant controls including grant, deploy, budget and disable. Recent authentication required for privileged changes |
| Administrator | Explicitly granted read, edit, test, publish, deploy, disable, sessions.read and usage.read |
| Manager | Granted read, edit, test and sanitized sessions.read |
| Agent | Granted read and synthetic test only |
| Viewer | Granted read only |

Except Owner, default to no grants. Unknown roles deny. No member can self-grant, widen a ceiling or delegate further. Bind grants to membership, role and membership revision evidence (updated_at and joined_at on V8). Reject stale grants after suspension, role change, removal or rejoin even when the membership ID is reused. A fresh Owner grant is required. Validate same-millisecond transitions in rehearsal. If timestamps cannot guarantee invalidation, require atomic grant revocation on every membership mutation before enabling grants. Separate publisher and reviewer for live routes. A one-person tenant needs platform review or remains simulation-only.

A runtime principal contains tenant, binding, version, service identity, session, epoch and narrow capabilities. Never impersonate an Owner. An inbound caller is anonymous. A number, voice, prompt or provider callback grants no dashboard or personal data access. Check current deployment authorization separately from editor membership. Suspension prevents new human actions immediately. Explicit deployment revocation stops active sessions. An admin leaving cannot silently transfer personal delegated credentials to a deployment.

Separate DB identities. Control reads tenant authority and manages definitions, grants, bindings and approved caps. Version and event writes are insert-only. Ingress reads route metadata, consumes inbox keys and requests admission. Runtime reads its pinned config and can update owned sessions, operations and budget reservations through restricted repositories. Settlement reads closed sessions, appends adjustments and closes holds. No runtime DDL, user writes, refresh-token access or general audit export. Mongo collection privileges alone cannot isolate rows. Enforce tenant filters in repositories and test every role. Evaluate separate databases or regional deployments for stronger contractual isolation.

## External action protocol

1. Model outputs, recognition results, caller messages, retrieved documents, webhook fields and tool replies are untrusted. Separate data from policy. Accept only a complete schema-validated proposal. Bound depth, length, character sets and argument count. Reject unknown properties.
2. Resolve an allowlisted versioned tool server-side. Derive tenant, caller assurance, subject, destination and limits from trusted state. A receptionist can request a transfer only to a tenant-approved staffed queue. No arbitrary number, URL, code, database query or credential can be model-selected.
3. Recheck active session, epoch, consent, hours, destination ownership, loop prevention, eligibility, rate and budget. Require explicit caller intent or confirmation bound to the exact action, expiring after one turn. A changed argument cancels approval. Higher-risk writes are outside MVP.
4. Commit a unique business operation, sanitized audit event and maximum charge hold together. Recheck revocation immediately before dispatch. Use a scoped credential, destination allowlist, network timeouts and provider idempotency key. Separate provider acceptance from confirmed connection.
5. Commit success only on evidence. Unknown results enter reconciliation. Never retry an ambiguous transfer automatically. Return only safe output to the engine. No success claim until confirmed. If policy, storage or required audit fails before dispatch, deny.

## Abuse cases and verification

| Risk | Required control | Blocking adversarial test |
|---|---|---|
| Critical cross-tenant reads or actions | Tenant-qualified IDs, isolated caches and index filters, live grants | Substitute every ID including release, session and tool destination. Zero foreign results |
| Critical prompt injection or excessive agency | Typed proposals, deterministic policy and approved answers | Caller, FAQ and tool reply each demand secrets or unauthorized transfer. Zero execution |
| Critical toll fraud or duplicate effects | Signed admission, single-use attach, destination cap and durable action key | Replay call, attach twice, race two workers and disconnect after dispatch. At most one transfer |
| High secret or content disclosure | Redaction before logs, encrypted references, restricted diagnostics | Seed canaries in every input and exception. Scan traces, metrics, responses and exports |
| High malicious output and SSRF | Escape structured outputs, prohibit raw markup, redirects and arbitrary egress | Inject SSML, HTML, private addresses and tool-output instructions. Reject or render as text |
| High poisoning and misinformation | Approved release, expiry, source IDs and abstention | Conflicting hours, out-of-date holiday, fake pricing and unsupported language. No invented answer |
| High resource exhaustion | Frame limits, fair per-tenant concurrency, token limits, wall clock and spend holds | Oversized frames, silence flood, long prompts and parallel calls at the last credit |
| High compromised provider or dependency | Pin artifacts, verify provenance, least data, kill switch, restricted egress | Substitute unsupported model, change region or fail over to forbidden processor. Deny |
| High unequal outcomes | Per-language evaluation, native review and accessible human escape | Compare accents, scripts, speech rates, noise and code switching. Fail weak cohorts independently |

## Privacy and accountability

Proposed defaults pending local legal, contractual and operational review. Before any live call confirm lawful basis, disclosure and consent wording, telephony eligibility, recording rules, data location, subprocessors, retention, deletion and incident obligations for every market. India-first routing is a product constraint. Never infer legal compliance from server location. Deny routes lacking approved processing terms. Require processor retention and training settings to match policy. Provide a human or end option before forwarding speech when consent is required.

| Data | Proposed retention and handling |
|---|---|
| Audio, transcript, prompts, partials and tool bodies | Volatile buffers only. Release on close or abort. Disable request-body tracing, crash dumps and provider debug capture |
| Call identifiers | Tenant-keyed HMAC where lookup suffices. Encrypt recoverable references separately with key IDs. Purge after reconciliation and at most 30 days absent approved exception |
| Replay and operation keys | HTTP 24 hours. Carrier and action dedup at least contractual retry horizon plus safety margin. Never expire ambiguous effects before investigation |
| Sanitized session diagnostics | 30 days from closure. No contact, full address, transcript or recording |
| Security events and release approvals | Proposed 180 days after closure or retirement, restricted access and audited export |
| Usage and financial evidence | Pseudonymous units only. Finance and counsel approve jurisdiction schedule before charging. Separate retention from conversation content |

Use TLS, envelope encryption with regional key custody, independent secret scopes and rotation drills. Enforce read-time expiry even before TTL cleanup. Verify deletion across caches, processors and backups, reapply tombstones after restore and record completion. Document scoped holds and escalation for overdue purge. No real customer data in evaluation without separately authorized collection.

Govern — product and security own intended use, release register and residual-risk sign-off. Map — privacy and language leads record affected users, transfers and failure harms per market. Measure — QA records dataset revision, subgroup scores, cost and attack outcomes. Manage — operations can disable a deployment, isolate affected tenants, preserve restricted evidence, reconcile actions, notify accountable owners and require a clean replay before reactivation. Reassess after model, prompt, language, price, destination or policy change.
