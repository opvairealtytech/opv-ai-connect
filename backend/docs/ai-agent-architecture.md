# OPV AI Connect · H0 agent architecture

**Proposed for review.** No runtime, credentials, routes, collections or providers are enabled by H0. The reported baseline is 351 passing tests on V8. The [G3 handover](frontend-handover.md) and [G2 OpenAPI](openapi-g2.json) remain authoritative for today's 38 operations. All targets below are hypotheses.

[Decisions and H1–H8 gates](ai-agent-decisions.md) · [Contracts and persistence](ai-agent-contracts.md) · [Threat model](ai-agent-security.md) · [Evaluation and unit economics](ai-agent-evaluation.md)

## First product decision

Prove one inbound receptionist for a single pilot business per configured number. Start with Indian English, Hindi and natural Hinglish. A caller hears an approved AI disclosure, chooses language or a human, asks about opening hours, location or services, and receives a short answer from approved facts. If facts are missing, ask once for clarification, then offer a staffed destination. When closed or transfer fails, give the verified next opening time and end politely. If the business cannot supply a trustworthy schedule or fallback, do not publish.

The first working demo uses simulated telephony and synthetic audio. An eventual opt-in live pilot is a separate decision. No unsolicited outreach, customer lookup, lead capture, recording, payments, appointment writes, medical or financial advice, voice cloning, persistent caller profiles or autonomous workflow execution. Do not promise a callback. The business defines holidays, IANA timezone, escalation policy and approved scripts. A safety stop or explicit human request overrides generation. No caller identification by voice or caller ID.

## Deployment and code ownership

Keep one Python 3.13 repository and release artifact. Launch the existing FastAPI control plane and a separately supervised ASGI voice process. Each owns one async Mongo client and bounded provider pools for its lifespan. Scale the latter by concurrent streams and event-loop lag. Share typed domain code, never an in-memory session directory between processes. A small settlement/outbox worker can run from the same artifact. No service mesh, broker, vector database, orchestration framework or new dependency is required to approve H0.

```mermaid
flowchart LR
  Admin[Authenticated operator] --> API[FastAPI control plane]
  API -->|drafts and atomic publish| DB[(Tenant MongoDB)]
  PSTN[Carrier or emulator] -->|signed call event| Edge[Voice ingress]
  PSTN <-->|bound WSS stream| Edge
  Edge -->|route and budget admission| DB
  Edge <--> Voice[Voice adapter]
  Voice <--> Core[Shared conversation engine]
  Text[Future chat adapter] <--> Core
  Core --> Facts[Scoped fact retrieval]
  Core --> Policy[Policy and tool executor]
  Policy --> Transfer[Approved transfer adapter]
  Core --> Model[Model port]
  Voice --> Speech[STT and TTS ports]
  Core -->|events and usage| DB
  DB --> Worker[Settlement and recovery]
```

Proposed paths follow [repository architecture](architecture.md). Existing calling, webhooks and billing packages are placeholders. Reuse them incrementally.

| Proposed location | Responsibility |
|---|---|
| `app/api/v1/agents.py`, `agent_sessions.py` | Pydantic DTOs, existing bearer, recent auth and tenant dependencies, status mapping |
| `app/modules/agents/` | Models, schemas, tenant repositories, grant policy, compiler and publish service |
| `app/modules/conversations/` | Channel-neutral state machine, context builder, retrieval, tool policy, event types |
| `app/modules/calling/` | Stream admission, session supervisor, codecs, endpointing and playout |
| `app/modules/webhooks/`, `billing/` under modules | Signature adapters and inbox, reservations, metering and settlement |
| `app/integrations/agents/` | Narrow protocols, deterministic fakes, later vendor adapters |
| `app/core/`, `app/db/` | Validated settings, redaction, guarded additive migration plans |
| `app/workers/` and `scripts/` | Recovery loop, process entry points and offline evaluation command |
| `tests/unit/`, `tests/integration/`, proposed `tests/evaluation/` | State machines, disposable replica set, synthetic replay and scorecards |

## One agent, multiple capabilities

An agent is one business identity. Its published version owns instructions, allowed intents, localized facts, tool scopes and policy references. A deployment binds an address and channel to that version. Voice, web chat and later asynchronous messaging translate inputs to the same typed turn and render the same decision. Only the voice adapter deals with frames and barge-in. The effective capability set is the intersection of the version, deployment, tenant policy, channel and current subject assurance. Adding a channel cannot grant a tool. Each channel starts isolated. Cross-channel continuity requires a verified subject, explicit linking and consent.

```mermaid
stateDiagram-v2
  [*] --> Offered
  Offered --> Rejected: invalid route or no budget
  Offered --> Admitted: durable reservation and pinned version
  Admitted --> Listening: approved greeting
  Listening --> Deciding: final turn
  Deciding --> Speaking: grounded response
  Speaking --> Listening: playback acknowledged
  Speaking --> Listening: interrupt and advance epoch
  Deciding --> Handoff: authorized request
  Handoff --> Closing: connected or fallback
  Listening --> Closing: idle or stop
  Deciding --> Closing: deadline
  Speaking --> Closing: hangup
  Closing --> Settling
  Settling --> Closed: reconciled or exception recorded
  Closed --> [*]
  Rejected --> [*]
```

Hangup or revocation from any live state cancels producers, closes the carrier leg and starts settlement exactly once logically. A reconnect cannot resurrect a closed session. The carrier owns media continuity. On process loss, let the carrier use a preconfigured safe fallback if approved, otherwise disconnect. Recovery reconciles financial state, never replays old speech or transfers.

## Streaming contracts

Proposed async Python protocols. All calls receive an internal execution context with tenant, session, pinned version, deadline, trace, owner fence and cancellation signal. Use bounded async iterators with explicit close, cancellation propagation and typed failure classes. Credentials resolve inside an adapter. Keep vendor SDK types out of domain objects.

