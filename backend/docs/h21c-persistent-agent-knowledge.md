# H2.1-C persistent agent knowledge

## Agent Builder contract

Use the existing authenticated create and full draft update operations. Supply
the following field in AgentCreate (under data for PUT).

```json
{"knowledge_revisions":{"faq":"0123456789abcdef01234567"}}
```

The keys are organization-local source IDs and the values are lowercase
24-hex revision IDs. Up to 50 sources are allowed. See openapi-h2.json for
the key pattern and the response schemas. Omission or an empty map selects
no persistent knowledge. Legacy knowledge_refs still selects offline facts.
Combining the two, malformed IDs and unknown fields return 422. An unavailable
selection returns 409 without distinguishing tenant ownership from approval.

V9 can still serve legacy configurations. Persistent selections require V10.
Both draft and version configuration objects already accept nested fields.
No V9/V10 migration change, V11 or data rewrite is needed. Empty maps are
omitted from canonical hashing to preserve pre-extension hashes.

## Consistency and access

Create, update, restore and publication validate the authenticated organization's
string ID, source, revision ObjectId, public ID, ingested status and both approvals.
Each transaction increments binding_epoch on matching source and revision
metadata to serialize against withdrawal. This counter is a write conflict
guard and does not represent a count of published versions. Publication commits
the snapshot, current pointer, audit and optional replay record together.
The canonical configuration hash includes the selection. For persistent
selections the publish request digest also includes that hash. Replays verify
the stored snapshot and return historical metadata without activating it.
Restoring a version rechecks integrity and eligibility before changing the draft.

PublishedAgentLoader requires an authenticated, authorized principal and a
server simulation policy. It derives immutable pins and the Mongo retriever
from the verified snapshot and ignores policy-supplied pins and retrievers.
A conversation keeps its version across draft changes and republication.
Authorization runs before retrieval, before model generation and tool dispatch,
and before returning a response. A failed access check closes the session and
clears its history. Revocation takes effect at checkpoints. There is no push
notification to idle sessions or recall of data already returned.

Trusted local management code calls MongoKnowledgeRepository.set_approval
with the organization string, source ID and False to withdraw a source.
Supply revision_id to change only one revision. Explicit True reapproves
the selected record. Neither operation changes chunks or historical versions.
No public ingestion, approval or execution endpoint is exposed.

The deterministic offline embedding and mock provider exercise context delivery.
They do not establish answer quality. The fresh-process test reloads published
configuration and chunks. Live conversation memory remains process-local.
