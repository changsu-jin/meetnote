"""OAuth 2.0 authentication router.

Handles the Authorization Code flow:
- /auth/login-url  — returns the SSO authorize URL for the plugin to open
- /auth/callback   — receives the authorization code from the SSO server
- /auth/token      — plugin polls this to retrieve the session token
- /auth/logout     — terminates the session via gRPC
"""

from __future__ import annotations

import logging
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# In-memory store for pending auth flows: state → {token, user_id, created_at}
_pending_tokens: dict[str, dict] = {}
_PENDING_TTL = 60  # seconds


def _cleanup_expired():
    """Remove expired pending tokens."""
    now = time.time()
    expired = [k for k, v in _pending_tokens.items() if now - v["created_at"] > _PENDING_TTL]
    for k in expired:
        del _pending_tokens[k]


@router.get("/status")
async def get_auth_status():
    """SSO 활성 여부 탐침 — 단독/단체 모드 모두 200.

    플러그인은 기동 시 이걸로 모드를 판별한다. 과거에는 /login-url 의 501 응답으로
    판별했는데 두 가지 문제가 있었다:
      1. 브라우저 콘솔이 501 을 빨간 에러로 찍어, 정상 단독 모드가 고장으로 보였다.
      2. /login-url 은 호출될 때마다 CSRF state 를 _pending_tokens 에 넣는다 —
         단순 탐침이 인증 대기열을 오염시켰다.
    구버전 플러그인 호환을 위해 /login-url 의 501 응답은 그대로 유지한다.
    """
    from routers.shared import get_state

    app_state = get_state()
    return {"ok": True, "sso_enabled": bool(app_state.sso_client)}


@router.get("/login-url")
async def get_login_url(request: Request):
    """Generate SSO authorize URL with CSRF state parameter."""
    from routers.shared import get_state

    app_state = get_state()
    if not app_state.sso_client:
        return JSONResponse({"ok": False, "message": "SSO not configured"}, status_code=501)

    state = secrets.token_urlsafe(32)
    _pending_tokens[state] = {"token": None, "user_id": None, "created_at": time.time()}
    _cleanup_expired()

    auth_url = app_state.sso_config.auth_url
    client_id = app_state.sso_config.client_id
    redirect_uri = app_state.sso_config.redirect_uri

    authorize_url = (
        f"{auth_url}/authorize?"
        f"response_type=code&"
        f"client_id={client_id}&"
        f"redirect_uri={redirect_uri}&"
        f"state={state}"
    )

    return {"ok": True, "url": authorize_url, "state": state}


@router.get("/callback")
async def auth_callback(
    code: str = Query(...),
    state: str = Query(...),
):
    """Receive authorization code from SSO server, exchange for token."""
    from routers.shared import get_state

    app_state = get_state()
    if not app_state.sso_client:
        return HTMLResponse("<h1>SSO not configured</h1>", status_code=501)

    # Validate state (CSRF protection)
    if state not in _pending_tokens:
        return HTMLResponse("<h1>Invalid or expired login session</h1>", status_code=400)

    # Exchange code for token via gRPC
    result = app_state.sso_client.exchange_code(code)

    if not result.valid:
        del _pending_tokens[state]
        return HTMLResponse(
            f"<h1>Login failed</h1><p>{result.denial_reason}</p>",
            status_code=401,
        )

    # Store token for plugin polling
    _pending_tokens[state] = {
        "token": result.app_session_token,
        "user_id": result.user_id,
        "claims": result.claims,
        "created_at": time.time(),
    }

    logger.info("SSO login successful: user_id=%s", result.user_id)

    return HTMLResponse(
        """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>MeetNote Login</title></head>
<body style="display:flex;justify-content:center;align-items:center;height:100vh;font-family:sans-serif;">
<div style="text-align:center;">
<h1>Login Successful</h1>
<p>You can close this window and return to Obsidian.</p>
</div>
</body>
</html>""",
        status_code=200,
    )


@router.get("/token")
async def get_token(state: str = Query(...)):
    """Plugin polls this endpoint to retrieve the session token."""
    _cleanup_expired()

    if state not in _pending_tokens:
        return JSONResponse({"ok": False, "message": "Invalid or expired state"}, status_code=404)

    pending = _pending_tokens[state]

    if pending["token"] is None:
        # Code exchange not completed yet
        return JSONResponse({"ok": False, "message": "Waiting for login"}, status_code=202)

    # Token ready — return and cleanup
    token = pending["token"]
    user_id = pending["user_id"]
    del _pending_tokens[state]

    return {"ok": True, "token": token, "user_id": user_id}


@router.post("/logout")
async def logout(request: Request):
    """Terminate the session via gRPC."""
    from routers.shared import get_state

    app_state = get_state()
    if not app_state.sso_client:
        return JSONResponse({"ok": False, "message": "SSO not configured"}, status_code=501)

    # Extract token from Authorization header
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return JSONResponse({"ok": False, "message": "Missing token"}, status_code=401)

    token = auth_header[7:]
    success = app_state.sso_client.logout(token)

    return {"ok": success}
