"""SSRF-safe HTML fetching for the company website crawler.

Every URL (including every redirect hop and the robots.txt location) is
validated through :func:`app.core.security.validate_public_url` before a
request is made. Only public HTTP/HTTPS destinations on standard ports are
allowed, redirects must stay on the same site, responses are streamed with a
hard byte cap and strict HTML content-type checks, and per-domain politeness
(concurrency, spacing) plus bounded retries are enforced.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import Settings, get_settings
from app.core.security import SafeUrl, UnsafeUrlError, validate_public_url

RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}
REDIRECT_STATUS_CODES = {301, 302, 303, 307, 308}
HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
ROBOTS_CONTENT_TYPES = {
    "text/plain",
    "text/html",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
    "application/json",
    "",
}
MAX_URL_LENGTH = 2048
MAX_ROBOTS_BYTES = 512_000
HTML_ACCEPT = "text/html,application/xhtml+xml;q=0.9"
ROBOTS_ACCEPT = "text/plain,*/*;q=0.5"


class FetchError(Exception):
    """Safe, user-presentable fetch failure (never contains raw page content)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable


@dataclass(frozen=True)
class FetchedPage:
    requested_url: str
    url: str
    status_code: int
    content_type: str
    html: str
    byte_count: int
    redirects: int


@dataclass(frozen=True)
class _RawHttpResult:
    status_code: int
    reason_phrase: str
    location: str | None
    content_type: str
    body: bytes


@dataclass(frozen=True)
class _FetchResult:
    url: str
    status_code: int
    content_type: str
    body: bytes
    redirects: int


@dataclass
class RobotsPolicy:
    parser: RobotFileParser | None = None
    allow_all: bool = False
    disallow_all: bool = False
    reason: str = "parsed"

    def can_fetch(self, user_agent: str, url: str) -> bool:
        if self.disallow_all:
            return False
        if self.allow_all or self.parser is None:
            return True
        return bool(self.parser.can_fetch(user_agent, url))


def normalize_site_host(host: str | None) -> str:
    value = (host or "").strip().lower().rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    return value


def site_key(host: str | None) -> str:
    return normalize_site_host(host)


def same_site_host(first: str | None, second: str | None) -> bool:
    """True when both hosts belong to the same site (apex, www or subdomain)."""
    a = normalize_site_host(first)
    b = normalize_site_host(second)
    if not a or not b:
        return False
    if a == b:
        return True
    return a.endswith("." + b) or b.endswith("." + a)


def _media_type(value: str | None) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def _decode_body(body: bytes, content_type: str | None) -> str:
    match = re.search(r"charset=[\"']?([A-Za-z0-9._-]+)", content_type or "", re.IGNORECASE)
    charset = match.group(1) if match else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _reason_phrase(status_code: int, phrase: str | None) -> str:
    if phrase:
        return phrase
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return ""


