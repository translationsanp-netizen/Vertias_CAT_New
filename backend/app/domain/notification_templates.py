"""Phase 19 — versioned, reproducible, localization-ready notification email templates.

Design rules
------------
1. **Versioned.** Every template is addressed by ``(key, version)``. The outbox row stores the pair at
   enqueue time, so editing a template later cannot change what an already-queued notification says —
   a disputed email can be reconstructed exactly.
2. **Reproducible.** Rendering is a pure function of ``(key, version, context, locale)``. No clock, no
   environment, no database read. If a stored version no longer exists in code (someone rolled the
   release back past it), rendering raises :class:`UnknownTemplateVersion` instead of silently
   substituting a different message; the worker turns that into a terminal failure that an operator
   can see.
3. **Localization-ready.** The catalogue is keyed ``(key, version) -> {locale: renderer}`` and resolves
   through :func:`resolve_locale`, falling back to ``en-US``. This release ships English copy for every
   template; adding a locale is a new entry, not a redesign.
4. **Minimum necessary metadata only.** A template renders project name, stage display name, category
   label, severity, due date and an authenticated deep link. It has no access to source text, target
   text, segment content or document content — and :func:`render_notification_email` refuses a context
   that contains any of the forbidden keys, so a future caller cannot accidentally start leaking
   confidential material into an email.

Every rendered message carries a plain-text footer telling the recipient where to change their
preferences, because a delivery preference the reader cannot find is not a real preference.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

DEFAULT_LOCALE = "en-US"

#: Keys that must never reach a rendered email body. Named explicitly so the refusal is obvious, but
#: the *enforced* rule is :data:`ALLOWED_CONTEXT_KEYS`: a renderer may only ever see structured,
#: non-confidential metadata, and anything not on that list is refused. A blocklist alone is not a
#: guard — it only rejects the names somebody remembered.
FORBIDDEN_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "source_text",
        "target_text",
        "segment_text",
        "segment_source_text",
        "segment_target_text",
        "source_content",
        "target_content",
        "document_content",
        "glossary_term",
        "term_text",
        "translation",
        "translations",
        "body",
        "summary",
        "notification_body",
    }
)

#: The **only** keys a renderer may receive. Every one is structured metadata produced by the
#: platform (a fixed category label, a bounded state name, a timestamp, a user display name or an
#: absolute link). No free-text field from a notification row is on this list, so a producer cannot
#: smuggle translation content into an email by relabelling it.
ALLOWED_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "app_name",
        "category_label",
        "delivery_reference",
        "due_at",
        "escalation_state",
        "items",
        "level",
        "link_url",
        "note",
        "preferences_url",
        "project_name",
        "reason",
        "recipient_display_name",
        # Phase 23 — a scheduled-report notice names the *kind* of report and the *period* it covers, and
        # nothing else. Both are closed, platform-generated vocabulary (a report-kind label and a bounded
        # window label), never a figure, a title typed by a user, or a recipient address.
        "report_kind_label",
        "report_window_label",
        "severity",
        "sla_state",
        "stage_name",
        "trigger",
    }
)

#: Keys permitted inside a digest ``items`` entry. A digest is a list of category labels, never of
#: notification text.
ALLOWED_DIGEST_ITEM_KEYS: frozenset[str] = frozenset({"category_label"})


class NotificationTemplateError(RuntimeError):
    """Base class for template problems (never embeds the context it refused to render)."""


class UnknownTemplateVersion(NotificationTemplateError):
    """The stored ``(key, version)`` is not in the catalogue — do not guess a replacement."""


class TemplateContextRefused(NotificationTemplateError):
    """The context contains content that must never appear in an outbound message."""


@dataclass(frozen=True)
class RenderedEmail:
    template_key: str
    template_version: int
    locale: str
    subject: str
    text_body: str


RenderFn = Callable[[Mapping[str, Any]], tuple[str, str]]


def _clean(value: Any, *, limit: int = 200) -> str:
    """Header-safe scalar: no CR/LF/NUL, bounded length, never ``None`` or a raw number."""
    if value is None:
        return ""
    text = str(value)
    cleaned = "".join(ch for ch in text if ch not in {"\r", "\n", "\x00"}).strip()
    return cleaned[:limit]


def _link(context: Mapping[str, Any]) -> str:
    link = _clean(context.get("link_url"), limit=512)
    # The link must be an absolute http(s) URL: an email is delivered outside the browser session, so
    # a relative path would be unusable, and any other scheme (javascript:, data:) is refused.
    if not (link.startswith("https://") or link.startswith("http://")):
        return ""
    return link


def _signature(context: Mapping[str, Any]) -> str:
    app = _clean(context.get("app_name"), limit=80) or "TMU VeritasCAT"
    prefs = _link({"link_url": context.get("preferences_url")})
    footer = [
        "",
        "-- ",
        f"{app} — automated notification. Replies to this address are not monitored.",
    ]
    if prefs:
        footer.append(f"Change which notifications you receive by email: {prefs}")
    return "\n".join(footer)


def _target(context: Mapping[str, Any]) -> tuple[str, str]:
    """Bounded, structured project/stage names for the workflow-family templates.

    Both values are optional **structured** metadata. Notification free text (``title``/``body``) is
    never read: it is producer-supplied arbitrary text and is exactly the channel a confidential
    source/target string would travel along. When a name is absent the clause is dropped rather than
    filled with a placeholder, so an email stays truthful instead of saying "a project".
    """
    return (
        _clean(context.get("project_name"), limit=120),
        _clean(context.get("stage_name"), limit=120),
    )


def _subject_suffix(*parts: str) -> str:
    """``' (a, b)'`` for the non-empty parts, else ``''`` — keeps subjects free of empty brackets."""
    present = [part for part in parts if part]
    return f" ({', '.join(present)})" if present else ""


def _assignment(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    subject = "Workflow stage assigned" + _subject_suffix(stage)
    where = f"The stage '{stage}'" if stage else "A workflow stage"
    if project:
        where += f" on project '{project}'"
    body = f"Hello {assignee},\n\n{where} has been assigned to you.\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _reassignment(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    subject = "Workflow stage reassigned" + _subject_suffix(stage)
    where = f"The stage '{stage}'" if stage else "A workflow stage"
    if project:
        where += f" on project '{project}'"
    body = (
        f"Hello {assignee},\n\n"
        f"{where} has been reassigned to you.\n"
        "If you were not expecting this, contact your project manager.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _returned(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    reason = _clean(context.get("reason"), limit=240)
    subject = "Workflow stage returned" + _subject_suffix(stage)
    where = f"The stage '{stage}'" if stage else "A workflow stage"
    if project:
        where += f" on project '{project}'"
    body = f"Hello {assignee},\n\n{where} was returned to you" + (f": {reason}" if reason else ".") + "\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _sla_warning(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    due = _clean(context.get("due_at"), limit=64)
    state = _clean(context.get("sla_state"), limit=32) or "warning"
    subject = "SLA warning" + _subject_suffix(stage, project)
    where = f"The stage '{stage}'" if stage else "A workflow stage"
    if project:
        where += f" on project '{project}'"
    body = (
        f"{where} is at its SLA warning threshold (state: {state}).\n"
    )
    if due:
        body += f"Target: {due}\n"
    body += "This notice only informs you; it does not change the workflow.\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow: {link}\n"
    return subject, body


def _sla_overdue(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    due = _clean(context.get("due_at"), limit=64)
    subject = "SLA overdue" + _subject_suffix(stage, project)
    where = f"The stage '{stage}'" if stage else "A workflow stage"
    if project:
        where += f" on project '{project}'"
    body = f"{where} has passed its SLA target.\n"
    if due:
        body += f"Target was: {due}\n"
    body += "This notice only informs you; it does not advance or approve anything.\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow: {link}\n"
    return subject, body


def _escalation(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    severity = _clean(context.get("severity"), limit=24) or "medium"
    trigger = _clean(context.get("trigger"), limit=24) or "sla"
    level = _clean(context.get("level"), limit=8) or "1"
    subject = f"SLA escalation ({severity})" + _subject_suffix(project)
    where = f"stage '{stage}'" if stage else "a workflow stage"
    if project:
        where += f" on project '{project}'"
    body = (
        f"A level {level} SLA escalation ({trigger}) was raised for {where} "
        f"with severity '{severity}'.\n\n"
        "This alert notifies only. It does not change, advance, approve or deliver anything, and it "
        "does not bypass any review, QA or delivery approval.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the escalation console: {link}\n"
    return subject, body


def _escalation_update(context: Mapping[str, Any]) -> tuple[str, str]:
    project, stage = _target(context)
    state = _clean(context.get("escalation_state"), limit=24) or "updated"
    note = _clean(context.get("note"), limit=240)
    subject = f"Escalation {state}" + _subject_suffix(stage, project)
    where = f"stage '{stage}'" if stage else "a workflow stage"
    if project:
        where += f" on project '{project}'"
    body = f"The escalation for {where} is now '{state}'.\n" + (f"Note: {note}\n" if note else "")
    link = _link(context)
    if link:
        body += f"\nOpen the escalation console: {link}\n"
    return subject, body


def _delivery_available(context: Mapping[str, Any]) -> tuple[str, str]:
    project, _stage = _target(context)
    reference = _clean(context.get("delivery_reference"), limit=64)
    subject = "A delivery package is available" + _subject_suffix(reference)
    body = (
        (f"A delivery package for '{project}' is available" if project else "A delivery package is available")
        + " in the authenticated handover workspace.\n\n"
        "Sign in to view and acknowledge it. Delivery contents are never included in email.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the handover workspace: {link}\n"
    return subject, body


def _security(context: Mapping[str, Any]) -> tuple[str, str]:
    subject = "Security notice for your account"
    # The category label comes from the fixed catalogue, never from a notification row: an email
    # says *what kind* of event occurred and links to the authenticated workspace for the detail.
    label = _clean(context.get("category_label"), limit=64)
    body = "A security or administrative event affected your account.\n"
    if label:
        body += f"Category: {label}\n"
    body += (
        "\nIf you did not expect this, contact your administrator immediately.\n"
        "This notice cannot be turned off because it concerns account security.\n"
    )
    link = _link(context)
    if link:
        body += f"\nReview your account settings: {link}\n"
    return subject, body


def _generic(context: Mapping[str, Any]) -> tuple[str, str]:
    subject = "You have a new notification"
    label = _clean(context.get("category_label"), limit=64) or "Platform notice"
    body = (
        f"You have a new notification ({label}) in the platform.\n\n"
        "For confidentiality, message details are never included in email; sign in to read it.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen it here: {link}\n"
    return subject, body


def _report_delivery(context: Mapping[str, Any]) -> tuple[str, str]:
    """Phase 23 — "a report you subscribe to is ready", as metadata only.

    No figure, no title, no project or client name, no recipient address and no attachment. The report is
    behind the login, where the reader's access is re-checked; an email that carried the numbers would be a
    copy of evidence that cannot be revoked or corrected.
    """
    kind = _clean(context.get("report_kind_label"), limit=64) or "Report"
    window = _clean(context.get("report_window_label"), limit=96)
    subject = f"Your {kind.lower()} is available"
    if window:
        subject = f"Your {kind.lower()} for {window} is available"
    lines = [f"A {kind.lower()} you subscribe to has been generated.", ""]
    if window:
        lines.append(f"Reporting period: {window}")
    lines += [
        "",
        "For confidentiality, the report itself is not included in this email. Sign in to the reporting "
        "workspace to read it; access is re-checked there.",
    ]
    link = _link(context)
    if link:
        lines.append("")
        lines.append(f"Open the reporting workspace: {link}")
    return subject, "\n".join(lines)


def _digest(context: Mapping[str, Any]) -> tuple[str, str]:
    """Batch email for a ``daily_digest`` user: one line per held notification (metadata only)."""
    items = context.get("items") or []
    count = len(items) if isinstance(items, (list, tuple)) else 0
    subject = f"Your notification digest ({count} item{'s' if count != 1 else ''})"
    lines = ["Here is a summary of notifications that are waiting for you.", ""]
    if isinstance(items, (list, tuple)):
        for item in items:
            if not isinstance(item, Mapping):
                continue
            label = _clean(item.get("category_label"), limit=64) or "Notification"
            lines.append(f"- {label}")
    lines.append("")
    link = _link(context)
    if link:
        lines.append(f"Open the notification centre: {link}")
    return subject, "\n".join(lines)


#: ``(template_key, version) -> {locale: renderer}``. Versions are append-only: never edit a shipped
#: renderer in place, add a new version so already-queued deliveries keep rendering as they were.
_CATALOGUE: dict[tuple[str, int], dict[str, RenderFn]] = {
    ("notification_workflow_assignment", 1): {DEFAULT_LOCALE: _assignment},
    ("notification_workflow_reassignment", 1): {DEFAULT_LOCALE: _reassignment},
    ("notification_workflow_returned", 1): {DEFAULT_LOCALE: _returned},
    ("notification_sla_warning", 1): {DEFAULT_LOCALE: _sla_warning},
    ("notification_sla_overdue", 1): {DEFAULT_LOCALE: _sla_overdue},
    ("notification_escalation", 1): {DEFAULT_LOCALE: _escalation},
    ("notification_escalation_update", 1): {DEFAULT_LOCALE: _escalation_update},
    ("notification_delivery_available", 1): {DEFAULT_LOCALE: _delivery_available},
    ("notification_report_delivery", 1): {DEFAULT_LOCALE: _report_delivery},
    ("notification_security", 1): {DEFAULT_LOCALE: _security},
    ("notification_generic", 1): {DEFAULT_LOCALE: _generic},
    ("notification_digest", 1): {DEFAULT_LOCALE: _digest},
}

DIGEST_TEMPLATE_KEY = "notification_digest"
DIGEST_TEMPLATE_VERSION = 1

#: Latest version per key — used only at enqueue time, never for an existing delivery.
LATEST_VERSIONS: dict[str, int] = {}
for (_key, _version) in _CATALOGUE:
    LATEST_VERSIONS[_key] = max(_version, LATEST_VERSIONS.get(_key, 0))


def resolve_locale(locale: str | None, available: Mapping[str, Any] | None = None) -> str:
    """Case-insensitive locale resolution with a documented ``en-US`` fallback."""
    locales = available or {}
    clean = (locale or "").strip()
    if not clean:
        return DEFAULT_LOCALE
    if clean in locales:
        return clean
    lowered = {key.lower(): key for key in locales}
    if clean.lower() in lowered:
        return lowered[clean.lower()]
    base = clean.split("-")[0].lower()
    for key in locales:
        if key.lower() == base or key.lower().split("-")[0] == base:
            return key
    return DEFAULT_LOCALE


def _assert_no_forbidden_context(context: Mapping[str, Any]) -> None:
    """Refuse anything that is not allowlisted structured metadata.

    Two rules, both enforced: a forbidden key name is rejected with its own message (so the reason is
    unambiguous), and *any* key outside :data:`ALLOWED_CONTEXT_KEYS` is rejected. The second rule is
    what makes this a guard rather than a reminder: a new caller cannot pass notification free text
    to a template by giving it an innocuous name.
    """
    for key in context:
        normalised = str(key).strip().lower()
        if normalised in FORBIDDEN_CONTEXT_KEYS:
            # Deliberately names only the key, never its value.
            raise TemplateContextRefused(
                "Refusing to render a notification email from a context that contains "
                "confidential translation content."
            )
        if normalised not in ALLOWED_CONTEXT_KEYS:
            raise TemplateContextRefused(
                f"Refusing to render a notification email from an unknown context field {normalised!r}: "
                "only structured, non-confidential metadata may reach a template."
            )
    items = context.get("items")
    if items is not None:
        if not isinstance(items, (list, tuple)):
            raise TemplateContextRefused("Digest items must be a sequence of metadata mappings.")
        for item in items:
            if not isinstance(item, Mapping):
                raise TemplateContextRefused("Digest items must be metadata mappings.")
            for key in item:
                if str(key).strip().lower() not in ALLOWED_DIGEST_ITEM_KEYS:
                    raise TemplateContextRefused(
                        "Refusing a digest item field that is not structured category metadata."
                    )


def render_notification_email(
    *,
    template_key: str,
    template_version: int,
    context: Mapping[str, Any],
    locale: str | None = None,
) -> RenderedEmail:
    """Render one email from the versioned catalogue (pure, deterministic, locale-aware)."""
    key = (template_key or "").strip()
    try:
        version = int(template_version)
    except (TypeError, ValueError):
        raise UnknownTemplateVersion("Template version is not an integer.") from None
    entry = _CATALOGUE.get((key, version))
    if entry is None:
        raise UnknownTemplateVersion(
            f"No notification template '{key}' at version {version} in this release."
        )
    resolved_locale = resolve_locale(locale, entry)
    renderer = entry[resolved_locale]
    _assert_no_forbidden_context(context)
    subject, body = renderer(context)
    body = f"{body.rstrip()}\n{_signature(context)}\n"
    return RenderedEmail(
        template_key=key,
        template_version=version,
        locale=resolved_locale,
        subject=_clean(subject, limit=200),
        text_body=body,
    )


def render_digest(
    *, items: list[Mapping[str, Any]], context: Mapping[str, Any], locale: str | None = None
) -> RenderedEmail:
    """Render a digest email over already-safe per-notification metadata."""
    merged = dict(context)
    merged["items"] = items
    return render_notification_email(
        template_key=DIGEST_TEMPLATE_KEY,
        template_version=DIGEST_TEMPLATE_VERSION,
        context=merged,
        locale=locale,
    )


def template_catalogue() -> list[dict[str, Any]]:
    """The template inventory an operator can inspect (key, versions, locales)."""
    out: list[dict[str, Any]] = []
    for (key, version), locales in sorted(_CATALOGUE.items()):
        out.append(
            {
                "template_key": key,
                "version": version,
                "locales": sorted(locales),
                "latest": LATEST_VERSIONS.get(key) == version,
            }
        )
    return out


def format_utc(value: datetime | None) -> str:
    """Stable UTC rendering used in message metadata (never a server-local time)."""
    if value is None:
        return ""
    moment = value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


__all__ = [
    "DEFAULT_LOCALE",
    "DIGEST_TEMPLATE_KEY",
    "DIGEST_TEMPLATE_VERSION",
    "ALLOWED_CONTEXT_KEYS",
    "ALLOWED_DIGEST_ITEM_KEYS",
    "FORBIDDEN_CONTEXT_KEYS",
    "LATEST_VERSIONS",
    "NotificationTemplateError",
    "RenderedEmail",
    "TemplateContextRefused",
    "UnknownTemplateVersion",
    "format_utc",
    "render_digest",
    "render_notification_email",
    "resolve_locale",
    "template_catalogue",
]
