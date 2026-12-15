"""Phase 38 — tests for the deterministic demonstration scenario.

These assert the properties that make the demo dataset safe to publish:

* it is stable (same content hashes the same, so unreviewed edits are caught);
* it is fictional (no real customer, no personal data, reserved domains only);
* it is internally consistent (documents belong to real projects, assignments
  reference real users, coverage values are in range).
"""

from __future__ import annotations

import re

import pytest

from app.demo import scenario
from app.demo.scenario import (
    DEMO_DOCUMENTS,
    DEMO_PROJECTS,
    DEMO_TERM_CONCEPTS,
    DEMO_TM_ENTRIES,
    DEMO_USERS,
    scenario_fingerprint,
)

#: Reserved for documentation/testing (RFC 2606) — can never resolve to a real mailbox.
ALLOWED_EMAIL_DOMAINS = (".example", ".example.com", ".example.org", ".example.net")



def _require_demo_password() -> None:
    """Skip, rather than fail, when the out-of-band demonstration password is absent."""
    import os

    if not os.environ.get(scenario.DEMO_PASSWORD_ENV):
        pytest.skip(
            f"{scenario.DEMO_PASSWORD_ENV} is not set; the demonstration credential is supplied "
            "out of band and is deliberately absent from the repository"
        )


class TestFingerprint:
    def test_fingerprint_is_stable_across_calls(self):
        assert scenario_fingerprint() == scenario_fingerprint()

    def test_fingerprint_is_a_sha256_hex_digest(self):
        assert re.fullmatch(r"[0-9a-f]{64}", scenario_fingerprint())

    def test_fingerprint_changes_when_content_changes(self, monkeypatch):
        """Guards against a silent edit to published demo content."""
        baseline = scenario_fingerprint()
        monkeypatch.setattr(
            scenario,
            "DEMO_TM_ENTRIES",
            scenario.DEMO_TM_ENTRIES + (("A new sentence.", "Ein neuer Satz."),),
        )
        assert scenario_fingerprint() != baseline


class TestFictionalData:
    def test_all_emails_use_reserved_domains(self):
        for user in DEMO_USERS:
            assert user.email.endswith(ALLOWED_EMAIL_DOMAINS), user.email

    def test_no_email_uses_a_brand_used_by_the_platform(self):
        for user in DEMO_USERS:
            domain = user.email.split("@", 1)[1]
            assert "tmu.local" not in domain
            assert "anp" not in domain
            assert "veritascat" not in domain

    def test_user_keys_are_unique(self):
        keys = [u.key for u in DEMO_USERS]
        assert len(keys) == len(set(keys))

    def test_emails_are_unique(self):
        emails = [u.email for u in DEMO_USERS]
        assert len(emails) == len(set(emails))

    def test_every_role_is_represented(self):
        roles = {u.role for u in DEMO_USERS}
        assert {"admin", "pm", "translator", "reviewer", "client"} <= roles

    def test_every_user_has_a_stated_purpose(self):
        for user in DEMO_USERS:
            assert user.purpose.strip(), user.key

    def test_demo_password_is_supplied_by_the_environment(self):
        """The credential must never be committed, so its absence is the safe default."""
        import os

        assert not hasattr(scenario, "DEMO_PASSWORD"), (
            "scenario.DEMO_PASSWORD must not exist as a module constant: a committed "
            "demonstration password is a standing credential leak"
        )
        assert scenario.DEMO_PASSWORD_ENV == "TMU_CAT_DEMO_PASSWORD"
        if not os.environ.get(scenario.DEMO_PASSWORD_ENV):
            with pytest.raises(RuntimeError, match="TMU_CAT_DEMO_PASSWORD"):
                scenario.demo_password()

    def test_demo_password_is_not_the_platform_bootstrap_password(self):
        from app.config import DEFAULT_DEV_DEMO_PASSWORD, LEGACY_DEV_DEMO_PASSWORD

        _require_demo_password()

        assert scenario.demo_password() not in {
            DEFAULT_DEV_DEMO_PASSWORD,
            LEGACY_DEV_DEMO_PASSWORD,
        }

    def test_demo_password_satisfies_the_password_policy(self):
        from app.services.password_policy_service import (
            AccountPasswordContext,
            validate_password_policy,
        )

        _require_demo_password()

        for user in DEMO_USERS:
            validate_password_policy(
                scenario.demo_password(),
                account_context=AccountPasswordContext(
                    email=user.email,
                    display_name=user.display_name,
                    organisation_slug=scenario.DEMO_ORG_SLUG,
                    organisation_name=scenario.DEMO_ORG_NAME,
                    role=user.role,
                ),
            )


class TestProjectsAndDocuments:
    def test_project_keys_are_unique(self):
        keys = [p.key for p in DEMO_PROJECTS]
        assert len(keys) == len(set(keys))

    def test_every_document_targets_an_existing_project(self):
        keys = {p.key for p in DEMO_PROJECTS}
        for doc in DEMO_DOCUMENTS:
            assert doc.project_key in keys, doc.filename

    def test_every_project_has_at_least_one_document(self):
        for project in DEMO_PROJECTS:
            assert scenario.documents_for(project.key), project.key

    def test_document_filenames_are_unique(self):
        names = [d.filename for d in DEMO_DOCUMENTS]
        assert len(names) == len(set(names))

    def test_documents_have_docx_filenames(self):
        for doc in DEMO_DOCUMENTS:
            assert doc.filename.endswith(".docx"), doc.filename

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_coverage_values_are_fractions(self, doc):
        assert 0.0 <= doc.translation_coverage <= 1.0
        assert 0.0 <= doc.review_coverage <= 1.0

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_review_never_exceeds_translation(self, doc):
        assert doc.review_coverage <= doc.translation_coverage

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_documents_are_substantial_enough_to_be_credible(self, doc):
        """A two-sentence document would not survive being screenshotted."""
        assert len(doc.paragraphs) >= 8

    def test_the_dataset_covers_all_three_workflow_states(self):
        """The demo must show completed, in-progress and untouched work at once."""
        coverage = {d.translation_coverage for d in DEMO_DOCUMENTS}
        assert 1.0 in coverage
        assert 0.0 in coverage
        assert any(0.0 < c < 1.0 for c in coverage)

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_document_starts_with_a_title(self, doc):
        assert doc.paragraphs[0].style == "title"

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_paragraph_styles_are_known(self, doc):
        allowed = {"title", "heading1", "heading2", "body", "numbered"}
        for para in doc.paragraphs:
            assert para.style in allowed, (doc.filename, para.style)

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_no_paragraph_is_empty(self, doc):
        for para in doc.paragraphs:
            assert para.text.strip()


