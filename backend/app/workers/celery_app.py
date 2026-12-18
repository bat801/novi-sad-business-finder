"""Celery application instance."""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "novi_sad_business_finder",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_always_eager=settings.celery_eager,
    task_eager_propagates=True,
    timezone="UTC",
    enable_utc=True,
)
