from __future__ import annotations

import io
import ssl
import zipfile

import pytest
from pypdf import PdfWriter

from app.modules.knowledge.contracts import ExtractionStatus
from app.modules.knowledge.extractors import extract_document
from app.modules.knowledge.security import (
    AddressPolicy,
    validate_public_address,
    validate_url,
)
from app.modules.knowledge.website import PinnedHttpFetcher, _PinnedHTTPSConnection


def test_address_policy_rejects_ipv4_mapped_private_and_metadata() -> None:
    assert not validate_public_address("::ffff:127.0.0.1")
    assert not validate_public_address("169.254.169.254")
    assert not validate_public_address("fd00::1")
    assert not validate_public_address("::1")


def test_address_policy_rechecks_all_resolutions_for_rebinding() -> None:
    calls = 0

    def resolver(_hostname: str) -> tuple[str, ...]:
        nonlocal calls
        calls += 1
        return ("93.184.216.34",) if calls == 1 else ("127.0.0.1",)

    policy = AddressPolicy(resolver)
    try:
        policy.resolve_host("fixture.test")
        policy.resolve_host("fixture.test")
    except ValueError:
        return
    raise AssertionError("rebinding address was accepted")


def test_url_rejects_metadata_private_ipv6_and_unusual_ports() -> None:
    policy = AddressPolicy(lambda _hostname: ("93.184.216.34",))
    for url in (
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://example.test:8080/",
        "http://user:pass@example.test/",
    ):
        try:
            validate_url(url, policy)
        except ValueError:
            continue
        raise AssertionError(f"unsafe URL accepted: {url}")


def test_pinned_https_uses_verified_tls_context_and_hostname() -> None:
    connection = _PinnedHTTPSConnection(
        "example.test",
        443,
        AddressPolicy(lambda _hostname: ("93.184.216.34",)),
        1,
    )
    context = connection.__dict__.get("_context")
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED


def test_redirects_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSocket:
        def settimeout(self, _seconds: float) -> None:
            return

    class FakeResponse:
        status = 302

        def read(self, _size: int) -> bytes:
            return b""

        def getheaders(self) -> list[tuple[str, str]]:
            return []

    class FakeConnection:
        sock = FakeSocket()

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def request(self, *_args: object, **_kwargs: object) -> None:
            return

        def getresponse(self) -> FakeResponse:
            return FakeResponse()

        def close(self) -> None:
            return

    monkeypatch.setattr(
        "app.modules.knowledge.website._PinnedHTTPConnection", FakeConnection
    )
    fetcher = PinnedHttpFetcher(
        AddressPolicy(lambda _hostname: ("93.184.216.34",)),
        timeout_seconds=1,
    )
    try:
        fetcher.fetch("http://example.test/")
    except ValueError as exc:
        assert "redirect" in str(exc)
        return
    raise AssertionError("redirect accepted")


def test_download_size_limit_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSocket:
        def settimeout(self, _seconds: float) -> None:
            return

    class FakeResponse:
        status = 200

        def read(self, size: int) -> bytes:
            return b"x" * size

        def getheaders(self) -> list[tuple[str, str]]:
            return [("Content-Type", "text/plain")]

    class FakeConnection:
        sock = FakeSocket()

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def request(self, *_args: object, **_kwargs: object) -> None:
            return

        def getresponse(self) -> FakeResponse:
            return FakeResponse()

        def close(self) -> None:
            return

    monkeypatch.setattr(
        "app.modules.knowledge.website._PinnedHTTPConnection", FakeConnection
    )
    fetcher = PinnedHttpFetcher(
        AddressPolicy(lambda _hostname: ("93.184.216.34",)),
        timeout_seconds=1,
        max_bytes=5,
    )
    try:
        fetcher.fetch("http://example.test/")
    except ValueError as exc:
        assert "download limit" in str(exc)
        return
    raise AssertionError("oversized download accepted")


def test_malformed_pdf_and_encrypted_pdf_are_safely_rejected() -> None:
    malformed = extract_document(
        b"not a pdf",
        organization_id="org",
        source_id="bad",
        origin="fixture://bad.pdf",
        filename="bad.pdf",
    )
    assert malformed.metadata.status is ExtractionStatus.ERROR

    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.encrypt("secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    encrypted = extract_document(
        buffer.getvalue(),
        organization_id="org",
        source_id="encrypted",
        origin="fixture://encrypted.pdf",
        filename="encrypted.pdf",
    )
    assert encrypted.metadata.status in {
        ExtractionStatus.REJECTED,
        ExtractionStatus.ERROR,
    }


def test_docx_malformed_and_unsafe_are_rejected() -> None:
    malformed = extract_document(
        b"not a zip",
        organization_id="org",
        source_id="bad",
        origin="fixture://bad.docx",
        filename="bad.docx",
    )
    assert malformed.metadata.status is ExtractionStatus.ERROR

    unsafe_buffer = io.BytesIO()
    with zipfile.ZipFile(unsafe_buffer, "w") as archive:
        archive.writestr("../word/document.xml", "<x/>")
        archive.writestr("word/document.xml", "<x/>")
    unsafe = extract_document(
        unsafe_buffer.getvalue(),
        organization_id="org",
        source_id="unsafe",
        origin="fixture://unsafe.docx",
        filename="unsafe.docx",
    )
    assert unsafe.metadata.status is ExtractionStatus.REJECTED


def test_docx_expansion_bomb_is_rejected() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "<x/>")
        archive.writestr("bomb.bin", "A" * (26 * 1024 * 1024))
    bomb = extract_document(
        buffer.getvalue(),
        organization_id="org",
        source_id="bomb",
        origin="fixture://bomb.docx",
        filename="bomb.docx",
    )
    assert bomb.metadata.status is ExtractionStatus.REJECTED


def test_extension_content_type_mismatch_and_invalid_utf8_are_rejected() -> None:
    mismatch = extract_document(
        b"plain",
        organization_id="org",
        source_id="mismatch",
        origin="fixture://mismatch",
        filename="file.pdf",
        content_type="text/plain",
    )
    assert mismatch.metadata.status is ExtractionStatus.REJECTED

    invalid = extract_document(
        b"\xff\xfe",
        organization_id="org",
        source_id="invalid",
        origin="fixture://invalid",
        filename="notes.txt",
    )
    assert invalid.metadata.status is ExtractionStatus.ERROR
