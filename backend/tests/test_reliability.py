"""Tests for standardized errors, request IDs, body limits, health and logging."""

from __future__ import annotations

import json
import logging
import uuid

from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter
from app.main import app
from app.services import dashboard as dashboard_service


def _expect_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    return body["error"]


def test_method_not_allowed_is_standard_error_with_allow_header(client):
    response = client.post("/api/health")
    error = _expect_error(response, 405, "method_not_allowed")
    assert "GET" in response.headers["allow"]
    assert response.headers.get("x-request-id")
    assert set(error) <= {"code", "message", "details"}


def test_request_id_is_generated_and_echoed_for_success_and_errors(client):
    first = client.get("/api/dashboard/summary")
    assert first.status_code == 200
    generated = first.headers["x-request-id"]
    uuid.UUID(generated)

    success = client.get("/api/dashboard/summary", headers={"X-Request-ID": "test-req-123"})
    assert success.status_code == 200
    assert success.headers["x-request-id"] == "test-req-123"

    missing = client.get("/api/does-not-exist", headers={"X-Request-ID": "test-req-404"})
    _expect_error(missing, 404, "not_found")
    assert missing.headers["x-request-id"] == "test-req-404"

    invalid = client.get("/api/dashboard/discovery-history?days=0", headers={"X-Request-ID": "test-req-422"})
    error = _expect_error(invalid, 422, "validation_error")
    assert invalid.headers["x-request-id"] == "test-req-422"
    assert isinstance(error["details"], list)
    assert all(
        isinstance(item["loc"], list)
        and all(isinstance(part, str) for part in item["loc"])
        and isinstance(item["msg"], str)
        and isinstance(item["type"], str)
        for item in error["details"]
    )


def test_unhandled_exception_returns_safe_500_and_is_logged_once(monkeypatch, caplog):
    def boom(session):
        raise RuntimeError("secret internal database detail")

    monkeypatch.setattr(dashboard_service, "get_dashboard_summary", boom)
    with caplog.at_level(logging.ERROR, logger="app.errors"):
        with TestClient(app, raise_server_exceptions=False) as local_client:
            response = local_client.get(
                "/api/dashboard/summary", headers={"X-Request-ID": "test-req-500"}
            )
    error = _expect_error(response, 500, "internal_error")
    assert "secret internal database detail" not in response.text
    assert error["message"] == "An unexpected internal error occurred"
    assert response.headers["x-request-id"] == "test-req-500"
    logged = [record for record in caplog.records if getattr(record, "event", None) == "unhandled_exception"]
    assert len(logged) == 1
    assert logged[0].error_type == "RuntimeError"
    assert logged[0].request_id == "test-req-500"


def test_request_body_limit_returns_413_payload_too_large(client, monkeypatch):
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "max_request_bytes", 16)
    monkeypatch.setattr(settings, "import_max_bytes", 16)
    response = client.post(
        "/api/imports/preview",
        files={"file": ("big.csv", b"name\n" + b"x" * 100, "text/plain")},
    )
    error = _expect_error(response, 413, "payload_too_large")
    assert error["details"]["max_bytes"] == 16
    assert error["details"]["size"] > 16
    assert response.headers.get("x-request-id")


def test_health_returns_503_degraded_when_database_probe_fails(client, monkeypatch, caplog):
    from app.api.v1 import health as health_module

    def broken_session_local():
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(health_module, "SessionLocal", broken_session_local)
    with caplog.at_level(logging.WARNING, logger="app.health"):
        response = client.get("/api/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "error: RuntimeError"
    assert data["redis"] == "ok"
    assert any(getattr(record, "event", None) == "health_db_failure" for record in caplog.records)


def test_health_returns_503_degraded_when_redis_probe_fails(client, monkeypatch):
    import redis

    def broken_from_url(*args, **kwargs):
        raise ConnectionError("redis down")

    monkeypatch.setattr(redis.Redis, "from_url", broken_from_url)
    response = client.get("/api/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "degraded"
    assert data["database"] == "ok"
    assert data["redis"] == "error: ConnectionError"


def test_json_formatter_includes_structured_request_fields():
    record = logging.LogRecord(
        "app.request",
        logging.WARNING,
        __file__,
        1,
        "%s %s -> %s",
        ("GET", "/api/dashboard/summary", 404),
        None,
    )
    record.event = "http_request"
    record.request_id = "req-1"
    record.method = "GET"
    record.path = "/api/dashboard/summary"
    record.status_code = 404
    record.duration_ms = 1.5
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "WARNING"
    assert payload["message"] == "GET /api/dashboard/summary -> 404"
    assert payload["event"] == "http_request"
    assert payload["request_id"] == "req-1"
    assert payload["method"] == "GET"
    assert payload["path"] == "/api/dashboard/summary"
    assert payload["status_code"] == 404
    assert payload["duration_ms"] == 1.5
    assert "timestamp" in payload
