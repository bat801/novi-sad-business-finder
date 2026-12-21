"""Idempotent seeding of reference data (sources, district boundaries)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import District, Source
from app.models.enums import ReliabilityLevel, SourceType

logger = logging.getLogger(__name__)

SEED_DATA_DIR = Path(__file__).resolve().parent.parent / "seed_data"
DISTRICTS_FILE = SEED_DATA_DIR / "novi_sad_districts.geojson"

BUILTIN_SOURCES: list[dict[str, Any]] = [
    {
        "name": "OpenStreetMap",
        "source_type": SourceType.OSM.value,
        "source_url": "https://www.openstreetmap.org",
        "terms_url": "https://www.openstreetmap.org/copyright",
        "reliability_level": ReliabilityLevel.HIGH.value,
        "description": (
            "Public OpenStreetMap data retrieved through the Overpass API. "
            "Community-maintained, coverage and detail vary by area."
        ),
    },
    {
        "name": "Official company website",
        "source_type": SourceType.WEBSITE.value,
        "source_url": None,
        "terms_url": None,
        "reliability_level": ReliabilityLevel.HIGH.value,
        "description": (
            "Publicly accessible pages of a company's own website (home, contact, about, "
            "imprint pages). Contact details found here are source-confirmed, not verified."
        ),
    },
    {
        "name": "APR - Serbian Business Registers Agency",
        "source_type": SourceType.APR.value,
        "source_url": "https://apr.gov.rs",
        "terms_url": "https://apr.gov.rs",
        "reliability_level": ReliabilityLevel.HIGH.value,
        "description": (
            "Official Serbian business registry. Automated public access is not assumed; "
            "use lawfully obtained official exports imported through the CSV/JSON import flow."
        ),
    },
    {
        "name": "Public business directory",
        "source_type": SourceType.DIRECTORY.value,
        "source_url": None,
        "terms_url": None,
        "reliability_level": ReliabilityLevel.MEDIUM.value,
        "description": (
            "Third-party public business directories. Only sources with permitted public access "
            "should be integrated; each adapter documents its own terms and limitations."
        ),
    },
    {
        "name": "Manual entry",
        "source_type": SourceType.MANUAL.value,
        "source_url": None,
        "terms_url": None,
        "reliability_level": ReliabilityLevel.HIGH.value,
        "description": "Information entered or corrected manually by the application user.",
    },
    {
        "name": "CSV/JSON import",
        "source_type": SourceType.IMPORT.value,
        "source_url": None,
        "terms_url": None,
        "reliability_level": ReliabilityLevel.MEDIUM.value,
        "description": "Records imported from user-provided CSV or JSON files.",
    },
    {
        "name": "Test fixture (tests/E2E only)",
        "source_type": SourceType.FIXTURE.value,
        "source_url": None,
        "terms_url": None,
        "reliability_level": ReliabilityLevel.LOW.value,
        "description": (
            "Clearly marked fixture records used only by automated tests and E2E runs. "
            "Never enabled in normal operation."
        ),
    },
]


def seed_sources(session: Session) -> int:
    created = 0
    for item in BUILTIN_SOURCES:
        existing = session.scalar(select(Source).where(Source.name == item["name"]))
        if existing is None:
            session.add(Source(**item))
            created += 1
        else:
            existing.source_type = item["source_type"]
            existing.source_url = item["source_url"]
            existing.terms_url = item["terms_url"]
            existing.reliability_level = item["reliability_level"]
            existing.description = item["description"]
    session.commit()
    return created


def _geometry_sql(geometry: dict[str, Any]):
    """PostGIS expression that normalizes GeoJSON into a valid MultiPolygon.

    ``ST_MakeValid`` repairs self-touching or otherwise invalid OSM rings and
    ``ST_CollectionExtract(..., 3)`` keeps only polygonal parts so the value
    always matches the ``geometry(MULTIPOLYGON, 4326)`` column.
    """

    geom_json = json.dumps(geometry)
    return func.ST_Multi(
        func.ST_CollectionExtract(
            func.ST_MakeValid(func.ST_SetSRID(func.ST_GeomFromGeoJSON(geom_json), 4326)),
            3,
        )
    )


def seed_districts(session: Session, path: Path | None = None) -> int:
    """Create or refresh district boundaries from the local GeoJSON seed file.

    Idempotent: districts are matched by ``(name, city)`` and their boundary is
    refreshed on every run so boundary data fixes reach existing databases.
    Returns the number of newly created districts.
    """

    file_path = path or DISTRICTS_FILE
    if not file_path.exists():
        logger.info("District seed file not found at %s; skipping district seeding", file_path)
        return 0

    data = json.loads(file_path.read_text(encoding="utf-8"))
    features = data.get("features", []) if isinstance(data, dict) else []
    created = 0
    processed = 0
    for feature in features:
        properties = feature.get("properties") or {}
        name = properties.get("name")
        city = properties.get("city") or "Novi Sad"
        geometry = feature.get("geometry")
        if not name or not geometry:
            continue
        boundary_source = properties.get("source") or "OpenStreetMap via Nominatim (ODbL 1.0)"
        existing = session.scalar(
            select(District).where(District.name == name, District.city == city)
        )
        boundary_expr = _geometry_sql(geometry)
        if existing is None:
            district = District(name=name, city=city, boundary_source=boundary_source)
            district.geographic_boundary = boundary_expr
            session.add(district)
            created += 1
        else:
            existing.boundary_source = boundary_source
            existing.geographic_boundary = boundary_expr
        processed += 1
    session.commit()
    if processed:
        logger.info(
            "District seed processed %d boundaries (%d created) from %s",
            processed,
            created,
            file_path,
        )
    return created


def seed_all(session: Session) -> dict[str, int]:
    return {
        "sources_created": seed_sources(session),
        "districts_created": seed_districts(session),
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as session:
        result = seed_all(session)
    print(f"Seed complete: {result}")  # noqa: T201 - CLI output


if __name__ == "__main__":
    main()
