"""APR (Serbian Business Registers Agency) open-data adapter.

Uses the official keyless Open Data API that publishes a monthly JSON snapshot
of the companies register: ``{"DatumPreseka": "YYYY-MM-DD", "Podaci": {"<maticni broj>": {...}}}``.
The snapshot contains registered name, municipality, status, legal form,
founding date and a KD 2010 activity code, but no street address, website,
contacts or coordinates. Entries are filtered client-side to active companies
registered in the target municipality whose activity code belongs to one of
the selected target categories.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.config import Settings, get_settings
from app.discovery.base import (
    AdapterFetchError,
    AdapterMetadata,
    AdapterResult,
    DiscoveredRecord,
    DiscoveryRequest,
    SourceAdapter,
)
from app.discovery.fetching import PoliteJsonClient
from app.models.enums import CompanyCategory, LocationAccuracy, SourceType
from app.services.classification import TextSignal
from app.services.normalization import (
    clean_text,
    normalize_registration_number,
    normalize_tax_number,
)

APR_ADAPTER_ID = "apr"
APR_SOURCE_NAME = "APR - Serbian Business Registers Agency"
APR_SOURCE_TYPE = SourceType.APR.value

ACTIVE_STATUS = "aktivan"

# KD 2010 (Serbian NACE Rev. 2) activity code prefixes mapped to target categories.
IT_ACTIVITY_GROUPS: dict[str, str] = {
    "58": "Publishing activities, including software publishing",
    "61": "Telecommunications",
    "62": "Computer programming, consultancy and related activities",
    "63": "Information service activities",
    "262": "Manufacture of computers and peripheral equipment",
    "263": "Manufacture of communication equipment",
    "465": "Wholesale of computers, peripheral equipment and software",
    "951": "Repair of computers and communication equipment",
}
LOGISTICS_ACTIVITY_GROUPS: dict[str, str] = {
    "49": "Land transport and transport via pipelines",
    "50": "Water transport",
    "51": "Air transport",
    "52": "Warehousing and support activities for transportation",
    "53": "Postal and courier activities",
}

# Serbian Cyrillic -> Latin transliteration used only for comparing registry labels.
_SERBIAN_CYRILLIC = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "ђ": "dj",
    "е": "e",
    "ж": "z",
    "з": "z",
    "и": "i",
    "ј": "j",
    "к": "k",
    "л": "l",
    "љ": "lj",
    "м": "m",
    "н": "n",
    "њ": "nj",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "ћ": "c",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "c",
    "ч": "c",
    "џ": "dz",
    "ш": "s",
}


def _fold_label(value: Any) -> str:
    """Lowercase, trim and transliterate Serbian Cyrillic for label comparison."""
    text = clean_text(str(value) if value is not None else "") or ""
    transliterated = "".join(_SERBIAN_CYRILLIC.get(char, char) for char in text.lower())
    return re.sub(r"\s+", " ", transliterated).strip()


def _activity_digits(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return re.sub(r"\D", "", str(value))


def classify_activity_code(
    code_digits: str, categories: tuple[str, ...] | list[str]
) -> tuple[str | None, str | None]:
    """Return ``(category, group_label)`` for a KD 2010 activity code."""
    if not code_digits:
        return None, None
    if CompanyCategory.IT.value in categories:
        for prefix, label in IT_ACTIVITY_GROUPS.items():
            if code_digits.startswith(prefix):
                return CompanyCategory.IT.value, label
    if CompanyCategory.LOGISTICS.value in categories:
        for prefix, label in LOGISTICS_ACTIVITY_GROUPS.items():
            if code_digits.startswith(prefix):
                return CompanyCategory.LOGISTICS.value, label
    return None, None


def _first_clean(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    return clean_text(value)


def _optional_digits(value: Any, normalizer) -> str | None:
    text = _first_clean(value)
    return normalizer(text) if text else None


def _parse_entry(
    maticni_key: str,
    entry: dict[str, Any],
    *,
    category: str,
    category_reason: str,
    snapshot_date: str | None,
    request: DiscoveryRequest,
) -> DiscoveredRecord | None:
    name = _first_clean(entry.get("PoslovnoIme"))
    if not name:
        return None
    name = clean_text(name, max_length=500)
    if not name:
        return None

    key_digits = re.sub(r"\D", "", str(maticni_key or ""))
    registration_number = normalize_registration_number(key_digits or "")
    if registration_number is None:
        fallback = _first_clean(entry.get("MaticniBroj"))
        registration_number = normalize_registration_number(fallback) if fallback else None

    # The official snapshot does not include PIB, but tolerate it if present.
    tax_raw = entry.get("Pib") or entry.get("PIB") or entry.get("PoreskiBroj")
    tax_number = _optional_digits(tax_raw, normalize_tax_number)

    legal_form = _first_clean(entry.get("NazivPravneForme"))
    activity_code = _first_clean(entry.get("SifraDelatnosti"))
    founded = _first_clean(entry.get("DatumOsnivanja"))
    description_parts = ["Registered with the Serbian Business Registers Agency (APR)."]
    if legal_form:
        description_parts.append(f"Legal form: {legal_form}.")
    if activity_code:
        description_parts.append(f"KD 2010 activity code: {activity_code}.")
    if founded:
        description_parts.append(f"Founded: {founded}.")
    description = clean_text(" ".join(description_parts), max_length=10000, multiline=True)

    source_record_id = registration_number or (str(maticni_key).strip() if maticni_key else None)
    return DiscoveredRecord(
        name=name,
        description=description,
        city=request.target_city,
        registration_number=registration_number,
        tax_number=tax_number,
        latitude=None,
        longitude=None,
        location_accuracy=LocationAccuracy.UNKNOWN.value,
        source_record_id=source_record_id,
        source_url=None,
        tags={},
        extra_texts=[
            TextSignal(
                source="apr_activity_code",
                text=f"KD 2010 activity: {category_reason}",
                weight=1.2,
            )
        ],
        contacts=[],
        raw_data={
            "adapter": APR_ADAPTER_ID,
            "snapshot_date": snapshot_date,
            "maticni_broj": str(maticni_key),
            "fields": {
                key: value for key, value in entry.items() if isinstance(value, (str, int, float, bool)) or value is None
            },
        },
        category_hint=category,
        category_hint_reason=f"KD 2010 activity {activity_code or '?'}: {category_reason}",
    )


def parse_apr_payload(data: Any, *, request: DiscoveryRequest) -> AdapterResult:
    """Filter an APR companies snapshot to the requested city/status/activities."""
    if not isinstance(data, dict):
        raise AdapterFetchError(
            "APR response was not a JSON object",
            code="source_invalid_payload",
        )
    entries = data.get("Podaci")
    if not isinstance(entries, dict):
        raise AdapterFetchError(
            "APR response did not contain a 'Podaci' object",
            code="source_invalid_payload",
        )
    snapshot_date = _first_clean(data.get("DatumPreseka"))
    target_city_folded = _fold_label(request.target_city)

    records: list[DiscoveredRecord] = []
    ignored = 0
    for maticni_key, entry in entries.items():
        if not isinstance(entry, dict):
            ignored += 1
            continue
        if _fold_label(entry.get("NazivStatus")) != ACTIVE_STATUS:
            ignored += 1
            continue
        if _fold_label(entry.get("NazivOpstine")) != target_city_folded:
            ignored += 1
            continue
        digits = _activity_digits(entry.get("SifraDelatnosti"))
        category, group_label = classify_activity_code(digits, request.categories)
        if category is None or group_label is None:
            ignored += 1
            continue
        record = _parse_entry(
            str(maticni_key),
            entry,
            category=category,
            category_reason=group_label,
            snapshot_date=snapshot_date,
            request=request,
        )
        if record is None:
            ignored += 1
            continue
        records.append(record)

    warnings: list[str] = []
    snapshot_text = snapshot_date or "unknown date"
    warnings.append(
        f"APR snapshot ({snapshot_text}): evaluated {len(entries)} register entries, "
        f"{len(records)} matched active companies in {request.target_city} for the selected activities."
    )
    return AdapterResult(records=records, ignored_count=ignored, warnings=warnings)


class APRAdapter(SourceAdapter):
    """Official monthly open-data snapshot of the Serbian companies register."""

    adapter_id = APR_ADAPTER_ID
    source_name = APR_SOURCE_NAME
    source_type = APR_SOURCE_TYPE

    def is_available(self, settings: Settings) -> bool:
        return bool(settings.apr_enabled and settings.apr_endpoint.strip())

    def availability_note(self, settings: Settings) -> str | None:
        if not settings.apr_enabled:
            return "APR open data adapter is disabled (APR_ENABLED=false)."
        if not settings.apr_endpoint.strip():
            return "APR_ENDPOINT is not configured."
        return None

    def metadata(self, settings: Settings) -> AdapterMetadata:
        attempts = max(1, settings.apr_max_retries + 1)
        return AdapterMetadata(
            adapter_id=self.adapter_id,
            source_name=self.source_name,
            display_name="APR Open Data (Serbian Business Registers Agency)",
            source_type=self.source_type,
            description=(
                "Reads the official keyless APR Open Data companies snapshot and keeps active "
                "companies registered in the target municipality whose KD 2010 activity code "
                "belongs to IT or transportation/logistics."
            ),
            what_collected=(
                "Registered company name, 8-digit registration number (maticni broj), "
                "municipality, registry status, legal form, founding date and KD 2010 activity code."
            ),
            origin=(
                "Official Open Data API of the Serbian Business Registers Agency "
                "(openapi.apr.gov.rs), published under the Serbian Open Data Licence."
            ),
            access_requirements=(
                "No API key. One monthly JSON snapshot of the entire companies register "
                "(about 55 MB) is downloaded and filtered locally on each run."
            ),
            limitations=(
                "The snapshot contains no street address, website, email, phone, PIB or coordinates, "
                "so discovered companies start without contacts and need manual or website enrichment. "
                "Data is refreshed monthly, and the public endpoint can be temporarily unavailable "
                "(for example HTTP 502 maintenance pages are rejected, never parsed as JSON)."
            ),
            rate_limits=(
                f"One snapshot request per run; timeout {settings.apr_timeout_seconds:g}s; "
                f"up to {attempts} attempt(s) with exponential backoff and minimum interval "
                f"{settings.apr_min_interval_seconds:g}s; max response "
                f"{settings.apr_max_response_bytes / 1_000_000:g} MB."
            ),
            source_url=settings.apr_endpoint.strip(),
            terms_url="https://data.gov.rs/",
            is_available=self.is_available(settings),
            availability_note=self.availability_note(settings),
        )

    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        settings = get_settings()
        if not self.is_available(settings):
            raise AdapterFetchError(
                self.availability_note(settings) or "APR adapter is unavailable",
                code="source_unavailable",
                attempts=0,
            )
        client = PoliteJsonClient(
            endpoints=[settings.apr_endpoint.strip()],
            timeout_seconds=settings.apr_timeout_seconds,
            max_retries=settings.apr_max_retries,
            backoff_seconds=settings.apr_retry_backoff_seconds,
            min_interval_seconds=settings.apr_min_interval_seconds,
            max_response_bytes=settings.apr_max_response_bytes,
            user_agent=settings.http_user_agent,
        )
        result = client.get_json()
        parsed = parse_apr_payload(result.data, request=request)
        parsed.warnings = [*result.warnings, *parsed.warnings]
        return parsed
