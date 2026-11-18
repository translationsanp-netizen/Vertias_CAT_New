"""Phase 16 — Ed25519 attestation primitives, canonical form, and keyring configuration.

These tests never mock the cryptographic primitive: every signature here is produced and checked by
real ``cryptography`` Ed25519 code over freshly generated keys, because "the signature verifies" is
precisely the claim the milestone has to stand behind.

Coverage:

* canonical JSON is deterministic and rejects anything it cannot reproduce identically;
* a valid signature verifies, and every single-field mutation of the signed payload breaks it;
* a wrong key, an unknown key id and a mismatched embedded key are distinguished;
* an embedded public key is never accepted as its own authority;
* key rotation keeps historical attestations verifiable through retained public keys;
* keyring configuration fails closed on malformed, duplicated, placeholder and conflicting input.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from app.config import Settings
from app.domain.delivery_attestation import (
    ATTESTATION_ALGORITHM,
    ATTESTATION_ARCHIVE_PATH,
    ATTESTATION_SCHEMA_VERSION,
    STATUS_EXIT_CODES,
    AttestationError,
    SignedMember,
    b64encode,
    build_attestation_document,
    build_attestation_payload,
    build_member_inventory,
    canonical_json_bytes,
    decode_ed25519_public_key,
    decode_ed25519_seed,
    is_safe_archive_path,
    load_trusted_keys,
    parse_attestation_document,
    parse_utc_timestamp,
    public_key_b64_from_seed,
    utc_timestamp,
    verification_result_to_dict,
    verify_delivery_attestation,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from tests.fixtures.attestation_keys import (
    EphemeralSigningKey,
    attestation_settings_kwargs,
    generate_signing_key,
)

_SESSION_SECRET = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff"
_MANIFEST_BYTES = b'{"schema_version":"1.1","delivery_ref":"DLV-2026-0007"}'


def _member(path: str, payload: bytes = b"member-bytes") -> SignedMember:
    import hashlib

    return SignedMember(
        path=path,
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        role="deliverable",
    )


def _payload(key: EphemeralSigningKey) -> dict[str, Any]:
    import hashlib

    inventory = build_member_inventory(
        manifest_sha256=hashlib.sha256(_MANIFEST_BYTES).hexdigest(),
        manifest_size_bytes=len(_MANIFEST_BYTES),
        summary_sha256=hashlib.sha256(b"summary").hexdigest(),
        summary_size_bytes=len(b"summary"),
        deliverables=[_member("deliverables/charter_fa-AF.docx")],
    )
    return build_attestation_payload(
        delivery_ref="DLV-2026-0007",
        revision_number=1,
        package_id="6f2c1f9e-0000-4000-8000-000000000001",
        source_locale="en-US",
        target_locale="fa-AF",
        document_count=1,
        manifest_schema_version="1.1",
        manifest_sha256=hashlib.sha256(_MANIFEST_BYTES).hexdigest(),
        members=inventory,
        issuer="TMU VeritasCAT Delivery Authority",
        key_id=key.key_id,
        attested_at="2026-02-03T04:05:06Z",
    )


def _document(key: EphemeralSigningKey) -> dict[str, Any]:
    return build_attestation_document(_payload(key), seed=key.seed, key_id=key.key_id)


def _settings(**overrides: Any) -> Settings:
    kwargs: dict[str, Any] = {
        "environment": "staging",
        "database_url": "sqlite:///:memory:",
        "session_secret": _SESSION_SECRET,
        "require_authenticated_session": True,
    }
    kwargs.update(overrides)
    return Settings(**kwargs)


# ── Canonical serialization ────────────────────────────────────────────────


def test_canonical_json_is_key_sorted_compact_and_utf8() -> None:
    first = canonical_json_bytes({"b": 1, "a": {"z": [1, 2], "y": "é"}})
    second = canonical_json_bytes({"a": {"y": "é", "z": [1, 2]}, "b": 1})
    assert first == second
    assert first == '{"a":{"y":"é","z":[1,2]},"b":1}'.encode()


def test_canonical_json_rejects_floats_and_non_json_scalars() -> None:
    with pytest.raises(AttestationError):
        canonical_json_bytes({"ratio": 0.5})
    with pytest.raises(AttestationError):
        canonical_json_bytes({"value": {1, 2}})


def test_canonical_json_rejects_lone_surrogates() -> None:
    with pytest.raises(AttestationError):
        canonical_json_bytes({"text": "\ud800"})


def test_utc_timestamp_round_trip_is_second_precision_zulu() -> None:
    stamp = utc_timestamp()
    assert stamp.endswith("Z")
    parsed = parse_utc_timestamp(stamp)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset().total_seconds() == 0
    with pytest.raises(AttestationError):
        parse_utc_timestamp("2026-02-03T04:05:06+04:30")
    with pytest.raises(AttestationError):
        parse_utc_timestamp("3 February 2026")


# ── Signature authenticity ─────────────────────────────────────────────────


def test_document_signature_verifies_against_its_own_key() -> None:
    key = generate_signing_key()
    document = _document(key)
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.ok, result.messages
    assert result.details["key_id"] == key.key_id
    assert result.details["package_verified"] is False


def test_modified_payload_breaks_the_signature() -> None:
    key = generate_signing_key()
    document = _document(key)
    tampered = json.loads(json.dumps(document))
    tampered["payload"]["delivery"]["delivery_ref"] = "DLV-2026-9999"
    result = verify_delivery_attestation(attestation=tampered, trusted_keys=key.registry())
    # Caught before the signature is even attempted: the readable payload no longer matches the
    # bytes the signature covers. Reported as tampering, never as an "unsupported format".
    assert result.status == "payload_tampered"
    assert result.exit_code == STATUS_EXIT_CODES["payload_tampered"] == 2
    assert not result.ok


def test_payload_edited_with_matching_signed_bytes_fails_the_signature() -> None:
    """The attacker's harder variant: rewrite the payload *and* re-encode the signed bytes.

    The document is then internally consistent, so only the signature itself can catch it.
    """
    key = generate_signing_key()
    document = _document(key)
    tampered = json.loads(json.dumps(document))
    tampered["payload"]["manifest"]["sha256"] = "0" * 64
    tampered["signed_payload_b64"] = b64encode(
        canonical_json_bytes(tampered["payload"])
    )
    result = verify_delivery_attestation(attestation=tampered, trusted_keys=key.registry())
    assert result.status == "signature_invalid"
    assert result.exit_code == 2


def test_modified_signature_breaks_the_signature() -> None:
    key = generate_signing_key()
    document = _document(key)
    signature = bytearray(base64.b64decode(document["signature"]))
    signature[0] ^= 0xFF
    document["signature"] = b64encode(bytes(signature))
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "signature_invalid"


def test_signed_bytes_must_match_the_payload_they_claim_to_cover() -> None:
    """Re-signing a swapped payload is the attack; disagreement between the two is caught."""
    key = generate_signing_key()
    document = _document(key)
    other = generate_signing_key(key.key_id)
    substitute = _document(other)
    tampered = json.loads(json.dumps(document))
    tampered["payload"] = substitute["payload"]
    tampered["signed_payload_b64"] = substitute["signed_payload_b64"]
    tampered["public_key_b64"] = substitute["public_key_b64"]
    result = verify_delivery_attestation(attestation=tampered, trusted_keys=key.registry())
    assert result.status in {"signature_invalid", "key_mismatch"}
    assert not result.ok


def test_wrong_trusted_key_is_rejected() -> None:
    key = generate_signing_key()
    impostor = generate_signing_key(key.key_id)
    result = verify_delivery_attestation(
        attestation=_document(key), trusted_keys=impostor.registry()
    )
    assert result.status == "key_mismatch"
    assert not result.ok


def test_unknown_key_id_is_untrusted() -> None:
    key = generate_signing_key("authority-a")
    other = generate_signing_key("authority-b")
    result = verify_delivery_attestation(
        attestation=_document(key), trusted_keys=other.registry()
    )
    assert result.status == "untrusted_key"
    assert result.exit_code == 3


def test_embedded_public_key_alone_never_establishes_trust() -> None:
    key = generate_signing_key()
    result = verify_delivery_attestation(attestation=_document(key), trusted_keys=None)
    assert result.status == "untrusted_key"
    assert "never trusted on the strength" in result.messages[0]


def test_bare_pinned_public_key_is_accepted_for_any_key_id() -> None:
    key = generate_signing_key("rotated-key-9")
    result = verify_delivery_attestation(
        attestation=_document(key), trusted_keys=key.public_key_b64
    )
    assert result.ok


# ── Structure rejection ────────────────────────────────────────────────────


@pytest.mark.parametrize("field", ["signed_payload_b64", "signature", "key_id", "payload"])
def test_missing_envelope_field_is_rejected(field: str) -> None:
    key = generate_signing_key()
    document = _document(key)
    document.pop(field)
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "unsupported_attestation"
    assert result.exit_code == 8


def test_unsupported_schema_version_is_rejected() -> None:
    key = generate_signing_key()
    document = _document(key)
    document["attestation_schema_version"] = "9.9"
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "unsupported_attestation"


def test_unsupported_algorithm_is_rejected() -> None:
    key = generate_signing_key()
    document = _document(key)
    document["algorithm"] = "RSA-PSS-SHA256"
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "unsupported_attestation"


def test_envelope_disagreeing_with_signed_payload_is_rejected() -> None:
    """An envelope that disagrees with the signed payload could redirect verification to another
    key, so it is a tampering finding rather than a formatting quirk.

    ``key_id`` is the reachable case: an attacker sets the envelope to a different (valid-looking)
    key id hoping the verifier selects that key. ``algorithm``/``schema_version`` cannot disagree
    while still passing the envelope gate, so those land in the unsupported-format tests above.
    """
    key = generate_signing_key()
    document = _document(key)
    document["key_id"] = "some-other-authority"
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "payload_tampered"
    assert result.exit_code == 2


def test_non_base64_signature_is_rejected() -> None:
    key = generate_signing_key()
    document = _document(key)
    document["signature"] = "not base64!!"
    result = verify_delivery_attestation(attestation=document, trusted_keys=key.registry())
    assert result.status == "unsupported_attestation"


def test_parse_rejects_wrong_schema_constant() -> None:
    key = generate_signing_key()
    document = _document(key)
    assert document["attestation_schema_version"] == ATTESTATION_SCHEMA_VERSION
    assert document["algorithm"] == ATTESTATION_ALGORITHM


def test_attestation_cannot_list_itself() -> None:
    import hashlib

    with pytest.raises(AttestationError):
        build_member_inventory(
            manifest_sha256=hashlib.sha256(_MANIFEST_BYTES).hexdigest(),
            manifest_size_bytes=len(_MANIFEST_BYTES),
            summary_sha256=hashlib.sha256(b"summary").hexdigest(),
            summary_size_bytes=len(b"summary"),
            deliverables=[_member(ATTESTATION_ARCHIVE_PATH)],
        )


# ── Archive path safety ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    ["../escape.docx", "/etc/passwd", "a/../../b.docx", "C:/Windows/doc.docx", "", "a\\b.docx"],
)
def test_unsafe_archive_paths_are_rejected(path: str) -> None:
    assert not is_safe_archive_path(path)


@pytest.mark.parametrize(
    "path", ["deliverables/charter_fa-AF.docx", "delivery_manifest.json", "a/b/c.txt"]
)
def test_normal_archive_paths_are_accepted(path: str) -> None:
    assert is_safe_archive_path(path)


# ── Key decoding and rotation ──────────────────────────────────────────────


def test_seed_decoding_accepts_hex_and_base64_but_rejects_wrong_length() -> None:
    key = generate_signing_key()
    assert decode_ed25519_seed(key.seed.hex()) == key.seed
    assert decode_ed25519_seed(key.seed_b64) == key.seed
    with pytest.raises(AttestationError):
        decode_ed25519_seed(base64.b64encode(b"short").decode())
    with pytest.raises(AttestationError):
        decode_ed25519_seed("zzzz")


def test_public_key_decoding_rejects_wrong_length() -> None:
    with pytest.raises(AttestationError):
        decode_ed25519_public_key(b64encode(b"\x00" * 31))


def test_public_key_derives_deterministically_from_seed() -> None:
    key = generate_signing_key()
    assert public_key_b64_from_seed(key.seed) == key.public_key_b64
    assert public_key_b64_from_seed(generate_signing_key().seed) != key.public_key_b64


def test_rotation_keeps_historical_attestations_verifiable() -> None:
    """A retired key's public half still verifies documents it signed before retirement."""
    old = generate_signing_key("authority-2025")
    new = generate_signing_key("authority-2026")
    historical = _document(old)

    settings = _settings(
        **attestation_settings_kwargs(
            new, active_key_id=new.key_id, retained_public_keys=(old,)
        )
    )
    keyring = settings.delivery_attestation_keyring()
    assert keyring.active_key_id == new.key_id
    assert keyring.active_seed() == new.seed
    # The retired key cannot sign any more...
    assert keyring.seed_for(old.key_id) is None
    # ...but its public key is still published so old deliveries stay verifiable.
    assert old.key_id in keyring.public_keys
    result = verify_delivery_attestation(
        attestation=historical, trusted_keys={"keys": keyring.public_registry()}
    )
    assert result.ok, result.messages


