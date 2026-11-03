"""Concept-oriented Terminology management and segment term recognizer.

Implements Report §19.2 and §29.9:
- Concept -> language terms (preferred, admitted, forbidden)
- Longest non-overlapping source span matching with word/script boundary checks
- Supports Latin, CJK, and Arabic/Persian/Pashto character variants (ك/ک, ي/ی, ZWNJ)
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Term, TermConcept, Termbase
from app.domain.identifiers import canonicalize_bcp47, locales_compatible, normalize_for_matching
from app.qa.engine import RecognizedConceptHit

_WORD_SCRIPT_BOUNDARY = r"[\w\u0600-\u06ff\u0750-\u077f]"


@dataclass(frozen=True)
class _CompiledConceptEntry:
    concept_id: str
    source_patterns: tuple[tuple[str, str, re.Pattern[str]], ...]
    preferred_targets: tuple[str, ...]
    admitted_targets: tuple[str, ...]
    forbidden_targets: tuple[str, ...]


class CompiledTermbaseMatcher:
    """In-memory precompiled terminology recognizer for batch QA and segment checks."""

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

        raw_matches: list[tuple[int, int, str, str, _CompiledConceptEntry]] = []
        for entry in self._compiled_concepts:
            for term_norm, term_text, pattern in entry.source_patterns:
                if term_norm not in src_norm:
                    continue
                for m in pattern.finditer(src_norm):
                    raw_matches.append((m.start(), m.end(), entry.concept_id, term_text, entry))

        if not raw_matches:
            return []

        # Prefer longest non-overlapping spans (Report §19.2, §29.9)
        raw_matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
        selected: list[tuple[int, int, str, str, _CompiledConceptEntry]] = []
        occupied_end = -1
        seen_concepts: set[str] = set()
        for start, end, cid, st_text, entry in raw_matches:
            if start >= occupied_end and cid not in seen_concepts:
                selected.append((start, end, cid, st_text, entry))
                occupied_end = end
                seen_concepts.add(cid)

        return [
            RecognizedConceptHit(
                concept_id=cid,
                source_term=st_text,
                preferred_targets=list(entry.preferred_targets),
                admitted_targets=list(entry.admitted_targets),
                forbidden_targets=list(entry.forbidden_targets),
            )
            for _, _, cid, st_text, entry in selected
        ]


def build_termbase_matcher(
    session: Session,
    *,
    termbase_id: str | None,
    source_locale: str,
    target_locale: str,
) -> CompiledTermbaseMatcher:
    """Load termbase concepts once and precompile Unicode boundary patterns."""
    if not termbase_id:
        return CompiledTermbaseMatcher(source_locale=source_locale, compiled_concepts=())

    concepts = session.scalars(
        select(TermConcept)
        .where(TermConcept.termbase_id == termbase_id)
        .options(selectinload(TermConcept.terms))
    ).all()
    if not concepts:
        return CompiledTermbaseMatcher(source_locale=source_locale, compiled_concepts=())

    compiled: list[_CompiledConceptEntry] = []
    for concept in concepts:
        src_patterns: list[tuple[str, str, re.Pattern[str]]] = []
        preferred: list[str] = []
        admitted: list[str] = []
        forbidden: list[str] = []

        for t in concept.terms:
            if locales_compatible(t.locale, source_locale) and t.status != "forbidden" and t.term_norm:
                pat = re.compile(
                    rf"(?<!{_WORD_SCRIPT_BOUNDARY}){re.escape(t.term_norm)}(?!{_WORD_SCRIPT_BOUNDARY})",
                    flags=re.UNICODE,
                )
                src_patterns.append((t.term_norm, t.term_text, pat))
            if locales_compatible(t.locale, target_locale):
                if t.status == "preferred":
                    preferred.append(t.term_text)
                elif t.status == "admitted":
                    admitted.append(t.term_text)
                elif t.status == "forbidden":
                    forbidden.append(t.term_text)

        if src_patterns:
            compiled.append(
                _CompiledConceptEntry(
                    concept_id=concept.id,
                    source_patterns=tuple(src_patterns),
                    preferred_targets=tuple(preferred),
                    admitted_targets=tuple(admitted),
                    forbidden_targets=tuple(forbidden),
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
    termbase_id: str | None,
    source_plain: str,
    source_locale: str,
    target_locale: str,
) -> list[RecognizedConceptHit]:
    """Recognize source concepts in a segment and return preferred/admitted/forbidden target terms."""
    if not termbase_id or not source_plain.strip():
        return []
    matcher = build_termbase_matcher(
        session,
        termbase_id=termbase_id,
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