| Port | Input → output | Invariant |
|---|---|---|
| Channel | open, receive, play, clear, checkpoint, end → media, acknowledgments, disconnect | Validate negotiated format, direction and stream ID. One writer per leg |
| Recognizer | frames with sample clock and locale hints → partial, final, speech boundaries, usage | Revision replaces partial. Deduplicate final segment IDs. Missing confidence means unknown |
| Decision model | approved context, tool schemas and generation cap → text deltas, complete proposed action, finish and usage | Accumulate and validate a complete action. Never execute fragments. Keep reasoning private |
| Synthesizer | approved sentence, locale, voice and target format → sequenced audio and usage | Abortable stream. Reject format changes and stale epochs |
| Knowledge | trusted scope, release and query → bounded facts with IDs, language and validity | Recheck tenant and release on every result |
| Tool | validated intent and durable operation key → confirmed, rejected or unknown | Result is untrusted data. Unknown cannot trigger blind repetition |
| Meter | billable observation → ledger key and accepted units | Deduplicate per source, reconcile independent of caller-facing outcome |

Expose a capability manifest per pinned adapter revision covering region, languages, codecs, streaming, cancellation, usage evidence, tool support and data processing policy. Compile eligible routes at publish time. Recheck availability, residency, consent and price ceiling at admission. Prefer deterministic scripts for greetings, schedules and refusals. A model can propose a fact ID and phrasing intent. For the MVP render approved localized templates for factual answers, numbers and actions. Only validated output can reach TTS. A later free-form renderer needs independent grounding tests.

## Conversation, memory and knowledge

Keep recent turns in RAM, at most six completed exchanges and a 2,000-input-token context budget per request including retrieved facts. Reserve policy and latest caller intent first, trim older turns before facts, and clarify when essential context will not fit. Track language, verified slots, pending confirmation and acknowledged playback separately. Never count an interrupted answer as heard. No hidden reasoning, transcript persistence or cross-call memory. Future opt-in memory requires a separate subject-scoped store with provenance, expiry, correction and deletion. Summaries carry no authority.

Publish reviewed, localized FAQ cards and a structured calendar with the version. Normalize Unicode for matching, retain original script transiently, accept transliteration and language switches, disambiguate local dates, and speak numbers using tested locale rules. Use exact intent/alias lookup then bounded lexical ranking over that release. Return up to three valid cards. Reject conflicting, stale or low-margin matches. Calibrate thresholds per language on held-out data. No arbitrary URL ingestion. Future embeddings require prefiltered tenant namespaces, result checks, deletion support and measured recall gains.

## Audio and interruption budget

Initial test profile is mono G.711 μ-law at 8 kHz, 20 ms frames (160 bytes). Decode to signed PCM16, resample once to 16 kHz when required (640 bytes per 20 ms), and convert once back to the negotiated output. Upsampling cannot restore missing frequencies. Track sequence gaps, timestamps, clipping and drift. Reframe variable packets, bound jitter to 40–100 ms, conceal short gaps with silence and request repetition after sustained loss. Reject unsupported formats. No unbounded buffering or per-frame database calls.

Start with 200 ms speech pre-roll, 60–100 ms sustained voiced onset and 350–650 ms adaptive end silence. Test pauses in names and mixed-language numbers. Combine local VAD, recognition stability and playback echo checks. Feed only inbound audio to recognition. Hold at most 200 ms pending ingress and 300 ms unacknowledged playout. On pressure pause producers, cancel obsolete speech and reprompt or terminate on persistent overload. Do not silently splice missing words.

On confirmed interruption, increment the output epoch before cancellation, stop generation and synthesis, purge local queues, issue carrier clear, and reject old frames and late acknowledgments. Preserve inbound pre-roll. If clear cannot be verified, stop further playout and fall back. Measure at the receiving waveform. Validate [Plivo media and clear semantics](https://docs.plivo.com/docs/voice-agents/audio-streaming/concepts/audio-streaming-reference) in a later approved trial.

## Failure containment and operations

- Initial budgets in seconds: admission 1.5, stream attach 5, recognition final 1 after endpoint, first model output 1.2, first synthesis audio 0.8, overall turn 3, transfer acknowledgment 5. All use monotonic deadlines bounded by the parent. No stacking full timeouts. Prompt once at 10 seconds idle, disconnect at 25 seconds idle or five minutes total for the pilot.
- Retry at most once before visible output for transient transport failures if time and reserved cost permit. After speech begins avoid restarting a sentence. On recognition loss discard the partial and ask for repetition. On model or TTS failure use approved prerecorded prompts. Open a circuit after five consecutive transient failures per adapter and region, probe once after 30 seconds. Never route around residency restrictions.
- Owner heartbeat every 5 seconds, 15-second lease, atomic epoch increment on takeover. Stop output before lease expiry if renewal fails. Fence each write and action. Drain deploys by refusing new calls and allowing existing sessions to finish within the cap. On database outage deny admission and new actions, use a local termination prompt and reconcile from carrier records.
- Emit redacted counters and histograms for admission, queue depth, event-loop delay, speech timing, interrupted frames, grounding failures, handoff, circuit state, lease expiry, late events, spend holds and settlement lag. Use bounded labels for region, locale, adapter revision and outcome. Trace internal request → session → turn → operation without content or phone labels. Alert immediately on authorization leaks, duplicate actions or cap breach. Page operations when p95 exceeds target for two consecutive five-minute windows with sufficient samples or oldest settlement exceeds 15 minutes.
- Kill switches by platform, region, tenant, deployment and tool override pinned releases. Test rollback to an earlier approved version, forced disconnect, credential revocation and ledger recovery before live admission.
