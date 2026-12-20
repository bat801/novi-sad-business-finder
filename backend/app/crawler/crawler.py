"""Polite, bounded, same-site website crawler for company contact extraction."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from app.core.config import Settings, get_settings
from app.crawler.extraction import (
    ExtractedContact,
    ExtractedPage,
    ExtractedSocial,
    extract_page,
)
from app.crawler.fetching import (
    FetchError,
    FetchedPage,
    SafeWebsiteFetcher,
    same_site_host,
    site_key,
)
from app.crawler.identity import (
    IdentityEvidence,
    IdentityInput,
    evaluate_identity,
)
from app.services.normalization import clean_text, extract_domain, fold_text

MAX_TOTAL_EMAILS = 50
MAX_TOTAL_PHONES = 50
MAX_TOTAL_SOCIALS = 25
MAX_IDENTITY_TEXT = 60_000
MAX_WARNINGS = 25
TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "yclid",
    "mc_cid",
    "mc_eid",
}
RELEVANT_PATH_KEYWORDS = (
    "contact",
    "kontakt",
    "about",
    "o-nama",
    "o_nama",
    "onama",
    "company",
    "firma",
    "impressum",
    "imprint",
    "team",
    "legal",
    "pravn",
    "privacy",
    "politik",
    "location",
    "lokacij",
    "find-us",
    "get-in-touch",
    "reach-us",
    "support",
    "podrska",
    "pomoc",
)
RELEVANT_ANCHOR_KEYWORDS = (
    "contact",
    "kontakt",
    "about",
    "o nama",
    "o nama",
    "company",
    "o firmi",
    "impressum",
    "imprint",
    "team",
    "tim",
    "legal",
    "privacy",
    "location",
    "lokacij",
    "support",
    "podrska",
)


class CrawlError(Exception):
    """Safe crawl failure suitable for persisting on a job."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CrawlTarget:
    company_name: str
    company_domain: str | None = None
    registration_number: str | None = None
    tax_number: str | None = None


@dataclass(frozen=True)
class CrawledPageSummary:
    url: str
    title: str | None
    status_code: int
    email_count: int
    phone_count: int
    social_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "url": self.url,
            "title": self.title,
            "status_code": self.status_code,
            "email_count": self.email_count,
            "phone_count": self.phone_count,
            "social_count": self.social_count,
        }


@dataclass
class CrawlResult:
    start_url: str
    final_url: str | None
    website_domain: str | None
    pages_fetched: int
    pages: list[CrawledPageSummary] = field(default_factory=list)
    emails: list[ExtractedContact] = field(default_factory=list)
    phones: list[ExtractedContact] = field(default_factory=list)
    socials: list[ExtractedSocial] = field(default_factory=list)
    description: str | None = None
    address: str | None = None
    identity: IdentityEvidence | None = None
    warnings: list[str] = field(default_factory=list)
    cancelled: bool = False


def _clean_crawl_url(url: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parts.path or "/"
    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(query_pairs)
    cleaned = urlunsplit((scheme, netloc, path, query, ""))
    if len(cleaned) > 1500:
        return None
    return cleaned


def _crawl_key(url: str) -> str:
    parts = urlsplit(url)
    host = site_key(parts.hostname)
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=False)
            if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
        )
    )
    return f"{host}{path}" + (f"?{query}" if query else "")


def _short_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return "(invalid URL)"
    path = unquote(parts.path or "/")
    if len(path) > 120:
        path = path[:117] + "..."
    return path


def _link_is_relevant(url: str, anchor_text: str | None) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    haystack = (unquote(parts.path or "/") + " " + parts.query).lower()
    if any(keyword in haystack for keyword in RELEVANT_PATH_KEYWORDS):
        return True
    if anchor_text:
        folded = fold_text(anchor_text)
        if any(keyword in folded for keyword in RELEVANT_ANCHOR_KEYWORDS):
            return True
    return False


