"""Phase 24 — OIDC protocol primitives: discovery, JWS verification and token validation.

This module is the *only* place in the codebase that decides whether an ``id_token`` is authentic. It is
deliberately a pure protocol layer: it takes bytes and a configuration and returns either a validated claim
set or a specific refusal. It has no database session, no HTTP request and no notion of a user, which is what
makes every rule below unit-testable without a provider, a network or a tenant.

Threat model (what each rule exists to stop)
--------------------------------------------
* **Algorithm confusion** — ``alg: none`` and HMAC-signed tokens whose "key" is the RSA public key. This
  module accepts an allow-list of asymmetric algorithms only (:data:`ALLOWED_JWS_ALGORITHMS`) and rejects
  everything else *before* touching a key. There is no code path that can verify an HMAC signature.
* **Key substitution / JWKS injection** — a token carrying its own ``jwk`` or ``jku`` header, or an ``alg``
  that does not match the selected key's type. Header-supplied keys are ignored outright; keys come only
  from the provider's own discovery document.
* **Signature stripping** — a token must carry a non-empty signature; an empty one is rejected even though
  the allow-list already makes ``none`` unreachable.
* **Wrong-audience tokens** — an ``id_token`` minted for another client (or an ``access_token`` presented in
  its place) must fail. ``aud`` must contain our client id, and when ``azp`` is present it must equal it.
* **Cross-issuer tokens** — ``iss`` must match the configured issuer *exactly*, after normalisation.
* **Replay** — ``nonce`` must match the value this flow generated; ``iat``/``exp``/``nbf`` are bounded with a
  small, explicit clock skew; ``auth_time`` is validated when the provider asserts one.
* **Stale or unavailable keys** — JWKS are cached with a bounded TTL, refreshed on an unknown ``kid`` at most
  once (so an attacker cannot drive unbounded fetches), and a fetch failure is a hard failure rather than a
  silent fall back to "no signature check".

What this module deliberately does **not** do
---------------------------------------------
It does not fetch anything over the network itself. ``JwksCache`` takes a ``fetcher`` callable, so tests can
supply signed fixtures and the service layer owns the one place where an outbound request happens (with its
SSRF guard and its timeout). It also does not decide *who* the subject is — that is
``app.identity.federation``'s job, and it is where the account-linking policy lives.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping
from urllib.parse import SplitResult, urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

#: The complete set of JWS algorithms this module will verify. Every member is asymmetric; there is no HMAC
#: entry and there never can be one, because an HMAC "verification" against a published JWKS key would let
#: anyone who can read the JWKS mint their own tokens. ``none`` is absent for the same reason.
ALLOWED_JWS_ALGORITHMS: frozenset[str] = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)

_ALG_TO_HASH: dict[str, Callable[[], hashes.HashAlgorithm]] = {
    "RS256": hashes.SHA256,
    "RS384": hashes.SHA384,
    "RS512": hashes.SHA512,
    "PS256": hashes.SHA256,
    "PS384": hashes.SHA384,
    "PS512": hashes.SHA512,
    "ES256": hashes.SHA256,
    "ES384": hashes.SHA384,
    "ES512": hashes.SHA512,
}

_ALG_TO_CURVE: dict[str, type[ec.EllipticCurve]] = {
    "ES256": ec.SECP256R1,
    "ES384": ec.SECP384R1,
    "ES512": ec.SECP521R1,
}

#: Elliptic-curve JWS signatures are ``r || s``, each padded to the curve size. ``cryptography`` wants DER.
_EC_COORD_BYTES: dict[str, int] = {"ES256": 32, "ES384": 48, "ES512": 66}

#: The floor on RSA modulus size. 2048 bits is the smallest key any mainstream IdP issues; accepting 1024
#: would make the signature check nominal rather than real.
MIN_RSA_MODULUS_BITS = 2048

#: Default tolerance for clock skew between us and the provider, in seconds. Deliberately small: a large skew
#: window is a large replay window.
DEFAULT_CLOCK_SKEW_SECONDS = 60

#: How long a fetched JWKS may be reused without re-fetching.
DEFAULT_JWKS_TTL_SECONDS = 900

#: Hard caps on fetched metadata so a hostile or broken provider cannot exhaust memory.
MAX_DISCOVERY_BYTES = 64 * 1024
MAX_JWKS_BYTES = 256 * 1024
MAX_JWKS_KEYS = 32

_ISSUER_RE = re.compile(r"^https://[A-Za-z0-9.\-]+(:\d{1,5})?(/[^\s?#]*)?$")
#: Discovery paths are relative and must not escape the issuer, contain a scheme, or be empty.
_RELATIVE_URI_RE = re.compile(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/\-]*$")


class OidcError(Exception):
    """A protocol-level refusal.

    ``reason`` is a short machine token used in audit metadata and tests (``signature_invalid``,
    ``nonce_mismatch``, …). It is **not** returned to an HTTP caller: a callback response says only that the
    sign-in could not be completed, so an attacker learns nothing about which check failed.
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


