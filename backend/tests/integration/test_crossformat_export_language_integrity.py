"""Cross-format export language integrity through the shared CAT services.

The format-ecosystem audit found that only the Phrase/Memsource MXLIFF and Wordfast TXLF
filters refused to write translations into a bilingual file that declares a different target
language. Every other bilingual family (XLIFF 1.2, XLIFF 2.0/2.1/2.2, SDLXLIFF, memoQ MQXLIFF,
gettext PO/POT) happily produced ``<name>_<project-locale>.<ext>`` deliverables whose own
in-language declaration said something else: the receiving tool (Trados Studio, memoQ,
Phrase, gettext/msgfmt) trusts that declaration, so the translations would be filed under the
wrong language.

This suite exercises the complete FastAPI lifecycle (project → upload → translate → export →
artifact download) for every affected family and pins the platform-wide contract:

* a declaration that *contradicts* the project target locale is a typed 422 refusal raised
  before the skeleton is modified (no ``ExportDelivery`` row, no export artifact);
* a declaration that *agrees* (canonically) with the project target locale keeps the existing
  byte-identical zero-change export, and the validation report records the gate;
* a document that declares no target language at all is not contradicted — it exports as before
  (inventing a declaration would be a false claim).

All fixtures are synthetic (``backend/tests/fixtures``). No live CAT tool, no staging system.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Artifact, ExportDelivery
from app.main import create_app
from tests.fixtures.gettext_factory import (
    po_basic,
    po_language_mismatch,
    po_without_header,
)
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.sdlxliff_factory import (
    basic_sdlxliff,
    target_language_mismatch_sdlxliff,
)
from tests.fixtures.xliff2_factory import basic_xliff2, target_language_mismatch_xliff2
from tests.fixtures.xliff21_factory import basic_xliff21
from tests.fixtures.xliff22_factory import basic_xliff22
from tests.fixtures.xliff_factory import basic_xliff, mismatched_target_lang_xliff


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        allow_dev_actor_header=True,
        require_authenticated_session=False,
        render_worker_enabled=False,
    )


def _as_bytes(payload: str | bytes) -> bytes:
    return payload.encode("utf-8") if isinstance(payload, str) else payload


def _project(client: TestClient, target_locale: str) -> str:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": f"Lang gate {target_locale}",
            "source_locale": "en-US",
            "target_locale": target_locale,
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, filename: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (filename, payload, "application/octet-stream")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _translate_all(client: TestClient, document_id: str) -> int:
    written = 0
    for segment in _segments(client, document_id):
        res = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            json={
                "target_text": f"→ {segment['source_text']}",
                "status": "translated",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"lang-gate-{segment['id']}",
            },
        )
        assert res.status_code == 200, res.text
        written += 1
    return written


def _noop_flag(validation: dict) -> bool:
    """The zero-change flag, whose key name predates the shared report schema in two families."""
    return bool(
        validation.get("no_op_byte_identical", validation.get("byte_identical_noop"))
    )


def _export(client: TestClient, document_id: str):
    return client.post(
        f"/api/v1/documents/{document_id}/export",
        json={"require_all_confirmed": False},
    )


#: ``(case_id, payload, filename, declared_locale, project_locale, error_code)`` — one
#: contradiction case per affected bilingual family.
CONTRADICTIONS = [
    (
        "xliff12",
        mismatched_target_lang_xliff(),
        "fr.xlf",
        "fr-FR",
        "fa-AF",
        "XLIFF_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "xliff2",
        target_language_mismatch_xliff2(),
        "de.xlf",
        "de-DE",
        "fa-AF",
        "XLIFF2_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "xliff21",
        basic_xliff21().replace(b'trgLang="fa-AF"', b'trgLang="ps-AF"'),
        "ps.xlf",
        "ps-AF",
        "fa-AF",
        "XLIFF21_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "xliff22",
        basic_xliff22().replace(b'trgLang="fa-AF"', b'trgLang="ps-AF"'),
        "ps22.xlf",
        "ps-AF",
        "fa-AF",
        "XLIFF22_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "sdlxliff",
        target_language_mismatch_sdlxliff(),
        "ps.sdlxliff",
        "ps-AF",
        "fa-AF",
        "SDLXLIFF_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "mqxliff",
        _as_bytes(basic_mqxliff()),
        "it.mqxliff",
        "it-it",
        "fa-AF",
        "MQXLIFF_TARGET_LANGUAGE_MISMATCH",
    ),
    (
        "po",
        po_language_mismatch(),
        "de.po",
        "de",
        "fa-AF",
        "PO_TARGET_LANGUAGE_MISMATCH",
    ),
]


@pytest.mark.parametrize(
    ("_case", "payload", "filename", "declared", "project_locale", "error_code"),
    CONTRADICTIONS,
    ids=[case[0] for case in CONTRADICTIONS],
)
def test_translated_export_is_refused_when_the_skeleton_declares_another_language(
    tmp_path: Path,
    _case: str,
    payload: bytes,
    filename: str,
    declared: str,
    project_locale: str,
    error_code: str,
) -> None:
    """Upload → translate → export: the write is refused, nothing is delivered, source intact."""
    settings = _settings(tmp_path, f"gate_{_case}.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _project(client, project_locale)
        document = _upload(client, project_id, payload, filename)
        assert _translate_all(client, document["id"]) >= 1

        refused = _export(client, document["id"])
        assert refused.status_code == 422, refused.text
        body = refused.json()
        assert body["error_code"] == error_code
        assert body["stage"] == "reconstruct_document"
        assert body["retryable"] is False
        diagnostics = body["diagnostics"]
        assert diagnostics["reason"] == "declared_target_language_mismatch"
        assert diagnostics["export_target_locale"] == project_locale
        assert diagnostics["declared_target_languages"][0]["declared"] == declared

    with Session(app.state.db_manager.engine) as db:
        assert (
            db.scalars(
                select(ExportDelivery).where(
                    ExportDelivery.document_id == document["id"]
                )
            ).all()
            == []
        )
        export_artifacts = db.scalars(
            select(Artifact).where(
                Artifact.project_id == project_id, Artifact.kind == "export"
            )
        ).all()
        assert export_artifacts == []


@pytest.mark.parametrize(
    ("_case", "payload", "filename", "project_locale"),
    [
        ("xliff12", basic_xliff(), "ok.xlf", "fa-AF"),
        ("xliff2", basic_xliff2(), "ok2.xlf", "fa-AF"),
        ("xliff21", basic_xliff21(), "ok21.xlf", "fa-AF"),
        ("xliff22", basic_xliff22(), "ok22.xlf", "fa-AF"),
        ("sdlxliff", basic_sdlxliff(), "ok.sdlxliff", "fa-AF"),
        ("po", po_basic(), "ok.po", "fa"),
    ],
    ids=["xliff12", "xliff2", "xliff21", "xliff22", "sdlxliff", "po"],
)
def test_agreeing_declaration_keeps_the_byte_identical_zero_change_export(
    tmp_path: Path,
    _case: str,
    payload: bytes,
    filename: str,
    project_locale: str,
) -> None:
    """Positive control: the gate never blocks a document whose declaration matches."""
    settings = _settings(tmp_path, f"ok_{_case}.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _project(client, project_locale)
        document = _upload(client, project_id, payload, filename)
        accepted = _export(client, document["id"])
        assert accepted.status_code == 200, accepted.text
        report = accepted.json()
        assert _noop_flag(report["validation"]) is True
        gate = report["validation"]["target_language_gate"]
        assert gate["result"] == "match"
        assert gate["declared_target_languages"][0]["declared"].lower() == (
            project_locale.lower()
        )
        delivered = client.get(
            f"/api/v1/artifacts/{report['export_artifact_id']}/download"
        ).content
        assert delivered == payload


def test_po_without_a_language_header_is_not_contradicted(tmp_path: Path) -> None:
    """An absent declaration is not a false claim: the catalog still exports normally.

    XLIFF 1.2, SDLXLIFF and gettext all permit an absent target-language declaration, so the
    gate must not invent one (which would be exactly the kind of unverifiable claim the audit
    forbids). The stricter MXLIFF/TXLF mandatory-declaration gates are unchanged.
    """
    settings = _settings(tmp_path, "no_header.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _project(client, "fa-AF")
        document = _upload(client, project_id, po_without_header(), "noheader.po")
        accepted = _export(client, document["id"])
        assert accepted.status_code == 200, accepted.text
        report = accepted.json()
        assert _noop_flag(report["validation"]) is True
        assert "target_language_gate" not in report["validation"]


def test_the_refusal_is_reported_per_family_and_never_as_a_generic_failure(
    tmp_path: Path,
) -> None:
    """Every family keeps its own diagnostic taxonomy (no shared `EXPORT_FAILED` bucket)."""
    settings = _settings(tmp_path, "codes.db")
    app = create_app(settings)

    seen: dict[str, str] = {}
    with TestClient(app) as client:
        for (
            _case,
            payload,
            filename,
            _declared,
            project_locale,
            expected,
        ) in CONTRADICTIONS:
            project_id = _project(client, project_locale)
            document = _upload(client, project_id, payload, filename)
            refused = _export(client, document["id"])
            assert refused.status_code == 422, refused.text
            seen[_case] = refused.json()["error_code"]
            assert seen[_case] == expected
    # Six distinct families → six distinct codes (XLIFF 2.0/2.1/2.2 never collapse into one).
    assert len(set(seen.values())) == len(CONTRADICTIONS)
