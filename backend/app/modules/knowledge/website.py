from __future__ import annotations

import gzip
import http.client
import io
import socket
import ssl
import time
import zlib
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from .contracts import NormalizedDocument
from .extractors import extract_html
from .security import AddressPolicy, validate_url


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(
        self,
        host: str,
        port: int,
        policy: AddressPolicy,
        timeout: float,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._knowledge_policy = policy

    def connect(self) -> None:
        addresses = self._knowledge_policy.resolve_host(self.host)
        last_error: OSError | None = None
        for address in addresses:
            try:
                self.sock = socket.create_connection(
                    (address, self.port), self.timeout, source_address=None
                )
                return
            except OSError as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        raise OSError("no resolved address")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self,
        host: str,
        port: int,
        policy: AddressPolicy,
        timeout: float,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout)
        self._knowledge_policy = policy

    def connect(self) -> None:
        addresses = self._knowledge_policy.resolve_host(self.host)
        last_error: OSError | None = None
        for address in addresses:
            try:
                raw = socket.create_connection(
                    (address, self.port), self.timeout, source_address=None
                )
                context_value = getattr(self, "_context", None)
                context = (
                    context_value
                    if context_value is not None
                    else ssl.create_default_context()
                )
                self.sock = context.wrap_socket(raw, server_hostname=self.host)
                return
            except (OSError, ssl.SSLError) as exc:
                last_error = exc
        if last_error is not None:
            raise last_error
        raise OSError("no resolved address")


@dataclass(frozen=True)
class FetchedResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str


class PinnedHttpFetcher:
    def __init__(
        self,
        policy: AddressPolicy,
        *,
        timeout_seconds: float = 10,
        max_bytes: int = 5_000_000,
    ) -> None:
        self.policy = policy
        self.timeout_seconds = timeout_seconds
        self.max_bytes = max_bytes

    def fetch(self, url: str) -> FetchedResponse:
        deadline = time.monotonic() + self.timeout_seconds
        scheme, hostname, port = validate_url(url, self.policy)
        remaining = max(0.001, deadline - time.monotonic())
        connection: http.client.HTTPConnection
        if scheme == "https":
            connection = _PinnedHTTPSConnection(hostname, port, self.policy, remaining)
        else:
            connection = _PinnedHTTPConnection(hostname, port, self.policy, remaining)
        parsed = urlsplit(url)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        try:
            connection.request(
                "GET",
                path,
                headers={
                    "User-Agent": "OPV-Knowledge/1.0",
                    "Accept-Encoding": "identity",
                },
            )
            connection.sock.settimeout(max(0.001, deadline - time.monotonic()))
            response = connection.getresponse()
            if 300 <= response.status < 400:
                raise ValueError("redirects are disabled")
            if time.monotonic() >= deadline:
                raise TimeoutError("request deadline exceeded")
            body = response.read(self.max_bytes + 1)
            headers = {key.lower(): value for key, value in response.getheaders()}
        finally:
            connection.close()
        if time.monotonic() >= deadline:
            raise TimeoutError("request deadline exceeded")
        if len(body) > self.max_bytes:
            raise ValueError("response exceeded download limit")
        encoding = headers.get("content-encoding", "").lower()
        if encoding in {"gzip", "x-gzip"}:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as gzip_stream:
                body = gzip_stream.read(self.max_bytes + 1)
        elif encoding == "deflate":
            decompressor = zlib.decompressobj()
            deflated = bytearray()
            for offset in range(0, len(body), 64 * 1024):
                piece = decompressor.decompress(
                    body[offset : offset + 64 * 1024],
                    self.max_bytes - len(deflated) + 1,
                )
                deflated.extend(piece)
                if len(deflated) > self.max_bytes:
                    raise ValueError("expanded response exceeded download limit")
            deflated.extend(decompressor.flush())
            body = bytes(deflated)
        elif encoding:
            raise ValueError("unsupported content encoding")
        if len(body) > self.max_bytes:
            raise ValueError("expanded response exceeded download limit")
        return FetchedResponse(response.status, headers, body, url)


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in {"a", "link"}:
            return
        values = dict(attrs)
        target = values.get("href")
        if target:
            self.links.append(target)


def same_origin(a: str, b: str) -> bool:
    left = urlsplit(a)
    right = urlsplit(b)
    return (
        left.scheme == right.scheme
        and (left.hostname or "").rstrip(".").lower()
        == (right.hostname or "").rstrip(".").lower()
        and (left.port or (443 if left.scheme == "https" else 80))
        == (right.port or (443 if right.scheme == "https" else 80))
    )