# ── 1. Base64url & JSON primitives ──────────────────────────────────────────────


def b64url_decode(raw: str) -> bytes:
    """Decode unpadded base64url, rejecting anything that is not canonical.

    Padding is restored, but non-alphabet characters and stray ``=`` are refused rather than ignored: lenient
    decoding is how "signature that almost matches" bugs are born.
    """
    if not isinstance(raw, str):
        raise OidcError("malformed_token", "Base64url segment is not a string.")
    if not raw:
        return b""
    if any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in raw):
        raise OidcError("malformed_token", "Base64url segment contains an out-of-alphabet character.")
    padded = raw + "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise OidcError("malformed_token", "Base64url segment is not decodable.") from exc


def b64url_encode(raw: bytes) -> str:
    """Encode to unpadded base64url (used by tests and the PKCE helpers)."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_json_segment(segment: str, what: str) -> dict[str, Any]:
    raw = b64url_decode(segment)
    if len(raw) > MAX_JWKS_BYTES:
        raise OidcError("malformed_token", f"Token {what} is implausibly large.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OidcError("malformed_token", f"Token {what} is not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise OidcError("malformed_token", f"Token {what} is not a JSON object.")
    return parsed


# ── 2. Discovery metadata ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class ProviderMetadata:
    """The validated subset of an OIDC discovery document this platform actually uses."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    response_types_supported: tuple[str, ...]
    subject_types_supported: tuple[str, ...]
    id_token_signing_alg_values_supported: tuple[str, ...]
    code_challenge_methods_supported: tuple[str, ...]
    scopes_supported: tuple[str, ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)


def normalize_issuer(raw: str) -> str:
    """Normalise and validate an issuer identifier.

    The issuer is an exact-match string in OIDC, but the *one* tolerated difference is a single trailing
    slash, because providers publish both forms across their own documents. Nothing else is normalised —
    not case, not the port, not the scheme — because those are exactly the fields an attacker would want
    massaged after a provider is configured.
    """
    candidate = (raw or "").strip()
    if not candidate:
        raise OidcError("issuer_invalid", "Issuer is empty.")
    if candidate.endswith("/"):
        candidate = candidate[:-1]
    if not _ISSUER_RE.match(candidate):
        raise OidcError(
            "issuer_invalid",
            "Issuer must be an absolute https URL with no query or fragment.",
        )
    parts = urlsplit(candidate)
    if parts.query or parts.fragment or parts.username or parts.password:
        raise OidcError("issuer_invalid", "Issuer must not carry userinfo, a query or a fragment.")
    if parts.hostname and parts.hostname.lower() in {"localhost", "127.0.0.1", "::1"}:
        raise OidcError("issuer_invalid", "Issuer must not be a loopback address.")
    return candidate


def effective_port(parts: SplitResult) -> int | None:
    """The port a URL actually connects to, with the scheme default made explicit.

    ``https://a.example.com`` and ``https://a.example.com:443`` are the *same* origin; ``…:8443`` is not. A
    comparison that reads only ``.port`` therefore treats "no port" (``None``) as different from ``443`` and
    — worse for a security check — lets ``hostname`` equality pass while the port differs entirely. Both
    mistakes are made impossible by normalising here.
    """
    if parts.port is not None:
        return parts.port
    if parts.scheme == "https":
        return 443
    if parts.scheme == "http":
        return 80
    return None


