"""Company export to CSV (UTF-8 BOM) and XLSX."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from io import BytesIO
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Company, CompanySource
from app.models.enums import (
    CATEGORY_LABELS,
    ContactType,
    VerificationStatus,
)
from app.services.companies import (
    CompanyFilters,
    build_company_conditions,
    company_list_options,
    company_order_by,
)

_ILLEGAL_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

EXPORT_COLUMNS = [
    "company_id",
    "name",
    "category",
    "category_label",
    "classification_confidence",
    "classification_source",
    "description",
    "website",
    "website_domain",
    "registration_number",
    "tax_number",
    "address",
    "city",
    "district",
    "latitude",
    "longitude",
    "location_accuracy",
    "location_source",
    "normalized_address",
    "geocoding_provider",
    "geocoded_at",
    "primary_email",
    "emails",
    "primary_phone",
    "phones",
    "websites",
    "other_contacts",
    "sources",
    "source_urls",
    "verification_status",
    "last_verified_at",
    "data_quality_score",
    "needs_review",
    "review_reason",
    "discovery_status",
    "last_discovered_at",
    "created_at",
    "updated_at",
]


def _clean_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, str):
        return _ILLEGAL_XML_CHARS.sub("", value)
    return value


def company_to_row(company: Company) -> dict[str, Any]:
    active = [
        contact
        for contact in company.contacts
        if contact.verification_status != VerificationStatus.INVALID.value
    ]

    def values_of(contact_type: str) -> list[str]:
        seen: list[str] = []
        for contact in active:
            if contact.contact_type == contact_type and contact.value not in seen:
                seen.append(contact.value)
        return seen

    other_types = {
        ContactType.LINKEDIN.value,
        ContactType.FACEBOOK.value,
        ContactType.INSTAGRAM.value,
        ContactType.OTHER.value,
    }
    others = [
        f"{contact.contact_type}: {contact.value}"
        for contact in active
        if contact.contact_type in other_types
    ]
    sources: list[str] = []
    source_urls: list[str] = []
    for link in company.sources:
        if link.source is not None and link.source.name not in sources:
            sources.append(link.source.name)
        if link.source_url and link.source_url not in source_urls:
            source_urls.append(link.source_url)

    row: dict[str, Any] = {
        "company_id": company.id,
        "name": company.name,
        "category": company.category,
        "category_label": CATEGORY_LABELS.get(company.category, company.category),
        "classification_confidence": company.classification_confidence,
        "classification_source": company.classification_source,
        "description": company.description,
        "website": company.website,
        "website_domain": company.website_domain,
        "registration_number": company.registration_number,
        "tax_number": company.tax_number,
        "address": company.address,
        "city": company.city,
        "district": company.district_name,
        "latitude": company.latitude,
        "longitude": company.longitude,
        "location_accuracy": company.location_accuracy,
        "location_source": company.location_source,
        "normalized_address": company.normalized_address,
        "geocoding_provider": company.geocoding_provider,
        "geocoded_at": company.geocoded_at,
        "primary_email": company.primary_email,
        "emails": "; ".join(values_of(ContactType.EMAIL.value)),
        "primary_phone": company.primary_phone,
        "phones": "; ".join(values_of(ContactType.PHONE.value)),
        "websites": "; ".join(values_of(ContactType.WEBSITE.value)),
        "other_contacts": "; ".join(others),
        "sources": "; ".join(sources),
        "source_urls": "; ".join(source_urls),
        "verification_status": company.verification_status,
        "last_verified_at": company.last_verified_at,
        "data_quality_score": company.data_quality_score,
        "needs_review": company.needs_review,
        "review_reason": company.review_reason,
        "discovery_status": company.discovery_status,
        "last_discovered_at": company.last_discovered_at,
        "created_at": company.created_at,
        "updated_at": company.updated_at,
    }
    return {key: _clean_cell(row.get(key)) for key in EXPORT_COLUMNS}


def select_export_companies(
    session: Session,
    filters: CompanyFilters,
    *,
    ids: list[int] | None = None,
) -> tuple[list[Company], int, bool]:
    settings = get_settings()
    conditions = build_company_conditions(filters)
    if ids:
        conditions.append(Company.id.in_(ids))
    order_by = company_order_by(filters.sort_by, filters.sort_order)

    total = int(
        session.scalar(select(func.count()).select_from(Company).where(*conditions)) or 0
    )
    limit = settings.export_max_rows
    stmt = (
        select(Company)
        .where(*conditions)
        .options(*company_list_options())
        .order_by(*order_by)
        .limit(limit)
    )
    companies = list(session.scalars(stmt).unique().all())
    limited = len(companies) < total
    return companies, total, limited


def _rows_payload(companies: list[Company]) -> list[dict[str, Any]]:
    return [company_to_row(company) for company in companies]


def rows_to_csv(rows: list[dict[str, Any]]) -> bytes:
    import pandas as pd

    frame = pd.DataFrame(rows, columns=EXPORT_COLUMNS)
    text = frame.to_csv(index=False, lineterminator="\n")
    return text.encode("utf-8-sig")


def rows_to_xlsx(rows: list[dict[str, Any]]) -> bytes:
    import pandas as pd
    from openpyxl.utils import get_column_letter

    frame = pd.DataFrame(rows, columns=EXPORT_COLUMNS)
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="Companies")
        worksheet = writer.sheets["Companies"]
        worksheet.freeze_panes = "A2"
        for index, column in enumerate(EXPORT_COLUMNS, start=1):
            letter = get_column_letter(index)
            max_len = len(column)
            for cell in worksheet[letter]:
                value = cell.value
                if value is not None:
                    max_len = max(max_len, min(len(str(value)), 80))
            worksheet.column_dimensions[letter].width = min(max(max_len + 2, 10), 60)
    return buffer.getvalue()


def build_export(
    session: Session,
    filters: CompanyFilters,
    *,
    fmt: str,
    ids: list[int] | None = None,
) -> tuple[bytes, str, str, int, int, bool]:
    companies, total, limited = select_export_companies(session, filters, ids=ids)
    rows = _rows_payload(companies)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if fmt == "csv":
        content = rows_to_csv(rows)
        filename = f"novi-sad-companies-{stamp}.csv"
        media_type = "text/csv; charset=utf-8"
    elif fmt == "xlsx":
        content = rows_to_xlsx(rows)
        filename = f"novi-sad-companies-{stamp}.xlsx"
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise ValueError(f"Unsupported export format: {fmt}")
    return content, filename, media_type, len(rows), total, limited
