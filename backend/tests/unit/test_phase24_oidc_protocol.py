"""Phase 24 — OIDC protocol primitives.

Every test here is a protocol test against real cryptography: real RSA/EC keys, real JWS signatures, real
discovery documents. Nothing mocks the verification logic, because the verification logic *is* the subject.

The attack cases are grouped by the property they violate, and each asserts the **specific refusal reason**, not
merely "it failed". A test that only asserted a non-zero exit would keep passing if the module refused
everything for the wrong reason, so the reason is part of the contract.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from app.identity.oidc import (
    ALLOWED_JWS_ALGORITHMS,
    JwksCache,
    OidcError,
    b64url_decode,
    b64url_encode,
    discovery_url_for,
    generate_pkce_verifier,
    normalize_issuer,
    parse_discovery_document,
    parse_jwks,
    pkce_challenge_for,
    validate_id_token_claims,
    verify_id_token,
    verify_jws,
    verify_pkce,
)
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

ISSUER = "https://idp.example.test"
CLIENT_ID = "tmu-cat-client"
NOW = datetime(2027, 6, 14, 12, 0, tzinfo=UTC)


# ── Fixtures: real keys and a real JWS signer ─────────────────────────────────


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def ec_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _jwks_rsa(key: rsa.RSAPrivateKey, *, kid: str = "k1", alg: str = "RS256") -> dict:
    numbers = key.public_key().public_numbers()
    size = (numbers.n.bit_length() + 7) // 8
    return {
        "keys": [
            {
                "kty": "RSA",
                "kid": kid,
                "use": "sig",
                "alg": alg,
                "n": b64url_encode(numbers.n.to_bytes(size, "big")),
                "e": b64url_encode(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
            }
        ]
    }


def _jwks_ec(key: ec.EllipticCurvePrivateKey, *, kid: str = "e1", crv: str | None = None) -> dict:
    public = key.public_key()
    numbers = public.public_numbers()
    coordinate = (public.curve.key_size + 7) // 8
    curve_name = crv or {256: "P-256", 384: "P-384", 521: "P-521"}[public.curve.key_size]
    return {
        "keys": [
            {
                "kty": "EC",
                "kid": kid,
                "use": "sig",
                "alg": {"P-256": "ES256", "P-384": "ES384", "P-521": "ES512"}[curve_name],
                "crv": curve_name,
                "x": b64url_encode(numbers.x.to_bytes(coordinate, "big")),
                "y": b64url_encode(numbers.y.to_bytes(coordinate, "big")),
            }
        ]
    }


def _claims(**overrides) -> dict:
    base = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": "subject-1",
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
        "iat": int(NOW.timestamp()),
        "nonce": "nonce-1",
        "email": "person@example.test",
        "email_verified": True,
    }
    base.update(overrides)
    return base


def _sign_rs256(key: rsa.RSAPrivateKey, claims: dict, *, kid: str = "k1", alg: str = "RS256", header_extra=None) -> str:
    header = {"alg": alg, "typ": "JWT", "kid": kid}
    if header_extra:
        header.update(header_extra)
    encoded_header = b64url_encode(json.dumps(header).encode())
    encoded_claims = b64url_encode(json.dumps(claims).encode())
    signing_input = f"{encoded_header}.{encoded_claims}".encode()
    if alg.startswith("RS"):
        hash_alg = {"RS256": hashes.SHA256(), "RS384": hashes.SHA384(), "RS512": hashes.SHA512()}[alg]
        signature = key.sign(signing_input, padding.PKCS1v15(), hash_alg)
    elif alg.startswith("PS"):
        hash_alg = {"PS256": hashes.SHA256(), "PS384": hashes.SHA384(), "PS512": hashes.SHA512()}[alg]
        signature = key.sign(
            signing_input,
            padding.PSS(mgf=padding.MGF1(hash_alg), salt_length=hash_alg.digest_size),
            hash_alg,
        )
    else:
        raise AssertionError(alg)
    return f"{encoded_header}.{encoded_claims}.{b64url_encode(signature)}"


def _sign_es256(key: ec.EllipticCurvePrivateKey, claims: dict, *, kid: str = "e1") -> str:
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    header = {"alg": "ES256", "typ": "JWT", "kid": kid}
    encoded_header = b64url_encode(json.dumps(header).encode())
    encoded_claims = b64url_encode(json.dumps(claims).encode())
    signing_input = f"{encoded_header}.{encoded_claims}".encode()
    der = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return f"{encoded_header}.{encoded_claims}.{b64url_encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def _cache(jwks: dict, *, ttl: int = 900, counter: dict | None = None) -> JwksCache:
    def fetcher(_url: str) -> tuple[int, bytes]:
        if counter is not None:
            counter["fetches"] = counter.get("fetches", 0) + 1
        return 200, json.dumps(jwks).encode()

    return JwksCache(fetcher=fetcher, ttl_seconds=ttl)


# ══════════════════════════════════════════════════════════════════════════════
# 1. Algorithm allow-list
# ══════════════════════════════════════════════════════════════════════════════


def test_algorithm_allow_list_contains_no_symmetric_or_none_algorithm():
    """The allow-list is the primary defence, so its *contents* are asserted, not just its behaviour."""
    assert "none" not in ALLOWED_JWS_ALGORITHMS
    assert not any(alg.startswith("HS") for alg in ALLOWED_JWS_ALGORITHMS)
    assert ALLOWED_JWS_ALGORITHMS == frozenset(
        {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
    )


@pytest.mark.parametrize("alg", ["HS256", "HS384", "HS512", "none", "None", "NONE", "RS1", ""])
def test_verify_jws_refuses_algorithms_outside_the_allow_list(rsa_key, alg):
    token = _sign_rs256(rsa_key, _claims())
    header = b64url_encode(json.dumps({"alg": alg, "kid": "k1"}).encode())
    payload = token.split(".")[1]
    forged = f"{header}.{payload}.{token.split('.')[2]}"
    with pytest.raises(OidcError) as excinfo:
        verify_jws(forged, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason in {"algorithm_not_allowed", "signature_invalid"}


def test_verify_jws_refuses_unsigned_token_even_with_a_signature_segment(rsa_key):
    """``alg: none`` with a junk signature must fail on the allow-list, not on the signature length."""
    header = b64url_encode(json.dumps({"alg": "none", "kid": "k1"}).encode())
    payload = b64url_encode(json.dumps(_claims()).encode())
    with pytest.raises(OidcError) as excinfo:
        verify_jws(
            f"{header}.{payload}.{b64url_encode(b'x')}", keys=parse_jwks(_jwks_rsa(rsa_key))
        )
    assert excinfo.value.reason == "algorithm_not_allowed"


def test_verify_jws_refuses_a_two_segment_token(rsa_key):
    token = _sign_rs256(rsa_key, _claims())
    with pytest.raises(OidcError) as excinfo:
        verify_jws(".".join(token.split(".")[:2]), keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "malformed_token"


def test_verify_jws_refuses_an_empty_signature(rsa_key):
    token = _sign_rs256(rsa_key, _claims())
    header, payload, _sig = token.split(".")
    with pytest.raises(OidcError) as excinfo:
        verify_jws(f"{header}.{payload}.", keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "signature_missing"


# ══════════════════════════════════════════════════════════════════════════════
# 2. Signature integrity
# ══════════════════════════════════════════════════════════════════════════════


def test_rs256_and_ps256_and_es256_verify_against_their_own_keys(rsa_key, ec_key):
    """The positive path: each accepted algorithm round-trips against a key that declares it."""
    for alg in ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512"):
        # Each algorithm gets a JWKS whose entry declares *that* algorithm, exactly as a provider publishing
        # one key per algorithm would.
        keys = parse_jwks(_jwks_rsa(rsa_key, alg=alg))
        token = _sign_rs256(rsa_key, _claims(), alg=alg)
        header, claims = verify_jws(token, keys=keys)
        assert header["alg"] == alg and claims["sub"] == "subject-1"
    keys = parse_jwks(_jwks_ec(ec_key))
    token = _sign_es256(ec_key, _claims())
    assert verify_jws(token, keys=keys)[1]["sub"] == "subject-1"


def test_a_tampered_payload_is_refused(rsa_key):
    token = _sign_rs256(rsa_key, _claims())
    header, _payload, signature = token.split(".")
    tampered = b64url_encode(json.dumps(_claims(sub="attacker")).encode())
    with pytest.raises(OidcError) as excinfo:
        verify_jws(f"{header}.{tampered}.{signature}", keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "signature_invalid"


def test_a_token_signed_by_a_different_key_is_refused(rsa_key):
    attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = _sign_rs256(attacker, _claims())
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "signature_invalid"


def test_an_unknown_kid_is_refused(rsa_key):
    token = _sign_rs256(rsa_key, _claims(), kid="not-published")
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "key_not_found"


@pytest.mark.parametrize("forbidden", ["jwk", "jku", "x5u", "x5c"])
def test_header_supplied_key_material_is_ignored_and_refused(rsa_key, forbidden):
    """A token must never nominate its own verification key."""
    token = _sign_rs256(rsa_key, _claims(), header_extra={forbidden: "https://attacker.test/jwks"})
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "header_invalid"


def test_a_critical_header_extension_is_refused(rsa_key):
    token = _sign_rs256(rsa_key, _claims(), header_extra={"crit": ["exp"]})
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "header_invalid"


def test_an_algorithm_mismatch_between_token_and_key_is_refused(rsa_key):
    """A key that declares ``RS256`` must not verify an ``RS384`` token."""
    token = _sign_rs256(rsa_key, _claims(), alg="RS384")
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason == "algorithm_mismatch"


def test_an_ec_token_against_an_rsa_key_is_refused(rsa_key, ec_key):
    token = _sign_es256(ec_key, _claims(), kid="k1")
    with pytest.raises(OidcError) as excinfo:
        verify_jws(token, keys=parse_jwks(_jwks_rsa(rsa_key)))
    assert excinfo.value.reason in {"algorithm_mismatch", "signature_invalid"}


# ══════════════════════════════════════════════════════════════════════════════
# 3. JWKS parsing
# ══════════════════════════════════════════════════════════════════════════════


def test_parse_jwks_skips_non_signature_and_symmetric_keys(rsa_key):
    document = _jwks_rsa(rsa_key)
    document["keys"].append({"kty": "oct", "kid": "shared", "k": b64url_encode(b"secret")})
    document["keys"].append({"kty": "RSA", "kid": "enc", "use": "enc", "n": "AQAB", "e": "AQAB"})
    keys = parse_jwks(document)
    assert set(keys) == {"k1"}


def test_parse_jwks_refuses_a_short_rsa_modulus():
    small = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    with pytest.raises(OidcError) as excinfo:
        parse_jwks(_jwks_rsa(small))
    assert excinfo.value.reason == "jwks_invalid"


def test_parse_jwks_refuses_an_empty_key_set():
    with pytest.raises(OidcError) as excinfo:
        parse_jwks({"keys": [{"kty": "oct", "k": "abc"}]})
    assert excinfo.value.reason == "jwks_invalid"


def test_parse_jwks_refuses_an_ec_key_whose_alg_contradicts_its_curve():
    """A P-384 key declared as ``ES256`` is a misconfiguration that would otherwise surface as a confusing
    signature failure at sign-in time."""
    key = ec.generate_private_key(ec.SECP384R1())
    document = _jwks_ec(key)  # `_jwks_ec` derives `crv: P-384` from the key
    document["keys"][0]["alg"] = "ES256"
    with pytest.raises(OidcError) as excinfo:
        parse_jwks(document)
    assert excinfo.value.reason == "jwks_invalid"


def test_parse_jwks_refuses_a_key_operation_set_without_verify(rsa_key):
    document = _jwks_rsa(rsa_key)
    document["keys"][0]["key_ops"] = ["encrypt"]
    with pytest.raises(OidcError) as excinfo:
        parse_jwks(document)
    assert excinfo.value.reason == "jwks_invalid"


# ══════════════════════════════════════════════════════════════════════════════
# 4. Claim validation
# ══════════════════════════════════════════════════════════════════════════════


def _validate(claims: dict, **kwargs):
    options = {
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "nonce": "nonce-1",
        "now": NOW,
    }
    options.update(kwargs)
    return validate_id_token_claims(claims, **options)


def test_valid_claims_pass_and_are_normalised():
    result = _validate(_claims(email="Person@Example.TEST"))
    assert result["sub"] == "subject-1"
    assert result["email_verified"] is True
    assert result["aud"] == CLIENT_ID


def test_a_trailing_slash_on_the_issuer_is_tolerated_but_nothing_else_is():
    assert _validate(_claims(iss=ISSUER + "/"))["sub"] == "subject-1"
    for wrong in (
        ISSUER.replace("https://", "http://"),
        ISSUER.upper(),
        ISSUER + "/extra",
        "https://idp.example.test:8443",
    ):
        with pytest.raises(OidcError) as excinfo:
            _validate(_claims(iss=wrong))
        assert excinfo.value.reason == "issuer_mismatch"


def test_wrong_audience_is_refused():
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(aud="someone-else"))
    assert excinfo.value.reason == "audience_mismatch"


def test_audience_list_containing_us_is_accepted_only_with_a_matching_azp():
    """OIDC Core 3.1.3.7: with more than one audience, ``azp`` is REQUIRED and must name us."""
    assert _validate(_claims(aud=[CLIENT_ID, "other"], azp=CLIENT_ID))["aud"] == CLIENT_ID
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(aud=[CLIENT_ID, "other"]))
    assert excinfo.value.reason == "audience_mismatch"


def test_multi_audience_token_requires_a_matching_azp():
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(aud=[CLIENT_ID, "other"], azp="other"))
    assert excinfo.value.reason == "audience_mismatch"
    assert _validate(_claims(aud=[CLIENT_ID, "other"], azp=CLIENT_ID))["aud"] == CLIENT_ID


def test_expired_token_is_refused_and_the_skew_window_is_bounded():
    expired = _claims(exp=int((NOW - timedelta(minutes=10)).timestamp()))
    with pytest.raises(OidcError) as excinfo:
        _validate(expired)
    assert excinfo.value.reason == "token_expired"
    # Just inside the default 60s skew is accepted; comfortably outside is not.
    inside = _claims(exp=int((NOW - timedelta(seconds=30)).timestamp()))
    assert _validate(inside)["sub"] == "subject-1"
    outside = _claims(exp=int((NOW - timedelta(seconds=90)).timestamp()))
    with pytest.raises(OidcError):
        _validate(outside)


def test_token_issued_in_the_future_is_refused():
    future = _claims(iat=int((NOW + timedelta(minutes=10)).timestamp()))
    with pytest.raises(OidcError) as excinfo:
        _validate(future)
    assert excinfo.value.reason == "token_not_yet_valid"


def test_a_token_older_than_the_max_age_is_refused_even_when_unexpired():
    stale = _claims(
        iat=int((NOW - timedelta(hours=5)).timestamp()),
        exp=int((NOW + timedelta(hours=5)).timestamp()),
    )
    with pytest.raises(OidcError) as excinfo:
        _validate(stale, max_age_seconds=3600)
    assert excinfo.value.reason == "token_too_old"


def test_nonce_mismatch_and_nonce_absence_are_both_refused():
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(nonce="other"))
    assert excinfo.value.reason == "nonce_mismatch"
    claims = _claims()
    claims.pop("nonce")
    with pytest.raises(OidcError) as excinfo:
        _validate(claims)
    assert excinfo.value.reason == "nonce_missing"


def test_missing_numeric_exp_is_refused():
    claims = _claims()
    claims.pop("exp")
    with pytest.raises(OidcError) as excinfo:
        _validate(claims)
    assert excinfo.value.reason == "claim_invalid"


def test_a_boolean_exp_is_not_accepted_as_a_timestamp():
    """``True`` is an ``int`` in Python; accepting it would compare ``now > 1`` and pass forever."""
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(exp=True))
    assert excinfo.value.reason == "claim_invalid"


@pytest.mark.parametrize(
    "raw,expected",
    [
        (True, True),
        ("true", True),
        ("True", False),
        (False, False),
        ("false", False),
        (1, False),
        ("1", False),
        ("yes", False),
        (None, False),
        ("", False),
    ],
)
def test_email_verified_is_read_strictly(raw, expected):
    """The account-linking policy turns on this value, so lenient truthiness here would be a takeover."""
    assert _validate(_claims(email_verified=raw))["email_verified"] is expected


def test_email_is_normalised_but_the_local_part_case_is_preserved():
    result = _validate(_claims(email="  Alice@Example.COM  "))
    assert result["email"] == "Alice@example.com"


@pytest.mark.parametrize(
    "raw", ["not-an-email", "two@at@example.test", "no-domain@localhost", "", "spaces in@example.test"]
)
def test_an_unusable_email_claim_is_dropped_rather_than_trusted(raw):
    assert "email" not in _validate(_claims(email=raw))


def test_missing_or_empty_subject_is_refused():
    for value in (None, "", "   "):
        claims = _claims(sub=value)
        with pytest.raises(OidcError) as excinfo:
            _validate(claims)
        assert excinfo.value.reason == "claim_invalid"


def test_a_subject_longer_than_255_characters_is_refused():
    with pytest.raises(OidcError) as excinfo:
        _validate(_claims(sub="s" * 256))
    assert excinfo.value.reason == "claim_invalid"


# ══════════════════════════════════════════════════════════════════════════════
# 5. Discovery
# ══════════════════════════════════════════════════════════════════════════════


def _discovery(**overrides) -> dict:
    document = {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks",
        "response_types_supported": ["code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "code_challenge_methods_supported": ["S256"],
    }
    document.update(overrides)
    return document


def test_a_conforming_discovery_document_is_accepted():
    metadata = parse_discovery_document(_discovery(), expected_issuer=ISSUER)
    assert metadata.issuer == ISSUER
    assert metadata.token_endpoint == f"{ISSUER}/token"


def test_discovery_issuer_must_match_exactly():
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(_discovery(issuer="https://other.test"), expected_issuer=ISSUER)
    assert excinfo.value.reason == "issuer_mismatch"


@pytest.mark.parametrize(
    "field", ["authorization_endpoint", "token_endpoint", "jwks_uri"]
)
def test_endpoints_outside_the_issuer_origin_are_refused(field):
    """A provider that advertises an endpoint on another host would receive our client secret."""
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(
            _discovery(**{field: "https://evil.test/steal"}), expected_issuer=ISSUER
        )
    assert excinfo.value.reason == "metadata_invalid"


@pytest.mark.parametrize(
    "value",
    ["http://idp.example.test/token", "//idp.example.test/token", "/token", "https://user:pw@idp.example.test/token"],
)
def test_non_https_or_credentialed_endpoints_are_refused(value):
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(_discovery(token_endpoint=value), expected_issuer=ISSUER)
    assert excinfo.value.reason == "metadata_invalid"


def test_a_provider_without_the_code_response_type_is_refused():
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(
            _discovery(response_types_supported=["token", "id_token"]), expected_issuer=ISSUER
        )
    assert excinfo.value.reason == "metadata_invalid"


def test_a_provider_without_pkce_s256_is_refused():
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(
            _discovery(code_challenge_methods_supported=["plain"]), expected_issuer=ISSUER
        )
    assert excinfo.value.reason == "metadata_invalid"


def test_a_provider_offering_only_symmetric_signing_is_refused():
    with pytest.raises(OidcError) as excinfo:
        parse_discovery_document(
            _discovery(id_token_signing_alg_values_supported=["HS256"]), expected_issuer=ISSUER
        )
    assert excinfo.value.reason == "metadata_invalid"


def test_discovery_url_preserves_an_issuer_path_prefix():
    assert discovery_url_for("https://idp.test/tenant-a/") == (
        "https://idp.test/tenant-a/.well-known/openid-configuration"
    )
    assert discovery_url_for("https://idp.test") == "https://idp.test/.well-known/openid-configuration"


@pytest.mark.parametrize(
    "issuer",
    [
        "",
        "idp.example.test",
        "http://idp.example.test",
        "https://idp.example.test?x=1",
        "https://idp.example.test#frag",
        "https://user:pw@idp.example.test",
        "https://localhost",
        "https://127.0.0.1",
    ],
)
def test_unsafe_issuers_are_refused(issuer):
    with pytest.raises(OidcError):
        normalize_issuer(issuer)


# ══════════════════════════════════════════════════════════════════════════════
# 6. PKCE
# ══════════════════════════════════════════════════════════════════════════════


def test_pkce_verifier_is_rfc7636_compliant_and_challenge_is_s256():
    import hashlib

    verifier = generate_pkce_verifier()
    assert 43 <= len(verifier) <= 128
    challenge = pkce_challenge_for(verifier)
    expected = b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
    assert challenge == expected
    assert verify_pkce(verifier, challenge)
    assert not verify_pkce(generate_pkce_verifier(), challenge)


def test_pkce_verifier_rejects_out_of_alphabet_characters():
    with pytest.raises(OidcError) as excinfo:
        pkce_challenge_for("a" * 42 + "!")
    assert excinfo.value.reason == "pkce_invalid"


def test_pkce_verifier_rejects_short_and_long_values():
    for bad in ("a" * 42, "a" * 129):
        with pytest.raises(OidcError):
            pkce_challenge_for(bad)


def test_distinct_verifiers_are_generated():
    assert len({generate_pkce_verifier() for _ in range(50)}) == 50


# ══════════════════════════════════════════════════════════════════════════════
# 7. JWKS cache: bounded staleness and bounded refresh
# ══════════════════════════════════════════════════════════════════════════════


def test_jwks_cache_reuses_keys_within_its_ttl(rsa_key):
    counter: dict = {}
    clock = {"now": 1000.0}
    cache = JwksCache(
        fetcher=lambda url: (counter.__setitem__("fetches", counter.get("fetches", 0) + 1), (200, json.dumps(_jwks_rsa(rsa_key)).encode()))[1],
        ttl_seconds=60,
        clock=lambda: clock["now"],
    )
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    assert counter["fetches"] == 1
    clock["now"] += 61
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    assert counter["fetches"] == 2


def test_an_unknown_kid_triggers_exactly_one_refetch(rsa_key):
    """Unbounded refresh would make the platform a request amplifier against the provider."""
    counter: dict = {}
    cache = _cache(_jwks_rsa(rsa_key), counter=counter)
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    assert counter["fetches"] == 1
    for _ in range(5):
        # `get_keys` returns the published key set; the *caller* then fails to find the kid. What matters here
        # is the bound: each attempt costs at most one fetch, never an unbounded loop.
        keys = cache.get_keys(f"{ISSUER}/jwks", kid="never-published")
        assert "never-published" not in keys
    # One initial fetch plus exactly one per unknown-kid attempt.
    assert counter["fetches"] == 6


def test_a_rotated_key_is_picked_up_after_the_ttl(rsa_key):
    new_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    state = {"jwks": _jwks_rsa(rsa_key), "now": 1000.0}
    cache = JwksCache(
        fetcher=lambda url: (200, json.dumps(state["jwks"]).encode()),
        ttl_seconds=60,
        clock=lambda: state["now"],
    )
    assert "k1" in cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    state["jwks"] = _jwks_rsa(new_key, kid="k2")
    state["now"] += 61
    assert "k2" in cache.get_keys(f"{ISSUER}/jwks", kid="k2")


def test_a_jwks_outage_during_a_known_kid_request_fails_closed(rsa_key):
    state = {"down": False, "now": 1000.0}

    def fetcher(url: str) -> tuple[int, bytes]:
        if state["down"]:
            return 503, b""
        return 200, json.dumps(_jwks_rsa(rsa_key)).encode()

    cache = JwksCache(fetcher=fetcher, ttl_seconds=60, clock=lambda: state["now"])
    cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    state["now"] += 61
    state["down"] = True
    with pytest.raises(OidcError) as excinfo:
        cache.get_keys(f"{ISSUER}/jwks", kid="k1")
    assert excinfo.value.reason == "jwks_unavailable"


def test_verify_id_token_end_to_end_accepts_a_valid_token_and_refuses_replay(rsa_key):
    cache = _cache(_jwks_rsa(rsa_key))
    token = _sign_rs256(rsa_key, _claims())
    claims = verify_id_token(
        token,
        jwks_cache=cache,
        jwks_uri=f"{ISSUER}/jwks",
        issuer=ISSUER,
        client_id=CLIENT_ID,
        nonce="nonce-1",
        now=NOW,
    )
    assert claims["sub"] == "subject-1"
    with pytest.raises(OidcError) as excinfo:
        verify_id_token(
            token,
            jwks_cache=cache,
            jwks_uri=f"{ISSUER}/jwks",
            issuer=ISSUER,
            client_id=CLIENT_ID,
            nonce="different-nonce",
            now=NOW,
        )
    assert excinfo.value.reason == "nonce_mismatch"


def test_b64url_decode_refuses_non_canonical_input():
    for bad in ("a+b/", "ab==", "a b", "!!!!"):
        with pytest.raises(OidcError):
            b64url_decode(bad)
    assert b64url_decode(b64url_encode(b"\x00\xff")) == b"\x00\xff"


# ═══════════════════════════════════════════════════════════════════════════
# ORIGIN COMPARISON MUST INCLUDE THE PORT
#
# A hostname comparison is not an origin comparison. `https://idp.example.com` and
# `https://idp.example.com:8443` share a host and nothing else: different listener, different TLS
# certificate, frequently a different application. Accepting the second for the first would send a client
# secret and an authorization code to something the operator never configured.
# ═══════════════════════════════════════════════════════════════════════════


class TestOriginComparisonIncludesPort:
    """The origin helpers and the two call sites that depend on them."""

    def test_the_scheme_default_port_is_made_explicit(self) -> None:
        from app.identity.oidc import effective_port
        from urllib.parse import urlsplit

        assert effective_port(urlsplit("https://idp.example.com")) == 443
        assert effective_port(urlsplit("https://idp.example.com:443")) == 443
        assert effective_port(urlsplit("https://idp.example.com:8443")) == 8443
        assert effective_port(urlsplit("http://idp.example.com")) == 80

    def test_a_scheme_default_port_is_the_same_origin(self) -> None:
        from app.identity.oidc import same_origin

        assert same_origin("https://idp.example.com/a", "https://idp.example.com:443/b")
        assert same_origin("https://idp.example.com:443/a", "https://idp.example.com/b")
        # Case in the host is not significant; a path never contributes to an origin.
        assert same_origin("https://IDP.Example.com/x", "https://idp.example.com/y")

    def test_a_different_port_is_a_different_origin(self) -> None:
        from app.identity.oidc import same_origin

        assert not same_origin("https://idp.example.com", "https://idp.example.com:8443")
        assert not same_origin("https://idp.example.com:8443", "https://idp.example.com")
        assert not same_origin("https://idp.example.com:443", "https://idp.example.com:8444")

    def test_a_different_scheme_is_a_different_origin(self) -> None:
        from app.identity.oidc import same_origin

        assert not same_origin("https://idp.example.com", "http://idp.example.com")
        # A scheme-only downgrade at the same host and port must not pass either.
        assert not same_origin("https://idp.example.com:8443", "http://idp.example.com:8443")

    def test_discovery_rejects_an_endpoint_on_a_different_port(self) -> None:
        """The regression the review asked for: the same host at another port is refused."""
        from app.identity.oidc import OidcError, parse_discovery_document

        document = {
            "issuer": "https://idp.example.com",
            "authorization_endpoint": "https://idp.example.com/authorize",
            "token_endpoint": "https://idp.example.com:8443/token",
            "jwks_uri": "https://idp.example.com/jwks",
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        }
        with pytest.raises(OidcError) as excinfo:
            parse_discovery_document(document, expected_issuer="https://idp.example.com")
        assert excinfo.value.reason == "metadata_invalid"
        assert "token_endpoint" in excinfo.value.message
        assert "different origin" in excinfo.value.message

    def test_discovery_accepts_the_configured_origin_with_an_explicit_default_port(self) -> None:
        """`…:443` is the same origin, so a provider that spells it out is not refused."""
        from app.identity.oidc import parse_discovery_document

        document = {
            "issuer": "https://idp.example.com",
            "authorization_endpoint": "https://idp.example.com:443/authorize",
            "token_endpoint": "https://idp.example.com:443/token",
            "jwks_uri": "https://idp.example.com:443/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        }
        metadata = parse_discovery_document(document, expected_issuer="https://idp.example.com")
        assert metadata.token_endpoint == "https://idp.example.com:443/token"

    def test_discovery_rejects_an_endpoint_on_a_different_scheme(self) -> None:
        from app.identity.oidc import OidcError, parse_discovery_document

        document = {
            "issuer": "https://idp.example.com",
            "authorization_endpoint": "https://idp.example.com/authorize",
            "token_endpoint": "http://idp.example.com/token",
            "jwks_uri": "https://idp.example.com/jwks",
            "response_types_supported": ["code"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        }
        with pytest.raises(OidcError):
            parse_discovery_document(document, expected_issuer="https://idp.example.com")

    def test_the_transport_refuses_a_different_port_at_the_same_host(self) -> None:
        """Even a document that somehow reached the transport cannot redirect it to another port."""
        from app.identity.oidc import OidcError
        from app.identity.transport import ProviderTransport

        sent: list[tuple[str, str]] = []

        def sender(method, url, data, headers, timeouts):  # noqa: ANN001, ARG001
            sent.append((method, url))
            return 200, b"{}"

        transport = ProviderTransport(issuer="https://idp.example.com", sender=sender)
        with pytest.raises(OidcError) as excinfo:
            transport.get("https://idp.example.com:8443/jwks", max_bytes=1024)
        assert "origin" in excinfo.value.message
        # Nothing left the process.
        assert sent == []

    def test_the_transport_accepts_the_configured_origin(self) -> None:
        from app.identity.transport import ProviderTransport

        sent: list[tuple[str, str]] = []

        def sender(method, url, data, headers, timeouts):  # noqa: ANN001, ARG001
            sent.append((method, url))
            return 200, b'{"keys": []}'

        transport = ProviderTransport(issuer="https://idp.example.com", sender=sender)
        # Both the bare and the explicit-default-port spellings of the configured origin are the same origin.
        assert transport.get("https://idp.example.com/jwks", max_bytes=1024) == b'{"keys": []}'
        assert transport.get("https://idp.example.com:443/jwks", max_bytes=1024) == b'{"keys": []}'
        assert sent == [
            ("GET", "https://idp.example.com/jwks"),
            ("GET", "https://idp.example.com:443/jwks"),
        ]

    def test_the_transport_binds_to_its_issuers_port(self) -> None:
        """A provider configured on a non-default port keeps that port and refuses the default one."""
        from app.identity.oidc import OidcError
        from app.identity.transport import ProviderTransport

        transport = ProviderTransport(issuer="https://idp.example.com:8443", sender=lambda *a: (200, b"{}"))
        with pytest.raises(OidcError):
            transport.get("https://idp.example.com/jwks", max_bytes=1024)

    def test_a_downgrade_to_http_is_refused_by_the_transport(self) -> None:
        from app.identity.oidc import OidcError
        from app.identity.transport import ProviderTransport

        transport = ProviderTransport(issuer="https://idp.example.com", sender=lambda *a: (200, b"{}"))
        with pytest.raises(OidcError):
            transport.get("http://idp.example.com/jwks", max_bytes=1024)
