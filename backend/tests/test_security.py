"""Tests for SSRF-safe URL validation."""

import pytest

from app.core.security import SafeUrl, UnsafeUrlError, validate_public_url


def public_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def private_resolver(host: str, port: int) -> list[str]:
    return ["10.0.0.5"]


def mixed_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34", "127.0.0.1"]


def test_valid_public_url_is_accepted():
    result = validate_public_url("HTTPS://Example.COM/path?x=1#frag", resolver=public_resolver)
    assert isinstance(result, SafeUrl)
    assert result.url == "https://example.com/path?x=1"
    assert result.hostname == "example.com"
    assert result.port == 443
    assert result.resolved_ips == ("93.184.216.34",)


def test_ipv4_literal_is_accepted_without_dns():
    def failing_resolver(host: str, port: int) -> list[str]:
        raise AssertionError("resolver must not be called for IP literals")

    result = validate_public_url("http://93.184.216.34/", resolver=failing_resolver)
    assert result.hostname == "93.184.216.34"
    assert result.port == 80


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://localhost:80/admin",
        "http://sub.localhost/",
        "http://127.0.0.1/",
        "http://10.1.2.3/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://2130706433/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://printer.local/",
        "http://intranet/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "gopher://example.com/",
        "https://user:pass@example.com/",
        "https://example.com:8443/",
        "https://example.com:22/",
        "",
        "   ",
        "http://",
    ],
)
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(UnsafeUrlError):
        validate_public_url(url, resolver=public_resolver)


def test_hostname_resolving_to_private_ip_is_rejected():
    with pytest.raises(UnsafeUrlError):
        validate_public_url("https://internal.example.com/", resolver=private_resolver)


def test_hostname_with_any_private_resolution_is_rejected():
    with pytest.raises(UnsafeUrlError):
        validate_public_url("https://rebind.example.com/", resolver=mixed_resolver)


def test_non_resolving_hostname_is_rejected():
    def broken_resolver(host: str, port: int) -> list[str]:
        raise OSError("NXDOMAIN")

    with pytest.raises(UnsafeUrlError):
        validate_public_url("https://missing.example.com/", resolver=broken_resolver)


def test_empty_resolution_is_rejected():
    with pytest.raises(UnsafeUrlError):
        validate_public_url("https://empty.example.com/", resolver=lambda host, port: [])
