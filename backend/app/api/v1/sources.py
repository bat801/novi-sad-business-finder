"""Reference data endpoints: sources and districts."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Company, CompanySource, District, Source
from app.schemas.company import (
    DistrictFeature,
    DistrictFeatureCollection,
    DistrictFeatureProperties,
    DistrictRead,
    SourceRead,
)

router = APIRouter(tags=["reference"])


@router.get("/sources", response_model=list[SourceRead])
def list_sources(session: Session = Depends(get_db)) -> list[SourceRead]:
    stmt = (
        select(Source, func.count(func.distinct(Company.id)))
        .outerjoin(CompanySource, CompanySource.source_id == Source.id)
        .outerjoin(
            Company,
            (Company.id == CompanySource.company_id) & (Company.merged_into_id.is_(None)),
        )
        .group_by(Source.id)
        .order_by(Source.id.asc())
    )
    result = session.execute(stmt).all()
    items: list[SourceRead] = []
    for source, count in result:
        read = SourceRead.model_validate(source)
        items.append(read.model_copy(update={"company_count": int(count or 0)}))
    return items


@router.get("/districts", response_model=list[DistrictRead])
def list_districts(session: Session = Depends(get_db)) -> list[DistrictRead]:
    stmt = (
        select(District, func.count(Company.id))
        .outerjoin(
            Company,
            (Company.district_id == District.id) & (Company.merged_into_id.is_(None)),
        )
        .group_by(District.id)
        .order_by(District.name.asc())
    )
    result = session.execute(stmt).all()
    items: list[DistrictRead] = []
    for district, count in result:
        read = DistrictRead.model_validate(district)
        items.append(read.model_copy(update={"company_count": int(count or 0)}))
    return items


@router.get("/districts/geojson", response_model=DistrictFeatureCollection)
def districts_geojson(session: Session = Depends(get_db)) -> DistrictFeatureCollection:
    """District boundary polygons as GeoJSON with active company counts."""
    geometry = func.ST_AsGeoJSON(District.geographic_boundary, 6).label("geometry")
    stmt = (
        select(
            District.id,
            District.name,
            District.city,
            District.boundary_source,
            geometry,
            func.count(Company.id),
        )
        .outerjoin(
            Company,
            (Company.district_id == District.id) & (Company.merged_into_id.is_(None)),
        )
        .where(District.geographic_boundary.isnot(None))
        .group_by(District.id)
        .order_by(District.name.asc())
    )
    features: list[DistrictFeature] = []
    for district_id, name, city, boundary_source, raw_geometry, count in session.execute(stmt).all():
        parsed = json.loads(raw_geometry) if isinstance(raw_geometry, str) else raw_geometry
        features.append(
            DistrictFeature(
                id=district_id,
                properties=DistrictFeatureProperties(
                    id=district_id,
                    name=name,
                    city=city,
                    boundary_source=boundary_source,
                    company_count=int(count or 0),
                ),
                geometry=parsed,
            )
        )
    return DistrictFeatureCollection(features=features)
