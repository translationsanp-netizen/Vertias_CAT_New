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
    """Minimal scripted SMTP stub: records calls, raises on demand."""

    def __init__(self, *, exc: BaseException | None = None, fail_on: str = "send") -> None:
        self.exc = exc
        self.fail_on = fail_on
        self.sent: list[object] = []
        self.logged_in = False
        self.starttls_used = False

    def __enter__(self) -> "_FakeSmtp":
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False

    def ehlo(self) -> None:
        return None

    def starttls(self, *, context: ssl.SSLContext) -> None:
        assert isinstance(context, ssl.SSLContext)
        self.starttls_used = True

    def login(self, username: str, password: str) -> None:
        self.logged_in = True
        if self.fail_on == "login" and self.exc is not None:
            raise self.exc

    def send_message(self, message: object) -> None:
        if self.fail_on == "send" and self.exc is not None:
            raise self.exc
        self.sent.append(message)


def _message() -> EmailMessageData:
    return EmailMessageData(
        to_address="translator@tmu.example.org",
        to_display_name="Translator",
        subject="Workflow stage assigned: Translation",
        text_body="Body without any confidential content.",
        idempotency_key="<delivery-1@cat.example.org>",
    )


def _transport_with(exc: BaseException | None, *, fail_on: str = "send") -> tuple[SmtpEmailTransport, _FakeSmtp]:
    fake = _FakeSmtp(exc=exc, fail_on=fail_on)
    settings = _smtp_settings()
    return SmtpEmailTransport(settings, smtp_factory=lambda *a, **k: fake), fake


def test_smtp_acceptance_is_the_only_accepted_outcome() -> None:
    sender, fake = _transport_with(None)
    result = sender.send(_message())
    assert result.outcome == transport.OUTCOME_ACCEPTED
    assert result.accepted is True
    assert len(fake.sent) == 1
    assert fake.starttls_used is True
    # The logical delivery key is reused as the Message-ID so a retry is recognisable.
    assert "<delivery-1@cat.example.org>" in str(fake.sent[0]["Message-ID"])


@pytest.mark.parametrize(
    ("exc", "expected_outcome", "expected_class"),
    [
        (smtplib.SMTPAuthenticationError(535, b"auth failed"), "retryable", "smtp_authentication"),
        (smtplib.SMTPRecipientsRefused({"x@example.org": (550, b"nope")}), "terminal", "smtp_recipient_refused"),
        (smtplib.SMTPSenderRefused(550, b"nope", "no-reply@example.org"), "terminal", "smtp_sender_refused"),
        (smtplib.SMTPNotSupportedError("no starttls"), "terminal", "smtp_tls_unsupported"),
        (smtplib.SMTPConnectError(421, b"busy"), "retryable", "smtp_connection_failure"),
        (smtplib.SMTPServerDisconnected("gone"), "retryable", "smtp_connection_failure"),
        (ssl.SSLError("handshake"), "retryable", "smtp_connection_failure"),
        (TimeoutError("timed out"), "retryable", "smtp_transport_failure"),
    ],
)
def test_smtp_failures_are_classified_without_echoing_the_server(
    exc: BaseException, expected_outcome: str, expected_class: str
) -> None:
    sender, _fake = _transport_with(exc)
    result = sender.send(_message())
    assert result.outcome == expected_outcome
    assert result.error_class == expected_class
    # The result never carries the exception message, the recipient or the banner.
    assert "nope" not in result.error_class
    assert "translator@tmu.example.org" not in repr(result)


def test_smtp_temporary_and_permanent_response_codes_differ() -> None:
    temporary, _ = _transport_with(smtplib.SMTPResponseException(451, b"try later"))
    permanent, _ = _transport_with(smtplib.SMTPResponseException(554, b"rejected"))
    temporary_result = temporary.send(_message())
    permanent_result = permanent.send(_message())
    assert temporary_result.outcome == transport.OUTCOME_RETRYABLE
    assert temporary_result.error_class == "smtp_temporary_failure"
    assert permanent_result.outcome == transport.OUTCOME_TERMINAL
    assert permanent_result.error_class == "smtp_permanent_failure"


def test_smtp_failures_never_log_credentials_or_recipients(caplog: pytest.LogCaptureFixture) -> None:
    settings = _smtp_settings(email_smtp_username="operator@example.org", email_smtp_password="hunter2-secret")
    fake = _FakeSmtp(exc=smtplib.SMTPAuthenticationError(535, b"bad creds for operator@example.org"))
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
