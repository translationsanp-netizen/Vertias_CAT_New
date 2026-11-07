"""Translation Memory retrieval, multi-TM cascade reranking, source diffing, concordance, and governance.

Implements Report §1.5, §7, §14.1–14.5, §17.1, and §29.7–29.8:
- 101% Context match (source_hash + context_hash + tag_signature)
- 100% Exact match (source_hash + tag_signature)
- 99% Exact-with-tag-mismatch warning (source_hash matches, tag_signature differs)
- Multi-TM cascade retrieval with configurable reference TM penalties (0..30%)
- Indexed FTS5 trigram / pg_trgm candidate recall + token-Levenshtein / RapidFuzz reranking
  with explicit number-mismatch (-12%) and tag-mismatch (-5%) penalties, explanation badges,
  and word-level source diff tokens
- Side-aware (`source` | `target` | `both`) concordance search across single or multiple TMs
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import difflib
import re
from typing import TYPE_CHECKING, Any

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import TmEntry, TranslationMemory, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_source_hash,
    locales_compatible,
    normalize_for_matching,
)
from app.domain.tags import compute_tag_signature, render_plain_text
from app.qa.engine import extract_canonical_numbers
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
from app.security.permissions import require_resource_management_permission
from app.services.audit_service import record_audit_event

if TYPE_CHECKING:
    from app.services.project_resources import ResolvedTmBinding

_TOKEN_SPLIT_RE = re.compile(r"[\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]+", re.UNICODE)
_DIFF_TOKEN_RE = re.compile(r"\s+|[\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]+|[^\w\s]", re.UNICODE)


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
    tm_name: str = ""
    penalty_applied: int = 0
    is_writable_tm: bool = True
    usage_count: int = 1
    updated_at: str | None = None
    diff_tokens: list[dict[str, str]] = field(default_factory=list)


def _tokenize_norm(norm_text: str) -> list[str]:
    return _TOKEN_SPLIT_RE.findall(norm_text)


def compute_source_diff_tokens(active_source_plain: str, tm_source_plain: str) -> list[dict[str, str]]:
    """Compute word/punctuation-level diff from TM source (`delete`) to active segment source (`insert`)."""
    if active_source_plain == tm_source_plain:
        return [{"op": "equal", "text": tm_source_plain}] if tm_source_plain else []

    tm_toks = _DIFF_TOKEN_RE.findall(tm_source_plain)
    act_toks = _DIFF_TOKEN_RE.findall(active_source_plain)
    matcher = difflib.SequenceMatcher(a=tm_toks, b=act_toks, autojunk=False)
    spans: list[dict[str, str]] = []

    def _append(op: str, chunk: str) -> None:
        if not chunk:
            return
        if spans and spans[-1]["op"] == op:
            spans[-1]["text"] += chunk
        else:
            spans.append({"op": op, "text": chunk})

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            _append("equal", "".join(tm_toks[i1:i2]))
        elif tag == "delete":
            _append("delete", "".join(tm_toks[i1:i2]))
        elif tag == "insert":
            _append("insert", "".join(act_toks[j1:j2]))
        elif tag == "replace":
            _append("delete", "".join(tm_toks[i1:i2]))
            _append("insert", "".join(act_toks[j1:j2]))

    return spans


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


def _apply_binding_metadata(
    hit: TmMatchHit,
    *,
    active_source_plain: str,
    tm_name: str,
    penalty: int,
    is_writable_tm: bool,
    min_score: int,
) -> TmMatchHit | None:
    pen = max(0, min(30, int(penalty)))
    eff_score = max(0, hit.score - pen)
    if eff_score < min_score:
        return None
    eff_band = hit.match_band
    expl = list(hit.explanations)
    if pen > 0:
        expl.append(f"Reference TM penalty (-{pen}%)")
        if eff_score < 100 and eff_band in {"context_101", "exact_100"}:
            eff_band = "fuzzy"
    return TmMatchHit(
        entry_id=hit.entry_id,
        tm_id=hit.tm_id,
        score=eff_score,
        match_band=eff_band,
        source_text=hit.source_text,
        target_text=hit.target_text,
        source_plain=hit.source_plain,
        target_plain=hit.target_plain,
        origin=hit.origin,
        status=hit.status,
        explanations=expl,
        tm_name=tm_name,
        penalty_applied=pen,
        is_writable_tm=is_writable_tm,
        usage_count=hit.usage_count,
        updated_at=hit.updated_at,
        diff_tokens=compute_source_diff_tokens(active_source_plain, hit.source_plain),
    )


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
    tm_name: str = "",
    penalty: int = 0,
    is_writable_tm: bool = True,
) -> list[TmMatchHit]:
    """Retrieve and rank exact, context, and fuzzy TM candidates from a single TM."""
    s_norm = normalize_for_matching(source_plain, source_locale)
    if not s_norm:
        return []
    s_hash = compute_source_hash(s_norm)
    q_tag_sig = compute_tag_signature(source_text)
    raw_min = max(0, min_score)

    raw_hits: list[TmMatchHit] = []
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
        updated_iso = entry.updated_at.isoformat() if entry.updated_at else None
        if entry.tag_signature == q_tag_sig:
            if context_hash and entry.context_hash == context_hash:
                raw_hits.append(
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
                        usage_count=entry.usage_count,
                        updated_at=updated_iso,
                    )
                )
            else:
                raw_hits.append(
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
                        usage_count=entry.usage_count,
                        updated_at=updated_iso,
                    )
                )
        else:
            raw_hits.append(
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
                    usage_count=entry.usage_count,
                    updated_at=updated_iso,
                )
            )

    # Stage 2: Candidate recall via SQLite FTS5 trigram, PostgreSQL pg_trgm GIN index, OR bounded fallback
    candidate_ids: list[str] = []
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "sqlite" and len(s_norm) >= 3:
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
        has_pg_trgm = bool(
            session.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')")
            ).scalar()
        )
        if has_pg_trgm:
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
        if score >= raw_min:
            raw_hits.append(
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
                    usage_count=cand.usage_count,
                    updated_at=cand.updated_at.isoformat() if cand.updated_at else None,
                )
            )

    final_hits: list[TmMatchHit] = []
    resolved_name = tm_name
    if not resolved_name:
        tm_obj = session.get(TranslationMemory, tm_id)
        if tm_obj is not None:
            resolved_name = tm_obj.name
            is_writable_tm = bool(tm_obj.is_writable)

    for rh in raw_hits:
        enriched = _apply_binding_metadata(
            rh,
            active_source_plain=source_plain,
            tm_name=resolved_name,
            penalty=penalty,
            is_writable_tm=is_writable_tm,
            min_score=min_score,
        )
        if enriched is not None:
            final_hits.append(enriched)

    final_hits.sort(key=lambda h: (h.score, h.status == "approved", h.usage_count), reverse=True)
    return final_hits[:max_results]


def lookup_tm_matches_cascade(
    session: Session,
    *,
    bindings: Sequence["ResolvedTmBinding"],
    source_locale: str,
    target_locale: str,
    source_text: str,
    source_plain: str,
    context_hash: str | None = None,
    min_score: int = 55,
    max_results: int = 6,
) -> list[TmMatchHit]:
    """Query an ordered cascade of Project TMs, apply penalties, and deduplicate results."""
    if not bindings or not source_plain.strip():
        return []

    by_signature: dict[tuple[str, str], tuple[int, TmMatchHit]] = {}
    for binding in bindings:
        # Query pre-penalty down to (min_score + penalty)? Wait: a score S becomes S - penalty >= min_score -> S >= min_score + penalty
        pre_min = min(101, max(0, min_score + binding.penalty))
        if pre_min > 101:
            continue
        tm_hits = lookup_tm_matches(
            session,
            tm_id=binding.tm.id,
            source_locale=source_locale,
            target_locale=target_locale,
            source_text=source_text,
            source_plain=source_plain,
            context_hash=context_hash,
            min_score=min_score,
            max_results=max_results,
            tm_name=binding.tm.name,
            penalty=binding.penalty,
            is_writable_tm=binding.is_writable,
        )
        for hit in tm_hits:
            dedup_key = (hit.source_text.strip(), hit.target_text.strip())
            existing = by_signature.get(dedup_key)
            if existing is None:
                by_signature[dedup_key] = (binding.priority, hit)
            else:
                prev_prio, prev_hit = existing
                if (hit.score, -binding.priority) > (prev_hit.score, -prev_prio):
                    by_signature[dedup_key] = (binding.priority, hit)

    ranked = sorted(
        by_signature.values(),
        key=lambda item: (item[1].score, item[1].status == "approved", -item[0], item[1].usage_count),
        reverse=True,
    )
    return [h for _, h in ranked[:max_results]]


def search_concordance(
    session: Session,
    *,
    tm_id: str,
    query: str,
    locale: str = "und",
    side: str = "both",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Side-aware (`source` | `target` | `both`) concordance search on a Translation Memory."""
    raw_q = query.strip()
    if not raw_q:
        return []

    tm = session.get(TranslationMemory, tm_id)
    src_locale = tm.source_locale if tm else locale
    tgt_locale = tm.target_locale if tm else locale
    tm_name = tm.name if tm else ""

    side_norm = side.strip().lower() if side else "both"
    if side_norm not in {"source", "target", "both"}:
        side_norm = "both"

    q_src_norm = normalize_for_matching(raw_q, src_locale)
    q_tgt_norm = normalize_for_matching(raw_q, tgt_locale)
    q_fts = q_src_norm if side_norm == "source" else (q_tgt_norm if side_norm == "target" else (q_src_norm or q_tgt_norm))
    if not q_fts:
        return []

    dialect_name = session.get_bind().dialect.name
    candidates: list[TmEntry] = []
    seen_ids: set[str] = set()

    if dialect_name == "sqlite" and len(q_fts) >= 3:
        escaped = '"' + q_fts.replace('"', '""') + '"'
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
        src_pat = f"%{q_src_norm}%"
        tgt_pat = f"%{raw_q}%"
        if side_norm == "source":
            cond = TmEntry.source_norm.ilike(src_pat)
        elif side_norm == "target":
            cond = TmEntry.target_plain.ilike(tgt_pat)
        else:
            cond = (TmEntry.source_norm.ilike(src_pat)) | (TmEntry.target_plain.ilike(tgt_pat))
        for row in session.scalars(
            select(TmEntry)
            .where(TmEntry.tm_id == tm_id, TmEntry.status != "deprecated", cond)
            .order_by(TmEntry.updated_at.desc())
            .limit(250)
        ).all():
            candidates.append(row)
            seen_ids.add(row.id)

    # Supplement with recent entries so short queries (<3 chars) and Arabic/Persian script variants are never missed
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
        in_src = bool(q_src_norm and q_src_norm in e.source_norm)
        t_norm = normalize_for_matching(e.target_plain, e.target_locale)
        in_tgt = bool(q_tgt_norm and q_tgt_norm in t_norm)

        matched = (
            in_src
            if side_norm == "source"
            else (in_tgt if side_norm == "target" else (in_src or in_tgt))
        )
        if matched:
            matched_side = "both" if (in_src and in_tgt) else ("source" if in_src else "target")
            results.append(
                {
                    "entry_id": e.id,
                    "tm_id": e.tm_id,
                    "tm_name": tm_name,
                    "source_locale": e.source_locale,
                    "target_locale": e.target_locale,
                    "source_text": e.source_text,
                    "target_text": e.target_text,
                    "source_plain": e.source_plain,
                    "target_plain": e.target_plain,
                    "origin": e.origin,
                    "status": e.status,
                    "matched_side": matched_side,
                    "usage_count": e.usage_count,
                    "updated_at": e.updated_at.isoformat() if e.updated_at else None,
                }
            )
            if len(results) >= limit:
                break
    return results