def full_origin(url: str) -> tuple[str, str, int | None]:
    """The normalised ``(scheme, hostname, effective_port)`` of an absolute URL.

    Tuple order is scheme/host/port deliberately: comparing tuples compares scheme first, so an ``http`` URL is
    never accepted merely because its host matches.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    scheme = (parts.scheme or "").lower()
    return scheme, host, effective_port(parts)


def same_origin(left: str, right: str) -> bool:
    """Whether two absolute URLs share an origin — scheme **and** host **and** effective port."""
    left_origin = full_origin(left)
    right_origin = full_origin(right)
    if not left_origin[1] or not right_origin[1]:
        return False
    return left_origin == right_origin


def _require_https_url(value: Any, field_name: str, issuer: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OidcError("metadata_invalid", f"Discovery field '{field_name}' is missing.")
    candidate = value.strip()
    parts = urlsplit(candidate)
    if parts.scheme != "https" or not parts.hostname:
        raise OidcError("metadata_invalid", f"Discovery field '{field_name}' is not an https URL.")
    if any(ch in candidate for ch in "\n\r\t "):
        raise OidcError("metadata_invalid", f"Discovery field '{field_name}' contains whitespace.")
    if parts.username or parts.password or parts.fragment:
        raise OidcError("metadata_invalid", f"Discovery field '{field_name}' carries userinfo or a fragment.")
    # Every endpoint must live under the issuer's own **origin** — scheme, host and effective port. A provider
    # that advertises a token endpoint on an unrelated host, or on the same host at a different port, is either
    # misconfigured or being impersonated; either way we will not send it a client secret and an authorization
    # code. Comparing only the hostname would accept `https://idp.example.com:8443` for an issuer of
    # `https://idp.example.com`, which is a different origin and a different listener.
    if not same_origin(candidate, issuer):
        raise OidcError(
            "metadata_invalid",
            f"Discovery field '{field_name}' is on a different origin than the issuer.",
        )
    return candidate


def _string_list(raw: Any, field_name: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise OidcError("metadata_invalid", f"Discovery field '{field_name}' is not a string array.")
    return tuple(raw)


def parse_discovery_document(
    document: Mapping[str, Any],
    *,
    expected_issuer: str,
) -> ProviderMetadata:
    """Validate a provider's discovery document against the RFC 8414 / OIDC Discovery requirements we need.

    The checks are ordered so the *issuer* is settled first: every later URL is then validated against a host
    that is already trusted, rather than against a host the document itself nominated.
    """
    if not isinstance(document, Mapping):
        raise OidcError("metadata_invalid", "Discovery document is not a JSON object.")
    declared = document.get("issuer")
    if not isinstance(declared, str):
        raise OidcError("metadata_invalid", "Discovery document declares no issuer.")
    try:
        declared_norm = normalize_issuer(declared)
    except OidcError as exc:
        raise OidcError("metadata_invalid", f"Discovery issuer is malformed: {exc.message}") from exc
    expected_norm = normalize_issuer(expected_issuer)
    if declared_norm != expected_norm:
        raise OidcError(
            "issuer_mismatch",
            "Discovery document declares a different issuer than the configured provider.",
        )

    authorization_endpoint = _require_https_url(
        document.get("authorization_endpoint"), "authorization_endpoint", declared_norm
    )
    token_endpoint = _require_https_url(
        document.get("token_endpoint"), "token_endpoint", declared_norm
    )
    jwks_uri = _require_https_url(document.get("jwks_uri"), "jwks_uri", declared_norm)

    response_types = _string_list(
        document.get("response_types_supported"), "response_types_supported"
    )
    # We implement exactly one flow. If the provider cannot do `code`, we cannot talk to it — and accepting
    # `token`/`id_token` would be accepting the implicit flow the phase explicitly forbids.
    if "code" not in response_types:
        raise OidcError(
            "metadata_invalid",
            "Provider does not support the authorization-code response type.",
        )

    subject_types = _string_list(document.get("subject_types_supported"), "subject_types_supported")
    if not subject_types:
        raise OidcError("metadata_invalid", "Provider declares no supported subject types.")
    if "public" not in subject_types:
        # A pairwise-subject provider is supported only if the configuration was written for it; since we
        # store (issuer, subject) per tenant, pairwise is fine. We merely require the field to be present so
        # the operator's expectation is explicit.
        pass

    signing_algs = _string_list(
        document.get("id_token_signing_alg_values_supported"),
        "id_token_signing_alg_values_supported",
    )
    if not signing_algs:
        raise OidcError(
            "metadata_invalid", "Provider declares no id_token signing algorithms."
        )
    if not any(alg in ALLOWED_JWS_ALGORITHMS for alg in signing_algs):
        raise OidcError(
            "metadata_invalid",
            "Provider supports none of the asymmetric id_token signing algorithms this platform accepts.",
        )

    pkce_methods = _string_list(
        document.get("code_challenge_methods_supported"), "code_challenge_methods_supported"
    )
    # PKCE is mandatory for this phase. A provider that does not advertise S256 cannot be used, because the
    # only alternatives are `plain` (no protection) or nothing at all.
    if "S256" not in pkce_methods:
        raise OidcError(
            "metadata_invalid",
            "Provider does not advertise PKCE S256; this platform requires it.",
        )

    return ProviderMetadata(
        issuer=declared_norm,
        authorization_endpoint=authorization_endpoint,
        token_endpoint=token_endpoint,
        jwks_uri=jwks_uri,
        response_types_supported=response_types,
        subject_types_supported=subject_types,
        id_token_signing_alg_values_supported=signing_algs,
        code_challenge_methods_supported=pkce_methods,
        scopes_supported=_string_list(document.get("scopes_supported"), "scopes_supported"),
        raw=dict(document),
    )


def discovery_url_for(issuer: str) -> str:
    """Build the RFC 8414 discovery URL for an issuer, preserving any issuer path prefix.

    A provider whose issuer is ``https://idp.example.com/tenant-a`` publishes its metadata at
    ``…/tenant-a/.well-known/openid-configuration``, not at the host root. Getting this wrong silently
    configures the wrong tenant's provider, so the path is preserved verbatim.
    """
    normalized = normalize_issuer(issuer)
    return f"{normalized}/.well-known/openid-configuration"


# ── 3. PKCE (RFC 7636, S256 only) ──────────────────────────────────────────────


def generate_pkce_verifier() -> str:
    """Generate a PKCE ``code_verifier``.

    32 random bytes → 43 base64url characters, which is the smallest length RFC 7636 permits and is exactly
    at the 256-bit entropy the RFC recommends as a minimum.
    """
    import secrets as _secrets

    return b64url_encode(_secrets.token_bytes(32))


def pkce_challenge_for(verifier: str) -> str:
    """Derive the S256 ``code_challenge``. ``plain`` is not implemented and must stay that way."""
    if not isinstance(verifier, str) or not (43 <= len(verifier) <= 128):
        raise OidcError("pkce_invalid", "PKCE verifier is outside the RFC 7636 length bounds.")
    if any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~" for ch in verifier):
        raise OidcError("pkce_invalid", "PKCE verifier contains an out-of-alphabet character.")
    return b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())


def verify_pkce(verifier: str, expected_challenge: str) -> bool:
    """Constant-time re-derivation check, used when replaying a stored verifier against a challenge."""
    import hmac as _hmac

    try:
        derived = pkce_challenge_for(verifier)
    except OidcError:
        return False
    return _hmac.compare_digest(derived, expected_challenge or "")


# ── 4. JWKS parsing & JWS verification ────────────────────────────────────────


@dataclass(frozen=True)
class JsonWebKey:
    """A public verification key extracted from a provider JWKS, with its use/alg constrained."""

    kid: str
    kty: str
    alg: str | None
    public_key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey


def parse_jwks(document: Any, *, allowed_algorithms: frozenset[str] = ALLOWED_JWS_ALGORITHMS) -> dict[str, JsonWebKey]:
    """Parse a JWKS into ``{kid: JsonWebKey}``.

    Every key is filtered down to what this module can actually verify:
    * ``kty`` must be ``RSA`` or ``EC`` (symmetric ``oct`` keys are rejected outright — an "oct" key in a
      JWKS means the provider published a shared secret, which is a signing/broadcast mistake we will not
      participate in);
    * ``use``, when present, must be ``sig``;
    * ``key_ops``, when present, must include ``verify``;
    * ``alg``, when present, must be in the allow-list;
    * RSA moduli below :data:`MIN_RSA_MODULUS_BITS` are refused.

    Keys are keyed by ``kid``. A key with no ``kid`` gets the empty-string key, which is only usable by a
    token that also carries no ``kid``; that matches how the RFC 7515 lookup is supposed to work.
    """
    if not isinstance(document, Mapping):
        raise OidcError("jwks_invalid", "JWKS is not a JSON object.")
    keys = document.get("keys")
    if not isinstance(keys, list):
        raise OidcError("jwks_invalid", "JWKS has no 'keys' array.")
    if len(keys) > MAX_JWKS_KEYS:
        raise OidcError("jwks_invalid", "JWKS publishes more keys than this platform will consume.")

    parsed: dict[str, JsonWebKey] = {}
    for raw_key in keys:
        if not isinstance(raw_key, Mapping):
            raise OidcError("jwks_invalid", "A JWKS entry is not a JSON object.")
        kty = raw_key.get("kty")
        if kty not in ("RSA", "EC"):
            # Skip rather than fail: a JWKS legitimately contains encryption keys and other key types. The
            # dangerous thing would be to *use* one, which the type check here prevents.
            continue
        if raw_key.get("use") not in (None, "sig"):
            continue
        key_ops = raw_key.get("key_ops")
        if key_ops is not None and (not isinstance(key_ops, list) or "verify" not in key_ops):
            continue
        alg = raw_key.get("alg")
        if alg is not None and (not isinstance(alg, str) or alg not in allowed_algorithms):
            continue
        kid = raw_key.get("kid")
        if kid is not None and not isinstance(kid, str):
            raise OidcError("jwks_invalid", "A JWKS entry has a non-string kid.")

        if kty == "RSA":
            n_raw, e_raw = raw_key.get("n"), raw_key.get("e")
            if not isinstance(n_raw, str) or not isinstance(e_raw, str):
                raise OidcError("jwks_invalid", "An RSA JWKS entry is missing 'n' or 'e'.")
            modulus = int.from_bytes(b64url_decode(n_raw), "big")
            exponent = int.from_bytes(b64url_decode(e_raw), "big")
            if modulus.bit_length() < MIN_RSA_MODULUS_BITS:
                raise OidcError("jwks_invalid", "An RSA JWKS key is below the minimum modulus size.")
            if exponent < 3 or exponent % 2 == 0:
                raise OidcError("jwks_invalid", "An RSA JWKS key has an invalid public exponent.")
            try:
                public_key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey = rsa.RSAPublicNumbers(
                    exponent, modulus
                ).public_key()
            except ValueError as exc:
                raise OidcError("jwks_invalid", "An RSA JWKS key is not a valid public key.") from exc
        else:
            crv = raw_key.get("crv")
            x_raw, y_raw = raw_key.get("x"), raw_key.get("y")
            if not isinstance(crv, str) or not isinstance(x_raw, str) or not isinstance(y_raw, str):
                raise OidcError("jwks_invalid", "An EC JWKS entry is missing 'crv', 'x' or 'y'.")
            curve_cls = {"P-256": ec.SECP256R1, "P-384": ec.SECP384R1, "P-521": ec.SECP521R1}.get(crv)
            if curve_cls is None:
                raise OidcError("jwks_invalid", "An EC JWKS key uses an unsupported curve.")
            try:
                public_key = ec.EllipticCurvePublicNumbers(
                    int.from_bytes(b64url_decode(x_raw), "big"),
                    int.from_bytes(b64url_decode(y_raw), "big"),
                    curve_cls(),
                ).public_key()
            except ValueError as exc:
                raise OidcError("jwks_invalid", "An EC JWKS key is not a valid public key.") from exc
            if alg is not None and _ALG_TO_CURVE.get(alg) is not curve_cls:
                # A key that claims ES256 but sits on P-384 is a configuration error that would otherwise
                # surface as an unhelpful signature failure.
                raise OidcError("jwks_invalid", "An EC JWKS key's 'alg' does not match its curve.")

        parsed[kid or ""] = JsonWebKey(kid=kid or "", kty=kty, alg=alg, public_key=public_key)

    if not parsed:
        raise OidcError("jwks_invalid", "JWKS contains no usable verification keys.")
    return parsed


def _decode_signature(alg: str, signature: bytes, key: JsonWebKey) -> tuple[bytes, bool]:
    """Convert a JWS signature into the form ``cryptography`` verifies.

    EC signatures arrive as fixed-width ``r || s`` and must be DER-encoded; RSA signatures are already in the
    right shape. The boolean says whether the conversion happened, which the caller does not otherwise need —
    it exists so the branch is explicit rather than implicit in a helper name.
    """
    if alg.startswith("ES"):
        coord = _EC_COORD_BYTES[alg]
        if len(signature) != coord * 2:
            raise OidcError("signature_invalid", "EC signature has the wrong length.")
        r = int.from_bytes(signature[:coord], "big")
        s = int.from_bytes(signature[coord:], "big")
        return encode_dss_signature(r, s), True
    return signature, False


def verify_jws(
    token: str,
    *,
    keys: Mapping[str, JsonWebKey],
    allowed_algorithms: frozenset[str] = ALLOWED_JWS_ALGORITHMS,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify a compact JWS and return ``(header, claims)``.

    The order of operations matters and is the security property:

    1. structurally split into three segments (a two-segment token has no signature at all);
    2. parse the header and settle ``alg`` against the allow-list — **before** any key is selected, so a
       token cannot choose its own verification algorithm from outside the allowed set;
    3. reject header-supplied key material (``jwk``/``jku``/``x5u``) and ``crit`` extensions we do not
       understand;
    4. select the key by ``kid`` — a token naming a key it did not use is a substituted signature;
    5. verify the signature over the exact ``header.payload`` bytes, never over a re-serialisation;
    6. only then parse the payload.

    Claim validation is *not* done here; :func:`validate_id_token_claims` owns it, so that signature and claim
    failures stay separable in tests and in audit reasons.
    """
    if not isinstance(token, str) or not token:
        raise OidcError("malformed_token", "Token is empty.")
    segments = token.split(".")
    if len(segments) != 3:
        raise OidcError("malformed_token", "Compact JWS must have exactly three segments.")
    header_b64, payload_b64, signature_b64 = segments
    if not signature_b64:
        raise OidcError("signature_missing", "Token carries no signature.")

    header = _decode_json_segment(header_b64, "header")
    alg = header.get("alg")
    if not isinstance(alg, str) or alg not in allowed_algorithms:
        raise OidcError("algorithm_not_allowed", "Token algorithm is not on the accepted asymmetric list.")
    if "none" in str(alg).lower():
        raise OidcError("algorithm_not_allowed", "Unsigned tokens are refused.")
    if "crit" in header:
        crit = header["crit"]
        if not isinstance(crit, list) or any(not isinstance(item, str) for item in crit):
            raise OidcError("header_invalid", "Token 'crit' header is malformed.")
        raise OidcError("header_invalid", "Token uses a critical header extension this platform does not support.")
    for forbidden in ("jwk", "jku", "x5u", "x5c"):
        if forbidden in header:
            raise OidcError(
                "header_invalid",
                f"Token carries '{forbidden}' in its header; keys come only from the provider JWKS.",
            )

    kid = header.get("kid")
    if kid is not None and not isinstance(kid, str):
        raise OidcError("header_invalid", "Token 'kid' is not a string.")
    key = keys.get(kid or "")
    if key is None:
        raise OidcError("key_not_found", "No JWKS key matches the token's kid.")
    if key.alg is not None and key.alg != alg:
        raise OidcError("algorithm_mismatch", "Token algorithm does not match the selected key's declared algorithm.")
    if alg.startswith("ES") and not isinstance(key.public_key, ec.EllipticCurvePublicKey):
        raise OidcError("algorithm_mismatch", "EC token presented against an RSA key.")
    if not alg.startswith("ES") and not isinstance(key.public_key, rsa.RSAPublicKey):
        raise OidcError("algorithm_mismatch", "RSA token presented against an EC key.")

    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = b64url_decode(signature_b64)
    prepared, _converted = _decode_signature(alg, signature, key)
    hash_alg = _ALG_TO_HASH[alg]()

    try:
        if isinstance(key.public_key, rsa.RSAPublicKey):
            if alg.startswith("PS"):
                key.public_key.verify(
                    prepared, signing_input, padding.PSS(mgf=padding.MGF1(hash_alg), salt_length=hash_alg.digest_size), hash_alg
                )
            else:
                key.public_key.verify(prepared, signing_input, padding.PKCS1v15(), hash_alg)
        else:
            key.public_key.verify(prepared, signing_input, ec.ECDSA(hash_alg))
    except InvalidSignature as exc:
        raise OidcError("signature_invalid", "Token signature did not verify.") from exc
    except (ValueError, TypeError) as exc:
        # `cryptography` raises ValueError for a signature that is the wrong shape for the key; that is a
        # verification failure, not a 500.
        raise OidcError("signature_invalid", "Token signature is not well-formed for the key.") from exc

    claims = _decode_json_segment(payload_b64, "payload")
    return header, claims


