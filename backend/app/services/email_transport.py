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
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
import email.policy
from email.message import EmailMessage
from typing import Protocol

from app.config import Settings

logger = logging.getLogger(__name__)


# ── Outcomes ─────────────────────────────────────────────────────────────────
OUTCOME_ACCEPTED = "accepted"
OUTCOME_RETRYABLE = "retryable"
OUTCOME_TERMINAL = "terminal"
# ── SMTP conversation phases ────────────────────────────────────────────────
#: Where the conversation was when a failure surfaced. Used only to decide whether a broken connection
#: means "nothing was sent" (retryable) or "we cannot know" (ambiguous).
PHASE_CONNECT = "connect"  # TCP/TLS/connect, EHLO, STARTTLS, login
PHASE_ENVELOPE = "envelope"  # MAIL FROM, RCPT TO, the DATA command
PHASE_BODY = "body"  # the server answered 354 and the body is being transmitted
PHASE_FINAL_REPLY = "final_reply"  # end-of-message sent, waiting for the accepting 250
#: After ``354`` the server has taken responsibility for the message: a lost connection here is
#: ambiguous, never "nothing happened".
AMBIGUOUS_PHASES: frozenset[str] = frozenset({PHASE_BODY, PHASE_FINAL_REPLY})

# ── Envelope replies that mean "accepted" ───────────────────────────────────
# ``smtplib.SMTP.mail()`` and ``SMTP.rcpt()`` **return** the server's ``(code, response)``; they do not
# raise for an ordinary refusal (only ``sendmail()`` turns those codes into exceptions). Every envelope
# reply therefore has to be inspected explicitly, or a transient ``451`` would silently fall through to
# the next command and be misread as a permanent ``503``.
#
# RFC 5321 §3.3: ``MAIL`` succeeds only on 250; ``RCPT`` succeeds on 250 (accepted), 251 (user not local,
# will forward) or 252 (cannot verify the user, but will accept the message and deliver it).
MAIL_ACCEPTED_CODES: tuple[int, ...] = (250,)
RCPT_ACCEPTED_CODES: tuple[int, ...] = (250, 251, 252)

#: The conversation broke off *after* the server had taken responsibility for the message body, so the
#: message may or may not have been accepted. This is **not** retryable: re-sending could duplicate a
#: message that already arrived. The delivery becomes terminal ``unknown`` and is resolved by a person.
OUTCOME_AMBIGUOUS = "ambiguous"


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

    @property
    def ambiguous(self) -> bool:
        """Acceptance could not be established: never retried automatically."""
        return self.outcome == OUTCOME_AMBIGUOUS


class EmailTransportUnavailable(RuntimeError):
    """Email delivery is not configured in this environment (fail closed, never fake a send)."""


class EmailTransport(Protocol):
    """Protocol implemented by every email transport."""

    @property
    def backend_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def send(self, message: EmailMessageData) -> EmailSendResult: ...


