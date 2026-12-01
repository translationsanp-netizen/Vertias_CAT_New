"""Phase 25 — secret handling for the enterprise API platform.

Two kinds of secret pass through this module, and they are deliberately handled differently:

1. **An API credential** — a bearer token a client presents on every request. Generated once, returned to the
   administrator exactly once, and stored only as a hash. The hash is domain-separated from both session-token
   and SCIM-token hashing, so a leaked row from any one credential class can never be replayed as another.

   It is keyed from a **dedicated, versioned keyring** (``TMU_CAT_API_CREDENTIAL_HASH_KEYS``), not from
   ``session_secret``. That is the whole point of the keyring: rotating a session secret to recover from an
   unrelated incident used to invalidate every API credential in the deployment, because the hash key was derived
   from it. A credential is a durable integration contract, so its key material has to be independent and rotatable
   on its own schedule. Each row records the generation that hashed it, so a rotation adds a generation rather than
   invalidating live clients — see :func:`verify_api_token_with_keyring`.

2. **A webhook signing secret** — the platform must be able to read this back on every delivery in order to
   compute the signature, so it cannot be hashed. It is envelope-encrypted with the platform's existing
   AES-256-GCM keyring, with an AAD that binds the ciphertext to one tenant and one endpoint row: a ciphertext
   copied into another endpoint's row fails authentication rather than decrypting into a usable secret.

Reuse, not reinvention
----------------------
The keyring resolver, the AEAD parameters and the fail-closed hardening rules are the ones
``app.services.mfa_service`` already established and that the platform already operates (Phase 24's
``app.identity.secrets`` composes the same ones). This module adds a *distinct token-hash domain* and a *distinct
AAD domain*; it does not add a second key-management story and it introduces no custom cryptography.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from app.config import Settings

#: The visible prefix of an API credential. Having a distinct prefix means a leaked string can be recognised as a
#: platform API credential by a secret scanner (and refused early by us) instead of looking like random noise.
API_TOKEN_PREFIX = "tmucat_ak_"
API_TOKEN_ENTROPY_BYTES = 32
API_TOKEN_DISPLAY_CHARS = 8

#: The visible prefix of a webhook signing secret, for the same reason.
WEBHOOK_SECRET_PREFIX = "tmucat_whsec_"
WEBHOOK_SECRET_ENTROPY_BYTES = 32
WEBHOOK_SECRET_DISPLAY_CHARS = 6

#: Domain separation. Distinct from the session and SCIM domains, so no credential class can be substituted for
#: another even by an attacker who can write to any of the tables.
_API_TOKEN_HASH_DOMAIN = b"veritascat:phase25:api-credential:v1"
_WEBHOOK_SECRET_AAD_DOMAIN = b"veritascat:phase25:webhook-secret:v1"


def _api_hash_key(settings: Settings, key_version: str | None = None) -> bytes:
    """Derive a 32-byte hashing key for one keyring generation.

    The version is mixed into the derivation, so two generations of the same secret material still produce
    different hash keys — a credential hashed under ``v1`` can never verify under ``v2`` by accident.
    """
    resolved_version = key_version or settings.api_credential_hash_active_key_version
    keyring = settings.parsed_api_credential_hash_keys()
    material = keyring.get(resolved_version)
    if not material:
        raise ApiCredentialKeyError(
            f"No API credential hash key is configured for generation '{resolved_version}'."
        )
    return hmac.new(
        material.encode("utf-8"),
        _API_TOKEN_HASH_DOMAIN + b"|" + resolved_version.encode("utf-8"),
        hashlib.sha256,
    ).digest()


class ApiCredentialKeyError(RuntimeError):
    """Raised when credential key material is missing or a stored generation is unavailable."""


def hash_api_token(settings: Settings, raw_token: str, *, key_version: str | None = None) -> str:
    """Return the stored form of an API credential: a domain-separated HMAC-SHA256 hex digest."""
    key = _api_hash_key(settings, key_version)
    return hmac.new(key, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_api_token(settings: Settings) -> tuple[str, str, str, str]:
    """Generate a credential.

    Returns ``(raw_token, token_hash, display_prefix, key_version)``. The generation is returned rather than
    assumed, because it must be stored **with** the hash: that is what lets a later rotation add a generation
    instead of invalidating every live credential.
    """
    version = settings.api_credential_hash_active_key_version
    raw_token = f"{API_TOKEN_PREFIX}{secrets.token_urlsafe(API_TOKEN_ENTROPY_BYTES)}"
    return (
        raw_token,
        hash_api_token(settings, raw_token, key_version=version),
        raw_token[: len(API_TOKEN_PREFIX) + API_TOKEN_DISPLAY_CHARS],
        version,
    )


def is_plausible_api_token(raw_token: object) -> bool:
    """Cheap structural check before any database work: prefix, length and alphabet."""
    if not isinstance(raw_token, str):
        return False
    if not raw_token.startswith(API_TOKEN_PREFIX):
        return False
    body = raw_token[len(API_TOKEN_PREFIX) :]
    if not (40 <= len(body) <= 128):
        return False
    return all(ch.isalnum() or ch in "-_" for ch in body)


def verify_api_token(
    settings: Settings, raw_token: str, stored_hash: str, *, key_version: str | None = None
) -> bool:
    """Constant-time comparison of a presented credential against a stored hash."""
    if not stored_hash:
        return False
    try:
        computed = hash_api_token(settings, raw_token, key_version=key_version)
    except ApiCredentialKeyError:
        # A credential written under a generation this deployment no longer holds. Refusing is the only safe
        # answer: it must not verify under a different generation.
        return False
    return hmac.compare_digest(computed, stored_hash)


def verify_api_token_with_keyring(settings: Settings, raw_token: str, stored_hash: str, key_version: str) -> bool:
    """Verify against the generation recorded on the row.

    This is what the request path uses. A rotation therefore never invalidates a live credential: the old
    generation stays in the keyring until every credential has been re-issued or revoked.
    """
    return verify_api_token(settings, raw_token, stored_hash, key_version=key_version)


# ── Webhook signing secrets ───────────────────────────────────────────────────


def _secret_aad(*, organisation_id: str, endpoint_id: str, key_version: str) -> bytes:
    """Bind a ciphertext to exactly one tenant and one endpoint."""
    return b"|".join(
        (
            _WEBHOOK_SECRET_AAD_DOMAIN,
            organisation_id.encode("utf-8"),
            endpoint_id.encode("utf-8"),
            key_version.encode("utf-8"),
        )
    )


def generate_webhook_secret() -> tuple[str, str]:
    """Generate a signing secret; returns ``(raw_secret, display_prefix)``."""
    raw = f"{WEBHOOK_SECRET_PREFIX}{secrets.token_urlsafe(WEBHOOK_SECRET_ENTROPY_BYTES)}"
    return raw, raw[: len(WEBHOOK_SECRET_PREFIX) + WEBHOOK_SECRET_DISPLAY_CHARS]


def encrypt_webhook_secret(
    settings: Settings, *, organisation_id: str, endpoint_id: str, raw_secret: str
) -> tuple[bytes, bytes, str]:
    """Encrypt a signing secret under the platform keyring; returns ``(ciphertext, nonce, key_version)``."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from app.services.mfa_service import resolve_mfa_encryption_keyring

    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring[active_version]
    nonce = secrets.token_bytes(12)
    aad = _secret_aad(
        organisation_id=organisation_id, endpoint_id=endpoint_id, key_version=active_version
    )
    ciphertext = AESGCM(key_bytes).encrypt(nonce, raw_secret.encode("utf-8"), aad)
    return ciphertext, nonce, active_version


def decrypt_webhook_secret(
    settings: Settings,
    *,
    organisation_id: str,
    endpoint_id: str,
    ciphertext: bytes,
    nonce: bytes,
    key_version: str,
) -> str:
    """Decrypt a signing secret, refusing a ciphertext moved between rows or tenants."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from app.services.mfa_service import (
        MfaSecretIntegrityError,
        resolve_mfa_encryption_keyring,
    )

    _active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring.get(key_version)
    if key_bytes is None:
        raise MfaSecretIntegrityError(
            "Webhook signing secret was encrypted under a key generation this deployment does not hold."
        )
    if len(nonce) != 12:
        raise MfaSecretIntegrityError("Webhook signing secret nonce has an invalid length.")
    aad = _secret_aad(
        organisation_id=organisation_id, endpoint_id=endpoint_id, key_version=key_version
    )
    try:
        plaintext = AESGCM(key_bytes).decrypt(bytes(nonce), bytes(ciphertext), aad)
    except InvalidTag as exc:
        # Either tampered with or copied from another tenant/endpoint row. Both are refusals, and the message
        # deliberately does not distinguish them.
        raise MfaSecretIntegrityError("Webhook signing secret failed AEAD authentication.") from exc
    return plaintext.decode("utf-8")
