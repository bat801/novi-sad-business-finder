"""Configurable address geocoding, caching and company location updates.

The initial provider is the public Nominatim instance (OpenStreetMap data,
ODbL). Its usage policy requires an identifying User-Agent, at most one
request per second and no bulk geocoding; requests are paced through a shared
throttle and successful lookups are cached in ``geocoding_cache``.

Geocoded coordinates are never labelled ``exact``: house/building/POI matches
are ``building``, road matches are ``street`` and city/district/postcode-level
matches are ``approximate``. Results without usable precision stay ``unknown``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ConflictError, ValidationError
from app.core.security import UnsafeUrlError, validate_public_url
from app.models import Company, GeocodingCache
from app.models.enums import LocationAccuracy
from app.schemas.company import GeocodeCompanyRequest
from app.services.audit import mark_manual_field, record_history, utcnow
from app.services.geo import (
    assign_district_by_coordinates,
    set_company_location,
    validate_coordinates,
)
from app.services.normalization import clean_text, fold_text
from app.services.quality import refresh_company_quality

JSON_CONTENT_TYPES = ("application/json",)
MAX_RESPONSE_BYTES = 1_000_000
RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}

# Fields that mark a manually corrected location as protected from automatic
# geocoding until the caller explicitly asks to overwrite it.
MANUAL_LOCATION_FIELDS = (
    "location",
    "latitude",
    "longitude",
    "location_accuracy",
    "location_source",
)

POI_CATEGORIES = {
    "building",
    "amenity",
    "shop",
    "office",
    "tourism",
    "leisure",
    "craft",
    "healthcare",
    "historic",
    "man_made",
    "club",
    "sport",
}
STREET_CATEGORIES = {"highway"}
APPROXIMATE_CATEGORIES = {
    "place",
    "boundary",
    "landuse",
    "natural",
    "waterway",
    "railway",
    "aeroway",
    "water",
    "postcode",
}
BUILDING_TYPES = {
    "house",
    "building",
    "apartments",
    "commercial",
    "retail",
    "industrial",
    "warehouse",
    "residential",
    "detached",
    "terrace",
    "dormitory",
    "bungalow",
    "cabin",
    "farm",
    "farm_auxiliary",
    "garage",
    "garages",
    "hotel",
    "office",
    "yes",
}
STREET_TYPES = {
    "road",
    "street",
    "footway",
    "path",
    "pedestrian",
    "service",
    "track",
    "primary",
    "secondary",
    "tertiary",
    "trunk",
    "motorway",
    "unclassified",
    "living_street",
    "cycleway",
    "bridleway",
    "steps",
    "junction",
    "primary_link",
    "secondary_link",
    "tertiary_link",
    "motorway_link",
    "trunk_link",
}
APPROXIMATE_TYPES = {
    "city",
    "town",
    "village",
    "hamlet",
    "suburb",
    "quarter",
    "neighbourhood",
    "city_district",
    "municipality",
    "county",
    "state",
    "country",
    "region",
    "postcode",
    "postal_code",
    "administrative",
    "locality",
    "isolated_dwelling",
    "allotments",
    "farmland",
    "forest",
    "wood",
    "park",
    "grass",
    "meadow",
    "water",
    "river",
    "stream",
    "railway",
    "station",
    "halt",
    "aerodrome",
    "apron",
    "runway",
    "bus_stop",
    "platform",
}


class GeocodingError(AppError):
    """Base error for geocoding failures."""

    status_code = http_status.HTTP_502_BAD_GATEWAY
    code = "geocoding_failed"


class GeocodingUnavailableError(GeocodingError):
    """Provider timed out, was rate-limited or returned a server error."""

    status_code = http_status.HTTP_503_SERVICE_UNAVAILABLE
    code = "geocoder_unavailable"


class GeocodingInvalidResponseError(GeocodingError):
    """Provider response was not usable JSON (for example an HTML error page)."""

    status_code = http_status.HTTP_502_BAD_GATEWAY
    code = "geocoder_invalid_response"


class GeocodingNoResultError(GeocodingError):
    """The provider returned no match for the address."""

    status_code = http_status.HTTP_422_UNPROCESSABLE_ENTITY
    code = "geocoding_no_result"


@dataclass(frozen=True)
class ProviderResponse:
    latitude: float
    longitude: float
    normalized_address: str | None
    accuracy: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class GeocodeResult:
    latitude: float
    longitude: float
    normalized_address: str | None
    accuracy: str
    provider: str
    query_text: str
    cached: bool = False


class RequestThrottle:
    """Serialise outbound geocoder requests with a minimum interval."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_request_at: float | None = None

    def wait(
        self,
        min_interval_seconds: float,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> float:
        if min_interval_seconds <= 0:
            return 0.0
        with self._lock:
            now = monotonic()
            delay = 0.0
            if self._last_request_at is not None:
                delay = min_interval_seconds - (now - self._last_request_at)
                if delay > 0:
                    sleep(delay)
            self._last_request_at = monotonic()
            return max(0.0, delay)


_nominatim_throttle = RequestThrottle()


def _is_json_content_type(value: str | None) -> bool:
    if not value:
        return False
    media_type = value.split(";", 1)[0].strip().lower()
    return media_type in JSON_CONTENT_TYPES or media_type.endswith("+json")


def build_geocoding_query(
    address: str,
    city: str | None = None,
    *,
    country_code: str | None = "RS",
) -> str:
    """Build a free-text geocoding query that adds city/country when missing."""

    cleaned = clean_text(address, max_length=1000)
    if not cleaned:
        return ""
    part = cleaned.rstrip(" ,")
    parts = [part]
    folded = fold_text(cleaned)
    lowered = cleaned.lower()

    city_clean = clean_text(city, max_length=200)
    if city_clean:
        city_folded = fold_text(city_clean)
        already_present = (city_folded and city_folded in folded) or city_clean.lower() in lowered
        if not already_present:
            parts.append(city_clean)
            folded = f"{folded} {city_folded}"
            lowered = f"{lowered} {city_clean.lower()}"

    if (country_code or "").strip().upper() == "RS":
        has_country = (
            "serbia" in folded
            or "srbija" in folded
            or "србија" in lowered
            or "srbija" in lowered
        )
        if not has_country:
            parts.append("Serbia")

    return ", ".join(parts)[:500]


def classify_nominatim_accuracy(result: Mapping[str, Any]) -> str:
    """Map a Nominatim result to a conservative location accuracy level.

    Never returns ``exact``: geocoded matches are at best building-level.
    """

    category = str(result.get("category") or result.get("class") or "").strip().lower()
    type_value = str(result.get("type") or "").strip().lower()
    addresstype = str(result.get("addresstype") or "").strip().lower()

    if category in STREET_CATEGORIES:
        return LocationAccuracy.STREET.value
    if category == "building" or category in POI_CATEGORIES:
        return LocationAccuracy.BUILDING.value
    if category in APPROXIMATE_CATEGORIES:
        return LocationAccuracy.APPROXIMATE.value
    if type_value in BUILDING_TYPES or addresstype == "house":
        return LocationAccuracy.BUILDING.value
    if type_value in STREET_TYPES:
        return LocationAccuracy.STREET.value
    if type_value in APPROXIMATE_TYPES or addresstype in APPROXIMATE_TYPES:
        return LocationAccuracy.APPROXIMATE.value
    return LocationAccuracy.UNKNOWN.value


class NominatimClient:
    """Polite JSON client for a Nominatim ``/search`` endpoint."""

    provider = "nominatim"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        rate_limit_seconds: float,
        user_agent: str,
        country_code: str,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
        throttle: RequestThrottle | None = None,
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = max(0.1, float(timeout_seconds))
        self.rate_limit_seconds = max(0.0, float(rate_limit_seconds))
        self.user_agent = user_agent
        self.country_code = (country_code or "").strip().lower()
        self.max_response_bytes = max(1, int(max_response_bytes))
        self._throttle = throttle or RequestThrottle()

    def _endpoint(self) -> str:
        try:
            safe = validate_public_url(self.base_url)
        except UnsafeUrlError as exc:
            raise AppError(
                f"NOMINATIM_BASE_URL is not a safe public URL: {exc}",
                status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="configuration_error",
            ) from exc
        parts = urlsplit(safe.url)
        path = f"{parts.path.rstrip('/')}/search"
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    def geocode(self, query: str) -> ProviderResponse:
        endpoint = self._endpoint()
        params: dict[str, str] = {
            "q": query,
            "format": "jsonv2",
            "addressdetails": "1",
            "limit": "1",
            "accept-language": "sr-Latn,en;q=0.8",
        }
        if self.country_code:
            params["countrycodes"] = self.country_code

        self._throttle.wait(self.rate_limit_seconds)
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        try:
            with httpx.Client(timeout=self.timeout_seconds, follow_redirects=False) as client:
                response = client.get(endpoint, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise GeocodingUnavailableError(
                f"Geocoder request timed out after {self.timeout_seconds:g}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise GeocodingUnavailableError(
                f"Geocoder request failed ({type(exc).__name__})"
            ) from exc

        if response.status_code in RETRYABLE_STATUS_CODES or response.status_code >= 500:
            raise GeocodingUnavailableError(
                f"Geocoder is unavailable (HTTP {response.status_code})",
                details={"status_code": response.status_code},
            )
        if 300 <= response.status_code < 400:
            raise GeocodingInvalidResponseError(
                f"Geocoder returned an unexpected redirect (HTTP {response.status_code}); "
                "the response was not parsed",
                details={"status_code": response.status_code},
            )
        if response.status_code >= 400:
            raise GeocodingInvalidResponseError(
                f"Geocoder rejected the request (HTTP {response.status_code})",
                details={"status_code": response.status_code},
            )

        content_type = response.headers.get("content-type")
        if not _is_json_content_type(content_type):
            shown = (content_type or "missing").split(";", 1)[0].strip() or "missing"
            raise GeocodingInvalidResponseError(
                f"Geocoder returned unexpected content type '{shown}' (expected JSON); "
                "the response was not parsed"
            )

        declared_length = response.headers.get("content-length")
        if declared_length:
            try:
                declared = int(declared_length)
            except ValueError:
                declared = 0
            if declared > self.max_response_bytes:
                raise GeocodingInvalidResponseError(
                    f"Geocoder response is too large ({declared} bytes, limit {self.max_response_bytes})"
                )
        content = response.content
        if len(content) > self.max_response_bytes:
            raise GeocodingInvalidResponseError(
                f"Geocoder response is too large ({len(content)} bytes, limit {self.max_response_bytes})"
            )

        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise GeocodingInvalidResponseError(
                "Geocoder response body is not valid UTF-8 JSON"
            ) from exc
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise GeocodingInvalidResponseError(
                "Geocoder response body is not valid JSON"
            ) from exc
        if not isinstance(payload, list):
            raise GeocodingInvalidResponseError(
                "Geocoder response is not a JSON list of results"
            )
        if not payload:
            raise GeocodingNoResultError(f"No geocoding result found for address: {query}")
        first = payload[0]
        if not isinstance(first, dict):
            raise GeocodingInvalidResponseError("Geocoder returned a malformed result entry")
        try:
            latitude = float(first["lat"])
            longitude = float(first["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GeocodingInvalidResponseError(
                "Geocoder result is missing valid latitude/longitude values"
            ) from exc
        try:
            validate_coordinates(latitude, longitude)
        except ValidationError as exc:
            raise GeocodingInvalidResponseError(
                "Geocoder returned coordinates outside the valid range"
            ) from exc

        normalized = clean_text(first.get("display_name"), max_length=1000)
        return ProviderResponse(
            latitude=latitude,
            longitude=longitude,
            normalized_address=normalized or query,
            accuracy=classify_nominatim_accuracy(first),
            raw=first,
        )


def get_provider(
    settings: Settings | None = None,
    *,
    throttle: RequestThrottle | None = None,
) -> NominatimClient:
    """Build the configured geocoding provider or raise a configuration error."""

    settings = settings or get_settings()
    name = (settings.geocoder_provider or "").strip().lower()
    if name != "nominatim":
        raise AppError(
            "Unsupported geocoding provider "
            f"'{settings.geocoder_provider}'. Supported providers: nominatim.",
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="configuration_error",
        )
    base_url = (settings.nominatim_base_url or "").strip()
    if not base_url:
        raise AppError(
            "NOMINATIM_BASE_URL must be configured when GEOCODER_PROVIDER=nominatim.",
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="configuration_error",
        )
    try:
        validate_public_url(base_url)
    except UnsafeUrlError as exc:
        raise AppError(
            f"NOMINATIM_BASE_URL is not a safe public URL: {exc}",
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="configuration_error",
        ) from exc
    return NominatimClient(
        base_url=base_url,
        timeout_seconds=settings.geocoder_timeout_seconds,
        rate_limit_seconds=settings.geocoder_rate_limit_seconds,
        user_agent=settings.http_user_agent,
        country_code=settings.target_country_code,
        throttle=throttle or _nominatim_throttle,
    )


def _cache_query_hash(provider: str, country_code: str, query_text: str) -> str:
    raw = f"{provider}|{country_code.upper()}|{query_text}".encode()
    return hashlib.sha256(raw).hexdigest()


def geocode_address(
    session: Session,
    address: str,
    *,
    city: str | None = None,
    provider: NominatimClient | None = None,
    settings: Settings | None = None,
) -> GeocodeResult:
    """Geocode one address using the configured provider and the database cache."""

    settings = settings or get_settings()
    country_code = (settings.target_country_code or "").strip().upper()
    query_text = build_geocoding_query(address, city, country_code=country_code)
    if not query_text:
        raise ValidationError("An address is required for geocoding", code="address_required")

    client = provider or get_provider(settings)
    provider_name = client.provider
    query_hash = _cache_query_hash(provider_name, country_code, query_text)

    cached = session.scalar(
        select(GeocodingCache).where(
            GeocodingCache.provider == provider_name,
            GeocodingCache.query_hash == query_hash,
        )
    )
    if cached is not None and cached.latitude is not None and cached.longitude is not None:
        raw = cached.raw_response if isinstance(cached.raw_response, dict) else {}
        normalized = clean_text(raw.get("display_name"), max_length=1000) or cached.query_text
        return GeocodeResult(
            latitude=float(cached.latitude),
            longitude=float(cached.longitude),
            normalized_address=normalized,
            accuracy=cached.accuracy,
            provider=provider_name,
            query_text=cached.query_text,
            cached=True,
        )

    result = client.geocode(query_text)
    latitude = round(result.latitude, 7)
    longitude = round(result.longitude, 7)
    row = cached or GeocodingCache(provider=provider_name, query_hash=query_hash, query_text=query_text)
    row.query_text = query_text
    row.latitude = latitude
    row.longitude = longitude
    row.accuracy = result.accuracy
    row.raw_response = result.raw
    if cached is None:
        session.add(row)
    session.flush()
    return GeocodeResult(
        latitude=latitude,
        longitude=longitude,
        normalized_address=result.normalized_address,
        accuracy=result.accuracy,
        provider=provider_name,
        query_text=query_text,
        cached=False,
    )


def geocode_company(
    session: Session,
    company: Company,
    request: GeocodeCompanyRequest | None = None,
    *,
    provider: NominatimClient | None = None,
    settings: Settings | None = None,
) -> Company:
    """Geocode a company address, update its location and keep an audit trail.

    Manually corrected locations are protected: they raise a conflict unless
    ``overwrite_manual=true`` is sent. The provider-normalized address,
    provider name and timestamp are stored alongside the coordinates.
    """

    if company.merged_into_id is not None:
        raise ConflictError("Cannot geocode a company that was merged into another company")
    request = request or GeocodeCompanyRequest()
    settings = settings or get_settings()

    supplied_address = clean_text(request.address, max_length=1000)
    target_address = supplied_address or company.address
    if not target_address:
        raise ValidationError(
            "Company has no address to geocode. Add an address first.",
            code="address_required",
        )

    manual_fields = list(company.manual_fields or [])
    manual_location = [field for field in MANUAL_LOCATION_FIELDS if field in manual_fields]
    if company.location_source == "manual" and "location_source" not in manual_location:
        manual_location.append("location_source")
    if manual_location and not request.overwrite_manual:
        raise ConflictError(
            "Location was corrected manually and is protected from automatic geocoding. "
            "Resubmit with overwrite_manual=true to replace it.",
            code="location_manual_override",
            details={"manual_fields": sorted(manual_location)},
        )

    result = geocode_address(
        session,
        target_address,
        city=company.city,
        provider=provider,
        settings=settings,
    )
    geocoder_source = f"geocoder:{result.provider}"

    if supplied_address and supplied_address != company.address:
        old_address = company.address
        company.address = supplied_address
        mark_manual_field(company, "address")
        record_history(
            session,
            company,
            "address",
            old_address,
            supplied_address,
            source="manual",
            verification_status=company.verification_status,
            note="Address provided for geocoding",
        )

    old_lat, old_lon = company.latitude, company.longitude
    old_location = f"{old_lat},{old_lon}" if old_lat is not None and old_lon is not None else None
    old_accuracy = company.location_accuracy
    old_normalized = company.normalized_address
    old_district_id = company.district_id

    set_company_location(
        company,
        result.latitude,
        result.longitude,
        accuracy=result.accuracy,
        source=geocoder_source,
    )
    company.normalized_address = result.normalized_address
    company.geocoding_provider = result.provider
    company.geocoded_at = utcnow()

    if request.overwrite_manual:
        protected = set(MANUAL_LOCATION_FIELDS)
        company.manual_fields = [
            field for field in (company.manual_fields or []) if field not in protected
        ]

    new_location = f"{company.latitude},{company.longitude}"
    accuracy_note = f"Geocoded via {result.provider} ({result.accuracy})"
    if result.normalized_address:
        accuracy_note = f"{accuracy_note}: {result.normalized_address}"
    record_history(
        session,
        company,
        "location",
        old_location,
        new_location,
        source=geocoder_source,
        verification_status=company.verification_status,
        note=accuracy_note[:2000],
    )
    if company.location_accuracy != old_accuracy:
        record_history(
            session,
            company,
            "location_accuracy",
            old_accuracy,
            company.location_accuracy,
            source=geocoder_source,
            verification_status=company.verification_status,
            note="Accuracy level assigned by geocoder",
        )
    if company.normalized_address != old_normalized:
        record_history(
            session,
            company,
            "normalized_address",
            old_normalized,
            company.normalized_address,
            source=geocoder_source,
            verification_status=company.verification_status,
            note="Provider-normalized address",
        )

    assign_district_by_coordinates(session, company)
    if company.district_id != old_district_id:
        record_history(
            session,
            company,
            "district_id",
            old_district_id,
            company.district_id,
            source=geocoder_source,
            verification_status=company.verification_status,
            note="District reassigned from geocoded coordinates",
        )

    refresh_company_quality(company)
    session.commit()
    from app.services.companies import get_company_detail

    return get_company_detail(session, company.id)
