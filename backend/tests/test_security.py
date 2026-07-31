"""Tests for security: path traversal, API key auth, corrupt data handling."""

import json
from pathlib import Path

import pytest

# SSO ON 모드(SSO_CLIENT_ID 설정)에선 server.py가 APIKeyMiddleware 대신
# SSOAuthMiddleware를 등록하므로 APIKey 관련 테스트는 의미가 없어 skip.
def _sso_configured() -> bool:
    """SSO 설정 여부를 실제 로드되는 설정으로 판정.

    셸 환경변수만 보면 `backend/.env` 에만 SSO 가 있는 환경에서 skip 이 걸리지 않아
    (앱은 SSO 모드인데 APIKey 테스트가 도는) 거짓 실패가 난다. load_config() 는
    .env 를 로드하므로 앱이 실제로 고르는 미들웨어와 같은 신호를 본다.
    """
    from config_env import load_config

    return bool(load_config().sso.client_id)


SKIP_IF_SSO = pytest.mark.skipif(
    _sso_configured(),
    reason="APIKey middleware not installed in SSO mode",
)


# ── S10: Path traversal defense ──

def test_delete_path_traversal(client):
    resp = client.post("/recordings/delete", json={"wav_path": "/etc/passwd"})
    assert resp.status_code in (400, 403, 422)


def test_requeue_path_traversal(client):
    resp = client.post("/recordings/requeue", json={"wav_path": "../../etc/passwd"})
    assert resp.status_code in (400, 403, 422)


def test_process_file_path_traversal(client):
    resp = client.post("/process-file", json={"file_path": "/etc/passwd"})
    assert resp.status_code in (400, 403, 422)


def test_results_path_traversal(client):
    resp = client.get("/recordings/results/..%2F..%2Fetc%2Fpasswd")
    data = resp.json()
    # Should not leak file contents outside recordings dir
    assert data.get("ok") is False or resp.status_code in (400, 403, 404)


def test_results_written_path_traversal(client):
    resp = client.post("/recordings/results/..%2F..%2Fetc%2Fpasswd/written")
    data = resp.json()
    assert data.get("ok") is False or resp.status_code in (400, 403, 404)


# ── S11: Corrupt meta.json handling ──

def test_pending_with_corrupt_meta(client, sample_wav):
    """Corrupt meta.json should not crash the pending endpoint."""
    meta_path = sample_wav.with_suffix(".meta.json")
    meta_path.write_text("{invalid json!!!")

    resp = client.get("/recordings/pending")
    assert resp.status_code == 200
    # Should either skip the corrupt file or return empty list
    data = resp.json()
    assert "recordings" in data


def test_pending_with_missing_fields_meta(client, sample_wav):
    """Meta with missing fields should use defaults."""
    meta_path = sample_wav.with_suffix(".meta.json")
    meta_path.write_text(json.dumps({"user_id": "test@example.com"}))

    resp = client.get("/recordings/pending?user_id=test@example.com")
    data = resp.json()
    recs = data["recordings"]
    assert len(recs) >= 1
    # document_name should have some fallback
    assert "filename" in recs[0] or "document_name" in recs[0]


def test_requeue_with_corrupt_meta(client, sample_processed_wav):
    """Requeue should handle corrupt meta gracefully."""
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta_path.write_text("{broken json")

    resp = client.post("/recordings/requeue", json={"wav_path": str(sample_processed_wav)})
    # Should not crash even with corrupt meta
    assert resp.status_code == 200


# ── S12: API Key authentication ──

@SKIP_IF_SSO
def test_api_key_health_bypasses_auth(client):
    """Health endpoint should work without API key."""
    import server
    from unittest.mock import patch, MagicMock

    # Temporarily set API key
    original = server._app_config.server.api_key
    server._app_config.server.api_key = "test-secret-key"

    try:
        resp = client.get("/health")
        assert resp.status_code == 200
    finally:
        server._app_config.server.api_key = original


@SKIP_IF_SSO
def test_api_key_rejects_without_token(client):
    """Non-health endpoints should reject without valid token when API key is set."""
    import server
    from fastapi.exceptions import HTTPException
    import pytest

    original = server._app_config.server.api_key
    server._app_config.server.api_key = "test-secret-key"

    try:
        with pytest.raises((HTTPException, Exception)):
            client.get("/status")
    finally:
        server._app_config.server.api_key = original


@SKIP_IF_SSO
def test_api_key_accepts_valid_token(client):
    """Should accept requests with valid Bearer token."""
    import server

    original = server._app_config.server.api_key
    server._app_config.server.api_key = "test-secret-key"

    try:
        resp = client.get("/status", headers={"Authorization": "Bearer test-secret-key"})
        assert resp.status_code == 200
    finally:
        server._app_config.server.api_key = original


@SKIP_IF_SSO
def test_api_key_rejects_wrong_token(client):
    """Should reject requests with wrong Bearer token."""
    import server
    from fastapi.exceptions import HTTPException
    import pytest

    original = server._app_config.server.api_key
    server._app_config.server.api_key = "test-secret-key"

    try:
        with pytest.raises((HTTPException, Exception)):
            client.get("/status", headers={"Authorization": "Bearer wrong-key"})
    finally:
        server._app_config.server.api_key = original
