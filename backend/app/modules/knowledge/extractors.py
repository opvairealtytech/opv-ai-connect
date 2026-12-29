from __future__ import annotations

import mimetypes
import multiprocessing
import os
import re
import sys
import unicodedata
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from io import BytesIO
from queue import Empty
from typing import Any
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PyPdfError

from .contracts import (
    DocumentMetadata,
    ExtractionStatus,
    NormalizedDocument,
    SourceType,
    content_hash,
)

_IGNORED = {"script", "style", "nav", "header", "footer", "aside"}


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self._ignored = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag == "title":
            self._in_title = True
        if tag in _IGNORED:
            self._ignored += 1
        if tag in {"p", "h1", "h2", "h3", "h4", "li", "tr", "th", "td", "br"}:
            self.parts.append("\n")
        if tag in {"h1", "h2", "h3", "h4"}:
            self.parts.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in _IGNORED:
            self._ignored = max(0, self._ignored - 1)
        if tag in {"p", "h1", "h2", "h3", "h4", "li", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignored:
            return
        if self._in_title:
            self.title.append(data)
        self.parts.append(data)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[^\S\r\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _document(
    *,
    organization_id: str,
    source_id: str,
    source_type: SourceType,
    origin: str,
    text: str,
    status: ExtractionStatus,
    title: str | None = None,
    page_or_section: str | None = None,
    errors: tuple[str, ...] = (),
    warnings: tuple[str, ...] = (),
) -> NormalizedDocument:
    normalized = normalize_text(text)
    now = datetime.now(UTC)
    return NormalizedDocument(
        metadata=DocumentMetadata(
            organization_id=organization_id,
            source_id=source_id,
            source_type=source_type,
            origin=origin,
            content_hash=content_hash(normalized),
            status=status,
            title=title,
            page_or_section=page_or_section,
            extracted_at=now,
            errors=errors,
            warnings=warnings,
        ),
        text=normalized,
    )


def extract_html(
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
) -> NormalizedDocument:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.WEBSITE_PAGE,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=("invalid_utf8",),
        )
    parser = _HTMLText()
    parser.feed(text)
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.WEBSITE_PAGE,
        origin=origin,
        text=" ".join(parser.parts),
        status=ExtractionStatus.SUCCESS,
        title=normalize_text("".join(parser.title)) or None,
    )


def extract_docx(
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
) -> NormalizedDocument:
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.DOCX,
            origin=origin,
            text="",
            status=ExtractionStatus.REJECTED,
            errors=("doctype_or_entity_not_allowed",),
        )
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > 1000:
                raise ValueError("too many archive entries")
            for info in infos:
                name = info.filename.replace("\\", "/")
                if (
                    info.flag_bits & 1
                    or name.startswith("/")
                    or ".." in name.split("/")
                    or name.startswith("../")
                ):
                    raise ValueError("unsafe archive entry")
            names = set(archive.namelist())
            if "word/document.xml" not in names:
                raise ValueError("missing document.xml")
            if sum(info.file_size for info in infos) > 25_000_000:
                raise ValueError("expanded archive too large")
            if any(
                info.file_size > 25_000_000 or info.compress_size > 25_000_000
                for info in infos
            ):
                raise ValueError("archive entry too large")
            with archive.open("word/document.xml") as stream:
                root = ElementTree.parse(stream).getroot()
    except ValueError as exc:
        if str(exc) in {
            "unsafe archive entry",
            "too many archive entries",
            "expanded archive too large",
            "archive entry too large",
        }:
            return _document(
                organization_id=organization_id,
                source_id=source_id,
                source_type=SourceType.DOCX,
                origin=origin,
                text="",
                status=ExtractionStatus.REJECTED,
                errors=(str(exc).replace(" ", "_"),),
            )
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.DOCX,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=(type(exc).__name__,),
        )
    except (
        zipfile.BadZipFile,
        ElementTree.ParseError,
        KeyError,
        OSError,
    ) as exc:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.DOCX,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=(type(exc).__name__,),
        )

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    body = root.find(".//w:body", ns)
    if body is not None:
        for child in body:
            if child.tag.rsplit("}", 1)[-1] == "p":
                style = child.find("./w:pPr/w:pStyle", ns)
                style_val = (
                    style.get(f"{{{ns['w']}}}val") if style is not None else None
                )
                parts = [node.text or "" for node in child.findall(".//w:t", ns)]
                text = "".join(parts).strip()
                if text:
                    paragraphs.append(
                        f"# {text}"
                        if style_val and "heading" in style_val.lower()
                        else text
                    )
            elif child.tag.rsplit("}", 1)[-1] == "tbl":
                for paragraph in child.findall(".//w:p", ns):
                    parts = [
                        node.text or "" for node in paragraph.findall(".//w:t", ns)
                    ]
                    text = " ".join(part.strip() for part in parts if part.strip())
                    if text:
                        paragraphs.append(f"[Table] {text}")
    text = "\n".join(paragraphs)
    if not text:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.DOCX,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=("empty_extraction",),
        )
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.DOCX,
        origin=origin,
        text=text,
        status=ExtractionStatus.SUCCESS,
    )


