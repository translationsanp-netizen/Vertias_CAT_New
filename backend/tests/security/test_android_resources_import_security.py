"""Adversarial / fail-closed coverage for the Android ``res/values`` resource filter.

Every case must fail closed with a specific, actionable diagnostic: no partial import, no
silent demotion of a broken Android file into the generic XML workflow, no translation ever
written into a protected (``translatable="false"``) resource, and no reinterpretation of a
plain XML document as Android.

Fixtures are synthetic (``tests/fixtures/android_resources_factory.py``); no production data
or credentials are involved.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, DocumentNode, ProcessingJob, Segment
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.filters.android_resources.parser import parse_android_resources_document
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.main import create_app
from tests.fixtures.android_resources_factory import (
    android_like_xml_without_evidence,
    android_values_billion_laughs,
    android_values_doctype_xxe,
    android_values_duplicate_name,
    android_values_duplicate_plural_quantity,
    android_values_duplicate_product_variant,
    android_values_full,
    android_values_invalid_quantity,
    android_values_malformed_placeholder,
    android_values_malformed_xml,
    android_values_many,
    android_values_minimal,
    android_values_missing_name,
    android_values_missing_quantity,
    android_values_non_utf8_declared,
    android_values_unknown_types,
    android_values_utf16,
    generic_xml_resources_child,
    generic_xml_resources_root_items,
    its_localization_xml_resources_root,
    rdf_resources_document,
)

ANDROID_MEDIA_TYPE = "application/xml"
_PH_TOKEN_RE = re.compile(r"<ph\d+/>")


def _settings(
    tmp_path: Path, name: str = "android_security.db", **overrides
) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_root=tmp_path / f"store_{name}",
        environment="test",
        render_worker_enabled=False,
        **overrides,
    )


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(
    tmp_path: Path,
    name: str,
    payload: bytes,
    settings: Settings,
    *,
    source="en-US",
    target="fa-AF",
):
    path = _write(tmp_path, name, payload)
    return parse_document_package(
        path, name, source_locale=source, target_locale=target, settings=settings
    )


def _expect_error(callable_, code: DiagnosticErrorCode) -> CatDomainError:
    with pytest.raises(CatDomainError) as excinfo:
        callable_()
    assert excinfo.value.code == code, f"expected {code}, got {excinfo.value.code}"
    return excinfo.value


# ───────────────────────────── XML parser hardening ─────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [android_values_doctype_xxe(), android_values_billion_laughs()],
    ids=["external_entity", "entity_expansion"],
)
def test_android_entity_payloads_are_refused(tmp_path: Path, payload: bytes) -> None:
    """DTDs, external entities and expansion bombs never reach the Android inventory."""
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(tmp_path, "strings.xml", payload, settings),
        DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
    )
    assert "ENTITY" in exc.message or "DOCTYPE" in exc.message


def test_android_malformed_xml_is_a_typed_android_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(
            tmp_path, "strings.xml", android_values_malformed_xml(), settings
        ),
        DiagnosticErrorCode.ANDROID_MALFORMED,
    )
    assert exc.diagnostics["reason"] == "malformed_xml"
    assert exc.diagnostics["filename"] == "strings.xml"
    assert exc.recovery_hint


def test_android_deep_nesting_is_refused(tmp_path: Path) -> None:
    """The hardened parser refuses excessive nesting before any Android inventory exists."""
    from tests.fixtures.android_resources_factory import android_values_deep_nesting

    settings = _settings(tmp_path)
    path = _write(tmp_path, "deep.xml", android_values_deep_nesting(400))
    with pytest.raises(CatDomainError) as excinfo:
        parse_document_package(
            path,
            "deep.xml",
            source_locale="en-US",
            target_locale="fa-AF",
            settings=settings,
        )
    # The depth guard is enforced by the hardened shared parser; the detector re-types the
    # failure through the Android loader so the caller still gets a typed diagnostic.
    assert excinfo.value.code == DiagnosticErrorCode.XML_DEPTH_EXCEEDED
    assert excinfo.value.diagnostics["reason"] == "xml_depth_exceeded"


def test_android_missing_resource_name_is_typed_not_silently_generic(
    tmp_path: Path,
) -> None:
    """A ``tools:locale`` values file with unusable names is broken Android, not plain XML."""
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(
            tmp_path, "strings.xml", android_values_missing_name(), settings
        ),
        DiagnosticErrorCode.ANDROID_MALFORMED,
    )
    assert exc.diagnostics["reason"] == "tools_locale_without_valid_resource_names"
    assert exc.recovery_hint
    assert exc.http_status == 400


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (android_values_utf16(), DiagnosticErrorCode.TEXT_ENCODING_INVALID),
        (
            android_values_non_utf8_declared(),
            DiagnosticErrorCode.ANDROID_UNSUPPORTED_ENCODING,
        ),
    ],
    ids=["utf16_bom", "declared_cp1252"],
)
def test_android_non_utf8_encodings_fail_closed(
    tmp_path: Path, payload: bytes, code: DiagnosticErrorCode
) -> None:
    settings = _settings(tmp_path)
    _expect_error(lambda: _parse(tmp_path, "strings.xml", payload, settings), code)


# ───────────────────────────── identity / structure ─────────────────────────────


def test_android_duplicate_resource_identity_is_refused(tmp_path: Path) -> None:
    """Identical (type, name, product) keys are ambiguous — never silently merged."""
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(tmp_path, "dup.xml", android_values_duplicate_name(), settings),
        DiagnosticErrorCode.ANDROID_DUPLICATE_RESOURCE,
    )
    assert exc.diagnostics["resource_name"] == "duplicate"
    assert exc.diagnostics["resource_type"] == "string"
    assert exc.diagnostics["reason"] == "duplicate_resource"

    exc_product = _expect_error(
        lambda: _parse(
            tmp_path,
            "dup_product.xml",
            android_values_duplicate_product_variant(),
            settings,
        ),
        DiagnosticErrorCode.ANDROID_DUPLICATE_RESOURCE,
    )
    assert exc_product.diagnostics["product"] == "tablet"
    assert exc_product.diagnostics["resource_name"] == "brand"


def test_android_duplicate_plural_quantity_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(
            tmp_path,
            "dup_plural.xml",
            android_values_duplicate_plural_quantity(),
            settings,
        ),
        DiagnosticErrorCode.ANDROID_DUPLICATE_PLURAL_QUANTITY,
    )
    assert exc.diagnostics["resource_name"] == "songs"
    assert exc.diagnostics["quantity"] == "one"


@pytest.mark.parametrize(
    "payload",
    [android_values_invalid_quantity(), android_values_missing_quantity()],
    ids=["invalid_quantity", "missing_quantity"],
)
def test_android_plural_quantity_must_be_a_known_category(
    tmp_path: Path, payload: bytes
) -> None:
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(tmp_path, "plurals.xml", payload, settings),
        DiagnosticErrorCode.ANDROID_INVALID_PLURAL_QUANTITY,
    )
    assert exc.recovery_hint


@pytest.mark.parametrize(
    "kind",
    [
        "dangling",
        "invalid_conversion",
        "malformed_precision",
        "zero_index",
        "invalid_date_time",
    ],
)
def test_android_malformed_placeholders_are_refused(tmp_path: Path, kind: str) -> None:
    """Structurally broken ``String.format`` payloads never become translatable prose."""
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(
            tmp_path,
            "placeholders.xml",
            android_values_malformed_placeholder(kind),
            settings,
        ),
        DiagnosticErrorCode.ANDROID_MALFORMED_PLACEHOLDER,
    )
    assert (
        exc.diagnostics["reason"]
        == {
            "dangling": "dangling_percent",
            "invalid_conversion": "invalid_conversion",
            "malformed_precision": "malformed_precision",
            "zero_index": "malformed_argument_index",
            "invalid_date_time": "invalid_date_time_conversion",
        }[kind]
    )
    assert exc.diagnostics["resource_name"] == "android:string#broken_placeholder"
    assert exc.diagnostics["offset"] >= 0


def test_android_resource_count_limit_fails_closed(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_android_resources=10)
    exc = _expect_error(
        lambda: _parse(tmp_path, "many.xml", android_values_many(40), settings),
        DiagnosticErrorCode.ANDROID_LIMIT_EXCEEDED,
    )
    assert exc.diagnostics["max_android_resources"] == 10
    assert exc.diagnostics["resource_count"] > 10


def test_android_file_without_translatable_content_is_refused(tmp_path: Path) -> None:
    """Unknown/protected-only files are reported, not flattened into a blank import."""
    settings = _settings(tmp_path)
    exc = _expect_error(
        lambda: _parse(
            tmp_path, "unknown.xml", android_values_unknown_types(), settings
        ),
        DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT,
    )
    assert "no translatable string resources" in exc.message


# ───────────────────────── detection must never widen ─────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        generic_xml_resources_child(),
        generic_xml_resources_root_items(),
        rdf_resources_document(),
        android_like_xml_without_evidence(),
        its_localization_xml_resources_root(),
    ],
    ids=[
        "resources_child",
        "root_items",
        "rdf_vocabulary",
        "android_ns_without_evidence",
        "its_localization_markup",
    ],
)
def test_plain_xml_is_never_classified_as_android(
    tmp_path: Path, payload: bytes
) -> None:
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "plain.xml", payload, settings)
    assert parsed.detected.detected_format == "xml"
    assert parsed.detected.filter_id == "xml-lxml-v1"


def test_android_resources_are_never_parsed_by_the_generic_xml_filter(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    parsed = _parse(tmp_path, "strings.xml", android_values_minimal(), settings)
    assert parsed.detected.detected_format == "android_resources"
    assert parsed.detected.filter_id == "android-resources-v1"


# ───────────────────────────── no partial import ─────────────────────────────


def test_rejected_android_import_leaves_no_partial_records(tmp_path: Path) -> None:
    """A refused upload must not persist a document, its nodes/segments, or a queued job."""
    settings = _settings(tmp_path, "atomic.db")
    app = create_app(settings)
    payloads = {
        "xxe.xml": android_values_doctype_xxe(),
        "dup.xml": android_values_duplicate_name(),
        "dup_plural.xml": android_values_duplicate_plural_quantity(),
        "bad_placeholder.xml": android_values_malformed_placeholder(
            "invalid_conversion"
        ),
        "bad_encoding.xml": android_values_non_utf8_declared(),
        "no_name.xml": android_values_missing_name(),
    }
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/projects",
            json={
                "name": "Android Security",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert created.status_code in (200, 201), created.text
        project_id = created.json()["id"]

        for filename, payload in payloads.items():
            res = client.post(
                f"/api/v1/projects/{project_id}/documents",
                files={"file": (filename, payload, ANDROID_MEDIA_TYPE)},
            )
            assert res.status_code == 400, f"{filename}: {res.status_code} {res.text}"
            body = res.json()
            assert body["error_code"].startswith(
                ("XML_", "ANDROID_", "DOCUMENT_", "UPLOAD_")
            ), f"{filename}: {body}"
            assert body["message"]
            assert body["diagnostics"]

        with Session(app.state.db_manager.engine) as db:
            assert db.scalar(select(func.count()).select_from(DocumentModel)) == 0
            assert db.scalar(select(func.count()).select_from(DocumentNode)) == 0
            assert db.scalar(select(func.count()).select_from(Segment)) == 0
            jobs = list(db.scalars(select(ProcessingJob)).all())
            assert len(jobs) == len(payloads)  # audit trail of the refusals only
            assert all(job.state == "failed_final" for job in jobs)
            assert {job.error_code for job in jobs} == {
                "XML_ENTITY_OR_DTD_DISALLOWED",
                "ANDROID_DUPLICATE_RESOURCE",
                "ANDROID_DUPLICATE_PLURAL_QUANTITY",
                "ANDROID_MALFORMED_PLACEHOLDER",
                "ANDROID_UNSUPPORTED_ENCODING",
                "ANDROID_MALFORMED",
            }


# ───────────────────────────── export-side boundaries ─────────────────────────────


def _parsed(
    tmp_path: Path, payload: bytes, settings: Settings, name: str = "strings.xml"
):
    path = _write(tmp_path, name, payload)
    result = parse_android_resources_document(
        path,
        name,
        source_locale="en-US",
        target_locale="fa-AF",
        segmentation_profile_version="en-v1",
        extraction_options=None,
        settings=settings,
    )
    return path, result


def _export_nodes(result, overrides: dict[str, str]) -> list[NodeExportInput]:
    nodes: list[NodeExportInput] = []
    for node in result.nodes:
        locator = dict(node.locator_json or {})
        key = str(locator.get("structural_key") or "")
        target = overrides.get(key)
        segments = node.segments
        if target is None:
            nodes.append(
                NodeExportInput(
                    node_id=str(node.order_index),
                    part_name=node.part_name,
                    structural_path=node.structural_path,
                    locator_json=node.locator_json,
                    segments=[(0, 1, seg.source_text, "") for seg in segments],
                    statuses=["draft"] * len(segments),
                )
            )
            continue
        nodes.append(
            NodeExportInput(
                node_id=str(node.order_index),
                part_name=node.part_name,
                structural_path=node.structural_path,
                locator_json=node.locator_json,
                segments=[(0, 1, segments[0].source_text, target)],
                statuses=["translated"],
            )
        )
    return nodes


def _token_raw(registry: dict, code: str) -> str:
    """The exact source bytes a protected token is re-emitted as."""
    meta = registry[code.strip("</> ")]
    native = meta.get("native_ref") or {}
    return str(
        native.get("raw_xml") or native.get("raw") or meta.get("protected_text") or ""
    )


def _node_with(result, predicate):
    return next(n for n in result.nodes if predicate(n))


def test_android_export_refuses_placeholder_deletion_duplication_and_invention(
    tmp_path: Path,
) -> None:
    """A translation may reorder protected tokens, never drop, duplicate or invent them."""
    settings = _settings(tmp_path, "export_placeholders.db")
    path, result = _parsed(tmp_path, android_values_full(), settings)
    node = _node_with(
        result,
        lambda n: (
            n.translatable and len(_PH_TOKEN_RE.findall(n.segments[0].source_text)) >= 2
        ),
    )
    key = str(node.locator_json["structural_key"])
    first, second = _PH_TOKEN_RE.findall(node.segments[0].source_text)[:2]

    def _export(target: str):
        return lambda: reconstruct_document_package(
            path,
            _export_nodes(result, {key: target}),
            detected_format="android_resources",
            filename="strings.xml",
            target_locale="fa-AF",
            settings=settings,
        )

    dropped = _expect_error(
        _export("متن بدون جانگهدار"),
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
    )
    assert dropped.diagnostics["reason"] == "placeholder_mismatch"
    assert dropped.diagnostics["resource_name"] == key

    duplicated = _expect_error(
        _export(f"{first} {first}"),
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
    )
    assert duplicated.diagnostics["reason"] == "placeholder_mismatch"

    # Reordering positional placeholders is legitimate Android practice.
    reordered = reconstruct_document_package(
        path,
        _export_nodes(result, {key: f"{second} و {first}"}),
        detected_format="android_resources",
        filename="strings.xml",
        target_locale="fa-AF",
        settings=settings,
    )
    assert reordered.validation_report["placeholders_verified"] is True
    output = reordered.output_bytes.decode("utf-8")
    assert "<ph" not in output  # canonical tag codes never leak into a deliverable
    registry = node.locator_json["tag_registry"]
    raw_second = _token_raw(registry, second)
    raw_first = _token_raw(registry, first)
    assert output.index(raw_second) < output.index(raw_first)

    # A translator-typed printf conversion would be rebound by String.format at runtime.
    invented = _expect_error(
        _export(f"{first} و {second} و %s"),
        DiagnosticErrorCode.ANDROID_MALFORMED_PLACEHOLDER,
    )
    assert "introduces a new format placeholder" in invented.message


def test_android_export_refuses_protected_resource_mutation(tmp_path: Path) -> None:
    """A protected resource can never be given prose, even by a crafted export node."""
    settings = _settings(tmp_path, "export_protected.db")
    path, result = _parsed(tmp_path, android_values_full(), settings)
    protected = _node_with(result, lambda n: not n.translatable)
    key = str(protected.locator_json["structural_key"])
    assert protected.locator_json["resource_name"] == "api_key"

    for overridden_kind in (protected.locator_json["kind"], "android_resource"):
        crafted = NodeExportInput(
            node_id="1",
            part_name=protected.part_name,
            structural_path=protected.structural_path,
            locator_json={**protected.locator_json, "kind": overridden_kind},
            segments=[(0, 1, "source", "متن ترجمه‌شده")],
            statuses=["translated"],
        )
        exc = _expect_error(
            lambda crafted=crafted: reconstruct_document_package(
                path,
                [crafted],
                detected_format="android_resources",
                filename="strings.xml",
                target_locale="fa-AF",
                settings=settings,
            ),
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        )
        assert exc.diagnostics["reason"] in {"protected_resource", "translatable_false"}
        assert exc.diagnostics["resource_name"] == key


def test_android_export_refuses_source_skeleton_tampering(tmp_path: Path) -> None:
    """The source file must still be the exact skeleton that was imported."""
    settings = _settings(tmp_path, "export_tamper.db")
    path, result = _parsed(tmp_path, android_values_full(), settings)
    node = _node_with(
        result, lambda n: n.translatable and "Hello" in n.segments[0].source_text
    )
    key = str(node.locator_json["structural_key"])
    nodes = _export_nodes(result, {key: "درود"})

    original = path.read_bytes()
    path.write_bytes(original.replace(b"Hello, ", b"Howdy, "))
    exc = _expect_error(
        lambda: reconstruct_document_package(
            path,
            nodes,
            detected_format="android_resources",
            filename="strings.xml",
            target_locale="fa-AF",
            settings=settings,
        ),
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
    )
    assert exc.diagnostics["reason"] in {"source_value_changed", "source_mismatch"}
    assert exc.diagnostics["resource_name"] == key


def test_android_export_is_deterministic_and_leaves_untouched_bytes_intact(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "export_deterministic.db")
    path, result = _parsed(tmp_path, android_values_full(), settings)
    node = _node_with(
        result,
        lambda n: (
            n.translatable
            and "Hello" not in n.segments[0].source_text
            and "<" not in n.segments[0].source_text
        ),
    )
    key = str(node.locator_json["structural_key"])
    original_value = node.segments[0].source_text
    nodes = _export_nodes(result, {key: "درود بر تو"})

    first = reconstruct_document_package(
        path,
        nodes,
        detected_format="android_resources",
        filename="strings.xml",
        target_locale="fa-AF",
        settings=settings,
    )
    second = reconstruct_document_package(
        path,
        nodes,
        detected_format="android_resources",
        filename="strings.xml",
        target_locale="fa-AF",
        settings=settings,
    )
    assert first.output_bytes == second.output_bytes
    assert (
        hashlib.sha256(first.output_bytes).hexdigest()
        == hashlib.sha256(second.output_bytes).hexdigest()
    )

    report = first.validation_report
    assert report["deterministic_output"] is True
    assert report["untouched_bytes_verified"] is True
    assert report["splice_only_modified_values"] is True
    assert report["resource_inventory_verified"] is True
    assert report["comments_and_unknown_elements_preserved"] is True
    assert report["placeholders_verified"] is True

    # Only the authorized value changed; every other byte is the original file.
    source_lines = path.read_bytes().decode("utf-8").splitlines()
    output_lines = first.output_bytes.decode("utf-8").splitlines()
    assert len(source_lines) == len(output_lines)
    changed = [
        (before, after)
        for before, after in zip(source_lines, output_lines, strict=True)
        if before != after
    ]
    assert len(changed) == 1
    assert original_value in changed[0][0]
    assert "درود بر تو" in changed[0][1]