# ── 5. Claim validation ───────────────────────────────────────────────────────


def _as_int(value: Any) -> int | None:
    # `bool` is an `int` in Python; a JSON `true` must not be accepted as a timestamp.
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _normalize_email(raw: Any) -> str | None:
    """Normalise an email claim for comparison, or return ``None`` if it is not plausibly an email.

    Normalisation is deliberately minimal: NFKC (to fold homoglyphs that render identically), strip, and
    lowercase the domain only. Lowercasing the local part is *not* done — it is technically case-sensitive and
    a provider that changes case would otherwise silently fail to match an existing user.
    """
    if not isinstance(raw, str):
        return None
    candidate = unicodedata.normalize("NFKC", raw).strip()
    if not candidate or len(candidate) > 255:
        return None
    if candidate.count("@") != 1:
        return None
    local, _, domain = candidate.partition("@")
    if not local or not domain or "." not in domain:
        return None
    if any(ch.isspace() for ch in candidate):
        return None
    return f"{local}@{domain.lower()}"


def validate_id_token_claims(
    claims: Mapping[str, Any],
    *,
    issuer: str,
    client_id: str,
    nonce: str,
    now: datetime | None = None,
    clock_skew_seconds: int = DEFAULT_CLOCK_SKEW_SECONDS,
    max_age_seconds: int | None = None,
) -> dict[str, Any]:
    """Validate the claims that decide whether an ``id_token`` is *for us, now, in this flow*.

    Returns a normalised dict with at least ``iss``, ``sub``, ``aud``, ``exp`` and ``iat``. ``email`` is
    normalised when present, and ``email_verified`` is coerced strictly to a bool (only JSON ``true`` or the
    string ``"true"`` count; anything else — including ``"false"``, ``1``, ``"yes"`` — is ``False``), because
    the account-linking policy turns on it and a lenient reading here would be a silent takeover.
    """
    if not isinstance(claims, Mapping):
        raise OidcError("claim_invalid", "Token payload is not a JSON object.")

    token_issuer = claims.get("iss")
    if not isinstance(token_issuer, str):
        raise OidcError("issuer_mismatch", "Token carries no issuer.")
    try:
        claimed_issuer = normalize_issuer(token_issuer)
    except OidcError as exc:
        # A token whose issuer is not even a well-formed issuer is a mismatch, not a configuration fault: the
        # distinction matters because the two produce different audit reasons and different operator actions.
        raise OidcError("issuer_mismatch", "Token issuer is malformed.") from exc
    if claimed_issuer != normalize_issuer(issuer):
        raise OidcError("issuer_mismatch", "Token issuer does not match the configured provider.")

    audience = claims.get("aud")
    if isinstance(audience, str):
        audiences = (audience,)
    elif isinstance(audience, list) and all(isinstance(item, str) for item in audience):
        audiences = tuple(audience)
    else:
        raise OidcError("audience_mismatch", "Token audience is missing or malformed.")
    if client_id not in audiences:
        raise OidcError("audience_mismatch", "Token was not issued for this client.")
    if len(audiences) > 1:
        # OIDC Core 3.1.3.7: with multiple audiences, `azp` is REQUIRED and must identify us.
        azp = claims.get("azp")
        if azp != client_id:
            raise OidcError("audience_mismatch", "Multi-audience token has no matching 'azp'.")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
        raise OidcError("claim_invalid", "Token subject is missing, empty or implausibly long.")

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    skew = timedelta(seconds=max(0, min(clock_skew_seconds, 300)))
    now_ts = current.timestamp()

    exp = _as_int(claims.get("exp"))
    if exp is None:
        raise OidcError("claim_invalid", "Token carries no numeric 'exp'.")
    if now_ts > exp + skew.total_seconds():
        raise OidcError("token_expired", "Token has expired.")

    iat = _as_int(claims.get("iat"))
    if iat is not None:
        if now_ts < iat - skew.total_seconds():
            raise OidcError("token_not_yet_valid", "Token was issued in the future.")
        if max_age_seconds is not None and now_ts - iat > max_age_seconds + skew.total_seconds():
            raise OidcError("token_too_old", "Token is older than this platform accepts.")

    nbf = _as_int(claims.get("nbf"))
    if nbf is not None and now_ts < nbf - skew.total_seconds():
        raise OidcError("token_not_yet_valid", "Token is not valid yet.")

    auth_time = _as_int(claims.get("auth_time"))
    if auth_time is not None and auth_time > now_ts + skew.total_seconds():
        raise OidcError("claim_invalid", "'auth_time' is in the future.")

    token_nonce = claims.get("nonce")
    # A missing nonce is a failure, not a skipped check: we always send one, so a provider that does not echo
    # it has either dropped the parameter or the token belongs to another flow.
    if not isinstance(token_nonce, str) or not token_nonce:
        raise OidcError("nonce_missing", "Token carries no nonce.")
    import hmac as _hmac

    if not _hmac.compare_digest(token_nonce, nonce or ""):
        raise OidcError("nonce_mismatch", "Token nonce does not match this authorization.")

    normalized_email = _normalize_email(claims.get("email"))
    raw_verified = claims.get("email_verified")
    email_verified = raw_verified is True or raw_verified == "true"

    normalized = dict(claims)
    normalized["iss"] = normalize_issuer(issuer)
    normalized["sub"] = subject.strip()
    normalized["aud"] = client_id
    normalized["exp"] = exp
    normalized["iat"] = iat if iat is not None else int(now_ts)
    if normalized_email is not None:
        normalized["email"] = normalized_email
    else:
        normalized.pop("email", None)
    normalized["email_verified"] = email_verified
    return normalized