def extract_pdf(
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
) -> NormalizedDocument:
    try:
        reader = PdfReader(BytesIO(data))
        if len(reader.pages) > 500:
            return _document(
                organization_id=organization_id,
                source_id=source_id,
                source_type=SourceType.PDF,
                origin=origin,
                text="",
                status=ExtractionStatus.REJECTED,
                errors=("pdf_page_limit",),
            )
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                pass
            if reader.is_encrypted:
                return _document(
                    organization_id=organization_id,
                    source_id=source_id,
                    source_type=SourceType.PDF,
                    origin=origin,
                    text="",
                    status=ExtractionStatus.REJECTED,
                    errors=("password_protected",),
                )
        pages: list[str] = []
        for number, page in enumerate(reader.pages, start=1):
            extracted = page.extract_text() or ""
            if extracted.strip():
                pages.append(f"[Page {number}]\n{extracted}")
        text = "\n\n".join(pages)
        if not text:
            return _document(
                organization_id=organization_id,
                source_id=source_id,
                source_type=SourceType.PDF,
                origin=origin,
                text="",
                status=ExtractionStatus.OCR_REQUIRED,
                warnings=("No text layer; OCR required",),
            )
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.PDF,
            origin=origin,
            text=text,
            status=ExtractionStatus.SUCCESS,
        )
    except (PdfReadError, PyPdfError, ValueError, OSError) as exc:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.PDF,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=(type(exc).__name__,),
        )


def extract_text(
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
    markdown: bool = False,
) -> NormalizedDocument:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.MARKDOWN if markdown else SourceType.TEXT,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=("invalid_utf8",),
        )
    normalized = normalize_text(text)
    if not normalized:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.MARKDOWN if markdown else SourceType.TEXT,
            origin=origin,
            text="",
            status=ExtractionStatus.ERROR,
            errors=("empty_extraction",),
        )
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.MARKDOWN if markdown else SourceType.TEXT,
        origin=origin,
        text=normalized,
        status=ExtractionStatus.SUCCESS,
    )


