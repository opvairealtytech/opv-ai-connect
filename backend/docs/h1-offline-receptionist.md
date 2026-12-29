# H1 offline AI receptionist prototype

H1 is an offline, provider-independent walking skeleton. It does not add
database collections, public HTTP agent-management routes, telephony, speech,
external model calls or paid-provider credentials.

## Module structure

- `app/modules/conversations/models.py` — runtime/session/message/tool response
  types and lifecycle states.
- `app/modules/conversations/engine.py` — bounded context, turn loop, tool
  iterations, timeout and cancellation.
- `app/modules/conversations/providers.py` — provider-independent model port.
- `app/modules/conversations/instructions.py` — system instruction composition.
- `app/modules/conversations/knowledge.py` — tenant/agent-scoped offline
  business knowledge.
- `app/modules/conversations/tools.py` — typed tool registry and policy.
- `app/modules/conversations/receptionist.py` — deterministic mock model,
  receptionist instruction and simulated appointment store.
- `scripts/h1_receptionist_demo.py` — reproducible offline CLI.

## Runtime flow

1. A caller/user message is added to a server-created in-memory session.
2. Approved tenant/agent knowledge is composed into the system instruction.
3. The model port receives bounded recent context and allowlisted tool schemas.
4. A complete structured response either produces assistant text or tool
   requests. Tool arguments are Pydantic-validated; consequential tools require
   an explicit confirmed call ID.
5. Tool results are appended as tool messages and the model may produce final
   text. Iterations, characters, messages and wall-clock time are bounded.
6. Cancellation or timeout is handled at the execution layer.

## Provider contracts

`ModelProvider.generate(system_instruction, messages, tools)` returns a
`ModelResponse` containing text or complete `ToolRequest` objects. Vendor SDK
types remain outside the domain. The deterministic receptionist provider only
uses synthetic fixtures and keyword/slot rules; it is not evidence of language
understanding or model quality.

## Offline demonstration

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m scripts.h1_receptionist_demo --script business
.\.venv\Scripts\python.exe -m scripts.h1_receptionist_demo --script booking
.\.venv\Scripts\python.exe -m scripts.h1_receptionist_demo --script reschedule
.\.venv\Scripts\python.exe -m scripts.h1_receptionist_demo --script cancel
.\.venv\Scripts\python.exe -m scripts.h1_receptionist_demo --script safety
```

The appointment store and every action are process-local and simulated. No
network, database or external provider is contacted.

## Synthetic multilingual fixtures

`tests/evaluation/h1_multilingual_fixtures.json` covers English, Hindi,
Hinglish, Telugu and Telugu-English mixed labels. These fixtures are smoke
inputs only. They do not claim actual understanding or multilingual quality.

## Security invariants

- Tenant and agent identity is runtime/server-controlled and must match sessions.
- Knowledge and tool dispatch are tenant/agent scoped.
- Tool names are allowlisted; arguments are typed and extra properties are
  rejected.
- Consequential appointment writes require confirmation.
- Simulated actions use operation keys and deduplicate repeated writes.
- Models receive no database, credentials or arbitrary execution interface.
- Customer/retrieved text is separated from policy and system instructions.
- Provider and execution failures are sanitized.
- Context messages/chars, tool iterations and turn time are bounded.
- Cancellation is propagated through the execution layer.

## Known limitations

- The mock provider does not understand natural language robustly.
- No actual STT, TTS, telephony, interruption audio or live media exists.
- Knowledge retrieval is an offline in-memory interface, not vector search.
- Appointment state is not persisted and is lost when the process exits.
- Human handoff is simulated.
- Locale fields and fixtures do not establish language quality.
- No public agent-management API or frontend contract was added.

## H2 requirements

H2 should separately authorize tenant control-plane APIs and additive schema
changes. It needs authenticated tenant/agent resolution, immutable releases,
durable sessions and operations, scoped grants, replay, audit and migration
approval. H1 is not a production readiness or provider-selection result.
