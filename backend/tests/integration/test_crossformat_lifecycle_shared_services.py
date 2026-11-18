"""Cross-format lifecycle regression suite through the shared CAT services.

The format-ecosystem audit verified the eleven lifecycle steps for every implemented format
family by reading the code and probing the running application. This suite freezes the parts
that are genuinely shared — detection/identity, tier-1 preview honesty, native reconstruction,
determinism, delivery-side artifact verification and typed refusals — so a change in one
specialist filter cannot silently break the common contract.

The families are deliberately *specialist* implementations (each with its own grammar and its
own evidence base); nothing here pushes them toward a universal parser. Each row runs the same
platform path:

1. project → upload (detection by structure, never by extension);
2. stored segments: unique ``natural_key`` identity plus a 101 % ``context_hash``;
3. tier-1 structural preview: ``fidelity_tier == 1``, SHA-256-verified artifact, RTL flags, and
   **no** fabricated page geometry;
4. byte-identical zero-change export (no translation ⇒ the uploaded bytes come back);
5. translated export twice ⇒ same SHA-256, and the deliverable differs from the source;
6. re-import of the deliverable keeps segment identity and the family's own carry-over
   semantics (bilingual families keep their imported targets, resource families become
   target-language source text);
7. a garbage upload for the same extension is refused with a typed 4xx and creates no document.

All fixtures are synthetic (``backend/tests/fixtures``); no live CAT tool and no staging system.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, SourceFileVersion
from app.domain.identifiers import is_rtl_locale
from app.filters.detector import (
    FORMAT_CANONICAL_EXTENSIONS,
    FORMAT_MEDIA_TYPES,
    SUPPORTED_DOCUMENT_FORMATS,
)
from app.main import create_app
from tests.fixtures import apple_localization_factory as apple
from tests.fixtures.android_resources_factory import android_values_full
from tests.fixtures.gettext_factory import po_basic
from tests.fixtures.idml_factory import build_idml_package
from tests.fixtures.mqxliff_factory import basic_mqxliff
from tests.fixtures.mxliff_factory import basic_mxliff
from tests.fixtures.resx_factory import resx_neutral
from tests.fixtures.sdlxliff_factory import basic_sdlxliff
from tests.fixtures.txlf_factory import basic_txlf
from tests.fixtures.xliff2_factory import basic_xliff2
from tests.fixtures.xliff21_factory import basic_xliff21
from tests.fixtures.xliff22_factory import basic_xliff22
from tests.fixtures.xliff_factory import basic_xliff
from tests.fixtures.yaml_factory import vue_i18n_yaml


def _bytes(payload: str | bytes) -> bytes:
    return payload.encode("utf-8") if isinstance(payload, str) else payload


#: ``(format, filename, payload, project_target_locale, bilingual)``.
#: ``bilingual`` marks families whose uploaded skeleton carries *both* languages, so a
#: re-imported deliverable is expected to carry its targets back as imported translations.
FAMILIES: list[tuple[str, str, bytes, str, bool]] = [
    ("apple_strings", "Localizable.strings", apple.strings_basic(), "fa-AF", False),
    ("apple_stringsdict", "L.stringsdict", apple.stringsdict_basic(), "ar", False),
    (
        "xcstrings",
        "L.xcstrings",
        apple.catalog_bytes(apple.catalog_basic()),
        "ar",
        False,
    ),
    ("android_resources", "strings.xml", android_values_full(), "fa-AF", False),
    ("po", "messages.po", po_basic(), "fa", True),
    ("resx", "Strings.resx", resx_neutral(), "fa-AF", False),
    ("yaml", "en.yml", vue_i18n_yaml(), "fa-AF", False),
    ("xliff", "sample.xlf", basic_xliff(), "fa-AF", True),
    ("xliff2", "sample2.xlf", basic_xliff2(), "fa-AF", True),
    ("xliff21", "sample21.xlf", basic_xliff21(), "fa-AF", True),
    ("xliff22", "sample22.xlf", basic_xliff22(), "fa-AF", True),
    ("sdlxliff", "sample.sdlxliff", basic_sdlxliff(), "fa-AF", True),
    ("mqxliff", "sample.mqxliff", _bytes(basic_mqxliff()), "it-IT", True),
    ("mxliff", "sample.mxliff", _bytes(basic_mxliff()), "it-IT", True),
    ("txlf", "sample.txlf", _bytes(basic_txlf(target="fa-AF")), "fa-AF", True),
    ("idml", "sample.idml", build_idml_package(), "fa-AF", False),
]

FAMILY_IDS = [family[0] for family in FAMILIES]


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        allow_dev_actor_header=True,
        require_authenticated_session=False,
        render_worker_enabled=False,
    )


def _project(client: TestClient, target_locale: str, name: str = "Cross-format") -> str:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "source_locale": "en-US",
            "target_locale": target_locale,
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(
    client: TestClient, project_id: str, filename: str, payload: bytes
) -> dict[str, Any]:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (filename, payload, "application/octet-stream")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict[str, Any]]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _export(client: TestClient, document_id: str) -> dict[str, Any]:
    res = client.post(
        f"/api/v1/documents/{document_id}/export",
        json={"require_all_confirmed": False},
    )
    assert res.status_code == 200, res.text
    return res.json()


def _noop_flag(validation: dict[str, Any]) -> bool:
    """Zero-change flag. The key name predates the shared report schema in three families
    (``byte_identical_noop`` for the resource formats, ``byte_identical`` for Wordfast TXLF),
    and the audit deliberately does not rename them: renaming report keys would break the
    delivery/validation consumers that already persist them."""
    return bool(
        validation.get(
            "no_op_byte_identical",
            validation.get("byte_identical_noop", validation.get("byte_identical")),
        )
    )


@pytest.mark.parametrize(
    ("fmt", "filename", "payload", "target_locale", "bilingual"),
    FAMILIES,
    ids=FAMILY_IDS,
)
def test_family_lifecycle_through_the_shared_services(
    tmp_path: Path,
    fmt: str,
    filename: str,
    payload: bytes,
    target_locale: str,
    bilingual: bool,
) -> None:
    settings = _settings(tmp_path, f"cross_{fmt}.db")
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. detection is structural and lands on the specialist format.
        project_id = _project(client, target_locale, f"Cross {fmt}")
        document = _upload(client, project_id, filename, payload)
        assert document["format"] == fmt

        segments = _segments(client, document["id"])
        assert segments, fmt

        # 2. identity: unique natural keys + a context hash on every segment.
        keys = [segment["natural_key"] for segment in segments]
        assert len(set(keys)) == len(keys), f"{fmt}: duplicate natural_key"
        assert all(segment["context_hash"] for segment in segments), fmt

        # 3. tier-1 preview: verified artifact, no fabricated page fidelity.
        preview = client.get(f"/api/v1/documents/{document['id']}/preview")
        assert preview.status_code == 200, preview.text
        body = preview.json()
        assert body["fidelity_tier"] == 1
        assert body["artifact_verification"]["verified"] is True
        assert body["artifact_verification"]["sha256"]
        assert body["blocks"], f"{fmt}: tier-1 preview has no structural blocks"
        assert "page_count" not in body
        # RTL is derived from the locale, per project — never guessed from the format.
        assert body["target_rtl"] is is_rtl_locale(target_locale)

        # 4. zero-change export returns the uploaded bytes byte-for-byte.
        noop = _export(client, document["id"])
        assert _noop_flag(noop["validation"]) is True, fmt
        assert (
            client.get(
                f"/api/v1/artifacts/{noop['export_artifact_id']}/download"
            ).content
            == payload
        ), fmt

        # 5. translated export is deterministic and actually rewrites the deliverable.
        for segment in segments:
            res = client.put(
                f"/api/v1/segments/{segment['id']}/target",
                json={
                    "target_text": f"← {segment['source_text']}",
                    "status": "translated",
                    "based_on_revision_no": segment["current_revision_no"],
                    "idempotency_key": f"cross-{segment['id']}",
                },
            )
            assert res.status_code == 200, res.text

        first = _export(client, document["id"])
        second = _export(client, document["id"])
        assert first["export_sha256"] == second["export_sha256"], fmt
        translated = client.get(
            f"/api/v1/artifacts/{first['export_artifact_id']}/download"
        ).content
        assert translated != payload, fmt

        # 6. re-import keeps identity and the family's own carry-over semantics.
        second_project = _project(client, target_locale, f"Cross {fmt} reimport")
        reimported_doc = _upload(
            client, second_project, first["export_filename"], translated
        )
        assert reimported_doc["format"] == first["export_format"] or fmt == "xliff"
        reimported = _segments(client, reimported_doc["id"])
        assert len(reimported) == len(segments), fmt
        assert len({segment["natural_key"] for segment in reimported}) == len(segments)
        if bilingual:
            # The deliverable's own targets are proven to be the project's target language, so
            # they are imported back as translations (state preserved, never "confirmed").
            # Families may legitimately keep some segments untranslated (gettext never imports
            # a `fuzzy` msgstr, for example), so the property is "no invented target text and at
            # least one real round-trip", not "every segment is translated".
            imported = [s for s in reimported if (s["target_text"] or "").strip()]
            assert imported, fmt
            assert all(
                segment["target_text"].startswith("←") for segment in imported
            ), fmt
            assert {segment["status"] for segment in imported} == {"translated"}, fmt
            assert all(
                (segment["target_text"] or "") == ""
                for segment in reimported
                if segment not in imported
            ), fmt
        else:
            # Resource families are single-language files: the deliverable *is* the target
            # language, so its text re-enters as source text and the CAT model starts clean.
            assert all(
                (segment["target_text"] or "") == "" for segment in reimported
            ), fmt

        # 7. a garbage upload for the same extension is refused and creates no document.
        def _document_count(session: Session) -> int:
            """Documents whose source file version belongs to this project."""
            return int(
                session.scalar(
                    select(func.count(DocumentModel.id))
                    .join(
                        SourceFileVersion,
                        SourceFileVersion.id == DocumentModel.source_file_version_id,
                    )
                    .where(SourceFileVersion.project_id == project_id)
                )
                or 0
            )

        with Session(app.state.db_manager.engine) as db:
            before = _document_count(db)
        refused = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    f"junk{FORMAT_CANONICAL_EXTENSIONS[fmt]}",
                    b"\x00\x01 not a document \xff\xfe",
                    "application/octet-stream",
                )
            },
        )
        assert 400 <= refused.status_code < 500, refused.text
        assert refused.json()["error_code"]
        assert refused.json()["stage"]
        with Session(app.state.db_manager.engine) as db:
            after = _document_count(db)
        assert after == before


def test_every_supported_format_is_fully_described_by_the_platform_contract(
    tmp_path: Path,
) -> None:
    """The audit matrix is generated from these registries, so they must stay complete.

    Verified for all 25 supported formats: a media type, a canonical extension, an extension
    route into the format, its own health entry and a delivery-format constraint value. Asserted
    from the registries *and* the live payloads, so a format added to one place and forgotten in
    another cannot reach a delivery manifest.
    """
    from sqlalchemy import String, cast
    from sqlalchemy.sql.schema import CheckConstraint

    from app.db.models import ExportDelivery
    from app.filters.detector import EXTENSION_TO_FORMAT

    delivered_formats = {
        str(constraint.sqltext)
        for constraint in ExportDelivery.__table__.constraints
        if isinstance(constraint, CheckConstraint)
        and "ck_deliveries_format" == getattr(constraint, "name", "")
    }
    assert delivered_formats, "delivery format constraint is missing"
    # The constraint's allowed values are the delivery format ids (a few are historical aliases).
    allowed_text = " ".join(delivered_formats)

    settings = _settings(tmp_path, "contract.db")
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        contract = health["supported_formats_v1"]
        # `pdf` is advertised under `pdf_extraction` because its deliverable is a reflowed
        # translated DOCX, never a PDF — every other supported format must be listed as a
        # document format. (Before the audit `txlf` was missing from this payload entirely:
        # Wordfast TXLF was importable, exportable and delivery-constrained but invisible to
        # every API client reading the health contract.)
        assert set(contract["documents"]) | {"pdf"} == set(SUPPORTED_DOCUMENT_FORMATS)
        assert "txlf" in contract["documents"]
        assert any(entry.startswith("pdf") for entry in contract["pdf_extraction"])
        assert "txlf" not in " ".join(contract["interchange"])

    for fmt in SUPPORTED_DOCUMENT_FORMATS:
        assert fmt in FORMAT_MEDIA_TYPES, fmt
        extension = FORMAT_CANONICAL_EXTENSIONS[fmt]
        assert extension in EXTENSION_TO_FORMAT, fmt
        delivery_format = {
            "pdf": "pdf_translated_docx",
            "xliff": "xliff12",
        }.get(fmt, fmt)
        assert delivery_format in allowed_text, (fmt, delivery_format)
    _ = cast, String  # keep the constraint-introspection imports honest
