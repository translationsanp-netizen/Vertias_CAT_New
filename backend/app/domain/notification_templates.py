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

#: Keys that must never reach a rendered email body. Checked defensively on every render.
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
    }
)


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


def _assignment(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    subject = f"Workflow stage assigned: {stage}"
    body = (
        f"Hello {assignee},\n\n"
        f"The stage '{stage}' on project '{project}' has been assigned to you.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _reassignment(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    subject = f"Workflow stage reassigned: {stage}"
    body = (
        f"Hello {assignee},\n\n"
        f"The stage '{stage}' on project '{project}' has been reassigned to you.\n"
        "If you were not expecting this, contact your project manager.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _returned(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    assignee = _clean(context.get("recipient_display_name"), limit=120) or "there"
    reason = _clean(context.get("reason"), limit=240)
    subject = f"Workflow stage returned: {stage}"
    body = (
        f"Hello {assignee},\n\n"
        f"The stage '{stage}' on project '{project}' was returned to you"
        + (f": {reason}" if reason else ".")
        + "\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the workflow to review it: {link}\n"
    return subject, body


def _sla_warning(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    due = _clean(context.get("due_at"), limit=64)
    state = _clean(context.get("sla_state"), limit=32) or "warning"
    subject = f"SLA warning: {stage} ({project})"
    body = (
        f"The stage '{stage}' on project '{project}' is at its SLA warning threshold "
        f"(state: {state}).\n"
    )
    if due:
        body += f"Target: {due}\n"
    body += "This notice only informs you; it does not change the workflow.\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow: {link}\n"
    return subject, body


def _sla_overdue(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    due = _clean(context.get("due_at"), limit=64)
    subject = f"SLA overdue: {stage} ({project})"
    body = (
        f"The stage '{stage}' on project '{project}' has passed its SLA target.\n"
    )
    if due:
        body += f"Target was: {due}\n"
    body += "This notice only informs you; it does not advance or approve anything.\n"
    link = _link(context)
    if link:
        body += f"\nOpen the workflow: {link}\n"
    return subject, body


def _escalation(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    severity = _clean(context.get("severity"), limit=24) or "medium"
    trigger = _clean(context.get("trigger"), limit=24) or "sla"
    level = _clean(context.get("level"), limit=8) or "1"
    subject = f"SLA escalation ({severity}): {project}"
    body = (
        f"A level {level} SLA escalation ({trigger}) was raised for stage '{stage}' on project "
        f"'{project}' with severity '{severity}'.\n\n"
        "This alert notifies only. It does not change, advance, approve or deliver anything, and it "
        "does not bypass any review, QA or delivery approval.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the escalation console: {link}\n"
    return subject, body


def _escalation_update(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "a project"
    stage = _clean(context.get("stage_name"), limit=120) or "a workflow stage"
    state = _clean(context.get("escalation_state"), limit=24) or "updated"
    note = _clean(context.get("note"), limit=240)
    subject = f"Escalation {state}: {stage} ({project})"
    body = (
        f"The escalation for stage '{stage}' on project '{project}' is now '{state}'.\n"
        + (f"Note: {note}\n" if note else "")
    )
    link = _link(context)
    if link:
        body += f"\nOpen the escalation console: {link}\n"
    return subject, body


def _delivery_available(context: Mapping[str, Any]) -> tuple[str, str]:
    project = _clean(context.get("project_name"), limit=120) or "your project"
    reference = _clean(context.get("delivery_reference"), limit=64)
    subject = "A delivery package is available" + (f" ({reference})" if reference else "")
    body = (
        f"A delivery package for '{project}' is available in the authenticated handover "
        "workspace.\n\n"
        "Sign in to view and acknowledge it. Delivery contents are never included in email.\n"
    )
    link = _link(context)
    if link:
        body += f"\nOpen the handover workspace: {link}\n"
    return subject, body


def _security(context: Mapping[str, Any]) -> tuple[str, str]:
    subject = "Security notice for your account"
    what = _clean(context.get("summary"), limit=240) or "A security event affected your account."
    body = (
        f"{what}\n\n"
        "If you did not expect this, contact your administrator immediately.\n"
        "This notice cannot be turned off because it concerns account security.\n"
    )
    link = _link(context)
    if link:
        body += f"\nReview your account settings: {link}\n"
    return subject, body


def _generic(context: Mapping[str, Any]) -> tuple[str, str]:
    title = _clean(context.get("title"), limit=160) or "Platform notification"
    summary = _clean(context.get("summary"), limit=400)
    body = (summary + "\n") if summary else ""
    link = _link(context)
    if link:
        body += f"\nOpen it here: {link}\n"
    return title, body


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
            title = _clean(item.get("title"), limit=160) or "(no title)"
            lines.append(f"- {label}: {title}")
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
    for key in context:
        if str(key).strip().lower() in FORBIDDEN_CONTEXT_KEYS:
            # Deliberately names only the key, never its value.
            raise TemplateContextRefused(
                "Refusing to render a notification email from a context that contains "
                "confidential translation content."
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
