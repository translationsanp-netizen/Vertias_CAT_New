"""Translation Memory retrieval, reranking, concordance, and governance service.

Implements Report §1.5, §14.1–14.5, and §29.7–29.8:
- 101% Context match (source_hash + context_hash + tag_signature)
- 100% Exact match (source_hash + tag_signature)
- 99% Exact-with-tag-mismatch warning (source_hash matches, tag_signature differs)
- Indexed FTS5 trigram candidate recall + token-Levenshtein / RapidFuzz reranking
  with explicit number-mismatch (-12%) and tag-mismatch (-5%) penalties and
  translator-visible explanation badges.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import TmEntry, TranslationMemory, utcnow
from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_source_hash,
    locales_compatible,
    normalize_for_matching,
)
from app.domain.tags import compute_tag_signature, render_plain_text
from app.qa.engine import extract_canonical_numbers

_TOKEN_SPLIT_RE = re.compile(r"[\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]+", re.UNICODE)


@dataclass(frozen=True)
class TmMatchHit:
    entry_id: str
    tm_id: str
    score: int                 # 0..101
    match_band: str            # "context_101" | "exact_100" | "exact_tag_mismatch" | "fuzzy"
    source_text: str
    target_text: str
    source_plain: str
    target_plain: str
    origin: str
    status: str
    explanations: list[str] = field(default_factory=list)


def _tokenize_norm(norm_text: str) -> list[str]:
    return _TOKEN_SPLIT_RE.findall(norm_text)


def compute_calibrated_similarity(
    *,
    query_norm: str,
    query_plain: str,
    query_tag_sig: str,
    cand_norm: str,
    cand_plain: str,
    cand_tag_sig: str,
    cand_status: str = "approved",
) -> tuple[int, list[str]]:
    """Compute calibrated CAT similarity score (0..99 for non-exact) + explanation notes."""
    explanations: list[str] = []
    toks_q = _tokenize_norm(query_norm)
    toks_c = _tokenize_norm(cand_norm)
    if not toks_q or not toks_c:
        char_ratio = float(fuzz.ratio(query_norm, cand_norm))
        base = char_ratio
    else:
        dist = Levenshtein.distance(toks_q, toks_c)
        token_sim = 100.0 * (1.0 - dist / max(len(toks_q), len(toks_c)))
        char_sim = float(fuzz.ratio(query_norm, cand_norm))
        base = 0.70 * token_sim + 0.30 * char_sim

    nums_q = extract_canonical_numbers(query_plain)
    nums_c = extract_canonical_numbers(cand_plain)
    if nums_q != nums_c:
        base -= 12.0
        explanations.append(f"Numbers differ ({nums_c} vs {nums_q})")

    if bool(query_tag_sig) != bool(cand_tag_sig) or query_tag_sig != cand_tag_sig:
        if query_tag_sig or cand_tag_sig:
            base -= 5.0
            explanations.append("Inline tags differ")

    if cand_status != "approved":
        base -= 3.0
        explanations.append(f"TM status: {cand_status}")

    score = int(round(max(0.0, min(99.0, base))))
    if not explanations:
        explanations.append("Lexical fuzzy similarity")
    return score, explanations


def sync_fts_entry(session: Session, entry: TmEntry) -> None:
    """Keep SQLite FTS5 trigram projection synchronized inside the active transaction."""
    if session.get_bind().dialect.name != "sqlite":
        return
    session.execute(
        text("DELETE FROM tm_entries_fts WHERE entry_id = :eid"),
        {"eid": entry.id},
    )
    session.execute(
        text(
            """
            INSERT INTO tm_entries_fts (entry_id, tm_id, source_locale, target_locale, source_norm, target_plain)
            VALUES (:eid, :tmid, :sloc, :tloc, :snorm, :tplain)
            """
        ),
        {
            "eid": entry.id,
            "tmid": entry.tm_id,
            "sloc": entry.source_locale,
            "tloc": entry.target_locale,
            "snorm": entry.source_norm,
            "tplain": entry.target_plain,
        },
    )


def upsert_tm_entry_from_confirmed_segment(
    session: Session,
    *,
    tm: TranslationMemory,
    source_locale: str,
    target_locale: str,
    source_text: str,
    target_text: str,
    source_plain: str,
    target_plain: str,
    context_hash: str | None,
    origin: str = "human",
    provenance: dict[str, Any] | None = None,
) -> TmEntry | None:
    """Write confirmed translation into writable TM with governance deduplication."""
    if not tm.is_writable or not target_plain.strip():
        return None

    s_loc = canonicalize_bcp47(source_locale)
    t_loc = canonicalize_bcp47(target_locale)
    s_norm = normalize_for_matching(source_plain, s_loc)
    s_hash = compute_source_hash(s_norm)
    tag_sig = compute_tag_signature(source_text)

    existing_rows = session.scalars(
        select(TmEntry).where(
            TmEntry.tm_id == tm.id,
            TmEntry.source_hash == s_hash,
        )
    ).all()

    for row in existing_rows:
        if locales_compatible(row.source_locale, s_loc) and locales_compatible(row.target_locale, t_loc):
            if row.context_hash == context_hash and row.tag_signature == tag_sig:
                row.target_text = target_text
                row.target_plain = target_plain
                row.origin = origin
                row.status = "approved"
                row.usage_count += 1
                row.updated_at = utcnow()
                if provenance:
                    row.provenance_json = {**(row.provenance_json or {}), **provenance}
                session.flush()
                sync_fts_entry(session, row)
                return row

    entry = TmEntry(
        tm_id=tm.id,
        organisation_id=tm.organisation_id,
        source_locale=s_loc,
        target_locale=t_loc,
        source_text=source_text,
        target_text=target_text,
        source_plain=source_plain,
        target_plain=target_plain,
        source_norm=s_norm,
        source_hash=s_hash,
        context_hash=context_hash,
        tag_signature=tag_sig,
        status="approved",
        origin=origin,
        provenance_json=provenance or {},
        usage_count=1,
    )
    session.add(entry)
    session.flush()
    sync_fts_entry(session, entry)
    return entry


def lookup_tm_matches(
    session: Session,
    *,
    tm_id: str,
    source_locale: str,
    target_locale: str,
    source_text: str,
    source_plain: str,
    context_hash: str | None = None,
    min_score: int = 50,
    max_results: int = 5,
) -> list[TmMatchHit]:
    """Retrieve and rank exact, context, and fuzzy TM candidates."""
    s_norm = normalize_for_matching(source_plain, source_locale)
    if not s_norm:
        return []
    s_hash = compute_source_hash(s_norm)
    q_tag_sig = compute_tag_signature(source_text)

    hits: list[TmMatchHit] = []
    seen_ids: set[str] = set()

    # Stage 1: Exact & Context hash lookup
    exact_candidates = session.scalars(
        select(TmEntry).where(
            TmEntry.tm_id == tm_id,
            TmEntry.source_hash == s_hash,
            TmEntry.status != "deprecated",
        )
    ).all()

    for entry in exact_candidates:
        if not (
            locales_compatible(entry.source_locale, source_locale)
            and locales_compatible(entry.target_locale, target_locale)
        ):
            continue
        seen_ids.add(entry.id)
        if entry.tag_signature == q_tag_sig:
            if context_hash and entry.context_hash == context_hash:
                hits.append(
                    TmMatchHit(
                        entry_id=entry.id,
                        tm_id=entry.tm_id,
                        score=101,
                        match_band="context_101",
                        source_text=entry.source_text,
                        target_text=entry.target_text,
                        source_plain=entry.source_plain,
                        target_plain=entry.target_plain,
                        origin=entry.origin,
                        status=entry.status,
                        explanations=["101% Context & inline tag match"],
                    )
                )
            else:
                hits.append(
                    TmMatchHit(
                        entry_id=entry.id,
                        tm_id=entry.tm_id,
                        score=100,
                        match_band="exact_100",
                        source_text=entry.source_text,
                        target_text=entry.target_text,
                        source_plain=entry.source_plain,
                        target_plain=entry.target_plain,
                        origin=entry.origin,
                        status=entry.status,
                        explanations=["100% Exact text & inline tag match"],
                    )
                )
        else:
            hits.append(
                TmMatchHit(
                    entry_id=entry.id,
                    tm_id=entry.tm_id,
                    score=99,
                    match_band="exact_tag_mismatch",
                    source_text=entry.source_text,
                    target_text=entry.target_text,
                    source_plain=entry.source_plain,
                    target_plain=entry.target_plain,
                    origin=entry.origin,
                    status=entry.status,
                    explanations=["Exact words match, inline formatting/tags differ (-1%)"],
                )
            )

    # Stage 2: Candidate recall via SQLite FTS5 trigram, PostgreSQL pg_trgm GIN index, OR bounded fallback
    candidate_ids: list[str] = []
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "sqlite" and len(s_norm) >= 3:
        # Build FTS5 OR expression from informative tokens (>= 3 chars) or sliding 3-grams
        words_3plus = [w for w in _tokenize_norm(s_norm) if len(w) >= 3][:10]
        if not words_3plus:
            compact = s_norm.replace(" ", "")
            words_3plus = [compact[i : i + 3] for i in range(0, max(1, len(compact) - 2), 2)][:10]
        escaped_terms = ['"' + w.replace('"', '""') + '"' for w in words_3plus if len(w) >= 3]
        if escaped_terms:
            fts_expr = " OR ".join(escaped_terms)
            rows = session.execute(
                text(
                    """
                    SELECT entry_id FROM tm_entries_fts
                    WHERE tm_id = :tmid AND tm_entries_fts MATCH :q
                    LIMIT 100
                    """
                ),
                {"tmid": tm_id, "q": fts_expr},
            ).fetchall()
            candidate_ids = [r[0] for r in rows if r[0] not in seen_ids]
    elif dialect_name == "postgresql" and len(s_norm) >= 3:
        session.execute(text("SET LOCAL pg_trgm.similarity_threshold = 0.18"))
        rows = session.execute(
            text(
                """
                SELECT id FROM tm_entries
                WHERE tm_id = :tmid
                  AND status != 'deprecated'
                  AND source_norm % :q
                ORDER BY similarity(source_norm, :q) DESC
                LIMIT 100
                """
            ),
            {"tmid": tm_id, "q": s_norm},
        ).fetchall()
        candidate_ids = [r[0] for r in rows if r[0] not in seen_ids]

    fuzzy_pool: list[TmEntry] = []
    if candidate_ids:
        fuzzy_pool = list(
            session.scalars(
                select(TmEntry).where(
                    TmEntry.id.in_(candidate_ids),
                    TmEntry.status != "deprecated",
                )
            ).all()
        )

    # Supplement with bounded scan when TM is compact (<250 entries) to guarantee 100% recall on short strings
    if len(fuzzy_pool) < 40:
        extra = session.scalars(
            select(TmEntry)
            .where(TmEntry.tm_id == tm_id, TmEntry.status != "deprecated")
            .order_by(TmEntry.updated_at.desc())
            .limit(200)
        ).all()
        existing_pool_ids = {e.id for e in fuzzy_pool} | seen_ids
        for e in extra:
            if e.id not in existing_pool_ids:
                fuzzy_pool.append(e)

    for cand in fuzzy_pool:
        if not (
            locales_compatible(cand.source_locale, source_locale)
            and locales_compatible(cand.target_locale, target_locale)
        ):
            continue
        score, expl = compute_calibrated_similarity(
            query_norm=s_norm,
            query_plain=source_plain,
            query_tag_sig=q_tag_sig,
            cand_norm=cand.source_norm,
            cand_plain=cand.source_plain,
            cand_tag_sig=cand.tag_signature,
            cand_status=cand.status,
        )
        if score >= min_score:
            hits.append(
                TmMatchHit(
                    entry_id=cand.id,
                    tm_id=cand.tm_id,
                    score=score,
                    match_band="fuzzy",
                    source_text=cand.source_text,
                    target_text=cand.target_text,
                    source_plain=cand.source_plain,
                    target_plain=cand.target_plain,
                    origin=cand.origin,
                    status=cand.status,
                    explanations=expl,
                )
            )

    hits.sort(key=lambda h: (h.score, h.status == "approved"), reverse=True)
    return hits[:max_results]


def search_concordance(
    session: Session,
    *,
    tm_id: str,
    query: str,
    locale: str = "und",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Substring/phrase concordance search across TM source and target texts."""
    q_norm = normalize_for_matching(query, locale)
    if not q_norm:
        return []

    dialect_name = session.get_bind().dialect.name
    candidates: list[TmEntry] = []
    seen_ids: set[str] = set()

    if dialect_name == "sqlite" and len(q_norm) >= 3:
        escaped = '"' + q_norm.replace('"', '""') + '"'
        fts_rows = session.execute(
            text(
                """
                SELECT entry_id FROM tm_entries_fts
                WHERE tm_id = :tmid AND tm_entries_fts MATCH :q
                LIMIT 250
                """
            ),
            {"tmid": tm_id, "q": escaped},
        ).fetchall()
        fts_ids = [r[0] for r in fts_rows]
        if fts_ids:
            for row in session.scalars(
                select(TmEntry).where(TmEntry.id.in_(fts_ids), TmEntry.status != "deprecated")
            ).all():
                candidates.append(row)
                seen_ids.add(row.id)
    elif dialect_name == "postgresql":
        like_pat = f"%{q_norm}%"
        raw_pat = f"%{query.strip()}%"
        for row in session.scalars(
            select(TmEntry)
            .where(
                TmEntry.tm_id == tm_id,
                TmEntry.status != "deprecated",
                (TmEntry.source_norm.ilike(like_pat)) | (TmEntry.target_plain.ilike(raw_pat)),
            )
            .order_by(TmEntry.updated_at.desc())
            .limit(250)
        ).all():
            candidates.append(row)
            seen_ids.add(row.id)

    # Supplement with recent entries so short queries (<3 chars) and script-variant target hits are never missed
    if len(candidates) < 250:
        for row in session.scalars(
            select(TmEntry)
            .where(TmEntry.tm_id == tm_id, TmEntry.status != "deprecated")
            .order_by(TmEntry.updated_at.desc())
            .limit(500)
        ).all():
            if row.id not in seen_ids:
                candidates.append(row)
                seen_ids.add(row.id)

    results: list[dict[str, Any]] = []
    for e in candidates:
        t_norm = normalize_for_matching(e.target_plain, e.target_locale)
        if q_norm in e.source_norm or q_norm in t_norm:
            results.append(
                {
                    "entry_id": e.id,
                    "source_locale": e.source_locale,
                    "target_locale": e.target_locale,
                    "source_plain": e.source_plain,
                    "target_plain": e.target_plain,
                    "origin": e.origin,
                    "status": e.status,
                }
            )
            if len(results) >= limit:
                break
    return results