def extract_document(
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
    filename: str | None = None,
    content_type: str | None = None,
) -> NormalizedDocument:
    if len(data) > 10_000_000:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.TEXT,
            origin=origin,
            text="",
            status=ExtractionStatus.REJECTED,
            errors=("individual_file_limit",),
        )
    suffix = (filename or "").lower().rsplit(".", 1)[-1] if filename else ""
    guessed = (mimetypes.guess_type(filename or "")[0] or "").lower()
    declared = (content_type or guessed).split(";", 1)[0].lower()
    format_by_suffix = {
        "pdf": "pdf",
        "docx": "docx",
        "html": "html",
        "htm": "html",
        "txt": "text",
        "text": "text",
        "md": "markdown",
        "markdown": "markdown",
    }
    format_by_type = {
        "application/pdf": "pdf",
        "application/vnd.openxmlformats-officedocument."
        "wordprocessingml.document": "docx",
        "text/html": "html",
        "application/xhtml+xml": "html",
        "text/plain": "text",
        "text/markdown": "markdown",
        "text/x-markdown": "markdown",
    }
    suffix_format = format_by_suffix.get(suffix)
    type_format = format_by_type.get(declared)
    if suffix_format and type_format and suffix_format != type_format:
        return _document(
            organization_id=organization_id,
            source_id=source_id,
            source_type=SourceType.TEXT,
            origin=origin,
            text="",
            status=ExtractionStatus.REJECTED,
            errors=("extension_content_type_mismatch",),
        )
    if suffix in {"md", "markdown"} or declared in {
        "text/markdown",
        "text/x-markdown",
    }:
        return extract_text(
            data,
            organization_id=organization_id,
            source_id=source_id,
            origin=origin,
            markdown=True,
        )
    if suffix == "pdf" or declared == "application/pdf":
        return _run_bounded_document_parser(
            _pdf_worker,
            data,
            organization_id=organization_id,
            source_id=source_id,
            origin=origin,
        )
    if suffix in {"docx"} or declared in {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }:
        return _run_bounded_document_parser(
            _docx_worker,
            data,
            organization_id=organization_id,
            source_id=source_id,
            origin=origin,
        )
    if suffix in {"html", "htm"} or declared in {"text/html", "application/xhtml+xml"}:
        return extract_html(
            data,
            organization_id=organization_id,
            source_id=source_id,
            origin=origin,
        )
    if suffix in {"txt", "text"} or declared.startswith("text/"):
        return extract_text(
            data,
            organization_id=organization_id,
            source_id=source_id,
            origin=origin,
        )
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.TEXT,
        origin=origin,
        text="",
        status=ExtractionStatus.UNSUPPORTED,
        errors=("unsupported_format",),
    )


def _apply_worker_limits() -> None:
    if sys.platform == "win32":
        return
    if os.name == "posix":
        try:
            import resource

            resource.setrlimit(
                resource.RLIMIT_AS,
                (512 * 1024 * 1024, 512 * 1024 * 1024),
            )
        except (ImportError, OSError, ValueError):
            pass


def _pdf_worker(
    data: bytes,
    organization_id: str,
    source_id: str,
    origin: str,
    output: Any,
) -> None:
    _apply_worker_limits()
    document = extract_pdf(
        data,
        organization_id=organization_id,
        source_id=source_id,
        origin=origin,
    )
    output.put(document.model_dump(mode="json"))


def _docx_worker(
    data: bytes,
    organization_id: str,
    source_id: str,
    origin: str,
    output: Any,
) -> None:
    _apply_worker_limits()
    document = extract_docx(
        data,
        organization_id=organization_id,
        source_id=source_id,
        origin=origin,
    )
    output.put(document.model_dump(mode="json"))


def _run_bounded_document_parser(
    worker: Callable[..., object],
    data: bytes,
    *,
    organization_id: str,
    source_id: str,
    origin: str,
) -> NormalizedDocument:
    context = multiprocessing.get_context("spawn")
    output = context.Queue()
    process = context.Process(
        target=worker,
        args=(data, organization_id, source_id, origin, output),
    )
    try:
        process.start()
        process.join(timeout=30)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
            return _document(
                organization_id=organization_id,
                source_id=source_id,
                source_type=SourceType.PDF
                if worker is _pdf_worker
                else SourceType.DOCX,
                origin=origin,
                text="",
                status=ExtractionStatus.ERROR,
                errors=("processing_timeout",),
            )
        if process.exitcode != 0:
            return _document(
                organization_id=organization_id,
                source_id=source_id,
                source_type=SourceType.PDF
                if worker is _pdf_worker
                else SourceType.DOCX,
                origin=origin,
                text="",
                status=ExtractionStatus.ERROR,
                errors=("parser_process_failed",),
            )
        try:
            payload = output.get(timeout=1)
            return NormalizedDocument.model_validate(payload)
        except (EOFError, Empty, OSError, ValueError):
            pass
    except (EOFError, OSError, ValueError):
        pass
    finally:
        output.close()
        output.join_thread()
    return _document(
        organization_id=organization_id,
        source_id=source_id,
        source_type=SourceType.PDF if worker is _pdf_worker else SourceType.DOCX,
        origin=origin,
        text="",
        status=ExtractionStatus.ERROR,
        errors=("parser_execution_failed",),
    )
