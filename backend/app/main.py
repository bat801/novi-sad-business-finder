"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.db.session import engine

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("app.request")
error_logger = logging.getLogger("app.errors")

_REQUEST_ID_HEADER = "X-Request-ID"
_HTTP_ERROR_DEFAULTS: dict[int, tuple[str, str]] = {
    400: ("bad_request", "Bad request"),
    401: ("unauthorized", "Authentication required"),
    403: ("forbidden", "You do not have permission to perform this action"),
    404: ("not_found", "The requested resource was not found"),
    405: ("method_not_allowed", "Method not allowed for this resource"),
    409: ("conflict", "The request conflicts with the current state of the resource"),
    413: ("payload_too_large", "Request payload is too large"),
    415: ("unsupported_media_type", "Unsupported media type"),
    422: ("validation_error", "Request validation failed"),
    429: ("rate_limited", "Too many requests; try again later"),
    503: ("service_unavailable", "Service temporarily unavailable"),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    current = get_settings()
    logger.info(
        "Starting %s (%s)",
        current.app_name,
        current.environment,
        extra={"event": "startup"},
    )
    try:
        yield
    finally:
        try:
            engine.dispose()
        except Exception:  # noqa: BLE001 - shutdown must not crash on cleanup
            error_logger.warning(
                "Database engine disposal failed during shutdown",
                exc_info=True,
                extra={"event": "shutdown_warning"},
            )
        logger.info("Stopping %s", current.app_name, extra={"event": "shutdown"})


app = FastAPI(
    title=settings.app_name,
    description=(
        "B2B business discovery and lead management platform for Novi Sad, Serbia. "
        "Collects publicly available business information from permitted sources."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-Request-ID"],
    expose_headers=[
        "Content-Disposition",
        "X-Request-ID",
        "X-Export-Rows",
        "X-Export-Total",
        "X-Export-Limited",
    ],
)


def _request_id(request: Request) -> str:
    state_value = getattr(request.state, "request_id", None)
    if state_value:
        return str(state_value)
    header_value = request.headers.get(_REQUEST_ID_HEADER)
    if header_value:
        return header_value
    return ""


def _error_payload(code: str, message: str, details: Any = None) -> dict:
    payload: dict = {"error": {"code": code, "message": message}}
    if details is not None:
        payload["error"]["details"] = details
    return payload


def _json_error(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    response_headers = dict(headers or {})
    request_id = _request_id(request)
    if request_id:
        response_headers.setdefault(_REQUEST_ID_HEADER, request_id)
    return JSONResponse(
        status_code=status_code,
        content=_error_payload(code, message, details),
        headers=response_headers or None,
    )


def _finish_response(
    request: Request, response, request_id: str, started: float
) -> Any:
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers[_REQUEST_ID_HEADER] = request_id
    current = get_settings()
    if request.url.path != f"{current.api_prefix}/health":
        status_code = response.status_code
        if status_code >= 500:
            level = logging.ERROR
        elif status_code >= 400:
            level = logging.WARNING
        else:
            level = logging.INFO
        logger.log(
            level,
            "%s %s -> %s",
            request.method,
            request.url.path,
            status_code,
            extra={
                "duration_ms": duration_ms,
                "status_code": status_code,
                "event": "http_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
            },
        )
    return response


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get(_REQUEST_ID_HEADER) or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()

    current = get_settings()
    max_body_bytes = max(current.max_request_bytes, current.import_max_bytes)
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError:
            declared_length = None
        if declared_length is not None and declared_length > max_body_bytes:
            response = _json_error(
                request,
                413,
                "payload_too_large",
                f"Request body is too large. Maximum allowed size is {max_body_bytes} bytes.",
                details={"max_bytes": max_body_bytes, "size": declared_length},
            )
            return _finish_response(request, response, request_id, started)

    response = await call_next(request)
    return _finish_response(request, response, request_id, started)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    if exc.status_code >= 500:
        error_logger.error(
            "Application error on %s %s: %s",
            request.method,
            request.url.path,
            exc.code,
            extra={
                "event": "app_error",
                "error_code": exc.code,
                "request_id": _request_id(request),
                "status_code": exc.status_code,
                "method": request.method,
                "path": request.url.path,
            },
        )
    return _json_error(request, exc.status_code, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = []
    for error in exc.errors():
        errors.append(
            {
                "loc": [str(part) for part in error.get("loc", [])],
                "msg": error.get("msg", "Invalid value"),
                "type": error.get("type", "value_error"),
            }
        )
    return _json_error(
        request, 422, "validation_error", "Request validation failed", errors
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code, message = _HTTP_ERROR_DEFAULTS.get(
        exc.status_code, ("http_error", f"Request failed with status {exc.status_code}")
    )
    return _json_error(
        request,
        exc.status_code,
        code,
        message,
        headers=dict(exc.headers) if exc.headers else None,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    error_logger.exception(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        extra={
            "event": "unhandled_exception",
            "request_id": _request_id(request),
            "method": request.method,
            "path": request.url.path,
            "error_type": type(exc).__name__,
        },
    )
    return _json_error(
        request, 500, "internal_error", "An unexpected internal error occurred"
    )


app.include_router(api_router, prefix=settings.api_prefix)
