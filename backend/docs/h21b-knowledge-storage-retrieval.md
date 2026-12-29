# H2.1-B knowledge storage and hybrid retrieval

H2.1-B adds organization-scoped in-memory and Mongo-oriented storage contracts,
structure-aware chunking, replaceable embeddings and lexical/vector hybrid
retrieval. It does not add public ingestion/retrieval routes or H2.1-C agent
integration.

## File responsibilities

- `contracts.py`, `extractors.py`, `website.py`: H2.1-A ingestion contracts and
  secure extraction.
- `chunking.py`: structure-aware segmentation and source references.
- `models.py`: revisions, chunks and retrieval result contracts.
- `storage.py`: bounded, locked, replaceable in-memory storage.
- `service.py`: batched ingestion, embedding and retrieval orchestration.
- `embeddings.py`: provider interface and deterministic offline provider.
- `retrieval.py`: tenant/source prefilter, BM25, vector cosine search and RRF.
- `mongo_repository.py`: replaceable Mongo persistence adapter.
- `migration_v10.py`: guarded additive local V10 migration proposal.

## Storage and revisions

`KnowledgeStore` keeps one current revision per organization/source and removes
the old in-memory chunks for that source on replacement. A matching content
hash is an idempotent duplicate. A lower/equal revision is rejected. Mongo
persists revisions and chunks separately and relies on unique source/revision,
source/hash and revision/ordinal indexes for concurrency safety.

Mongo retains historical revision content and chunks for
[published snapshots](h21c-persistent-agent-knowledge.md). Approval and
binding metadata can change independently. Only the in-memory store replaces
the active chunk set. Production operation requires separate qualification.

## Chunking

The chunker recognizes Markdown headings and colon headings, keeps paragraph
blocks together where possible, applies configurable overlap and enforces a
chunk-count ceiling. References retain organization/source/revision, origin,
title, heading and ordinal. H2.1-A PDF page references are not yet fully
propagated into every chunk; this remains a blocker for exact page citations.

## Embeddings

`EmbeddingProvider.embed` is provider-independent and supports batched text,
timeouts and provider/model metadata. `DeterministicOfflineEmbedding` is for
infrastructure tests only; it is not a semantic-quality model. Provider results
are checked for count, declared dimension and finite values. Paid providers
are not configured.

## Retrieval

Retrieval requires an organization and approved source set. Scope is checked
before BM25/vector ranking and every returned record is checked again.
BM25 and vector cosine rankings are combined with reciprocal rank fusion.
Results include fused and component scores plus source references. Empty
tenant/source scopes return no records. There is no calibrated confidence
threshold: low-confidence fallback is empty or caller-defined, not
production-tuned.

Retrieved text is untrusted. Callers must place it in a clearly marked
untrusted data section and must not execute instructions embedded in content.

## Database proposal

V9 remains the Agent Builder schema. V10 proposes three additive collections:

- `knowledge_sources`
- `knowledge_revisions`
- `knowledge_chunks`

It does not modify V8/V9 collections or records. The guard requires V9, direct
loopback `rs0`, disposable names and explicit target confirmation. Marker and
collection/index verification are implemented for local rehearsal.

Proposed least privilege:

- ingestion process: create/read/update/delete only the three V10
  collections, subject to organization scoping enforced by application policy;
- retrieval process: read-only access to approved sources/revisions/chunks;
- migration principal: collection/index create and schema marker update on
  disposable databases only;
- application/runtime principals: no migration or marker privileges.

Exact production roles, credentials and Atlas deployment remain outside scope.

### V10 least-privilege matrix

| Principal | Sources | Revisions | Chunks | Marker |
|---|---|---|---|---|
| migration | create/list collections; create indexes | create/list; create indexes | create/list; create indexes | update only in confirmed disposable rehearsal |
| ingestion | read/update approved/source metadata; no marker/DDL | insert and read tenant-owned records; no delete except rollback | insert/read tenant-owned records; no DDL | none |
| retrieval | read approved source metadata | read tenant-owned revisions | read tenant-owned chunks | none |
| application runtime | no direct DDL or marker access | tenant-scoped CRUD through repository policy | tenant-scoped read/insert through repository policy | none |

This matrix is a design requirement, not a verified deployed role set.
An isolated Docker MongoDB 8 replica set bound to `127.0.0.1:27019`
was used for local H2.1-B role evidence. It used separate temporary users:

| Identity | Verified authorized operations | Verified prohibited operations |
|---|---|---|
| `h21b_migration` | V9-to-V10 inspection/migration, V10 collection creation and schema marker update | unrelated `users` find; collection drop |
| `h21b_inspector` | schema marker find, collection listing, V10 index/index and collection reads | marker mutation |
| `h21b_ingest` | V10 source find/insert/update, revision find/insert and chunk insert | revision update |
| `h21b_retrieve` | V10 source/revision/chunk find | chunk insert; unrelated `users` find |

The dedicated container and volumes are removed after acceptance; this is
local evidence only, not an Atlas role export or production deployment.

## Qualifiers and blockers

- No external crawling or paid embedding/model provider.
- Deterministic embeddings have no semantic-quality claim.
- No Atlas connection or existing database modification.
- H2.1-A live crawler qualification remains incomplete.
- Mongo repository transactionality, retries and ObjectId strategy require
  qualification before operational use.
- BM25/vector metrics in tests are infrastructure checks, not retrieval
  quality or RAG accuracy.
- Exact PDF/DOCX table/page provenance in every chunk requires further work.
- Low-confidence thresholds require tenant/product data and independent
  evaluation.
