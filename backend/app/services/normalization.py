"""Normalization helpers for company names, URLs, emails, phones and addresses."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import phonenumbers
from email_validator import EmailNotValidError, validate_email

_TRANSLIT_TABLE = str.maketrans(
    {
        "đ": "dj",
        "Đ": "Dj",
        "ć": "c",
        "Ć": "C",
        "č": "c",
        "Č": "C",
        "š": "s",
        "Š": "S",
        "ž": "z",
        "Ž": "Z",
    }
)

LEGAL_FORM_TOKENS = {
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
}

# Hosts that many unrelated businesses share; never use them as identity signals.
GENERIC_HOSTS = (
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "tiktok.com",
    "pinterest.com",
    "wixsite.com",
    "blogspot.com",
    "wordpress.com",
    "business.site",
    "webflow.io",
    "squarespace.com",
    "godaddysites.com",
    "google.com",
    "goo.gl",
    "linktr.ee",
    "foursquare.com",
    "tripadvisor.com",
    "booking.com",
)

_EMAIL_SIMPLE_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_WORD_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}


def now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def fold_text(value: str | None) -> str:
    """Lowercase, transliterate Serbian diacritics and strip accents."""
    if not value:
        return ""
    translated = value.translate(_TRANSLIT_TABLE)
    decomposed = unicodedata.normalize("NFKD", translated)
    return decomposed.encode("ascii", "ignore").decode("ascii").lower()


def fold_keep_unicode(value: str | None) -> str:
    """Lowercase and strip accents that NFKD can decompose (keeps Serbian đ)."""
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", value)
    return decomposed.encode("ascii", "ignore").decode("ascii").lower()


def clean_text(value: object, *, max_length: int | None = None, multiline: bool = False) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    if multiline:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()
    else:
        text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return None
    if max_length is not None and len(text) > max_length:
        text = text[:max_length].rstrip()
    return text


def normalize_company_name(name: str | None) -> str:
    folded = fold_text(clean_text(name) or "")
    folded = folded.replace("&", " and ")
    # Expand dotted legal forms ("d.o.o.", "a.d.", "o.a.d.") to plain tokens.
    folded = re.sub(r"\bo\.?\s*a\.?\s*d\.?", " oad ", folded)
    folded = re.sub(r"\bd\.?\s*o\.?\s*o\.?", " doo ", folded)
    folded = re.sub(r"\ba\.?\s*d\.?", " ad ", folded)
    tokens = re.findall(r"[a-z0-9]+", folded)
    while len(tokens) > 1 and tokens[-1] in LEGAL_FORM_TOKENS:
        tokens.pop()
    return " ".join(tokens)


def normalize_website(value: str | None) -> str | None:
    if not value:
        return None
    raw = str(value).strip().strip("\"'<>()[]")
    if not raw:
        return None
    if raw.startswith("//"):
        raw = "https:" + raw
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or not re.match(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$", host):
        return None
    if "." not in host:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parts.path or ""
    if path == "/":
        path = ""
    else:
        path = path.rstrip("/")
    query_pairs = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=False)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
    ]
    query = urlencode(query_pairs)
    return urlunsplit((scheme, netloc, path, query, ""))


def extract_domain(website: str | None) -> str | None:
    normalized = normalize_website(website)
    if not normalized:
        return None
    host = urlsplit(normalized).hostname
    if not host:
        return None
    host = host.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def is_generic_host(domain: str | None) -> bool:
    if not domain:
        return True
    host = domain.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return any(host == suffix or host.endswith("." + suffix) for suffix in GENERIC_HOSTS)


def normalize_email(value: str | None) -> str | None:
    if not value:
        return None
    raw = clean_text(value, max_length=320) or ""
    if raw.lower().startswith("mailto:"):
        raw = raw[7:].split("?", 1)[0]
    raw = unquote(raw).strip(" .;:,<>()[]{}\"'")
    if not raw or len(raw) > 254:
        return None
    if raw.count("@") != 1:
        return None
    local, _, domain = raw.partition("@")
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return None
    if not _EMAIL_SIMPLE_RE.match(raw):
        return None
    try:
        info = validate_email(raw, check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        return None
    normalized = info.normalized.lower()
    return normalized


def normalize_phone(value: str | None, default_region: str = "RS") -> str | None:
    if not value:
        return None
    raw = clean_text(value) or ""
    if raw.lower().startswith("tel:"):
        raw = unquote(raw[4:])
    raw = raw.strip(" .;,()")
    if not raw:
        return None
    candidate = raw.replace("(0)", "").replace("/", " ")
    # Drop common labels such as "Tel:" / "Phone:".
    candidate = re.sub(r"^(?:tel|phone|mob|mobile|fax)\.?\s*[:\-]?\s*", "", candidate, flags=re.IGNORECASE)
    digits = re.sub(r"\D", "", candidate)
    if len(digits) < 6:
        return None
    try:
        parsed = phonenumbers.parse(candidate, default_region)
        if phonenumbers.is_possible_number(parsed) and (
            phonenumbers.is_valid_number(parsed) or 8 <= len(digits) <= 15
        ):
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    if candidate.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if 8 <= len(digits) <= 15:
        return digits
    return None


def normalize_registration_number(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits if len(digits) >= 5 else None


def normalize_tax_number(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits if len(digits) >= 5 else (clean_text(value, max_length=64) or None)


def normalize_address(value: str | None) -> str:
    folded = fold_text(clean_text(value) or "")
    folded = re.sub(r"[^a-z0-9]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def addresses_similar(first: str | None, second: str | None) -> bool:
    a = normalize_address(first)
    b = normalize_address(second)
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) >= 12 and (a in b or b in a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.82


def normalize_contact(contact_type: str, value: str | None) -> tuple[str, str] | None:
    """Return (display_value, normalized_value) for a contact type, or None if invalid."""
    kind = (contact_type or "").lower()
    if kind == "email":
        normalized = normalize_email(value)
        return (normalized, normalized) if normalized else None
    if kind == "phone":
        normalized = normalize_phone(value)
        return (normalized, normalized) if normalized else None
    if kind == "website":
        normalized = normalize_website(value)
        return (normalized, normalized) if normalized else None
    if kind in {"linkedin", "facebook", "instagram", "other"}:
        display = clean_text(value, max_length=1000)
        if not display:
            return None
        normalized = clean_text(fold_text(display), max_length=1000) or display.lower()
        return (display, normalized)
    return None


def word_pattern(keyword: str) -> re.Pattern[str]:
    pattern = _WORD_BOUNDARY_CACHE.get(keyword)
    if pattern is None:
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])")
        _WORD_BOUNDARY_CACHE[keyword] = pattern
    return pattern


def contains_keyword(folded_text: str, keyword: str) -> bool:
    if " " in keyword:
        return keyword in folded_text
    return bool(word_pattern(keyword).search(folded_text))
