"""SSO authentication client using gRPC.

Communicates with the authentication server (PurpleAuth or compatible)
via gRPC SessionService for OAuth 2.0 code exchange, session validation,
and logout.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import grpc

from auth import session_pb2, session_pb2_grpc

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionInfo:
    """Result of a successful session check or code exchange."""
    valid: bool
    user_id: str
    claims: dict[str, str]
    app_session_token: str = ""
    denial_reason: str = ""


# 테스트 모드 — host가 이 값일 때 gRPC 호출 없이 항상 valid 응답.
# helpers/obsidian.ts의 TEST_SSO_TOKEN과 짝.
# 운영 환경에서는 실제 PurpleAuth host(예: 172.18.172.55)만 사용 — 충돌 가능성 0.
MOCK_HOST = "mock"
MOCK_TOKEN = "test-mock-sso-token-fixed"
MOCK_USER_ID = "cs.jin@purple.io"


class SSOClient:
    """gRPC client for the SSO SessionService."""

    def __init__(
        self,
        host: str,
        port: int,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        tls: bool = False,
    ):
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._mock = host == MOCK_HOST

        if self._mock:
            self._channel = None
            self._stub = None
            logger.info("SSO gRPC client in MOCK mode — token=%s, user=%s", MOCK_TOKEN, MOCK_USER_ID)
            return

        target = f"{host}:{port}"
        if tls:
            self._channel = grpc.insecure_channel(target)  # TODO: TLS credentials
        else:
            self._channel = grpc.insecure_channel(target)

        self._stub = session_pb2_grpc.SessionServiceStub(self._channel)
        logger.info("SSO gRPC client connected to %s (tls=%s)", target, tls)

    def exchange_code(self, code: str) -> SessionInfo:
        """Exchange an authorization code for an app session token."""
        if self._mock:
            return SessionInfo(
                valid=True,
                user_id=MOCK_USER_ID,
                claims={"email": MOCK_USER_ID},
                app_session_token=MOCK_TOKEN,
            )
        req = session_pb2.ExchangeCodeRequest(
            code=code,
            client_id=self._client_id,
            client_secret=self._client_secret,
            redirect_uri=self._redirect_uri,
        )
        try:
            resp = self._stub.ExchangeCode(req, timeout=10)
            return SessionInfo(
                valid=True,
                user_id=resp.user_id,
                claims=dict(resp.claims),
                app_session_token=resp.app_session_token,
            )
        except grpc.RpcError as e:
            logger.warning("ExchangeCode failed: %s %s", e.code(), e.details())
            return SessionInfo(
                valid=False,
                user_id="",
                claims={},
                denial_reason=e.details() or str(e.code()),
            )

    def check_and_extend(self, app_session_token: str) -> SessionInfo:
        """Validate session and extend idle timeout."""
        if self._mock:
            if app_session_token == MOCK_TOKEN:
                return SessionInfo(
                    valid=True,
                    user_id=MOCK_USER_ID,
                    claims={"email": MOCK_USER_ID},
                )
            return SessionInfo(
                valid=False,
                user_id="",
                claims={},
                denial_reason="mock: token mismatch",
            )
        req = session_pb2.CheckAndExtendRequest(
            app_id=self._client_id,
            app_session_token=app_session_token,
        )
        try:
            resp = self._stub.CheckAndExtend(req, timeout=5)
            return SessionInfo(
                valid=resp.valid,
                user_id=resp.user_id,
                claims=dict(resp.claims),
                denial_reason=resp.denial_reason,
            )
        except grpc.RpcError as e:
            logger.warning("CheckAndExtend failed: %s %s", e.code(), e.details())
            return SessionInfo(
                valid=False,
                user_id="",
                claims={},
                denial_reason=str(e.code()),
            )

    def logout(self, app_session_token: str) -> bool:
        """Terminate the app session (global logout)."""
        if self._mock:
            return True
        req = session_pb2.LogoutRequest(
            app_id=self._client_id,
            app_session_token=app_session_token,
        )
        try:
            resp = self._stub.Logout(req, timeout=5)
            return resp.success
        except grpc.RpcError as e:
            logger.warning("Logout failed: %s %s", e.code(), e.details())
            return False

    def close(self):
        """Close the gRPC channel."""
        if self._channel is not None:
            self._channel.close()
