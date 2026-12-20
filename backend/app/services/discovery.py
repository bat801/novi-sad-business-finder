"""Discovery run API service: catalog, validation, creation, retry and cancel."""

from __future__ import annotations

import logging
import math
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.discovery.engine import (
    refresh_progress,
    sync_run_counts,
)
from app.discovery.registry import registry
from app.models import Company, DiscoveryRun, DiscoveryRunCompany, DiscoveryRunStep
from app.models.enums import (
    ACTIVE_RUN_STATUSES,
    DISCOVERY_ENRICHMENT_COMPLETE_STATUSES,
    DiscoveryRunStatus,
    RunStepStatus,
)
from app.schemas.common import Page
from app.schemas.discovery import (
    AdapterMetadataRead,
    DiscoveredCompanyRead,
    DiscoveryRunCreate,
    DiscoveryRunDetail,
    DiscoveryRunSummary,
    DiscoveryStepRead,
)
from app.services.audit import utcnow

logger = logging.getLogger("app.discovery.service")

DEFAULT_RUN_PAGE_SIZE = 20
RUN_STATUS_VALUES = {item.value for item in DiscoveryRunStatus}
RETRYABLE_RUN_STATUSES = {
    DiscoveryRunStatus.FAILED.value,
    DiscoveryRunStatus.COMPLETED_WITH_ERRORS.value,
}


def resolve_enrich_websites(options: dict[str, Any], settings=None) -> bool:
    """Resolve the run-level website enrichment flag from stored options."""
    value = options.get("enrich_websites")
    if isinstance(value, bool):
        return value
    settings = settings or get_settings()
    return bool(settings.discovery_default_enrich_websites)


def _initial_progress(
    total_sources: int, message: str, *, enrich_websites: bool = False
) -> dict[str, Any]:
    return {
        "stage": "queued",
        "total_sources": total_sources,
        "completed_sources": 0,
        "failed_sources": 0,
        "processed_sources": 0,
        "processed_records": 0,
        "current_source": None,
        "enrichment_enabled": bool(enrich_websites),
        "enrichment_total": 0,
        "enrichment_processed": 0,
        "enrichment_completed": 0,
        "enrichment_needs_review": 0,
        "enrichment_failed": 0,
        "enrichment_skipped": 0,
        "current_enrichment": None,
        "warnings": [],
        "errors": [],
        "message": message,
    }


def list_source_catalog() -> list[AdapterMetadataRead]:
    settings = get_settings()
    return [AdapterMetadataRead.model_validate(meta) for meta in registry.metadata(settings)]


def _can_retry(run: DiscoveryRun, steps: list[DiscoveryRunStep]) -> bool:
    return run.status in RETRYABLE_RUN_STATUSES and any(
        step.status == RunStepStatus.FAILED.value for step in steps
    )


def _can_cancel(run: DiscoveryRun) -> bool:
    return run.status in ACTIVE_RUN_STATUSES and not bool(run.cancel_requested)


def _summary_from_orm(
    run: DiscoveryRun, steps: list[DiscoveryRunStep]
) -> DiscoveryRunSummary:
    return DiscoveryRunSummary(
        id=run.id,
        run_name=run.run_name,
        target_city=run.target_city,
        selected_categories=list(run.selected_categories or []),
        selected_sources=list(run.selected_sources or []),
        options=dict(run.options or {}),
        status=run.status,
        progress=dict(run.progress or {}),
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        discovered_count=run.discovered_count,
        new_company_count=run.new_company_count,
        updated_company_count=run.updated_company_count,
        duplicate_count=run.duplicate_count,
        failed_count=run.failed_count,
        ignored_count=run.ignored_count,
        error_summary=run.error_summary,
        cancel_requested=bool(run.cancel_requested),
        can_retry=_can_retry(run, steps),
        can_cancel=_can_cancel(run),
    )


