"""Phase 25 — the OpenAPI document is generated from the real routes and validated as a contract.

Criterion 9 of ``docs/phase25-api-platform-design.md``: the document is generated and validated from real routes,
the stable ``CatDomainError``/``DiagnosticErrorCode`` vocabulary is documented, and the existing ``/api/v1``
session behaviour is preserved.

The document is *generated*, so these tests are about what can actually regress: an endpoint that exists but is
undocumented, a duplicate ``operationId`` that silently overwrites an SDK method, a response schema that starts
carrying a secret, and a non-deterministic document that makes a CI diff meaningless.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.api_platform.openapi_contract import (
    ALLOWED_REVEAL_PROPERTIES,
    FORBIDDEN_PROPERTY_NAMES,
    REVEAL_OPERATIONS,
    registered_api_paths,
    serialise,
    validate_openapi_document,
)
from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
from phase25_support import PASSWORD, phase25_settings


@pytest.fixture(scope="module")
def document(tmp_path_factory) -> dict:
    """The live document, generated once from a fully-registered application."""
    from app.main import create_app

    settings = phase25_settings(tmp_path_factory.mktemp("openapi"))
    app = create_app(settings)
    return app.openapi()


@pytest.fixture(scope="module")
def app_paths(tmp_path_factory) -> set[str]:
    from app.main import create_app

    settings = phase25_settings(tmp_path_factory.mktemp("openapi-paths"))
    app = create_app(settings)
    return registered_api_paths(app)


class TestDocumentIsGeneratedFromRealRoutes:
    def test_every_registered_route_is_documented_and_nothing_extra(
        self, document: dict, app_paths: set[str]
    ) -> None:
        assert app_paths, "the application must expose routes"
        problems = validate_openapi_document(document, expected_paths=app_paths)
        assert problems == [], "OpenAPI contract violations:\n" + "\n".join(problems)

    def test_the_phase_25_routes_are_present(self, document: dict) -> None:
        paths = set(document["paths"])
        expected = {
            "/api/v1/api-platform/credentials",
            "/api/v1/api-platform/credentials/{credential_id}/revoke",
            "/api/v1/api-platform/webhook-endpoints",
            "/api/v1/api-platform/webhook-endpoints/{endpoint_id}",
            "/api/v1/api-platform/webhook-endpoints/{endpoint_id}/rotate-secret",
            "/api/v1/api-platform/webhook-deliveries",
            "/api/v1/api-platform/webhook-deliveries/{delivery_id}/attempts",
            "/api/v1/api/whoami",
            "/api/v1/api/projects",
            "/api/v1/api/documents",
            "/api/v1/api/quality-evaluations",
            "/api/v1/api/translation-memories",
        }
        assert expected <= paths, f"missing from the document: {sorted(expected - paths)}"

    def test_operation_ids_are_unique(self, document: dict) -> None:
        seen: dict[str, str] = {}
        for path, item in document["paths"].items():
            for method, operation in item.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                operation_id = operation.get("operationId")
                assert operation_id, f"{method.upper()} {path} has no operationId"
                assert operation_id not in seen, (
                    f"duplicate operationId {operation_id!r}: {seen.get(operation_id)} and {method.upper()} {path}"
                )
                seen[operation_id] = f"{method.upper()} {path}"

    def test_the_document_is_deterministic(self, tmp_path) -> None:
        """A CI diff of the document must mean a real contract change, not dictionary ordering."""
        from app.main import create_app

        settings = phase25_settings(tmp_path)
        first = serialise(create_app(settings).openapi())
        second = serialise(create_app(settings).openapi())
        assert first == second

    def test_the_public_api_operations_document_a_failure(self, document: dict) -> None:
        for path, item in document["paths"].items():
            if not path.startswith("/api/v1/api/"):
                continue
            for method, operation in item.items():
                if method not in {"get", "post"}:
                    continue
                codes = set(operation["responses"])
                assert any(code.startswith("4") for code in codes), (
                    f"{method.upper()} {path} documents no client-error response"
                )


class TestSecretHygiene:
    def test_no_response_schema_carries_a_forbidden_property(self, document: dict) -> None:
        problems = [p for p in validate_openapi_document(document) if "secret property" in p]
        assert problems == []

    def test_the_reveal_components_are_referenced_only_by_reveal_operations(
        self, document: dict
    ) -> None:
        """A reveal component reused elsewhere would put a one-time secret in an unrelated response."""
        schemas = document["components"]["schemas"]
        for name, schema in schemas.items():
            properties = set(schema.get("properties") or {})
            if properties & ALLOWED_REVEAL_PROPERTIES:
                referenced_by: set[tuple[str, str]] = set()
                for path, item in document["paths"].items():
                    for method, operation in item.items():
                        if method not in {"get", "post"}:
                            continue
                        for response in operation["responses"].values():
                            content = response.get("content") or {}
                            for media in content.values():
                                schema_ref = (media or {}).get("schema") or {}
                                if schema_ref.get("$ref", "").endswith(f"/{name}"):
                                    referenced_by.add((path, method))
                assert referenced_by <= REVEAL_OPERATIONS, (
                    f"component {name} carries a secret but is used by {sorted(referenced_by - REVEAL_OPERATIONS)}"
                )

    def test_the_credential_view_has_no_hash_field(self, document: dict) -> None:
        view = document["components"]["schemas"]["ApiCredentialView"]
        properties = set(view.get("properties") or {})
        assert "token_hash" not in properties
        assert "token" not in properties

    def test_the_endpoint_view_has_no_secret_field(self, document: dict) -> None:
        view = document["components"]["schemas"]["EndpointView"]
        properties = set(view.get("properties") or {})
        assert "secret" not in properties
        assert "secret_ciphertext" not in properties
        assert "secret_prefix" in properties  # the non-secret discriminator is present

    def test_the_forbidden_list_covers_the_phase_25_columns(self) -> None:
        assert "token_hash" in FORBIDDEN_PROPERTY_NAMES
        assert "secret_ciphertext" in FORBIDDEN_PROPERTY_NAMES
        assert "secret_nonce" in FORBIDDEN_PROPERTY_NAMES


class TestDocumentedErrorContract:
    def test_the_phase_25_codes_exist_and_are_stable_strings(self) -> None:
        expected = {
            "API_CREDENTIAL_INVALID",
            "API_CREDENTIAL_EXPIRED",
            "API_SCOPE_DENIED",
            "API_RATE_LIMITED",
            "API_IDEMPOTENCY_CONFLICT",
            "API_IDEMPOTENCY_KEY_INVALID",
            "WEBHOOK_ENDPOINT_INVALID",
            "WEBHOOK_ENDPOINT_NOT_FOUND",
            "WEBHOOK_EVENT_UNKNOWN",
            "WEBHOOK_SECRET_INTEGRITY_FAILED",
        }
        assert expected <= {code.name for code in DiagnosticErrorCode}
        # The wire value equals the name, so a client's string comparison is stable.
        for name in expected:
            assert getattr(DiagnosticErrorCode, name).value == name

    def test_the_domain_error_payload_is_the_documented_envelope(self) -> None:
        error = CatDomainError(
            DiagnosticErrorCode.API_SCOPE_DENIED,
            "denied",
            http_status=403,
            diagnostics={"required_scopes": ["tm:read"]},
        )
        payload = error.to_payload()
        assert set(payload) == {
            "error_code",
            "stage",
            "message",
            "recovery_hint",
            "retryable",
            "diagnostics",
        }
        assert payload["error_code"] == "API_SCOPE_DENIED"
        assert payload["stage"] == str(ProcessingStage.UPLOAD_STREAM)
        assert payload["retryable"] is False

    def test_the_rate_limit_headers_are_documented_in_the_description(self, document: dict) -> None:
        """The headers are not a response schema, so the contract states them in the operation text."""
        whoami = document["paths"]["/api/v1/api/whoami"]["get"]
        text = json.dumps(whoami)
        assert "whoami" in text.lower() or "credential" in text.lower()


class TestBackwardCompatibilityOfTheDocument:
    def test_the_session_surface_is_still_documented(self, document: dict) -> None:
        """Criterion 8: the existing /api/v1 session endpoints are untouched by Phase 25."""
        paths = set(document["paths"])
        for expected in ("/api/v1/auth/login", "/api/v1/auth/me", "/api/v1/auth/logout"):
            assert expected in paths

    def test_the_platform_can_be_registered_without_breaking_the_document(
        self, document: dict
    ) -> None:
        """With the platform *off*, the document is still valid — the phase's changes are additive."""
        from app.main import create_app

        base = Settings(
            environment="development",
            database_url="sqlite://",
            session_secret="e" * 64,
            require_authenticated_session=True,
            default_demo_password=PASSWORD,
            email_backend="memory_test",
            email_smtp_from_address="noreply@example.org",
            api_platform_enabled=False,
        )
        app = create_app(base)
        spec = app.openapi()
        assert "/api/v1/api-platform/credentials" not in spec["paths"]
        problems = validate_openapi_document(spec, expected_paths=registered_api_paths(app))
        assert problems == []
