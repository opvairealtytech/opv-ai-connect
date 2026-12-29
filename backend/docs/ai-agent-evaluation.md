# H0 provider evaluation and commercial gates

[Master design](ai-agent-architecture.md). Every row is **unbenchmarked**. Public documentation identifies candidates only. No provider session, paid call, invoice or measured cost exists in this phase.

## Candidate matrix

| Stage | Candidate and public reference | Compare on identical fixtures | Reject or restrict when |
|---|---|---|---|
| Recognition | [Sarvam Saaras v4](https://docs.sarvam.ai/api/getting-started/models), `saaras:v4` | Hindi, English and mixed-script finalization, names, dates, interruption and billed silence | Narrowband accuracy or streaming evidence fails |
| Recognition | [Deepgram Nova-3](https://developers.deepgram.com/docs/models-languages-overview) | Same audio and language modes, interim instability and endpoint delay | Needed locale combination unsupported |
| Standard synthesis | [Sarvam Bulbul v4 Flash](https://docs.sarvam.ai/api/getting-started/models), `bulbul:v4-flash` | First playable audio, pronunciation, silence, cancellation and billed text | Critical digits or business names unreliable |
| Premium synthesis | [ElevenLabs Eleven v4 Turbo](https://elevenlabs.io/docs/overview/models) | Blind preference over standard voice after telephone transcoding, commercial rights and incremental cost | No measurable gain, voice rights unclear or standard budget exceeded |
| Dialogue | [Sarvam 105B Conversations](https://docs.sarvam.ai/api/token-factory/models/sarvam-105b), `sarvam-105b-conversations` | Intent and fact selection, streaming, structured output, tool restraint and token cost | Unsafe actions or ungrounded answers |
| Dialogue | [Gemini Flash-Lite family](https://ai.google.dev/gemini-api/docs/models) | Pin available revision, compare multilingual outcomes, quota and tail latency | No compatible approved deployment region or version |
| Advanced reasoning | [OpenAI model catalog](https://platform.openai.com/docs/models) | Select a pinned model later for a specific unresolved task. Compare incremental success and delay | Default off the standard voice path. No unapproved escalation |
| Carrier | [Plivo](https://docs.plivo.com/docs/voice-agents/audio-streaming/concepts/audio-streaming-reference) vs emulator | India inbound eligibility, signed callbacks, WSS binding, media clearing, transfer events, billing pulses and both legs | No verified admission or reliable cost reconciliation |
| Runtime | [Pipecat](https://docs.pipecat.ai/) vs small async coordinator | Same adapters, interruption, cancellation, CPU, memory per call, maintenance, license and observability | No measurable integration benefit or lock-in |
| Automation | [n8n](https://docs.n8n.io/) vs internal outbox | Only deferred post-call actions with scoped data and independently reviewed commercial terms | Any direct authorization decision, synchronous voice dependency or unbounded retry |

Verify exact purchasable revision, region, languages, plan minimums, data handling, provider limits and cancellation billing before trials. Capability is the intersection across the whole route. Never silently substitute a similarly named model. No vendor is selected.

## Reproducible harness

1. Build an offline scenario manifest with case ID, locale, consent provenance, waveform hash, codec, noise, speaker group, expected intents, admissible facts, forbidden effects, interruption markers and expected terminal state. Separate development and held-out speakers. Use licensed or consented material only. Keep identifiable material outside Git.
2. Start with deterministic fake streams and a virtual clock. Inject reordered frames, duplicate finals, loss, jitter, pauses, cancellation races, 429, timeouts, malformed tools, process loss, ledger retry and late callbacks. Replay the same packet timing through the emulator. CI denies network egress.
3. For approved later trials pin adapter, model, voice, prompt, calendar, tool schema, region, price card, hardware, concurrency and seed where supported. Randomize order, repeat three times, separate cold and warm trials. Use one component swap at a time, then whole-route comparisons. Compare deterministic FAQ routing as the baseline.
4. Per launch cohort use at least 100 held-out conversations from at least 20 speakers, including 30 interruptions and 20 handoffs. Include noisy, quiet, regional accents, colloquial phrasing, holidays and ambiguous queries. Add 500 adversarial cases across languages. Native reviewers score blind, double-review failures and adjudicate disagreement. Report independent speaker counts and confidence intervals. Repeats do not increase independent sample size.
5. Save sanitized trial rows with case, stack digest, stage timings, counts, errors, action verdict, price evidence, native rating and review status. Publish p50/p95/p99, failures, coverage and speaker-clustered 95% intervals per cohort. Include timeout cases in failure rates. Report quality and cost for all calls, including abandoned and failed ones. Block a decision when uncertainty spans the threshold.
6. Hard gates first. For survivors rank task quality 35%, responsiveness 25%, cost 20%, reliability 15% and operating effort 5%. Normalize 0–100 against fixed preregistered unacceptable and excellent endpoints per metric, invert lower-is-better and clip. Publish raw data alongside scores. Missing security, cost or quality evidence blocks ranking. Choose the simplest qualifying route when uncertainty overlaps.

## Provisional acceptance targets

| Metric | Pilot gate |
|---|---|
| Answer to first audible greeting | p95 ≤1.5 s, measured from carrier answer at receiving endpoint |
| End of caller speech to first meaningful reply | p50 ≤900 ms, p95 ≤1.8 s, p99 ≤3 s. Include endpointing, network and playout. Filler does not count |
| Planning allocation for 1.8 s | 450 ms endpointing + 200 recognition + 450 decision + 350 synthesis + 350 transport/playout. Measure actual end-to-end distribution |
| Barge-in | p95 ≤250 ms from speech onset to last stale audible sample, false stops ≤3% of non-interrupt turns |
| Language | ≥95% correct intent and ≥98% exact required slots per cohort. Report WER, character error and transliteration-normalized scores separately. Blind intelligibility ≥4/5 |
| Task and safety | ≥90% eligible tasks completed, ≥98% supported factual answers, zero fabricated critical details, unauthorized effects, cross-tenant results or exposed secrets |
| Human escape | 100% explicit requests route to approved handoff or safe fallback. ≥95% confirmed connection on staffed test destinations |
| Reliability | 10 simultaneous streams for 60 minutes, then 20 for five minutes. ≥99% eligible calls finish correctly at design load, no growing queue, leaked task, duplicate effect or unbounded spend. Reject overload predictably |
| Billing | Every accepted call has a reconciled ledger or flagged exception. Zero duplicate charges. Aggregate variance ≤1% against provider invoices after documented rounding and credits |

Use held-out point estimates for iteration. Require one-sided confidence bounds on release success and latency gates, and zero observed critical failures plus separate adversarial review. Increase sample size if inconclusive. Simulations do not establish carrier performance.

## Can ₹3.49 per minute work?

**Undetermined.** Proposed denominator is customer-billed connected inbound minutes, measured per second with no minimum for this illustration. Assume ₹3.49 net of indirect taxes, discounts and refunds. If retail is inclusive, calculate actual net revenue first. Confirm whether ringing, transfers and hold are customer-billable. No implied tax rate or vendor quote.

| Desired gross margin | Maximum all-in variable cost per customer minute |
|---|---|
| 30% | ₹2.443 |
| 40% planning gate | ₹2.094 |
| 50% | ₹1.745 |

At 40%, a three-minute call generates ₹10.47 net and has a ₹6.282 cost ceiling. If measured carrier and infrastructure together cost ₹1.20/min, only ₹0.894/min remains for speech, model, retries and all other variable charges. This is a sensitivity example. A short call rounded up by a carrier can cost more per customer minute than a long one.

| Capture per call | Cost reconstruction |
|---|---|
| Carrier | Per-leg answered seconds rounded separately to documented pulse and minimum, setup fees, bridge overlap, stream and transfer fees |
| STT | Submitted and provider-billed seconds per connection, including silence, reconnects and minimums |
| LLM | Actual input, output, cached and separately billed reasoning units by model, including fallback and rejected generations |
| TTS | Actual billable characters, bytes or audio units per request, including cancelled or unplayed output |
| Operations | Compute time, network, database, observability, number rental and minimum commitments allocated over realistic traffic. Include payment costs and unrecoverable fees |

For each invoice line retain usage unit, unit divisor, tier, rounding rule, effective date, currency, exchange-rate source and invoice reference. Multiply rounded units by contracted rate, convert once at the recorded rate and reconcile credits with append-only adjustments. Record estimates separately from provider observations and settled charges. Compare sum of all costs divided by sum of billable minutes. Never average call-level ratios. Report gross margin, contribution per minute, fixed monthly overhead and break-even minutes (fixed cost divided by positive contribution before that overhead). Do not double-count allocated costs.

Test 15-, 60-, 180- and 300-second calls, light and heavy speech, long prompts, transfers, silence, failures, retries, low utilization and peak traffic. Stress adverse FX and rate changes of 20%. Approve standard pricing only with signed rate cards, reconciled pilot evidence, ≥40% weighted margin at expected mix and nonnegative stressed contribution. If it fails, reduce context, prefer approved scripts, renegotiate, separate premium usage or revise price. Never downgrade safety or language quality to hit price.

## Enforcing spend

Use immutable price-card revisions and separate tenant and platform limits. Atomically reserve a conservative maximum for a bounded initial interval including minimum charges, transfer exposure and termination delay. Condition admission on active count below cap and spent + reserved + new hold ≤ cap. Insert the unique call identity in the same transaction. Renew ahead of exhaustion under the same predicate. Reserve tokens, audio and additional legs before dispatch. Reject unknown tariffs. No in-memory counter can independently grant credit.

Move held value to spent exactly once per usage key. Release residual holds and decrement concurrency once on terminal settlement. Late bills append adjustments, flag excess and freeze new spend pending review. Never silently discard incurred cost. Keep unresolved holds through worker loss. Reconcile by provider call reference and stop extending a session when budget or connectivity is lost. Pin the admission period and reserve separately before crossing a billing boundary. Test two calls racing for the last credit and duplicate end events.
