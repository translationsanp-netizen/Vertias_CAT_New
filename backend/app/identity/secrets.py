"""Phase 24 — secret handling for identity federation.

Two kinds of secret pass through this module:

1. **A provider's OIDC client secret** — a long-lived shared secret between us and an identity provider,
   stored so that it can be *used* (to exchange an authorization code) but never read back out. It is
   envelope-encrypted with AES-256-GCM under the existing MFA keyring (``TMU_CAT_MFA_ENCRYPTION_KEYS``), with
   an AAD that binds the ciphertext to one tenant and one provider row. A ciphertext copied into another
   provider's row therefore fails authentication instead of decrypting into a usable secret — the difference
   between "a database leak is bad" and "a database leak is a cross-tenant credential swap".

2. **A SCIM provisioning token** — generated once, returned to the administrator exactly once, and stored only
   as a hash. The hash is domain-separated from session-token hashing, so the two credential classes cannot be
   substituted for one another even by an attacker who can write to either table.

Reuse, not reinvention
----------------------
The keyring resolver, the AEAD parameters and the fail-closed hardening rules are the ones
``app.services.mfa_service`` already established and that the platform already operates. This module adds a
*distinct AAD domain* and a *distinct token-hash domain*; it does not add a second key-management story.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import Settings
from app.services.mfa_service import (
    AESGCM_NONCE_BYTES,
    MfaCryptoUnavailableError,
    MfaSecretIntegrityError,
    resolve_mfa_encryption_keyring,
)

#: The prefix makes a leaked provisioning token recognisable in logs and secret scanners, the same way the
#: platform's session tokens are recognisable. It is not secret.
SCIM_TOKEN_PREFIX = "tmucat_scim_"

#: Bytes of entropy in a provisioning token. 32 bytes matches the session-token strength; a provisioning token
#: can create and deactivate users, so it must not be weaker than a login credential.
SCIM_TOKEN_ENTROPY_BYTES = 32

#: Characters of the token retained for display. Enough to distinguish two tokens in a UI, far too few to
#: narrow a brute-force search usefully.
SCIM_TOKEN_DISPLAY_CHARS = 8

_SECRET_AAD_DOMAIN = b"veritascat:phase24:oidc-client-secret:v1"


def _secret_aad(*, organisation_id: str, provider_id: str, key_version: str) -> bytes:
    """AAD binding a client-secret ciphertext to exactly one provider row and key generation."""
    return (
        _SECRET_AAD_DOMAIN
        + b"|org="
        + organisation_id.encode("utf-8")
        + b"|provider="
        + provider_id.encode("utf-8")
        + b"|kv="
        + key_version.encode("utf-8")
    )


def encrypt_client_secret(
    settings: Settings,
    *,
    organisation_id: str,
    provider_id: str,
    raw_secret: str,
) -> tuple[str, bytes, bytes]:
    """Encrypt a provider client secret; returns ``(key_version, nonce, ciphertext)``.

    An empty secret is refused rather than encrypted: a provider configured with ``""`` would fail at the
    token exchange, long after the operator believed the configuration was saved.
    """
    if not isinstance(raw_secret, str) or not raw_secret.strip():
        raise ValueError("OIDC client secret must be a non-empty string.")
    if len(raw_secret) > 4096:
        raise ValueError("OIDC client secret is implausibly long.")
    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring[active_version]
    nonce = secrets.token_bytes(AESGCM_NONCE_BYTES)
    aad = _secret_aad(
        organisation_id=organisation_id, provider_id=provider_id, key_version=active_version
    )
    ciphertext = AESGCM(key_bytes).encrypt(nonce, raw_secret.encode("utf-8"), aad)
    return active_version, nonce, ciphertext


def decrypt_client_secret(
    settings: Settings,
    *,
    organisation_id: str,
    provider_id: str,
    key_version: str,
    nonce: bytes | None,
    ciphertext: bytes | None,
) -> str:
    """Decrypt a provider client secret, or fail closed.

    A missing ciphertext is an error, not an empty secret: it means the provider was saved without one, and a
    silent empty string would produce an opaque provider-side rejection instead of a clear configuration
    fault.
    """
    if not nonce or not ciphertext:
        raise MfaCryptoUnavailableError(
            "This identity provider has no stored client secret; re-enter it to enable SSO."
        )
    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring.get(key_version or "")
    if key_bytes is None:
        raise MfaCryptoUnavailableError(
            "The configured keyring does not contain the identity provider's secret key version."
        )
    if len(nonce) != AESGCM_NONCE_BYTES:
        raise MfaSecretIntegrityError("Identity provider secret nonce has an invalid length.")
    aad = _secret_aad(
        organisation_id=organisation_id, provider_id=provider_id, key_version=key_version
    )
    try:
        plaintext = AESGCM(key_bytes).decrypt(bytes(nonce), bytes(ciphertext), aad)
    except InvalidTag as exc:
        # Either the ciphertext was tampered with or it was copied from another tenant/provider row. Both are
        # refusals, and the message deliberately does not distinguish them.
        raise MfaSecretIntegrityError(
            "Identity provider client secret failed AEAD authentication."
        ) from exc
    del active_version
    return plaintext.decode("utf-8")


def secret_needs_rotation(settings: Settings, *, key_version: str) -> bool:
    """Whether a stored secret is under a superseded key generation (`True` = should be re-encrypted)."""
    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    if key_version not in keyring:
        return True
    return key_version != active_version


# ── SCIM provisioning tokens ───────────────────────────────────────────────────

#: Domain separation for the token hash. Distinct from session-token hashing so the two credential classes can
#: never be substituted for one another.
_SCIM_TOKEN_HASH_DOMAIN = b"veritascat:phase24:scim-token:v1"


def _scim_hash_key(settings: Settings) -> bytes:
    """Derive a dedicated 32-byte hashing key from the platform root secret."""
    root = settings.session_secret.encode("utf-8")
    return hmac.new(root, _SCIM_TOKEN_HASH_DOMAIN, hashlib.sha256).digest()


def hash_scim_token(settings: Settings, raw_token: str) -> str:
    """Return the stored form of a provisioning token: a domain-separated HMAC-SHA256 hex digest."""
    return hmac.new(
        _scim_hash_key(settings), raw_token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def generate_scim_token(settings: Settings) -> tuple[str, str, str]:
    """Generate a provisioning token; returns ``(raw_token, token_hash, display_prefix)``.

    The raw token is returned to the caller and to nobody else — there is no read-back path, by construction:
    the row stores only the hash and the short prefix.
    """
    raw_token = f"{SCIM_TOKEN_PREFIX}{secrets.token_urlsafe(SCIM_TOKEN_ENTROPY_BYTES)}"
    return (
        raw_token,
        hash_scim_token(settings, raw_token),
        raw_token[: len(SCIM_TOKEN_PREFIX) + SCIM_TOKEN_DISPLAY_CHARS],
    )


def is_plausible_scim_token(raw_token: object) -> bool:
    """Cheap structural check before any database work: prefix, length and alphabet.

    Prevents an unauthenticated caller from making us hash arbitrary megabyte strings, and keeps the failure
    path for a malformed token identical (in cost) to a wrong one.
    """
    if not isinstance(raw_token, str):
        return False
    if not raw_token.startswith(SCIM_TOKEN_PREFIX):
        return False
    body = raw_token[len(SCIM_TOKEN_PREFIX) :]
    if not (40 <= len(body) <= 128):
        return False
    return all(ch.isalnum() or ch in "-_" for ch in body)


def verify_scim_token(settings: Settings, raw_token: str, stored_hash: str) -> bool:
    """Constant-time comparison of a presented token against a stored hash."""
    if not stored_hash:
        return False
    return hmac.compare_digest(hash_scim_token(settings, raw_token), stored_hash)
