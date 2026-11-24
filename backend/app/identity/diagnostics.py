"""Phase 24 — provider connection diagnostics: "can this configuration actually sign anyone in?"

An administrator configuring SSO gets one question answered here, and the answer is actionable rather than a
boolean: *which* of the several things that must be true is not. The checks run in dependency order so the
first failure is the one to fix:

1. the client secret can be decrypted with the current keyring (otherwise nothing else can work);
2. the discovery document is reachable and valid, and its issuer matches the configured one;
3. the provider advertises the authorization-code flow with PKCE S256 and a signature algorithm we accept;
4. the JWKS is reachable and contains a usable verification key;
5. the callback URL this platform will present is derivable from configuration.

Nothing here mutates the provider. A diagnosis is a read, and the caller decides separately whether to enable
the provider — so "run the check" can be offered repeatedly and safely.

Secrets
-------
The report never contains the client secret, a ciphertext, a token, or any response body from the provider.
`authorization_endpoint`, `token_endpoint` and `jwks_uri` are public metadata a provider publishes on the open
internet; they are included because an operator needs to compare them against what they expect.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.config import Settings
from app.db.models import IdentityProvider
from app.identity.federation import build_redirect_uri
from app.identity.oidc import (
    JwksCache,
    OidcError,
    ProviderMetadata,
    parse_discovery_document,
    parse_jwks,
)
from app.identity.secrets import decrypt_client_secret
from app.identity.transport import OidcTransportError, ProviderTransport
from app.services.mfa_service import MfaCryptoUnavailableError


@dataclass
class DiagnosticCheck:
    """One named check and its outcome. ``detail`` is written for a human operator, not for a log parser."""

    name: str
    status: str  # "ok" | "failed" | "skipped"
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass
class ProviderDiagnosis:
    """The full result of a connection check."""

    provider_id: str
    provider_key: str
    issuer: str
    checks: list[DiagnosticCheck] = field(default_factory=list)
    metadata: ProviderMetadata | None = None
    authorization_endpoint: str = ""
    token_endpoint: str = ""
    jwks_uri: str = ""
    callback_url: str = ""
    signing_algorithms: list[str] = field(default_factory=list)
    jwks_key_count: int = 0
    checked_at: datetime | None = None

    @property
    def ready(self) -> bool:
        """Whether every check that must pass for sign-in to work actually passed."""
        required = {"client_secret", "discovery", "flow_support", "signing_key", "callback_url"}
        outcomes = {check.name: check.status for check in self.checks}
        return all(outcomes.get(name) == "ok" for name in required)

    @property
    def blocking_problem(self) -> str:
        """The first failed check's name, or ``""``. This is what an "enable" refusal points at."""
        for check in self.checks:
            if check.status == "failed":
                return check.name
        return ""

    def to_payload(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider_key": self.provider_key,
            "issuer": self.issuer,
            "ready": self.ready,
            "blocking_problem": self.blocking_problem,
            "callback_url": self.callback_url,
            "authorization_endpoint": self.authorization_endpoint,
            "token_endpoint": self.token_endpoint,
            "jwks_uri": self.jwks_uri,
            "signing_algorithms": self.signing_algorithms,
            "jwks_key_count": self.jwks_key_count,
            "checked_at": self.checked_at.isoformat() if self.checked_at else None,
            "checks": [
                {"name": c.name, "status": c.status, "detail": c.detail} for c in self.checks
            ],
        }


def _fail(diagnosis: ProviderDiagnosis, name: str, detail: str) -> ProviderDiagnosis:
    diagnosis.checks.append(DiagnosticCheck(name=name, status="failed", detail=detail))
    return diagnosis


