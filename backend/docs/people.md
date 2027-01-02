# People: workspace contacts and leads

Contacts are the shared customer directory, not authentication accounts.
A contact can have several independent leads (sales enquiries). Each is scoped
to the authenticated user's selected organization. Owner/admin can create and
edit; members can read. Contacts are unique by normalized email or phone within
the organization. A lead references an existing contact in the same workspace.

Startup initializes two collections: contacts and leads, with validators and
unique/idempotency indexes. Existing collections are not dropped or rewritten.
The configured database account needs permission to inspect/create these two
collections and indexes, as for the other workspace collections.

API: /api/v1/organizations/{organization_id}/contacts and /leads.
GET collection (offset, limit, q prefix search), POST (UUID Idempotency-Key),
GET by ID, PUT by ID (current revision required). Leads also support contact_id
and stage list filters. No deletion or contact reassignment in this phase.
New contacts are unverified for outreach; creation does not imply communication
consent. No provider calls, automatic campaigns, CSV import, or AI tools yet.

Local verification: run Ruff, mypy and the unit tests; opt into the local
replica-set integration test with OPV_RUN_LOCAL_RS_TEST=true. It uses a disposable
local database and does not call any provider.
