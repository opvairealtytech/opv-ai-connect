# AG-1.1 — Agent workspace foundation

This is an additive backend-only slice based on the simplified auth branch.
It does not add invitations, edit existing auth flows, provision providers,
or implement AI agents yet. The current development database and launcher
remain unchanged. The frontend integration follows separately.

## Collections

- `organizations`: workspace identity and creator-scoped creation key.
- `memberships`: active membership and role. The only granted role in this
  slice is owner, assigned by the server during workspace creation.

The existing lifespan creates these two collections and indexes if missing.
It refuses a mismatched workspace validator rather than rewriting it or
ignoring schema errors. It does not drop data or require collMod on the
new collections. Existing auth bootstrap behavior is unchanged.

The owner and workspace are inserted in a single MongoDB transaction.
A unique creator/creation-key index supports safe retries; the same key
with a different name returns 409. The same user can create multiple
workspaces with separate keys. No organization is created at registration.

## APIs

Every route uses the existing access token and live session checks; both
email and phone must have been verified. Request bodies cannot assign
ownership or roles. Inaccessible and archived workspaces return 404.

- `POST /api/v1/organizations`: JSON `{"name":"Example Company"}` and
  a UUID `Idempotency-Key` header; returns 201, including successful replay.
- `GET /api/v1/organizations?offset=0&limit=25`: accessible active workspaces
  only; response has `items` and nullable `next_offset`.
- `GET /api/v1/organizations/{organization_id}`: one accessible workspace.

Use `get_organization_context` in future tenant routers, then apply
action-specific permissions and scope each repository query by its
trusted organization ID. Do not infer membership from a request header,
JWT organization claim, or the creator field.

## Check locally before starting the development backend

Run from backend, using the existing Python environment and pinned dependencies.

```powershell
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m pytest tests/unit -q
$env:OPV_RUN_LOCAL_RS_TEST = "true"
.\.venv\Scripts\python.exe -m pytest tests/integration/test_organizations_rs.py -q
```

The new integration test targets only the disposable loopback replica set
on port 27017, with mock providers and synthetic identities. It never
uses the Atlas URI; it deletes only its randomly named local test database.
Run against a local RS with no conflicting development data or services.
The app's existing test suite must also pass before merging.
