"""Concept-oriented Terminology management, multi-termbase cascade, and exact-span recognizer.

Implements Report §17.1, §19.2, and §29.9:
- Concept -> language terms (`preferred`, `admitted`, `forbidden`) with domain, definition, POS, and notes
- Multi-termbase cascade priority ordering per project
- Longest non-overlapping source span matching with Unicode word/script boundary checks and
  exact `(start, end)` character coordinates in `source_plain` for inline CAT editor highlighting
- Supports Latin, CJK, and Arabic/Persian/Pashto character variants (ك/ک, ي/ی, ZWNJ, harakat)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import Project, Term, TermConcept, Termbase
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.identifiers import canonicalize_bcp47, locales_compatible, normalize_for_matching
from app.qa.engine import RecognizedConceptHit
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
from app.security.permissions import (
    is_org_manager,
    is_project_accessible_to_actor,
    require_resource_management_permission,
)
from app.services.audit_service import record_audit_event
from app.services.project_resources import (
    get_project_termbase_cascade,
    sync_primary_resource_bindings,
)

_WORD_SCRIPT_BOUNDARY = r"[\w\u0600-\u06ff\u0750-\u077f]"
_DIACRITIC_OPT = r"[\u064b-\u065f\u0670\u200c]*"

_ARABIC_EQUIV_CLASSES: dict[str, str] = {
    "ك": "[كک]",
    "ک": "[كک]",
    "ي": "[يیئى]",
    "ی": "[يیئى]",
    "ئ": "[يیئى]",
    "ى": "[يیئى]",
    "أ": "[أإآا]",
    "إ": "[أإآا]",
    "آ": "[أإآا]",
    "ا": "[أإآا]",
    "ة": "[ةه]",
    "ه": "[ةه]",
    "ؤ": "[ؤو]",
}


def _build_surface_span_pattern(raw_term: str) -> re.Pattern[str]:
    """Build a Unicode word-bounded regex matching `raw_term` directly in `source_plain`
    so `match.start()` / `match.end()` reflect exact surface character offsets."""
    pieces: list[str] = []
    i = 0
    stripped = raw_term.strip()
    n = len(stripped)
    while i < n:
        ch = stripped[i]
        if ch.isspace() or ch == "\u200c":
            while i < n and (stripped[i].isspace() or stripped[i] == "\u200c"):
                i += 1
            pieces.append(r"[\s\u200c]+")
            continue
        if "\u064b" <= ch <= "\u065f" or ch == "\u0670":
            i += 1
            continue
        equiv = _ARABIC_EQUIV_CLASSES.get(ch)
        if equiv:
            pieces.append(equiv + _DIACRITIC_OPT)
        elif "\u0600" <= ch <= "\u077f":
            pieces.append(re.escape(ch) + _DIACRITIC_OPT)
        else:
            pieces.append(re.escape(ch))
        i += 1

    body = "".join(pieces) or re.escape(stripped)
    return re.compile(
        rf"(?<!{_WORD_SCRIPT_BOUNDARY}){body}(?!{_WORD_SCRIPT_BOUNDARY})",
        flags=re.IGNORECASE | re.UNICODE,
    )


@dataclass(frozen=True)
class _CompiledConceptEntry:
    concept_id: str
    termbase_id: str
    termbase_name: str
    domain: str
    definition: str
    priority: int
    source_patterns: tuple[tuple[str, str, re.Pattern[str], re.Pattern[str]], ...]
    preferred_targets: tuple[str, ...]
    admitted_targets: tuple[str, ...]
    forbidden_targets: tuple[str, ...]
    target_terms_detail: tuple[dict[str, str], ...]


class CompiledTermbaseMatcher:
    """In-memory precompiled terminology recognizer for batch QA and segment assistance."""

    def __init__(
        self,
        *,
        source_locale: str,
        compiled_concepts: tuple[_CompiledConceptEntry, ...],
    ) -> None:
        self.source_locale = source_locale
        self._compiled_concepts = compiled_concepts

    def recognize(self, source_plain: str) -> list[RecognizedConceptHit]:
        if not self._compiled_concepts or not source_plain.strip():
            return []

        src_norm = normalize_for_matching(source_plain, self.source_locale)
        if not src_norm:
            return []

        # Collect candidate surface spans: (start, end, priority, term_text, entry)
        raw_matches: list[tuple[int, int, int, str, _CompiledConceptEntry]] = []
        for entry in self._compiled_concepts:
            for term_norm, term_text, norm_pat, surface_pat in entry.source_patterns:
                if term_norm not in src_norm:
                    continue
                surface_hits = list(surface_pat.finditer(source_plain))
                if surface_hits:
                    for m in surface_hits:
                        raw_matches.append((m.start(), m.end(), entry.priority, term_text, entry))
                else:
                    # Fallback if exotic normalization matched `src_norm`
                    for m in norm_pat.finditer(src_norm):
                        raw_matches.append((m.start(), min(len(source_plain), m.end()), entry.priority, term_text, entry))

        if not raw_matches:
            return []

        # Prefer earliest start, then longest span, then highest priority (lowest priority int)
        raw_matches.sort(key=lambda item: (item[0], -(item[1] - item[0]), item[2]))
        occupied: set[tuple[int, int]] = set()
        seen_concept_spans: set[tuple[str, int, int]] = set()
        by_concept: dict[str, tuple[str, _CompiledConceptEntry, list[tuple[int, int]]]] = {}
        concept_order: list[str] = []

        for start, end, _prio, st_text, entry in raw_matches:
            # Block shorter/shifted sub-spans overlapping an already-claimed longer span,
            # while allowing distinct concepts from secondary termbases on the exact same span.
            if any(
                (o_start, o_end) != (start, end) and not (end <= o_start or start >= o_end)
                for o_start, o_end in occupied
            ):
                continue
            cid = entry.concept_id
            if (cid, start, end) in seen_concept_spans:
                continue
            seen_concept_spans.add((cid, start, end))
            occupied.add((start, end))
            if cid not in by_concept:
                by_concept[cid] = (st_text, entry, [(start, end)])
                concept_order.append(cid)
            else:
                by_concept[cid][2].append((start, end))

        results: list[RecognizedConceptHit] = []
        for cid in concept_order:
            st_text, entry, spans = by_concept[cid]
            first_start, first_end = spans[0]
            matched_surface = source_plain[first_start:first_end]
            results.append(
                RecognizedConceptHit(
                    concept_id=cid,
                    source_term=st_text,
                    preferred_targets=list(entry.preferred_targets),
                    admitted_targets=list(entry.admitted_targets),
                    forbidden_targets=list(entry.forbidden_targets),
                    termbase_id=entry.termbase_id,
                    termbase_name=entry.termbase_name,
                    domain=entry.domain,
                    definition=entry.definition,
                    matched_text=matched_surface,
                    spans=spans,
                    target_terms_detail=[dict(d) for d in entry.target_terms_detail],
                )
            )
        return results


def build_termbase_matcher(
    session: Session,
    *,
    termbase_id: str | None = None,
    termbase_ids: Sequence[str] | None = None,
    source_locale: str,
    target_locale: str,
) -> CompiledTermbaseMatcher:
    """Load one or more termbases in priority order and precompile Unicode boundary patterns."""
    ordered_ids: list[str] = []
    if termbase_ids:
        for tid in termbase_ids:
            if tid and tid not in ordered_ids:
                ordered_ids.append(tid)
    elif termbase_id:
        ordered_ids.append(termbase_id)

    if not ordered_ids:
        return CompiledTermbaseMatcher(source_locale=source_locale, compiled_concepts=())

    tb_rows = session.scalars(select(Termbase).where(Termbase.id.in_(ordered_ids))).all()
    tb_name_by_id = {tb.id: tb.name for tb in tb_rows}
    prio_by_tb = {tid: idx for idx, tid in enumerate(ordered_ids, start=1)}

    concepts = session.scalars(
        select(TermConcept)
        .where(TermConcept.termbase_id.in_(ordered_ids))
        .options(selectinload(TermConcept.terms))
    ).all()
    if not concepts:
        return CompiledTermbaseMatcher(source_locale=source_locale, compiled_concepts=())

    concepts_sorted = sorted(
        concepts,
        key=lambda c: (prio_by_tb.get(c.termbase_id, 999), c.created_at or 0),
    )

    compiled: list[_CompiledConceptEntry] = []
    for concept in concepts_sorted:
        src_patterns: list[tuple[str, str, re.Pattern[str], re.Pattern[str]]] = []
        preferred: list[str] = []
        admitted: list[str] = []
        forbidden: list[str] = []
        target_details: list[dict[str, str]] = []

        for t in concept.terms:
            if locales_compatible(t.locale, source_locale) and t.status != "forbidden" and t.term_norm:
                norm_pat = re.compile(
                    rf"(?<!{_WORD_SCRIPT_BOUNDARY}){re.escape(t.term_norm)}(?!{_WORD_SCRIPT_BOUNDARY})",
                    flags=re.UNICODE,
                )
                surf_pat = _build_surface_span_pattern(t.term_text)
                src_patterns.append((t.term_norm, t.term_text, norm_pat, surf_pat))
            if locales_compatible(t.locale, target_locale):
                if t.status == "preferred":
                    preferred.append(t.term_text)
                elif t.status == "admitted":
                    admitted.append(t.term_text)
                elif t.status == "forbidden":
                    forbidden.append(t.term_text)
                target_details.append(
                    {
                        "term_text": t.term_text,
                        "status": t.status,
                        "part_of_speech": t.part_of_speech or "",
                        "note": t.note or "",
                    }
                )

        # Sort target_details so preferred come first, then admitted, then forbidden
        status_rank = {"preferred": 0, "admitted": 1, "forbidden": 2}
        target_details.sort(key=lambda d: status_rank.get(d["status"], 9))

        if src_patterns:
            compiled.append(
                _CompiledConceptEntry(
                    concept_id=concept.id,
                    termbase_id=concept.termbase_id,
                    termbase_name=tb_name_by_id.get(concept.termbase_id, ""),
                    domain=concept.domain or "",
                    definition=concept.definition or "",
                    priority=prio_by_tb.get(concept.termbase_id, 999),
                    source_patterns=tuple(src_patterns),
                    preferred_targets=tuple(preferred),
                    admitted_targets=tuple(admitted),
                    forbidden_targets=tuple(forbidden),
                    target_terms_detail=tuple(target_details),
                )
            )

    return CompiledTermbaseMatcher(
        source_locale=source_locale,
        compiled_concepts=tuple(compiled),
    )


def add_concept_with_terms(
    session: Session,
    *,
    termbase: Termbase,
    domain: str = "",
    definition: str = "",
    terms_input: list[dict[str, str]],
) -> TermConcept:
    concept = TermConcept(
        termbase_id=termbase.id,
        domain=domain.strip(),
        definition=definition.strip(),
    )
    session.add(concept)
    session.flush()

    for item in terms_input:
        loc = canonicalize_bcp47(item["locale"])
        t_text = item["term_text"].strip()
        if not t_text:
            continue
        status = item.get("status", "preferred").strip().lower()
        if status not in {"preferred", "admitted", "forbidden"}:
            status = "preferred"
        term = Term(
            concept_id=concept.id,
            termbase_id=termbase.id,
            locale=loc,
            term_text=t_text,
            term_norm=normalize_for_matching(t_text, loc),
            status=status,
            part_of_speech=item.get("part_of_speech", "").strip(),
            note=item.get("note", "").strip(),
        )
        session.add(term)

    session.flush()
    return concept


def recognize_terms_for_segment(
    session: Session,
    *,
    termbase_id: str | None = None,
    termbase_ids: Sequence[str] | None = None,
    source_plain: str,
    source_locale: str,
    target_locale: str,
) -> list[RecognizedConceptHit]:
    """Recognize source concepts in a segment across one or more termbases."""
    if (not termbase_id and not termbase_ids) or not source_plain.strip():
        return []
    matcher = build_termbase_matcher(
        session,
        termbase_id=termbase_id,
        termbase_ids=termbase_ids,
        source_locale=source_locale,
        target_locale=target_locale,
    )
    return matcher.recognize(source_plain)


def list_termbase_concepts(session: Session, termbase_id: str) -> list[dict[str, Any]]:
    concepts = session.scalars(
        select(TermConcept)
        .where(TermConcept.termbase_id == termbase_id)
        .options(selectinload(TermConcept.terms))
        .order_by(TermConcept.created_at.asc())
    ).all()
    return [
        {
            "id": c.id,
            "domain": c.domain,
            "definition": c.definition,
            "terms": [
                {
                    "id": t.id,
                    "locale": t.locale,
                    "term_text": t.term_text,
                    "status": t.status,
                    "part_of_speech": t.part_of_speech,
                    "note": t.note,
                }
                for t in c.terms
            ],
        }
        for c in concepts
    ]


def quick_add_term_to_project(
    session: Session,
    *,
    project_id: str,
    source_term: str,
    target_term: str,
    target_status: str = "preferred",
    domain: str = "",
    definition: str = "",
    part_of_speech: str = "",
    note: str = "",
    termbase_id: str | None = None,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Transactionally add a quick terminology concept to an accessible project's termbase."""
    ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        clean_src = source_term.strip()
        clean_tgt = target_term.strip()
        if not clean_src or not clean_tgt:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Both `source_term` and `target_term` are required.",
                http_status=422,
            )

        is_pg = session.get_bind().dialect.name == "postgresql"
        with session.no_autoflush:
            proj = session.scalar(
                select(Project)
                .where(Project.id == project_id)
                .execution_options(populate_existing=True)
            )
            if proj is None or not is_project_accessible_to_actor(session, proj, actor):
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    "Project not found.",
                    http_status=404,
                )

            tb_cascade = get_project_termbase_cascade(session, proj)
            bound_tb_ids = {b.termbase.id for b in tb_cascade}

            tb: Termbase | None = None
            clean_tb_id = (termbase_id or "").strip()
            if clean_tb_id:
                tb_stmt = (
                    select(Termbase)
                    .where(Termbase.id == clean_tb_id)
                    .execution_options(populate_existing=True)
                )
                if is_pg:
                    tb_stmt = tb_stmt.with_for_update()
                tb = session.scalar(tb_stmt)
                if tb is None or tb.organisation_id != actor.organisation_id:
                    raise CatDomainError(
                        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                        "Termbase not found.",
                        http_status=404,
                    )
                if not is_org_manager(actor) and tb.id not in bound_tb_ids:
                    raise CatDomainError(
                        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                        "Termbase not found.",
                        http_status=404,
                    )
            elif tb_cascade:
                primary_tb_id = tb_cascade[0].termbase.id
                tb_stmt = (
                    select(Termbase)
                    .where(Termbase.id == primary_tb_id)
                    .execution_options(populate_existing=True)
                )
                if is_pg:
                    tb_stmt = tb_stmt.with_for_update()
                tb = session.scalar(tb_stmt)
                if tb is None or tb.organisation_id != actor.organisation_id:
                    raise CatDomainError(
                        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                        "Termbase not found.",
                        http_status=404,
                    )
            else:
                require_resource_management_permission(actor, "create project termbase")
                if is_pg:
                    proj = session.scalar(
                        select(Project)
                        .where(Project.id == proj.id)
                        .execution_options(populate_existing=True)
                        .with_for_update()
                    )
                    assert proj is not None

        if tb is None:
            tb = Termbase(
                organisation_id=actor.organisation_id,
                name=f"{proj.name} — Project Termbase",
                description="Concept-oriented project glossary",
            )
            session.add(tb)
            session.flush()
            proj.primary_termbase_id = tb.id
            sync_primary_resource_bindings(session, proj)

        tgt_status = target_status.strip().lower()
        if tgt_status not in {"preferred", "admitted", "forbidden"}:
            tgt_status = "preferred"

        concept = add_concept_with_terms(
            session,
            termbase=tb,
            domain=domain.strip() or proj.domain,
            definition=definition.strip(),
            terms_input=[
                {
                    "locale": proj.source_locale,
                    "term_text": clean_src,
                    "status": "preferred",
                    "part_of_speech": part_of_speech.strip(),
                    "note": "",
                },
                {
                    "locale": proj.target_locale,
                    "term_text": clean_tgt,
                    "status": tgt_status,
                    "part_of_speech": part_of_speech.strip(),
                    "note": note.strip(),
                },
            ],
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="termbase.quick_term_added",
            entity_type="term_concept",
            entity_id=concept.id,
            summary=(
                f"Added glossary concept '{clean_src}' -> "
                f"'{clean_tgt}' ({tgt_status}) to '{tb.name}'."
            ),
            metadata={
                "termbase_id": tb.id,
                "actor_name": actor.display_name,
                "actor_role": actor.role,
            },
        )
        session.commit()
        return {
            "concept_id": concept.id,
            "termbase_id": tb.id,
            "termbase_name": tb.name,
            "source_term": clean_src,
            "target_term": clean_tgt,
            "target_status": tgt_status,
        }
    except Exception:
        session.rollback()
        raise