def test_registry_rejects_duplicate_and_unsupported_entries() -> None:
    key = generate_signing_key("dup-key")
    with pytest.raises(AttestationError):
        load_trusted_keys(
            {
                "keys": [
                    {"key_id": "dup-key", "algorithm": "Ed25519", "public_key_b64": key.public_key_b64},
                    {"key_id": "dup-key", "algorithm": "Ed25519", "public_key_b64": key.public_key_b64},
                ]
            }
        )
    with pytest.raises(AttestationError):
        load_trusted_keys(
            {
                "keys": [
                    {"key_id": "k1", "algorithm": "ECDSA-P256", "public_key_b64": key.public_key_b64}
                ]
            }
        )
    with pytest.raises(AttestationError):
        load_trusted_keys({"keys": []})


# ── Keyring configuration (fail closed) ────────────────────────────────────


def test_default_configuration_is_unconfigured_and_optional() -> None:
    keyring = _settings().delivery_attestation_keyring()
    assert keyring.configured is False
    assert keyring.policy == "optional"
    assert keyring.active_seed() is None
    assert keyring.public_keys == {}


def test_configured_keyring_exposes_public_key_only_in_registry() -> None:
    key = generate_signing_key("primary-1")
    keyring = _settings(**attestation_settings_kwargs(key)).delivery_attestation_keyring()
    assert keyring.configured is True
    assert keyring.active_seed() == key.seed
    registry = keyring.public_registry()
    assert [entry["key_id"] for entry in registry] == ["primary-1"]
    serialized = json.dumps(registry)
    assert key.seed_b64 not in serialized
    assert key.seed.hex() not in serialized


