"""HTML contact extraction for official company websites.

Extracts only contact details a company publishes itself: emails from visible
text and ``mailto:`` links, phones from visible text and ``tel:`` links, and
company-profile links on LinkedIn, Facebook and Instagram. The original
displayed phone value is preserved while the normalized E.164 value is stored
separately by the caller.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import phonenumbers
from bs4 import BeautifulSoup

from app.crawler.identity import SocialLink, parse_social_url
from app.services.normalization import (
    clean_text,
    fold_text,
    normalize_email,
    normalize_phone,
)

MAX_EMAILS_PER_PAGE = 25
MAX_PHONES_PER_PAGE = 25
MAX_SOCIALS_PER_PAGE = 15
MAX_LINKS_PER_PAGE = 250
MAX_IDENTITY_TEXT = 20_000

_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])"
    r"([A-Za-z0-9._%+\-]+@[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)+)"
)
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
_ASSET_EXTENSION_RE = re.compile(
    r"\.(?:pdf|docx?|xlsx?|pptx?|odt|ods|zip|rar|7z|gz|tar|jpe?g|png|gif|webp|svg|ico|bmp|tiff?|"
    r"mp3|mp4|m4a|avi|mov|wmv|webm|css|js|mjs|json|xml|rss|woff2?|ttf|eot|exe|dmg|apk)$",
    re.IGNORECASE,
)
_NOISE_EMAIL_DOMAINS = {
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
    "yourdomain.com",
    "domain.com",
    "email.com",
    "example.com",
    "example.org",
    "example.net",
}
_NOISE_EMAIL_FILE_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".css",
    ".js",
)
_FAX_RE = re.compile(r"\b(?:fax|faks|telefaks)\b")


@dataclass(frozen=True)
class ExtractedContact:
    contact_type: str
    value: str
    normalized_value: str
    source_url: str


@dataclass(frozen=True)
class ExtractedSocial:
    contact_type: str
    url: str
    slug: str
    source_url: str
    anchor_text: str | None = None


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    anchor_text: str | None = None


@dataclass
class ExtractedPage:
    url: str
    title: str | None = None
    site_name: str | None = None
    headings: list[str] = field(default_factory=list)
    description: str | None = None
    address: str | None = None
    emails: list[ExtractedContact] = field(default_factory=list)
    phones: list[ExtractedContact] = field(default_factory=list)
    socials: list[ExtractedSocial] = field(default_factory=list)
    links: list[ExtractedLink] = field(default_factory=list)
    identity_text: str = ""


def _clean_visible(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _meta_content(soup: BeautifulSoup) -> tuple[str | None, str | None]:
    description: str | None = None
    site_name: str | None = None
    for meta in soup.find_all("meta"):
        key = str(meta.get("name") or meta.get("property") or "").strip().lower()
        content = clean_text(meta.get("content"), max_length=1000)
        if not content:
            continue
        if description is None and key in {
            "description",
            "og:description",
            "twitter:description",
        }:
            description = content
        if site_name is None and key in {"og:site_name", "application-name"}:
            site_name = content
    return description, site_name


def _clean_address(text: str | None) -> str | None:
    if not text:
        return None
    lines = [clean_text(line, max_length=200) for line in re.split(r"[\r\n]+", text)]
    good: list[str] = []
    for line in lines:
        if not line:
            continue
        lowered = line.lower()
        if "@" in line:
            continue
        if lowered.startswith(("tel", "phone", "fax", "mob", "email", "e-mail", "kontakt telefon")):
            continue
        if not re.search(r"[A-Za-z\u00C0-\u024F]", line):
            continue
        if not any(ch.isdigit() for ch in line):
            continue
        if len(line) < 4:
            continue
        good.append(line)
        if len(good) >= 2:
            break
    if not good:
        return None
    return clean_text(", ".join(good), max_length=300)


def _extract_address(soup: BeautifulSoup) -> str | None:
    for tag in soup.find_all("address"):
        candidate = _clean_address(tag.get_text("\n", strip=True))
        if candidate:
            return candidate
    for attrs in (
        {"itemprop": "streetAddress"},
        {"itemprop": "address"},
    ):
        for tag in soup.find_all(attrs=attrs):
            candidate = _clean_address(tag.get_text("\n", strip=True))
            if candidate:
                return candidate
    return None


def _email_noise(normalized: str) -> bool:
    _, _, domain = normalized.partition("@")
    if domain in _NOISE_EMAIL_DOMAINS:
        return True
    if domain.endswith(_NOISE_EMAIL_FILE_SUFFIXES):
        return True
    if normalized.startswith("u003"):
        return True
    return False


def _add_email(
    candidate: str | None,
    *,
    source_url: str,
    emails: list[ExtractedContact],
    seen: set[str],
) -> None:
    if len(emails) >= MAX_EMAILS_PER_PAGE:
        return
    normalized = normalize_email(candidate)
    if not normalized or normalized in seen or _email_noise(normalized):
        return
    seen.add(normalized)
    emails.append(
        ExtractedContact(
            contact_type="email",
            value=normalized,
            normalized_value=normalized,
            source_url=source_url,
        )
    )


def _add_phone(
    *,
    display: str | None,
    normalized_input: str | None,
    source_url: str,
    region: str,
    phones: list[ExtractedContact],
    seen: set[str],
) -> None:
    if len(phones) >= MAX_PHONES_PER_PAGE:
        return
    normalized = normalize_phone(normalized_input or display, default_region=region)
    if not normalized:
        return
    if normalized in seen:
        return
    seen.add(normalized)
    cleaned_display = clean_text(display, max_length=64) or normalized
    phones.append(
        ExtractedContact(
            contact_type="phone",
            value=cleaned_display,
            normalized_value=normalized,
            source_url=source_url,
        )
    )


def _add_social(
    link: SocialLink,
    anchor_text: str | None,
    *,
    source_url: str,
    socials: list[ExtractedSocial],
    seen: set[str],
) -> None:
    if len(socials) >= MAX_SOCIALS_PER_PAGE:
        return
    if link.url in seen:
        return
    seen.add(link.url)
    socials.append(
        ExtractedSocial(
            contact_type=link.contact_type,
            url=link.url,
            slug=link.slug,
            source_url=source_url,
            anchor_text=anchor_text,
        )
    )


def _clean_link_url(base_url: str, href: str) -> str | None:
    raw = href.strip()
    if not raw or raw.startswith("#"):
        return None
    lowered = raw.lower()
    if lowered.startswith(
        ("mailto:", "tel:", "javascript:", "data:", "sms:", "whatsapp:", "viber:", "skype:")
    ):
        return None
    if any(ch.isspace() for ch in raw):
        raw = raw.replace(" ", "%20")
    try:
        absolute = urljoin(base_url, raw)
        parts = urlsplit(absolute)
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
    path = parts.path or "/"
    if _ASSET_EXTENSION_RE.search(path):
        return None
    netloc = host
    try:
        port = parts.port
    except ValueError:
        return None
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    url = urlunsplit((scheme, netloc, path, parts.query, ""))
    if len(url) > 1500:
        return None
    return url


def extract_page(html: str, *, page_url: str, region: str = "RS") -> ExtractedPage:
    """Parse one HTML page and return extracted contacts, links and identity text."""
    soup = BeautifulSoup(html or "", "html.parser")

    title: str | None = None
    if soup.title is not None:
        title = clean_text(soup.title.get_text(" ", strip=True), max_length=300)
    meta_description, site_name = _meta_content(soup)
    headings: list[str] = []
    for tag in soup.find_all("h1"):
        heading = clean_text(tag.get_text(" ", strip=True), max_length=200)
        if heading and heading not in headings:
            headings.append(heading)
        if len(headings) >= 3:
            break
    address = _extract_address(soup)

    emails: list[ExtractedContact] = []
    seen_emails: set[str] = set()
    phones: list[ExtractedContact] = []
    seen_phones: set[str] = set()
    socials: list[ExtractedSocial] = []
    seen_socials: set[str] = set()
    links: list[ExtractedLink] = []
    seen_links: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href:
            continue
        lowered = raw_href.lower()
        anchor_text = clean_text(anchor.get_text(" ", strip=True), max_length=200)
        if lowered.startswith("mailto:"):
            value = raw_href[7:].split("?", 1)[0].split("#", 1)[0]
            value = unquote(value)
            for part in re.split(r"[,;\s]+", value):
                _add_email(part, source_url=page_url, emails=emails, seen=seen_emails)
            continue
        if lowered.startswith("tel:"):
            value = unquote(raw_href[4:].split("?", 1)[0].split("#", 1)[0]).strip()
            display = None
            if anchor_text and re.search(r"\d", anchor_text) and len(anchor_text) <= 48:
                display = anchor_text
            if display is None:
                display = value
            _add_phone(
                display=display,
                normalized_input=value or display,
                source_url=page_url,
                region=region,
                phones=phones,
                seen=seen_phones,
            )
            continue

        resolved = _clean_link_url(page_url, raw_href)
        if resolved is None:
            continue
        social = parse_social_url(resolved)
        if social is not None:
            _add_social(
                social,
                anchor_text,
                source_url=page_url,
                socials=socials,
                seen=seen_socials,
            )
        if len(links) < MAX_LINKS_PER_PAGE:
            key = resolved.lower()
            if key not in seen_links:
                seen_links.add(key)
                links.append(ExtractedLink(url=resolved, anchor_text=anchor_text))

    # Remove non-visible / noise elements before text-based extraction.
    for tag in soup.find_all(["script", "style", "noscript", "template", "svg", "canvas"]):
        tag.decompose()
    visible = _clean_visible(soup.get_text(" ", strip=True))

    # Emails from visible text.
    email_scan_text = visible[:120_000]
    for match in _EMAIL_RE.finditer(email_scan_text):
        _add_email(
            match.group(1),
            source_url=page_url,
            emails=emails,
            seen=seen_emails,
        )

    # Phones from visible text (valid Serbian/international numbers only).
    phone_scan_text = visible[:80_000]
    try:
        matcher = phonenumbers.PhoneNumberMatcher(
            phone_scan_text,
            region,
            leniency=phonenumbers.Leniency.VALID,
        )
        for number_match in matcher:
            preceding = fold_text(phone_scan_text[max(0, number_match.start - 24) : number_match.start])
            if _FAX_RE.search(preceding):
                continue
            raw_display = clean_text(number_match.raw_string, max_length=64)
            if not raw_display:
                continue
            e164 = phonenumbers.format_number(
                number_match.number, phonenumbers.PhoneNumberFormat.E164
            )
            _add_phone(
                display=raw_display,
                normalized_input=e164,
                source_url=page_url,
                region=region,
                phones=phones,
                seen=seen_phones,
            )
    except Exception:  # noqa: BLE001 - phone parsing must never break extraction
        pass

    # Social links that appear as plain text URLs.
    for match in _URL_RE.finditer(visible[:80_000]):
        candidate = match.group(0).rstrip(".,;:!?)]}\"'")
        social = parse_social_url(candidate)
        if social is not None:
            _add_social(
                social,
                None,
                source_url=page_url,
                socials=socials,
                seen=seen_socials,
            )

    description = meta_description
    if description is None:
        for paragraph in soup.find_all("p"):
            text = clean_text(paragraph.get_text(" ", strip=True), max_length=500)
            if not text or len(text) < 40:
                continue
            lowered = text.lower()
            if "cookie" in lowered or "javascript" in lowered or "enable " in lowered:
                continue
            description = text
            break

    return ExtractedPage(
        url=page_url,
        title=title,
        site_name=site_name,
        headings=headings,
        description=description,
        address=address,
        emails=emails,
        phones=phones,
        socials=socials,
        links=links,
        identity_text=visible[:MAX_IDENTITY_TEXT],
    )
