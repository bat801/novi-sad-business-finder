"""Test-only fixture adapter returning clearly synthetic discovery records.

The adapter is available only when ``ENABLE_FIXTURE_SOURCE=true`` and a
fixture JSON file exists. Every record is marked as synthetic and uses
reserved ``.example`` domains; it must never be used to populate real data.
"""

from __future__ import annotations

import json
from pathlib import Path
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
from app.models.enums import ContactType, LocationAccuracy, SourceType
from app.services.classification import classify
from app.services.normalization import clean_text, normalize_website

FIXTURE_ADAPTER_ID = "fixture"
FIXTURE_SOURCE_NAME = "Test fixture (tests/E2E only)"
FIXTURE_SOURCE_TYPE = SourceType.FIXTURE.value

BUNDLED_FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "discovery_fixture.json"
MAX_FIXTURE_BYTES = 1_000_000


def resolve_fixture_path(settings: Settings) -> Path | None:
    configured = Path(settings.fixture_source_file) if settings.fixture_source_file else None
    if configured is not None and configured.is_file():
        return configured
    if BUNDLED_FIXTURE_PATH.is_file():
        return BUNDLED_FIXTURE_PATH
    return None


def _fixture_contacts(
    item: dict[str, Any], source_url: str | None
) -> list[DiscoveredContact]:
    contacts: list[DiscoveredContact] = []
    seen: set[tuple[str, str]] = set()

    def add(contact_type: str, value: Any) -> None:
        text = clean_text(value, max_length=1000) if isinstance(value, str) else None
        if not text:
            return
        key = (contact_type, text)
        if key in seen:
            return
        seen.add(key)
        contacts.append(
            DiscoveredContact(contact_type=contact_type, value=text, source_url=source_url)
        )

    for key, contact_type in (
        ("emails", ContactType.EMAIL.value),
        ("phones", ContactType.PHONE.value),
    ):
        values = item.get(key) or []
        if isinstance(values, list):
            for value in values:
                add(contact_type, value)
    for key, contact_type in (
        ("facebook", ContactType.FACEBOOK.value),
        ("instagram", ContactType.INSTAGRAM.value),
        ("linkedin", ContactType.LINKEDIN.value),
    ):
        add(contact_type, item.get(key))
    return contacts


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_fixture_records(
    data: Any, *, request: DiscoveryRequest, fixture_notice: str | None = None
) -> AdapterResult:
    """Validate fixture JSON and convert entries to synthetic records."""
    if not isinstance(data, dict) or data.get("fixture") is not True:
        raise AdapterFetchError(
            "Fixture file must be a JSON object marked with \"fixture\": true",
            code="source_invalid_payload",
        )
    items = data.get("records")
    if not isinstance(items, list):
        raise AdapterFetchError(
            "Fixture file must contain a 'records' list",
            code="source_invalid_payload",
        )
    notice = clean_text(str(data.get("notice") or "Synthetic test fixture data"), max_length=500)
    records: list[DiscoveredRecord] = []
    ignored = 0
    warnings: list[str] = [
        "Fixture records are synthetic test data, not real companies or contacts."
    ]
    for item in items:
        if not isinstance(item, dict):
            ignored += 1
            continue
        name = clean_text(item.get("name"), max_length=500)
        if not name:
            ignored += 1
            continue
        description = clean_text(item.get("description"), max_length=10000, multiline=True)
        raw_tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
        tags = {
            str(key): str(value)
            for key, value in raw_tags.items()
            if isinstance(key, str) and isinstance(value, (str, int, float)) and not isinstance(value, bool)
        }
        if request.categories:
            preliminary = classify(name=name, description=description, tags=tags or None)
            if preliminary.category not in request.categories:
                ignored += 1
                continue
        raw_website = clean_text(item.get("website"), max_length=1000)
        website = normalize_website(raw_website) if raw_website else None
        latitude = _as_float(item.get("latitude"))
        longitude = _as_float(item.get("longitude"))
        accuracy = clean_text(item.get("location_accuracy"), max_length=32) or LocationAccuracy.APPROXIMATE.value
        source_record_id = clean_text(item.get("source_record_id"), max_length=255)
        records.append(
            DiscoveredRecord(
                name=name,
                description=description,
                website=website,
                address=clean_text(item.get("address"), max_length=1000),
                city=clean_text(item.get("city"), max_length=200) or request.target_city,
                registration_number=clean_text(item.get("registration_number"), max_length=64),
                tax_number=clean_text(item.get("tax_number"), max_length=64),
                latitude=latitude,
                longitude=longitude,
                location_accuracy=accuracy,
                source_record_id=source_record_id,
                source_url=None,
                tags=tags,
                contacts=_fixture_contacts(item, None),
                raw_data={
                    "fixture": True,
                    "notice": notice,
                    "fixture_source": fixture_notice or notice,
                    "record": item,
                },
            )
        )
    return AdapterResult(records=records, ignored_count=ignored, warnings=warnings)


