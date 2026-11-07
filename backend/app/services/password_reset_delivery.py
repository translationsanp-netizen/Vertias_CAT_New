"""Password reset email delivery abstraction (P0-B WP-3).

Provides a clean, testable delivery interface decoupled from token-validity and
account-enumeration logic:
- `DisabledPasswordResetDeliveryAdapter`: fail-closed unconfigured state for hardened
  environments (`staging`/`production`) when no external email transport is provisioned.
- `SafeLocalDevPasswordResetDeliveryAdapter`: local development sink that records only
  non-sensitive operational metadata (never logging raw reset tokens, digests, full reset
  URLs, or email bodies, and never exposing tokens in HTTP responses).
- `InMemoryTestPasswordResetDeliveryAdapter`: thread-safe in-memory capture adapter for
  automated security & integration tests without external network calls.
- `SmtpPasswordResetDeliveryAdapter`: standard-library `smtplib` + `ssl` adapter supporting
  implicit TLS (`SMTP_SSL`) or explicit `STARTTLS`, configured strictly via environment
  variables with zero hardcoded credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
import logging
import smtplib
import ssl
import threading
from typing import Callable, Protocol
import urllib.parse
import uuid

from app.config import Settings

logger = logging.getLogger(__name__)


class PasswordResetDeliveryError(RuntimeError):
    """Raised when outbound password reset delivery fails at runtime (never embeds secrets)."""


class PasswordResetDeliveryUnavailableError(PasswordResetDeliveryError):
    """Raised when password reset delivery is disabled or unconfigured."""


@dataclass(frozen=True)
class PasswordResetDeliveryRequest:
    """In-memory reset delivery payload (never persisted or logged)."""

    organisation_id: str
    user_id: str
    recipient_email: str
    recipient_display_name: str
    raw_token: str
    reset_url: str
    expires_at: datetime
    expires_in_minutes: int
    app_name: str


@dataclass(frozen=True)
class PasswordResetDeliveryReceipt:
    """Non-sensitive delivery outcome returned to the service layer."""

    backend_name: str
    delivered: bool
    message_id: str


@dataclass(frozen=True)
class CapturedPasswordResetMessage:
    """In-memory test record captured exclusively by `InMemoryTestPasswordResetDeliveryAdapter`."""

    message_id: str
    organisation_id: str
    user_id: str
    recipient_email: str
    recipient_display_name: str
    raw_token: str
    reset_url: str
    expires_at: datetime
    expires_in_minutes: int
    subject: str
    body_text: str


class PasswordResetDeliveryAdapter(Protocol):
    """Protocol implemented by all password reset delivery transports."""

    @property
    def backend_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def deliver_reset_instructions(
        self, message: PasswordResetDeliveryRequest
    ) -> PasswordResetDeliveryReceipt: ...


def _sanitize_header_text(value: str, *, max_len: int = 200) -> str:
    cleaned = "".join(ch for ch in (value or "") if ch not in {"\r", "\n", "\x00"}).strip()
    return cleaned[:max_len]


def build_password_reset_url(url_template: str, raw_token: str) -> str:
    """Safely substitute URL-encoded `raw_token` into `url_template`."""
    encoded_token = urllib.parse.quote(raw_token, safe="")
    return url_template.strip().replace("{token}", encoded_token)


def render_password_reset_email(message: PasswordResetDeliveryRequest) -> tuple[str, str]:
    """Render plain-text subject and body for a password reset message."""
    safe_app = _sanitize_header_text(message.app_name or "TMU CAT Platform", max_len=80)
    safe_name = _sanitize_header_text(message.recipient_display_name or "Workspace User", max_len=120)
    subject = f"[{safe_app}] Password reset instructions"
    body = (
        f"Hello {safe_name},\n\n"
        f"A password reset was requested for your {safe_app} account.\n"
        f"To set a new password, open the single-use link below within {message.expires_in_minutes} minutes:\n\n"
        f"{message.reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this message; "
        "your existing password will remain unchanged.\n"
    )
    return subject, body


class DisabledPasswordResetDeliveryAdapter:
    """Fail-closed adapter used when outbound email delivery is disabled/unconfigured."""

    @property
    def backend_name(self) -> str:
        return "disabled"

    def is_available(self) -> bool:
        return False

    def deliver_reset_instructions(
        self, message: PasswordResetDeliveryRequest
    ) -> PasswordResetDeliveryReceipt:
        del message
        raise PasswordResetDeliveryUnavailableError(
            "Password reset email delivery is not configured in this environment."
        )


class SafeLocalDevPasswordResetDeliveryAdapter:
    """Safe local-development sink that logs ONLY non-sensitive telemetry (never tokens/URLs)."""

    @property
    def backend_name(self) -> str:
        return "dev_safe_log"

    def is_available(self) -> bool:
        return True

    def deliver_reset_instructions(
        self, message: PasswordResetDeliveryRequest
    ) -> PasswordResetDeliveryReceipt:
        message_id = f"dev-{uuid.uuid4().hex[:16]}"
        _, _, domain = message.recipient_email.partition("@")
        safe_domain = _sanitize_header_text(domain or "local", max_len=80)
        logger.info(
            "password_reset.dev_delivery_recorded message_id=%s recipient_domain=%s expires_in_minutes=%d",
            message_id,
            safe_domain,
            message.expires_in_minutes,
        )
        return PasswordResetDeliveryReceipt(
            backend_name=self.backend_name,
            delivered=True,
            message_id=message_id,
        )


class InMemoryTestPasswordResetDeliveryAdapter:
    """Thread-safe in-memory capture adapter for automated security & workflow tests."""

    def __init__(self, *, available: bool = True, simulate_failure: bool = False) -> None:
        self._lock = threading.Lock()
        self._outbox: list[CapturedPasswordResetMessage] = []
        self.available = available
        self.simulate_failure = simulate_failure

    @property
    def backend_name(self) -> str:
        return "memory_test"

    def is_available(self) -> bool:
        return self.available

    @property
    def outbox(self) -> list[CapturedPasswordResetMessage]:
        with self._lock:
            return list(self._outbox)

    def clear(self) -> None:
        with self._lock:
            self._outbox.clear()

    def deliver_reset_instructions(
        self, message: PasswordResetDeliveryRequest
    ) -> PasswordResetDeliveryReceipt:
        if not self.available:
            raise PasswordResetDeliveryUnavailableError(
                "Password reset email delivery is disabled."
            )
        if self.simulate_failure:
            raise PasswordResetDeliveryError(
                "Simulated outbound password reset delivery failure."
            )
        subject, body = render_password_reset_email(message)
        message_id = f"mem-{uuid.uuid4().hex[:16]}"
        captured = CapturedPasswordResetMessage(
            message_id=message_id,
            organisation_id=message.organisation_id,
            user_id=message.user_id,
            recipient_email=message.recipient_email,
            recipient_display_name=message.recipient_display_name,
            raw_token=message.raw_token,
            reset_url=message.reset_url,
            expires_at=message.expires_at,
            expires_in_minutes=message.expires_in_minutes,
            subject=subject,
            body_text=body,
        )
        with self._lock:
            self._outbox.append(captured)
        return PasswordResetDeliveryReceipt(
            backend_name=self.backend_name,
            delivered=True,
            message_id=message_id,
        )


class SmtpPasswordResetDeliveryAdapter:
    """TLS-capable standard-library SMTP adapter configured exclusively via Settings."""

    def __init__(
        self,
        settings: Settings,
        *,
        smtp_factory: Callable[..., smtplib.SMTP] | None = None,
        smtp_ssl_factory: Callable[..., smtplib.SMTP_SSL] | None = None,
    ) -> None:
        self._host = settings.password_reset_smtp_host.strip()
        self._port = int(settings.password_reset_smtp_port)
        self._username = settings.password_reset_smtp_username.strip()
        self._password = settings.password_reset_smtp_password
        self._from_address = _sanitize_header_text(settings.password_reset_smtp_from_address)
        self._use_tls = bool(settings.password_reset_smtp_use_tls)
        self._use_starttls = bool(settings.password_reset_smtp_use_starttls)
        self._timeout = int(settings.password_reset_smtp_timeout_seconds)
        self._require_tls = settings.is_hardened_environment()
        self._smtp_factory = smtp_factory or smtplib.SMTP
        self._smtp_ssl_factory = smtp_ssl_factory or smtplib.SMTP_SSL

    @property
    def backend_name(self) -> str:
        return "smtp"

    def is_available(self) -> bool:
        if not self._host or not self._from_address:
            return False
        if self._require_tls and not (self._use_tls or self._use_starttls):
            return False
        return True

    def deliver_reset_instructions(
        self, message: PasswordResetDeliveryRequest
    ) -> PasswordResetDeliveryReceipt:
        if not self.is_available():
            raise PasswordResetDeliveryUnavailableError(
                "SMTP password reset delivery is not completely configured."
            )
        subject, body = render_password_reset_email(message)
        message_id = f"<{uuid.uuid4().hex}@tmu-cat.reset>"

        email_msg = EmailMessage()
        email_msg["Subject"] = subject
        email_msg["From"] = self._from_address
        email_msg["To"] = _sanitize_header_text(message.recipient_email)
        email_msg["Message-ID"] = message_id
        email_msg["Auto-Submitted"] = "auto-generated"
        email_msg.set_content(body)

        tls_context = ssl.create_default_context()
        try:
            if self._use_tls:
                with self._smtp_ssl_factory(
                    self._host,
                    self._port,
                    timeout=self._timeout,
                    context=tls_context,
                ) as client:
                    if self._username:
                        client.login(self._username, self._password)
                    client.send_message(email_msg)
            else:
                with self._smtp_factory(
                    self._host,
                    self._port,
                    timeout=self._timeout,
                ) as client:
                    client.ehlo()
                    if self._use_starttls:
                        client.starttls(context=tls_context)
                        client.ehlo()
                    if self._username:
                        client.login(self._username, self._password)
                    client.send_message(email_msg)
        except Exception as exc:
            # Never propagate raw SMTP exception strings (which could echo recipient or headers)
            del exc
            raise PasswordResetDeliveryError(
                "SMTP transport failed to deliver password reset message."
            ) from None

        return PasswordResetDeliveryReceipt(
            backend_name=self.backend_name,
            delivered=True,
            message_id=message_id,
        )


def create_password_reset_delivery_adapter(settings: Settings) -> PasswordResetDeliveryAdapter:
    """Instantiate the configured `PasswordResetDeliveryAdapter` for `settings`."""
    backend = settings.effective_password_reset_delivery_backend()
    if backend == "disabled":
        return DisabledPasswordResetDeliveryAdapter()
    if backend == "dev_safe_log":
        if settings.is_hardened_environment():
            return DisabledPasswordResetDeliveryAdapter()
        return SafeLocalDevPasswordResetDeliveryAdapter()
    if backend == "memory_test":
        if settings.is_hardened_environment():
            return DisabledPasswordResetDeliveryAdapter()
        return InMemoryTestPasswordResetDeliveryAdapter()
    if backend == "smtp":
        return SmtpPasswordResetDeliveryAdapter(settings)
    return DisabledPasswordResetDeliveryAdapter()
