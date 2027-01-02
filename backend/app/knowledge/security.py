"""SSRF-safe website ingestion, safe document extraction, and chunking."""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
import zipfile
from collections import deque
from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

from pypdf import PdfReader

MAX_DOCUMENT_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PDF_PAGES = 50
MAX_EXTRACTED_CHARS = 150_000
MAX_HTML_BYTES = 1_000_000
MAX_DOCX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_DOCX_ENTRIES = 200
CRAWL_TIMEOUT_SECONDS = 5.0
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100


class UnsafeUrlError(ValueError):
    """Raised when a URL violates SSRF, scheme, or domain boundary rules."""


class DocumentExtractionError(ValueError):
    """Raised when a document cannot be safely parsed."""

    def __init__(self, message: str, *, status: str = "failed") -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class ExtractedSegment:
    text: str
    page_number: int | None = None
    source_url: str | None = None


def sanitize_filename(filename: str | None) -> str:
    base = Path(filename or "document").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return (cleaned or "document")[:120]


def normalize_text(value: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.splitlines()]
    collapsed = "\n".join(line for line in lines if line)
    return collapsed.strip()


def chunk_segments(segments: list[ExtractedSegment]) -> list[ExtractedSegment]:
    """Split normalized segments into bounded deduplicated chunks."""
    chunks: list[ExtractedSegment] = []
    seen_hashes: set[str] = set()
    step = max(1, CHUNK_SIZE - CHUNK_OVERLAP)

    for seg in segments:
        text = normalize_text(seg.text)
        if not text:
            continue
        start = 0
        while start < len(text):
            piece = text[start : start + CHUNK_SIZE].strip()
            if piece:
                digest = hashlib.sha256(piece.encode("utf-8")).hexdigest()
                if digest not in seen_hashes:
                    seen_hashes.add(digest)
                    chunks.append(
                        ExtractedSegment(
                            text=piece,
                            page_number=seg.page_number,
                            source_url=seg.source_url,
                        )
                    )
            if start + CHUNK_SIZE >= len(text):
                break
            start += step
    return chunks


def _is_public_ip(raw_ip: str) -> bool:
    addr = ipaddress.ip_address(raw_ip.split("%", 1)[0])
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return False
    return addr.is_global


def resolve_and_validate_public_host(url: str) -> tuple[str, int, str, str]:
    """Validate URL syntax and resolve DNS to ensure only public IPs are targeted."""
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise UnsafeUrlError("Only http:// and https:// URLs are permitted.")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("URLs with embedded credentials are not permitted.")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in ("localhost", "localhost.localdomain"):
        raise UnsafeUrlError("Localhost and internal hostnames are not permitted.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in (80, 443):
        raise UnsafeUrlError(
            "Only standard HTTP (80) and HTTPS (443) ports are allowed."
        )

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"Could not resolve hostname: {hostname}") from exc
    if not infos:
        raise UnsafeUrlError(f"No DNS records found for {hostname}")

    resolved_ip: str | None = None
    for info in infos:
        ip_str = str(info[4][0])
        if not _is_public_ip(ip_str):
            raise UnsafeUrlError(
                "Target resolves to a private, loopback, or restricted IP address."
            )
        if resolved_ip is None:
            resolved_ip = ip_str
    assert resolved_ip is not None
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return parsed.scheme, port, hostname, path


class _HtmlExtractor(HTMLParser):
    _SKIP_TAGS = frozenset(
        {"script", "style", "noscript", "nav", "footer", "header", "svg"}
    )

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self._base_url = base_url
        self._skip_depth = 0
        self._parts: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lowered = tag.lower()
        if lowered in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if lowered == "a" and self._skip_depth == 0:
            for key, val in attrs:
                if key.lower() == "href" and val:
                    self.links.append(urljoin(self._base_url, val.strip()))

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._parts.append(stripped)

    @property
    def text(self) -> str:
        return normalize_text("\n".join(self._parts))