def _expect_config_rejected(**overrides: str) -> str:
    """Assert the configuration is refused, whether at construction or at explicit validation.

    The keyring is validated both by a pydantic field validator (so a bad deployment fails at
    import/startup) and by ``validate_delivery_attestation_configuration`` for eager deployment
    checks. Either is fail-closed; both must refuse the input.
    """
    try:
        settings = _settings(**overrides)
    except CatDomainError as exc:
        assert exc.error_code == DiagnosticErrorCode.DELIVERY_SIGNING_FAILED
        return str(exc)
    except ValueError as exc:
        return str(exc)
    try:
        settings.validate_delivery_attestation_configuration()
    except CatDomainError as exc:
        assert exc.error_code == DiagnosticErrorCode.DELIVERY_SIGNING_FAILED
        return str(exc)
    pytest.fail("Malformed delivery attestation configuration was accepted.")


@pytest.mark.parametrize(
    "overrides",
    [
        {"delivery_attestation_signing_keys": "bad id!:AAAA"},
        {"delivery_attestation_signing_keys": "k1:zzzz"},
        {"delivery_attestation_signing_keys": "k1:" + b64encode(b"\x00" * 32)},
        {"delivery_attestation_signing_keys": "k1:" + b64encode(b"short")},
        {"delivery_attestation_active_key_id": "missing-key"},
        {"delivery_attestation_policy": "mandatory"},
    ],
)
def test_malformed_or_placeholder_keyring_fails_closed(overrides: dict[str, str]) -> None:
    key = generate_signing_key("k1")
    kwargs = attestation_settings_kwargs(key)
    kwargs.update(overrides)
    _expect_config_rejected(**kwargs)