class WebsiteCrawler:
    """Breadth-first crawler limited to relevant pages of one company website."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        fetcher: SafeWebsiteFetcher | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.fetcher = fetcher or SafeWebsiteFetcher(self.settings)

    def crawl(
        self,
        start_url: str,
        *,
        target: CrawlTarget,
        cancel_check: Callable[[], bool] | None = None,
        website_domain: str | None = None,
    ) -> CrawlResult:
        try:
            safe_start = self.fetcher.validate_url(start_url)
        except FetchError as exc:
            raise CrawlError(exc.code, exc.message) from exc

        start = safe_start.url
        start_host = safe_start.hostname
        domain = website_domain or extract_domain(start)
        max_pages = max(1, int(self.settings.crawler_max_pages_per_domain))
        max_depth = max(0, int(self.settings.crawler_max_depth))
        region = (self.settings.target_country_code or "RS").upper()

        emails: dict[str, ExtractedContact] = {}
        phones: dict[str, ExtractedContact] = {}
        socials: dict[str, ExtractedSocial] = {}
        pages: list[CrawledPageSummary] = []
        titles: list[str] = []
        headings: list[str] = []
        identity_parts: list[str] = []
        identity_length = 0
        description: str | None = None
        address: str | None = None
        warnings: list[str] = []
        final_url: str | None = None
        cancelled = False

        def add_warning(message: str) -> None:
            text = clean_text(message, max_length=300)
            if text and text not in warnings and len(warnings) < MAX_WARNINGS:
                warnings.append(text)

        queue: deque[tuple[str, int]] = deque([(start, 0)])
        visited: set[str] = {_crawl_key(start)}
        max_queue = max_pages * 6
        pages_fetched = 0

        while queue and pages_fetched < max_pages:
            if cancel_check is not None and cancel_check():
                cancelled = True
                break
            url, depth = queue.popleft()
            if depth > max_depth:
                continue
            try:
                page: FetchedPage = self.fetcher.fetch_html(url, same_site_as=start_host)
            except FetchError as exc:
                if url == start and pages_fetched == 0:
                    raise CrawlError(exc.code, exc.message) from exc
                add_warning(f"Skipped page {_short_url(url)}: {exc.message}")
                continue

            pages_fetched += 1
            if final_url is None:
                final_url = page.url
            try:
                extracted = extract_page(page.html, page_url=page.url, region=region)
            except Exception as exc:  # noqa: BLE001 - parser failure is isolated
                if url == start and not pages:
                    raise CrawlError("parse_error", "Could not parse the website content") from exc
                add_warning(f"Could not parse page {_short_url(page.url)} ({type(exc).__name__})")
                continue

            pages.append(
                CrawledPageSummary(
                    url=page.url,
                    title=extracted.title,
                    status_code=page.status_code,
                    email_count=len(extracted.emails),
                    phone_count=len(extracted.phones),
                    social_count=len(extracted.socials),
                )
            )
            if extracted.title:
                titles.append(extracted.title)
            if extracted.site_name:
                titles.append(extracted.site_name)
            headings.extend(extracted.headings)
            if description is None and extracted.description:
                description = extracted.description
            if address is None and extracted.address:
                address = extracted.address
            remaining = MAX_IDENTITY_TEXT - identity_length
            if remaining > 0 and extracted.identity_text:
                chunk = extracted.identity_text[:remaining]
                identity_parts.append(chunk)
                identity_length += len(chunk)

            for contact in extracted.emails:
                if len(emails) >= MAX_TOTAL_EMAILS:
                    break
                emails.setdefault(contact.normalized_value, contact)
            for contact in extracted.phones:
                if len(phones) >= MAX_TOTAL_PHONES:
                    break
                phones.setdefault(contact.normalized_value, contact)
            for social in extracted.socials:
                if len(socials) >= MAX_TOTAL_SOCIALS:
                    break
                socials.setdefault(social.url, social)

            if depth >= max_depth:
                continue
            for link in extracted.links:
                if len(queue) >= max_queue:
                    break
                cleaned = _clean_crawl_url(link.url)
                if cleaned is None:
                    continue
                try:
                    link_host = urlsplit(cleaned).hostname or ""
                except ValueError:
                    continue
                if not same_site_host(link_host, start_host):
                    continue
                key = _crawl_key(cleaned)
                if key in visited:
                    continue
                if not _link_is_relevant(cleaned, link.anchor_text):
                    continue
                visited.add(key)
                queue.append((cleaned, depth + 1))

        if cancel_check is not None and cancel_check():
            cancelled = True

        identity_input = IdentityInput(
            company_name=target.company_name,
            company_domain=target.company_domain or domain,
            titles=titles,
            headings=headings,
            text="\n".join(identity_parts),
            registration_numbers=[
                number
                for number in (target.registration_number, target.tax_number)
                if number
            ],
        )
        evidence = evaluate_identity(identity_input)
        if not evidence.matched and not cancelled:
            add_warning(
                "Website content does not clearly match the company name; extracted contacts need review."
            )

        return CrawlResult(
            start_url=start,
            final_url=final_url,
            website_domain=domain,
            pages_fetched=pages_fetched,
            pages=pages,
            emails=list(emails.values()),
            phones=list(phones.values()),
            socials=list(socials.values()),
            description=description,
            address=address,
            identity=evidence,
            warnings=warnings,
            cancelled=cancelled,
        )