def _steps_read(steps: list[DiscoveryRunStep]) -> list[DiscoveryStepRead]:
    settings = get_settings()
    display_names: dict[str, str | None] = {}
    items: list[DiscoveryStepRead] = []
    for step in sorted(steps, key=lambda item: item.id):
        adapter = registry.get_by_source_name(step.source_name)
        if step.source_name not in display_names:
            if adapter is not None:
                display_names[step.source_name] = adapter.metadata(settings).display_name
            else:
                display_names[step.source_name] = None
        items.append(
            DiscoveryStepRead(
                id=step.id,
                source_name=step.source_name,
                adapter_id=adapter.adapter_id if adapter is not None else None,
                display_name=display_names[step.source_name],
                status=step.status,
                attempts=step.attempts,
                started_at=step.started_at,
                completed_at=step.completed_at,
                discovered_count=step.discovered_count,
                new_count=step.new_count,
                updated_count=step.updated_count,
                duplicate_count=step.duplicate_count,
                ignored_count=step.ignored_count,
                failed_count=step.failed_count,
                error_message=step.error_message,
            )
        )
    return items


def _discovered_companies(session: Session, run_id: int) -> list[DiscoveredCompanyRead]:
    rows = session.execute(
        select(DiscoveryRunCompany, Company)
        .join(Company, Company.id == DiscoveryRunCompany.company_id)
        .where(DiscoveryRunCompany.run_id == run_id)
        .order_by(DiscoveryRunCompany.id.asc())
    ).all()
    items: list[DiscoveredCompanyRead] = []
    for link, company in rows:
        items.append(
            DiscoveredCompanyRead(
                company_id=company.id,
                name=company.name,
                category=company.category,
                category_label=company.category_label,
                city=company.city,
                website=company.website,
                verification_status=company.verification_status,
                data_quality_score=company.data_quality_score,
                needs_review=company.needs_review,
                is_new=link.is_new,
                enrichment_status=link.enrichment_status,
                enrichment_error=link.enrichment_error,
                enriched_at=link.enriched_at,
                linked_at=link.created_at,
            )
        )
    return items


