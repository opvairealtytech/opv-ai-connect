from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence
from urllib.parse import urlsplit

Resolver = Callable[[str], Sequence[str]]


def system_resolver(hostname: str) -> tuple[str, ...]:
    addresses: set[str] = set()
    for info in socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM):
        addresses.add(str(info[4][0]))
    return tuple(sorted(addresses))


def validate_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    # is_global excludes loopback, private, link-local, reserved and multicast.
    if not ip.is_global:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return validate_public_address(str(ip.ipv4_mapped))
    return True


class AddressPolicy:
    def __init__(self, resolver: Resolver = system_resolver) -> None:
        self.resolver = resolver

    def resolve_host(self, hostname: str) -> tuple[str, ...]:
        hostname = hostname.rstrip(".").lower()
        try:
            literal = ipaddress.ip_address(hostname)
        except ValueError:
            literal = None
        if literal is not None:
            address = str(literal)
            if not validate_public_address(address):
                raise ValueError("destination address is not public")
            return (address,)
        try:
            addresses = tuple(self.resolver(hostname))
        except (OSError, socket.gaierror):
            raise ValueError("hostname resolution failed") from None
        if not addresses:
            raise ValueError("hostname resolved to no addresses")
        for address in addresses:
            if not validate_public_address(address):
                raise ValueError("destination address is not public")
        return addresses


def validate_url(url: str, policy: AddressPolicy) -> tuple[str, str, int]:
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise ValueError("invalid URL") from exc
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("unsupported URL scheme")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL credentials are not allowed")
    if not parsed.hostname:
        raise ValueError("URL hostname is required")
    if parsed.port is not None and parsed.port not in {80, 443}:
        raise ValueError("unsupported port")
    if parsed.port is None:
        port = 443 if parsed.scheme == "https" else 80
    else:
        port = parsed.port
    policy.resolve_host(parsed.hostname)
    return parsed.scheme, parsed.hostname, port
