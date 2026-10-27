"""Concept-oriented Terminology management and segment term recognizer.

Implements Report §19.2 and §29.9:
- Concept -> language terms (preferred, admitted, forbidden)
- Longest non-overlapping source span matching with word/script boundary checks
- Supports Latin, CJK, and Arabic/Persian/Pashto character variants (ك/ک, ي/ی, ZWNJ)
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Term, TermConcept, Termbase
from app.domain.identifiers import canonicalize_bcp47, locales_compatible, normalize_for_matching
from app.qa.engine import RecognizedConceptHit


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

    concepts = session.scalars(
        select(TermConcept)
        .where(TermConcept.termbase_id == termbase_id)
        .options(selectinload(TermConcept.terms))
    ).all()
    if not concepts:
        return []

    src_norm = normalize_for_matching(source_plain, source_locale)
    raw_matches: list[tuple[int, int, str, str, TermConcept]] = []

    for concept in concepts:
        src_terms = [
            t
            for t in concept.terms
            if locales_compatible(t.locale, source_locale) and t.status != "forbidden" and t.term_norm
        ]
        for st in src_terms:
            pattern = (
                r"(?<![\w\u0600-\u06ff\u0750-\u077f])"
                + re.escape(st.term_norm)
                + r"(?![\w\u0600-\u06ff\u0750-\u077f])"
            )
            for m in re.finditer(pattern, src_norm, flags=re.UNICODE):
                raw_matches.append((m.start(), m.end(), concept.id, st.term_text, concept))

    # Prefer longest non-overlapping spans (Report §19.2, §29.9)
    raw_matches.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    selected: list[tuple[int, int, str, str, TermConcept]] = []
    occupied_end = -1
    seen_concepts: set[str] = set()
    for start, end, cid, st_text, concept in raw_matches:
        if start >= occupied_end and cid not in seen_concepts:
            selected.append((start, end, cid, st_text, concept))
            occupied_end = end
            seen_concepts.add(cid)

    hits: list[RecognizedConceptHit] = []
    for _, _, cid, st_text, concept in selected:
        preferred: list[str] = []
        admitted: list[str] = []
        forbidden: list[str] = []
        for t in concept.terms:
            if not locales_compatible(t.locale, target_locale):
                continue
            if t.status == "preferred":
                preferred.append(t.term_text)
            elif t.status == "admitted":
                admitted.append(t.term_text)
            elif t.status == "forbidden":
                forbidden.append(t.term_text)
        hits.append(
            RecognizedConceptHit(
                concept_id=cid,
                source_term=st_text,
                preferred_targets=preferred,
                admitted_targets=admitted,
                forbidden_targets=forbidden,
            )
        )
    return hits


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