class FixtureAdapter(SourceAdapter):
    """Clearly synthetic fixture source for automated tests and demos."""

    adapter_id = FIXTURE_ADAPTER_ID
    source_name = FIXTURE_SOURCE_NAME
    source_type = FIXTURE_SOURCE_TYPE

    def is_available(self, settings: Settings) -> bool:
        return bool(settings.enable_fixture_source and resolve_fixture_path(settings) is not None)

    def availability_note(self, settings: Settings) -> str | None:
        if not settings.enable_fixture_source:
            return (
                "Fixture source is test-only and disabled (set ENABLE_FIXTURE_SOURCE=true and "
                "FIXTURE_SOURCE_FILE to enable it for tests or demos)."
            )
        if resolve_fixture_path(settings) is None:
            return f"Fixture file not found at {settings.fixture_source_file}."
        return None

    def metadata(self, settings: Settings) -> AdapterMetadata:
        available = self.is_available(settings)
        return AdapterMetadata(
            adapter_id=self.adapter_id,
            source_name=self.source_name,
            display_name="Test fixture (synthetic data, tests/E2E only)",
            source_type=self.source_type,
            description=(
                "Loads clearly synthetic fixture records from a local JSON file to exercise the "
                "discovery pipeline without network access. Disabled by default."
            ),
            what_collected=(
                "Synthetic business records marked with fixture=true, reserved .example websites "
                "and fake phone numbers/addresses — never real companies or contacts."
            ),
            origin="Local fixture file bundled with the repository (ENABLE_FIXTURE_SOURCE + FIXTURE_SOURCE_FILE).",
            access_requirements="None. Must be explicitly enabled; default configuration keeps it off.",
            limitations=(
                "Test-only synthetic data with low source reliability. Never use fixture records "
                "for real outreach or lead lists."
            ),
            rate_limits="Not applicable (local file).",
            source_url=None,
            terms_url=None,
            is_available=available,
            availability_note=self.availability_note(settings),
        )

    def discover(self, request: DiscoveryRequest) -> AdapterResult:
        settings = get_settings()
        if not settings.enable_fixture_source:
            raise AdapterError(
                self.availability_note(settings) or "Fixture source is disabled",
                code="source_unavailable",
            )
        path = resolve_fixture_path(settings)
        if path is None:
            raise AdapterError(
                self.availability_note(settings) or "Fixture file not found",
                code="source_unavailable",
            )
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise AdapterFetchError(
                f"Fixture file could not be read ({type(exc).__name__})",
                code="source_read_failed",
                attempts=1,
            ) from exc
        if len(raw) > MAX_FIXTURE_BYTES:
            raise AdapterFetchError(
                f"Fixture file is too large ({len(raw)} bytes, limit {MAX_FIXTURE_BYTES})",
                code="source_invalid_payload",
                attempts=1,
            )
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise AdapterFetchError(
                "Fixture file is not valid UTF-8 JSON",
                code="source_invalid_payload",
                attempts=1,
            ) from exc
        return load_fixture_records(data, request=request, fixture_notice=str(path.name))
