"""Unit tests for SSRF protection, website crawl bounds, and document safety."""

from __future__ import annotations

import zipfile
from io import BytesIO
from unittest.mock import patch

import pytest

from app.knowledge.security import (
    MAX_DOCUMENT_BYTES,
    DocumentExtractionError,
    UnsafeUrlError,
    crawl_website,
    extract_document_segments,
    resolve_and_validate_public_host,
)


def _make_docx(text: str, *, doctype: bool = False) -> bytes:
    buf = BytesIO()
    prefix = (
        "<!DOCTYPE foo [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]>" if doctype else ""
    )
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>{prefix}'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_ssrf_blocks_private_loopback_and_metadata_urls() -> None:
    for bad in (
        "http://127.0.0.1/admin",
        "http://localhost:8000/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "ftp://example.com/file",
        "https://user:pass@example.com/",
    ):
        with pytest.raises(UnsafeUrlError):
            resolve_and_validate_public_host(bad)


def test_crawl_rejects_cross_domain_redirect() -> None:
    def fake_fetch(url: str) -> tuple[int, str, str | None, bytes]:
        return (302, "text/html", "https://evil.example/steal", b"")

    with patch(
        "socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]
    ):
        with pytest.raises(UnsafeUrlError, match="outside the allowed domain"):
            crawl_website("https://example.com/", fetcher=fake_fetch)


def test_document_extraction_and_safety_limits() -> None:
    kind, segs = extract_document_segments(
        filename="faq.txt", content_bytes=b"Hours: 9am to 6pm."
    )
    assert kind == "text"
    assert "9am to 6pm" in segs[0].text

    docx_bytes = _make_docx("We offer 24/7 enterprise support.")
    kind, segs = extract_document_segments(
        filename="policy.docx", content_bytes=docx_bytes
    )
    assert kind == "docx"
    assert "24/7 enterprise support" in segs[0].text

    with pytest.raises(DocumentExtractionError):
        extract_document_segments(
            filename="bad.docx",
            content_bytes=_make_docx("hi", doctype=True),
        )

    with pytest.raises(DocumentExtractionError):
        extract_document_segments(
            filename="huge.txt",
            content_bytes=b"a" * (MAX_DOCUMENT_BYTES + 1),
        )

    with pytest.raises(DocumentExtractionError) as exc:
        extract_document_segments(filename="script.exe", content_bytes=b"MZ...")
    assert exc.value.status == "unsupported"
