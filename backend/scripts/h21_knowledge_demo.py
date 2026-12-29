from __future__ import annotations

import io
import zipfile

from pypdf import PdfWriter

from app.modules.knowledge.contracts import FAQItem
from app.modules.knowledge.extractors import extract_document
from app.modules.knowledge.faq import normalize_faq


def main() -> None:
    html = (
        b"<html><title>Demo Business</title><script>alert(1)</script>"
        b"<p>Hello business</p></html>"
    )
    print(
        "HTML:",
        extract_document(
            html,
            organization_id="demo",
            source_id="html",
            origin="fixture://html",
            filename="page.html",
        ).text,
    )

    document_xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>'
        "Demo DOCX paragraph</w:t></w:r></w:p></w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document_xml)
    print(
        "DOCX:",
        extract_document(
            buffer.getvalue(),
            organization_id="demo",
            source_id="docx",
            origin="fixture://docx",
            filename="demo.docx",
        ).text,
    )

    pdf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.write(pdf)
    print(
        "PDF:",
        extract_document(
            pdf.getvalue(),
            organization_id="demo",
            source_id="pdf",
            origin="fixture://pdf",
            filename="demo.pdf",
        ).metadata.status.value,
    )

    faq = normalize_faq(
        [FAQItem(question="When are you open?", answer="Weekdays")],
        organization_id="demo",
        source_id="faq",
    )
    print("FAQ:", faq.text)
    print(
        "Duplicate:",
        extract_document(
            b"same", organization_id="demo", source_id="a", origin="manual://a"
        ).metadata.content_hash
        == extract_document(
            b"same", organization_id="demo", source_id="b", origin="manual://b"
        ).metadata.content_hash,
    )


if __name__ == "__main__":
    main()
