"""SSRF protection helpers for crawling user-supplied or external URLs.

Every URL fetched by the crawler must pass ``validate_public_url``. The
function rejects non-HTTP schemes, credentials in the URL, non-standard
ports and any hostname that resolves (even partially) to a non-public IP
address (loopback, private, link-local, cloud metadata, reserved, etc.).
Redirect targets must be validated again by the caller.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443}
BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "instance-data",
}
BLOCKED_HOSTNAME_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".localdomain")


class UnsafeUrlError(ValueError):
    """Raised when a URL is not safe to fetch from the server."""


@dataclass(frozen=True)
class SafeUrl:
    url: str
    scheme: str
    hostname: str
    port: int
    resolved_ips: tuple[str, ...]


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    return bool(ip.is_global)


def _default_resolver(hostname: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    addresses = sorted({str(info[4][0]) for info in infos})
    return addresses


def _normalize_hostname(hostname: str) -> str:
    return hostname.strip().rstrip(".").lower()


def validate_hostname(hostname: str, port: int, *, resolver=None) -> tuple[str, ...]:
    """Resolve a hostname and ensure every address is public."""
    host = _normalize_hostname(hostname)
    if not host:
        raise UnsafeUrlError("URL has no hostname")
    if host in BLOCKED_HOSTNAMES or host.endswith(BLOCKED_HOSTNAME_SUFFIXES):
        raise UnsafeUrlError(f"Hostname '{host}' is not allowed")

    try:
        literal_ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if not _is_public_ip(literal_ip):
            raise UnsafeUrlError(f"IP address '{host}' is not public")
        return (str(literal_ip),)

    if "." not in host:
        raise UnsafeUrlError(f"Hostname '{host}' is not a public domain name")

    resolve = resolver or _default_resolver
    try:
        addresses = resolve(host, port)
    except OSError as exc:
        raise UnsafeUrlError(f"Could not resolve hostname '{host}': {exc}") from exc
    if not addresses:
        raise UnsafeUrlError(f"Hostname '{host}' did not resolve")

    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as exc:
            raise UnsafeUrlError(f"Invalid resolved address '{address}'") from exc
        if not _is_public_ip(ip):
            raise UnsafeUrlError(f"Hostname '{host}' resolves to non-public address '{address}'")
    return tuple(addresses)


def validate_public_url(url: str, *, resolver=None, allowed_ports=None) -> SafeUrl:
    """Validate and normalize an HTTP(S) URL for safe server-side fetching."""
    candidate = (url or "").strip()
    if not candidate:
        raise UnsafeUrlError("URL is empty")
    if any(ch.isspace() for ch in candidate):
        candidate = candidate.replace(" ", "%20")

    parts = urlsplit(candidate)
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeUrlError(f"Scheme '{parts.scheme}' is not allowed (only http/https)")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrlError("URLs with embedded credentials are not allowed")
    hostname = parts.hostname
    if not hostname:
        raise UnsafeUrlError("URL has no hostname")

    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("URL has an invalid port") from exc
    if port is None:
        port = 443 if scheme == "https" else 80

    allowed = set(ALLOWED_PORTS if allowed_ports is None else allowed_ports)
    if port not in allowed:
        raise UnsafeUrlError(f"Port {port} is not allowed")

    resolved = validate_hostname(hostname, port, resolver=resolver)

    path = parts.path or "/"
    normalized = urlunsplit((scheme, hostname if parts.port is None else f"{hostname}:{port}", path, parts.query, ""))
    return SafeUrl(url=normalized, scheme=scheme, hostname=_normalize_hostname(hostname), port=port, resolved_ips=resolved)
