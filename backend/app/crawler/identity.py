"""Website identity matching and social profile link parsing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote, urlsplit

from app.services.normalization import fold_text, normalize_company_name

# Hosts that represent social networks / link hubs rather than an official site.
SOCIAL_PLATFORM_HOSTS = (
    "facebook.com",
    "fb.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "tiktok.com",
    "pinterest.com",
    "threads.net",
)

# Additional hosts that are never crawled as an official company website.
NON_CRAWLABLE_HOSTS = SOCIAL_PLATFORM_HOSTS + (
    "linktr.ee",
    "goo.gl",
    "google.com",
    "business.google.com",
    "foursquare.com",
    "tripadvisor.com",
    "booking.com",
)

STOP_TOKENS = {
    "doo",
    "ad",
    "oad",
    "ltd",
    "limited",
    "llc",
    "inc",
    "incorporated",
    "gmbh",
    "srl",
    "plc",
    "corp",
    "corporation",
    "co",
    "kd",
    "kg",
    "ag",
    "sa",
    "sas",
    "bv",
    "nv",
    "oy",
    "ab",
    "aps",
    "spa",
    "pib",
    "the",
    "and",
    "for",
    "of",
    "with",
    "company",
    "group",
    "holding",
}

_SECOND_LEVEL_SUFFIXES = {"co", "com", "org", "net", "gov", "edu", "ac", "in"}

_FACEBOOK_RESERVED = {
    "sharer",
    "share",
    "sharer.php",
    "share.php",
    "dialog",
    "plugins",
    "login",
    "login.php",
    "groups",
    "events",
    "watch",
    "marketplace",
    "hashtag",
    "p",
    "photo",
    "photos",
    "story.php",
    "permalink.php",
    "profile.php",
    "people",
    "help",
    "policies",
    "settings",
    "messages",
    "notifications",
    "gaming",
    "reel",
    "reels",
    "video",
    "videos",
    "ads",
    "business",
    "developers",
}

_INSTAGRAM_RESERVED = {
    "p",
    "reel",
    "reels",
    "tv",
    "stories",
    "explore",
    "accounts",
    "direct",
    "about",
    "legal",
    "privacy",
    "terms",
    "developer",
    "developers",
    "challenge",
    "emails",
    "session",
    "graphql",
    "api",
}

_LINKEDIN_RESERVED = {"jobs", "feed", "login", "signup", "help", "legal", "pulse", "school", "in"}

_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,100}$")


def normalize_host(host: str | None) -> str:
    value = (host or "").strip().lower().rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    return value


def _host_matches(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == suffix or host.endswith("." + suffix) for suffix in suffixes)


def is_social_platform_host(host: str | None) -> bool:
    return _host_matches(normalize_host(host), SOCIAL_PLATFORM_HOSTS)


def is_non_crawlable_host(host: str | None) -> bool:
    return _host_matches(normalize_host(host), NON_CRAWLABLE_HOSTS)


def domain_tokens(domain: str | None) -> list[str]:
    """Split a domain into distinctive alphanumeric tokens (without TLD)."""
    if not domain:
        return []
    host = normalize_host(domain.split("/", 1)[0].split(":", 1)[0])
    labels = [label for label in host.split(".") if label]
    if len(labels) <= 1:
        return []
    labels = labels[:-1]
    if len(labels) >= 2 and labels[-1] in _SECOND_LEVEL_SUFFIXES:
        labels = labels[:-1]
    tokens: list[str] = []
    for label in labels:
        for token in re.findall(r"[a-z0-9]+", fold_text(label)):
            if len(token) >= 2 and token not in STOP_TOKENS and token not in tokens:
                tokens.append(token)
    return tokens


def company_name_tokens(name: str | None) -> list[str]:
    normalized = normalize_company_name(name)
    tokens: list[str] = []
    for token in normalized.split():
        if len(token) >= 2 and token not in STOP_TOKENS and token not in tokens:
            tokens.append(token)
    return tokens


def _word_re(token: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])")


def _matched_tokens(text: str, tokens: list[str], compact: str) -> list[str]:
    if not text:
        return []
    matched = [token for token in tokens if _word_re(token).search(text)]
    if len(matched) < len(tokens) and len(compact) >= 5 and _word_re(compact).search(text):
        return list(tokens)
    return matched


@dataclass(frozen=True)
class SocialLink:
    contact_type: str
    url: str
    slug: str


def parse_social_url(raw: str) -> SocialLink | None:
    """Normalize LinkedIn company / Facebook / Instagram profile links only."""
    value = (raw or "").strip().strip("\"'<>()[]")
    if not value:
        return None
    lowered = value.lower()
    if lowered.startswith("//"):
        value = "https:" + value
    elif "://" not in value:
        if any(
            lowered.startswith(f"{suffix}/") or lowered.startswith(f"www.{suffix}/")
            for suffix in ("linkedin.com", "facebook.com", "fb.com", "instagram.com")
        ):
            value = "https://" + value
        else:
            return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return None
    segments = [segment for segment in parts.path.split("/") if segment]
    if not segments:
        return None

    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        if len(segments) < 2 or segments[0].lower() != "company":
            return None
        slug = unquote(segments[1]).strip()
        if not _SLUG_RE.match(slug) or slug.lower() in _LINKEDIN_RESERVED:
            return None
        return SocialLink(
            contact_type="linkedin",
            url=f"https://www.linkedin.com/company/{slug}",
            slug=slug,
        )

    if host in {"facebook.com", "m.facebook.com", "fb.com", "m.fb.com", "web.facebook.com"}:
        first = segments[0].lower()
        if first == "pages" and len(segments) >= 2:
            slug = unquote(segments[1]).strip()
        elif first in _FACEBOOK_RESERVED:
            return None
        else:
            slug = unquote(segments[0]).strip()
        if not _SLUG_RE.match(slug):
            return None
        return SocialLink(
            contact_type="facebook",
            url=f"https://www.facebook.com/{slug}",
            slug=slug,
        )

    if host == "instagram.com" or host.endswith(".instagram.com"):
        first = segments[0].lower()
        if first in _INSTAGRAM_RESERVED:
            return None
        slug = unquote(segments[0]).strip()
        if not _SLUG_RE.match(slug):
            return None
        return SocialLink(
            contact_type="instagram",
            url=f"https://www.instagram.com/{slug}",
            slug=slug,
        )

    return None


def social_slug(url: str) -> str | None:
    link = parse_social_url(url)
    return link.slug if link is not None else None


def social_matches_company(
    contact_type: str,
    url: str,
    anchor_text: str | None,
    company_name: str | None,
    company_domain: str | None,
) -> bool:
    """Return True when the profile slug or anchor text clearly references the company."""
    link = parse_social_url(url)
    slug = link.slug if link is not None else ""
    if link is not None and link.contact_type != contact_type:
        return False
    company_tokens = company_name_tokens(company_name)
    d_tokens = domain_tokens(company_domain)
    distinctive = {
        token
        for token in [*company_tokens, *d_tokens]
        if len(token) >= 3 and token not in STOP_TOKENS
    }
    if not distinctive:
        return False

    slug_tokens = [token for token in re.findall(r"[a-z0-9]+", fold_text(slug)) if token]
    anchor_tokens = [
        token for token in re.findall(r"[a-z0-9]+", fold_text(anchor_text or "")) if token
    ]
    if set(slug_tokens) & distinctive or set(anchor_tokens) & distinctive:
        return True

    compacts: list[str] = []
    if company_tokens:
        compacts.append("".join(company_tokens))
    if d_tokens:
        compacts.append("".join(d_tokens))
    slug_compact = "".join(slug_tokens)
    if len(slug_compact) >= 5:
        for compact in compacts:
            if len(compact) >= 4 and (compact in slug_compact or slug_compact in compact):
                return True

    folded_anchor = fold_text(anchor_text or "")
    if folded_anchor:
        if len(slug_compact) >= 4 and _word_re(slug_compact).search(folded_anchor):
            return True
        for compact in compacts:
            if len(compact) >= 5 and compact in folded_anchor.replace(" ", ""):
                return True
    return False


@dataclass
class IdentityInput:
    company_name: str
    company_domain: str | None
    titles: list[str] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    text: str = ""
    registration_numbers: list[str] = field(default_factory=list)


@dataclass
class IdentityEvidence:
    matched: bool
    score: float
    company_tokens: list[str]
    domain_tokens: list[str]
    title_match: bool
    body_match_count: int
    required_body_matches: int
    domain_match: bool
    registry_match: bool
    matched_tokens: list[str]
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "score": self.score,
            "company_tokens": self.company_tokens,
            "domain_tokens": self.domain_tokens,
            "title_match": self.title_match,
            "body_match_count": self.body_match_count,
            "required_body_matches": self.required_body_matches,
            "domain_match": self.domain_match,
            "registry_match": self.registry_match,
            "matched_tokens": self.matched_tokens,
            "notes": self.notes,
        }


def evaluate_identity(data: IdentityInput) -> IdentityEvidence:
    """Compare company name/domain/registry data with crawled page content."""
    name_tokens = company_name_tokens(data.company_name)
    d_tokens = domain_tokens(data.company_domain)
    tokens = name_tokens or d_tokens
    if not tokens:
        return IdentityEvidence(
            matched=False,
            score=0.0,
            company_tokens=name_tokens,
            domain_tokens=d_tokens,
            title_match=False,
            body_match_count=0,
            required_body_matches=0,
            domain_match=False,
            registry_match=False,
            matched_tokens=[],
            notes=["Company name has no distinctive tokens to compare with the website."],
        )

    compact_name = "".join(name_tokens)
    title_text = fold_text(" ".join([*data.titles, *data.headings]))
    body_text = fold_text(data.text)
    title_matched = _matched_tokens(title_text, tokens, compact_name)
    body_matched = _matched_tokens(body_text, tokens, compact_name)
    title_match = bool(title_matched)
    body_match_count = len(body_matched)
    required = min(2, len(tokens))
    text_match = body_match_count >= required or (not name_tokens and title_match)
    matched_tokens = list(dict.fromkeys([*title_matched, *body_matched]))

    distinctive_domain = {token for token in d_tokens if len(token) >= 2 and token not in STOP_TOKENS}
    distinctive_name = {token for token in tokens if len(token) >= 2 and token not in STOP_TOKENS}
    domain_match = bool(distinctive_domain & distinctive_name)
    compact_domain = "".join(d_tokens)
    if not domain_match and len(compact_name) >= 4 and len(compact_domain) >= 4:
        domain_match = compact_name in compact_domain or compact_domain in compact_name
    if not name_tokens and d_tokens:
        domain_match = True

    digits_text = re.sub(r"\D", "", body_text)
    registry_match = False
    registry_numbers = [
        re.sub(r"\D", "", str(number))
        for number in data.registration_numbers
        if number
    ]
    for number in registry_numbers:
        if len(number) >= 5 and number in digits_text:
            registry_match = True
            break

    if registry_match:
        matched = True
    elif title_match and (domain_match or text_match):
        matched = True
    elif domain_match and text_match:
        matched = True
    else:
        matched = False

    body_fraction = body_match_count / max(1, len(tokens))
    score = (
        0.35 * (1.0 if title_match else 0.0)
        + 0.20 * (1.0 if domain_match else 0.0)
        + 0.30 * min(1.0, body_fraction)
        + 0.15 * (1.0 if registry_match else 0.0)
    )
    score = round(max(0.0, min(1.0, score)), 2)

    notes: list[str] = []
    if matched:
        notes.append("Website content matches the company name or registration details.")
    else:
        notes.append(
            "Website content does not clearly match the company name or registration details."
        )

    return IdentityEvidence(
        matched=matched,
        score=score,
        company_tokens=name_tokens,
        domain_tokens=d_tokens,
        title_match=title_match,
        body_match_count=body_match_count,
        required_body_matches=required,
        domain_match=domain_match,
        registry_match=registry_match,
        matched_tokens=matched_tokens,
        notes=notes,
    )