def robots_allows(
    base_url: str,
    fetch: Callable[[str], FetchedResponse],
    policy: AddressPolicy,
) -> bool:
    parsed = urlsplit(base_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    validate_url(robots_url, policy)
    try:
        response = fetch(robots_url)
    except (OSError, ValueError):
        return False
    if response.status >= 400:
        return response.status != 403
    parser = RobotFileParser()
    parser.parse(response.body.decode("utf-8", errors="replace").splitlines())
    return parser.can_fetch("OPV-Knowledge", base_url)


def sitemap_urls(
    sitemap_url: str,
    *,
    policy: AddressPolicy,
    fetch: Callable[[str], FetchedResponse],
    depth: int = 2,
    allowed_origin: tuple[str, str] | None = None,
) -> list[str]:
    if depth < 0:
        return []
    sitemap_parts = urlsplit(sitemap_url)
    origin = (
        sitemap_parts.scheme.lower(),
        (sitemap_parts.hostname or "").lower(),
    )
    if allowed_origin is not None and origin != allowed_origin:
        return []
    validate_url(sitemap_url, policy)
    try:
        response = fetch(sitemap_url)
        if response.status != 200:
            return []
        if b"<!DOCTYPE" in response.body.upper():
            return []
        root = ElementTree.fromstring(response.body)
    except (OSError, ValueError, ElementTree.ParseError):
        return []
    urls: list[str] = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] not in {"loc"}:
            continue
        if element.text:
            urls.append(element.text.strip())
    if root.tag.rsplit("}", 1)[-1] == "sitemapindex" and depth:
        nested: list[str] = []
        for url in urls:
            try:
                validate_url(url, policy)
            except ValueError:
                continue
            nested.extend(
                sitemap_urls(
                    url,
                    policy=policy,
                    fetch=fetch,
                    depth=depth - 1,
                    allowed_origin=allowed_origin,
                )
            )
        return nested
    return urls


def crawl(
    seed_urls: Iterable[str],
    *,
    organization_id: str,
    source_id: str,
    policy: AddressPolicy,
    fetch: Callable[[str], FetchedResponse],
    depth: int = 1,
    page_limit: int = 20,
) -> list[NormalizedDocument]:
    if depth < 0 or page_limit < 1:
        raise ValueError("invalid crawl limits")
    seed_urls = list(seed_urls)
    allowed_hosts = {
        (urlsplit(url).scheme.lower(), (urlsplit(url).hostname or "").lower())
        for url in seed_urls
    }
    queue: deque[tuple[str, int]] = deque()
    seen: set[str] = set()
    documents: list[NormalizedDocument] = []
    for seed in seed_urls:
        clean, _ = urldefrag(seed)
        validate_url(clean, policy)
        queue.append((clean, 0))
    parsed_seeds = [urlsplit(url) for url in seed_urls]
    for parsed_seed in parsed_seeds:
        sitemap_url = f"{parsed_seed.scheme}://{parsed_seed.netloc}/sitemap.xml"
        try:
            for sitemap_page in sitemap_urls(
                sitemap_url,
                policy=policy,
                fetch=fetch,
                allowed_origin=(
                    parsed_seed.scheme.lower(),
                    (parsed_seed.hostname or "").lower(),
                ),
            ):
                sitemap_parts = urlsplit(sitemap_page)
                if (
                    sitemap_parts.scheme.lower(),
                    (sitemap_parts.hostname or "").lower(),
                ) in allowed_hosts:
                    validate_url(sitemap_page, policy)
                    queue.append((sitemap_page, 0))
        except (OSError, ValueError):
            continue

    while queue and len(documents) < page_limit:
        url, current_depth = queue.popleft()
        clean, _ = urldefrag(url)
        if clean in seen:
            continue
        seen.add(clean)
        parsed = urlsplit(clean)
        if (
            parsed.scheme.lower(),
            (parsed.hostname or "").lower(),
        ) not in allowed_hosts:
            continue
        validate_url(clean, policy)
        if not robots_allows(clean, fetch, policy):
            continue
        try:
            response = fetch(clean)
        except (OSError, ValueError):
            continue
        if response.status != 200:
            continue
        content_type = response.headers.get("content-type", "")
        if "text/html" not in content_type.lower():
            continue
        documents.append(
            extract_html(
                response.body,
                organization_id=organization_id,
                source_id=source_id,
                origin=clean,
            )
        )
        if current_depth >= depth:
            continue
        parser = LinkParser()
        parser.feed(response.body.decode("utf-8", errors="replace"))
        for link in parser.links:
            target, _ = urldefrag(urljoin(clean, link))
            target_parts = urlsplit(target)
            if (
                target_parts.scheme.lower(),
                (target_parts.hostname or "").lower(),
            ) in allowed_hosts and target not in seen:
                try:
                    validate_url(target, policy)
                except ValueError:
                    continue
                queue.append((target, current_depth + 1))
    return documents
