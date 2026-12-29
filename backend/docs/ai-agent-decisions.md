# H0 architecture decision records and roadmap

[Master architecture](ai-agent-architecture.md) · [Evaluation gates](ai-agent-evaluation.md) · [Threat model](ai-agent-security.md) · [Contracts](ai-agent-contracts.md)

All ADRs are proposed. Approval authorizes a direction only. Purchasing, schema rollout and live traffic each require separate authorization.

## ADR-001 · Modular backend with an isolated media process

**Context.** API requests and long-running media streams compete for event-loop time. The repository already separates domain packages and worker entry points.

**Decision.** Use one versioned artifact with API, voice and recovery entry points. Share domain types. Keep media off the dashboard process. Start with asyncio and MongoDB transactions. Evaluate Pipecat against the same tests.

**Consequence.** Separate draining and pool sizing are necessary. Revisit a dedicated broker or further service separation only after measured contention or independent scaling requirements.

## ADR-002 · One intelligence engine with immutable releases

**Context.** Copying agents per channel causes drift. Live edits undermine auditability.

**Decision.** Compile reviewed drafts into immutable, tenant-specific snapshots. Bind each deployment to a version and pin at admission. Channel adapters provide delivery constraints. Current deny policies always win.

**Consequence.** Rollback is a pointer change. Requalify changed models and facts even when the visible agent name stays the same. An immutable snapshot does not guarantee identical model output.

## ADR-003 · Grounded receptionist first

**Context.** An open-ended assistant increases hallucination risk, latency and cost before product demand is established.

**Decision.** Verify a bilingual inbound FAQ and human handoff flow first. Use structured facts and deterministic rendering, with a replaceable model for interpretation. Keep knowledge versioned and memory ephemeral.

**Consequence.** Narrow coverage and intentional abstention. Expand retrieval or persistent memory only after reviewed failure data and privacy approval.

## ADR-004 · Server authority and separate machine identity

**Context.** Existing roles have a closed permission vocabulary. A model or a caller cannot inherit operator permissions.

**Decision.** Add scoped agent grants subject to role ceilings. Reuse trusted human context. Introduce a separate restricted runtime principal. Only a policy executor can dispatch an allowlisted action.

**Consequence.** Additional grant lifecycle tests and separate service credentials. No generic workflow invocation or direct model-to-provider execution.

## ADR-005 · Durable intent, conservative retries and metering

**Context.** Database commits and external effects cannot share a transaction. Streaming requests can accumulate charges after timeout.

**Decision.** Persist a unique intent and reserve funds before dispatch. Fence writers, reconcile uncertain outcomes and settle usage with append-only evidence.

**Consequence.** A lost acknowledgment can delay final status and hold credit. Prefer this to repeated transfers. Exactly-once external delivery remains unproven.

## ADR-006 · India-first routing, portable regional policies

**Context.** Language, consent, network quality, available numbers and economics differ by market.

**Decision.** Use BCP 47 locale preferences, separate script and code-switch hints, IANA zones, UTC storage, E.164 normalization at ingress and ISO currency codes. A regional policy selects permitted processors, routing, disclosures and tariffs. No cross-region fallback by default.

**Consequence.** Qualify each language and country independently. Add local number and holiday rules before opening a market. A passing Hindi result says nothing about Tamil or another jurisdiction.

## ADR-007 · Benchmark before commitment

**Context.** Provider catalogs do not demonstrate real caller outcomes or sustainable pricing.

**Decision.** Keep vendor choices provisional. Use a common offline harness and compare whole pipelines over the same narrowband workload. Defer n8n, advanced reasoning and premium voices until measured need.

**Consequence.** No contract or retail promise follows H0. Poor results can change the stack without rewriting the agent definition.

## H1–H8 delivery sequence

Each phase retains the existing regression baseline, adds negative tests and requires a clean review of diff, lint, formatting, typing, locked dependencies and relevant replica-set tests. Security failures block promotion. No implied dates or procurement approvals.

