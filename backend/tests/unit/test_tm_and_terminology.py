"""Unit tests for TM exact/context/fuzzy scoring and Pashto/Dari terminology recognition."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Termbase, TranslationMemory
from app.db.session import create_db_engine, seed_default_identities
from app.domain.identifiers import compute_context_hash, normalize_for_matching
from app.interchange.tbx import sanitize_csv_cell
from app.services.term_service import add_concept_with_terms, recognize_terms_for_segment
from app.services.tm_service import (
    lookup_tm_matches,
    search_concordance,
    upsert_tm_entry_from_confirmed_segment,
)


def _setup_session(tmp_path: Path) -> tuple[Session, Settings]:
    db_url = f"sqlite:///{(tmp_path / 'tm_unit.db').as_posix()}"
    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    settings = Settings(database_url=db_url, storage_root=tmp_path / "store")
    engine = create_db_engine(db_url)
    sess = Session(engine)
    seed_default_identities(sess, settings)
    return sess, settings


def test_tm_context_101_exact_100_tag_mismatch_99_and_number_penalized_fuzzy(tmp_path: Path) -> None:
    session, settings = _setup_session(tmp_path)
    try:
        tm = TranslationMemory(
            organisation_id=settings.default_org_id,
            name="Legal TM",
            source_locale="en-US",
            target_locale="fr-FR",
            is_writable=True,
        )
        session.add(tm)
        session.flush()

        s_plain = "Payment is due within 30 calendar days."
        s_norm = normalize_for_matching(s_plain, "en-US")
        ctx_hash = compute_context_hash(s_norm, "header", "footer", "word/document.xml:body")

        upsert_tm_entry_from_confirmed_segment(
            session,
            tm=tm,
            source_locale="en-US",
            target_locale="fr-FR",
            source_text="Payment is due within <g1>30 calendar days</g1>.",
            target_text="Le paiement est dû sous <g1>30 jours calendaires</g1>.",
            source_plain=s_plain,
            target_plain="Le paiement est dû sous 30 jours calendaires.",
            context_hash=ctx_hash,
        )
        session.commit()

        # 1. Same context + same tags -> 101% context_101
        hits_101 = lookup_tm_matches(
            session,
            tm_id=tm.id,
            source_locale="en-US",
            target_locale="fr-FR",
            source_text="Payment is due within <g1>30 calendar days</g1>.",
            source_plain=s_plain,
            context_hash=ctx_hash,
        )
        assert hits_101[0].score == 101
        assert hits_101[0].match_band == "context_101"

        # 2. Different context + same tags -> 100% exact_100
        hits_100 = lookup_tm_matches(
            session,
            tm_id=tm.id,
            source_locale="en-US",
            target_locale="fr-FR",
            source_text="Payment is due within <g1>30 calendar days</g1>.",
            source_plain=s_plain,
            context_hash="other_ctx_hash",
        )
        assert hits_100[0].score == 100
        assert hits_100[0].match_band == "exact_100"

        # 3. Same words, missing inline <g1> tag -> 99% exact_tag_mismatch (never falsely called 100%!)
        hits_99 = lookup_tm_matches(
            session,
            tm_id=tm.id,
            source_locale="en-US",
            target_locale="fr-FR",
            source_text=s_plain,
            source_plain=s_plain,
            context_hash=ctx_hash,
        )
        assert hits_99[0].score == 99
        assert hits_99[0].match_band == "exact_tag_mismatch"

        # 4. Number changed (30 -> 45) -> fuzzy match with explicit number mismatch explanation!
        hits_fuzzy = lookup_tm_matches(
            session,
            tm_id=tm.id,
            source_locale="en-US",
            target_locale="fr-FR",
            source_text="Payment is due within <g1>45 calendar days</g1>.",
            source_plain="Payment is due within 45 calendar days.",
        )
        assert len(hits_fuzzy) == 1
        assert 65 <= hits_fuzzy[0].score <= 90
        assert any("Numbers differ" in ex for ex in hits_fuzzy[0].explanations)

        # 5. Concordance search finds phrase in target
        conc = search_concordance(session, tm_id=tm.id, query="jours calendaires")
        assert len(conc) == 1
    finally:
        session.close()


def test_terminology_recognizer_longest_match_and_arabic_persian_pashto_variants(tmp_path: Path) -> None:
    session, settings = _setup_session(tmp_path)
    try:
        tb = Termbase(organisation_id=settings.default_org_id, name="TMU Legal Glossary")
        session.add(tb)
        session.flush()

        # Short concept ("procurement") vs multiword concept ("public procurement charter")
        add_concept_with_terms(
            session,
            termbase=tb,
            domain="legal",
            terms_input=[
                {"locale": "en-US", "term_text": "procurement", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "تدارکات", "status": "preferred"},
            ],
        )
        add_concept_with_terms(
            session,
            termbase=tb,
            domain="legal",
            terms_input=[
                {"locale": "en-US", "term_text": "public procurement charter", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "منشور تدارکات عامه", "status": "preferred"},
                {"locale": "fa-AF", "term_text": "قرارداد خرید دولتی", "status": "forbidden"},
            ],
        )
        # Dari/Arabic script source concept using Persian ک/ی matched against Arabic ك/ي + ZWNJ
        add_concept_with_terms(
            session,
            termbase=tb,
            domain="notary",
            terms_input=[
                {"locale": "fa-AF", "term_text": "محکمه عالی", "status": "preferred"},
                {"locale": "en-US", "term_text": "Supreme Court", "status": "preferred"},
            ],
        )
        session.commit()

        # Longest non-overlapping match selects "public procurement charter" over bare "procurement"
        en_hits = recognize_terms_for_segment(
            session,
            termbase_id=tb.id,
            source_plain="The Public Procurement Charter governs all bids.",
            source_locale="en-US",
            target_locale="fa-AF",
        )
        assert len(en_hits) == 1
        assert en_hits[0].source_term == "public procurement charter"
        assert en_hits[0].preferred_targets == ["منشور تدارکات عامه"]
        assert en_hits[0].forbidden_targets == ["قرارداد خرید دولتی"]

        # Arabic Kaf/Yeh variant in source segment still recognizes Persian/Dari concept!
        fa_hits = recognize_terms_for_segment(
            session,
            termbase_id=tb.id,
            source_plain="فیصله محكمه\u200cعالي نهایی است.",
            source_locale="fa-AF",
            target_locale="en-US",
        )
        assert len(fa_hits) == 1
        assert fa_hits[0].preferred_targets == ["Supreme Court"]

        # Formula injection guard on CSV export
        assert sanitize_csv_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    finally:
        session.close()