def get_run_detail(session: Session, run_id: int) -> DiscoveryRunDetail:
    session.expire_all()
    run = session.scalar(
        select(DiscoveryRun)
        .where(DiscoveryRun.id == run_id)
        .options(selectinload(DiscoveryRun.steps))
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise NotFoundError(f"Discovery run {run_id} not found")
    steps = list(run.steps)
    summary = _summary_from_orm(run, steps)
    return DiscoveryRunDetail(
        **summary.model_dump(),
        steps=_steps_read(steps),
        companies=_discovered_companies(session, run.id),
    )


def list_runs(
    session: Session,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = DEFAULT_RUN_PAGE_SIZE,
) -> Page[DiscoveryRunSummary]:
    settings = get_settings()
    if status is not None:
        status = status.strip().lower()
        if status not in RUN_STATUS_VALUES:
            raise ValidationError(
                f"Unknown discovery run status filter: {status}. "
                f"Allowed: {', '.join(sorted(RUN_STATUS_VALUES))}"
            )
    page = max(1, int(page or 1))
    size = max(1, min(int(page_size or DEFAULT_RUN_PAGE_SIZE), settings.max_page_size))

    conditions = []
    if status:
        conditions.append(DiscoveryRun.status == status)
    total = int(
        session.scalar(select(func.count()).select_from(DiscoveryRun).where(*conditions)) or 0
    )
    stmt = (
        select(DiscoveryRun)
        .where(*conditions)
        .options(selectinload(DiscoveryRun.steps))
        .order_by(DiscoveryRun.created_at.desc(), DiscoveryRun.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    runs = list(session.scalars(stmt).unique().all())
    pages = math.ceil(total / size) if total else 0
    return Page[DiscoveryRunSummary](
        items=[_summary_from_orm(run, list(run.steps)) for run in runs],
        total=total,
        page=page,
        page_size=size,
        pages=pages,
    )


def _mark_queue_failed(session: Session, run_id: int) -> None:
    try:
        session.rollback()
        session.expire_all()
        run = session.scalar(
            select(DiscoveryRun)
            .where(DiscoveryRun.id == run_id)
            .options(selectinload(DiscoveryRun.steps))
            .execution_options(populate_existing=True)
        )
        if run is None or run.status not in ACTIVE_RUN_STATUSES:
            return
        steps = list(run.steps)
        now = utcnow()
        for step in steps:
            if step.status == RunStepStatus.PENDING.value:
                step.status = RunStepStatus.SKIPPED.value
                step.completed_at = now
        run.status = DiscoveryRunStatus.FAILED.value
        run.completed_at = now
        run.error_summary = "Discovery run could not be queued: the background queue is unavailable."
        run.celery_task_id = None
        sync_run_counts(run, steps)
        refresh_progress(
            run,
            steps,
            stage=DiscoveryRunStatus.FAILED.value,
            current_source=None,
            message=(
                "Discovery run could not be queued for background execution. "
                "Check that Redis and the Celery worker are running."
            ),
        )
        session.commit()
    except Exception:  # noqa: BLE001 - best-effort failure bookkeeping
        session.rollback()
        logger.exception("Could not record queue failure for discovery run %s", run_id)


def _queue_run(session: Session, run_id: int) -> None:
    from app.workers.tasks import execute_discovery_run

    try:
        task = execute_discovery_run.delay(run_id)
    except Exception as exc:  # noqa: BLE001 - broker or dispatch failure
        logger.warning(
            "Could not queue discovery run %s (%s)",
            run_id,
            type(exc).__name__,
            extra={"event": "discovery_queue_failed", "run_id": run_id},
        )
        _mark_queue_failed(session, run_id)
        raise AppError(
            "The discovery run could not be queued for background execution. "
            "The background queue may be unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="queue_unavailable",
            details={"run_id": run_id},
        ) from exc

    task_id = getattr(task, "id", None)
    if task_id:
        try:
            session.expire_all()
            run = session.get(DiscoveryRun, run_id)
            if run is not None:
                run.celery_task_id = str(task_id)[:100]
                session.commit()
        except Exception:  # noqa: BLE001 - task id persistence is non-critical
            session.rollback()
            logger.warning("Could not persist Celery task id for discovery run %s", run_id)
    session.expire_all()


def _validate_create(session: Session, payload: DiscoveryRunCreate):
    settings = get_settings()
    target_city = payload.target_city or settings.target_city
    if target_city.casefold() != settings.target_city.casefold():
        raise ValidationError(
            f"Only the configured target city ({settings.target_city}) is supported",
            details={"field": "target_city"},
        )

    adapters = []
    for adapter_id in payload.selected_sources:
        adapter = registry.get(adapter_id)
        if adapter is None:
            raise ValidationError(
                f"Unknown discovery source '{adapter_id}'",
                details={"field": "selected_sources", "source": adapter_id},
            )
        if not adapter.is_available(settings):
            note = adapter.availability_note(settings) or "not available in this configuration"
            raise ValidationError(
                f"Discovery source '{adapter_id}' is not available: {note}",
                details={"field": "selected_sources", "source": adapter_id},
            )
        adapters.append(adapter)

    categories: list[str] = []
    for category in payload.categories:
        if category not in categories:
            categories.append(category)
    if not categories:
        raise ValidationError("At least one target category must be selected")

    options = payload.options.model_dump(exclude_none=True)
    return target_city, adapters, categories, options


def create_run(session: Session, payload: DiscoveryRunCreate) -> DiscoveryRunDetail:
    target_city, adapters, categories, options = _validate_create(session, payload)
    run = DiscoveryRun(
        run_name=payload.run_name,
        target_city=target_city,
        selected_categories=categories,
        selected_sources=[adapter.adapter_id for adapter in adapters],
        options=options,
        status=DiscoveryRunStatus.PENDING.value,
        progress=_initial_progress(
            len(adapters),
            "Run queued; waiting for a background worker.",
            enrich_websites=resolve_enrich_websites(options),
        ),
        cancel_requested=False,
    )
    session.add(run)
    session.flush()
    for adapter in adapters:
        session.add(
            DiscoveryRunStep(
                run_id=run.id,
                source_name=adapter.source_name,
                status=RunStepStatus.PENDING.value,
            )
        )
    run_id = run.id
    session.commit()
    _queue_run(session, run_id)
    return get_run_detail(session, run_id)


def retry_run(session: Session, run_id: int) -> DiscoveryRunDetail:
    run = session.scalar(
        select(DiscoveryRun)
        .where(DiscoveryRun.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise NotFoundError(f"Discovery run {run_id} not found")
    steps = list(
        session.scalars(
            select(DiscoveryRunStep)
            .where(DiscoveryRunStep.run_id == run_id)
            .order_by(DiscoveryRunStep.id.asc())
            .execution_options(populate_existing=True)
        ).all()
    )
    if run.status in ACTIVE_RUN_STATUSES:
        raise ConflictError("Discovery run is still active and cannot be retried")
    if run.status not in RETRYABLE_RUN_STATUSES:
        raise ConflictError(
            f"Discovery run with status '{run.status}' cannot be retried"
        )
    if not any(step.status == RunStepStatus.FAILED.value for step in steps):
        raise ConflictError("Discovery run has no failed sources to retry")

    for step in steps:
        if step.status != RunStepStatus.FAILED.value:
            continue
        step.status = RunStepStatus.PENDING.value
        step.started_at = None
        step.completed_at = None
        step.error_message = None
        step.discovered_count = 0
        step.new_count = 0
        step.updated_count = 0
        step.duplicate_count = 0
        step.ignored_count = 0
        step.failed_count = 0

    completed = sum(1 for step in steps if step.status == RunStepStatus.COMPLETED.value)
    # Non-completed enrichment links are queued again; completed links are skipped.
    links = list(
        session.scalars(
            select(DiscoveryRunCompany)
            .where(DiscoveryRunCompany.run_id == run_id)
            .order_by(DiscoveryRunCompany.id.asc())
            .execution_options(populate_existing=True)
        ).all()
    )
    for link in links:
        if link.enrichment_status in DISCOVERY_ENRICHMENT_COMPLETE_STATUSES:
            continue
        if link.enrichment_status is None or link.enrichment_status == "source_ingested":
            continue
        link.enrichment_status = "source_ingested"
        link.enrichment_error = None
    run.status = DiscoveryRunStatus.PENDING.value
    run.started_at = None
    run.completed_at = None
    run.error_summary = None
    run.cancel_requested = False
    run.celery_task_id = None
    sync_run_counts(run, steps)
    progress = _initial_progress(
        len(steps),
        "Failed sources queued for retry; completed sources are kept.",
        enrich_websites=resolve_enrich_websites(dict(run.options or {})),
    )
    progress["completed_sources"] = completed
    progress["processed_sources"] = completed
    run.progress = progress
    session.commit()
    _queue_run(session, run_id)
    return get_run_detail(session, run_id)


def cancel_run(session: Session, run_id: int) -> DiscoveryRunDetail:
    run = session.scalar(
        select(DiscoveryRun)
        .where(DiscoveryRun.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise NotFoundError(f"Discovery run {run_id} not found")
    if run.status not in ACTIVE_RUN_STATUSES:
        raise ConflictError(
            f"Discovery run with status '{run.status}' is not active and cannot be cancelled"
        )

    if run.status == DiscoveryRunStatus.PENDING.value:
        steps = list(
            session.scalars(
                select(DiscoveryRunStep)
                .where(DiscoveryRunStep.run_id == run_id)
                .order_by(DiscoveryRunStep.id.asc())
                .execution_options(populate_existing=True)
            ).all()
        )
        now = utcnow()
        for step in steps:
            if step.status == RunStepStatus.PENDING.value:
                step.status = RunStepStatus.SKIPPED.value
                step.completed_at = now
        run.status = DiscoveryRunStatus.CANCELLED.value
        run.cancel_requested = True
        run.completed_at = now
        run.error_summary = None
        sync_run_counts(run, steps)
        refresh_progress(
            run,
            steps,
            stage=DiscoveryRunStatus.CANCELLED.value,
            current_source=None,
            message="Discovery run was cancelled before it started.",
        )
        session.commit()
        return get_run_detail(session, run_id)

    # Running: cooperative cancellation. The worker checks this flag before the
    # next source and before every record; the API request returns immediately.
    if not run.cancel_requested:
        run.cancel_requested = True
        progress = dict(run.progress or {})
        progress["message"] = (
            "Cancellation requested; the worker will stop after the current record."
        )
        run.progress = progress
        session.commit()
    return get_run_detail(session, run_id)