def search_cascade_concordance(
    session: Session,
    *,
    bindings: Sequence["ResolvedTmBinding"],
    query: str,
    side: str = "both",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Concordance search across all bound Project TMs in priority order."""
    combined: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for b in bindings:
        hits = search_concordance(
            session,
            tm_id=b.tm.id,
            query=query,
            locale=b.tm.source_locale,
            side=side,
            limit=limit,
        )
        for h in hits:
            pair_key = (h["source_plain"].strip(), h["target_plain"].strip())
            if pair_key not in seen_pairs:
                seen_pairs.add(pair_key)
                combined.append(h)
                if len(combined) >= limit:
                    return combined
    return combined


def create_manual_tm_entry(
    session: Session,
    *,
    tm_id: str,
    source_text: str,
    target_text: str,
    status: str = "approved",
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Transactionally add a manual TM entry with live actor revalidation and FTS sync."""
    ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        require_resource_management_permission(actor, "add TM entry")
        clean_src = source_text.strip()
        clean_tgt = target_text.strip()
        if not clean_src or not clean_tgt:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Both `source_text` and `target_text` are required.",
                http_status=422,
            )

        is_pg = session.get_bind().dialect.name == "postgresql"
        tm_stmt = (
            select(TranslationMemory)
            .where(TranslationMemory.id == tm_id)
            .execution_options(populate_existing=True)
        )
        if is_pg:
            tm_stmt = tm_stmt.with_for_update()
        with session.no_autoflush:
            tm = session.scalar(tm_stmt)
        if tm is None or tm.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Translation memory not found.",
                http_status=404,
            )

        src_plain = render_plain_text(clean_src)
        tgt_plain = render_plain_text(clean_tgt)
        src_norm = normalize_for_matching(src_plain, tm.source_locale)
        eff_status = status if status in {"approved", "unapproved", "deprecated"} else "approved"
        entry = TmEntry(
            tm_id=tm.id,
            organisation_id=actor.organisation_id,
            source_locale=tm.source_locale,
            target_locale=tm.target_locale,
            source_text=clean_src,
            target_text=clean_tgt,
            source_plain=src_plain,
            target_plain=tgt_plain,
            source_norm=src_norm,
            source_hash=compute_source_hash(src_norm),
            context_hash=None,
            tag_signature=compute_tag_signature(clean_src),
            status=eff_status,
            origin="human",
            provenance_json={
                "added_by": actor.user_id,
                "added_by_name": actor.display_name,
            },
            usage_count=1,
        )
        session.add(entry)
        session.flush()
        sync_fts_entry(session, entry)
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="tm.entry_added",
            entity_type="translation_memory",
            entity_id=tm.id,
            summary=f"Added manual TM entry to '{tm.name}' by '{actor.display_name}'.",
            metadata={
                "entry_id": entry.id,
                "actor_name": actor.display_name,
                "actor_role": actor.role,
            },
        )
        session.commit()
        return {"id": entry.id, "status": entry.status}
    except Exception:
        session.rollback()
        raise


