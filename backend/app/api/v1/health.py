"""Health check endpoint."""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal

logger = logging.getLogger("app.health")

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> JSONResponse:
    """Report API liveness plus database and Redis reachability.

    Returns HTTP 200 with ``status = "ok"`` only when both dependencies answer;
    otherwise HTTP 503 with ``status = "degraded"`` so container health checks
    and deployment probes surface the outage.
    """
    settings = get_settings()
    db_status = "ok"
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - health check must report the failure
        db_status = f"error: {type(exc).__name__}"
        logger.warning(
            "Health check database probe failed: %s",
            type(exc).__name__,
            extra={"event": "health_db_failure", "error_type": type(exc).__name__},
        )

    redis_status = "ok"
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url, socket_connect_timeout=2, socket_timeout=2
        )
        client.ping()
        client.close()
    except Exception as exc:  # noqa: BLE001
        redis_status = f"error: {type(exc).__name__}"
        logger.warning(
            "Health check Redis probe failed: %s",
            type(exc).__name__,
            extra={"event": "health_redis_failure", "error_type": type(exc).__name__},
        )

    healthy = db_status == "ok" and redis_status == "ok"
    payload = {
        "status": "ok" if healthy else "degraded",
        "app": settings.app_name,
        "environment": settings.environment,
        "database": db_status,
        "redis": redis_status,
    }
    return JSONResponse(status_code=200 if healthy else 503, content=payload)