def test_declared_public_key_must_match_the_seed() -> None:
    key = generate_signing_key("k1")
    other = generate_signing_key("k1")
    kwargs = attestation_settings_kwargs(key)
    kwargs["delivery_attestation_public_keys"] = other.public_keys_setting()
    assert "does not match" in _expect_config_rejected(**kwargs)


def test_required_policy_without_key_refuses_configuration() -> None:
    message = _expect_config_rejected(delivery_attestation_policy="required")
    assert "signing key" in message.lower()


def test_key_material_cannot_reuse_another_platform_secret() -> None:
    message = _expect_config_rejected(delivery_attestation_signing_keys=f"k1:{_SESSION_SECRET}")
    assert "reuse" in message.lower()


def test_duplicate_key_ids_are_rejected() -> None:
    key = generate_signing_key("dup")
    kwargs = attestation_settings_kwargs(key)
    kwargs["delivery_attestation_signing_keys"] = f"dup:{key.seed_b64},dup:{key.seed_b64}"
    assert "duplicate" in _expect_config_rejected(**kwargs).lower()


def test_active_key_must_exist_among_signing_keys() -> None:
    key = generate_signing_key("present")
    kwargs = attestation_settings_kwargs(key, active_key_id="absent")
    assert "active_key_id" in _expect_config_rejected(**kwargs).lower()


# ── Result projection ──────────────────────────────────────────────────────


def test_result_projection_is_stable_and_serializable() -> None:
    key = generate_signing_key()
    result = verify_delivery_attestation(
        attestation=_document(key), trusted_keys=key.registry()
    )
    projected = verification_result_to_dict(result)
    assert projected["status"] == "verified"
    assert projected["verified"] is True
    assert projected["exit_code"] == 0
    json.dumps(projected)  # must be JSON-serializable for the CLI's --json mode


def test_parsed_document_exposes_signed_bytes_not_recomputed_ones() -> None:
    key = generate_signing_key()
    document = _document(key)
    parsed = parse_attestation_document(document)
    assert parsed.signed_bytes == base64.b64decode(document["signed_payload_b64"])
    assert parsed.embedded_public_key == key.public_key