class DomainThrottle:
    """Per-domain concurrency limiter with minimum spacing between request starts."""

    def __init__(
        self,
        *,
        max_concurrency: int,
        delay_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._max_concurrency = max(1, int(max_concurrency))
        self._delay = max(0.0, float(delay_seconds))
        self._clock = clock
        self._sleep = sleep
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._last_started: dict[str, float] = {}
        self._guard = threading.Lock()

    def _parts(self, key: str) -> tuple[threading.BoundedSemaphore, threading.Lock]:
        with self._guard:
            semaphore = self._semaphores.get(key)
            if semaphore is None:
                semaphore = threading.BoundedSemaphore(self._max_concurrency)
                self._semaphores[key] = semaphore
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return semaphore, lock

    @contextmanager
    def slot(self, key: str) -> Iterator[None]:
        semaphore, lock = self._parts(key)
        semaphore.acquire()
        try:
            with lock:
                now = self._clock()
                last = self._last_started.get(key)
                if self._delay > 0 and last is not None:
                    wait = self._delay - (now - last)
                    if wait > 0:
                        self._sleep(wait)
                        now = self._clock()
                self._last_started[key] = now
            yield
        finally:
            semaphore.release()


class SafeWebsiteFetcher:
    """Fetches HTML pages and robots.txt with SSRF, size and politeness guards."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        resolver: Callable[[str, int], list[str]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        throttle: DomainThrottle | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._resolver = resolver
        self._sleep = sleep
        self._robots_cache: dict[str, RobotsPolicy] = {}
        self._robots_lock = threading.Lock()
        self._throttle = throttle or DomainThrottle(
            max_concurrency=self.settings.crawler_max_concurrency_per_domain,
            delay_seconds=self.settings.crawler_per_domain_delay_seconds,
            clock=clock,
            sleep=sleep,
        )
        product = (self.settings.http_user_agent or "novi-sad-business-finder").split("/", 1)[0]
        self._robots_user_agent = product.split()[0] if product.split() else "*"

    # --- public API ---------------------------------------------------------

    def validate_url(self, url: str) -> SafeUrl:
        candidate = (url or "").strip()
        if not candidate:
            raise FetchError("invalid_url", "URL is empty")
        if len(candidate) > MAX_URL_LENGTH:
            raise FetchError("invalid_url", "URL is too long")
        try:
            return validate_public_url(candidate, resolver=self._resolver)
        except UnsafeUrlError as exc:
            raise FetchError("unsafe_url", f"URL is not allowed: {exc}") from exc

    def fetch_html(self, url: str, *, same_site_as: str | None = None) -> FetchedPage:
        result = self._fetch_bytes(
            url,
            max_bytes=int(self.settings.crawler_max_bytes),
            accept=HTML_ACCEPT,
            content_types=HTML_CONTENT_TYPES,
            check_robots=True,
            same_site_as=same_site_as,
            max_redirects=int(self.settings.crawler_max_redirects),
        )
        return FetchedPage(
            requested_url=url,
            url=result.url,
            status_code=result.status_code,
            content_type=result.content_type,
            html=_decode_body(result.body, result.content_type),
            byte_count=len(result.body),
            redirects=result.redirects,
        )

    def fetch_robots(self, url: str) -> str:
        parts = urlsplit(url)
        host = parts.hostname or ""
        origin = f"{parts.scheme}://{parts.netloc}"
        robots_url = f"{origin}/robots.txt"
        result = self._fetch_bytes(
            robots_url,
            max_bytes=MAX_ROBOTS_BYTES,
            accept=ROBOTS_ACCEPT,
            content_types=ROBOTS_CONTENT_TYPES,
            check_robots=False,
            same_site_as=host or None,
            max_redirects=min(int(self.settings.crawler_max_redirects), 2),
        )
        return _decode_body(result.body, result.content_type)

    def robots_for(self, url: str) -> RobotsPolicy:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        with self._robots_lock:
            cached = self._robots_cache.get(origin)
        if cached is not None:
            return cached

        if not self.settings.crawler_respect_robots_txt:
            policy = RobotsPolicy(allow_all=True, reason="disabled")
        else:
            try:
                text = self.fetch_robots(url)
            except FetchError as exc:
                if exc.code == "http_error" and exc.status_code in {404, 410}:
                    policy = RobotsPolicy(allow_all=True, reason="robots_missing")
                elif exc.code == "http_error" and exc.status_code in {401, 403}:
                    policy = RobotsPolicy(disallow_all=True, reason="robots_forbidden")
                else:
                    policy = RobotsPolicy(
                        disallow_all=True, reason=f"robots_unavailable:{exc.code}"
                    )
            else:
                parser = RobotFileParser()
                parser.set_url(f"{origin}/robots.txt")
                parser.parse(text.splitlines())
                policy = RobotsPolicy(parser=parser, reason="parsed")

        with self._robots_lock:
            self._robots_cache[origin] = policy
        return policy

    # --- internal implementation -------------------------------------------

    def _fetch_bytes(
        self,
        url: str,
        *,
        max_bytes: int,
        accept: str,
        content_types: set[str],
        check_robots: bool,
        same_site_as: str | None,
        max_redirects: int,
    ) -> _FetchResult:
        initial = self.validate_url(url)
        site_reference = same_site_as or initial.hostname
        if same_site_as and not same_site_host(initial.hostname, same_site_as):
            raise FetchError(
                "external_redirect",
                "URL is outside the company website",
                status_code=403,
            )

        current = initial
        redirects = 0
        max_retries = max(0, int(self.settings.crawler_max_retries))
        backoff = max(0.0, float(self.settings.crawler_retry_backoff_seconds))
        timeout = float(self.settings.crawler_timeout_seconds)

        while True:
            if check_robots and self.settings.crawler_respect_robots_txt:
                policy = self.robots_for(current.url)
                if not policy.can_fetch(self._robots_user_agent, current.url):
                    raise FetchError(
                        "robots_disallowed",
                        "Crawling is disallowed by the website's robots.txt",
                        status_code=403,
                    )

            raw: _RawHttpResult | None = None
            attempt = 0
            while attempt <= max_retries:
                try:
                    with self._throttle.slot(site_key(current.hostname)):
                        raw = self._single_request(
                            current,
                            max_bytes=max_bytes,
                            accept=accept,
                            content_types=content_types,
                            timeout=timeout,
                        )
                except FetchError as exc:
                    if exc.retryable and attempt < max_retries:
                        delay = backoff * (2**attempt)
                        attempt += 1
                        if delay > 0:
                            self._sleep(delay)
                        continue
                    raise
                if raw.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                    delay = backoff * (2**attempt)
                    attempt += 1
                    if delay > 0:
                        self._sleep(delay)
                    continue
                break

            if raw is None:  # pragma: no cover - defensive, loop always assigns or raises
                raise FetchError("fetch_error", "Website request failed")

            status = raw.status_code
            if status in REDIRECT_STATUS_CODES or 300 <= status < 400:
                location = (raw.location or "").strip()
                if not location:
                    raise FetchError(
                        "http_error",
                        f"HTTP {status} {raw.reason_phrase}".strip(),
                        status_code=status,
                    )
                redirects += 1
                if redirects > max_redirects:
                    raise FetchError("too_many_redirects", "Too many redirects while fetching the website")
                target_url = urljoin(current.url, location)
                try:
                    target = self.validate_url(target_url)
                except FetchError as exc:
                    raise FetchError(
                        "unsafe_redirect",
                        "Redirect target is not allowed for server-side fetching",
                        status_code=403,
                    ) from exc
                if not same_site_host(target.hostname, site_reference):
                    raise FetchError(
                        "external_redirect",
                        "Redirect target is outside the company website",
                        status_code=403,
                    )
                current = target
                continue

            if status >= 400:
                raise FetchError(
                    "http_error",
                    f"HTTP {status} {raw.reason_phrase}".strip(),
                    status_code=status,
                )
            if not 200 <= status < 300:
                raise FetchError(
                    "http_error",
                    f"Unexpected HTTP status {status}",
                    status_code=status,
                )
            return _FetchResult(
                url=current.url,
                status_code=status,
                content_type=raw.content_type,
                body=raw.body,
                redirects=redirects,
            )

    def _single_request(
        self,
        safe_url: SafeUrl,
        *,
        max_bytes: int,
        accept: str,
        content_types: set[str],
        timeout: float,
    ) -> _RawHttpResult:
        headers = {
            "User-Agent": self.settings.http_user_agent,
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.8,sr;q=0.6",
        }
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
                with client.stream("GET", safe_url.url, headers=headers) as response:
                    status = response.status_code
                    reason = _reason_phrase(status, response.reason_phrase)
                    content_type = response.headers.get("content-type", "")
                    if status in REDIRECT_STATUS_CODES or 300 <= status < 400:
                        return _RawHttpResult(
                            status_code=status,
                            reason_phrase=reason,
                            location=response.headers.get("location"),
                            content_type=content_type,
                            body=b"",
                        )
                    if status >= 400:
                        return _RawHttpResult(
                            status_code=status,
                            reason_phrase=reason,
                            location=None,
                            content_type=content_type,
                            body=b"",
                        )
                    if not 200 <= status < 300:
                        return _RawHttpResult(
                            status_code=status,
                            reason_phrase=reason,
                            location=None,
                            content_type=content_type,
                            body=b"",
                        )

                    media_type = _media_type(content_type)
                    if media_type not in content_types:
                        raise FetchError(
                            "unsupported_content_type",
                            f"Unsupported content type '{media_type or 'unknown'}'",
                            status_code=status,
                        )
                    declared_length = response.headers.get("content-length")
                    if declared_length:
                        try:
                            if int(declared_length) > max_bytes:
                                raise FetchError(
                                    "response_too_large",
                                    f"Response exceeds the {max_bytes} byte limit",
                                    status_code=status,
                                )
                        except ValueError:
                            pass
                    buffer = bytearray()
                    for chunk in response.iter_bytes():
                        if not chunk:
                            continue
                        if len(buffer) + len(chunk) > max_bytes:
                            raise FetchError(
                                "response_too_large",
                                f"Response exceeds the {max_bytes} byte limit",
                                status_code=status,
                            )
                        buffer.extend(chunk)
                    return _RawHttpResult(
                        status_code=status,
                        reason_phrase=reason,
                        location=None,
                        content_type=content_type,
                        body=bytes(buffer),
                    )
        except FetchError:
            raise
        except httpx.TimeoutException as exc:
            raise FetchError("timeout", "Request timed out", retryable=True) from exc
        except httpx.TransportError as exc:
            raise FetchError(
                "network_error", "Could not connect to the website", retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise FetchError("fetch_error", "Website request failed") from exc
        except ValueError as exc:
            raise FetchError("invalid_url", "Website URL is invalid") from exc
