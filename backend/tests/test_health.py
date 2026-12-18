"""Health endpoint test."""

from app.core.config import get_settings


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == get_settings().app_name
    assert data["environment"] == "test"
    assert data["database"] == "ok"
    assert data["redis"] == "ok"


def test_unknown_route_returns_json_error(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