def update_manual_tm_entry(
    session: Session,
    *,
    tm_id: str,
    entry_id: str,
    source_text: str,
    target_text: str,
    status: str | None = None,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Transactionally edit an existing TM entry with live actor revalidation and FTS sync."""
    ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        require_resource_management_permission(actor, "edit TM entry")
        clean_src = source_text.strip()
        clean_tgt = target_text.strip()
        if not clean_src or not clean_tgt:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Both `source_text` and `target_text` are required.",
                http_status=422,
            )

        is_pg = session.get_bind().dialect.name == "postgresql"
        tm_stmt = (
            select(TranslationMemory)
            .where(TranslationMemory.id == tm_id)
            .execution_options(populate_existing=True)
        )
        entry_stmt = (
            select(TmEntry)
            .where(TmEntry.id == entry_id)
            .execution_options(populate_existing=True)
        )
        if is_pg:
            tm_stmt = tm_stmt.with_for_update()
            entry_stmt = entry_stmt.with_for_update()
        with session.no_autoflush:
            tm = session.scalar(tm_stmt)
            if tm is None or tm.organisation_id != actor.organisation_id:
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    "TM entry not found.",
                    http_status=404,
                )
            entry = session.scalar(entry_stmt)
        if entry is None or entry.tm_id != tm.id or entry.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "TM entry not found.",
                http_status=404,
            )

        entry.source_text = clean_src
        entry.target_text = clean_tgt
        entry.source_plain = render_plain_text(clean_src)
        entry.target_plain = render_plain_text(clean_tgt)
        entry.source_norm = normalize_for_matching(entry.source_plain, entry.source_locale)
        entry.source_hash = compute_source_hash(entry.source_norm)
        entry.tag_signature = compute_tag_signature(clean_src)
        if status in {"approved", "unapproved", "deprecated"}:
            entry.status = status
        entry.provenance_json = {
            **(entry.provenance_json or {}),
            "updated_by": actor.user_id,
            "updated_by_name": actor.display_name,
        }
        entry.updated_at = utcnow()
        session.flush()
        sync_fts_entry(session, entry)
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="tm.entry_updated",
            entity_type="translation_memory",
            entity_id=tm.id,
            summary=f"Updated TM entry in '{tm.name}' by '{actor.display_name}'.",
            metadata={
                "entry_id": entry.id,
                "actor_name": actor.display_name,
                "actor_role": actor.role,
            },
        )
        session.commit()
        return {"id": entry.id, "status": entry.status}
    except Exception:
        session.rollback()
        raise
