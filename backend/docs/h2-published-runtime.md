# H2-C published agent simulations

The internal entry point is `app.modules.agents.loader.PublishedAgentLoader`.
Legacy simulations use V9 or V10. [Persistent knowledge](h21c-persistent-agent-knowledge.md)
requires V10 and [additional read privileges](database.md#h21-c-local-v10-permission-changes).
Publishing only selects a snapshot. It never starts a conversation.

## Opening and continuing a conversation

1. Trusted development or test code supplies the database, auth-enabled settings and a
   server-owned map keyed by organization and agent ObjectIds. Treat each `SimulationPolicy`
   and its nested knowledge as immutable. Replace the entry to change policy. Remove it to
   disable execution. Coordinate changes across processes if using multiple loaders.
2. Call `await loader.open(credential, organization_id, agent_id)` with a SecretStr access
   token. Keep the returned handle private to that authenticated caller. Organization and
   agent IDs are selectors. Existing authentication and organization resolution must
   authorize the user with `organization.update` (the existing Builder management grant).
   This choice limits simulations to managers pending a dedicated execution permission.
   Authentication can update the existing session activity timestamp.
3. Check the V9 or V10 marker and required Builder collections, then read the active agent's published pointer
   and the immutable version scoped to both IDs. Verify the canonical configuration hash.
   Never request a draft or accept an arbitrary version selector. The session pins that
   version ID, ordinal and digest. A concurrent publish can select either snapshot at the
   pointer read. Subsequent publications affect new sessions only. Republishing restored
   content reuses the historical version.
4. `await conversation.turn(text)` uses the shared H1 ConversationEngine. Each handle owns
   a fresh session, context, confirmations and simulated appointment store. There is no
   durable transcript or resume across process restarts. Discard handles after use.
5. Recheck authentication, organization access, schema, active parent, pinned snapshot,
   server policy and knowledge approvals before retrieval, generation, tool dispatch,
   confirmation and final output.
   Archive, revocation, token expiry, missing data or disabled policy close the session
   when detected. Open a fresh session after reauthorization. These are checkpoint checks,
   with no atomic guarantee across a future external side effect. Timeouts and cancellation
   end the session. Concurrent turns on one handle are rejected.

## Supported simulation subset

- Text only. Require the template's matching purpose and `mock/text` or `mock/<template>`.
  Receptionists also accept `mock/desk`. Reject voice profiles, unsupported references
  and unsupported limits. There is no provider fallback.
- Purpose, instructions, personality, policies, first locale and timezone are instruction
  data. UTC and Asia/Kolkata are static labels. Other zones require local ZoneInfo data.
  Deterministic responses exercise routing and business facts. They do not evaluate
  general instruction following, translations, timezone calculations or model quality.
- Use the published name or one server-approved, tenant-and-agent-bound BusinessKnowledge
  reference. Business hours and escalation can override defaults with a single
  `{"summary":"Weekdays only"}` field. No ingestion or external retrieval occurs.
- Receptionist tools require both a published reference and server approval. The typed
  registry supports `appointment_availability` and simulated `appointment_book`,
  `appointment_reschedule` and `appointment_cancel`. For writes, trusted orchestration
  calls `await conversation.confirm_tool(name, arguments, operation)` only after explicit
  approval and passes the resulting confirmation in `confirmed_tool_calls`. Never let
  model output issue approvals. Sales, instant callback and website chat are text
  simulations without external actions.
- Execution ceilings are 12 context messages, 12000 context characters, six tool
  iterations and five seconds per turn. Usage supports only `max_turns` up to 100
  attempts per session. No token billing or live delivery is implemented.

## Local verification

```powershell
$env:OPV_RUN_ATLAS_SMOKE_TEST='false'
$env:OPV_RUN_ATLAS_CRUD_TEST='false'
$env:OPV_RUN_LOCAL_RS_TEST='true'
$env:OPV_LOCAL_RS_URI='mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true'
.venv/Scripts/python -m pytest -q tests/integration/test_h2_published_runtime.py
```

The suite uses disposable local V8 to V9 fixtures, authenticated Builder HTTP requests,
MongoDB version reads and H1 turns. It injects corrupt releases, revocations, provider
delays and database failures. Development Atlas at V8 is outside this verification.
