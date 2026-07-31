"""Tests for /auth/status — SSO 모드 탐침 엔드포인트.

배경: 플러그인은 기동 시 서버가 단독(SSO OFF)인지 단체(SSO ON)인지 판별한다.
과거엔 /auth/login-url 의 501 로 판별해서 (a) 브라우저 콘솔에 빨간 에러가 찍히고
(b) 탐침이 CSRF pending 대기열을 오염시켰다. /auth/status 는 두 모드 모두 200 이다.
"""

from unittest.mock import MagicMock


def test_status_returns_200_when_sso_off(client):
    """단독 모드에서도 200 — 콘솔 에러의 원인이던 501 이 아니다."""
    resp = client.get("/auth/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["sso_enabled"] is False


def test_status_reports_enabled_when_sso_on(client, monkeypatch):
    import server

    monkeypatch.setattr(server.state, "sso_client", MagicMock())
    data = client.get("/auth/status").json()
    assert data["sso_enabled"] is True


def test_status_does_not_pollute_pending_tokens(client):
    """탐침은 부수효과가 없어야 한다 (login-url 과 달리 state 를 만들지 않음)."""
    from routers import auth as auth_router

    auth_router._pending_tokens.clear()
    client.get("/auth/status")
    client.get("/auth/status")
    assert auth_router._pending_tokens == {}


def test_login_url_still_501_when_sso_off(client):
    """구버전 플러그인 호환 — 501 판별 경로를 깨지 않는다."""
    resp = client.get("/auth/login-url")
    assert resp.status_code == 501
    assert resp.json()["ok"] is False


def test_status_needs_no_auth_token_when_sso_on(client, monkeypatch):
    """SSO ON 이어도 탐침은 토큰 없이 접근 가능해야 한다 (로그인 전 호출)."""
    import server

    monkeypatch.setattr(server.state, "sso_client", MagicMock())
    resp = client.get("/auth/status")  # Authorization 헤더 없음
    assert resp.status_code == 200
