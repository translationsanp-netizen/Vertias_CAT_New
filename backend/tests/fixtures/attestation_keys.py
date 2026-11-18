"""Ephemeral Ed25519 key material for Phase 16 tests.

Every helper here derives a **fresh** key pair at call time. Nothing is committed, nothing is
reused between runs, and no fixed seed appears anywhere in the repository: a test suite that
shipped a constant private key would be exactly the "permanent secret in fixtures" the milestone
forbids, and it would normalise copying one into production.
"""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass

from app.domain.delivery_attestation import (
    b64encode,
    public_key_b64_from_seed,
)


@dataclass(frozen=True)
class EphemeralSigningKey:
    """One generated authority key: seed (private), raw public key, and the configured text forms."""

    key_id: str
    seed: bytes
    public_key: bytes

    @property
    def seed_hex(self) -> str:
        return self.seed.hex()

    @property
    def seed_b64(self) -> str:
        return b64encode(self.seed)

    @property
    def public_key_b64(self) -> str:
        return b64encode(self.public_key)

    def signing_keys_setting(self) -> str:
        """Value for ``TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS``."""
        return f"{self.key_id}:{self.seed_b64}"

    def public_keys_setting(self) -> str:
        """Value for ``TMU_CAT_DELIVERY_ATTESTATION_PUBLIC_KEYS``."""
        return f"{self.key_id}:{self.public_key_b64}"

    def registry(self) -> dict[str, object]:
        """Trusted-key registry document accepted by the standalone verifier."""
        return {
            "keys": [
                {
                    "key_id": self.key_id,
                    "algorithm": "Ed25519",
                    "public_key_b64": self.public_key_b64,
                }
            ]
        }


def generate_signing_key(key_id: str = "test-authority-1") -> EphemeralSigningKey:
    """Generate an Ed25519 key pair with a cryptographically secure random seed."""
    seed = secrets.token_bytes(32)
    public = base64.b64decode(public_key_b64_from_seed(seed))
    return EphemeralSigningKey(key_id=key_id, seed=seed, public_key=public)


def attestation_settings_kwargs(
    *keys: EphemeralSigningKey,
    active_key_id: str | None = None,
    retained_public_keys: tuple[EphemeralSigningKey, ...] = (),
    policy: str = "optional",
    issuer: str = "TMU VeritasCAT Delivery Authority",
) -> dict[str, str]:
    """Build the Settings kwargs that configure the keyring.

    ``retained_public_keys`` models a rotation: the private seed is gone, only the public key
    remains so historical attestations still verify.
    """
    active = active_key_id or (keys[0].key_id if keys else "")
    return {
        "delivery_attestation_signing_keys": ",".join(key.signing_keys_setting() for key in keys),
        "delivery_attestation_active_key_id": active if keys else "",
        "delivery_attestation_public_keys": ",".join(
            key.public_keys_setting() for key in retained_public_keys
        ),
        "delivery_attestation_policy": policy,
        "delivery_attestation_issuer": issuer,
    }


__all__ = [
    "EphemeralSigningKey",
    "attestation_settings_kwargs",
    "generate_signing_key",
]
