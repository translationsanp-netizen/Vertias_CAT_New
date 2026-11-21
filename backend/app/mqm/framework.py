"""MQM quality frameworks: the taxonomy human linguistic evaluation is expressed in.

This module is deliberately **separate** from :mod:`app.qa.engine`. The deterministic QA engine answers
"does this text violate a rule the software can check?" and its severities (``error``/``warning``/``info``)
describe *machine actionability* — "blocks export" is not a translation-quality judgement. MQM severities
(``critical``/``major``/``minor``/``neutral``) describe *how bad a human judge considers a translation
defect to be*. Overloading one scale with the other would make both meaningless, so this taxonomy gets its
own tables, its own vocabulary and its own versioning.

Everything here is pure: no session, no I/O. The service layer persists the definitions produced here;
the digest produced by :func:`definition_digest` is what makes a published version verifiable rather than
merely stored.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable

SEVERITY_CRITICAL = "critical"
SEVERITY_MAJOR = "major"
SEVERITY_MINOR = "minor"
SEVERITY_NEUTRAL = "neutral"

#: Ordered worst-to-least. The order matters: severity adjacency is used by the agreement statistics,
#: and "adjacent" must mean one step on this scale, not an arbitrary pair.
SEVERITIES: tuple[str, ...] = (SEVERITY_CRITICAL, SEVERITY_MAJOR, SEVERITY_MINOR, SEVERITY_NEUTRAL)
SEVERITY_RANK: dict[str, int] = {name: index for index, name in enumerate(SEVERITIES)}

#: Severities that count as defects. ``neutral`` is an informational observation: it is recorded and
#: reported, and it must never contribute points (a "note" that fails a document is a lie).
DEFECT_SEVERITIES: tuple[str, ...] = (SEVERITY_CRITICAL, SEVERITY_MAJOR, SEVERITY_MINOR)

CATEGORY_ACCURACY = "accuracy"
CATEGORY_TERMINOLOGY = "terminology"
CATEGORY_LANGUAGE = "language"
CATEGORY_STYLE = "style"
CATEGORY_LOCALE = "locale"
CATEGORY_FORMATTING = "formatting"
CATEGORY_DOMAIN = "domain"

MAX_CATEGORIES = 24
MAX_SUBCATEGORIES = 24
MAX_LABEL_LENGTH = 120
MAX_VERSION_NOTE_LENGTH = 2000

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


class FrameworkDefinitionError(ValueError):
    """A framework definition is incoherent. Raised before anything is persisted."""


@dataclass(frozen=True)
class CategoryDefinition:
    key: str
    label: str
    description: str = ""
    subcategories: tuple[str, ...] = ()
    #: True for organisation-defined categories (``domain`` extensions). Base categories cannot be removed,
    #: because analytics over a moving category set would be comparing different things year on year.
    custom: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "subcategories": list(self.subcategories),
            "custom": self.custom,
        }


#: The MQM core taxonomy. Starter subcategories are exactly the defect classes the enterprise brief
#: names, so a reviewer is not forced to invent vocabulary on their first evaluation.
BASE_CATEGORIES: tuple[CategoryDefinition, ...] = (
    CategoryDefinition(
        key=CATEGORY_ACCURACY,
        label="Accuracy",
        description="The target does not convey the meaning of the source.",
        subcategories=("mistranslation", "omission", "addition", "untranslated", "meaning_shift"),
    ),
    CategoryDefinition(
        key=CATEGORY_TERMINOLOGY,
        label="Terminology & consistency",
        description="Terminology is wrong, forbidden, or inconsistent with the approved glossary or itself.",
        subcategories=("term_mismatch", "forbidden_term", "inconsistency"),
    ),
    CategoryDefinition(
        key=CATEGORY_LANGUAGE,
        label="Grammar, spelling & punctuation",
        description="The target is grammatically malformed, misspelt, or punctuated incorrectly.",
        subcategories=("grammar", "spelling", "punctuation", "syntax"),
    ),
    CategoryDefinition(
        key=CATEGORY_STYLE,
        label="Fluency, style & register",
        description="The target reads unnaturally or uses a register inappropriate to the audience.",
        subcategories=("fluency", "register", "awkward", "ambiguity"),
    ),
    CategoryDefinition(
        key=CATEGORY_LOCALE,
        label="Locale & cultural appropriateness",
        description="Locale conventions, cultural references or script direction are inappropriate.",
        subcategories=("locale_convention", "cultural_appropriateness", "number_date_format"),
    ),
    CategoryDefinition(
        key=CATEGORY_FORMATTING,
        label="Formatting & tag integrity",
        description="Markup, inline tags, placeholders or layout are damaged in the target.",
        subcategories=("tag_integrity", "markup", "whitespace", "layout"),
    ),
    CategoryDefinition(
        key=CATEGORY_DOMAIN,
        label="Domain-specific",
        description="A domain convention (legal, medical, safety, financial) is not observed.",
        subcategories=(),
    ),
)

BASE_CATEGORY_KEYS: frozenset[str] = frozenset(c.key for c in BASE_CATEGORIES)

#: Weight matrix defaults. Labelled a *default* everywhere it surfaces: an organisation is expected to
#: ratify its own weights, and the platform never presents these as an industry standard.
DEFAULT_SEVERITY_WEIGHTS: dict[str, int] = {
    SEVERITY_CRITICAL: 25,
    SEVERITY_MAJOR: 5,
    SEVERITY_MINOR: 1,
    SEVERITY_NEUTRAL: 0,
}


def _clean_key(value: Any, *, field: str, allow_custom_prefix: bool = True) -> str:
    text = str(value or "").strip().lower()
    if not text:
        raise FrameworkDefinitionError(f"{field} must be a non-empty identifier.")
    if len(text) > 48:
        raise FrameworkDefinitionError(f"{field} '{text[:48]}…' exceeds 48 characters.")
    if not _KEY_RE.match(text):
        raise FrameworkDefinitionError(
            f"{field} '{text}' must start with a letter and contain only lower-case letters, digits and "
            "underscores."
        )
    if not allow_custom_prefix:
        raise FrameworkDefinitionError(f"{field} is not accepted here.")
    return text


def _clean_label(value: Any, *, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise FrameworkDefinitionError(f"{field} must not be empty.")
    if len(text) > MAX_LABEL_LENGTH:
        raise FrameworkDefinitionError(f"{field} exceeds {MAX_LABEL_LENGTH} characters.")
    return text


def _clean_subcategories(values: Iterable[Any], *, category_key: str) -> tuple[str, ...]:
    cleaned: list[str] = []
    for raw in values or ():
        key = _clean_key(raw, field=f"subcategory of '{category_key}'")
        if key in cleaned:
            continue
        cleaned.append(key)
    if len(cleaned) > MAX_SUBCATEGORIES:
        raise FrameworkDefinitionError(
            f"Category '{category_key}' declares {len(cleaned)} subcategories; the limit is "
            f"{MAX_SUBCATEGORIES}."
        )
    return tuple(cleaned)


def normalize_framework_definition(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate an operator-supplied framework definition and return its canonical form.

    Structure, not intent, is validated: the base categories are always present (a framework that
    silently drops "accuracy" would make every historical comparison meaningless), custom categories are
    additive and must not shadow a base key, and every category carries a label so the UI never has to
    render a raw key to a human.
    """
    source = dict(raw or {})
    supplied = source.get("categories")
    if supplied is not None and not isinstance(supplied, (list, tuple)):
        raise FrameworkDefinitionError("categories must be a list of category definitions.")

    by_key: dict[str, CategoryDefinition] = {c.key: c for c in BASE_CATEGORIES}
    order: list[str] = [c.key for c in BASE_CATEGORIES]

    for entry in supplied or ():
        if isinstance(entry, CategoryDefinition):
            key = _clean_key(entry.key, field="category key")
            label = _clean_label(entry.label, field=f"label for category '{key}'")
            subcategories = _clean_subcategories(entry.subcategories, category_key=key)
            description = str(entry.description or "").strip()
        elif isinstance(entry, dict):
            key = _clean_key(entry.get("key"), field="category key")
            if key in BASE_CATEGORY_KEYS:
                # A base category may be *refined* (extra subcategories, better label) but not removed or
                # renamed: analytics key off the stable base keys.
                base = by_key[key]
                label = (
                    _clean_label(entry["label"], field=f"label for category '{key}'")
                    if entry.get("label")
                    else base.label
                )
                subs = list(base.subcategories) + list(entry.get("subcategories") or ())
                subcategories = _clean_subcategories(subs, category_key=key)
                description = str(entry.get("description") or base.description).strip()
            else:
                label = _clean_label(entry.get("label"), field=f"label for category '{key}'")
                subcategories = _clean_subcategories(
                    entry.get("subcategories") or (), category_key=key
                )
                description = str(entry.get("description") or "").strip()
        else:
            raise FrameworkDefinitionError("Each category must be an object with at least a key and label.")

        if description and len(description) > 2000:
            raise FrameworkDefinitionError(f"Description for category '{key}' exceeds 2000 characters.")

        if key not in by_key:
            if len(by_key) >= MAX_CATEGORIES:
                raise FrameworkDefinitionError(
                    f"A framework may declare at most {MAX_CATEGORIES} categories."
                )
            order.append(key)
        by_key[key] = CategoryDefinition(
            key=key,
            label=label,
            description=description,
            subcategories=subcategories,
            custom=key not in BASE_CATEGORY_KEYS,
        )

    categories = [by_key[key].as_dict() for key in order]
    if len(categories) < len(BASE_CATEGORIES):  # pragma: no cover - defensive: base set is always present
        raise FrameworkDefinitionError("A framework must declare every base category.")

    version_note = str(source.get("version_note") or "").strip()
    if len(version_note) > MAX_VERSION_NOTE_LENGTH:
        raise FrameworkDefinitionError(f"version_note exceeds {MAX_VERSION_NOTE_LENGTH} characters.")

    return {
        "schema": "mqm-framework-v1",
        "categories": categories,
        "severities": list(SEVERITIES),
        "version_note": version_note,
    }


