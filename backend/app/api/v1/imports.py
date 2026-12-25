"""Import preview, commit, history and error report endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.db.session import get_db
from app.schemas.common import Page
from app.schemas.imports import (
    ImportBatchDetail,
    ImportBatchSummary,
    ImportBatchUpdate,
    ImportErrorsResponse,
)
from app.services import imports as service

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post(
    "/preview",
    response_model=ImportBatchDetail,
    status_code=status.HTTP_201_CREATED,
)
async def preview_import(
    file: UploadFile = File(...),
    mapping: str | None = Form(default=None),
    mode: str | None = Form(default=None),
    session: Session = Depends(get_db),
) -> ImportBatchDetail:
    """Upload a CSV, JSON or XLSX file and evaluate it without changing companies."""
    settings = get_settings()
    data = await file.read(settings.import_max_bytes + 1)
    if len(data) > settings.import_max_bytes:
        raise ValidationError(
            f"The file is too large. Maximum allowed size is "
            f"{settings.import_max_bytes} bytes.",
            details={"max_bytes": settings.import_max_bytes, "size": len(data)},
        )
    return service.create_preview(
        session,
        filename=file.filename,
        data=data,
        mapping_text=mapping,
        mode=mode,
    )


@router.get("", response_model=Page[ImportBatchSummary])
def list_imports(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    session: Session = Depends(get_db),
) -> Page[ImportBatchSummary]:
    """List import batches, newest first."""
    return service.list_imports(
        session, status=status_filter, page=page, page_size=page_size
    )


@router.get("/{batch_id}", response_model=ImportBatchDetail)
def get_import(batch_id: int, session: Session = Depends(get_db)) -> ImportBatchDetail:
    """One import batch with its stored preview, mapping and commit result."""
    return service.get_import_detail(session, batch_id)


@router.patch("/{batch_id}", response_model=ImportBatchDetail)
def update_import(
    batch_id: int,
    payload: ImportBatchUpdate,
    session: Session = Depends(get_db),
) -> ImportBatchDetail:
    """Change mapping or mode of a previewed batch and re-evaluate it."""
    return service.update_import_preview(session, batch_id, payload)


@router.post("/{batch_id}/commit", response_model=ImportBatchDetail)
def commit_import(
    batch_id: int, session: Session = Depends(get_db)
) -> ImportBatchDetail:
    """Apply a previewed batch. Committing an already committed batch is idempotent."""
    return service.commit_import(session, batch_id)


@router.get("/{batch_id}/errors", response_model=ImportErrorsResponse)
def get_import_errors(
    batch_id: int,
    include_warnings: bool = Query(default=True),
    session: Session = Depends(get_db),
) -> ImportErrorsResponse:
    """Row-level errors, skips, flags and warnings for an import batch."""
    return service.get_import_errors(
        session, batch_id, include_warnings=include_warnings
    )


@router.get("/{batch_id}/errors.csv")
def download_import_errors_csv(
    batch_id: int,
    include_warnings: bool = Query(default=True),
    session: Session = Depends(get_db),
) -> Response:
    """Download the import error report as UTF-8 CSV (Excel-compatible BOM)."""
    content, filename, item_count = service.build_errors_csv(
        session, batch_id, include_warnings=include_warnings
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Rows": str(item_count),
    }
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )
