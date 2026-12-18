"""Export endpoints: CSV (UTF-8 BOM) and XLSX."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_company_filters, parse_ids
from app.db.session import get_db
from app.services import export as export_service
from app.services.companies import CompanyFilters

router = APIRouter(prefix="/export", tags=["export"])


def _build_response(session: Session, filters: CompanyFilters, ids: list[int], fmt: str) -> Response:
    content, filename, media_type, exported, total, limited = export_service.build_export(
        session, filters, fmt=fmt, ids=ids or None
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Rows": str(exported),
        "X-Export-Total": str(total),
        "X-Export-Limited": "true" if limited else "false",
    }
    return Response(content=content, media_type=media_type, headers=headers)


@router.get("/companies.csv")
def export_companies_csv(
    filters: CompanyFilters = Depends(get_company_filters),
    ids: list[str] | None = Query(default=None),
    session: Session = Depends(get_db),
) -> Response:
    return _build_response(session, filters, parse_ids(ids), "csv")


@router.get("/companies.xlsx")
def export_companies_xlsx(
    filters: CompanyFilters = Depends(get_company_filters),
    ids: list[str] | None = Query(default=None),
    session: Session = Depends(get_db),
) -> Response:
    return _build_response(session, filters, parse_ids(ids), "xlsx")
