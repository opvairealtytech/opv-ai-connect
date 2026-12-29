from __future__ import annotations

import io
import zipfile

from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from app.modules.knowledge.contracts import (
    ExtractionStatus,
    FAQItem,
    content_hash,
)
from app.modules.knowledge.extractors import extract_document
from app.modules.knowledge.faq import normalize_faq
from app.modules.knowledge.security import AddressPolicy, validate_url
from app.modules.knowledge.website import FetchedResponse, crawl


def test_plain_text_normalization_unicode_and_duplicate_hash() -> None:
    first = extract_document(
        "नमस्ते  world\n\n\n".encode(),
        organization_id="org",
        source_id="text",
        origin="manual://text",
        filename="notes.txt",
    )
    second = extract_document(
        "नमस्ते world".encode(),
        organization_id="org",
        source_id="text-2",
        origin="manual://text",
        filename="notes.txt",
    )
    assert first.metadata.status is ExtractionStatus.SUCCESS
    assert first.metadata.content_hash == second.metadata.content_hash
    assert content_hash(first.text) == first.metadata.content_hash


def test_hindi_telugu_unicode_and_empty_documents() -> None:
    hindi = extract_document(
        "नमस्ते दुनिया".encode(),
        organization_id="org",
        source_id="hindi",
        origin="manual://hindi",
        filename="hindi.txt",
    )
    telugu = extract_document(
        "నమస్తే ప్రపంచం".encode(),
        organization_id="org",
        source_id="telugu",
        origin="manual://telugu",
        filename="telugu.txt",
    )
    empty = extract_document(
        b" \n\t",
        organization_id="org",
        source_id="empty",
        origin="manual://empty",
        filename="empty.txt",
    )
    assert "नमस्ते" in hindi.text
    assert "నమస్తే" in telugu.text
    assert empty.metadata.status is ExtractionStatus.ERROR


def test_html_removes_scripts_and_uses_title() -> None:
    result = extract_document(
        b"<html><title>Demo</title><script>bad()</script><p>Hello</p></html>",
        organization_id="org",
        source_id="html",
        origin="fixture://html",
        filename="page.html",
    )
    assert result.metadata.title == "Demo"
    assert "bad()" not in result.text
    assert "Hello" in result.text


def test_html_preserves_headings_and_table_relationships() -> None:
    result = extract_document(
        (
            b"<html><h1>Services</h1><table><tr><th>Plan</th><th>Price</th>"
            b"</tr><tr><td>Basic</td><td>100</td></tr></table></html>"
        ),
        organization_id="org",
        source_id="html-table",
        origin="fixture://html-table",
        filename="table.html",
    )
    assert "Services" in result.text
    assert "Plan" in result.text
    assert "Basic" in result.text


def test_docx_extracts_paragraphs_and_tables() -> None:
    document_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:p><w:r><w:t>Business overview</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Plan</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body>
    </w:document>"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document_xml)
    result = extract_document(
        buffer.getvalue(),
        organization_id="org",
        source_id="doc",
        origin="fixture.docx",
        filename="fixture.docx",
    )
    assert result.metadata.status is ExtractionStatus.SUCCESS
    assert "Business overview" in result.text
    assert "Plan" in result.text


def test_pdf_extracts_or_reports_ocr_required() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    buffer = io.BytesIO()
    writer.write(buffer)
    result = extract_document(
        buffer.getvalue(),
        organization_id="org",
        source_id="pdf",
        origin="fixture.pdf",
        filename="fixture.pdf",
    )
    assert result.metadata.status is ExtractionStatus.OCR_REQUIRED


def test_pdf_table_text_and_page_reference() -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = StreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 72 250 Td (Service | Price) Tj 0 -20 Td (Setup | 100) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)

    result = extract_document(
        buffer.getvalue(),
        organization_id="org",
        source_id="pdf-table",
        origin="fixture://pdf-table",
        filename="table.pdf",
    )
    assert result.metadata.status is ExtractionStatus.SUCCESS
    assert "[Page 1]" in result.text
    assert "Service | Price" in result.text


def test_faq_normalization() -> None:
    result = normalize_faq(
        [FAQItem(question="What are your hours?", answer="Monday to Friday")],
        organization_id="org",
        source_id="faq",
    )
    assert result.metadata.status is ExtractionStatus.SUCCESS
    assert "What are your hours?" in result.text


def test_malicious_and_private_urls_are_rejected() -> None:
    def resolver(hostname: str) -> tuple[str, ...]:
        return {
            "127.0.0.1": ("127.0.0.1",),
            "169.254.169.254": ("169.254.169.254",),
        }.get(hostname, ("93.184.216.34",))

    policy = AddressPolicy(resolver)
    assert validate_url("https://example.test/page", policy)[1] == "example.test"
    for url in (
        "file:///etc/passwd",
        "http://127.0.0.1/",
        "http://169.254.169.254/",
        "ftp://example.test/",
        "https://example.test:2222/",
    ):
        try:
            validate_url(url, policy)
        except ValueError:
            pass
        else:
            raise AssertionError(f"unsafe URL accepted: {url}")


def test_private_policy_resolver_rejects_loopback() -> None:
    policy = AddressPolicy(lambda _hostname: ("127.0.0.1",))
    try:
        validate_url("https://example.test/", policy)
    except ValueError:
        return
    raise AssertionError("private address accepted")


def test_offline_crawl_is_bounded_and_deduplicates() -> None:
    policy = AddressPolicy(lambda _hostname: ("93.184.216.34",))
    responses = {
        "https://example.test/robots.txt": "User-agent: *\nAllow: /\n",
        "https://example.test/sitemap.xml": "404",
        "https://example.test/": (
            '<html><title>Home</title><a href="/about">About</a>'
            '<a href="/about">About again</a></html>'
        ),
        "https://example.test/about": (
            "<html><title>About</title><p>About our business</p></html>"
        ),
    }

    def fetch(url: str) -> FetchedResponse:
        body = responses.get(url)
        if body is None:
            return FetchedResponse(404, {}, b"missing", url)
        if url.endswith("robots.txt"):
            return FetchedResponse(
                200, {"content-type": "text/plain"}, body.encode(), url
            )
        if url.endswith("sitemap.xml"):
            return FetchedResponse(404, {}, b"", url)
        return FetchedResponse(200, {"content-type": "text/html"}, body.encode(), url)

    documents = crawl(
        ["https://example.test/"],
        organization_id="org",
        source_id="crawl",
        policy=policy,
        fetch=fetch,
        depth=1,
        page_limit=10,
    )
    assert len(documents) == 2
    origins = {document.metadata.origin for document in documents}
    assert origins == {"https://example.test/", "https://example.test/about"}
