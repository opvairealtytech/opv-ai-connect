# H2.1-A knowledge ingestion foundation

H2.1-A adds an offline, provider-independent foundation under
`app.modules.knowledge`. It is not H2.1-B or H2.1-C: it has no database
collections, public ingestion routes, storage implementation, embeddings or
semantic retrieval.

## Source contracts

`SourceType` covers website pages and crawls, PDF, DOCX, text, Markdown,
manual knowledge and FAQs. `DocumentMetadata` carries organization and source
identity, origin, normalized-content hash, extraction status, title, page or
section reference, extraction timestamp and sanitized error/warning strings.
Tenant identity in extracted content is never used as organization identity.

The extractors support UTF-8 text and Markdown, HTML, OOXML DOCX
`word/document.xml`, and text-based PDF extraction through `pypdf`. DOCX and
PDF extraction report corruption and unsupported cases rather than claiming
success. A PDF with no text layer is reported as `ocr_required`; OCR is not
implemented in H2.1-A.

## Website security

The static HTML crawler validates HTTP/HTTPS URLs and only allows ports 80 and
443. An address policy resolves hostnames and rejects destinations unless every
resolved address is globally routable. Private, loopback, link-local,
multicast, reserved and unspecified addresses are rejected. The pinned HTTP
transport resolves the hostname and creates the socket directly to an approved
address, while preserving the original hostname for HTTP Host and TLS SNI.
No JavaScript or active content is executed.

The crawler is same-host bounded by depth and page limit, de-duplicates URLs,
honors robots.txt, processes `sitemap.xml` and removes scripts and navigation
clutter during HTML extraction. Redirect handling and robots/sitemap policy
are not yet complete for the fixture crawler and should be treated as
limitations, not production guarantees. The pinned fetcher validates one URL
but does not yet implement validated redirect following.

Deterministic fixtures can supply public DNS mappings and fetched responses.
Tests do not crawl external sites.

### Controlled transport qualification status

External website crawling remains disabled in this phase. The crawler and
fixture transport are not exposed as an operational external-ingestion
feature; controlled qualification and explicit approval are prerequisites.

The pinned stdlib HTTP/HTTPS implementation does not use environment proxies.
It re-resolves hostnames and rejects non-public destinations, including literal
private/link-local addresses, IPv4-mapped private addresses and metadata
addresses. The HTTPS connection uses the standard verified TLS context and
original hostname for certificate and SNI verification. It creates sockets
directly to approved resolved addresses rather than allowing the resolver used
for policy checks to choose a separate connection destination. Redirect
responses are rejected rather than followed.

The fetcher applies one monotonic deadline to request setup/read and decomposed
response handling. Socket reads receive the remaining deadline. Redirect,
proxy-environment, DNS-rebinding fixtures and TLS-context checks are covered
offline. This is not live-crawler qualification: controlled DNS, routing,
certificate and real-network behavior still require independent approval.

IPv6 pinning support depends on platform socket behavior and must be qualified
on the target OS. DNS rebinding remains a trust assumption on resolver/API
behavior and is not a production security certification.

## Parser safety and acceptance status

PDF and DOCX `extract_document` entry points run in an isolated spawned process
with a 30-second join limit and best-effort process termination. POSIX workers
apply a 512 MiB address-space limit. Windows has no equivalent OS memory limit
implemented here; deployment still requires OS/container controls and
independent resource testing. Process isolation prevents some parser failures
from blocking the caller but is not a sandbox or a memory-exhaustion guarantee.

DOCX checks reject unsafe ZIP paths, encrypted entries, too many entries,
expanded-size limits, entry-size limits and DTD/entity declarations. PDF/DOCX
processing is additionally bounded by input size and format-specific limits,
but parser-specific CPU, allocation and decompression behavior still needs
adversarial production testing.

Synthetic acceptance fixtures cover HTML headings/tables, PDF page provenance
and table text, DOCX paragraphs/tables, Hindi/Telugu Unicode, duplicate and
empty documents. PDF table text depends on an extractable text layer.

## Resource controls

`ResourceLimits` provides defaults for file size, expanded size, PDF pages,
website pages, depth, concurrency, extracted characters, processing time and
temporary storage. These are declared controls; all extraction entry points
must be integrated with enforcement and cancellation before a storage-enabled
ingestion service is considered production-ready.

## Offline demonstration

Run synthetic fixtures only:

```powershell
.\\.venv\\Scripts\\python.exe -m scripts.h21_knowledge_demo
```

The unit fixture suite includes HTML, DOCX, PDF/OCR-required, FAQ,
Unicode, duplicate hash, private-address and bounded offline-crawl cases:

```powershell
.\\.venv\\Scripts\\python.exe -m pytest -q tests/unit/test_h21_knowledge.py
```

## H2.1-B requirements

H2.1-B may add approved tenant-scoped storage and provenance references.
It should require organization authorization at every read/write boundary,
immutable source and normalized-document records, resumable/cancellation-safe
jobs, deduplicated content indexes, temporary-file cleanup, and explicit
reference lifecycle behavior. Storage must not infer organization identity
from extracted content.

## Threat model and limitations

Extracted text is untrusted. The implementation does not execute embedded
DOCX/PDF active content and does not implement macros, scripts or OCR.
It does not guarantee protection against every DNS/routing edge case until
independent transport and resolver review is complete. PDF parsing and ZIP
handling need adversarial resource and bomb testing beyond the added fixtures.
Error text should remain sanitized and customer content must not enter logs.
No production-ready crawling, OCR, transport qualification, security
certification or semantic retrieval claim is made.
