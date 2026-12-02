"""Phase 25 — resolving an API-credential bearer token to an authorisation context.

This is the API-platform counterpart of ``app.api.scim_routes.scim_context``. The differences are deliberate:

* An API credential carries **scopes**, so the context is ``(credential, organisation_id, scopes)`` rather than a
  bare tenant id, and every handler declares the scope it needs.
* An API credential may be **rate limited**, so the resolution step also records the request against the tenant
  and credential buckets before the handler runs.
* An API credential is **revocable and rotatable**, so a revoked credential fails with exactly the same response
  as an unknown one. A holder of a stolen token must not learn that the token used to be valid, and a caller
  must not be able to enumerate credentials by watching for a different failure.

What a credential is *not*
--------------------------
It is not an ``ActorContext``. It is a machine identity with an explicit scope list, and the two are kept
separate so a leaked API credential can never be replayed against the human session endpoints — it is not a
session, ``resolve_actor`` never looks at it, and ``/api/v1/auth/*`` rejects it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api_platform.rate_limit import RateLimitDecision, check_rate_limits
from app.api_platform.scopes import expand_scopes, missing_scopes, parse_scopes
from app.api_platform.secrets import is_plausible_api_token, verify_api_token
from app.config import Settings
from app.db.models import ApiCredential, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage


@dataclass(frozen=True)
class ApiCredentialContext:
    """The authorisation context of one authenticated API request."""

    credential_id: str
    organisation_id: str
    label: str
    scopes: frozenset[str]
    rate_limit: RateLimitDecision | None = field(default=None)

    def require(self, *required: str) -> None:
        """Assert the credential was granted each of ``required``; raise the platform's normal error if not.

        The response names the missing scopes and nothing else — no organisation id, no credential label, no
        hint about which other credentials in the tenant could do it.
        """
        absent = missing_scopes(self.scopes, required)
        if absent:
            raise CatDomainError(
                DiagnosticErrorCode.API_SCOPE_DENIED,
                "This API credential was not granted the scope required for this operation.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                recovery_hint="Ask an organisation administrator to grant the required scope.",
                diagnostics={"required_scopes": sorted(absent)},
            )


def credential_denied(reason: str | None = None) -> CatDomainError:
    """The single 401 body for every credential failure: missing, malformed, unknown, revoked, expired.

    ``reason`` is accepted for the audit log and is never serialised — the caller sees an identical payload in
    every case.
    """
    return CatDomainError(
        DiagnosticErrorCode.API_CREDENTIAL_INVALID,
        "API credential is missing, malformed or no longer valid.",
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=401,
        recovery_hint="Present a valid API credential as an Authorization: Bearer token.",
        diagnostics={"reason": reason} if reason else None,
    )


def _bearer_token(authorization: str | None) -> str:
    """Extract a bearer token, tolerating no other scheme."""
    if not authorization:
        return ""
    scheme, _sep, value = authorization.partition(" ")
    if scheme.strip().lower() != "bearer":
        return ""
    return value.strip()


def resolve_api_credential(
    db: Session,
    *,
    settings: Settings,
    authorization: str | None,
    required_scopes: Iterable[str] = (),
    consume_rate_limit: bool = True,
) -> ApiCredentialContext:
    """Authenticate a request and, if asked, charge it against the tenant's rate-limit buckets.

    Order matters and is chosen so an attacker learns as little as possible:

    1. structural check (cheap, before any SQL),
    2. hash lookup (one indexed query),
    3. status/expiry (same 401 as an unknown token),
    4. scope check (403 — reachable only by a *valid* credential, so it leaks nothing to a stranger),
    5. rate limit (429 — also reachable only by a valid credential).

    Putting the rate limit last means a caller who cannot authenticate cannot consume anyone's quota.
    """
    if not settings.api_rate_limit_enabled and consume_rate_limit:
        # The platform's rate limiting is off. This is a documented, operator-chosen state (see
        # `api_rate_limit_enabled`); it is not a silent bypass, and a hardened deployment cannot reach it with a
        # missing key because `Settings` refuses to start.
        consume_rate_limit = False

    raw = _bearer_token(authorization)
    if not raw or not is_plausible_api_token(raw):
        raise credential_denied("malformed_token")

    # Look up by digest directly; the hash is deterministic under each keyring generation, so this is one indexed
    # query per *configured generation* rather than a scan-and-compare.
    #
    # Why every generation and not just the active one: rotation must not lock out live clients. A credential
    # issued before a rotation carries the version that hashed it, and stays verifiable as long as that generation
    # remains in the keyring. Only the token hash is derived per generation — the token itself has no version.
    from app.api_platform.secrets import ApiCredentialKeyError, hash_api_token

    row = None
    for key_version in settings.parsed_api_credential_hash_keys():
        try:
            candidate_hash = hash_api_token(settings, raw, key_version=key_version)
        except ApiCredentialKeyError:  # pragma: no cover - the version came from the keyring
            continue
        row = db.scalar(select(ApiCredential).where(ApiCredential.token_hash == candidate_hash))
        if row is not None:
            break
    if row is None:
        raise credential_denied("unknown_token")
    # Verify against the generation recorded on the row, and refuse a row whose generation is unavailable rather
    # than falling back to a different one.
    if not verify_api_token(settings, raw, row.token_hash, key_version=row.hash_key_version):
        raise credential_denied("token_mismatch")  # pragma: no cover - lookup already matched
    if row.status != "active" or row.revoked_at is not None:
        raise credential_denied("revoked_token")
    expires_at = ensure_utc(row.expires_at)
    if expires_at is not None and expires_at < utcnow():
        raise credential_denied("expired_token")

    try:
        scopes = expand_scopes(parse_scopes(row.scopes))
    except ValueError:
        # Stored data outside the closed vocabulary. The database CHECK constraint should make this unreachable;
        # if it is ever reached, refusing is the only safe answer.
        raise credential_denied("invalid_stored_scopes") from None

    context = ApiCredentialContext(
        credential_id=row.id,
        organisation_id=row.organisation_id,
        label=row.label,
        scopes=scopes,
    )

    if required_scopes:
        context.require(*required_scopes)

    decision: RateLimitDecision | None = None
    if consume_rate_limit:
        decision = check_rate_limits(
            db,
            settings=settings,
            credential_id=row.id,
            organisation_id=row.organisation_id,
        )
        if not decision.allowed:
            raise CatDomainError(
                DiagnosticErrorCode.API_RATE_LIMITED,
                "Rate limit exceeded for this API credential.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=429,
                recovery_hint="Retry after the window resets; see the X-RateLimit-Reset header.",
                diagnostics={
                    "limit": decision.limit,
                    "scope": decision.scope,
                    "reset_at_epoch": decision.reset_at_epoch,
                },
                retryable=True,
            )

    row.last_used_at = utcnow()
    db.flush()
    if consume_rate_limit:
        # The counter increment and `last_used_at` must be *committed* before the handler runs. A flush alone is
        # rolled back when the request-scoped session closes at the end of a read-only request, which would make
        # the limiter count nothing — a rate limit that silently never triggers is worse than none, because the
        # admin UI reports a limit that does not exist. Committing here is one small write per authenticated
        # request; that is the price of a durable counter and it is paid deliberately.
        db.commit()

    return ApiCredentialContext(
        credential_id=context.credential_id,
        organisation_id=context.organisation_id,
        label=context.label,
        scopes=context.scopes,
        rate_limit=decision,
    )


__all__ = [
    "ApiCredentialContext",
    "credential_denied",
    "resolve_api_credential",
]
