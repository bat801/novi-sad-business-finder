"""Reference data endpoints: sources and districts."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Company, CompanySource, District, Source
from app.schemas.company import DistrictRead, SourceRead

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
