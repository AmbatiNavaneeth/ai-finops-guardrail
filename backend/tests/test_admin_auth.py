"""
Tests for app/admin_auth.py, applied to /api/metrics and /api/logs.
"""

import app.admin_auth as admin_auth_module


def test_metrics_open_when_no_admin_key_configured(client, monkeypatch):
    monkeypatch.setattr(admin_auth_module.settings, "admin_api_key", "")
    response = client.get("/api/metrics")
    assert response.status_code == 200


def test_metrics_rejected_without_key_when_one_is_configured(client, monkeypatch):
    monkeypatch.setattr(admin_auth_module.settings, "admin_api_key", "test-secret-key")
    response = client.get("/api/metrics")
    assert response.status_code == 401
    assert response.json()["error"]["type"] == "unauthorized"


def test_metrics_rejected_with_wrong_key(client, monkeypatch):
    monkeypatch.setattr(admin_auth_module.settings, "admin_api_key", "test-secret-key")
    response = client.get("/api/metrics", headers={"X-Admin-API-Key": "wrong-key"})
    assert response.status_code == 401


def test_metrics_allowed_with_correct_key(client, monkeypatch):
    monkeypatch.setattr(admin_auth_module.settings, "admin_api_key", "test-secret-key")
    response = client.get("/api/metrics", headers={"X-Admin-API-Key": "test-secret-key"})
    assert response.status_code == 200


def test_logs_endpoint_is_also_protected(client, monkeypatch):
    monkeypatch.setattr(admin_auth_module.settings, "admin_api_key", "test-secret-key")
    without_key = client.get("/api/logs")
    with_key = client.get("/api/logs", headers={"X-Admin-API-Key": "test-secret-key"})
    assert without_key.status_code == 401
    assert with_key.status_code == 200