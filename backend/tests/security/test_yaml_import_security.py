"""YAML localization import security suite — untrusted-input boundaries.

Covers malformed syntax, duplicate keys, custom/unsafe tags, non-string keys,
root-shape violations, alias/depth/node limits, known non-localization signatures
(Kubernetes/Compose/GitHub Actions), ambiguous locale profiles, malformed ICU
messages, empty documents, and an API-level upload control. All fixtures are
synthetic (zero customer data).
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.registry import parse_document_package
from app.main import create_app
from tests.fixtures.yaml_factory import (
    alias_bomb_yaml,
    ambiguous_roots_yaml,
    depth_bomb_yaml,
    docker_compose_yaml,
    duplicate_keys_yaml,
    empty_yaml,
    github_workflow_yaml,
    k8s_manifest_yaml,
    malformed_yaml,
    non_string_keys_yaml,
    python_tag_yaml,
    rails_locale_yaml,
    root_list_yaml,
    unbalanced_icu_yaml,
    vue_i18n_yaml,
    wide_map_yaml,
)


def _settings(tmp_path: Path, name: str = "yaml_sec.db", **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "storage_root": tmp_path / f"store_{name}",
        "environment": "test",
        "render_worker_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _write(tmp_path: Path, name: str, payload: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def _parse(path: Path, settings: Settings):
    return parse_document_package(
        path, path.name, source_locale="en-US", target_locale="fa-AF", settings=settings
    )


def test_yaml_valid_vue_and_rails_detection(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    for name, payload in (("vue.yml", vue_i18n_yaml()), ("rails.yml", rails_locale_yaml())):
        path = _write(tmp_path, name, payload)
        result = _parse(path, settings)
        assert result.stats["total_segments"] > 0
        assert result.detected.filter_id == "yaml-localization-v1"
        assert result.detected.detected_format == "yaml"


def test_yaml_rejects_malformed_syntax(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "bad.yml", malformed_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_MALFORMED
    assert exc.value.stage == ProcessingStage.XML_PARSE
    assert exc.value.diagnostics.get("line") is not None


def test_yaml_rejects_duplicate_keys(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "dup.yml", duplicate_keys_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_DUPLICATE_KEY
    assert exc.value.http_status == 400


def test_yaml_rejects_python_object_tag(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "pytag.yml", python_tag_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_TAG
    assert exc.value.diagnostics.get("tag")
    assert "python" in str(exc.value.diagnostics.get("tag"))


def test_yaml_rejects_non_string_keys(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "intkeys.yml", non_string_keys_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE
    assert exc.value.diagnostics.get("reason") == "non_string_key"


def test_yaml_rejects_non_mapping_root(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "list.yml", root_list_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE
    assert exc.value.diagnostics.get("reason") == "root_not_mapping"


def test_yaml_rejects_alias_bomb(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_yaml_aliases=50)
    path = _write(tmp_path, "alias_bomb.yml", alias_bomb_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_LIMIT_EXCEEDED
    assert exc.value.diagnostics.get("reason") == "too_many_aliases"


def test_yaml_rejects_excessive_depth(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_yaml_depth=32)
    path = _write(tmp_path, "deep.yml", depth_bomb_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_LIMIT_EXCEEDED
    assert exc.value.diagnostics.get("reason") == "max_depth"


def test_yaml_rejects_excessive_node_count(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_yaml_nodes=100)
    path = _write(tmp_path, "wide.yml", wide_map_yaml(keys=500))
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_LIMIT_EXCEEDED
    assert exc.value.diagnostics.get("reason") == "max_nodes"


@pytest.mark.parametrize(
    "name,payload,reason",
    [
        ("k8s.yml", k8s_manifest_yaml(), "kubernetes_manifest"),
        ("compose.yml", docker_compose_yaml(), "docker_compose"),
        ("workflow.yml", github_workflow_yaml(), "github_workflow"),
    ],
)
def test_yaml_rejects_known_nonlocalization_signatures(
    tmp_path: Path, name: str, payload: bytes, reason: str
) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, name, payload)
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1
    assert exc.value.diagnostics.get("reason") == reason
    assert "localization file" in exc.value.message


def test_yaml_rejects_ambiguous_locale_roots(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "ambiguous.yml", ambiguous_roots_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_PROFILE
    assert exc.value.diagnostics.get("reason") == "ambiguous_locale_roots"
    assert "en" in exc.value.diagnostics.get("locale_like_keys", [])
    assert "nav" in exc.value.diagnostics.get("other_keys", [])


def test_yaml_rejects_unbalanced_icu_message(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "icu.yml", unbalanced_icu_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE
    assert exc.value.diagnostics.get("reason") == "invalid_icu_message"


def test_yaml_rejects_empty_document(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "empty.yml", empty_yaml())
    with pytest.raises(CatDomainError) as exc:
        _parse(path, settings)
    assert exc.value.code == DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE
    assert exc.value.diagnostics.get("reason") == "empty_document"


def test_yaml_api_upload_control_and_unsupported_extension(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "yaml_api.db")
    app = create_app(settings)
    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "YAML Security", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert proj.status_code in (200, 201), proj.text
        pid = proj.json()["id"]

        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("messages.yml", vue_i18n_yaml(), "application/yaml")},
        )
        assert res.status_code == 201, res.text
        assert res.json()["format"] == "yaml"

        # Adversarial YAML never persists nodes.
        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("evil.yml", python_tag_yaml(), "application/yaml")},
        )
        assert res.status_code == 400
        assert res.json()["error_code"] == "YAML_UNSUPPORTED_TAG"

        # Unsupported extension still fails cleanly.
        res = client.post(
            f"/api/v1/projects/{pid}/documents",
            files={"file": ("config.toml", b'key = "value"\n', "application/toml")},
        )
        assert res.status_code in (400, 422), res.text
        assert res.json()["error_code"] == "UNSUPPORTED_FORMAT_V1"
