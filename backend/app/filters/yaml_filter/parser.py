"""YAML localization parser — Vue i18n & Ruby on Rails profiles (Report §11.5, §12).

Profiles (documented compatibility boundaries — see docs/yaml-localization-workflow.md):

- **rails**: every root key is a locale tag (`en:`, `fa:`, `pt-BR:`, …) whose value is
  a nested mapping (Rails `config/locales/*.yml` convention). Translation units are the
  string leaves beneath the locale root; the locale participates in segment identity
  (`/{locale}/key.path`). Multiple roots are supported: the root matching the project
  source language is extracted; other roots are preserved untouched with an explicit
  warning (never silently dropped, never mixed into the source).
- **vue**: no locale-rooted mappings — the whole document is the locale dictionary
  (vue-i18n `messages/*.yml`); identity uses the canonical project source locale.
  Ambiguous documents (some locale-like roots, some not) are rejected with
  `YAML_UNSUPPORTED_PROFILE` and the offending keys listed.

Known non-localization signatures (Kubernetes manifests, Docker Compose, GitHub
Actions workflows) are rejected with actionable diagnostics instead of being ingested
as pseudo-translations.

Translation integrity:
- Interpolation `{name}`, `%{name}` (Rails), `%s`/`%1$s`, `{{var}}` and `$t(key)` are
  protected through the shared placeholder machinery.
- ICU messages (`{count, plural, ...}` / `{name, select, ...}`) are protected as
  single balanced-brace units (nested arms included) — never partially translated.
- Inline HTML/React-style tags reuse the JSON filter's proven converters.
- Plural categories (`one`/`other`/…) are ordinary nested leaves: keys are never
  translated, values are extracted with their full key path as context.
- Arrays, non-string scalars (numbers/bools/null) and empty strings are preserved
  untouched and explicitly counted (arrays additionally warned once per document).
- Anchors/aliases: acyclic shared aliases (and merge keys) are extracted once per
  key path and stay supported. Cyclic alias graphs are rejected by the hardened
  loader (`YAML_UNSUPPORTED_STRUCTURE`, reason `cyclic_alias_reference`) *before*
  this extraction walk runs, so `_walk` can never recurse unboundedly.
- Pashto, Afghan Dari and Arabic leaves flow through the shared Unicode-safe SRX
  segmenter with zero string reversal.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47, primary_language_subtag
from app.domain.tags import TagSpec
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.filters.json_filter.parser import (
    NON_TRANSLATABLE_JSON_KEYS,
    _is_translatable_json_string,
    convert_json_string_to_tagged,
)
from app.filters.yaml_filter.loader import LoadedYaml, load_yaml_document
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

# ISO 639-1 primary subtags (complete alpha-2 set) + script extras relevant to
# this platform's Dari/Pashto/Arabic workflows. Requiring a REGISTERED locale code
# keeps common dictionary keys (`nav`, `icu`, `api`, ...) from masquerading as Rails
# locale roots while still recognizing `en:`, `fa:`, `pt-BR:`, `zh-Hans-CN:`, ...
_ISO639_1 = frozenset(
    """aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch
    co cr cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd
    gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja jv ka
    kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi
    mk ml mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl
    ps pt qu rm rn ro ru rw sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw
    ta te tg th ti tk tl tn to tr tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za
    zh zu""".split()
)
_EXTRA_BARE_LOCALES = frozenset({"prs", "fas", "pus", "arb", "ckb", "yue", "haw"})


def _is_locale_root_key(key: str) -> bool:
    parts = key.split("-")
    primary = parts[0].lower()
    if primary not in _ISO639_1 and primary not in _EXTRA_BARE_LOCALES:
        return False
    if len(parts) == 1:
        return True
    return all(1 <= len(sub) <= 8 and sub.isalnum() for sub in parts[1:])
_ICU_OPEN_RE = re.compile(
    r"\{([A-Za-z_][A-Za-z0-9_.$]*),\s*"
    r"(?:plural|select|number|date|time|spellout|ordinal|duration)\b"
)


def _escape_pointer_token(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _detect_nonlocalization_signature(data: CommentedMap) -> tuple[str, str] | None:
    """Reject well-known NON-localization YAML shapes with actionable messages."""
    keys = set(data.keys())
    if {"apiVersion", "kind"} <= keys and isinstance(data.get("apiVersion"), str):
        return (
            "kubernetes_manifest",
            "This looks like a Kubernetes manifest (apiVersion/kind), not a localization file.",
        )
    services = data.get("services")
    if isinstance(services, CommentedMap) and services:
        service_values = list(services.values())
        if all(isinstance(v, CommentedMap) for v in service_values) or isinstance(
            data.get("version"), str
        ):
            return (
                "docker_compose",
                "This looks like a Docker Compose file (services/version), not a localization file.",
            )
    jobs = data.get("jobs")
    if isinstance(jobs, CommentedMap) and jobs and ("on" in keys):
        if all(isinstance(v, CommentedMap) for v in jobs.values()):
            return (
                "github_workflow",
                "This looks like a GitHub Actions workflow (on/jobs), not a localization file.",
            )
    return None


def _tag_yaml_string(
    raw: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],  # [g_seq, x_seq, ph_seq]
) -> str:
    """Protect ICU compound messages as whole units, then standard placeholders/inline tags.

    ICU (`{count, plural, one {...} other {...}}`) contains nested braces and spaces,
    so a single regex cannot capture it safely. A balanced-brace scanner protects the
    entire construct as one `<phN/>` placeholder (never partially translated), while
    all non-ICU regions go through the JSON filter's proven inline-tag + placeholder
    converter. ICU spans are processed in document order so placeholder numbering is
    deterministic. Malformed (unbalanced) ICU openers fail closed.
    """
    if not raw:
        return raw

    out: list[str] = []
    pos = 0
    for match in _ICU_OPEN_RE.finditer(raw):
        start = match.start()
        if start < pos:
            continue
        depth = 0
        end = None
        for i in range(start, len(raw)):
            ch = raw[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            raise CatDomainError(
                DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
                (
                    "Malformed ICU message: unbalanced braces in "
                    f"'{raw[start : start + 60]}'."
                ),
                stage=ProcessingStage.SEGMENT_EXTRACT,
                http_status=400,
                recovery_hint="Fix the ICU message syntax before uploading.",
                diagnostics={"reason": "invalid_icu_message"},
            )
        if start > pos:
            out.append(
                convert_json_string_to_tagged(raw[pos:start], tag_registry, counters)
            )
        raw_icu = raw[start:end]
        code = f"ph{counters[2]}"
        counters[2] += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=raw_icu[:32],
            native_ref={"kind": "yaml_icu_message", "raw": raw_icu},
            protected_text=raw_icu,
        )
        out.append(f"<{code}/>")
        pos = end

    if pos < len(raw):
        out.append(convert_json_string_to_tagged(raw[pos:], tag_registry, counters))
    return "".join(out)


def parse_yaml_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a Vue i18n / Rails locale YAML file into canonical CAT nodes & segments."""
    _ = extraction_options
    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, _raw = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )
    loaded: LoadedYaml = load_yaml_document(text, filename, settings)

    data: CommentedMap = loaded.data
    warnings: list[dict[str, Any]] = []
    signature = _detect_nonlocalization_signature(data)
    if signature is not None:
        reason, message = signature
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            message,
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=422,
            recovery_hint=(
                "Upload a Vue i18n or Rails locale YAML file (a mapping of "
                "translation keys to strings)."
            ),
            diagnostics={"filename": filename, "reason": reason},
        )

    # ── Profile detection ─────────────────────────────────────────────────────
    locale_roots: list[tuple[str, CommentedMap]] = []
    for k, v in data.items():
        if isinstance(v, CommentedMap) and _is_locale_root_key(str(k)):
            locale_roots.append((str(k), v))

    if locale_roots and len(locale_roots) == len(data):
        profile = "rails"
        roots = locale_roots
    elif not locale_roots:
        profile = "vue"
        roots = []
    else:
        locale_like = [str(k) for k in data if _is_locale_root_key(str(k))]
        other = [str(k) for k in data if not _is_locale_root_key(str(k))]
        raise CatDomainError(
            DiagnosticErrorCode.YAML_UNSUPPORTED_PROFILE,
            (
                f"YAML document '{filename}' mixes locale-rooted keys "
                f"({', '.join(locale_like[:6])}) with dictionary keys "
                f"({', '.join(other[:6])}); the localization profile is ambiguous."
            ),
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=422,
            recovery_hint=(
                "Use either a Rails locale-rooted file (every top-level key is a "
                "locale) or a Vue i18n dictionary file (no locale roots), not both."
            ),
            diagnostics={
                "filename": filename,
                "reason": "ambiguous_locale_roots",
                "locale_like_keys": locale_like[:20],
                "other_keys": other[:20],
            },
        )

    project_src = canonicalize_bcp47(source_locale)
    project_src_primary = primary_language_subtag(source_locale)

    if profile == "rails":
        matching = [
            (loc, mapping)
            for loc, mapping in roots
            if primary_language_subtag(loc) == project_src_primary
        ]
        if len(roots) == 1:
            active = roots
            if not matching:
                warnings.append(
                    {
                        "code": "yaml.source_locale_mismatch",
                        "part_name": filename,
                        "message": (
                            f"File locale root '{roots[0][0]}' does not match the "
                            f"project source locale '{source_locale}'; the file's "
                            "content is still extracted as source text."
                        ),
                    }
                )
        elif matching:
            active = [matching[0]]
            ignored = [loc for loc, _ in roots if loc != matching[0][0]]
            if ignored:
                warnings.append(
                    {
                        "code": "yaml.other_locale_roots_ignored",
                        "part_name": filename,
                        "message": (
                            f"Locale root(s) {', '.join(ignored)} do not match the "
                            f"project source language '{source_locale}' and were left "
                            "untouched (only '{matching[0][0]}' is extracted)."
                        ),
                    }
                )
        else:
            raise CatDomainError(
                DiagnosticErrorCode.YAML_UNSUPPORTED_PROFILE,
                (
                    f"YAML document '{filename}' contains locale roots "
                    f"({', '.join(loc for loc, _ in roots)}) but none matches the "
                    f"project source locale '{source_locale}'."
                ),
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=422,
                recovery_hint=(
                    "Upload the file whose locale root matches the project source "
                    "locale, or fix the project source locale."
                ),
                diagnostics={
                    "filename": filename,
                    "reason": "no_matching_locale_root",
                    "locale_roots": [loc for loc, _ in roots],
                    "project_source_locale": project_src,
                },
            )
    else:
        active = []
        warnings.append(
            {
                "code": "yaml.source_locale_assumed",
                "part_name": filename,
                "message": (
                    f"Vue-style dictionary has no locale root; the project source "
                    f"locale '{source_locale}' is assumed for segment identity."
                ),
            }
        )

    nodes: list[ExtractedNodeData] = []
    node_order = 0
    global_seg_ordinal = 0
    stats_extra: dict[str, Any] = {
        "profile": profile,
        "locale_roots": [loc for loc, _ in roots],
        "active_locales": [loc for loc, _ in active],
        "translatable_leaves": 0,
        "non_string_values": 0,
        "empty_values": 0,
        "arrays_preserved": 0,
        "skipped_non_translatable": 0,
        "icu_messages_protected": 0,
        "node_count": loaded.node_count,
        "alias_count": loaded.alias_count,
        "had_bom": had_bom or loaded.had_bom,
        "had_crlf": loaded.had_crlf,
        "filter_id": detected.filter_id,
    }
    array_warned = False

    exclude_keys = set(NON_TRANSLATABLE_JSON_KEYS)

    def _emit_leaf(
        raw_val: str,
        locale: str,
        key_path: list[str],
        crumb: str,
        tree_prefix: list[str],
    ) -> None:
        nonlocal node_order, global_seg_ordinal, array_warned
        if not _is_translatable_json_string(raw_val):
            stats_extra["skipped_non_translatable"] += 1
            return
        tag_reg: dict[str, TagSpec] = {}
        counters = [1, 1, 1]
        stats_extra["icu_messages_protected"] += len(_ICU_OPEN_RE.findall(raw_val))
        tagged_str = _tag_yaml_string(raw_val, tag_reg, counters)
        if not tagged_str.strip():
            return

        leading_ws = tagged_str[: len(tagged_str) - len(tagged_str.lstrip())]
        trailing_ws = tagged_str[len(tagged_str.rstrip()) :]
        core_tagged = tagged_str.strip()

        pointer = "/" + locale + "".join(
            f"/{_escape_pointer_token(k)}" for k in key_path
        )
        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=pointer,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=True,
        )
        if not segs:
            stats_extra["empty_values"] += 1
            return

        stats_extra["translatable_leaves"] += 1
        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type="yaml_value",
                story_kind=f"yaml_{profile}",
                part_name=filename,
                structural_path=pointer,
                breadcrumb=crumb,
                locator_json={
                    "kind": "yaml_string",
                    # Navigation path in the ORIGINAL tree (original root-key spelling);
                    # identity uses the canonical `pointer` below instead.
                    "key_path": [*tree_prefix, *key_path],
                    "pointer": pointer,
                    "profile": profile,
                    "locale": locale,
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                },
                translatable=True,
                segments=segs,
            )
        )

    def _walk(
        cur: Any,
        locale: str,
        key_path: list[str],
        crumb: str,
        tree_prefix: list[str],
    ) -> None:
        nonlocal array_warned
        if isinstance(cur, CommentedMap):
            for k, v in cur.items():
                k_str = str(k)
                if k_str.lower() in exclude_keys and isinstance(v, str):
                    stats_extra["skipped_non_translatable"] += 1
                    continue
                next_path = [*key_path, k_str]
                next_crumb = f"{crumb}.{k_str}" if crumb else k_str
                if isinstance(v, str):
                    if not v.strip():
                        stats_extra["empty_values"] += 1
                    else:
                        _emit_leaf(v, locale, next_path, next_crumb, tree_prefix)
                elif isinstance(v, CommentedMap):
                    _walk(v, locale, next_path, next_crumb, tree_prefix)
                elif isinstance(v, CommentedSeq):
                    # Arrays have no agreed localization semantics here: preserved
                    # untouched on export, warned once, never extracted.
                    stats_extra["arrays_preserved"] += 1
                    if not array_warned:
                        array_warned = True
                        warnings.append(
                            {
                                "code": "yaml.array_values_not_translated",
                                "part_name": filename,
                                "message": (
                                    "Array values are preserved but not extracted for "
                                    "translation (no agreed localization semantics for "
                                    "arrays in the supported Vue/Rails profiles); translate "
                                    "array items manually if required."
                                ),
                            }
                        )
                else:
                    # int / float / bool / None / timestamp: preserved, counted.
                    stats_extra["non_string_values"] += 1

    if profile == "rails":
        for locale_raw, mapping in active:
            locale = canonicalize_bcp47(locale_raw)
            _walk(mapping, locale, [], locale, tree_prefix=[locale_raw])
    else:
        vue_locale = canonicalize_bcp47(source_locale)
        _walk(data, vue_locale, [], "", tree_prefix=[])

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["yaml"] = stats_extra
    return result