def _encode_message_bytes(email_msg: EmailMessage) -> bytes:
    """Serialise a message for the wire: CRLF line endings, dot-stuffed, terminated by ``.``.

    ``smtplib.data()`` normally does this, but this transport drives the conversation itself so it can
    tell a lost acceptance from a pre-accept failure. The two rules that matter: every line ends with
    CRLF (a bare LF can be interpreted as end-of-data by some servers), and a line starting with ``.``
    is escaped (a bare ``.`` line would truncate the message and is a content-smuggling vector).
    """
    raw = email_msg.as_bytes(policy=email.policy.SMTP)
    if not raw.endswith(b"\r\n"):
        raw += b"\r\n"
    quoted = b"".join(
        (b".." + line[1:] if line.startswith(b".") else line)
        for line in raw.splitlines(keepends=True)
    )
    return quoted + b".\r\n"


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
    #: Optional per-send delay, so a test can model a slow provider (bounded SMTP operation time).
    send_delay_seconds: float = 0.0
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
        if self.send_delay_seconds > 0:
            # Deliberately outside the lock only when non-zero: a slow batch is exactly what the
            # lease-renewal regression needs to reproduce.
            time.sleep(float(self.send_delay_seconds))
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

    def _classify(self, exc: BaseException, *, phase: str = PHASE_CONNECT) -> EmailSendResult:
        """Map an SMTP exception onto an outcome + sanitised class token (no message text).

        ``phase`` is where the conversation was when the exception surfaced, and it is what separates
        "nothing was sent" from "we cannot know":

        * an **explicit server reply** (auth failure, refused recipient, refused sender, a 4xx/5xx to
          ``MAIL``/``RCPT``/``DATA``/end-of-message) is never ambiguous — the server told us the answer,
          so it is classified exactly as before (retryable or terminal);
        * a **broken conversation before the body was offered** (connect, EHLO, STARTTLS, login, MAIL,
          `DATA` command) is retryable: no message content reached the server;
        * a **broken conversation after the server answered `354`** (while transmitting the body, or
          while waiting for the final `250`) is **ambiguous**: the server had already taken
          responsibility for the message, and its final response was lost. Re-sending can duplicate a
          message that did arrive, so this is never retried automatically.
        """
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
        if isinstance(exc, smtplib.SMTPConnectError):
            return EmailSendResult(
                OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_connection_failure"
            )
        if isinstance(exc, smtplib.SMTPResponseException):
            # An explicit reply: 4xx is transient, 5xx is permanent. Never retry a permanent
            # rejection for ever, and never call an explicit refusal "ambiguous".
            code = int(getattr(exc, "smtp_code", 0) or 0)
            if 400 <= code < 500:
                return EmailSendResult(
                    OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_temporary_failure"
                )
            return EmailSendResult(
                OUTCOME_TERMINAL, self.backend_name, error_class="smtp_permanent_failure"
            )
        # From here on the server gave us no reply at all, so where we were decides the answer.
        if phase in AMBIGUOUS_PHASES:
            return EmailSendResult(
                OUTCOME_AMBIGUOUS, self.backend_name, error_class="smtp_acceptance_unconfirmed"
            )
        if isinstance(exc, (ssl.SSLError, smtplib.SMTPServerDisconnected)):
            return EmailSendResult(
                OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_connection_failure"
            )
        if isinstance(exc, (TimeoutError, smtplib.SMTPException, OSError)):
            return EmailSendResult(
                OUTCOME_RETRYABLE, self.backend_name, error_class="smtp_transport_failure"
            )
        return EmailSendResult(OUTCOME_RETRYABLE, self.backend_name, error_class="email_transport_error")

    @staticmethod
    def _close_quietly(client: "smtplib.SMTP | None") -> None:
        """End the session so that teardown can never change the outcome of a send.

        ``smtplib.SMTP`` is a context manager, but its ``__exit__`` sends ``QUIT`` and raises
        ``SMTPResponseException`` when the reply is not ``221``. Both consequences are wrong here:

        * a message the server already **accepted** would be re-classified as a failure if the closing
          reply were ``421``, and a retryable class would then re-send a delivered message — the exact
          duplicate this transport exists to avoid;
        * during error handling the ``__exit__`` exception would *replace* the original one, hiding the
          phase that decides whether the send was ambiguous.

        A failed ``QUIT`` is therefore debug-logged and ignored: it carries no information about whether
        the message was accepted.
        """
        if client is None:
            return
        try:
            client.quit()
        except Exception:  # noqa: BLE001 - teardown must never change the outcome
            logger.debug("email.smtp_quit_failed")
            try:
                client.close()
            except Exception:  # noqa: BLE001 - already gone
                pass

    @staticmethod
    def _envelope_refusal(
        code: int, response: bytes, *, sender: str, recipient: str | None = None
    ) -> smtplib.SMTPException:
        """Build the exception for an **explicit** envelope refusal, keeping the server's code.

        The class chosen is what carries the outcome to ``_classify``:

        * ``4xx`` is a *temporary* refusal. It is raised as a plain ``SMTPResponseException`` so the
          classifier maps it to retryable — ``SMTPSenderRefused``/``SMTPRecipientsRefused`` would harden
          it into a permanent failure, which is exactly the confusion this guards against.
        * ``5xx`` is permanent, and the sender/recipient variants preserve the distinction an operator
          needs when reading the delivery ledger.

        Nothing here is ambiguous: the server answered, so no retry can duplicate an accepted message.
        """
        if 400 <= code < 500:
            return smtplib.SMTPResponseException(code, response)
        if recipient is None:
            return smtplib.SMTPSenderRefused(code, response, sender)
        return smtplib.SMTPRecipientsRefused({recipient: (code, response)})

    @staticmethod
    def _transmit(
        client: smtplib.SMTP, email_msg: EmailMessage, sender: str, recipient: str, phase: list[str]
    ) -> None:
        """Run ``MAIL``/``RCPT``/``DATA``/body/final-reply step by step, recording the phase reached.

        ``smtplib.send_message()`` would be shorter, but it hides *where* a conversation broke off, and
        that is exactly the fact that decides whether a failure may be retried. Driving the conversation
        here means a lost final ``250`` — the response that carries the acceptance — is recognised as
        ambiguous instead of being retried into a duplicate.

        ``phase`` is a one-element list mutated in place; the caller reads it from the ``except`` block.
        Exceptions are **not** wrapped, so an explicit server refusal keeps its SMTP code and is
        classified by code rather than by phase.
        """
        phase[0] = PHASE_ENVELOPE
        # ``mail()``/``rcpt()`` return the reply instead of raising, so the code has to be checked here.
        # Both refusals stop the conversation before ``DATA``: continuing would ask the server to
        # accept a message it has just refused a party to, and its ``503`` would be misclassified as a
        # permanent failure of the message itself.
        code, resp = client.mail(sender)
        if code not in MAIL_ACCEPTED_CODES:
            raise SmtpEmailTransport._envelope_refusal(code, resp, sender=sender)
        code, resp = client.rcpt(recipient)
        if code not in RCPT_ACCEPTED_CODES:
            raise SmtpEmailTransport._envelope_refusal(
                code, resp, sender=sender, recipient=recipient
            )
        code, resp = client.docmd("data")
        if code != 354:
            # An explicit refusal of the message: nothing was accepted, and the code decides.
            raise smtplib.SMTPDataError(code, resp)
        # The server has taken responsibility for the message from here on.
        phase[0] = PHASE_BODY
        client.send(_encode_message_bytes(email_msg))
        phase[0] = PHASE_FINAL_REPLY
        code, resp = client.getreply()
        if code not in (250, 251):
            raise smtplib.SMTPDataError(code, resp)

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
        phase = [PHASE_CONNECT]
        client: smtplib.SMTP | None = None
        try:
            if self._use_ssl:
                client = self._smtp_ssl_factory(
                    self._host, self._port, timeout=self._timeout, context=tls_context
                )
                if self._username:
                    client.login(self._username, self._password)
            else:
                client = self._smtp_factory(self._host, self._port, timeout=self._timeout)
                client.ehlo()
                if self._use_starttls:
                    client.starttls(context=tls_context)
                    client.ehlo()
                elif self._require_tls:  # pragma: no cover - is_available() already refuses this
                    raise smtplib.SMTPNotSupportedError("TLS is required in this environment.")
                if self._username:
                    client.login(self._username, self._password)
            self._transmit(client, email_msg, self._from_address, message.to_address, phase)
        except Exception as exc:  # noqa: BLE001 - classified, never re-raised with its message
            result = self._classify(exc, phase=phase[0])
            # Only the class token is logged: no address, no subject, no body, no server banner.
            logger.warning(
                "email.smtp_send_failed error_class=%s outcome=%s", result.error_class, result.outcome
            )
            return result
        finally:
            # Session teardown is outside the classification path: a failed QUIT says nothing about
            # whether the message was accepted, and must not re-classify an accepted send.
            self._close_quietly(client)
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
    "AMBIGUOUS_PHASES",
    "MAIL_ACCEPTED_CODES",
    "RCPT_ACCEPTED_CODES",
    "CapturedEmail",
    "DisabledEmailTransport",
    "EmailMessageData",
    "EmailSendResult",
    "EmailTransport",
    "EmailTransportUnavailable",
    "InMemoryEmailTransport",
    "LoggingEmailTransport",
    "OUTCOME_ACCEPTED",
    "OUTCOME_AMBIGUOUS",
    "OUTCOME_RETRYABLE",
    "OUTCOME_TERMINAL",
    "PHASE_BODY",
    "PHASE_CONNECT",
    "PHASE_ENVELOPE",
    "PHASE_FINAL_REPLY",
    "SmtpEmailTransport",
    "create_email_transport",
    "email_transport_status",
    "mask_recipient",
]