class TestTerminologyAndMemory:
    def test_tm_entries_are_pairs_of_non_empty_strings(self):
        for source, target in DEMO_TM_ENTRIES:
            assert source.strip() and target.strip()
            assert source != target

    def test_tm_entries_are_unique_by_source(self):
        sources = [s for s, _ in DEMO_TM_ENTRIES]
        assert len(sources) == len(set(sources))

    def test_tm_has_both_directions_covered_by_locales(self):
        assert scenario.DEMO_TM["source_locale"] == "en"
        assert scenario.DEMO_TM["target_locale"] == "de"

    def test_every_concept_has_both_locales(self):
        for concept in DEMO_TERM_CONCEPTS:
            locales = {c[0] for c in concept["terms"]}
            assert {"en", "de"} <= locales, concept["definition"]

    def test_every_concept_has_exactly_one_preferred_per_locale(self):
        for concept in DEMO_TERM_CONCEPTS:
            for locale in ("en", "de"):
                preferred = [
                    t for t in concept["terms"] if t[0] == locale and t[2] == "preferred"
                ]
                assert len(preferred) == 1, (concept["definition"], locale)

    def test_term_statuses_are_known(self):
        allowed = {"preferred", "admitted", "deprecated"}
        for concept in DEMO_TERM_CONCEPTS:
            for _, _, status in concept["terms"]:
                assert status in allowed

    def test_concepts_are_unique_by_english_term(self):
        english = [t[1] for c in DEMO_TERM_CONCEPTS for t in c["terms"] if t[0] == "en"]
        assert len(english) == len(set(english))


class TestLookups:
    def test_user_lookup_returns_the_match(self):
        assert scenario.user_by_key("pm").role == "pm"

    def test_unknown_user_key_raises(self):
        with pytest.raises(KeyError):
            scenario.user_by_key("does-not-exist")

    def test_project_lookup_returns_the_match(self):
        first = DEMO_PROJECTS[0]
        assert scenario.project_by_key(first.key) is first

    def test_unknown_project_key_raises(self):
        with pytest.raises(KeyError):
            scenario.project_by_key("does-not-exist")


class TestTranslationPairing:
    """Every paragraph must carry a German rendering that matches its source.

    The workspace shows source and target side by side. If the pairing is wrong the
    product *looks broken* in a screenshot — segment "Parties" displaying "The delivery
    takes place within thirty days" reads as a translation failure, not as demo data.
    So the scenario requires a target for every sentence and forbids the mechanical
    fallback from being used for real content.
    """

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_every_paragraph_has_a_target(self, doc):
        missing = [p.text[:50] for p in doc.paragraphs if not p.target.strip()]
        assert not missing, f"{doc.filename} paragraphs without a German target: {missing}"

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_targets_are_not_the_source_repeated(self, doc):
        for para in doc.paragraphs:
            assert para.target.strip().lower() != para.text.strip().lower(), para.text[:60]

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_targets_are_unique_within_a_document(self, doc):
        targets = [p.target.strip() for p in doc.paragraphs]
        assert len(targets) == len(set(targets)), doc.filename

    @pytest.mark.parametrize("doc", DEMO_DOCUMENTS, ids=lambda d: d.filename)
    def test_targets_look_german(self, doc):
        """German renderings must not silently be English prose.

        Headings are short ("1. Vertragsparteien") and carry no article, so the check
        uses German-specific character sequences and vocabulary rather than requiring a
        grammatical marker in every string.
        """
        german_signals = (
            "ä", "ö", "ü", "ß",
            "der ", "die ", "das ", "den ", "dem ", "des ", "und ", "ist ", "sind ",
            "wird ", "werden ", "nicht ", "eine ", "einer ", "für ", "mit ", "sowie ",
            "vertragsparteien", "leistungsumfang", "vertraulichkeit", "anwendbares",
            "hausanschlusspunkt", "unterbrechung", "lieferung", "abnahme", "zuschlag",
            "montage", "verdrahtung", "inbetriebnahme", "messeinrichtung", "anlage ",
            "bekanntmachung", "auftraggeber", "auftragnehmer", "schriftform",
            "sicherheitshinweis", "meilensteine", "umfang", "einreichung",
            "parteien", "laufzeit", "kündigung", "montageanleitung",
        )
        for para in doc.paragraphs:
            t = para.target.lower()
            assert any(sig in t for sig in german_signals), (para.text[:40], para.target[:60])

    def test_no_source_paragraph_lacks_a_target_in_the_builder_path(self):
        """The DOCX builder must be able to render every paragraph."""
        from app.demo.docx_builder import build_demo_docx

        for doc in DEMO_DOCUMENTS:
            data = build_demo_docx(doc)
            assert data[:2] == b"PK", doc.filename
            assert len(data) > 1200, doc.filename
