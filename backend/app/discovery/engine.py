"""Discovery run execution engine.

Executes a persisted :class:`DiscoveryRun` step by step in a Celery worker
(or synchronously in eager test mode). Each source is isolated: adapter or
record failures are recorded on the step/run and the remaining sources still
run. Cancellation is cooperative and checked before every source and before
every ingested record. Per-record database sessions keep transactions short
so partial results survive failures and cancellation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import SessionLocal
from app.discovery.base import (
    AdapterError,
    AdapterResult,
    DiscoveredRecord,
    DiscoveryRequest,
)
from app.discovery.ingest import IngestOutcome, ingest_record
from app.discovery.registry import registry
from app.models import DiscoveryRun, DiscoveryRunCompany, DiscoveryRunStep, Source
from app.models.enums import (
    ACTIVE_RUN_STATUSES,
    DiscoveryEnrichmentStatus,
    DiscoveryRunStatus,
    RunStepStatus,
)
from app.services.audit import utcnow

logger = logging.getLogger("app.discovery.engine")

MAX_PROGRESS_WARNINGS = 20
MAX_PROGRESS_ERRORS = 25
MAX_ERROR_MESSAGE = 2000
WIDER_SCOPE_PADDING_DEGREES = 0.15

_STEP_COUNT_FIELDS = (
    "discovered_count",
    "new_count",
    "updated_count",
    "duplicate_count",
    "ignored_count",
    "failed_count",
)
_RUN_COUNT_FIELDS = {
    "discovered_count": "discovered_count",
    "new_count": "new_company_count",
    "updated_count": "updated_company_count",
    "duplicate_count": "duplicate_count",
    "ignored_count": "ignored_count",
    "failed_count": "failed_count",
}


@dataclass
class RunExecution:
    run_id: int
    status: str
    processed_records: int = 0
    error: str | None = None


def build_discovery_request(settings: Settings, run: DiscoveryRun) -> DiscoveryRequest:
    """Build the adapter request for a run, expanding the bbox for wider scope."""
    options = dict(run.options or {})
    south, west, north, east = settings.city_bbox
    if options.get("geographic_scope") == "wider":
        south = max(-90.0, south - WIDER_SCOPE_PADDING_DEGREES)
        west = max(-180.0, west - WIDER_SCOPE_PADDING_DEGREES)
        north = min(90.0, north + WIDER_SCOPE_PADDING_DEGREES)
        east = min(180.0, east + WIDER_SCOPE_PADDING_DEGREES)
    return DiscoveryRequest(
        target_city=run.target_city,
        categories=tuple(run.selected_categories or []),
        bbox=(south, west, north, east),
        options=options,
        target_country_code=settings.target_country_code,
    )


def sync_run_counts(run: DiscoveryRun, steps: list[DiscoveryRunStep]) -> None:
    """Run totals are always the sum of their step counters."""
    for step_field, run_field in _RUN_COUNT_FIELDS.items():
        setattr(
            run,
            run_field,
            sum(int(getattr(step, step_field) or 0) for step in steps),
        )


def _refresh_progress(
    run: DiscoveryRun,
    steps: list[DiscoveryRunStep],
    *,
    stage: str,
    current_source: str | None,
    message: str,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
) -> None:
    progress = dict(run.progress or {})
    existing_warnings = list(progress.get("warnings") or [])
    existing_errors = list(progress.get("errors") or [])
    for warning in warnings or []:
        text = str(warning).strip()[:500]
        if text and text not in existing_warnings:
            existing_warnings.append(text)
    for error in errors or []:
        text = str(error).strip()[:500]
        if text and text not in existing_errors:
            existing_errors.append(text)
    progress.update(
        {
            "stage": stage,
            "total_sources": len(steps),
            "completed_sources": sum(
                1 for step in steps if step.status == RunStepStatus.COMPLETED.value
            ),
            "failed_sources": sum(
                1 for step in steps if step.status == RunStepStatus.FAILED.value
            ),
            "processed_sources": sum(
                1
                for step in steps
                if step.status
                in {
                    RunStepStatus.COMPLETED.value,
                    RunStepStatus.FAILED.value,
                    RunStepStatus.SKIPPED.value,
                }
            ),
            "processed_records": sum(
                int(step.discovered_count or 0) + int(step.failed_count or 0) for step in steps
            ),
            "current_source": current_source,
            "warnings": existing_warnings[-MAX_PROGRESS_WARNINGS:],
            "errors": existing_errors[-MAX_PROGRESS_ERRORS:],
            "message": message[:500],
        }
    )
    run.progress = progress


def cancel_requested_now(session: Session, run_id: int) -> bool:
    """Read the cancellation flag freshly from the database (no stale identity map)."""
    return bool(
        session.scalar(select(DiscoveryRun.cancel_requested).where(DiscoveryRun.id == run_id))
    )


_EMPTY_ENRICHMENT_PROGRESS: dict[str, object] = {
    "enrichment_total": 0,
    "enrichment_processed": 0,
    "enrichment_completed": 0,
    "enrichment_needs_review": 0,
    "enrichment_failed": 0,
    "enrichment_skipped": 0,
    "current_enrichment": None,
}


def _resolve_enrich_websites(options: dict[str, object], settings: Settings) -> bool:
    value = options.get("enrich_websites")
    if isinstance(value, bool):
        return value
    return bool(settings.discovery_default_enrich_websites)


def _ensure_enrichment_progress(run: DiscoveryRun, enabled: bool) -> None:
    progress = dict(run.progress or {})
    progress["enrichment_enabled"] = bool(enabled)
    for key, default in _EMPTY_ENRICHMENT_PROGRESS.items():
        progress.setdefault(key, default)
    if not enabled:
        progress["current_enrichment"] = None
    run.progress = progress


def _refresh_enrichment_progress(
    run: DiscoveryRun,
    steps: list[DiscoveryRunStep],
    *,
    total: int,
    processed: int,
    completed: int,
    needs_review: int,
    failed: int,
    skipped: int,
    current: str | None,
    message: str,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
) -> None:
    progress = dict(run.progress or {})
    progress.update(
        {
            "enrichment_enabled": True,
            "enrichment_total": total,
            "enrichment_processed": processed,
            "enrichment_completed": completed,
            "enrichment_needs_review": needs_review,
            "enrichment_failed": failed,
            "enrichment_skipped": skipped,
            "current_enrichment": current,
        }
    )
    run.progress = progress
    _refresh_progress(
        run,
        steps,
        stage="enriching",
        current_source=None,
        message=message,
        warnings=warnings,
        errors=errors,
    )


def _mark_enrichment_link(
    link: DiscoveryRunCompany, status_value: str, error: str | None, when
) -> None:
    link.enrichment_status = status_value
    link.enrichment_error = error[:1000] if error else None
    link.enriched_at = when


def _run_enrichment_phase(
    session: Session,
    run: DiscoveryRun,
    steps: list[DiscoveryRunStep],
    *,
    settings: Settings,
) -> bool:
    """Enrich websites for eligible run-company links; returns True when cancelled."""
    from app.services import website_enrichment as enrichment

    links = list(
        session.scalars(
            select(DiscoveryRunCompany)
            .where(
                DiscoveryRunCompany.run_id == run.id,
                or_(
                    DiscoveryRunCompany.enrichment_status.is_(None),
                    DiscoveryRunCompany.enrichment_status
                    == DiscoveryEnrichmentStatus.SOURCE_INGESTED.value,
                ),
            )
            .order_by(DiscoveryRunCompany.id.asc())
            .execution_options(populate_existing=True)
        ).all()
    )
    total = len(links)
    if total == 0:
        _refresh_enrichment_progress(
            run,
            steps,
            total=0,
            processed=0,
            completed=0,
            needs_review=0,
            failed=0,
            skipped=0,
            current=None,
            message="No companies need website enrichment for this run.",
        )
        session.commit()
        return False

    processed = 0
    completed = 0
    needs_review = 0
    failed = 0
    skipped = 0
    attempts = 0
    limit = max(0, int(settings.discovery_enrichment_limit or 0))

    def check_cancel() -> bool:
        cancel_session = SessionLocal()
        try:
            return cancel_requested_now(cancel_session, run.id)
        finally:
            cancel_session.close()

    _refresh_enrichment_progress(
        run,
        steps,
        total=total,
        processed=processed,
        completed=completed,
        needs_review=needs_review,
        failed=failed,
        skipped=skipped,
        current=None,
        message=f"Enriching company websites (0/{total})...",
    )
    session.commit()

    for index, link in enumerate(links):
        if cancel_requested_now(session, run.id):
            now = utcnow()
            for remaining in links[index:]:
                _mark_enrichment_link(
                    remaining,
                    DiscoveryEnrichmentStatus.WEBSITE_CANCELLED.value,
                    "Cancelled before enrichment started",
                    now,
                )
                skipped += 1
                processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message="Discovery run was cancelled; website enrichment stopped.",
            )
            session.commit()
            return True

        prep = enrichment.inspect_discovery_enrichment(link.company_id)
        label = prep.company_name or f"Company #{link.company_id}"
        if prep.outcome == "no_website":
            _mark_enrichment_link(
                link,
                DiscoveryEnrichmentStatus.WEBSITE_SKIPPED_NO_WEBSITE.value,
                prep.error_message,
                utcnow(),
            )
            skipped += 1
            processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message=f"Skipped {label}: no website available ({processed}/{total}).",
            )
            session.commit()
            continue
        if prep.outcome != "ready" or not prep.website_url or not prep.website_domain:
            error_message = prep.error_message or "Website enrichment could not be started."
            _mark_enrichment_link(
                link,
                DiscoveryEnrichmentStatus.WEBSITE_FAILED.value,
                error_message,
                utcnow(),
            )
            failed += 1
            processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message=f"Website enrichment failed for {label} ({processed}/{total}).",
                errors=[f"Website enrichment failed for {label}: {error_message}"],
            )
            session.commit()
            continue
        if limit and attempts >= limit:
            _mark_enrichment_link(
                link,
                DiscoveryEnrichmentStatus.WEBSITE_SKIPPED_LIMIT.value,
                "Skipped: the per-run website enrichment limit was reached.",
                utcnow(),
            )
            skipped += 1
            processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message=f"Skipped {label}: website enrichment limit reached ({processed}/{total}).",
            )
            session.commit()
            continue

        _refresh_enrichment_progress(
            run,
            steps,
            total=total,
            processed=processed,
            completed=completed,
            needs_review=needs_review,
            failed=failed,
            skipped=skipped,
            current=label,
            message=f"Enriching {label} ({processed}/{total})...",
        )
        session.commit()

        created = enrichment.create_discovery_enrichment_job(
            link.company_id,
            discovery_run_id=run.id,
            website_url=prep.website_url,
            website_domain=prep.website_domain,
        )
        if created.outcome != "ready" or created.job_id is None:
            error_message = created.error_message or "Website enrichment could not be started."
            _mark_enrichment_link(
                link,
                DiscoveryEnrichmentStatus.WEBSITE_FAILED.value,
                error_message,
                utcnow(),
            )
            failed += 1
            processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message=f"Website enrichment failed for {label} ({processed}/{total}).",
                errors=[f"Website enrichment failed for {label}: {error_message}"],
            )
            session.commit()
            continue

        attempts += 1
        outcome = enrichment.execute_enrichment_job(
            created.job_id, cancel_check=check_cancel
        )
        finished_at = outcome.completed_at or utcnow()
        if outcome.status == "completed":
            processed += 1
            if outcome.identity_matched:
                completed += 1
                _mark_enrichment_link(
                    link, DiscoveryEnrichmentStatus.WEBSITE_ENRICHED.value, None, finished_at
                )
            else:
                needs_review += 1
                _mark_enrichment_link(
                    link,
                    DiscoveryEnrichmentStatus.WEBSITE_NEEDS_REVIEW.value,
                    None,
                    finished_at,
                )
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=label,
                message=f"Enriched {label} ({processed}/{total}).",
            )
            session.commit()
            continue
        if outcome.status == "cancelled":
            _mark_enrichment_link(
                link,
                DiscoveryEnrichmentStatus.WEBSITE_CANCELLED.value,
                outcome.error_message or "Website enrichment was cancelled.",
                finished_at,
            )
            skipped += 1
            processed += 1
            now = utcnow()
            for remaining in links[index + 1 :]:
                _mark_enrichment_link(
                    remaining,
                    DiscoveryEnrichmentStatus.WEBSITE_CANCELLED.value,
                    "Cancelled before enrichment started",
                    now,
                )
                skipped += 1
                processed += 1
            _refresh_enrichment_progress(
                run,
                steps,
                total=total,
                processed=processed,
                completed=completed,
                needs_review=needs_review,
                failed=failed,
                skipped=skipped,
                current=None,
                message="Discovery run was cancelled; website enrichment stopped.",
            )
            session.commit()
            return True

        error_message = (
            outcome.error_message or outcome.error_code or "Website enrichment failed."
        )
        _mark_enrichment_link(
            link,
            DiscoveryEnrichmentStatus.WEBSITE_FAILED.value,
            error_message,
            finished_at,
        )
        failed += 1
        processed += 1
        _refresh_enrichment_progress(
            run,
            steps,
            total=total,
            processed=processed,
            completed=completed,
            needs_review=needs_review,
            failed=failed,
            skipped=skipped,
            current=None,
            message=f"Website enrichment failed for {label} ({processed}/{total}).",
            errors=[f"Website enrichment failed for {label}: {error_message}"],
        )
        session.commit()

    _refresh_enrichment_progress(
        run,
        steps,
        total=total,
        processed=processed,
        completed=completed,
        needs_review=needs_review,
        failed=failed,
        skipped=skipped,
        current=None,
        message=(
            f"Website enrichment finished: {completed} enriched, {needs_review} need review, "
            f"{failed} failed, {skipped} skipped."
        ),
    )
    session.commit()
    return False


def _load_run(session: Session, run_id: int) -> DiscoveryRun | None:
    return session.scalar(
        select(DiscoveryRun)
        .where(DiscoveryRun.id == run_id)
        .options(selectinload(DiscoveryRun.steps))
        .execution_options(populate_existing=True)
    )


def _safe_record_error(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message[:300]
    return f"Unexpected ingestion error ({type(exc).__name__})"


def _ingest_record(
    run_id: int,
    *,
    adapter_id: str,
    source_id: int,
    record: DiscoveredRecord,
) -> IngestOutcome:
    """Ingest one record and link it to the run in its own transaction."""
    session = SessionLocal()
    try:
        source = session.get(Source, source_id)
        if source is None:
            raise AdapterError("Discovery source row is missing", code="configuration_error")
        outcome = ingest_record(session, record=record, adapter_id=adapter_id, source=source)
        link = session.scalar(
            select(DiscoveryRunCompany).where(
                DiscoveryRunCompany.run_id == run_id,
                DiscoveryRunCompany.company_id == outcome.company_id,
            )
        )
        now = utcnow()
        if link is None:
            session.add(
                DiscoveryRunCompany(
                    run_id=run_id,
                    company_id=outcome.company_id,
                    is_new=outcome.is_new,
                    enriched_at=now,
                    enrichment_status="source_ingested",
                )
            )
        else:
            link.is_new = bool(link.is_new or outcome.is_new)
            link.enriched_at = now
            link.enrichment_status = "source_ingested"
            link.enrichment_error = None
        session.commit()
        return outcome
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _fail_step(
    session: Session,
    run: DiscoveryRun,
    steps: list[DiscoveryRunStep],
    step: DiscoveryRunStep,
    message: str,
) -> None:
    step.status = RunStepStatus.FAILED.value
    if step.started_at is None:
        step.started_at = utcnow()
    step.completed_at = utcnow()
    step.error_message = message[:MAX_ERROR_MESSAGE]
    sync_run_counts(run, steps)
    _refresh_progress(
        run,
        steps,
        stage="discovering",
        current_source=None,
        message=f"Source {step.source_name} failed; continuing with remaining sources.",
        errors=[f"{step.source_name}: {step.error_message}"],
    )
    session.commit()
    logger.warning(
        "Discovery run %s: source %s failed: %s",
        run.id,
        step.source_name,
        step.error_message,
        extra={"event": "discovery_step_failed", "run_id": run.id, "source": step.source_name},
    )


def _finalize(session: Session, run_id: int) -> RunExecution:
    session.expire_all()
    run = _load_run(session, run_id)
    if run is None:
        return RunExecution(run_id=run_id, status="missing")
    steps = list(run.steps)
    now = utcnow()
    processed_records = sum(
        int(step.discovered_count or 0) + int(step.failed_count or 0) for step in steps
    )

    if cancel_requested_now(session, run_id):
        for step in steps:
            if step.status in {RunStepStatus.PENDING.value, RunStepStatus.RUNNING.value}:
                step.status = RunStepStatus.SKIPPED.value
                step.completed_at = step.completed_at or now
        if _resolve_enrich_websites(dict(run.options or {}), get_settings()):
            pending_links = list(
                session.scalars(
                    select(DiscoveryRunCompany)
                    .where(
                        DiscoveryRunCompany.run_id == run_id,
                        or_(
                            DiscoveryRunCompany.enrichment_status.is_(None),
                            DiscoveryRunCompany.enrichment_status
                            == DiscoveryEnrichmentStatus.SOURCE_INGESTED.value,
                        ),
                    )
                    .execution_options(populate_existing=True)
                ).all()
            )
            for link in pending_links:
                _mark_enrichment_link(
                    link,
                    DiscoveryEnrichmentStatus.WEBSITE_CANCELLED.value,
                    "Cancelled",
                    now,
                )
        run.status = DiscoveryRunStatus.CANCELLED.value
        run.completed_at = now
        run.error_summary = None
        sync_run_counts(run, steps)
        _refresh_progress(
            run,
            steps,
            stage=DiscoveryRunStatus.CANCELLED.value,
            current_source=None,
            message=(
                "Discovery run was cancelled. Records processed before cancellation were kept."
            ),
        )
        session.commit()
        logger.info(
            "Discovery run %s cancelled (%s records processed)",
            run_id,
            processed_records,
            extra={"event": "discovery_run_cancelled", "run_id": run_id},
        )
        return RunExecution(run_id=run_id, status=run.status, processed_records=processed_records)

    failed_steps = [step for step in steps if step.status == RunStepStatus.FAILED.value]
    completed_steps = [step for step in steps if step.status == RunStepStatus.COMPLETED.value]
    sync_run_counts(run, steps)

    if not failed_steps and len(completed_steps) == len(steps):
        status_value = DiscoveryRunStatus.COMPLETED.value
    elif completed_steps:
        status_value = DiscoveryRunStatus.COMPLETED_WITH_ERRORS.value
    else:
        status_value = DiscoveryRunStatus.FAILED.value

    progress = dict(run.progress or {})
    progress_errors = list(progress.get("errors") or [])
    error_parts: list[str] = []
    for step in failed_steps:
        error_parts.append(f"{step.source_name}: {step.error_message or 'Source failed'}")
    if run.failed_count:
        error_parts.append(f"{run.failed_count} record(s) failed to ingest")
    if not error_parts and progress_errors and status_value != DiscoveryRunStatus.COMPLETED.value:
        error_parts.extend(progress_errors[:3])
    summary = "; ".join(error_parts) if error_parts else None

    run.status = status_value
    run.completed_at = now
    run.error_summary = summary[:MAX_ERROR_MESSAGE] if summary else None

    if status_value == DiscoveryRunStatus.COMPLETED.value:
        message = (
            f"Completed: {run.discovered_count} record(s) processed, {run.new_company_count} new "
            f"company(ies), {run.updated_company_count} updated, {run.duplicate_count} possible "
            f"duplicate(s), {run.failed_count} failed record(s)."
        )
    elif status_value == DiscoveryRunStatus.COMPLETED_WITH_ERRORS.value:
        message = (
            f"Completed with errors: {run.discovered_count} record(s) processed, "
            f"{run.new_company_count} new company(ies), {run.updated_company_count} updated, "
            f"{len(failed_steps)} source(s) failed, {run.failed_count} failed record(s)."
        )
    else:
        message = "Discovery run failed: no selected source completed successfully."
    enrichment_total = int(progress.get("enrichment_total") or 0)
    if progress.get("enrichment_enabled") and enrichment_total > 0:
        message = (
            f"{message} Website enrichment: "
            f"{int(progress.get('enrichment_completed') or 0)} enriched, "
            f"{int(progress.get('enrichment_needs_review') or 0)} need review, "
            f"{int(progress.get('enrichment_failed') or 0)} failed, "
            f"{int(progress.get('enrichment_skipped') or 0)} skipped."
        )
    _refresh_progress(
        run,
        steps,
        stage=status_value,
        current_source=None,
        message=message,
    )
    session.commit()
    logger.info(
        "Discovery run %s finished with status %s (%s records, %s new, %s updated, %s failed)",
        run_id,
        status_value,
        run.discovered_count,
        run.new_company_count,
        run.updated_company_count,
        run.failed_count,
        extra={
            "event": "discovery_run_finished",
            "run_id": run_id,
            "status": status_value,
        },
    )
    return RunExecution(run_id=run_id, status=status_value, processed_records=processed_records)


def execute_run(run_id: int) -> RunExecution:
    """Execute a pending/running discovery run to completion (or cancellation)."""
    settings = get_settings()
    session = SessionLocal()
    try:
        run = _load_run(session, run_id)
        if run is None:
            logger.warning("Discovery run %s not found; nothing to execute", run_id)
            return RunExecution(run_id=run_id, status="missing")
        if run.status not in ACTIVE_RUN_STATUSES:
            return RunExecution(run_id=run_id, status=run.status)
        steps = list(run.steps)
        options = dict(run.options or {})
        enrich_enabled = _resolve_enrich_websites(options, settings)

        run.status = DiscoveryRunStatus.RUNNING.value
        if run.started_at is None:
            run.started_at = utcnow()
        run.completed_at = None
        sync_run_counts(run, steps)
        _ensure_enrichment_progress(run, enrich_enabled)
        _refresh_progress(
            run,
            steps,
            stage="discovering",
            current_source=None,
            message="Discovery run started; preparing sources.",
        )
        session.commit()
        logger.info(
            "Discovery run %s started (%s source(s))",
            run_id,
            len(steps),
            extra={"event": "discovery_run_started", "run_id": run_id},
        )

        request = build_discovery_request(settings, run)
        max_records_raw = options.get("max_records_per_source")
        max_records = (
            int(max_records_raw)
            if isinstance(max_records_raw, int) and not isinstance(max_records_raw, bool) and max_records_raw > 0
            else None
        )
        source_ids = {
            source.name: source.id for source in session.scalars(select(Source)).all()
        }

        for step in steps:
            if step.status != RunStepStatus.PENDING.value:
                continue
            if cancel_requested_now(session, run_id):
                return _finalize(session, run_id)

            adapter = registry.get_by_source_name(step.source_name)
            if adapter is None:
                _fail_step(
                    session,
                    run,
                    steps,
                    step,
                    f"No discovery adapter is registered for source '{step.source_name}'",
                )
                continue
            if not adapter.is_available(settings):
                note = adapter.availability_note(settings) or "Source is not available in the current configuration"
                _fail_step(session, run, steps, step, f"Source is unavailable: {note}")
                continue
            source_id = source_ids.get(step.source_name)
            if source_id is None:
                _fail_step(
                    session,
                    run,
                    steps,
                    step,
                    f"Source '{step.source_name}' is not configured in the sources table",
                )
                continue

            step.status = RunStepStatus.RUNNING.value
            step.started_at = utcnow()
            step.completed_at = None
            step.error_message = None
            step.attempts = int(step.attempts or 0) + 1
            _refresh_progress(
                run,
                steps,
                stage="discovering",
                current_source=step.source_name,
                message=f"Discovering from {step.source_name}...",
            )
            session.commit()
            logger.info(
                "Discovery run %s: starting source %s (attempt %s)",
                run_id,
                step.source_name,
                step.attempts,
                extra={
                    "event": "discovery_step_started",
                    "run_id": run_id,
                    "source": step.source_name,
                },
            )

            try:
                result = adapter.discover(request)
                if not isinstance(result, AdapterResult):
                    raise AdapterError("Adapter returned an invalid result object")
            except AdapterError as exc:
                _fail_step(session, run, steps, step, exc.message)
                continue
            except Exception as exc:  # noqa: BLE001 - isolate any adapter failure per source
                logger.exception(
                    "Discovery run %s: adapter %s crashed",
                    run_id,
                    adapter.adapter_id,
                    extra={
                        "event": "discovery_step_crashed",
                        "run_id": run_id,
                        "source": step.source_name,
                    },
                )
                _fail_step(
                    session,
                    run,
                    steps,
                    step,
                    f"Unexpected adapter error ({type(exc).__name__})",
                )
                continue

            warnings = list(result.warnings or [])
            records = list(result.records or [])
            if max_records is not None and len(records) > max_records:
                warnings.append(
                    f"Record list from {step.source_name} was truncated to the configured "
                    f"max_records_per_source limit of {max_records} record(s)."
                )
                records = records[:max_records]
            step.ignored_count = max(0, int(result.ignored_count or 0))
            sync_run_counts(run, steps)
            _refresh_progress(
                run,
                steps,
                stage="discovering",
                current_source=step.source_name,
                message=f"Processing {len(records)} record(s) from {step.source_name}...",
                warnings=warnings,
            )
            session.commit()

            cancelled_mid_step = False
            for index, record in enumerate(records, start=1):
                if cancel_requested_now(session, run_id):
                    cancelled_mid_step = True
                    break
                try:
                    outcome = _ingest_record(
                        run_id,
                        adapter_id=adapter.adapter_id,
                        source_id=source_id,
                        record=record,
                    )
                except Exception as exc:  # noqa: BLE001 - one bad record must not stop the run
                    safe_message = _safe_record_error(exc)
                    if isinstance(exc, AppError):
                        logger.warning(
                            "Discovery run %s: record %s from %s failed: %s",
                            run_id,
                            index,
                            step.source_name,
                            safe_message,
                            extra={
                                "event": "discovery_record_failed",
                                "run_id": run_id,
                                "source": step.source_name,
                            },
                        )
                    else:
                        logger.exception(
                            "Discovery run %s: unexpected error ingesting record %s from %s",
                            run_id,
                            index,
                            step.source_name,
                            extra={
                                "event": "discovery_record_crashed",
                                "run_id": run_id,
                                "source": step.source_name,
                            },
                        )
                    step.failed_count = int(step.failed_count or 0) + 1
                    sync_run_counts(run, steps)
                    _refresh_progress(
                        run,
                        steps,
                        stage="discovering",
                        current_source=step.source_name,
                        message=(
                            f"Processing {step.source_name}: {index} of {len(records)} record(s) "
                            f"handled ({step.failed_count} failed)."
                        ),
                        errors=[f"{step.source_name}: record {index} failed: {safe_message}"],
                    )
                    session.commit()
                    continue

                step.discovered_count = int(step.discovered_count or 0) + 1
                if outcome.is_new:
                    step.new_count = int(step.new_count or 0) + 1
                else:
                    step.updated_count = int(step.updated_count or 0) + 1
                if outcome.duplicate_flagged:
                    step.duplicate_count = int(step.duplicate_count or 0) + 1
                sync_run_counts(run, steps)
                _refresh_progress(
                    run,
                    steps,
                    stage="discovering",
                    current_source=step.source_name,
                    message=(
                        f"Processing {step.source_name}: {index} of {len(records)} record(s) "
                        f"handled."
                    ),
                    warnings=outcome.warnings,
                )
                session.commit()

            if cancelled_mid_step:
                step.status = RunStepStatus.SKIPPED.value
                step.completed_at = utcnow()
                _refresh_progress(
                    run,
                    steps,
                    stage="discovering",
                    current_source=None,
                    message="Cancellation requested; stopping after the last completed record.",
                )
                session.commit()
                return _finalize(session, run_id)

            step.status = RunStepStatus.COMPLETED.value
            step.completed_at = utcnow()
            step.error_message = None
            sync_run_counts(run, steps)
            _refresh_progress(
                run,
                steps,
                stage="discovering",
                current_source=None,
                message=(
                    f"Finished source {step.source_name}: {step.discovered_count} record(s), "
                    f"{step.new_count} new, {step.updated_count} updated, "
                    f"{step.failed_count} failed."
                ),
            )
            session.commit()
            logger.info(
                "Discovery run %s: completed source %s (%s records, %s new, %s updated, %s failed)",
                run_id,
                step.source_name,
                step.discovered_count,
                step.new_count,
                step.updated_count,
                step.failed_count,
                extra={
                    "event": "discovery_step_completed",
                    "run_id": run_id,
                    "source": step.source_name,
                },
            )

        if cancel_requested_now(session, run_id):
            return _finalize(session, run_id)
        if enrich_enabled:
            cancelled_during_enrichment = _run_enrichment_phase(
                session, run, steps, settings=settings
            )
            if cancelled_during_enrichment:
                return _finalize(session, run_id)
        return _finalize(session, run_id)
    finally:
        session.close()


def mark_run_crashed(run_id: int, error_type: str) -> None:
    """Best-effort failure bookkeeping when ``execute_run`` itself crashes."""
    session = SessionLocal()
    try:
        run = _load_run(session, run_id)
        if run is None or run.status not in ACTIVE_RUN_STATUSES:
            return
        steps = list(run.steps)
        now = utcnow()
        for step in steps:
            if step.status in {RunStepStatus.PENDING.value, RunStepStatus.RUNNING.value}:
                step.status = RunStepStatus.SKIPPED.value
                step.completed_at = step.completed_at or now
        run.status = DiscoveryRunStatus.FAILED.value
        run.completed_at = now
        run.error_summary = (
            f"Discovery run failed unexpectedly ({error_type}). Check worker logs for details."
        )
        sync_run_counts(run, steps)
        _refresh_progress(
            run,
            steps,
            stage=DiscoveryRunStatus.FAILED.value,
            current_source=None,
            message="Discovery run failed unexpectedly. Check worker logs for details.",
        )
        session.commit()
    finally:
        session.close()


def reset_failed_steps_for_retry(session: Session, run: DiscoveryRun) -> None:
    """Reset failed steps to pending (completed steps are never re-run)."""
    for step in run.steps:
        if step.status != RunStepStatus.FAILED.value:
            continue
        step.status = RunStepStatus.PENDING.value
        step.started_at = None
        step.completed_at = None
        step.error_message = None
        for field_name in _STEP_COUNT_FIELDS:
            setattr(step, field_name, 0)


# Public alias used by the discovery API service for progress bookkeeping.
refresh_progress = _refresh_progress
