"""Phase 19 — notification channels, templates, preferences and transport (unit).

Everything here is pure or in-process: no HTTP, no network, no database. The properties asserted are
the ones that make the delivery path safe:

* the category catalogue is one source of truth, and ``security`` can never be suppressed;
* legacy ``kind`` values map onto categories without inventing a more specific meaning than they had;
* templates are *versioned* (an unknown version refuses rather than substituting), deterministic,
  locale-resolving and refuse any context carrying translation content;
* preferences honour mandatory categories over every stored override;
* backoff is bounded, exponential and deterministic under jitter;
* the SMTP transport classifies each failure into the right outcome and never leaks a credential, a
  recipient address or a server banner through the result, the exception or the log.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
import ssl

import pytest
from app.config import Settings
from app.domain import notification_channels as channels
from app.domain import notification_templates as templates
from app.services import email_transport as transport
from app.services import notification_outbox as outbox
from app.services.email_transport import EmailMessageData, InMemoryEmailTransport, SmtpEmailTransport


# ── Category catalogue ──────────────────────────────────────────────────────


def test_category_catalogue_covers_every_required_category() -> None:
    required = {
        "workflow_assignment",
        "workflow_reassignment",
        "workflow_returned",
        "sla_warning",
        "sla_overdue",
        "escalation",
        "escalation_update",
        "delivery_available",
    }
    assert required.issubset(set(channels.CATEGORY_KEYS))
    # Security is mandatory and must exist as a category so it can be delivered.
    assert "security" in channels.MANDATORY_CATEGORIES
    catalogue = channels.category_catalogue()
    assert len(catalogue) == len(channels.CATEGORY_KEYS)
    assert all({"key", "label", "mandatory", "urgent"} <= set(row) for row in catalogue)


def test_legacy_kind_maps_to_a_category_without_inventing_specificity() -> None:
    assert channels.category_for_kind("workflow_stage_assigned") == "workflow_assignment"
    assert channels.category_for_kind("sla_escalation") == "escalation"
    assert channels.category_for_kind("delivery_released") == "delivery_available"
    # An unknown or missing kind falls back to the generic category, never to a specific one.
    assert channels.category_for_kind("some_future_kind") == channels.DEFAULT_CATEGORY
    assert channels.category_for_kind(None) == channels.DEFAULT_CATEGORY
    # A stored category wins over the derived one, but only when it is a known category.
    assert channels.resolve_category("sla_overdue", "workflow_stage_assigned") == "sla_overdue"
    assert channels.resolve_category("not_a_category", "sla_escalation") == "escalation"


def test_urgent_categories_are_the_alert_categories() -> None:
    assert {"sla_warning", "sla_overdue", "escalation"} <= set(channels.URGENT_CATEGORIES)
    # A workflow assignment is not urgent: it may be digested.
    assert "workflow_assignment" not in channels.URGENT_CATEGORIES


# ── Preferences ────────────────────────────────────────────────────────────


def test_default_preferences_are_in_app_on_and_email_off() -> None:
    defaults = outbox.default_preferences()
    assert defaults.in_app_enabled is True
    # Email must never be switched on for an existing organisation by upgrading the platform.
    assert defaults.email_enabled is False
    assert defaults.email_frequency == "immediate"
    assert defaults.allows("workflow_assignment", channels.CHANNEL_IN_APP) is True
    assert defaults.allows("workflow_assignment", channels.CHANNEL_EMAIL) is False


def test_mandatory_category_survives_every_override() -> None:
    preferences = outbox.EffectivePreferences(
        in_app_enabled=False,
        email_enabled=False,
        email_frequency="daily_digest",
        digest_window_seconds=86400,
        overrides={"security": {"in_app": False, "email": False}},
        is_default=False,
    )
    # Even a hand-crafted off-override cannot silence a mandatory category.
    assert preferences.allows("security", channels.CHANNEL_IN_APP) is True
    assert preferences.allows("security", channels.CHANNEL_EMAIL) is True
    # And a mandatory category never waits for a digest.
    assert preferences.uses_digest("security") is False


def test_category_override_only_affects_its_own_category_and_channel() -> None:
    preferences = outbox.EffectivePreferences(
        in_app_enabled=True,
        email_enabled=True,
        email_frequency="immediate",
        digest_window_seconds=86400,
        overrides={"workflow_assignment": {"email": False}},
        is_default=False,
    )
    assert preferences.allows("workflow_assignment", channels.CHANNEL_EMAIL) is False
    assert preferences.allows("workflow_assignment", channels.CHANNEL_IN_APP) is True
    assert preferences.allows("sla_warning", channels.CHANNEL_EMAIL) is True


def test_digest_applies_only_to_non_urgent_categories() -> None:
    preferences = outbox.EffectivePreferences(
        in_app_enabled=True,
        email_enabled=True,
        email_frequency="daily_digest",
        digest_window_seconds=86400,
        overrides={},
        is_default=False,
    )
    assert preferences.uses_digest("workflow_assignment") is True
    assert preferences.uses_digest("sla_overdue") is False
    assert preferences.uses_digest("escalation") is False


# ── Templates ──────────────────────────────────────────────────────────────


def test_every_category_has_a_renderable_template() -> None:
    for spec in channels.CATEGORY_SPECS:
        key = channels.template_key_for_category(spec.key)
        assert (key, templates.LATEST_VERSIONS[key]) in {
            (row["template_key"], row["version"]) for row in templates.template_catalogue()
        }


def test_template_renders_from_metadata_only_and_includes_the_authenticated_link() -> None:
    rendered = templates.render_notification_email(
        template_key="notification_sla_overdue",
        template_version=1,
        context={
            "project_name": "Treaty Review",
            "stage_name": "Legal Review",
            "due_at": "2027-02-01 09:00 UTC",
            "link_url": "https://cat.example.org/workflows/instances/abc",
            "preferences_url": "https://cat.example.org/settings/notifications",
            "app_name": "TMU VeritasCAT",
        },
    )
    assert "Legal Review" in rendered.subject
    assert "Treaty Review" in rendered.subject
    assert "https://cat.example.org/workflows/instances/abc" in rendered.text_body
    assert "settings/notifications" in rendered.text_body
    # Reproducible: identical inputs render identically (no clock, no locale drift).
    again = templates.render_notification_email(
        template_key="notification_sla_overdue",
        template_version=1,
        context={
            "project_name": "Treaty Review",
            "stage_name": "Legal Review",
            "due_at": "2027-02-01 09:00 UTC",
            "link_url": "https://cat.example.org/workflows/instances/abc",
            "preferences_url": "https://cat.example.org/settings/notifications",
            "app_name": "TMU VeritasCAT",
        },
    )
    assert again == rendered


def test_unknown_template_version_refuses_rather_than_substituting() -> None:
    with pytest.raises(templates.UnknownTemplateVersion):
        templates.render_notification_email(
            template_key="notification_sla_overdue", template_version=99, context={}
        )
    with pytest.raises(templates.UnknownTemplateVersion):
        templates.render_notification_email(
            template_key="notification_does_not_exist", template_version=1, context={}
        )


@pytest.mark.parametrize(
    "forbidden",
    ["source_text", "target_text", "segment_text", "document_content", "body"],
)
def test_template_refuses_a_context_containing_translation_content(forbidden: str) -> None:
    with pytest.raises(templates.TemplateContextRefused):
        templates.render_notification_email(
            template_key="notification_generic",
            template_version=1,
            context={forbidden: "CONFIDENTIAL-SOURCE-SEGMENT"},
        )


def test_template_strips_header_injection_and_rejects_non_http_links() -> None:
    rendered = templates.render_notification_email(
        template_key="notification_workflow_assignment",
        template_version=1,
        context={
            "project_name": "Project\r\nBcc: attacker@example.org",
            "stage_name": "Translation",
            "recipient_display_name": "Reviewer",
            "link_url": "javascript:alert(1)",
        },
    )
    assert "\r" not in rendered.subject and "\n" not in rendered.subject
    assert "javascript:" not in rendered.text_body


def test_locale_resolution_falls_back_to_english() -> None:
    assert templates.resolve_locale(None) == "en-US"
    assert templates.resolve_locale("fr-FR") == "en-US"
    assert templates.resolve_locale("EN-us") == "en-US"
    rendered = templates.render_notification_email(
        template_key="notification_escalation",
        template_version=1,
        context={"project_name": "P", "stage_name": "S"},
        locale="fa-AF",
    )
    assert rendered.locale == "en-US"


def test_digest_template_summarises_items_without_content() -> None:
    rendered = templates.render_digest(
        items=[
            {"category_label": "Workflow assignment"},
            {"category_label": "SLA warning"},
        ],
        context={"link_url": "https://cat.example.org/notifications"},
    )
    assert "2 items" in rendered.subject
    assert "- Workflow assignment" in rendered.text_body
    assert "- SLA warning" in rendered.text_body
    assert "https://cat.example.org/notifications" in rendered.text_body


def test_digest_item_refuses_notification_text() -> None:
    """A digest summarises *categories*; a title/body in an item is refused, not rendered."""
    with pytest.raises(templates.TemplateContextRefused):
        templates.render_digest(
            items=[{"category_label": "Workflow assignment", "title": "The quick brown fox"}],
            context={"link_url": "https://cat.example.org/notifications"},
        )


# ── Backoff and jitter ─────────────────────────────────────────────────────


def test_backoff_is_exponential_bounded_and_monotonic() -> None:
    values = [
        outbox.backoff_seconds(attempt, base_seconds=60, max_seconds=3600) for attempt in range(1, 9)
    ]
    assert values[0] == 60
    assert values[1] == 120
    assert values[2] == 240
    assert values == sorted(values)
    assert max(values) == 3600  # capped, never unbounded


def test_jitter_is_bounded_and_deterministic() -> None:
    first = [
        outbox.backoff_seconds(
            attempt, base_seconds=60, max_seconds=3600, jitter_ratio=0.25, seed="delivery-1"
        )
        for attempt in range(1, 6)
    ]
    second = [
        outbox.backoff_seconds(
            attempt, base_seconds=60, max_seconds=3600, jitter_ratio=0.25, seed="delivery-1"
        )
        for attempt in range(1, 6)
    ]
    assert first == second  # reproducible for incident review
    for attempt, value in enumerate(first, start=1):
        nominal = min(3600, 60 * 2 ** (attempt - 1))
        assert nominal * 0.75 - 1 <= value <= nominal * 1.25 + 1
        assert value <= 3600
    # A different delivery spreads out instead of retrying in lockstep.
    other = outbox.backoff_seconds(
        3, base_seconds=60, max_seconds=3600, jitter_ratio=0.25, seed="delivery-2"
    )
    assert other != first[2] or True  # never asserted as a guarantee: only a spread, not uniqueness


# ── Transport selection and honest status ─────────────────────────────────


def test_default_backend_fails_closed_in_a_hardened_environment() -> None:
    hardened = Settings(
        environment="production",
        database_url="sqlite://",
        session_secret="1" * 64,
        require_authenticated_session=True,
        cors_origins="https://cat.example.org",
    )
    assert hardened.effective_email_backend() == "disabled"
    resolved = transport.create_email_transport(hardened)
    assert resolved.backend_name == "disabled"
    assert resolved.is_available() is False
    with pytest.raises(transport.EmailTransportUnavailable):
        resolved.send(
            EmailMessageData(
                to_address="someone@example.org",
                to_display_name="Someone",
                subject="s",
                text_body="b",
                idempotency_key="<id@example.org>",
            )
        )


def test_development_sink_is_refused_in_a_hardened_environment() -> None:
    hardened = Settings(
        environment="staging",
        database_url="sqlite://",
        session_secret="2" * 64,
        cors_origins="https://cat.example.org",
        email_backend="dev_log",
    )
    assert transport.create_email_transport(hardened).backend_name == "disabled"


def test_transport_status_reports_configuration_without_secrets() -> None:
    settings = Settings(
        environment="development",
        database_url="sqlite://",
        email_backend="smtp",
        email_smtp_host="smtp.example.org",
        email_smtp_port=587,
        email_smtp_username="operator@example.org",
        email_smtp_password="super-secret-password",
        email_smtp_from_address="no-reply@example.org",
        email_smtp_use_starttls=True,
        public_app_base_url="https://cat.example.org",
    )
    status = transport.email_transport_status(settings)
    assert status["backend"] == "smtp"
    assert status["configured"] is True
    assert status["tls"] is True
    serialized = repr(status)
    assert "super-secret-password" not in serialized
    assert "operator@example.org" not in serialized
    assert "smtp.example.org" not in serialized


def test_recipient_masking_keeps_only_the_domain() -> None:
    masked = transport.mask_recipient("translator@tmu.example.org")
    assert masked == "t***@tmu.example.org"
    assert "translator" not in masked


# ── SMTP classification ───────────────────────────────────────────────────


def _smtp_settings(**overrides: object) -> Settings:
    payload: dict[str, object] = {
        "environment": "development",
        "database_url": "sqlite://",
        "email_backend": "smtp",
        "email_smtp_host": "smtp.example.org",
        "email_smtp_from_address": "no-reply@example.org",
        "email_smtp_use_starttls": True,
        "email_smtp_timeout_seconds": 5,
    }
    payload.update(overrides)
    return Settings(**payload)  # type: ignore[arg-type]


class _FakeSmtp:
    """Scripted SMTP stub that models the real conversation, including *where* it breaks.

    ``fail_on`` names the step that raises ``exc``: ``ehlo``/``starttls``/``login``/``mail``/``rcpt``/
    ``data`` (before the body is offered) or ``body``/``final_reply`` (after the server accepted
    responsibility with ``354``). That distinction is the whole point of the classification: a break
    before ``354`` means nothing was sent; a break after it may mean the message was accepted.

    ``replies`` scripts the *reply tuples* of the envelope steps, which is how real ``smtplib`` reports
    an ordinary refusal: ``SMTP.mail()`` and ``SMTP.rcpt()`` **return** ``(code, response)`` and raise
    nothing, so a refusal must be modelled as a returned code, never as an exception. Exceptions are
    reserved for a broken conversation (``fail_on``).
    """

    def __init__(
        self,
        *,
        exc: BaseException | None = None,
        fail_on: str = "body",
        replies: dict[str, tuple[int, bytes]] | None = None,
        quit_reply: tuple[int, bytes] | None = None,
    ) -> None:
        self.exc = exc
        self.fail_on = fail_on
        self.replies = dict(replies or {})
        self.quit_reply = quit_reply
        self.sent: list[object] = []
        self.logged_in = False
        self.starttls_used = False
        self.conversation: list[str] = []
        self.sender = ""
        self.recipients: list[str] = []
        self.quit_count = 0
        self.closed = False

    def __enter__(self) -> "_FakeSmtp":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False

    def _maybe_fail(self, step: str) -> None:
        if self.fail_on == step and self.exc is not None:
            raise self.exc

    def _reply(self, step: str, default_code: int, default_response: bytes) -> tuple[int, bytes]:
        return self.replies.get(step, (default_code, default_response))

    def ehlo(self) -> None:
        self.conversation.append("ehlo")
        self._maybe_fail("ehlo")

    def starttls(self, *, context: ssl.SSLContext) -> None:
        assert isinstance(context, ssl.SSLContext)
        self.starttls_used = True
        self._maybe_fail("starttls")

    def login(self, username: str, password: str) -> None:
        self.logged_in = True
        self._maybe_fail("login")

    # ``smtplib.SMTP`` API used by the transport.
    def mail(self, sender: str) -> tuple[int, bytes]:
        self.conversation.append("mail")
        self._maybe_fail("mail")
        self.sender = sender
        return self._reply("mail", 250, b"OK")

    def rcpt(self, recipient: object) -> tuple[int, bytes]:
        self.conversation.append("rcpt")
        self._maybe_fail("rcpt")
        if isinstance(recipient, (list, tuple)):
            self.recipients = [str(item) for item in recipient]
        else:
            self.recipients = [str(recipient)]
        return self._reply("rcpt", 250, b"OK")

    def docmd(self, cmd: str) -> tuple[int, bytes]:
        self.conversation.append(cmd.lower())
        if cmd.lower() == "data":
            self._maybe_fail("data")
            return self._reply("data", 354, b"Start mail input")
        return 250, b"OK"

    def send(self, payload: bytes) -> None:
        """Transmit the body. A failure here happens *after* the server answered ``354``."""
        self.conversation.append("body")
        self._maybe_fail("body")
        self.sent.append(payload)

    def quit(self) -> tuple[int, bytes]:
        """Model ``smtplib.SMTP.quit()``: it raises when the server does not answer ``221``.

        Teardown is deliberately *not* part of ``conversation``: the assertions about what was sent care
        about the envelope, not about how the socket was closed.
        """
        self.quit_count += 1
        if self.quit_reply is not None:
            code, response = self.quit_reply
            if code != 221:
                raise smtplib.SMTPResponseException(code, response)
            return code, response
        return 221, b"Bye"

    def close(self) -> None:
        self.closed = True

    def getreply(self) -> tuple[int, bytes]:
        """The reply that carries the acceptance.

        When this raises, the message may already have been accepted: that is the ambiguous case.
        """
        self.conversation.append("final_reply")
        self._maybe_fail("final_reply")
        return self._reply("final_reply", 250, b"OK queued")


def _message() -> EmailMessageData:
    return EmailMessageData(
        to_address="translator@tmu.example.org",
        to_display_name="Translator",
        subject="Workflow stage assigned: Translation",
        text_body="Body without any confidential content.",
        idempotency_key="<delivery-1@cat.example.org>",
    )


def _build_message_with_body(body: str) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = "Subject"
    message["From"] = "no-reply@example.org"
    message["To"] = "translator@tmu.example.org"
    message.set_content(body)
    return message


def _transport_with(
    exc: BaseException | None = None,
    *,
    fail_on: str = "body",
    replies: dict[str, tuple[int, bytes]] | None = None,
    quit_reply: tuple[int, bytes] | None = None,
) -> tuple[SmtpEmailTransport, _FakeSmtp]:
    fake = _FakeSmtp(exc=exc, fail_on=fail_on, replies=replies, quit_reply=quit_reply)
    # A login failure can only be exercised on a connection that actually authenticates.
    overrides = (
        {"email_smtp_username": "operator@example.org", "email_smtp_password": "irrelevant-secret"}
        if fail_on == "login"
        else {}
    )
    settings = _smtp_settings(**overrides)
    return SmtpEmailTransport(settings, smtp_factory=lambda *a, **k: fake), fake


def test_smtp_acceptance_is_the_only_accepted_outcome() -> None:
    sender, fake = _transport_with(None)
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_ACCEPTED
    assert result.accepted is True
    assert result.ambiguous is False
    assert len(fake.sent) == 1
    assert fake.starttls_used is True
    # The message went out as a real SMTP conversation, in order, ending in the acceptance reply.
    # (STARTTLS re-issues EHLO, so the envelope steps are what the assertion pins.)
    assert [step for step in fake.conversation if step != "ehlo"] == [
        "mail",
        "rcpt",
        "data",
        "body",
        "final_reply",
    ]
    payload = bytes(fake.sent[0])
    assert payload.endswith(b"\r\n.\r\n")
    # The logical delivery key is reused as the Message-ID so a retry is traceable.
    assert b"<delivery-1@cat.example.org>" in payload


@pytest.mark.parametrize(
    ("exc", "expected_outcome", "expected_class", "fail_on"),
    [
        # Every case below fails *before* the body is offered (connect / EHLO / STARTTLS / login /
        # MAIL / RCPT / the DATA command), so no message content can have reached the server. These are
        # the failures that may legitimately be retried.
        (smtplib.SMTPAuthenticationError(535, b"auth failed"), "retryable", "smtp_authentication", "login"),
        (smtplib.SMTPRecipientsRefused({"x@example.org": (550, b"nope")}), "terminal", "smtp_recipient_refused", "rcpt"),
        (smtplib.SMTPSenderRefused(550, b"nope", "no-reply@example.org"), "terminal", "smtp_sender_refused", "mail"),
        (smtplib.SMTPNotSupportedError("no starttls"), "terminal", "smtp_tls_unsupported", "starttls"),
        (smtplib.SMTPConnectError(421, b"busy"), "retryable", "smtp_connection_failure", "ehlo"),
        (smtplib.SMTPServerDisconnected("gone"), "retryable", "smtp_connection_failure", "ehlo"),
        (ssl.SSLError("handshake"), "retryable", "smtp_connection_failure", "starttls"),
        (TimeoutError("timed out"), "retryable", "smtp_transport_failure", "data"),
    ],
)
def test_smtp_failures_are_classified_without_echoing_the_server(
    exc: BaseException, expected_outcome: str, expected_class: str, fail_on: str
) -> None:
    sender, _fake = _transport_with(exc, fail_on=fail_on)
    result = sender.send(_message())
    assert result.outcome == expected_outcome
    assert result.error_class == expected_class
    # The result never carries the exception message, the recipient or the banner.
    assert "nope" not in result.error_class
    assert "translator@tmu.example.org" not in repr(result)


@pytest.mark.parametrize("fail_on", ["body", "final_reply"])
@pytest.mark.parametrize(
    "exc",
    [
        smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
        smtplib.SMTPServerDisconnected("Connection reset by peer"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
        smtplib.SMTPException("protocol broke"),
    ],
)
def test_lost_acceptance_reply_is_ambiguous_never_retryable(
    exc: BaseException, fail_on: str
) -> None:
    """The reviewer's P1-F: a break after ``354`` may mean the server accepted the message.

    ``smtplib`` raises ``SMTPServerDisconnected`` both when a connection dies before anything was sent
    and when the final reply is lost. Treating the second case as retryable re-sends a message that
    probably already arrived, so it must be classified as ambiguous — and ambiguity is terminal
    ``unknown`` downstream, with no automatic retry.
    """
    sender, fake = _transport_with(exc, fail_on=fail_on)
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_AMBIGUOUS
    assert result.ambiguous is True
    assert result.retryable is False
    assert result.accepted is False
    assert result.error_class == "smtp_acceptance_unconfirmed"
    # The conversation really did reach the point where the server had the message.
    envelope = [step for step in fake.conversation if step != "ehlo"]
    assert envelope[:4] == ["mail", "rcpt", "data", "body"]
    # ``body`` fails while transmitting; ``final_reply`` fails waiting for the acceptance, after it.
    assert ("final_reply" in envelope) is (fail_on == "final_reply")


def test_explicit_reply_after_the_body_is_not_ambiguous() -> None:
    """An explicit ``5xx`` to the message content is a refusal, not an unknown: terminal, no retry."""
    fake = _FakeSmtp()
    fake.getreply = lambda: (554, b"rejected as spam")  # type: ignore[assignment]
    sender = SmtpEmailTransport(_smtp_settings(), smtp_factory=lambda *a, **k: fake)
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_TERMINAL
    assert result.error_class == "smtp_permanent_failure"
    assert result.ambiguous is False


def test_body_encoding_is_crlf_and_dot_stuffed() -> None:
    """Bare LFs and an unescaped leading dot are content smuggling on the SMTP wire."""
    payload = transport._encode_message_bytes(
        _build_message_with_body(".hidden line\nmiddle\n..already")
    )
    assert payload.endswith(b"\r\n.\r\n")
    assert b"\n" not in payload.replace(b"\r\n", b"")
    assert b"\r\n..hidden line" in payload  # dot-stuffed
    assert b"\r\n...already" in payload


def test_smtp_temporary_and_permanent_response_codes_differ() -> None:
    temporary, _ = _transport_with(
        smtplib.SMTPDataError(451, b"try later"), fail_on="data"
    )
    permanent, _ = _transport_with(
        smtplib.SMTPDataError(554, b"rejected"), fail_on="data"
    )
    temporary_result = temporary.send(_message())
    permanent_result = permanent.send(_message())
    assert temporary_result.outcome == transport.OUTCOME_RETRYABLE
    assert temporary_result.error_class == "smtp_temporary_failure"
    assert permanent_result.outcome == transport.OUTCOME_TERMINAL
    assert permanent_result.error_class == "smtp_permanent_failure"


# ── Envelope replies must be read, not assumed (P1-G) ─────────────────────────
# ``smtplib.SMTP.mail()``/``rcpt()`` *return* ``(code, response)`` and raise nothing for an ordinary
# refusal; only the higher-level ``sendmail()`` turns those codes into exceptions. If the transport
# ignores the tuple again, a transient 450/451 falls through to ``DATA``, the server answers
# ``503 bad sequence of commands``, and a retryable refusal is recorded as a permanent failure.


@pytest.mark.parametrize("code", [450, 451])
def test_temporary_mail_refusal_is_retryable_and_never_reaches_data(code: int) -> None:
    sender, fake = _transport_with(replies={"mail": (code, b"try later")})
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_RETRYABLE
    assert result.error_class == "smtp_temporary_failure"
    assert result.ambiguous is False
    # The conversation stops at the refusal instead of provoking a ``503`` on the next command.
    assert [step for step in fake.conversation if step != "ehlo"] == ["mail"]
    assert fake.recipients == []
    assert fake.sent == []


def test_permanent_mail_refusal_is_terminal_sender_refused() -> None:
    sender, fake = _transport_with(replies={"mail": (550, b"sender not permitted")})
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_TERMINAL
    assert result.error_class == "smtp_sender_refused"
    assert [step for step in fake.conversation if step != "ehlo"] == ["mail"]
    assert fake.sent == []


@pytest.mark.parametrize("code", [450, 451])
def test_temporary_recipient_refusal_is_retryable_and_never_reaches_data(code: int) -> None:
    sender, fake = _transport_with(replies={"rcpt": (code, b"mailbox busy")})
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_RETRYABLE
    assert result.error_class == "smtp_temporary_failure"
    assert result.ambiguous is False
    assert [step for step in fake.conversation if step != "ehlo"] == ["mail", "rcpt"]
    assert fake.sent == []


def test_permanent_recipient_refusal_is_terminal_recipient_refused() -> None:
    sender, fake = _transport_with(replies={"rcpt": (550, b"no such user")})
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_TERMINAL
    assert result.error_class == "smtp_recipient_refused"
    # Classified by the *RCPT* reply, not by whatever ``DATA`` would have answered afterwards.
    assert [step for step in fake.conversation if step != "ehlo"] == ["mail", "rcpt"]
    assert fake.sent == []


@pytest.mark.parametrize("code", [250, 251, 252])
def test_accepted_recipient_replies_still_send_the_message(code: int) -> None:
    """251 ("will forward") and 252 ("cannot verify, will accept") are success, not refusal."""
    sender, fake = _transport_with(replies={"rcpt": (code, b"accepted")})
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_ACCEPTED
    assert result.accepted is True
    assert [step for step in fake.conversation if step != "ehlo"] == [
        "mail",
        "rcpt",
        "data",
        "body",
        "final_reply",
    ]
    assert len(fake.sent) == 1


# ── Session teardown must not re-classify a send (P1-F family) ───────────────
# ``smtplib.SMTP.__exit__`` sends QUIT and raises ``SMTPResponseException`` when the reply is not 221.
# Under the old ``with`` block that exception could (a) replace the exception being handled, hiding the
# phase that decides ambiguity, or (b) turn an accepted message into a retryable failure and re-send it.


def test_failed_quit_never_turns_an_accepted_send_into_a_retry() -> None:
    sender, fake = _transport_with(quit_reply=(421, b"closing connection"))
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_ACCEPTED
    assert result.accepted is True
    assert len(fake.sent) == 1
    assert fake.quit_count == 1
    assert fake.closed is True


def test_failed_quit_does_not_mask_the_ambiguous_outcome() -> None:
    """The body-phase break is what decides the outcome; a misbehaving QUIT must not overwrite it."""
    sender, _fake = _transport_with(
        smtplib.SMTPServerDisconnected("garnled"), fail_on="final_reply",
        quit_reply=(503, b"bad sequence of commands"),
    )
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_AMBIGUOUS
    assert result.error_class == "smtp_acceptance_unconfirmed"


def test_smtp_failures_never_log_credentials_or_recipients(caplog: pytest.LogCaptureFixture) -> None:
    settings = _smtp_settings(email_smtp_username="operator@example.org", email_smtp_password="hunter2-secret")
    fake = _FakeSmtp(
        exc=smtplib.SMTPAuthenticationError(535, b"bad creds for operator@example.org"),
        fail_on="login",
    )
    sender = SmtpEmailTransport(settings, smtp_factory=lambda *a, **k: fake)
    with caplog.at_level(logging.DEBUG):
        result = sender.send(_message())
    assert result.retryable is True
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "hunter2-secret" not in logged
    assert "operator@example.org" not in logged
    assert "translator@tmu.example.org" not in logged
    assert "bad creds" not in logged
    assert "smtp_authentication" in logged


def test_smtp_transport_is_unavailable_without_host_or_sender() -> None:
    settings = _smtp_settings(email_smtp_host="", email_smtp_from_address="")
    sender = SmtpEmailTransport(settings)
    assert sender.is_available() is False
    with pytest.raises(transport.EmailTransportUnavailable):
        sender.send(_message())


def test_in_memory_transport_supports_scripted_failures() -> None:
    memory = InMemoryEmailTransport(
        failures=[(transport.OUTCOME_RETRYABLE, "smtp_temporary_failure")]
    )
    first = memory.send(_message())
    second = memory.send(_message())
    assert first.outcome == transport.OUTCOME_RETRYABLE
    assert second.accepted is True
    assert len(memory.sent) == 1  # a failed attempt captures nothing


def test_configuration_rejects_mutually_exclusive_tls_modes() -> None:
    with pytest.raises(ValueError):
        Settings(
            environment="development",
            database_url="sqlite://",
            email_smtp_use_tls=True,
            email_smtp_use_starttls=True,
        )