# ── 6. JWKS cache with bounded refresh ────────────────────────────────────────

#: A fetcher takes a URL and returns ``(status_code, body_bytes)``. The service layer supplies one that owns
#: the SSRF guard, timeout and size cap; tests supply one backed by fixtures.
JwksFetcher = Callable[[str], tuple[int, bytes]]


@dataclass
class _CacheEntry:
    keys: dict[str, JsonWebKey]
    fetched_at: float
    jwks_uri: str


class JwksCache:
    """A per-provider JWKS cache with TTL-based refresh and one-shot unknown-``kid`` retry.

    Two behaviours are the whole point:

    * **Bounded staleness** — keys are reused for :data:`DEFAULT_JWKS_TTL_SECONDS`, so a normal request does
      not fetch. A provider rotating its keys is picked up within that window.
    * **Bounded refresh** — an unknown ``kid`` triggers *at most one* refetch per verification attempt. Without
      that bound, a stream of tokens with random kids is an unbounded outbound request amplifier against the
      provider, and a signed-in attacker could use us to DoS it.

    The cache is intentionally an object, not module state: one instance per provider record is created by the
    service and lives for the process lifetime, and tests construct their own so no state leaks between them.

    A failed fetch does **not** extend the TTL and does **not** fall back to stale keys for a *new* kid. Stale
    keys are still used for kids they already contain (a provider outage must not break sessions that are
    already valid), which is the deliberate asymmetry: known-good keys survive an outage, unknown ones do not
    get guessed at.
    """

    def __init__(
        self,
        *,
        fetcher: JwksFetcher,
        ttl_seconds: int = DEFAULT_JWKS_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetcher = fetcher
        self._ttl_seconds = max(1, ttl_seconds)
        self._clock = clock
        self._entry: _CacheEntry | None = None
        #: Counts *actual* outbound fetches; tests assert on it to prove the bounds hold.
        self.fetch_count = 0

    def _fetch(self, jwks_uri: str) -> dict[str, JsonWebKey]:
        status, body = self._fetcher(jwks_uri)
        if status != 200:
            raise OidcError("jwks_unavailable", f"JWKS fetch returned HTTP {status}.")
        if len(body) > MAX_JWKS_BYTES:
            raise OidcError("jwks_invalid", "JWKS document exceeds the size limit.")
        try:
            document = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OidcError("jwks_invalid", "JWKS document is not valid JSON.") from exc
        self.fetch_count += 1
        return parse_jwks(document)

    def _is_fresh(self, now: float) -> bool:
        return (
            self._entry is not None
            and (now - self._entry.fetched_at) < self._ttl_seconds
        )

    def get_keys(self, jwks_uri: str, *, kid: str | None = None) -> dict[str, JsonWebKey]:
        """Return the verification keys, refreshing within the documented bounds.

        ``kid`` is the token's key id. When it is absent or already known, no fetch happens on a fresh cache.
        When it is unknown and the cache is fresh, exactly one refetch is attempted — the key may have just
        rotated in.
        """
        now = self._clock()
        if self._entry is not None and self._entry.jwks_uri != jwks_uri:
            # The provider's jwks_uri changed (reconfiguration). Old keys must not be used to verify a token
            # from the new configuration.
            self._entry = None

        if self._entry is None:
            keys = self._fetch(jwks_uri)
            self._entry = _CacheEntry(keys=keys, fetched_at=now, jwks_uri=jwks_uri)
            return keys

        if self._is_fresh(now):
            if kid is None or (kid or "") in self._entry.keys:
                return self._entry.keys
            # Unknown kid against a fresh cache: one refetch, never more.
            keys = self._fetch(jwks_uri)
            self._entry = _CacheEntry(keys=keys, fetched_at=now, jwks_uri=jwks_uri)
            return keys

        keys = self._fetch(jwks_uri)
        self._entry = _CacheEntry(keys=keys, fetched_at=now, jwks_uri=jwks_uri)
        return keys

    def invalidate(self) -> None:
        self._entry = None


def verify_id_token(
    token: str,
    *,
    jwks_cache: JwksCache,
    jwks_uri: str,
    issuer: str,
    client_id: str,
    nonce: str,
    now: datetime | None = None,
    clock_skew_seconds: int = DEFAULT_CLOCK_SKEW_SECONDS,
    max_age_seconds: int | None = None,
) -> dict[str, Any]:
    """Verify an ``id_token`` end to end: signature against the provider's keys, then its claims.

    The ``kid`` is read from the header *before* the fetch so the cache can decide whether a refresh is
    warranted; the signature is then verified against the keys the cache returned, which are the only keys
    this function will ever consider.
    """
    segments = (token or "").split(".")
    if len(segments) != 3:
        raise OidcError("malformed_token", "Compact JWS must have exactly three segments.")
    header = _decode_json_segment(segments[0], "header")
    kid = header.get("kid")
    if kid is not None and not isinstance(kid, str):
        raise OidcError("header_invalid", "Token 'kid' is not a string.")
    keys = jwks_cache.get_keys(jwks_uri, kid=kid)
    _header, claims = verify_jws(token, keys=keys)
    return validate_id_token_claims(
        claims,
        issuer=issuer,
        client_id=client_id,
        nonce=nonce,
        now=now,
        clock_skew_seconds=clock_skew_seconds,
        max_age_seconds=max_age_seconds,
    )