def canonical_json(payload: Any) -> str:
    """Deterministic JSON used for digests and stored snapshots (sorted keys, no insignificant spacing)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def definition_digest(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def category_map(definition: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(c["key"]): c for c in definition.get("categories") or ()}


def validate_finding_taxonomy(
    definition: dict[str, Any],
    *,
    category: str,
    severity: str,
    subcategory: str | None = None,
) -> tuple[str, str, str | None]:
    """Validate one finding against a published framework definition.

    Returns ``(category, severity, subcategory)`` normalised. Raises :class:`FrameworkDefinitionError`
    with a message a reviewer can act on — never silently coerces an unknown category to "other", because
    an unknown category is a configuration bug or a stale client, and either way the analytics would lie.
    """
    cat = str(category or "").strip().lower()
    categories = category_map(definition)
    if cat not in categories:
        raise FrameworkDefinitionError(
            f"Category '{category}' is not part of this quality framework. Known categories: "
            f"{', '.join(sorted(categories))}."
        )
    sev = str(severity or "").strip().lower()
    if sev not in SEVERITY_RANK:
        raise FrameworkDefinitionError(
            f"Severity '{severity}' is not an MQM severity. Use one of: {', '.join(SEVERITIES)}."
        )
    sub = str(subcategory or "").strip().lower() or None
    if sub is not None:
        known = categories[cat].get("subcategories") or []
        if sub not in known:
            raise FrameworkDefinitionError(
                f"Subcategory '{sub}' is not declared for category '{cat}'. Known subcategories: "
                f"{', '.join(known) if known else '(none — omit subcategory)'}."
            )
    return cat, sev, sub


def default_framework_definition() -> dict[str, Any]:
    """The starter framework. Presented as a starter, never as an authority."""
    normalized = normalize_framework_definition(
        {
            "version_note": (
                "Default MQM starter taxonomy. Ratify or replace with your organisation's own category "
                "set before using scores in contractual quality clauses."
            )
        }
    )
    return normalized
