"""Regression tests: typed `System.String` RESX values and XML-comment-safe scanning.

Two invariants are covered.

1. **Typed-but-still-text resources** (`app.filters.resx.document`): a `type=` attribute
   does not by itself make a resource non-translatable. `type="System.String"` — bare or
   assembly-qualified — is a plain string and must produce a segment, while `Int32`,
   `Point`, `ResXFileRef`, `byte[]`, serialized graphs and string *arrays* stay preserved
   opaque resources. Export keeps every `type=`/`mimetype=` declaration byte-identical.

2. **Comment-safe scanning** (`app.filters.resx.splice`): comments, CDATA, processing
   instructions and DOCTYPE declarations can never contribute a `<data>`/`<value>` match.
   Comments before/between/after real resources and comments containing fake elements or
   closing-tag-like text do not shift spans; only real `<value>` text is ever rewritten,
   every comment stays byte-identical, and an unterminated comment fails closed.

All fixtures are synthetic (`tests/fixtures/resx_factory.py`).
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.resx.document import load_resx_document
from app.filters.resx.exporter import locate_resource_spans
from app.filters.resx.splice import SpliceScanError, scan_value_spans
from app.main import create_app
from tests.fixtures.resx_factory import (
    resx_comment_decoy,
    resx_neutral,
    resx_typed_string,
)

RESX_MEDIA_TYPE = "application/xml"

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
    )


def _create_project(client: TestClient, name: str, target_locale: str = "fa-AF") -> str:
    res = client.post(
        "/api/v1/projects",
        json={"name": name, "source_locale": "en-US", "target_locale": target_locale},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, project_id: str, payload: bytes, name: str) -> dict:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={"file": (name, payload, RESX_MEDIA_TYPE)},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _segments(client: TestClient, document_id: str) -> list[dict]:
    res = client.get(f"/api/v1/documents/{document_id}/segments")
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _save(client: TestClient, segment: dict, target: str, key: str) -> dict:
    res = client.put(
        f"/api/v1/segments/{segment['id']}/target",
        json={
            "target_text": target,
            "status": "translated",
            "based_on_revision_no": segment["current_revision_no"],
            "idempotency_key": key,
            "origin": "human",
        },
    )
    assert res.status_code == 200, res.text
    return res.json()


def _export(client: TestClient, document_id: str) -> tuple[dict, bytes]:
    res = client.post(
        f"/api/v1/documents/{document_id}/export", json={"require_all_confirmed": False}
    )
    assert res.status_code == 200, res.text
    report = res.json()
    out = client.get(
        f"/api/v1/artifacts/{report['export_artifact_id']}/download"
    ).content
    return report, out


def _doc(payload: bytes):
    return load_resx_document(
        payload, "Strings.resx", max_bytes=10**7, max_depth=256, max_resources=1000
    )


# ---------------------------------------------------------------------------
# 1. Typed `System.String` values are translatable; other types are not
# ---------------------------------------------------------------------------


def test_typed_string_resources_are_translatable_others_are_not() -> None:
    doc = _doc(resx_typed_string())
    by_name = {r.name: r for r in doc.resources}

    # Plain text, regardless of an explicit `System.String` declaration.
    for name in ("Untyped", "TypedString", "QualifiedTypedString"):
        assert by_name[name].typed is False, name
    assert by_name["TypedString"].typed_reason == "String"
    assert by_name["QualifiedTypedString"].typed_reason == "String"

    # Genuinely non-textual payloads remain opaque.
    for name in (
        "TypedInt",
        "TypedPoint",
        "TypedFileRef",
        "TypedBinary",
        "SerializedGraph",
        "StringArray",
    ):
        assert by_name[name].typed is True, name

    assert doc.counts["string_resources"] == 3
    assert doc.counts["typed_resources"] == 6
    assert doc.counts["explicit_string_typed_resources"] == 2


def test_typed_string_ingest_creates_segments_and_reports_declarations(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "typed.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Typed Strings")
        doc = _upload(client, project_id, resx_typed_string(), "Strings.resx")
        segments = _segments(client, doc["id"])

        assert {s["source_plain"] for s in segments} == {
            "Plain untyped string.",
            "Declared as System.String.",
            "Assembly-qualified System.String.",
        }
        joined = " ".join(s["source_text"] for s in segments)
        for forbidden in (
            "42",
            "10, 20",
            "icon.png",
            "iVBORw0KGgo",
            "AAEAAAD",
            "alpha",
        ):
            assert forbidden not in joined

        stats = client.get(f"/api/v1/documents/{doc['id']}").json()["stats"]["resx"]
        assert stats["string_typed_resources"] == 2
        assert stats["typed_resources"] == 6


def test_typed_string_export_preserves_declarations_and_other_bytes(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "typed_export.db")
    app = create_app(settings)
    payload = resx_typed_string()
    source_text = payload.decode("utf-8")

    with TestClient(app) as client:
        project_id = _create_project(client, "Typed Export")
        doc = _upload(client, project_id, payload, "Strings.resx")
        segments = {s["source_plain"]: s for s in _segments(client, doc["id"])}

        _save(
            client,
            segments["Declared as System.String."],
            "به‌صورت System.String اعلام شده.",
            "typed-1",
        )
        _save(
            client,
            segments["Assembly-qualified System.String."],
            "رشتهٔ System.String با نام کامل اسمبلی.",
            "typed-2",
        )

        report, out = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["splice_only_modified_values"] is True
        assert validation["typed_resources_preserved"] is True
        assert validation["comments_and_metadata_preserved"] is True

    out_text = out.decode("utf-8")
    # Only the two intended values changed...
    assert "<value>به‌صورت System.String اعلام شده.</value>" in out_text
    assert "<value>رشتهٔ System.String با نام کامل اسمبلی.</value>" in out_text
    # ...the `System.String` declarations survive verbatim (bare and assembly-qualified)...
    assert '<data name="TypedString" type="System.String">' in out_text
    assert (
        '<data name="QualifiedTypedString" type="System.String, mscorlib, '
        'Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089">'
        in out_text
    )
    # ...and every other byte is byte-for-byte the uploaded content.
    expected = source_text.replace(
        "<value>Declared as System.String.</value>",
        "<value>به‌صورت System.String اعلام شده.</value>",
    ).replace(
        "<value>Assembly-qualified System.String.</value>",
        "<value>رشتهٔ System.String با نام کامل اسمبلی.</value>",
    )
    assert out_text == expected
    assert 'type="System.Int32, mscorlib"' in out_text
    assert 'mimetype="application/x-microsoft.net.object.binary.base64"' in out_text
    assert "iVBORw0KGgoAAAANSUhEUg==" in out_text

    # The exported document is still well-formed XML with all nine resources.
    root = ElementTree.fromstring(out)
    assert len(root.findall("data")) == 9


# ---------------------------------------------------------------------------
# 2. XML-comment-safe scanning
# ---------------------------------------------------------------------------


def test_comments_are_never_located_as_resources() -> None:
    text = resx_comment_decoy().decode("utf-8")
    spans = scan_value_spans(text)

    assert [s.name for s in spans] == ["Greeting", "Reminder", "Farewell"]
    for span in spans:
        # Offsets index the original text, so the value slice is the real value.
        value = text[span.value_text_start : span.value_text_end]
        assert "decoy" not in value
        assert text[span.data_start :].startswith("<data ")
    # The parser agrees: decoy `<data>` elements inside comments are not resources.
    assert [r.name for r in _doc(resx_comment_decoy()).resources] == [
        "Greeting",
        "Reminder",
        "Farewell",
    ]


def test_comment_scan_survives_closing_tag_like_text_and_quoted_angles() -> None:
    text = (
        "<root>\n"
        "  <!-- </data> </value> </root> -->\n"
        '  <data name="A" note="a &gt; b">\n'
        "    <value>one</value>\n"
        "  </data>\n"
        "  <!-- <value>fake</value> -->\n"
        '  <data name="B">\n'
        "    <value>two</value>\n"
        "  </data>\n"
        "</root>\n"
    )
    spans = scan_value_spans(text)
    assert [s.name for s in spans] == ["A", "B"]
    assert [text[s.value_text_start : s.value_text_end] for s in spans] == [
        "one",
        "two",
    ]


def test_unterminated_comment_fails_closed() -> None:
    with pytest.raises(SpliceScanError):
        scan_value_spans('<root><!-- <data name="A"><value>x</value></data></root>')

    # The exporter surfaces it as a domain failure instead of splicing blindly.
    with pytest.raises(CatDomainError) as excinfo:
        locate_resource_spans(
            '<root><!-- <data name="A"><value>x</value></data></root>',
            filename="Broken.resx",
        )
    assert excinfo.value.code == DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED
    assert (excinfo.value.diagnostics or {}).get("reason") == "unsafe_xml_boundaries"


def test_comment_inside_value_is_not_spliced() -> None:
    """A comment inside `<value>` is reported as child content, so export fails closed."""
    text = '<root><data name="A"><value>a<!--keep-->b</value></data></root>'
    spans = scan_value_spans(text)
    assert len(spans) == 1
    assert spans[0].has_child_elements is True


def test_comment_decoy_export_changes_only_real_values(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "comment_export.db")
    app = create_app(settings)
    payload = resx_comment_decoy()
    source_text = payload.decode("utf-8")
    source_comments = _COMMENT_RE.findall(source_text)
    assert len(source_comments) >= 4

    replacements = {
        "Hello, {0}!": "سلام، <ph0/>!",
        "Reminder for {0:yyyy-MM-dd}": "یادآوری برای <ph0/>",
        "Goodbye": "خداحافظ",
    }

    with TestClient(app) as client:
        project_id = _create_project(client, "Comment Decoy")
        doc = _upload(client, project_id, payload, "Strings.resx")
        segments = _segments(client, doc["id"])
        assert len(segments) == 3
        for ordinal, segment in enumerate(segments):
            _save(
                client,
                segment,
                replacements[segment["source_plain"]],
                f"comment-save-{ordinal}",
            )

        report, out = _export(client, doc["id"])
        validation = report["validation"]
        assert validation["valid"] is True
        assert validation["splice_only_modified_values"] is True
        assert validation["comments_and_metadata_preserved"] is True

    out_text = out.decode("utf-8")

    # Every comment is byte-identical to the source, decoys included.
    assert _COMMENT_RE.findall(out_text) == source_comments
    assert "<!-- <value>decoy three</value> -->" in out_text
    assert (
        "<!-- closing-tag-like text: </data> and </value> and </root> -->" in out_text
    )

    # Only the three real `<value>` texts changed.
    expected = (
        source_text.replace("<value>Hello, {0}!</value>", "<value>سلام، {0}!</value>")
        .replace(
            "<value>Reminder for {0:yyyy-MM-dd}</value>",
            "<value>یادآوری برای {0:yyyy-MM-dd}</value>",
        )
        .replace("<value>Goodbye</value>", "<value>خداحافظ</value>")
    )
    assert out_text == expected
    assert "<comment>Greeting comment.</comment>" in out_text

    # The decoy resources never became segments, so their text is unchanged.
    assert "<value>decoy one</value>" not in out_text.replace(
        source_comments[0], ""
    )  # only inside the comment

    # Output is still valid XML with exactly the three real resources.
    root = ElementTree.fromstring(out)
    assert [el.get("name") for el in root.findall("data")] == [
        "Greeting",
        "Reminder",
        "Farewell",
    ]

    # Re-importing the export yields the same resource keys (comments still ignored).
    reparsed = _doc(out)
    assert [r.name for r in reparsed.resources] == ["Greeting", "Reminder", "Farewell"]
    assert {r.name: r.value_text for r in reparsed.resources}["Farewell"] == "خداحافظ"


def test_comment_safety_does_not_change_plain_documents() -> None:
    """The comment-aware scanner is offset-compatible with the previous behaviour."""
    text = resx_neutral().decode("utf-8")
    spans = scan_value_spans(text)
    doc = _doc(resx_neutral())
    assert [s.name for s in spans] == [r.name for r in doc.resources]
    for span in spans:
        if span.has_child_elements:
            continue  # serialized payloads are never spliced
        assert text[span.value_text_start : span.value_text_end] == next(
            r.value_text for r in doc.resources if r.name == span.name
        )