def _fetch_single_url(url: str) -> tuple[int, str, str | None, bytes]:
    """Fetch a single URL without auto-redirects, enforcing SSRF and size limits."""
    scheme, port, hostname, path = resolve_and_validate_public_host(url)
    conn: http.client.HTTPConnection
    if scheme == "https":
        conn = http.client.HTTPSConnection(
            hostname,
            port=port,
            timeout=CRAWL_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )
    else:
        conn = http.client.HTTPConnection(
            hostname,
            port=port,
            timeout=CRAWL_TIMEOUT_SECONDS,
        )
    try:
        conn.request(
            "GET",
            path,
            headers={
                "Host": hostname,
                "User-Agent": "OPV-AI-Connect-KnowledgeBot/1.0",
                "Accept": "text/html,text/plain;q=0.9",
            },
        )
        resp = conn.getresponse()
        location = resp.getheader("Location")
        ctype = (resp.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
        raw = resp.read(MAX_HTML_BYTES + 1)
        if len(raw) > MAX_HTML_BYTES:
            raise UnsafeUrlError("Webpage exceeded maximum allowed size (1 MB).")
        return resp.status, ctype, location, raw
    finally:
        conn.close()


def crawl_website(
    start_url: str,
    *,
    max_pages: int = 5,
    max_depth: int = 1,
    fetcher: object | None = None,
) -> list[ExtractedSegment]:
    """Crawl public same-domain webpages within strict page, depth, and SSRF bounds."""
    fetch_fn = fetcher if callable(fetcher) else _fetch_single_url
    start_parsed = urlsplit(start_url.strip())
    root_host = (start_parsed.hostname or "").lower()
    resolve_and_validate_public_host(start_url)

    visited: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(start_url.strip(), 0)])
    segments: list[ExtractedSegment] = []

    while queue and len(segments) < max_pages:
        current_url, depth = queue.popleft()
        canonical = current_url.split("#", 1)[0].rstrip("/")
        if canonical in visited:
            continue
        visited.add(canonical)

        # Follow up to 3 validated redirects manually.
        target = current_url
        status = 0
        ctype = ""
        raw = b""
        for _ in range(4):
            resolve_and_validate_public_host(target)
            status, ctype, location, raw = fetch_fn(target)
            if status in (301, 302, 303, 307, 308) and location:
                next_url = urljoin(target, location)
                next_parsed = urlsplit(next_url)
                if (next_parsed.hostname or "").lower() != root_host:
                    raise UnsafeUrlError("Redirected outside the allowed domain.")
                resolve_and_validate_public_host(next_url)
                target = next_url
                continue
            break

        if status < 200 or status >= 300:
            if not segments:
                raise UnsafeUrlError(f"Website returned HTTP {status}.")
            continue
        if ctype not in ("text/html", "text/plain", ""):
            continue

        decoded = raw.decode("utf-8", errors="replace")
        if ctype == "text/plain":
            text = normalize_text(decoded)[:MAX_EXTRACTED_CHARS]
            links: list[str] = []
        else:
            parser = _HtmlExtractor(target)
            parser.feed(decoded)
            text = parser.text[:MAX_EXTRACTED_CHARS]
            links = parser.links

        if text:
            segments.append(ExtractedSegment(text=text, source_url=target))

        if depth < max_depth:
            for link in links:
                parsed_link = urlsplit(link)
                if (
                    parsed_link.scheme in ("http", "https")
                    and (parsed_link.hostname or "").lower() == root_host
                ):
                    clean_link = link.split("#", 1)[0].rstrip("/")
                    if clean_link not in visited:
                        queue.append((link, depth + 1))

    if not segments:
        raise UnsafeUrlError("No readable text content was found on the target URL.")
    return segments


def extract_document_segments(
    *, filename: str, content_bytes: bytes
) -> tuple[str, list[ExtractedSegment]]:
    """Safely extract text segments from TXT, PDF, or DOCX bytes."""
    if not content_bytes:
        raise DocumentExtractionError("Uploaded file is empty.")
    if len(content_bytes) > MAX_DOCUMENT_BYTES:
        raise DocumentExtractionError("File exceeds the 5 MB maximum upload limit.")

    ext = Path(filename).suffix.lower()
    if ext == ".txt":
        if b"\x00" in content_bytes:
            raise DocumentExtractionError(
                "Binary content is not allowed in .txt files."
            )
        text = normalize_text(content_bytes.decode("utf-8", errors="replace"))
        if not text:
            raise DocumentExtractionError("Text file contains no readable text.")
        return "text", [ExtractedSegment(text=text[:MAX_EXTRACTED_CHARS])]

    if ext == ".pdf":
        try:
            reader = PdfReader(BytesIO(content_bytes))
        except Exception as exc:
            raise DocumentExtractionError("Invalid or corrupted PDF file.") from exc
        if len(reader.pages) == 0:
            raise DocumentExtractionError("PDF contains zero pages.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise DocumentExtractionError(
                f"PDF exceeds the maximum {MAX_PDF_PAGES} pages limit."
            )
        segments: list[ExtractedSegment] = []
        total_chars = 0
        for idx, page in enumerate(reader.pages, start=1):
            page_text = normalize_text(page.extract_text() or "")
            if page_text:
                remaining = MAX_EXTRACTED_CHARS - total_chars
                if remaining <= 0:
                    break
                trimmed = page_text[:remaining]
                total_chars += len(trimmed)
                segments.append(ExtractedSegment(text=trimmed, page_number=idx))
        if not segments:
            raise DocumentExtractionError(
                "PDF contains no extractable text; OCR is required.",
                status="ocr_required",
            )
        return "pdf", segments

    if ext == ".docx":
        try:
            zf = zipfile.ZipFile(BytesIO(content_bytes))
        except zipfile.BadZipFile as exc:
            raise DocumentExtractionError("Invalid or corrupted DOCX archive.") from exc
        with zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise DocumentExtractionError("DOCX archive has too many entries.")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise DocumentExtractionError(
                    "DOCX uncompressed content exceeds safety limit."
                )
            if "word/document.xml" not in zf.namelist():
                raise DocumentExtractionError(
                    "DOCX archive is missing word/document.xml."
                )
            xml_bytes = zf.read("word/document.xml")
        if b"<!DOCTYPE" in xml_bytes or b"<!ENTITY" in xml_bytes:
            raise DocumentExtractionError("Unsafe XML directives detected in DOCX.")
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            raise DocumentExtractionError("Corrupted XML inside DOCX.") from exc
        paragraphs: list[str] = []
        for elem in root.iter():
            if elem.tag.endswith("}t") and elem.text:
                paragraphs.append(elem.text)
            elif elem.tag.endswith("}p"):
                paragraphs.append("\n")
        text = normalize_text("".join(paragraphs))
        if not text:
            raise DocumentExtractionError("DOCX document contains no readable text.")
        return "docx", [ExtractedSegment(text=text[:MAX_EXTRACTED_CHARS])]

    raise DocumentExtractionError(
        "Unsupported file format. Upload .pdf, .docx, or .txt files.",
        status="unsupported",
    )
