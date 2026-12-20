"""Celery tasks."""

from __future__ import annotations

import logging

from app.workers.celery_app import celery_app

logger = logging.getLogger("app.workers.tasks")


@celery_app.task(name="app.workers.tasks.ping")
def ping() -> str:
    return "pong"


@celery_app.task(name="app.workers.tasks.execute_discovery_run")
def execute_discovery_run(run_id: int) -> None:
    """Execute a discovery run in the background.

    All failures are caught and reflected in the run's persisted status; the
    task never propagates exceptions to the caller (important for Celery eager
    mode used by the API tests and synchronous local runs).
    """
    from app.discovery.engine import execute_run, mark_run_crashed

    try:
        execute_run(run_id)
    except Exception as exc:  # noqa: BLE001 - fatal errors must be persisted, not raised
        logger.exception(
            "Discovery run %s crashed unexpectedly",
            run_id,
            extra={"event": "discovery_run_crashed", "run_id": run_id},
        )
        try:
            mark_run_crashed(run_id, type(exc).__name__)
        except Exception:  # noqa: BLE001 - last-resort logging only
            logger.exception(
                "Could not persist crash status for discovery run %s",
                run_id,
                extra={"event": "discovery_run_crash_record_failed", "run_id": run_id},
            )


@celery_app.task(name="app.workers.tasks.execute_website_enrichment_job")
def execute_website_enrichment_job(job_id: int) -> None:
    """Execute one website enrichment job in the background.

    Failures are persisted on the job instead of propagating, matching the
    discovery task behaviour (important in eager test mode).
    """
    from app.services.website_enrichment import (
        execute_enrichment_job,
        mark_enrichment_job_crashed,
    )

    try:
        execute_enrichment_job(job_id)
    except Exception as exc:  # noqa: BLE001 - fatal errors must be persisted, not raised
        logger.exception(
            "Website enrichment job %s crashed unexpectedly",
            job_id,
            extra={"event": "website_enrichment_crashed", "job_id": job_id},
        )
        try:
            mark_enrichment_job_crashed(job_id, type(exc).__name__)
        except Exception:  # noqa: BLE001 - last-resort logging only
            logger.exception(
                "Could not persist crash status for website enrichment job %s",
                job_id,
                extra={"event": "website_enrichment_crash_record_failed", "job_id": job_id},
            )
