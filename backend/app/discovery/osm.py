"""OpenStreetMap discovery adapter backed by the public Overpass API.

Builds a category-targeted Overpass QL query for the selected target area,
fetches JSON through :class:`PoliteJsonClient` and maps OSM elements to
normalized :class:`DiscoveredRecord` objects. HTML/XML error pages are never
parsed as JSON.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.config import Settings, get_settings
from app.discovery.base import (
    AdapterError,
    AdapterFetchError,
    AdapterMetadata,
    AdapterResult,
    DiscoveredContact,
    DiscoveredRecord,
    DiscoveryRequest,
    SourceAdapter,
)
from app.discovery.fetching import PoliteJsonClient
from app.models.enums import ContactType, LocationAccuracy, SourceType
from app.services.normalization import clean_text, normalize_website

OSM_ELEMENT_TYPES = {"node", "way", "relation"}
OSM_API_BASE = "https://www.openstreetmap.org"

# Category-specific tag selectors. Each entry is (OSM key, value regex).
IT_SELECTORS: tuple[tuple[str, str], ...] = (
    ("office", "it|software|web_design|telecommunication|telecommunications|hosting|data_processing|computer"),
    ("craft", "software|it|electronics|telecommunication"),
    ("shop", "computer|electronics"),
)
LOGISTICS_SELECTORS: tuple[tuple[str, str], ...] = (
    ("office", "logistics|transport|moving_company|freight_forwarding|shipping|courier|warehouse"),
    ("industrial", "logistics|warehouse|transport"),
    ("building", "warehouse"),
)

_EMAIL_SPLIT_RE = re.compile(r"[;,\s]+")
_PHONE_SPLIT_RE = re.compile(r"\s*;\s*")


def build_overpass_query(
    bbox: tuple[float, float, float, float],
    categories: tuple[str, ...] | list[str],
    *,
    timeout_seconds: float = 90.0,
) -> str:
    """Build a read-only ``out center tags`` Overpass QL query for the bbox."""
    south, west, north, east = bbox
    bbox_text = f"{south:.6f},{west:.6f},{north:.6f},{east:.6f}"
    selectors: list[tuple[str, str]] = []
    if "it" in categories:
        selectors.extend(IT_SELECTORS)
    if "logistics" in categories:
        selectors.extend(LOGISTICS_SELECTORS)
    if not selectors:
        raise AdapterError(
            "No OpenStreetMap tag selectors match the selected categories",
            code="unsupported_categories",
        )
    timeout = max(5, int(round(timeout_seconds)))
    lines = [
        f'  nwr["{key}"~"^({pattern})$"]["name"]({bbox_text});' for key, pattern in selectors
    ]
    body = "\n".join(lines)
    return f"[out:json][timeout:{timeout}];\n(\n{body}\n);\nout center tags;"


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _element_coordinates(element: dict[str, Any]) -> tuple[float, float] | None:
    element_type = element.get("type")
    if element_type == "node":
        lat = _to_float(element.get("lat"))
        lon = _to_float(element.get("lon"))
    else:
        center = element.get("center")
        if not isinstance(center, dict):
            return None
        lat = _to_float(center.get("lat"))
        lon = _to_float(center.get("lon"))
    if lat is None or lon is None:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def _clean_tags(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    tags: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(key, str) and isinstance(value, (str, int, float)) and not isinstance(value, bool):
            text = str(value).strip()
            if key and text:
                tags[key] = text
    return tags


def _first_text(tags: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        value = clean_text(tags.get(key))
        if value:
            return value
    return None


def _build_address(tags: dict[str, str], city: str) -> str | None:
    street = clean_text(tags.get("addr:street"))
    number = clean_text(tags.get("addr:housenumber"))
    place = clean_text(tags.get("addr:place"))
    street_line = " ".join(part for part in (street or place, number) if part)
    if street_line:
        locality_city = clean_text(tags.get("addr:city")) or city
        postcode = clean_text(tags.get("addr:postcode"))
        locality = " ".join(part for part in (postcode, locality_city) if part)
        address = clean_text(f"{street_line}, {locality}" if locality else street_line, max_length=1000)
        if address:
            return address
    return clean_text(tags.get("addr:full"), max_length=1000)


def _split_values(value: str | None, pattern: re.Pattern[str]) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in pattern.split(value) if part and part.strip()]


def parse_overpass_payload(
    data: Any,
    *,
    request: DiscoveryRequest,
    fetch_warnings: list[str] | None = None,
) -> AdapterResult:
    """Convert an Overpass JSON payload into normalized discovery records."""
    if not isinstance(data, dict):
        raise AdapterFetchError(
            "Overpass response was not a JSON object",
            code="source_invalid_payload",
        )
    elements = data.get("elements")
    remark = data.get("remark")
    remark_text = clean_text(str(remark), max_length=500) if remark else None
    if not isinstance(elements, list):
        detail = f" Overpass remark: {remark_text}" if remark_text else ""
        raise AdapterFetchError(
            f"Overpass response did not contain an 'elements' list.{detail}".strip(),
            code="source_invalid_payload",
        )
    if remark_text and not elements:
        raise AdapterFetchError(
            f"Overpass reported a query error: {remark_text}",
            code="source_query_failed",
        )

    warnings: list[str] = list(fetch_warnings or [])
    if remark_text and elements:
        warnings.append(
            f"Overpass response included a remark (results may be incomplete): {remark_text}"
        )

    records: list[DiscoveredRecord] = []
    ignored = 0
    for item in elements:
        if not isinstance(item, dict):
            ignored += 1
            continue
        element_type = item.get("type")
        element_id = item.get("id")
        if element_type not in OSM_ELEMENT_TYPES or not isinstance(element_id, (int, str)) or isinstance(element_id, bool):
            ignored += 1
            continue
        tags = _clean_tags(item.get("tags"))
        name = clean_text(tags.get("name"), max_length=500)
        coords = _element_coordinates(item)
        if not name or coords is None:
            ignored += 1
            continue
        lat, lon = coords
        source_record_id = f"{element_type}/{element_id}"
        source_url = f"{OSM_API_BASE}/{element_type}/{element_id}"
        city = clean_text(tags.get("addr:city"), max_length=200) or request.target_city
        address = _build_address(tags, city)

        description = clean_text(
            _first_text(tags, "description", "description:sr", "description:sr-Latn", "description:en"),
            max_length=10000,
            multiline=True,
        )

        website: str | None = None
        raw_website = _first_text(tags, "website", "contact:website", "url")
        if raw_website:
            website = normalize_website(raw_website)
            if website is None:
                warnings.append(
                    f"Ignored invalid website value on OSM element {source_record_id}"
                )

        contacts: list[DiscoveredContact] = []
        seen_contacts: set[tuple[str, str]] = set()

        def add_contact(contact_type: str, raw_value: str | None) -> None:
            value = clean_text(raw_value, max_length=1000)
            if not value:
                return
            key = (contact_type, value)
            if key in seen_contacts:
                return
            seen_contacts.add(key)
            contacts.append(
                DiscoveredContact(contact_type=contact_type, value=value, source_url=source_url)
            )

        email_values: list[str] = []
        for tag_name in ("email", "contact:email"):
            email_values.extend(_split_values(tags.get(tag_name), _EMAIL_SPLIT_RE))
        for email_value in email_values:
            add_contact(ContactType.EMAIL.value, email_value)

        for tag_name in ("phone", "contact:phone", "contact:mobile", "mobile"):
            for phone_value in _split_values(tags.get(tag_name), _PHONE_SPLIT_RE):
                add_contact(ContactType.PHONE.value, phone_value)

        for contact_type, tag_names in (
            (ContactType.FACEBOOK.value, ("contact:facebook", "facebook")),
            (ContactType.INSTAGRAM.value, ("contact:instagram", "instagram")),
            (ContactType.LINKEDIN.value, ("contact:linkedin", "linkedin")),
        ):
            for tag_name in tag_names:
                add_contact(contact_type, tags.get(tag_name))

        registration_number = _first_text(tags, "ref:rs:maticni_broj")
        tax_number = _first_text(tags, "ref:rs:pib")

        records.append(
            DiscoveredRecord(
                name=name,
                description=description,
                website=website,
                address=address,
                city=city,
                registration_number=registration_number,
                tax_number=tax_number,
                latitude=lat,
                longitude=lon,
                location_accuracy=LocationAccuracy.BUILDING.value,
                source_record_id=source_record_id,
                source_url=source_url,
                tags=tags,
                contacts=contacts,
                raw_data={
                    "adapter": OSM_ADAPTER_ID,
                    "osm_type": element_type,
                    "osm_id": element_id,
                    "tags": tags,
                },
            )
        )

    if ignored:
        warnings.append(
            f"Skipped {ignored} OpenStreetMap element(s) without a usable name, type/id or coordinates."
        )
    return AdapterResult(records=records, ignored_count=ignored, warnings=warnings)


OSM_ADAPTER_ID = "openstreetmap"
OSM_SOURCE_NAME = "OpenStreetMap"
OSM_SOURCE_TYPE = SourceType.OSM.value


class OverpassAdapter(SourceAdapter):
    """Discover IT and Logistics businesses mapped in OpenStreetMap."""

    adapter_id = OSM_ADAPTER_ID
    source_name = OSM_SOURCE_NAME
    source_type = OSM_SOURCE_TYPE

    def is_available(self, settings: Settings) -> bool:
        return bool(settings.overpass_endpoint_list)

    def availability_note(self, settings: Settings) -> str | None:
        if not settings.overpass_endpoint_list:
            return "No Overpass API endpoints are configured (OVERPASS_ENDPOINTS)."
        return None

    def metadata(self, settings: Settings) -> AdapterMetadata:
        endpoint_count = len(settings.overpass_endpoint_list)
        attempts = max(1, settings.overpass_max_retries + 1)
        return AdapterMetadata(
            adapter_id=self.adapter_id,
            source_name=self.source_name,
            display_name="OpenStreetMap (Overpass API)",
            source_type=self.source_type,
            description=(
                "Finds IT and transportation/logistics businesses mapped in OpenStreetMap "
                "inside the target area using category-specific tags and the public Overpass API."
            ),
            what_collected=(
                "Business name, OSM category tags, description, address tags, website, "
                "public email addresses, phone numbers, social profile links and coordinates "
                "when present on the mapped feature."
            ),
            origin=(
                "OpenStreetMap community-maintained public map data queried through "
                "configurable Overpass API mirrors."
            ),
            access_requirements=(
                "No API key or paid plan. Uses public Overpass API endpoints with polite "
                "pacing, timeouts, retries and endpoint rotation."
            ),
            limitations=(
                "Coverage and detail depend on volunteer mapping. Coordinates are the mapped "
                "building/POI position. Contact values are shown as mapped by contributors "
                "and are not independently verified by this application."
            ),
            rate_limits=(
                f"One sequential query per run; minimum interval {settings.overpass_min_interval_seconds:g}s; "
                f"timeout {settings.overpass_timeout_seconds:g}s; up to {attempts} attempt(s) "
                f"rotating over {endpoint_count} endpoint(s); max response "
                f"{settings.overpass_max_response_bytes / 1_000_000:g} MB."
            ),
            source_url=OSM_API_BASE,
            terms_url="https://www.openstreetmap.org/copyright",
            is_available=self.is_available(settings),
            availability_note=self.availability_note(settings),
        )

    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        settings = get_settings()
        if not self.is_available(settings):
            raise AdapterError(
                self.availability_note(settings) or "OpenStreetMap adapter is unavailable",
                code="source_unavailable",
            )
        endpoints = settings.overpass_endpoint_list
        bbox = request.bbox or settings.city_bbox
        query = build_overpass_query(
            bbox,
            request.categories,
            timeout_seconds=settings.overpass_timeout_seconds,
        )
        client = PoliteJsonClient(
            endpoints=endpoints,
            timeout_seconds=settings.overpass_timeout_seconds,
            max_retries=settings.overpass_max_retries,
            backoff_seconds=settings.overpass_retry_backoff_seconds,
            min_interval_seconds=settings.overpass_min_interval_seconds,
            max_response_bytes=settings.overpass_max_response_bytes,
            user_agent=settings.http_user_agent,
        )
        result = client.post_form_json({"data": query})
        return parse_overpass_payload(
            result.data,
            request=request,
            fetch_warnings=result.warnings,
        )