def diagnose_provider(
    settings: Settings,
    provider: IdentityProvider,
    *,
    transport: ProviderTransport | None = None,
    now: datetime | None = None,
    jwks_cache: JwksCache | None = None,
) -> ProviderDiagnosis:
    """Run every configuration check and return a structured, secret-free diagnosis."""
    from app.db.models import utcnow

    diagnosis = ProviderDiagnosis(
        provider_id=provider.id,
        provider_key=provider.provider_key,
        issuer=provider.issuer,
        checked_at=now or utcnow(),
    )

    # ── 1. Can the stored secret be used at all? ────────────────────────────
    client_secret: str | None = None
    try:
        client_secret = decrypt_client_secret(
            settings,
            organisation_id=provider.organisation_id,
            provider_id=provider.id,
            key_version=provider.client_secret_key_version,
            nonce=provider.client_secret_nonce,
            ciphertext=provider.client_secret_ciphertext,
        )
        diagnosis.checks.append(
            DiagnosticCheck(
                name="client_secret",
                status="ok",
                detail="A client secret is stored and decrypts under the active keyring.",
            )
        )
    except (MfaCryptoUnavailableError, ValueError) as exc:
        diagnosis.checks.append(
            DiagnosticCheck(
                name="client_secret",
                status="failed",
                detail=(
                    "The stored client secret cannot be decrypted with the configured keyring. "
                    f"({type(exc).__name__})"
                ),
            )
        )
    except Exception:  # noqa: BLE001 - integrity errors are refusals, never crashes
        diagnosis.checks.append(
            DiagnosticCheck(
                name="client_secret",
                status="failed",
                detail="The stored client secret failed integrity authentication; re-enter it.",
            )
        )
    del client_secret

    # ── 5 (early, because it needs no network). Callback derivable? ─────────
    try:
        diagnosis.callback_url = build_redirect_uri(settings, provider_key=provider.provider_key)
        diagnosis.checks.append(
            DiagnosticCheck(
                name="callback_url",
                status="ok",
                detail=(
                    "The callback URL is derivable from this API's configured public origin "
                    f"({settings.api_origin()}); the identity provider must be registered with exactly this "
                    "value."
                ),
            )
        )
    except Exception:  # noqa: BLE001 - a domain error here is a configuration failure
        diagnosis.checks.append(
            DiagnosticCheck(
                name="callback_url",
                status="failed",
                detail=(
                    "This API's public origin is not configured, so no callback URL can be presented to the "
                    "identity provider. Set TMU_CAT_PUBLIC_BACKEND_ORIGIN (or, for a single-origin "
                    "deployment, TMU_CAT_PUBLIC_APP_BASE_URL)."
                ),
            )
        )

    # ── 2. Discovery ────────────────────────────────────────────────────────
    effective_transport = transport or ProviderTransport(issuer=provider.issuer)
    document: dict[str, object] | None = None
    try:
        document = effective_transport.fetch_discovery(issuer=provider.issuer)
    except OidcError as exc:
        diagnosis.checks.append(
            DiagnosticCheck(
                name="discovery", status="failed", detail=f"The discovery document is unusable: {exc.message}"
            )
        )
    except OidcTransportError as exc:
        diagnosis.checks.append(
            DiagnosticCheck(
                name="discovery",
                status="failed",
                detail=(
                    "The discovery document could not be fetched from the identity provider. "
                    f"({exc.reason})"
                ),
            )
        )

    if document is not None:
        try:
            metadata = parse_discovery_document(document, expected_issuer=provider.issuer)
        except OidcError as exc:
            diagnosis.checks.append(
                DiagnosticCheck(
                    name="discovery",
                    status="failed",
                    detail=f"The discovery document failed validation: {exc.message}",
                )
            )
        else:
            diagnosis.metadata = metadata
            diagnosis.authorization_endpoint = metadata.authorization_endpoint
            diagnosis.token_endpoint = metadata.token_endpoint
            diagnosis.jwks_uri = metadata.jwks_uri
            diagnosis.signing_algorithms = list(metadata.id_token_signing_alg_values_supported)
            diagnosis.checks.append(
                DiagnosticCheck(
                    name="discovery",
                    status="ok",
                    detail="Discovery document is reachable, valid, and declares the configured issuer.",
                )
            )
            diagnosis.checks.append(
                DiagnosticCheck(
                    name="flow_support",
                    status="ok",
                    detail=(
                        "The provider supports the authorization-code flow with PKCE S256 and an accepted "
                        "id_token signing algorithm."
                    ),
                )
            )

            # ── 4. JWKS ─────────────────────────────────────────────────────
            cache = jwks_cache or JwksCache(fetcher=effective_transport.fetch_jwks)
            try:
                # `get_keys` parses through `parse_jwks`, so an unusable document fails here rather than being
                # counted. The count is what an operator can compare against the provider's own console.
                keys = cache.get_keys(metadata.jwks_uri)
                diagnosis.jwks_key_count = len(keys)
                diagnosis.checks.append(
                    DiagnosticCheck(
                        name="signing_key",
                        status="ok",
                        detail=f"The provider publishes {len(keys)} usable verification key(s).",
                    )
                )
            except OidcError as exc:
                diagnosis.checks.append(
                    DiagnosticCheck(
                        name="signing_key",
                        status="failed",
                        detail=f"The provider's signing keys are unusable: {exc.message}",
                    )
                )
            except OidcTransportError as exc:
                diagnosis.checks.append(
                    DiagnosticCheck(
                        name="signing_key",
                        status="failed",
                        detail=(
                            "The provider's signing keys could not be fetched. "
                            f"({exc.reason})"
                        ),
                    )
                )

    # Checks that could not run because discovery failed are reported as skipped rather than silently absent,
    # so an operator sees the dependency instead of wondering where the check went.
    outcomes = {check.name for check in diagnosis.checks}
    for name in ("flow_support", "signing_key"):
        if name not in outcomes:
            diagnosis.checks.append(
                DiagnosticCheck(
                    name=name,
                    status="skipped",
                    detail="Not evaluated because the discovery document was not usable.",
                )
            )

    return diagnosis


def validate_metadata_for_enable(
    settings: Settings,
    provider: IdentityProvider,
    *,
    transport: ProviderTransport | None = None,
) -> ProviderMetadata:
    """Return validated metadata, or raise the domain error that explains why enabling is refused."""
    from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

    diagnosis = diagnose_provider(settings, provider, transport=transport)
    if not diagnosis.ready or diagnosis.metadata is None:
        detail = next(
            (c.detail for c in diagnosis.checks if c.status == "failed"),
            "The provider configuration did not pass its connection checks.",
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_UNREACHABLE,
            "The identity provider cannot be enabled because its configuration is not usable.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Run the connection check, fix the reported problem, then enable the provider.",
            diagnostics={
                "blocking_problem": diagnosis.blocking_problem,
                "detail": detail,
                "checks": [
                    {"name": c.name, "status": c.status} for c in diagnosis.checks
                ],
            },
        )
    return diagnosis.metadata
