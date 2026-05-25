"""Tests for /email/* endpoints."""

import os
from unittest.mock import patch, MagicMock


def test_email_status_unconfigured(client):
    with patch.dict(os.environ, {}, clear=True):
        # Remove SMTP env vars
        for key in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
            os.environ.pop(key, None)
        resp = client.get("/email/status")
        data = resp.json()
        assert "configured" in data


def test_email_status_configured(client):
    with patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_USER": "user@test.com",
        "SMTP_PASSWORD": "pass",
    }):
        resp = client.get("/email/status")
        data = resp.json()
        assert data["configured"] is True


def test_send_email_success(client):
    mock_smtp = MagicMock()
    mock_smtp_instance = MagicMock()
    mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_smtp_instance)
    mock_smtp.return_value.__exit__ = MagicMock(return_value=False)

    with patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "sender@test.com",
        "SMTP_PASSWORD": "pass",
    }):
        with patch("routers.email.smtplib.SMTP", mock_smtp):
            resp = client.post("/email/send", json={
                "recipients": ["user@test.com"],
                "from_address": "sender@test.com",
                "subject": "Test",
                "body": "Hello",
            })
            data = resp.json()
            assert data["ok"] is True
            assert "user@test.com" in data["sent"]


def test_send_email_sets_reply_to_header(client):
    """[S65 / TASK-006] msg["Reply-To"] = from_address — SMTP envelope sender가
    SMTP_USER로 강제되어도 받는 사람 "회신"이 발신자 이메일로 가게."""
    captured_msgs = []

    def fake_send_message(msg):
        captured_msgs.append(msg)

    mock_smtp_instance = MagicMock()
    mock_smtp_instance.send_message.side_effect = fake_send_message
    mock_smtp = MagicMock()
    mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_smtp_instance)
    mock_smtp.return_value.__exit__ = MagicMock(return_value=False)

    with patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "smtp-account@gmail.com",  # envelope sender (다름)
        "SMTP_PASSWORD": "pass",
    }):
        with patch("routers.email.smtplib.SMTP", mock_smtp):
            resp = client.post("/email/send", json={
                "recipients": ["user@test.com"],
                "from_address": "real-sender@purple.io",  # 실제 발신자
                "subject": "Test",
                "body": "Hello",
            })
            assert resp.json()["ok"] is True

    # 한 번 호출됨 (recipient 1명)
    assert len(captured_msgs) == 1
    msg = captured_msgs[0]
    assert msg["From"] == "real-sender@purple.io"
    assert msg["Reply-To"] == "real-sender@purple.io"  # ← Reply-To 검증


def test_send_email_partial_failure(client):
    mock_smtp = MagicMock()
    mock_smtp_instance = MagicMock()
    mock_smtp_instance.sendmail.side_effect = [None, Exception("SMTP error")]
    mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_smtp_instance)
    mock_smtp.return_value.__exit__ = MagicMock(return_value=False)

    with patch.dict(os.environ, {
        "SMTP_HOST": "smtp.test.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "sender@test.com",
        "SMTP_PASSWORD": "pass",
    }):
        with patch("routers.email.smtplib.SMTP", mock_smtp):
            resp = client.post("/email/send", json={
                "recipients": ["ok@test.com", "fail@test.com"],
                "from_address": "sender@test.com",
                "subject": "Test",
                "body": "Hello",
            })
            data = resp.json()
            assert len(data.get("sent", [])) + len(data.get("failed", [])) == 2
