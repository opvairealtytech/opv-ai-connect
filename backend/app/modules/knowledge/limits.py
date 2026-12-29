from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceLimits:
    individual_file_bytes: int = 10_000_000
    expanded_document_bytes: int = 25_000_000
    max_pdf_pages: int = 500
    website_pages: int = 20
    crawl_depth: int = 2
    concurrent_fetches: int = 4
    extracted_characters: int = 500_000
    processing_seconds: float = 60
    temporary_storage_bytes: int = 100_000_000
