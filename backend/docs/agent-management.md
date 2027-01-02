# AG-1 — Agent management backend

This patch builds on AG-1.1 workspace membership. It adds agent management,
not a conversation runtime: publishing stores an immutable configuration,
but does not deploy an LLM, send communications or execute any tool.
Knowledge, voice, chat playground, public channels and frontend integration
are later slices. The existing auth, environment and worker are unchanged.

## Database

Three additive collections in the existing database:

- `agents`: isolated workspace agents, editable draft, revision number,
  status, published version pointer and creator-scoped retry key.
- `agent_versions`: immutable published configuration snapshots. Versions
  have monotonic numbers unique per organization and agent.
- `agent_audit_events`: append-only application events for create, edit,
  publish, restore and archive. Only actor/tenant/agent IDs, event type,
  revision and timestamp; no prompts, secrets or request bodies.

Initialization creates missing collections and indexes and verifies existing
validators. It never rewrites validators, drops data or requires new env keys.

Actors must be active workspace members. Owner and admin may mutate agents;
member may read. Every agent and version lookup is scoped by the workspace
resolved from the verified session and membership. There is no public runtime.

## API

Prefix: `/api/v1/organizations/{organization_id}/agents`.

| Method | Relative route | Input |
| --- | --- | --- |
| GET | /templates | none |
| POST | / | name, template; UUID Idempotency-Key header |
| GET | / | offset, limit, include_archived |
| GET | /{agent_id} | none |
| PUT | /{agent_id} | revision and complete draft |
| POST | /{agent_id}/publish | revision |
| GET | /{agent_id}/versions | offset, limit |
| GET | /{agent_id}/versions/{version_id} | none |
| POST | /{agent_id}/restore | revision, version_id |
| POST | /{agent_id}/archive | revision |

A creation key can be retried with the original name and template. Changing
the payload with the same key yields 409; use a new key for a new agent.
All mutations after creation require the current revision. On 409 or
uncertain storage failure, refresh state before retrying. Publishing is
transactional, including its version and audit record. Restoring an older
version copies it to the editable draft only; a separate publish makes it
the new published version. Archiving retains records and blocks mutations.
The future runtime must reject archived agents. Do not put credentials or
customer secrets into the draft instructions; they are business configuration.

## Tests

Run in backend with the existing Python 3.13 environment, pinned dependencies
and disposable local replica set on port 27017:

```powershell
.\.venv\Scripts\python.exe -m ruff format app/agents app/main.py tests/unit/test_agent_contracts.py tests/integration/test_agents_rs.py
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m pytest tests/unit -q
$env:OPV_RUN_LOCAL_RS_TEST = "true"
.\.venv\Scripts\python.exe -m pytest tests/integration/test_agents_rs.py -v
```

The integration test uses a test-only identity dependency while exercising
the real organization checks, database and agent service. The AG-1.1 test
separately exercises real local OTP registration and session authentication.
No external providers, Atlas credentials or live messages are needed.