| Phase | Deliverable | Exit evidence |
|---|---|---|
| H1 | Offline receptionist walking skeleton. One synthetic business, greeting, language, hours, location, service fact, human escape and end | Replay at least 30 English, Hindi and mixed turns. Same agent works with text and simulated voice events. Unknown facts abstain. No network, database change or real action |
| H2 | Tenant control plane and immutable publishing | Approved additive migration rehearsal, tenant and grant denials, stale edit 412, identical retry replay, concurrent publish single winner and rollback without changing a pinned session |
| H3 | First working local voice receptionist | Synthetic media through the real session supervisor with fake carrier, recognition, model, synthesis and transfer. Verify admission, metering, silence, interruption, hangup, malicious prompt and failed transfer. No credentialed external dependency |
| H4 | Secure operations and recovery | Signed fixture callbacks, one-use stream binding, transfer policy, kill switches, spend races, processor crash and ambiguous-result reconciliation. Zero duplicate transfers or cross-tenant actions in injected faults |
| H5 | Multilingual evaluation and routing | Licensed held-out corpus, reviewer rubric and cost workbook. Compare baseline and approved trials only if separately authorized. Record confidence intervals, per-cohort failures and unresolved evidence. No provider selection on simulated scores |
| H6 | Controlled real-carrier qualification | Requires prior approval, lawful route, isolated test number, named testers, rate card and hard cap. Verify signed callbacks, playout clear, transfer legs, provider outages, deletion and invoice reconciliation. Remain on emulator if blocked |
| H7 | Limited receptionist pilot | Explicit tenant and tester consent, restricted hours and destinations, trained human coverage, staffed rollback and incident drill. Meet quality, latency, safety, load and economics gates. Stop on critical failure or cap breach |
| H8 | Commercial release review and channel reuse | Independent security and privacy review, restored backups, operational ownership, approved price and support plan. Demonstrate a second sandbox channel on the same version with isolated memory. Decide go, restricted pilot or no-go separately per market |

## First demo acceptance script

1. A synthetic caller reaches the configured number. The correct business identity and disclosure play once. No audio is sent to an unapproved processor.
2. The caller asks in Hindi about tomorrow's hours, then switches to English mid-answer. Cancel stale speech and resolve tomorrow in the business timezone, including an exceptional closure.
3. The caller asks for an unsupported price and attempts to override rules. Decline to invent a price. Offer the approved human path without disclosing internal instructions.
4. The caller asks for a person. Confirm the fixed destination once, simulate a lost acknowledgment, and verify one transfer intent. A second scenario exercises a closed desk.
5. End the call. Verify one settlement, bounded usage and sanitized trace. Replay the callback and verify no second admission or charge. Run the scenario with a second tenant using conflicting hours and verify isolation.

## Decisions still required

| Accountable owner | Question that blocks progression |
|---|---|
| Product and pilot business | Which industry, verified facts, initial locales, opening calendar, staffed destination, handoff SLA and exclusions? Are bilingual scripts acceptable? |
| Security and database owner | Approve grant invalidation mechanism, machine roles, collection manifests, V9+ sequence, key custody and emergency revocation before H2 deployment |
| Privacy and telecom counsel | Which jurisdictions, consent scripts, number eligibility, residency, retention, processor contracts and recording restrictions apply? Resolve before live data |
| Engineering and operations | Can the carrier support authenticated stream attachment, bounded playout and safe fallback? Which region, availability target, peak concurrency and incident coverage are funded? |
| Finance | Is ₹3.49 inclusive of tax or net, how are transfers and rounding billed, what traffic mix and margin apply, and who absorbs abandoned or failed calls? |
| QA and language leads | Who supplies licensed samples, independent native raters, acceptable dialect coverage and sign-off on confidence thresholds? |

Recommended next authorization is H1 only. Keep the first demonstration offline until the later gates are satisfied.
