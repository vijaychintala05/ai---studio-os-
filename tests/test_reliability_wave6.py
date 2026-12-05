"""Wave 6 reliability tests: TOTP corrupted secret handling, SMTPS port 465, ensure_admin idempotency."""
from __future__ import annotations

from unittest import mock

from studioos import portal_sender, security, totp


def test_totp_verify_handles_corrupted_base32_secret_without_500():
    assert totp.verify('!!!not-valid-base32!!!', '123456') is None


def test_portal_sender_uses_smtp_ssl_for_port_465(monkeypatch):
    monkeypatch.setenv('STUDIOOS_PORTAL_SMTP_HOST', 'smtp.example.test')
    monkeypatch.setenv('STUDIOOS_PORTAL_SMTP_PORT', '465')
    monkeypatch.setenv('STUDIOOS_PORTAL_SMTP_FROM', 'portal@example.test')
    monkeypatch.delenv('STUDIOOS_PORTAL_SMTP_USER', raising=False)
    fake = mock.MagicMock()
    fake.__enter__.return_value = fake
    with mock.patch('smtplib.SMTP_SSL', return_value=fake) as ssl_ctor:
        assert portal_sender._send_smtp('client@example.test', '123456') is True
    ssl_ctor.assert_called_once()
    fake.send_message.assert_called_once()


def test_ensure_admin_is_idempotent(admin):
    security.ensure_admin()
    security.ensure_admin()
