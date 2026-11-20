"""Phase 19 — email transport abstraction (SMTP provider, fail-closed defaults).

What this module is responsible for
-----------------------------------
Turning one already-rendered message into one of three honest outcomes:

* **accepted** — the SMTP server accepted the message for delivery (``send_message`` returned without
  raising). This is the only state that may be reported as *delivered* at transport level.
* **retryable failure** — a temporary condition (connection refused, timeout, TLS handshake hiccup,
  ``4xx`` response, or an authentication error an operator can fix without losing the message).
* **terminal failure** — a condition that will not improve by retrying the same message (recipient
  permanently refused, ``5xx`` response, TLS unsupported/refused policy).

Everything else — queueing, leasing, attempt counting, backoff, persistence — belongs to
``app.services.notification_worker``; the transport itself is stateless and writes nothing.

Security and privacy rules enforced here
----------------------------------------
* Configuration comes **only** from the process environment (``Settings``). No credential, host detail
  or address is stored in the database, returned by the API, or written to a log line by this module.
* Exception *messages* are never propagated or logged: SMTP errors routinely echo recipients and
  server banners. Only a sanitised ``error_class`` token leaves this module.
* The ``To:`` header is exactly the address bound to the delivery row by the worker; there is no code
  path that lets a caller pass an arbitrary recipient list.
* TLS: certificate validation is always on (``ssl.create_default_context()``), implicit TLS
  (``SMTP_SSL``) and ``STARTTLS`` are supported, and in a hardened environment plaintext SMTP is
  refused rather than downgraded.
* Timeouts are mandatory: every socket operation is bounded by
  ``TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS``.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Protocol

from app.config import Settings

logger = logging.getLogger(__name__)


# ── Outcomes ─────────────────────────────────────────────────────────────────
OUTCOME_ACCEPTED = "accepted"
OUTCOME_RETRYABLE = "retryable"
OUTCOME_TERMINAL = "terminal"


@dataclass(frozen=True)
class EmailMessageData:
    """One rendered message. Holds no credential and no link to confidential content."""

    to_address: str
    to_display_name: str
    subject: str
    text_body: str
    #: Sent as the SMTP ``Message-ID`` for **traceability only**. It lets an operator correlate a stored
    #: delivery with a provider log; it is *not* a de-duplication guarantee — servers are not obliged to
    #: collapse messages that share it, so the delivery contract is at-least-once (see the ADR §1.1.2).
    idempotency_key: str


@dataclass(frozen=True)
class EmailSendResult:
    """Transport-level result: only ``accepted`` means the server took the message."""

    outcome: str
    provider_name: str
    provider_message_id: str = ""
    #: Sanitised classification token, e.g. ``smtp_authentication``. Never an exception message.
    error_class: str = ""

    @property
    def accepted(self) -> bool:
        return self.outcome == OUTCOME_ACCEPTED

    @property
    def retryable(self) -> bool:
        return self.outcome == OUTCOME_RETRYABLE


class EmailTransportUnavailable(RuntimeError):
    """Email delivery is not configured in this environment (fail closed, never fake a send)."""


class EmailTransport(Protocol):
    """Protocol implemented by every email transport."""

    @property
    def backend_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def send(self, message: EmailMessageData) -> EmailSendResult: ...


def _sanitize_header_text(value: str, *, max_len: int = 320) -> str:
    cleaned = "".join(ch for ch in (value or "") if ch not in {"\r", "\n", "\x00"}).strip()
    return cleaned[:max_len]


def mask_recipient(address: str) -> str:
    """``a***@example.org`` — domain-only, no local part. Used for logs, never for storage."""
    local, _, domain = (address or "").partition("@")
    masked_local = (local[:1] + "***") if local else "***"
    return f"{masked_local}@{domain or 'unknown'}"


# ── Disabled transport (fail closed) ────────────────────────────────────────
class DisabledEmailTransport:
    """Used whenever email is not configured. It never reports a message as sent."""

    @property
    def backend_name(self) -> str:
        return "disabled"

    def is_available(self) -> bool:
        return False

    def send(self, message: EmailMessageData) -> EmailSendResult:
        del message
        raise EmailTransportUnavailable(
            "Email delivery is not configured in this environment (fail closed)."
        )


# ── Safe local sink (development / tests, never hardened environments) ─────
class LoggingEmailTransport:
    """Local-development sink: records a masked, body-free line and reports ``accepted``.

    It exists so a developer can exercise the full worker path without a provider. It is refused in
    hardened environments by :func:`create_email_transport`, exactly like the password-reset sink.
    """

    @property
    def backend_name(self) -> str:
        return "dev_log"

    def is_available(self) -> bool:
        return True

    def send(self, message: EmailMessageData) -> EmailSendResult:
        message_id = f"dev-{uuid.uuid4().hex[:16]}"
        logger.info(
            "email.dev_delivery_recorded message_id=%s recipient=%s subject_len=%d body_len=%d",
            message_id,
            mask_recipient(message.to_address),
            len(message.subject),
            len(message.text_body),
        )
        return EmailSendResult(
            outcome=OUTCOME_ACCEPTED,
            provider_name=self.backend_name,
            provider_message_id=message_id,
        )


# ── In-memory transport for automated tests ────────────────────────────────
@dataclass(frozen=True)
class CapturedEmail:
    backend_name: str
    to_address: str
    subject: str
    text_body: str
    idempotency_key: str
    captured_at: datetime


@dataclass
class InMemoryEmailTransport:
    """Thread-safe capture transport for tests, with injectable failures per attempt.

    ``failures`` is consumed one entry per ``send`` call; each entry is a tuple
    ``(outcome, error_class)``. When the list is exhausted, sends succeed.
    """

    available: bool = True
    failures: list[tuple[str, str]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _sent: list[CapturedEmail] = field(default_factory=list, repr=False)

    @property
    def backend_name(self) -> str:
        return "memory_test"

    def is_available(self) -> bool:
        return self.available

    @property
    def sent(self) -> list[CapturedEmail]:
        with self._lock:
            return list(self._sent)

    def clear(self) -> None:
        with self._lock:
            self._sent.clear()

    def send(self, message: EmailMessageData) -> EmailSendResult:
        if not self.available:
            raise EmailTransportUnavailable("Test email transport is disabled.")
        with self._lock:
            failure = self.failures.pop(0) if self.failures else None
            if failure is None:
                self._sent.append(
                    CapturedEmail(
                        backend_name=self.backend_name,
                        to_address=message.to_address,
                        subject=message.subject,
                        text_body=message.text_body,
                        idempotency_key=message.idempotency_key,
                        captured_at=datetime.now(UTC),
                    )
                )
        if failure is not None:
            outcome, error_class = failure
            return EmailSendResult(
                outcome=outcome,
                provider_name=self.backend_name,
                error_class=error_class,
            )
        return EmailSendResult(
            outcome=OUTCOME_ACCEPTED,
            provider_name=self.backend_name,
            provider_message_id=f"mem-{uuid.uuid4().hex[:16]}",
        )


# ── SMTP transport ─────────────────────────────────────────────────────────
class SmtpEmailTransport:
    """Standard-library SMTP transport with explicit TLS, bounded timeouts and honest classification."""

    def __init__(
        self,
        settings: Settings,
        *,
        smtp_factory: Callable[..., smtplib.SMTP] | None = None,
        smtp_ssl_factory: Callable[..., smtplib.SMTP_SSL] | None = None,
    ) -> None:
        self._host = settings.email_smtp_host.strip()
        self._port = int(settings.email_smtp_port)
        self._username = settings.email_smtp_username.strip()
        # Kept in memory only. It is never persisted, logged, echoed in an error or returned by an API.
        self._password = settings.email_smtp_password
        self._from_address = _sanitize_header_text(settings.email_smtp_from_address)
        self._from_name = _sanitize_header_text(settings.email_smtp_from_name, max_len=120)
        self._use_ssl = bool(settings.email_smtp_use_tls)
        self._use_starttls = bool(settings.email_smtp_use_starttls)
        self._timeout = max(1, int(settings.email_smtp_timeout_seconds))
        self._require_tls = settings.is_hardened_environment()
        self._smtp_factory = smtp_factory or smtplib.SMTP
        self._smtp_ssl_factory = smtp_ssl_factory or smtplib.SMTP_SSL

    @property
    def backend_name(self) -> str:
        return "smtp"

    def is_available(self) -> bool:
        if not self._host or not self._from_address:
            return False
        if self._require_tls and not (self._use_ssl or self._use_starttls):
            return False
        return True

    def _classify(self, exc: BaseException) -> EmailSendResult:
        """Map an SMTP exception onto an outcome + sanitised class token (no message text)."""
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            return EmailSendResult(OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_authentication")
        if isinstance(exc, smtplib.SMTPRecipientsRefused):
            return EmailSendResult(
                OUTCOME_TERMINAL, self.backend_name, error_class="smtp_recipient_refused"
            )
        if isinstance(exc, smtplib.SMTPSenderRefused):
            return EmailSendResult(
                OUTCOME_TERMINAL, self.backend_name, error_class="smtp_sender_refused"
            )
        if isinstance(exc, smtplib.SMTPNotSupportedError):
            return EmailSendResult(
                OUTCOME_TERMINAL, self.backend_name, error_class="smtp_tls_unsupported"
            )
        # Connection-level failures are checked *before* the generic response exception because
        # ``SMTPConnectError`` is itself a ``SMTPResponseException``: an operator needs "could not
        # connect" (network/host/port) separate from "the server answered 4xx" (load/rate limit).
        if isinstance(exc, (ssl.SSLError, smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
            return EmailSendResult(
                OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_connection_failure"
            )
        if isinstance(exc, smtplib.SMTPResponseException):
            # 4xx is transient, 5xx is permanent: never retry a permanent rejection for ever.
            code = int(getattr(exc, "smtp_code", 0) or 0)
            if 400 <= code < 500:
                return EmailSendResult(
                    OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_temporary_failure"
                )
            return EmailSendResult(
                OUTCOME_TERMINAL, self.backend_name, error_class="smtp_permanent_failure"
            )
        if isinstance(exc, (TimeoutError, smtplib.SMTPException, OSError)):
            return EmailSendResult(
                OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_transport_failure"
            )
        return EmailSendResult(OUTCOME_RETRYABLE, self.backend_name, error_class="email_transport_error")

    def send(self, message: EmailMessageData) -> EmailSendResult:
        if not self.is_available():
            raise EmailTransportUnavailable(
                "SMTP email delivery is not completely configured (fail closed)."
            )
        from_header = (
            f"{self._from_name} <{self._from_address}>" if self._from_name else self._from_address
        )
        email_msg = EmailMessage()
        email_msg["Subject"] = _sanitize_header_text(message.subject, max_len=200)
        email_msg["From"] = from_header
        email_msg["To"] = _sanitize_header_text(message.to_address)
        # A stable Message-ID aids traceability and recipient-side threading. It is **not** relied on for
        # de-duplication: no delivery guarantee may depend on a remote server honouring it.
        email_msg["Message-ID"] = _sanitize_header_text(message.idempotency_key, max_len=240)
        email_msg["Auto-Submitted"] = "auto-generated"
        email_msg.set_content(message.text_body)

        tls_context = ssl.create_default_context()
        try:
            if self._use_ssl:
                with self._smtp_ssl_factory(
                    self._host, self._port, timeout=self._timeout, context=tls_context
                ) as client:
                    if self._username:
                        client.login(self._username, self._password)
                    client.send_message(email_msg)
            else:
                with self._smtp_factory(self._host, self._port, timeout=self._timeout) as client:
                    client.ehlo()
                    if self._use_starttls:
                        client.starttls(context=tls_context)
                        client.ehlo()
                    elif self._require_tls:  # pragma: no cover - is_available() already refuses this
                        raise smtplib.SMTPNotSupportedError("TLS is required in this environment.")
                    if self._username:
                        client.login(self._username, self._password)
                    client.send_message(email_msg)
        except Exception as exc:  # noqa: BLE001 - classified, never re-raised with its message
            result = self._classify(exc)
            # Only the class token is logged: no address, no subject, no body, no server banner.
            logger.warning(
                "email.smtp_send_failed error_class=%s outcome=%s", result.error_class, result.outcome
            )
            return result
        return EmailSendResult(
            outcome=OUTCOME_ACCEPTED,
            provider_name=self.backend_name,
            provider_message_id=_sanitize_header_text(email_msg["Message-ID"], max_len=240),
        )


# ── Factory and honest status ──────────────────────────────────────────────
def create_email_transport(settings: Settings) -> EmailTransport:
    """Resolve the configured transport. Development sinks are refused in hardened environments."""
    backend = settings.effective_email_backend()
    hardened = settings.is_hardened_environment()
    if backend == "smtp":
        return SmtpEmailTransport(settings)
    if backend == "memory_test":
        return InMemoryEmailTransport() if not hardened else DisabledEmailTransport()
    if backend == "dev_log":
        return LoggingEmailTransport() if not hardened else DisabledEmailTransport()
    return DisabledEmailTransport()


def email_transport_status(settings: Settings, transport: EmailTransport | None = None) -> dict[str, object]:
    """Sanitised operator status: what is configured, never the host, user or password."""
    resolved = transport if transport is not None else create_email_transport(settings)
    backend = resolved.backend_name
    available = bool(resolved.is_available())
    return {
        "backend": backend,
        "configured": backend == "smtp" and available,
        "available": available,
        "tls": bool(settings.email_smtp_use_tls or settings.email_smtp_use_starttls),
        "timeout_seconds": int(settings.email_smtp_timeout_seconds),
        "from_address_configured": bool(settings.email_smtp_from_address.strip()),
        # Stated explicitly so an operator never reads "installed" as "working".
        "note": (
            "SMTP is configured. Delivery only counts as successful when the server accepts the "
            "message during a run-once delivery invocation."
            if backend == "smtp" and available
            else "Email delivery is NOT configured; email deliveries stay queued and are never "
            "reported as sent."
        ),
    }


__all__ = [
    "CapturedEmail",
    "DisabledEmailTransport",
    "EmailMessageData",
    "EmailSendResult",
    "EmailTransport",
    "EmailTransportUnavailable",
    "InMemoryEmailTransport",
    "LoggingEmailTransport",
    "OUTCOME_ACCEPTED",
    "OUTCOME_RETRYABLE",
    "OUTCOME_TERMINAL",
    "SmtpEmailTransport",
    "create_email_transport",
    "email_transport_status",
    "mask_recipient",
]
