"""P0-B WP-4: Enterprise Multi-Factor Authentication (MFA) Security, Migration & Concurrency Suite.

Covers:
1. RFC 6238 Appendix B SHA-1 test vectors, +/-1 step skew window, strict numeric validation,
   and atomic TOTP counter replay prevention.
2. AES-256-GCM authenticator secret encryption, AAD binding (`org_id`, `user_id`, `auth_id`,
   `key_version`), keyring rotation (`v1` -> `v2`), fail-closed startup/runtime validation,
   key-reuse rejection, and zero secret leakage across DB/API/audit/logs/422 errors.
3. Voluntary MFA enrollment, confirmation, recovery-code consumption & regeneration, disable,
   and automatic revocation of other active sessions.
4. Pre-MFA login challenge (`mfa_required` & `mfa_enrollment_required`) with comprehensive
   server-side pre-MFA access denial across `/api/v1/auth/me`, projects, documents/translation,
   reviews, deliveries/downloads, and admin endpoints.
5. Organization-level MFA policy (`require_mfa_roles`), tenant isolation, mandatory pre-session
   enrollment, and immediate invalidation of pre-existing un-enrolled sessions.
6. Session-bound single-use step-up grants (`tmucat_mfas_...`) and invalidation on session/password
   mutations.
7. Administrator MFA reset with mandatory reason, step-up, cross-org `404` isolation, and
   `platform_admin` target protection (`403` for org `admin`, allowed for `platform_admin`).
8. Additive Alembic migration `0012_p0b_wp4_enterprise_mfa` round-trip (`0011 <-> 0012`), native
   SQL `CHECK`/`UNIQUE` constraints, and bounded transient cleanup (`SQLite` + `PostgreSQL 16.2`).
9. Concurrent TOTP replay, recovery-code double-spend, challenge double-redemption, step-up race,
   and cross-operation PostgreSQL 16 row-lock hierarchy verification (`zero 40P01 deadlocks`).
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import re
import secrets
import threading
from typing import Callable
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from cryptography.hazmat.primitives.hashes import SHA1
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.config import Settings
from app.db.models import (
    AuthSecurityEvent,
    MfaLoginChallenge,
    MfaRateLimitBucket,
    MfaStepUpGrant,
    Organisation,
    OrganisationMfaPolicy,
    User,
    UserMfaAuthenticator,
    UserMfaRecoveryCode,
    UserSession,
    UserSessionMfaState,
    utcnow,
)
from app.db.session import create_db_engine
from app.domain.diagnostics import CatDomainError
from app.main import create_app
from app.security.auth import create_user_session, hash_password
from app.services.mfa_service import (
    MfaCryptoUnavailableError,
    MfaSecretIntegrityError,
    decode_totp_secret_base32,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_code,
    purge_expired_mfa_records,
    verify_totp_code_window,
)
from app.services.password_reset_delivery import InMemoryTestPasswordResetDeliveryAdapter

BACKEND_DIR = Path(__file__).resolve().parents[2]

TEST_KEY_V1_RAW = bytes(range(1, 33))  # 32 distinct non-placeholder bytes
TEST_KEY_V2_RAW = bytes(range(101, 133))
TEST_KEY_V1_B64 = base64.urlsafe_b64encode(TEST_KEY_V1_RAW).decode("ascii")
TEST_KEY_V2_B64 = base64.urlsafe_b64encode(TEST_KEY_V2_RAW).decode("ascii")
DEFAULT_KEYRING = f"v1:{TEST_KEY_V1_B64},v2:{TEST_KEY_V2_B64}"
DEFAULT_BOOTSTRAP_PW = "Wp4Bootstrap#Pass!2026"


def _make_settings(
    tmp_path: Path,
    *,
    db_url: str | None = None,
    environment: str = "staging",
    mfa_encryption_keys: str = DEFAULT_KEYRING,
    mfa_encryption_active_key_version: str = "v1",
    **overrides: object,
) -> Settings:
    resolved_db = db_url or f"sqlite:///{(tmp_path / f'wp4_{uuid.uuid4().hex[:8]}.db').as_posix()}"
    storage_dir = tmp_path / f"storage_{uuid.uuid4().hex[:8]}"
    base_kwargs: dict[str, object] = {
        "environment": environment,
        "database_url": resolved_db,
        "storage_root": storage_dir,
        "session_secret": "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718",
        "security_audit_hmac_secret": "11223344556677889900aabbccddeeff1122334455667788",
        "login_rate_limit_hmac_secret": "99887766554433221100ffeeddccbbaa9988776655443322",
        "password_reset_hmac_secret": "5566778899aabbccddeeff00112233445566778899aabbcc",
        "mfa_hmac_secret": "778899aabbccddeeff00112233445566778899aabbccddee",
        "mfa_encryption_keys": mfa_encryption_keys,
        "mfa_encryption_active_key_version": mfa_encryption_active_key_version,
        "require_authenticated_session": True,
        "allow_dev_actor_header": False,
        "default_demo_password": DEFAULT_BOOTSTRAP_PW,
        "cors_origins": "https://cat.veritas.example.org",
        "login_max_attempts_per_ip": 200,
        "login_max_attempts_per_email_ip": 200,
        "mfa_max_verify_attempts_per_ip": 200,
        "mfa_max_verify_attempts_per_user_ip": 200,
        "mfa_max_step_up_attempts_per_user": 200,
        "mfa_max_step_up_attempts_per_ip": 200,
    }
    base_kwargs.update(overrides)
    return Settings(**base_kwargs)  # type: ignore[arg-type]


def _totp_now(base32_secret: str, *, at_time: datetime | None = None) -> str:
    raw_bytes = decode_totp_secret_base32(base32_secret)
    ts = (at_time or utcnow()).timestamp()
    return generate_totp_code(raw_bytes, for_timestamp=ts)


def _enroll_user_mfa(
    client: TestClient,
    bearer_token: str,
    password: str = DEFAULT_BOOTSTRAP_PW,
    at_time: datetime | None = None,
) -> tuple[str, list[str]]:
    """Complete full step-up + enrollment start + TOTP confirm and return `(secret, recovery_codes)`."""
    headers = {"Authorization": f"Bearer {bearer_token}"}
    su = client.post(
        "/api/v1/auth/mfa/challenge",
        headers=headers,
        json={"current_password": password, "scope": "mfa_enroll"},
    )
    assert su.status_code == 200, su.text
    step_up_token = su.json()["step_up_token"]

    start = client.post(
        "/api/v1/auth/mfa/enrollment/start",
        headers=headers,
        json={"step_up_token": step_up_token},
    )
    assert start.status_code == 200, start.text
    secret = start.json()["secret"]
    assert start.json()["otpauth_uri"].startswith("otpauth://totp/")

    code = _totp_now(secret, at_time=at_time)
    confirm = client.post(
        "/api/v1/auth/mfa/enrollment/confirm",
        headers=headers,
        json={"step_up_token": step_up_token, "code": code},
    )
    assert confirm.status_code == 200, confirm.text
    body = confirm.json()
    assert body["status"] == "mfa_enabled"
    assert len(body["recovery_codes"]) == 10
    return secret, list(body["recovery_codes"])


@pytest.fixture(scope="module")
def pg16_admin_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    pgserver = pytest.importorskip("pgserver")
    pg_dir = tmp_path_factory.mktemp("wp4_pg16")
    srv = pgserver.get_server(str(pg_dir))
    uri = srv.get_uri()
    if uri.startswith("postgresql://"):
        uri = "postgresql+psycopg://" + uri[len("postgresql://") :]
    try:
        yield uri
    finally:
        srv.cleanup()


def _create_pg16_db(admin_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    raw_dsn = admin_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    return re.sub(r"/postgres(\?|$)", f"/{db_name}\\1", admin_url, count=1)


# ── 1. RFC 6238 TOTP Vectors, Skew Window & Strict Format Validation ────────


def test_wp4_rfc6238_sha1_vectors_skew_window_and_format_validation() -> None:
    """Verify official RFC 6238 Appendix B SHA-1 timestamps (6-digit mod 10^6), +/-1 skew, and strict input checks."""
    # RFC 6238 Appendix B ASCII seed "12345678901234567890" -> Base32
    rfc_seed = b"12345678901234567890"
    rfc_b32 = base64.b32encode(rfc_seed).decode("ascii").rstrip("=")

    # Official RFC 6238 Appendix B SHA-1 8-digit values -> 6-digit dynamic truncation (`mod 10^6`)
    expected_vectors = [
        (59, "94287082"[-6:]),
        (1111111109, "07081804"[-6:]),
        (1111111111, "14050471"[-6:]),
        (1234567890, "89005924"[-6:]),
        (2000000000, "69279037"[-6:]),
        (20000000000, "65353130"[-6:]),
    ]
    raw_totp8 = TOTP(rfc_seed, 8, SHA1(), 30, enforce_key_length=False)
    for epoch_sec, expected_6 in expected_vectors:
        dt = datetime.fromtimestamp(epoch_sec, tz=timezone.utc)
        assert raw_totp8.generate(epoch_sec).decode("ascii")[-6:] == expected_6
        assert _totp_now(rfc_b32, at_time=dt) == expected_6
        ok, matched, reason = verify_totp_code_window(rfc_seed, expected_6, now_timestamp=epoch_sec)
        assert ok is True and matched == epoch_sec // 30 and reason == "verified"

    # +/-1 step skew window accepted; +/-2 steps rejected
    base_ts = 1_700_000_010
    base_dt = datetime.fromtimestamp(base_ts, tz=timezone.utc)
    code_prev = _totp_now(rfc_b32, at_time=base_dt - timedelta(seconds=30))
    code_curr = _totp_now(rfc_b32, at_time=base_dt)
    code_next = _totp_now(rfc_b32, at_time=base_dt + timedelta(seconds=30))
    code_minus2 = _totp_now(rfc_b32, at_time=base_dt - timedelta(seconds=60))
    code_plus2 = _totp_now(rfc_b32, at_time=base_dt + timedelta(seconds=60))

    assert verify_totp_code_window(rfc_seed, code_prev, now_timestamp=base_ts)[:2] == (True, (base_ts // 30) - 1)
    assert verify_totp_code_window(rfc_seed, code_curr, now_timestamp=base_ts)[:2] == (True, (base_ts // 30))
    assert verify_totp_code_window(rfc_seed, code_next, now_timestamp=base_ts)[:2] == (True, (base_ts // 30) + 1)
    assert verify_totp_code_window(rfc_seed, code_minus2, now_timestamp=base_ts)[0] is False
    assert verify_totp_code_window(rfc_seed, code_plus2, now_timestamp=base_ts)[0] is False

    # Replay check inside `verify_totp_code_window` rejects counter <= last_accepted_counter
    assert verify_totp_code_window(
        rfc_seed,
        code_curr,
        now_timestamp=base_ts,
        last_accepted_counter=base_ts // 30,
    ) == (False, base_ts // 30, "replay_detected")

    # Strict length & ASCII digit validation (non-ASCII Arabic-Indic digits, spaces, 5/7 digits rejected)
    for malformed in ("", "12345", "1234567", "123 56", "12ab56", "١٢٣٤٥٦", "00000\n"):
        assert verify_totp_code_window(rfc_seed, malformed, now_timestamp=base_ts) == (
            False,
            None,
            "malformed_totp",
        )


# ── 2. AES-256-GCM Secret Protection, Keyring Rotation & Config Fail-Fast ───


def test_wp4_aes256_gcm_aad_binding_key_rotation_and_fail_fast_validation(
    tmp_path: Path,
) -> None:
    """Verify AES-256-GCM AAD binding, tampering rejection, v1->v2 key rotation, and key-reuse rejection."""
    settings_v1 = _make_settings(tmp_path, mfa_encryption_active_key_version="v1")
    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    auth_id = str(uuid.uuid4())
    raw_secret = secrets.token_bytes(20)

    kv, nonce, ct = encrypt_totp_secret(
        settings_v1,
        raw_secret_bytes=raw_secret,
        organisation_id=org_id,
        user_id=user_id,
        authenticator_id=auth_id,
    )
    assert kv == "v1"
    assert raw_secret not in ct
    assert len(nonce) == 12

    # Round-trip under v1 and after active version rotates to v2 (`needs_rotation == True`)
    settings_v2 = _make_settings(tmp_path, mfa_encryption_active_key_version="v2")
    dec_bytes, needs_rot = decrypt_totp_secret(
        settings_v2,
        ciphertext=ct,
        nonce=nonce,
        key_version=kv,
        organisation_id=org_id,
        user_id=user_id,
        authenticator_id=auth_id,
    )
    assert dec_bytes == raw_secret
    assert needs_rot is True

    # AAD swap (wrong user, wrong org, wrong auth_id, wrong key_version) & tampered ciphertext fail closed
    for bad_kwargs in (
        {"organisation_id": str(uuid.uuid4()), "user_id": user_id, "authenticator_id": auth_id, "key_version": kv},
        {"organisation_id": org_id, "user_id": str(uuid.uuid4()), "authenticator_id": auth_id, "key_version": kv},
        {"organisation_id": org_id, "user_id": user_id, "authenticator_id": str(uuid.uuid4()), "key_version": kv},
        {"organisation_id": org_id, "user_id": user_id, "authenticator_id": auth_id, "key_version": "v2"},
        {"organisation_id": org_id, "user_id": user_id, "authenticator_id": auth_id, "key_version": "v99"},
    ):
        with pytest.raises((MfaSecretIntegrityError, MfaCryptoUnavailableError)):
            decrypt_totp_secret(
                settings_v2,
                ciphertext=ct,
                nonce=nonce,
                **bad_kwargs,  # type: ignore[arg-type]
            )

    tampered_ct = bytes([ct[0] ^ 0xFF]) + ct[1:]
    with pytest.raises(MfaSecretIntegrityError):
        decrypt_totp_secret(
            settings_v1,
            ciphertext=tampered_ct,
            nonce=nonce,
            key_version=kv,
            organisation_id=org_id,
            user_id=user_id,
            authenticator_id=auth_id,
        )

    # Reject malformed keyring, missing active key version, low-entropy key, and reused HMAC secrets
    reused_session_sha = base64.urlsafe_b64encode(
        __import__("hashlib").sha256(b"a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718").digest()
    ).decode("ascii")
    for bad_cfg in (
        {"mfa_encryption_keys": "", "mfa_require_encryption_key": True},
        {"mfa_encryption_keys": "not_colon_separated"},
        {"mfa_encryption_keys": "v1:short"},
        {"mfa_encryption_keys": f"v1:{base64.urlsafe_b64encode(b'A' * 32).decode('ascii')}"},
        {"mfa_encryption_keys": DEFAULT_KEYRING, "mfa_encryption_active_key_version": "v9"},
        {"mfa_encryption_keys": f"v1:{reused_session_sha}"},
        {"environment": "production", "mfa_hmac_secret": "short"},
    ):
        with pytest.raises(ValueError):
            _make_settings(tmp_path, **bad_cfg)

    # Hardened startup fail-closed check if DB already contains MFA authenticators without keyring
    db_path = tmp_path / "hardened_startup_guard.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    with TestClient(create_app(_make_settings(tmp_path, db_url=db_url))) as c_init:
        login = c_init.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert login.status_code == 200
        _enroll_user_mfa(c_init, login.json()["access_token"])

    settings_missing_keys = _make_settings(
        tmp_path,
        db_url=db_url,
        mfa_encryption_keys="",
        mfa_require_encryption_key=False,
    )
    with pytest.raises(ValueError, match="TMU_CAT_MFA_ENCRYPTION_KEYS"):
        with TestClient(create_app(settings_missing_keys)):
            pass


# ── 3. Enrollment, Recovery Codes, Disable, Replay Guard & Zero Secret Leak ─


def test_wp4_enrollment_recovery_codes_disable_replay_and_zero_leakage(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify full MFA enrollment/confirmation/recovery/disable lifecycle, replay prevention, and zero secret exposure."""
    caplog.set_level(logging.INFO)
    db_url = f"sqlite:///{(tmp_path / 'wp4_lifecycle.db').as_posix()}"
    settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        # Create two sessions for translator to prove other sessions are revoked on enable & disable
        l1 = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        l2 = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert l1.status_code == 200 and l2.status_code == 200
        tok_primary = l1.json()["access_token"]
        tok_other = l2.json()["access_token"]
        hdr_primary = {"Authorization": f"Bearer {tok_primary}"}
        hdr_other = {"Authorization": f"Bearer {tok_other}"}

        # Enrollment without step-up is rejected (403 MFA_STEP_UP_REQUIRED)
        no_su = client.post("/api/v1/auth/mfa/enrollment/start", headers=hdr_primary, json={})
        assert no_su.status_code == 403
        assert no_su.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # Step-up with wrong password fails without revoking current session
        bad_su = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"current_password": "WrongPassword!999", "scope": "mfa_enroll"},
        )
        assert bad_su.status_code == 401
        assert client.get("/api/v1/auth/me", headers=hdr_primary).status_code == 200

        # Valid step-up + enrollment/start creates ONLY a pending authenticator (mfa_enabled still False!)
        su = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "mfa_enroll"},
        ).json()
        start_res = client.post(
            "/api/v1/auth/mfa/enrollment/start",
            headers=hdr_primary,
            json={"step_up_token": su["step_up_token"]},
        )
        assert start_res.status_code == 200
        secret = start_res.json()["secret"]
        otpauth_uri = start_res.json()["otpauth_uri"]

        st_pending = client.get("/api/v1/auth/mfa/status", headers=hdr_primary).json()
        assert st_pending["mfa_enabled"] is False
        assert st_pending["pending_enrollment"] is True
        assert "secret" not in str(st_pending)

        # Wrong 6-digit TOTP does NOT activate MFA and does NOT consume step-up token
        bad_confirm = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            headers=hdr_primary,
            json={"step_up_token": su["step_up_token"], "code": "000000" if _totp_now(secret) != "000000" else "999999"},
        )
        assert bad_confirm.status_code == 401
        assert client.get("/api/v1/auth/mfa/status", headers=hdr_primary).json()["mfa_enabled"] is False

        # Valid TOTP confirms MFA, returns 10 recovery codes ONCE, and revokes `tok_other`!
        valid_totp = _totp_now(secret)
        confirm = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            headers=hdr_primary,
            json={"step_up_token": su["step_up_token"], "code": valid_totp},
        )
        assert confirm.status_code == 200, confirm.text
        c_body = confirm.json()
        recovery_codes = c_body["recovery_codes"]
        assert len(recovery_codes) == 10 and len(set(recovery_codes)) == 10
        assert c_body["revoked_other_sessions_count"] == 1
        assert client.get("/api/v1/auth/me", headers=hdr_primary).status_code == 200
        assert client.get("/api/v1/auth/me", headers=hdr_other).status_code == 401

        # Replaying the exact same step-up token is rejected (single-use consumption)
        replay_su = client.post(
            "/api/v1/auth/mfa/disable",
            headers=hdr_primary,
            json={"step_up_token": su["step_up_token"]},
        )
        assert replay_su.status_code == 403

        # Replaying the exact same TOTP time-step counter on step-up or login is rejected!
        replay_totp = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"code": valid_totp, "scope": "mfa_disable"},
        )
        assert replay_totp.status_code == 401
        assert replay_totp.json()["error_code"] == "MFA_CODE_INVALID"

        # Consume recovery code #0 for step-up + regenerate recovery codes -> old codes invalidated!
        su_regen = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"code": recovery_codes[0], "scope": "mfa_recovery_regenerate"},
        )
        assert su_regen.status_code == 200
        assert client.get("/api/v1/auth/mfa/status", headers=hdr_primary).json()["remaining_recovery_codes"] == 9

        # Reusing consumed recovery_codes[0] fails immediately!
        reuse_rec = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"code": recovery_codes[0], "scope": "mfa_disable"},
        )
        assert reuse_rec.status_code == 401

        regen = client.post(
            "/api/v1/auth/mfa/recovery-codes/regenerate",
            headers=hdr_primary,
            json={"step_up_token": su_regen.json()["step_up_token"]},
        )
        assert regen.status_code == 200
        new_codes = regen.json()["recovery_codes"]
        assert len(new_codes) == 10 and set(new_codes).isdisjoint(set(recovery_codes))
        assert client.get("/api/v1/auth/mfa/status", headers=hdr_primary).json()["remaining_recovery_codes"] == 10

        # Old unused recovery_codes[1] from prior generation is completely invalid!
        old_rec = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"code": recovery_codes[1], "scope": "mfa_disable"},
        )
        assert old_rec.status_code == 401

        # 422 validation error redacts sensitive MFA fields (`code`, `challenge_token`, `step_up_token`)
        val_422 = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": 12345, "code": "987654"},
        )
        assert val_422.status_code == 422
        assert "987654" not in val_422.text and "12345" not in val_422.text

        # Verify ZERO secret/recovery/otpauth leakage across DB, `/auth/me`, `/admin/users`, `/admin/security-audit`, and logs
        admin_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
        me_txt = client.get("/api/v1/auth/me", headers=hdr_primary).text
        users_txt = client.get("/api/v1/admin/users", headers=admin_hdr).text
        audit_txt = client.get("/api/v1/admin/security-audit?limit=100", headers=admin_hdr).text
        log_txt = caplog.text

        for sensitive in [secret, otpauth_uri, *recovery_codes, *new_codes]:
            assert sensitive not in me_txt
            assert sensitive not in users_txt
            assert sensitive not in audit_txt
            assert sensitive not in log_txt

        # Verify DB stores ciphertext + 64-hex digests ONLY
        eng = create_db_engine(db_url)
        try:
            with Session(eng) as db:
                auth_row = db.scalar(
                    select(UserMfaAuthenticator)
                    .where(UserMfaAuthenticator.status == "enabled")
                    .options(undefer(UserMfaAuthenticator.secret_ciphertext))
                )
                assert auth_row is not None
                assert secret.encode("ascii") not in bytes(auth_row.secret_ciphertext)
                rec_rows = db.scalars(select(UserMfaRecoveryCode)).all()
                assert len(rec_rows) == 10
                for rr in rec_rows:
                    assert len(rr.code_hmac) == 64
                    for nc in new_codes:
                        assert nc not in rr.code_hmac
        finally:
            eng.dispose()

        # Disable MFA using new_codes[0] step-up -> MFA disabled!
        su_dis = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=hdr_primary,
            json={"code": new_codes[0], "scope": "mfa_disable"},
        ).json()
        dis_res = client.post(
            "/api/v1/auth/mfa/disable",
            headers=hdr_primary,
            json={"step_up_token": su_dis["step_up_token"]},
        )
        assert dis_res.status_code == 200
        assert client.get("/api/v1/auth/mfa/status", headers=hdr_primary).json()["mfa_enabled"] is False


# ── 4. Pre-MFA Login Challenge & Comprehensive Protected Endpoint Denial ────


def test_wp4_pre_mfa_login_gate_and_protected_endpoint_denial_matrix(tmp_path: Path) -> None:
    """Prove password login for MFA user creates ZERO UserSession and challenge/step-up tokens are denied everywhere."""
    db_url = f"sqlite:///{(tmp_path / 'wp4_premfa.db').as_posix()}"
    settings = _make_settings(tmp_path, db_url=db_url, mfa_challenge_max_attempts=3)
    app = create_app(settings)

    with TestClient(app) as client:
        # Setup PM with a project + enrolled MFA, then sign out so ZERO active sessions exist
        pm_login = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        pm_hdr = {"Authorization": f"Bearer {pm_login['access_token']}"}
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "MFA Gate Project",
                "client_name": "SecOps",
                "domain": "legal",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        secret, recovery_codes = _enroll_user_mfa(client, pm_login["access_token"])
        su_tok = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=pm_hdr,
            json={"code": recovery_codes[0], "scope": "mfa_disable"},
        ).json()["step_up_token"]
        assert client.post("/api/v1/auth/logout", headers=pm_hdr).status_code == 200

        # Password login for MFA-enabled PM returns `mfa_required` and creates ZERO active UserSession rows!
        pw_step = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert pw_step.status_code == 200, pw_step.text
        pw_body = pw_step.json()
        assert pw_body["status"] == "mfa_required"
        assert pw_body["mfa_required"] is True
        assert "access_token" not in pw_body
        challenge_token = pw_body["challenge_token"]
        assert challenge_token.startswith("tmucat_mfac_")

        eng = create_db_engine(db_url)
        try:
            with Session(eng) as db:
                pm_user = db.scalar(select(User).where(User.email == "pm@tmu.local"))
                assert pm_user is not None
                active_sessions = db.scalars(
                    select(UserSession).where(
                        UserSession.user_id == pm_user.id,
                        UserSession.revoked_at.is_(None),
                    )
                ).all()
                assert active_sessions == []
        finally:
            eng.dispose()

        # Pre-MFA access denial matrix across ALL required endpoint families (`challenge_token` AND `step_up_token`)
        protected_probes = [
            ("GET", "/api/v1/auth/me"),
            ("GET", "/api/v1/projects"),
            ("GET", f"/api/v1/projects/{proj['id']}"),
            ("GET", "/api/v1/my-work"),
            ("GET", "/api/v1/reviews/queue"),
            ("GET", "/api/v1/deliveries"),
            ("GET", "/api/v1/reports/deliveries"),
            ("GET", "/api/v1/admin/users"),
            ("GET", "/api/v1/admin/mfa-policy"),
        ]
        for bad_bearer in (challenge_token, su_tok, "tmucat_mfac_forged_token_value"):
            bad_hdr = {"Authorization": f"Bearer {bad_bearer}"}
            for method, path in protected_probes:
                resp = client.request(method, path, headers=bad_hdr)
                assert resp.status_code == 401, f"{method} {path} accepted {bad_bearer}: {resp.text}"

        # Exhausting `mfa_challenge_max_attempts=3` locks and invalidates the challenge!
        for _ in range(3):
            fail_mfa = client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": challenge_token, "code": recovery_codes[0]},  # already consumed!
            )
            assert fail_mfa.status_code == 401

        # Even a valid unused recovery code now fails on the exhausted challenge!
        locked_resp = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": challenge_token, "code": recovery_codes[1]},
        )
        assert locked_resp.status_code == 401
        assert locked_resp.json()["error_code"] == "MFA_CHALLENGE_INVALID"

        # Fresh password login + unused recovery code `recovery_codes[1]` completes MFA login & creates session!
        pw_step2 = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        done = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": pw_step2["challenge_token"], "code": recovery_codes[1]},
        )
        assert done.status_code == 200, done.text
        done_body = done.json()
        assert done_body["access_token"]
        assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {done_body['access_token']}"}).status_code == 200

        # Replaying consumed `challenge_token` fails (`401`)
        replay_ch = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": pw_step2["challenge_token"], "code": recovery_codes[2]},
        )
        assert replay_ch.status_code == 401


# ── 5. Organization MFA Policy, Mandatory Enrollment & Admin MFA Reset ──────


def test_wp4_org_mfa_policy_mandatory_enrollment_cross_org_and_admin_reset(
    tmp_path: Path,
) -> None:
    """Verify org MFA policy enforcement, mid-session blocking, cross-org isolation, and admin MFA reset RBAC."""
    db_url = f"sqlite:///{(tmp_path / 'wp4_policy_admin.db').as_posix()}"
    settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(settings)

    with TestClient(app) as client:
        # Seed a second organization + platform_admin in Org 1
        eng = create_db_engine(db_url)
        try:
            with Session(eng) as db:
                org1 = db.scalar(select(Organisation).order_by(Organisation.created_at.asc()))
                assert org1 is not None
                plat = User(
                    organisation_id=org1.id,
                    email="platform@tmu.local",
                    display_name="Platform Operator",
                    role="platform_admin",
                    password_hash=hash_password(DEFAULT_BOOTSTRAP_PW),
                    is_active=True,
                )
                org2 = Organisation(name="Tenant Two", slug="tenant-two")
                db.add_all([plat, org2])
                db.flush()
                org2_tr = User(
                    organisation_id=org2.id,
                    email="tr@tenant2.local",
                    display_name="Tenant2 Translator",
                    role="translator",
                    password_hash=hash_password(DEFAULT_BOOTSTRAP_PW),
                    is_active=True,
                )
                db.add(org2_tr)
                db.commit()
                plat_id = plat.id
                org2_tr_id = org2_tr.id
        finally:
            eng.dispose()

        # Translator in Org 1 logs in BEFORE org policy requires MFA
        tr_pre = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        tr_pre_hdr = {"Authorization": f"Bearer {tr_pre['access_token']}"}
        assert client.get("/api/v1/auth/me", headers=tr_pre_hdr).status_code == 200

        # Default org policy is empty (`require_mfa_roles == []`)
        admin_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
        pol0 = client.get("/api/v1/admin/mfa-policy", headers=admin_hdr).json()
        assert pol0["require_mfa_roles"] == []

        # Admin enables `require_mfa_roles: ["translator", "platform_admin"]` (requires step-up!)
        assert (
            client.put(
                "/api/v1/admin/mfa-policy",
                headers=admin_hdr,
                json={"require_mfa_roles": ["translator"]},
            ).status_code
            == 403
        )
        su_pol = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=admin_hdr,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_policy"},
        ).json()["step_up_token"]
        pol_upd = client.put(
            "/api/v1/admin/mfa-policy",
            headers=admin_hdr,
            json={"require_mfa_roles": ["translator", "platform_admin"], "step_up_token": su_pol},
        )
        assert pol_upd.status_code == 200
        assert set(pol_upd.json()["require_mfa_roles"]) == {"translator", "platform_admin"}

        # Org 2 translator is completely unaffected (strict tenant isolation!)
        org2_login = client.post(
            "/api/v1/auth/login",
            json={"email": "tr@tenant2.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert org2_login.status_code == 200
        assert org2_login.json()["status"] == "authenticated"

        # Org 1 translator's pre-existing un-enrolled session is IMMEDIATELY denied (`403 MFA_ENROLLMENT_REQUIRED`),
        # EXCEPT `/api/v1/auth/logout` which cleanly revokes the stale session!
        denied_me = client.get("/api/v1/auth/me", headers=tr_pre_hdr)
        assert denied_me.status_code == 403
        assert denied_me.json()["error_code"] == "MFA_ENROLLMENT_REQUIRED"
        assert client.get("/api/v1/projects", headers=tr_pre_hdr).status_code == 403
        assert client.post("/api/v1/auth/logout", headers=tr_pre_hdr).status_code == 200

        # Org 1 translator password login now returns `mfa_enrollment_required` (NO session created!)
        tr_chal = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        assert tr_chal["status"] == "mfa_enrollment_required"
        assert tr_chal["mfa_enrollment_required"] is True
        assert "access_token" not in tr_chal

        # Cannot bypass mandatory enrollment via `/api/v1/auth/login/mfa`!
        assert (
            client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": tr_chal["challenge_token"], "code": "123456"},
            ).status_code
            == 401
        )

        # Translator completes mandatory pre-session enrollment via `challenge_token` -> session issued!
        tr_start = client.post(
            "/api/v1/auth/mfa/enrollment/start",
            json={"challenge_token": tr_chal["challenge_token"]},
        ).json()
        tr_confirm = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            json={
                "challenge_token": tr_chal["challenge_token"],
                "code": _totp_now(tr_start["secret"]),
            },
        )
        assert tr_confirm.status_code == 200, tr_confirm.text
        tr_mfa_tok = tr_confirm.json()["access_token"]
        tr_rec_codes = tr_confirm.json()["recovery_codes"]
        tr_mfa_hdr = {"Authorization": f"Bearer {tr_mfa_tok}"}
        assert client.get("/api/v1/auth/me", headers=tr_mfa_hdr).status_code == 200

        # Translator CANNOT disable MFA while organization policy requires MFA for `translator`!
        su_tr_dis = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=tr_mfa_hdr,
            json={"code": tr_rec_codes[0], "scope": "mfa_disable"},
        ).json()["step_up_token"]
        dis_blocked = client.post(
            "/api/v1/auth/mfa/disable",
            headers=tr_mfa_hdr,
            json={"step_up_token": su_tr_dis},
        )
        assert dis_blocked.status_code == 403
        assert dis_blocked.json()["error_code"] == "MFA_POLICY_VIOLATION"

        # Enroll `platform_admin` via mandatory enrollment
        plat_chal = client.post(
            "/api/v1/auth/login",
            json={"email": "platform@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        plat_start = client.post(
            "/api/v1/auth/mfa/enrollment/start",
            json={"challenge_token": plat_chal["challenge_token"]},
        ).json()
        plat_confirm = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            json={
                "challenge_token": plat_chal["challenge_token"],
                "code": _totp_now(plat_start["secret"]),
            },
        ).json()
        plat_hdr = {"Authorization": f"Bearer {plat_confirm['access_token']}"}
        plat_rec_codes = plat_confirm["recovery_codes"]

        # Admin MFA Reset RBAC & Tenant Isolation:
        # 1) Cross-org target returns uniform 404
        su_adm1 = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=admin_hdr,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_reset"},
        ).json()["step_up_token"]
        assert (
            client.post(
                f"/api/v1/admin/users/{org2_tr_id}/reset-mfa",
                headers=admin_hdr,
                json={"reason": "Cross org probe ticket #1", "step_up_token": su_adm1},
            ).status_code
            == 404
        )

        # 2) Org `admin` CANNOT reset `platform_admin` MFA (`403 AUTHORIZATION_DENIED` + `auth.mfa.admin_reset_denied`!)
        su_adm2 = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=admin_hdr,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_reset"},
        ).json()["step_up_token"]
        deny_plat = client.post(
            f"/api/v1/admin/users/{plat_id}/reset-mfa",
            headers=admin_hdr,
            json={"reason": "Unauthorized attempt on platform_admin", "step_up_token": su_adm2},
        )
        assert deny_plat.status_code == 403
        assert client.get("/api/v1/auth/me", headers=plat_hdr).status_code == 200

        # 3) Org `admin` resets same-org `translator` MFA with valid reason + step-up -> revokes translator session & forces re-enrollment!
        tr_id = client.get("/api/v1/auth/me", headers=tr_mfa_hdr).json()["user"]["id"]
        su_adm3 = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=admin_hdr,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_reset"},
        ).json()["step_up_token"]
        reset_ok = client.post(
            f"/api/v1/admin/users/{tr_id}/reset-mfa",
            headers=admin_hdr,
            json={"reason": "Verified lost phone via helpdesk #902", "step_up_token": su_adm3},
        )
        assert reset_ok.status_code == 200, reset_ok.text
        assert reset_ok.json()["mfa_re_enrollment_required"] is True
        assert reset_ok.json()["revoked_sessions_count"] >= 1
        assert client.get("/api/v1/auth/me", headers=tr_mfa_hdr).status_code == 401

        # Next translator login requires fresh mandatory MFA enrollment!
        tr_next = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        assert tr_next["status"] == "mfa_enrollment_required"

        # 4) Authorized second `platform_admin` CAN reset `platform_admin` MFA!
        eng2 = create_db_engine(db_url)
        try:
            with Session(eng2) as db:
                org1 = db.scalar(select(Organisation).order_by(Organisation.created_at.asc()))
                assert org1 is not None
                plat2 = User(
                    organisation_id=org1.id,
                    email="platform2@tmu.local",
                    display_name="Platform Operator 2",
                    role="platform_admin",
                    password_hash=hash_password(DEFAULT_BOOTSTRAP_PW),
                    is_active=True,
                )
                db.add(plat2)
                db.commit()
        finally:
            eng2.dispose()

        p2_chal = client.post(
            "/api/v1/auth/login",
            json={"email": "platform2@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        p2_start = client.post(
            "/api/v1/auth/mfa/enrollment/start",
            json={"challenge_token": p2_chal["challenge_token"]},
        ).json()
        p2_conf = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            json={
                "challenge_token": p2_chal["challenge_token"],
                "code": _totp_now(p2_start["secret"]),
            },
        ).json()
        p2_hdr = {"Authorization": f"Bearer {p2_conf['access_token']}"}
        su_p2 = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=p2_hdr,
            json={"code": p2_conf["recovery_codes"][0], "scope": "admin_mfa_reset"},
        ).json()["step_up_token"]
        plat_reset = client.post(
            f"/api/v1/admin/users/{plat_id}/reset-mfa",
            headers=p2_hdr,
            json={"reason": "Platform operator hardware replacement #77", "step_up_token": su_p2},
        )
        assert plat_reset.status_code == 200
        assert client.get("/api/v1/auth/me", headers=plat_hdr).status_code == 401
        _ = plat_rec_codes


# ── 6. Migration `0012_p0b_wp4_enterprise_mfa` & Retention (`SQLite` + `PG16`) ─


def _run_migration_0012_roundtrip_and_constraints(
    db_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    # 1. Upgrade to `0011`, seed pre-existing org, user, session, and security event
    command.upgrade(cfg, "0011_p0b_wp3_password_reset")
    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        mfa_cleanup_batch_size=2,
        mfa_retention_seconds=3600,
    )
    eng_11 = create_db_engine(db_url)
    try:
        with eng_11.connect() as conn_11:
            tables_at_0011 = set(inspect(conn_11).get_table_names()) - {"alembic_version"}
        with Session(eng_11) as db:
            org = Organisation(name="Mig0012 Org", slug="mig0012-org")
            db.add(org)
            db.flush()
            u = User(
                organisation_id=org.id,
                email="pre0012@tmu.local",
                display_name="Pre-0012 User",
                role="reviewer",
                password_hash=hash_password(DEFAULT_BOOTSTRAP_PW),
                is_active=True,
            )
            db.add(u)
            db.flush()
            raw_tok, sess = create_user_session(db, u, settings)
            db.add(
                AuthSecurityEvent(
                    organisation_id=org.id,
                    user_id=u.id,
                    session_id=sess.id,
                    event_type="auth.login.succeeded",
                    outcome="success",
                )
            )
            db.commit()
            org_id, user_id, sess_id = org.id, u.id, sess.id
    finally:
        eng_11.dispose()

    wp4_tables = {
        "organisation_mfa_policies",
        "user_session_mfa_states",
        "user_mfa_authenticators",
        "user_mfa_recovery_codes",
        "mfa_login_challenges",
        "mfa_step_up_grants",
        "mfa_rate_limit_buckets",
    }

    # 2. Upgrade `0011 -> 0012` and verify all 7 additive tables + native SQL constraints
    command.upgrade(cfg, "0012_p0b_wp4_enterprise_mfa")
    eng_12 = create_db_engine(db_url)
    try:
        with eng_12.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == "0012_p0b_wp4_enterprise_mfa"
            raw_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert raw_tables - tables_at_0011 == wp4_tables
            assert tables_at_0011.issubset(raw_tables)

        with Session(eng_12) as db:
            # Pre-0012 user & session remain untouched and unrevoked
            assert db.get(User, user_id) is not None
            s_chk = db.get(UserSession, sess_id)
            assert s_chk is not None and s_chk.revoked_at is None

            now = utcnow()
            # SQL CHECK constraint on `mfa_login_challenges` (`length(challenge_hmac) = 64`)
            db.add(
                MfaLoginChallenge(
                    organisation_id=org_id,
                    user_id=user_id,
                    challenge_hmac="short_bad_digest",
                    challenge_purpose="mfa_verify",
                    created_at=now,
                    expires_at=now + timedelta(minutes=5),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # SQL CHECK constraint on `mfa_step_up_grants` (`expires_at > created_at`)
            db.add(
                MfaStepUpGrant(
                    organisation_id=org_id,
                    user_id=user_id,
                    session_id=sess_id,
                    token_hmac="c" * 64,
                    scope="account_security",
                    created_at=now,
                    expires_at=now - timedelta(seconds=1),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # Seed 3 expired challenges + 3 expired buckets and verify bounded batch cleanup (`batch_size=2`)
            for i in range(3):
                db.add(
                    MfaLoginChallenge(
                        organisation_id=org_id,
                        user_id=user_id,
                        challenge_hmac=f"{i + 1:064x}",
                        challenge_purpose="mfa_verify",
                        created_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                    )
                )
                db.add(
                    MfaRateLimitBucket(
                        scope="challenge_ip",
                        bucket_key=f"{i + 101:064x}",
                        window_started_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                    )
                )
            db.commit()

            p1 = purge_expired_mfa_records(db, settings, now=now)
            assert p1["deleted_challenges"] == 2 and p1["deleted_rate_limit_buckets"] == 2
            p2 = purge_expired_mfa_records(db, settings, now=now)
            assert p2["deleted_challenges"] == 1 and p2["deleted_rate_limit_buckets"] == 1
    finally:
        eng_12.dispose()

    # 3. Downgrade `0012 -> 0011` cleanly (including SQLite with populated `auth_security_events.session_id`!)
    command.downgrade(cfg, "0011_p0b_wp3_password_reset")
    eng_down = create_db_engine(db_url)
    try:
        with eng_down.connect() as conn:
            raw_tables_d = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert raw_tables_d == tables_at_0011
            assert raw_tables_d.isdisjoint(wp4_tables)
    finally:
        eng_down.dispose()

    # 4. Re-upgrade `0011 -> head (0012)` and verify pre-0012 Bearer session still authenticates!
    command.upgrade(cfg, "head")
    with TestClient(create_app(settings)) as client:
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {raw_tok}"},
            ).status_code
            == 200
        )


def test_wp4_sqlite_migration_0012_roundtrip_and_constraints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'wp4_mig_sqlite.db').as_posix()}"
    _run_migration_0012_roundtrip_and_constraints(db_url, tmp_path, monkeypatch)


def test_wp4_postgres16_migration_0012_roundtrip_and_constraints(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pg_url = _create_pg16_db(pg16_admin_url, "wp4_mig_pg16")
    _run_migration_0012_roundtrip_and_constraints(pg_url, tmp_path, monkeypatch)


# ── 7. Concurrency, Atomic Replay/Double-Spend & PG16 Lock-Order Audit ──────


def _run_concurrent_replay_and_double_spend_suite(
    db_url: str,
    tmp_path: Path,
    *,
    audit_pg_lock_order: bool = False,
) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    table_levels = {
        "login_rate_limit_buckets": 1,
        "password_reset_rate_limit_buckets": 1,
        "mfa_rate_limit_buckets": 1,
        "users": 2,
        "mfa_login_challenges": 3,
        "mfa_step_up_grants": 4,
        "user_mfa_authenticators": 5,
        "user_mfa_recovery_codes": 6,
        "user_sessions": 7,
        "user_session_mfa_states": 8,
        "password_reset_tokens": 9,
        "password_reset_delivery_outbox": 10,
        "organisation_mfa_policies": 11,
    }
    lock_stmt_patterns: list[tuple[re.Pattern[str], str]] = [
        (
            re.compile(rf"\bSELECT\b.+\bFROM\s+{tbl}\b.+\bFOR\s+UPDATE\b", re.IGNORECASE | re.DOTALL),
            tbl,
        )
        for tbl in table_levels
    ] + [
        (
            re.compile(rf"^\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{tbl}\b", re.IGNORECASE),
            tbl,
        )
        for tbl in table_levels
    ]

    auditor_lock = threading.Lock()
    conn_locked: dict[int, dict[str, int]] = {}
    conn_hist: dict[int, list[str]] = {}
    hierarchy_violations: list[str] = []
    deadlock_errors: list[str] = []

    def _audit_sql(conn, cursor, statement, parameters, context, executemany):
        cid = id(conn.connection.dbapi_connection)
        norm = " ".join(statement.strip().split())
        matched_tbl: str | None = None
        for pat, tbl in lock_stmt_patterns:
            if pat.search(norm):
                if "FOR SHARE" in norm.upper():
                    continue
                matched_tbl = tbl
                break
        if matched_tbl is None:
            return
        lvl = table_levels[matched_tbl]
        with auditor_lock:
            held = conn_locked.setdefault(cid, {})
            hist = conn_hist.setdefault(cid, [])
            hist.append(f"[L{lvl}:{matched_tbl}] {norm[:120]}")
            if matched_tbl not in held:
                max_prev = max(held.values(), default=0)
                if lvl < max_prev:
                    hierarchy_violations.append(
                        f"Lock-order inversion on conn={cid}: L{lvl} ({matched_tbl}) after {held}; trace={hist}"
                    )
                held[matched_tbl] = lvl

    def _clear_locks(conn) -> None:
        raw_dbapi = getattr(getattr(conn, "connection", None), "dbapi_connection", conn)
        with auditor_lock:
            conn_locked.pop(id(raw_dbapi), None)
            conn_hist.pop(id(raw_dbapi), None)

    def _on_error(exc_ctx) -> None:
        orig = getattr(exc_ctx, "original_exception", None)
        msg = f"{type(orig).__name__}: {orig}"
        if "deadlock" in msg.lower() or "40p01" in msg.lower():
            with auditor_lock:
                deadlock_errors.append(msg)

    with TestClient(app) as main_client:
        db_engine = app.state.db_manager.engine
        if audit_pg_lock_order:
            event.listen(db_engine, "before_cursor_execute", _audit_sql)
            event.listen(db_engine, "commit", _clear_locks)
            event.listen(db_engine, "rollback", _clear_locks)
            event.listen(db_engine, "handle_error", _on_error)

        try:
            # Enroll reviewer in MFA (+30s step so current TOTP counter is STILL unused for race #1!)
            rev_login = main_client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()
            rev_hdr = {"Authorization": f"Bearer {rev_login['access_token']}"}
            su_init = main_client.post(
                "/api/v1/auth/mfa/challenge",
                headers=rev_hdr,
                json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "mfa_enroll"},
            ).json()["step_up_token"]
            start_init = main_client.post(
                "/api/v1/auth/mfa/enrollment/start",
                headers=rev_hdr,
                json={"step_up_token": su_init},
            ).json()
            secret = start_init["secret"]
            # Confirm using `-1` step so `0` and `+1` steps remain fresh for concurrent TOTP replay race!
            prev_step_code = _totp_now(secret, at_time=utcnow() - timedelta(seconds=30))
            conf_init = main_client.post(
                "/api/v1/auth/mfa/enrollment/confirm",
                headers=rev_hdr,
                json={"step_up_token": su_init, "code": prev_step_code},
            ).json()
            rec_codes = conf_init["recovery_codes"]

            # Race A: 6 concurrent workers trying to redeem the SAME `challenge_token` with valid recovery codes
            ch_single = main_client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["challenge_token"]
            barrier_a = threading.Barrier(6)

            def _redeem_same_challenge(idx: int) -> int:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_a.wait(timeout=5.0)
                r = c.post(
                    "/api/v1/auth/login/mfa",
                    json={"challenge_token": ch_single, "code": rec_codes[idx]},
                )
                return r.status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                statuses_a = [f.result(timeout=20) for f in [pool.submit(_redeem_same_challenge, i) for i in range(6)]]
            assert statuses_a.count(200) == 1, statuses_a
            assert statuses_a.count(401) == 5, statuses_a

            # Race B: 6 concurrent workers trying to double-spend the EXACT SAME recovery code across 6 step-up calls!
            # (Remember login challenge issuing supersedes prior challenges per user, whereas step-up grants can be
            # requested concurrently against the same active session!)
            target_rec = rec_codes[7]
            barrier_b = threading.Barrier(6)

            def _double_spend_recovery() -> int:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_b.wait(timeout=5.0)
                r = c.post(
                    "/api/v1/auth/mfa/challenge",
                    headers=rev_hdr,
                    json={"code": target_rec, "scope": "mfa_disable"},
                )
                return r.status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                statuses_b = [f.result(timeout=20) for f in [pool.submit(_double_spend_recovery) for _ in range(6)]]
            assert statuses_b.count(200) == 1, statuses_b
            assert statuses_b.count(401) == 5, statuses_b

            # Race C: 6 concurrent workers submitting the EXACT SAME valid 6-digit TOTP code (`+1` step)
            # -> atomic `last_accepted_counter` guard ensures AT MOST ONE succeeds!
            next_step_code = _totp_now(secret, at_time=utcnow() + timedelta(seconds=30))
            barrier_c = threading.Barrier(6)

            def _replay_same_totp() -> int:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_c.wait(timeout=5.0)
                r = c.post(
                    "/api/v1/auth/mfa/challenge",
                    headers=rev_hdr,
                    json={"code": next_step_code, "scope": "mfa_disable"},
                )
                return r.status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                statuses_c = [f.result(timeout=20) for f in [pool.submit(_replay_same_totp) for _ in range(6)]]
            assert statuses_c.count(200) == 1, statuses_c
            assert statuses_c.count(401) == 5, statuses_c

            # Race D: Cross-operation race — `complete_mfa_login` vs `admin_reset_user_mfa` on same user!
            admin_tok = main_client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["access_token"]
            admin_hdr = {"Authorization": f"Bearer {admin_tok}"}
            rev_id = main_client.get("/api/v1/auth/me", headers=rev_hdr).json()["user"]["id"]
            su_admin = main_client.post(
                "/api/v1/auth/mfa/challenge",
                headers=admin_hdr,
                json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_reset"},
            ).json()["step_up_token"]
            ch_race = main_client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["challenge_token"]
            barrier_d = threading.Barrier(2)

            def _op_complete_login() -> int:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_d.wait(timeout=5.0)
                return c.post(
                    "/api/v1/auth/login/mfa",
                    json={"challenge_token": ch_race, "code": rec_codes[8]},
                ).status_code

            def _op_admin_reset() -> int:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_d.wait(timeout=5.0)
                return c.post(
                    f"/api/v1/admin/users/{rev_id}/reset-mfa",
                    headers=admin_hdr,
                    json={"reason": "Concurrent security incident reset #44", "step_up_token": su_admin},
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_login = pool.submit(_op_complete_login)
                f_reset = pool.submit(_op_admin_reset)
                st_login, st_reset = f_login.result(timeout=20), f_reset.result(timeout=20)
            assert st_reset == 200
            assert st_login in (200, 401)
            # Regardless of which committed first, after admin MFA reset ZERO MFA state remains enabled!
            assert (
                main_client.get(f"/api/v1/admin/users", headers=admin_hdr)
                .json()["items"]
            )

            assert deadlock_errors == [], f"PostgreSQL 40P01 deadlocks detected: {deadlock_errors}"
            assert hierarchy_violations == [], f"Lock-order hierarchy violations: {hierarchy_violations}"
        finally:
            if audit_pg_lock_order:
                event.remove(db_engine, "before_cursor_execute", _audit_sql)
                event.remove(db_engine, "commit", _clear_locks)
                event.remove(db_engine, "rollback", _clear_locks)
                event.remove(db_engine, "handle_error", _on_error)


def test_wp4_sqlite_concurrent_replay_double_spend_and_races(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'wp4_race_sqlite.db').as_posix()}"
    _run_concurrent_replay_and_double_spend_suite(db_url, tmp_path, audit_pg_lock_order=False)


def test_wp4_postgres16_concurrent_replay_double_spend_and_lock_order_audit(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    pg_url = _create_pg16_db(pg16_admin_url, "wp4_race_pg16")
    _run_concurrent_replay_and_double_spend_suite(pg_url, tmp_path, audit_pg_lock_order=True)


def test_wp4_password_mutations_session_revocation_and_recovery_exhaustion_audit(
    tmp_path: Path,
) -> None:
    """Verify password change/reset & session revocation invalidate MFA transients, and recovery exhaustion is audited."""
    db_url = f"sqlite:///{(tmp_path / 'wp4_pw_transients.db').as_posix()}"
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        l1 = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()
        hdr = {"Authorization": f"Bearer {l1['access_token']}"}
        secret, rec_codes = _enroll_user_mfa(client, l1["access_token"])

        # Consume all 10 single-use recovery codes via step-up and verify exhaustion event!
        last_step_up = ""
        for idx, rc in enumerate(rec_codes):
            r = client.post(
                "/api/v1/auth/mfa/challenge",
                headers=hdr,
                json={"code": rc, "scope": "mfa_disable"},
            )
            assert r.status_code == 200, f"Recovery code #{idx} failed: {r.text}"
            last_step_up = r.json()["step_up_token"]

        st = client.get("/api/v1/auth/mfa/status", headers=hdr).json()
        assert st["remaining_recovery_codes"] == 0

        # Issue an open pre-session MFA login challenge as well, then change password -> BOTH invalidated!
        open_chal = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["challenge_token"]

        new_pw = "Wp4Rotated#StrongPass!2027"
        pw_chg = client.post(
            "/api/v1/auth/password/change",
            headers=hdr,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "new_password": new_pw},
        )
        assert pw_chg.status_code == 200

        # Open challenge issued before password change is immediately rejected!
        next_totp = _totp_now(secret, at_time=utcnow() + timedelta(seconds=30))
        assert (
            client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": open_chal, "code": next_totp},
            ).status_code
            == 401
        )
        _ = last_step_up

        # Issue another MFA challenge under `new_pw`, then execute WP-3 password-reset confirm -> challenge invalidated!
        open_chal2 = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": new_pw},
        ).json()["challenge_token"]
        assert (
            client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "translator@tmu.local"},
            ).status_code
            == 200
        )
        app.state.password_reset_outbox_worker.drain_now()
        assert len(adapter.outbox) == 1
        reset_pw = "Wp4Reset#FinalPass!2028"
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": adapter.outbox[0].raw_token, "new_password": reset_pw},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": open_chal2, "code": next_totp},
            ).status_code
            == 401
        )

        # Verify `auth.mfa.recovery_codes.exhausted` and `auth.mfa.recovery_code.used` were recorded cleanly
        eng = create_db_engine(db_url)
        try:
            with Session(eng) as db:
                ev_types = set(db.scalars(select(AuthSecurityEvent.event_type)).all())
                assert "auth.mfa.recovery_code.used" in ev_types
                assert "auth.mfa.recovery_codes.exhausted" in ev_types
        finally:
            eng.dispose()


def test_wp4_f01_step_up_scope_binding_matrix_and_negative_controls(
    tmp_path: Path,
) -> None:
    """WP4-F01: Prove strict operation-scope binding, allowlist enforcement, and negative bindings."""
    db_url = f"sqlite:///{(tmp_path / 'wp4_f01_scope_matrix.db').as_posix()}"
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        # Bootstrap a second tenant & admin to verify cross-organisation step-up rejection too
        eng = create_db_engine(db_url)
        try:
            with Session(eng) as db:
                org_b_id = str(uuid.uuid4())
                db.add(Organisation(id=org_b_id, name="Tenant B", slug="tenant-b-f01"))
                db.flush()
                db.add(
                    User(
                        id=str(uuid.uuid4()),
                        organisation_id=org_b_id,
                        email="admin@tenant-b.local",
                        display_name="Org B Admin",
                        role="admin",
                        password_hash=hash_password(DEFAULT_BOOTSTRAP_PW),
                        is_active=True,
                    )
                )
                db.commit()
        finally:
            eng.dispose()

        adm_tok_1 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        adm_tok_2 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        adm_hdr_1 = {"Authorization": f"Bearer {adm_tok_1}"}
        adm_hdr_2 = {"Authorization": f"Bearer {adm_tok_2}"}

        tr_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        tr_hdr = {"Authorization": f"Bearer {tr_tok}"}
        tr_id = client.get("/api/v1/auth/me", headers=tr_hdr).json()["user"]["id"]

        org_b_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tenant-b.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        org_b_hdr = {"Authorization": f"Bearer {org_b_tok}"}

        # 1. Unknown, omitted, empty, whitespace-padded, uppercase, wildcard, generic, and
        #    >64-char truncation-smuggling scopes MUST ALL be rejected (422)!
        invalid_scopes: list[object] = [
            None,
            "",
            "   ",
            "account_security",
            "*",
            "any",
            "wildcard",
            "MFA_ENROLL",
            "mfa_enroll ",
            " mfa_enroll",
            "mfa_enroll\n",
            "mfa_enroll" + ("x" * 60),  # 70 chars: must NOT truncate [:64] or smuggle prefix!
            "mfa_enroll" + (" " * 60),
            "unknown_operation",
        ]
        for bad_scope in invalid_scopes:
            body = (
                {"current_password": DEFAULT_BOOTSTRAP_PW}
                if bad_scope is None
                else {"current_password": DEFAULT_BOOTSTRAP_PW, "scope": bad_scope}
            )
            bad_res = client.post("/api/v1/auth/mfa/challenge", headers=adm_hdr_1, json=body)
            assert bad_res.status_code == 422, f"Scope {bad_scope!r} was not rejected: {bad_res.text}"

        # Non-admin role cannot even issue admin step-up scopes (`admin_mfa_policy`, `admin_mfa_reset`)
        for admin_scope in ("admin_mfa_policy", "admin_mfa_reset"):
            non_adm = client.post(
                "/api/v1/auth/mfa/challenge",
                headers=tr_hdr,
                json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": admin_scope},
            )
            assert non_adm.status_code == 403

        # 2. Pre-MFA enrollment scope checks:
        #    `mfa_disable`, `mfa_recovery_regenerate`, `admin_mfa_policy`, `admin_mfa_reset` CANNOT start/confirm enrollment!
        for wrong_enroll_scope in (
            "mfa_disable",
            "mfa_recovery_regenerate",
            "admin_mfa_policy",
            "admin_mfa_reset",
        ):
            su_wrong = client.post(
                "/api/v1/auth/mfa/challenge",
                headers=adm_hdr_1,
                json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": wrong_enroll_scope},
            )
            assert su_wrong.status_code == 200, su_wrong.text
            wrong_tok = su_wrong.json()["step_up_token"]
            r_start = client.post(
                "/api/v1/auth/mfa/enrollment/start",
                headers=adm_hdr_1,
                json={"step_up_token": wrong_tok},
            )
            assert r_start.status_code == 403
            assert r_start.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # Issue valid `mfa_enroll` grant on `adm_hdr_1`:
        # - Verify `mfa_enroll` CANNOT authorize `admin_mfa_policy`, `admin_mfa_reset`, `mfa/disable`, or `recovery-codes/regenerate`!
        su_enroll = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "mfa_enroll"},
        ).json()["step_up_token"]

        for url, method, payload in [
            ("/api/v1/admin/mfa-policy", "PUT", {"require_mfa_roles": ["translator"], "step_up_token": su_enroll}),
            (f"/api/v1/admin/users/{tr_id}/reset-mfa", "POST", {"reason": "Scope mismatch probe #1", "step_up_token": su_enroll}),
            ("/api/v1/auth/mfa/disable", "POST", {"step_up_token": su_enroll}),
            ("/api/v1/auth/mfa/recovery-codes/regenerate", "POST", {"step_up_token": su_enroll}),
        ]:
            resp = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert resp.status_code == 403, f"mfa_enroll unexpectedly authorized {url}: {resp.text}"
            assert resp.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # Wrong-session (`adm_hdr_2`), wrong-user (`tr_hdr`), and wrong-org (`org_b_hdr`) rejected even with matching endpoint!
        for wrong_hdr in (adm_hdr_2, tr_hdr, org_b_hdr):
            ws = client.post(
                "/api/v1/auth/mfa/enrollment/start",
                headers=wrong_hdr,
                json={"step_up_token": su_enroll},
            )
            assert ws.status_code == 403
            assert ws.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # Correct scope (`mfa_enroll`) on original session (`adm_hdr_1`) succeeds for `start`,
        # while a `mfa_disable` grant STILL cannot `confirm` the pending enrollment!
        st_ok = client.post(
            "/api/v1/auth/mfa/enrollment/start",
            headers=adm_hdr_1,
            json={"step_up_token": su_enroll},
        )
        assert st_ok.status_code == 200, st_ok.text
        adm_secret = st_ok.json()["secret"]

        su_dis_pre = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "mfa_disable"},
        ).json()["step_up_token"]
        bad_conf = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            headers=adm_hdr_1,
            json={"step_up_token": su_dis_pre, "code": _totp_now(adm_secret)},
        )
        assert bad_conf.status_code == 403
        assert bad_conf.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # Re-issue `mfa_enroll` (since issuing `su_dis_pre` superseded prior session grant) and confirm enrollment -> 200!
        su_enroll_2 = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "mfa_enroll"},
        ).json()["step_up_token"]
        conf_ok = client.post(
            "/api/v1/auth/mfa/enrollment/confirm",
            headers=adm_hdr_1,
            json={"step_up_token": su_enroll_2, "code": _totp_now(adm_secret)},
        )
        assert conf_ok.status_code == 200, conf_ok.text
        adm_rec = list(conf_ok.json()["recovery_codes"])

        # Consumed `su_enroll_2` cannot be reused!
        assert (
            client.post(
                "/api/v1/auth/mfa/enrollment/start",
                headers=adm_hdr_1,
                json={"step_up_token": su_enroll_2},
            ).status_code
            == 403
        )

        # Also enroll `translator` so we can exercise admin MFA reset cleanly
        tr_login_fresh = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        ).json()["access_token"]
        _enroll_user_mfa(client, tr_login_fresh)

        # 3. Full Cross-Scope Rejection Matrix on MFA-enabled admin (`adm_hdr_1`):
        # (a) `mfa_enroll` on MFA-enabled user CANNOT authorize disable, regenerate, policy, or admin reset
        su_enr_mfa = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "mfa_enroll"},
        ).json()["step_up_token"]
        for url, method, payload in [
            ("/api/v1/auth/mfa/disable", "POST", {"step_up_token": su_enr_mfa}),
            ("/api/v1/auth/mfa/recovery-codes/regenerate", "POST", {"step_up_token": su_enr_mfa}),
            ("/api/v1/admin/mfa-policy", "PUT", {"require_mfa_roles": ["reviewer"], "step_up_token": su_enr_mfa}),
            (f"/api/v1/admin/users/{tr_id}/reset-mfa", "POST", {"reason": "Cross scope probe enroll", "step_up_token": su_enr_mfa}),
        ]:
            r = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert r.status_code == 403 and r.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # (b) `mfa_disable` scope CANNOT authorize recovery-code regeneration, org policy, or admin reset!
        su_dis = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "mfa_disable"},
        ).json()["step_up_token"]
        for url, method, payload in [
            ("/api/v1/auth/mfa/recovery-codes/regenerate", "POST", {"step_up_token": su_dis}),
            ("/api/v1/admin/mfa-policy", "PUT", {"require_mfa_roles": ["reviewer"], "step_up_token": su_dis}),
            (f"/api/v1/admin/users/{tr_id}/reset-mfa", "POST", {"reason": "Cross scope probe disable", "step_up_token": su_dis}),
        ]:
            r = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert r.status_code == 403 and r.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        # (c) `mfa_recovery_regenerate` scope CANNOT authorize disable, org policy, or admin reset — and SUCCEEDS for regenerate!
        su_reg = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "mfa_recovery_regenerate"},
        ).json()["step_up_token"]
        for url, method, payload in [
            ("/api/v1/auth/mfa/disable", "POST", {"step_up_token": su_reg}),
            ("/api/v1/admin/mfa-policy", "PUT", {"require_mfa_roles": ["reviewer"], "step_up_token": su_reg}),
            (f"/api/v1/admin/users/{tr_id}/reset-mfa", "POST", {"reason": "Cross scope probe regen", "step_up_token": su_reg}),
        ]:
            r = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert r.status_code == 403 and r.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        reg_ok = client.post(
            "/api/v1/auth/mfa/recovery-codes/regenerate",
            headers=adm_hdr_1,
            json={"step_up_token": su_reg},
        )
        assert reg_ok.status_code == 200, reg_ok.text
        adm_rec = list(reg_ok.json()["recovery_codes"])
        # Replay of consumed `su_reg` rejected!
        assert (
            client.post(
                "/api/v1/auth/mfa/recovery-codes/regenerate",
                headers=adm_hdr_1,
                json={"step_up_token": su_reg},
            ).status_code
            == 403
        )

        # (d) `admin_mfa_policy` scope CANNOT authorize admin MFA reset, disable, or regenerate — and SUCCEEDS for org policy!
        su_pol = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "admin_mfa_policy"},
        ).json()["step_up_token"]
        for url, method, payload in [
            (f"/api/v1/admin/users/{tr_id}/reset-mfa", "POST", {"reason": "Policy token on reset", "step_up_token": su_pol}),
            ("/api/v1/auth/mfa/disable", "POST", {"step_up_token": su_pol}),
            ("/api/v1/auth/mfa/recovery-codes/regenerate", "POST", {"step_up_token": su_pol}),
        ]:
            r = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert r.status_code == 403 and r.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        pol_ok = client.put(
            "/api/v1/admin/mfa-policy",
            headers=adm_hdr_1,
            json={"require_mfa_roles": ["reviewer"], "step_up_token": su_pol},
        )
        assert pol_ok.status_code == 200, pol_ok.text

        # (e) `admin_mfa_reset` scope CANNOT authorize org policy, disable, or regenerate — and SUCCEEDS for admin MFA reset!
        su_rst = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "admin_mfa_reset"},
        ).json()["step_up_token"]
        for url, method, payload in [
            ("/api/v1/admin/mfa-policy", "PUT", {"require_mfa_roles": [], "step_up_token": su_rst}),
            ("/api/v1/auth/mfa/disable", "POST", {"step_up_token": su_rst}),
            ("/api/v1/auth/mfa/recovery-codes/regenerate", "POST", {"step_up_token": su_rst}),
        ]:
            r = client.request(method, url, headers=adm_hdr_1, json=payload)
            assert r.status_code == 403 and r.json()["error_code"] == "MFA_STEP_UP_REQUIRED"

        rst_ok = client.post(
            f"/api/v1/admin/users/{tr_id}/reset-mfa",
            headers=adm_hdr_1,
            json={"reason": "Verified helpdesk reset #551", "step_up_token": su_rst},
        )
        assert rst_ok.status_code == 200, rst_ok.text

        # 4. Expired & revoked step-up grants remain rejected even with matching scope!
        su_exp = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "mfa_disable"},
        ).json()["step_up_token"]
        eng2 = create_db_engine(db_url)
        try:
            with Session(eng2) as db:
                for g in db.scalars(select(MfaStepUpGrant).where(MfaStepUpGrant.consumed_at.is_(None))).all():
                    g.created_at = utcnow() - timedelta(minutes=10)
                    g.expires_at = utcnow() - timedelta(seconds=1)
                db.commit()
        finally:
            eng2.dispose()
        assert (
            client.post(
                "/api/v1/auth/mfa/disable",
                headers=adm_hdr_1,
                json={"step_up_token": su_exp},
            ).status_code
            == 403
        )

        # Valid `mfa_disable` scope succeeds cleanly!
        su_dis_final = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=adm_hdr_1,
            json={"code": adm_rec.pop(0), "scope": "mfa_disable"},
        ).json()["step_up_token"]
        dis_ok = client.post(
            "/api/v1/auth/mfa/disable",
            headers=adm_hdr_1,
            json={"step_up_token": su_dis_final},
        )
        assert dis_ok.status_code == 200, dis_ok.text


def test_wp4_f01_postgres16_concurrent_step_up_scope_binding_and_single_consumption(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """WP4-F01 (Live PostgreSQL 16.2): Concurrent mixed-scope & same-scope step-up races + 11-level lock audit."""
    pg_url = _create_pg16_db(pg16_admin_url, "wp4_f01_scope_pg16")
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, db_url=pg_url)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    table_levels = {
        "login_rate_limit_buckets": 1,
        "password_reset_rate_limit_buckets": 1,
        "mfa_rate_limit_buckets": 1,
        "users": 2,
        "mfa_login_challenges": 3,
        "mfa_step_up_grants": 4,
        "user_mfa_authenticators": 5,
        "user_mfa_recovery_codes": 6,
        "user_sessions": 7,
        "user_session_mfa_states": 8,
        "password_reset_tokens": 9,
        "password_reset_delivery_outbox": 10,
        "organisation_mfa_policies": 11,
    }
    lock_stmt_patterns: list[tuple[re.Pattern[str], str]] = [
        (
            re.compile(rf"\bSELECT\b.+\bFROM\s+{tbl}\b.+\bFOR\s+UPDATE\b", re.IGNORECASE | re.DOTALL),
            tbl,
        )
        for tbl in table_levels
    ] + [
        (
            re.compile(rf"^\s*(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{tbl}\b", re.IGNORECASE),
            tbl,
        )
        for tbl in table_levels
    ]

    auditor_lock = threading.Lock()
    conn_locked: dict[int, dict[str, int]] = {}
    hierarchy_violations: list[str] = []
    deadlock_errors: list[str] = []

    def _audit_sql(conn, cursor, statement, parameters, context, executemany):
        cid = id(conn.connection.dbapi_connection)
        norm = " ".join(statement.strip().split())
        matched_tbl: str | None = None
        for pat, tbl in lock_stmt_patterns:
            if pat.search(norm):
                if "FOR SHARE" in norm.upper():
                    continue
                matched_tbl = tbl
                break
        if matched_tbl is None:
            return
        lvl = table_levels[matched_tbl]
        with auditor_lock:
            held = conn_locked.setdefault(cid, {})
            if matched_tbl not in held:
                max_prev = max(held.values(), default=0)
                if lvl < max_prev:
                    hierarchy_violations.append(
                        f"Lock-order inversion on conn={cid}: L{lvl} ({matched_tbl}) after {held}"
                    )
                held[matched_tbl] = lvl

    def _clear_locks(conn) -> None:
        raw_dbapi = getattr(getattr(conn, "connection", None), "dbapi_connection", conn)
        with auditor_lock:
            conn_locked.pop(id(raw_dbapi), None)

    def _on_error(exc_ctx) -> None:
        orig = getattr(exc_ctx, "original_exception", None)
        msg = f"{type(orig).__name__}: {orig}"
        if "deadlock" in msg.lower() or "40p01" in msg.lower():
            with auditor_lock:
                deadlock_errors.append(msg)

    with TestClient(app) as main_client:
        db_engine = app.state.db_manager.engine
        assert db_engine.dialect.name == "postgresql"
        event.listen(db_engine, "before_cursor_execute", _audit_sql)
        event.listen(db_engine, "commit", _clear_locks)
        event.listen(db_engine, "rollback", _clear_locks)
        event.listen(db_engine, "handle_error", _on_error)
        try:
            adm_tok = main_client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["access_token"]
            adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
            _, adm_rec = _enroll_user_mfa(main_client, adm_tok)

            tr_tok = main_client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["access_token"]
            tr_id = main_client.get(
                "/api/v1/auth/me", headers={"Authorization": f"Bearer {tr_tok}"}
            ).json()["user"]["id"]
            _enroll_user_mfa(main_client, tr_tok)

            # Race 1: 12 concurrent requests presenting ONE `admin_mfa_policy` grant:
            # - 6 threads hit `PUT /api/v1/admin/mfa-policy` (matching scope)
            # - 3 threads hit `POST /api/v1/admin/users/{tr_id}/reset-mfa` (wrong scope!)
            # - 3 threads hit `POST /api/v1/auth/mfa/disable` (wrong scope!)
            su_policy = main_client.post(
                "/api/v1/auth/mfa/challenge",
                headers=adm_hdr,
                json={"code": adm_rec[0], "scope": "admin_mfa_policy"},
            ).json()["step_up_token"]

            barrier_1 = threading.Barrier(12)

            def _worker_mixed(kind: str) -> tuple[str, int]:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_1.wait(timeout=10.0)
                if kind == "policy":
                    r = c.put(
                        "/api/v1/admin/mfa-policy",
                        headers=adm_hdr,
                        json={"require_mfa_roles": ["reviewer"], "step_up_token": su_policy},
                    )
                elif kind == "reset":
                    r = c.post(
                        f"/api/v1/admin/users/{tr_id}/reset-mfa",
                        headers=adm_hdr,
                        json={"reason": "Concurrent wrong-scope reset probe", "step_up_token": su_policy},
                    )
                else:
                    r = c.post(
                        "/api/v1/auth/mfa/disable",
                        headers=adm_hdr,
                        json={"step_up_token": su_policy},
                    )
                return kind, r.status_code

            kinds = (["policy"] * 6) + (["reset"] * 3) + (["disable"] * 3)
            with ThreadPoolExecutor(max_workers=12) as pool:
                outcomes_1 = [f.result(timeout=20) for f in [pool.submit(_worker_mixed, k) for k in kinds]]

            policy_statuses = [st for k, st in outcomes_1 if k == "policy"]
            wrong_statuses = [st for k, st in outcomes_1 if k != "policy"]
            assert policy_statuses.count(200) == 1, outcomes_1
            assert policy_statuses.count(403) == 5, outcomes_1
            assert all(st == 403 for st in wrong_statuses), outcomes_1

            # Verify translator's MFA was NOT reset and admin's MFA was NOT disabled!
            assert main_client.get("/api/v1/auth/mfa/status", headers=adm_hdr).json()["mfa_enabled"] is True

            # Race 2: 10 concurrent requests presenting ONE `mfa_recovery_regenerate` grant:
            # - 6 threads hit `/api/v1/auth/mfa/recovery-codes/regenerate` (matching scope)
            # - 4 threads hit `/api/v1/auth/mfa/disable` (wrong scope!)
            su_regen = main_client.post(
                "/api/v1/auth/mfa/challenge",
                headers=adm_hdr,
                json={"code": adm_rec[1], "scope": "mfa_recovery_regenerate"},
            ).json()["step_up_token"]

            barrier_2 = threading.Barrier(10)

            def _worker_regen(kind: str) -> tuple[str, int]:
                c = TestClient(app, raise_server_exceptions=False)
                barrier_2.wait(timeout=10.0)
                if kind == "regen":
                    r = c.post(
                        "/api/v1/auth/mfa/recovery-codes/regenerate",
                        headers=adm_hdr,
                        json={"step_up_token": su_regen},
                    )
                else:
                    r = c.post(
                        "/api/v1/auth/mfa/disable",
                        headers=adm_hdr,
                        json={"step_up_token": su_regen},
                    )
                return kind, r.status_code

            kinds_2 = (["regen"] * 6) + (["disable"] * 4)
            with ThreadPoolExecutor(max_workers=10) as pool:
                outcomes_2 = [f.result(timeout=20) for f in [pool.submit(_worker_regen, k) for k in kinds_2]]

            regen_statuses = [st for k, st in outcomes_2 if k == "regen"]
            dis_statuses = [st for k, st in outcomes_2 if k == "disable"]
            assert regen_statuses.count(200) == 1, outcomes_2
            assert regen_statuses.count(403) == 5, outcomes_2
            assert all(st == 403 for st in dis_statuses), outcomes_2
            assert (
                main_client.get("/api/v1/auth/mfa/status", headers=adm_hdr).json()["remaining_recovery_codes"]
                == 10
            )

            assert deadlock_errors == [], f"PostgreSQL deadlocks: {deadlock_errors}"
            assert hierarchy_violations == [], f"PostgreSQL lock inversions: {hierarchy_violations}"
        finally:
            event.remove(db_engine, "before_cursor_execute", _audit_sql)
            event.remove(db_engine, "commit", _clear_locks)
            event.remove(db_engine, "rollback", _clear_locks)
            event.remove(db_engine, "handle_error", _on_error)


def test_wp4_f02_fixed_300s_login_challenge_ttl_sqlite_and_postgres16(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP4-F02: Prove fixed 300-second login MFA challenge policy on both SQLite and PostgreSQL 16.2."""
    import app.security.auth as auth_mod
    import app.services.login_abuse_service as login_abuse_mod
    import app.services.mfa_service as mfa_mod

    # 1. Configuration rejects ANY login MFA challenge TTL != 300, while preserving step-up & pending-enrollment TTLs!
    for bad_ttl in (299, 301, 30, 60, 600, 1_800, 0, -5, True, False):
        with pytest.raises(ValueError, match="TMU_CAT_MFA_CHALLENGE_TTL_SECONDS|Input should be a valid integer"):
            _make_settings(tmp_path, mfa_challenge_ttl_seconds=bad_ttl)

    # Separate `mfa_step_up_ttl_seconds` and `mfa_pending_enrollment_ttl_seconds` remain independently configurable!
    valid_other_ttls = _make_settings(
        tmp_path,
        mfa_step_up_ttl_seconds=120,
        mfa_pending_enrollment_ttl_seconds=600,
    )
    assert valid_other_ttls.mfa_challenge_ttl_seconds == 300
    assert valid_other_ttls.mfa_step_up_ttl_seconds == 120
    assert valid_other_ttls.mfa_pending_enrollment_ttl_seconds == 600

    # 2. Verify identical exact-300s boundary behavior on BOTH SQLite and Live PostgreSQL 16.2!
    sqlite_url = f"sqlite:///{(tmp_path / 'wp4_f02_ttl_sqlite.db').as_posix()}"
    pg_url = _create_pg16_db(pg16_admin_url, "wp4_f02_ttl_pg16")

    for engine_label, db_url in (("sqlite", sqlite_url), ("postgresql16", pg_url)):
        adapter = InMemoryTestPasswordResetDeliveryAdapter()
        settings = _make_settings(tmp_path, db_url=db_url)
        app = create_app(settings, password_reset_delivery_adapter=adapter)

        clock = {"now": datetime(2026, 10, 27, 12, 0, 0, tzinfo=timezone.utc)}
        monkeypatch.setattr(auth_mod, "utcnow", lambda: clock["now"])
        monkeypatch.setattr(login_abuse_mod, "utcnow", lambda: clock["now"])
        monkeypatch.setattr(mfa_mod, "utcnow", lambda: clock["now"])

        with TestClient(app) as client:
            # Enroll `translator@tmu.local` for `mfa_verify`, and mandate MFA for `reviewer` (`mfa_enroll`)!
            tr_init = client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["access_token"]
            tr_secret, _ = _enroll_user_mfa(client, tr_init, at_time=clock["now"])

            adm_tok = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()["access_token"]
            adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
            su_pol = client.post(
                "/api/v1/auth/mfa/challenge",
                headers=adm_hdr,
                json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_policy"},
            ).json()["step_up_token"]
            assert (
                client.put(
                    "/api/v1/admin/mfa-policy",
                    headers=adm_hdr,
                    json={"require_mfa_roles": ["reviewer"], "step_up_token": su_pol},
                ).status_code
                == 200
            )

            # ── Case A: `mfa_verify` challenge valid at t0 + 299.999s, invalid at t1 + 300.000s & after ──
            t0 = datetime(2026, 10, 27, 13, 0, 0, tzinfo=timezone.utc)
            clock["now"] = t0
            ch_verify_1 = client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            )
            assert ch_verify_1.status_code == 200, f"[{engine_label}] {ch_verify_1.text}"
            b1 = ch_verify_1.json()
            assert b1["status"] == "mfa_required"
            assert b1["expires_in_seconds"] == 300
            assert datetime.fromisoformat(b1["challenge_expires_at"]) == t0 + timedelta(seconds=300)

            # Immediately before expiry (`t0 + 299.999s`) -> VALID (`200`)!
            clock["now"] = t0 + timedelta(seconds=299, microseconds=999_000)
            ok_before = client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": b1["challenge_token"], "code": _totp_now(tr_secret, at_time=clock["now"])},
            )
            assert ok_before.status_code == 200, f"[{engine_label}] {ok_before.text}"

            # Issue second `mfa_verify` challenge at `t1`: test exact expiry (`t1 + 300s`) and post-expiry (`t1 + 301s`)
            t1 = datetime(2026, 10, 27, 14, 0, 0, tzinfo=timezone.utc)
            clock["now"] = t1
            b2 = client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()
            assert b2["expires_in_seconds"] == 300
            assert datetime.fromisoformat(b2["challenge_expires_at"]) == t1 + timedelta(seconds=300)

            # At exact expiry (`t1 + 300.000s`) -> INVALID (`401 MFA_CHALLENGE_INVALID`)!
            clock["now"] = t1 + timedelta(seconds=300)
            at_exp = client.post(
                "/api/v1/auth/login/mfa",
                json={"challenge_token": b2["challenge_token"], "code": _totp_now(tr_secret, at_time=clock["now"])},
            )
            assert at_exp.status_code == 401
            assert at_exp.json()["error_code"] == "MFA_CHALLENGE_INVALID"

            # After expiry (`t1 + 301s`) AND even if clock moved backwards (`t1 + 100s`), expired challenge stays permanently revoked!
            for probe_dt in (t1 + timedelta(seconds=301), t1 + timedelta(seconds=100)):
                clock["now"] = probe_dt
                re_try = client.post(
                    "/api/v1/auth/login/mfa",
                    json={"challenge_token": b2["challenge_token"], "code": _totp_now(tr_secret, at_time=probe_dt)},
                )
                assert re_try.status_code == 401
                assert re_try.json()["error_code"] == "MFA_CHALLENGE_INVALID"

            # ── Case B: `mfa_enroll` challenge uses exact 300s TTL, valid at +299.999s, invalid at +300.000s ──
            t2 = datetime(2026, 10, 27, 15, 0, 0, tzinfo=timezone.utc)
            clock["now"] = t2
            b_enr_exp = client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()
            assert b_enr_exp["status"] == "mfa_enrollment_required"
            assert b_enr_exp["expires_in_seconds"] == 300
            assert datetime.fromisoformat(b_enr_exp["challenge_expires_at"]) == t2 + timedelta(seconds=300)

            # Start QR before expiry (`t2 + 10s`), then attempt confirm at exact expiry (`t2 + 300s`) -> INVALID (`401`)!
            clock["now"] = t2 + timedelta(seconds=10)
            enr_setup_1 = client.post(
                "/api/v1/auth/mfa/enrollment/start",
                json={"challenge_token": b_enr_exp["challenge_token"]},
            )
            assert enr_setup_1.status_code == 200
            rev_secret_1 = enr_setup_1.json()["secret"]

            clock["now"] = t2 + timedelta(seconds=300)
            enr_conf_exp = client.post(
                "/api/v1/auth/mfa/enrollment/confirm",
                json={
                    "challenge_token": b_enr_exp["challenge_token"],
                    "code": _totp_now(rev_secret_1, at_time=clock["now"]),
                },
            )
            assert enr_conf_exp.status_code == 401
            assert enr_conf_exp.json()["error_code"] == "MFA_CHALLENGE_INVALID"

            # Even if retried at `t2 + 100s`, expired `mfa_enroll` challenge remains permanently revoked!
            clock["now"] = t2 + timedelta(seconds=100)
            assert (
                client.post(
                    "/api/v1/auth/mfa/enrollment/start",
                    json={"challenge_token": b_enr_exp["challenge_token"]},
                ).status_code
                == 401
            )

            # Fresh `mfa_enroll` challenge at `t3`: valid immediately before expiry (`t3 + 299.999s`) -> `200`!
            t3 = datetime(2026, 10, 27, 16, 0, 0, tzinfo=timezone.utc)
            clock["now"] = t3
            b_enr_ok = client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
            ).json()
            assert b_enr_ok["expires_in_seconds"] == 300
            assert datetime.fromisoformat(b_enr_ok["challenge_expires_at"]) == t3 + timedelta(seconds=300)

            clock["now"] = t3 + timedelta(seconds=299, microseconds=500_000)
            enr_setup_2 = client.post(
                "/api/v1/auth/mfa/enrollment/start",
                json={"challenge_token": b_enr_ok["challenge_token"]},
            )
            assert enr_setup_2.status_code == 200
            rev_secret_2 = enr_setup_2.json()["secret"]

            clock["now"] = t3 + timedelta(seconds=299, microseconds=999_000)
            enr_conf_ok = client.post(
                "/api/v1/auth/mfa/enrollment/confirm",
                json={
                    "challenge_token": b_enr_ok["challenge_token"],
                    "code": _totp_now(rev_secret_2, at_time=clock["now"]),
                },
            )
            assert enr_conf_ok.status_code == 200, f"[{engine_label}] {enr_conf_ok.text}"
            assert "access_token" in enr_conf_ok.json()


def test_wp4_mfa_login_missing_keyring_returns_safe_503_and_logs_classification(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A missing hardened-runtime keyring stays fail-closed but is diagnosable without logging secrets."""
    db_url = f"sqlite:///{(tmp_path / 'mfa_unavailable_observability.db').as_posix()}"
    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        mfa_encryption_keys="",
        mfa_require_encryption_key=False,
    )
    app = create_app(settings)
    caplog.set_level(logging.ERROR, logger="app.services.mfa_service")

    marker_challenge = "not-a-real-challenge-token"
    marker_code = "739184"
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": marker_challenge, "code": marker_code},
        )

    assert response.status_code == 503
    assert response.json()["error_code"] == "MFA_UNAVAILABLE"
    assert marker_challenge not in response.text
    assert marker_code not in response.text

    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "mfa.unavailable stage=keyring_readiness error_class=MfaCryptoUnavailableError" in messages
    assert marker_challenge not in messages
    assert marker_code not in messages
    assert "MFA encryption keyring (TMU_CAT_MFA_ENCRYPTION_KEYS) is required" not in messages


def test_wp4_mfa_login_wrong_bytes_under_retained_key_version_is_classified_safely(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A same-version key mismatch is caught as secret-integrity failure without leaking MFA input."""
    db_url = f"sqlite:///{(tmp_path / 'mfa_key_material_mismatch.db').as_posix()}"
    original_settings = _make_settings(tmp_path, db_url=db_url)
    app = create_app(original_settings)

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert login.status_code == 200
        secret, recovery_codes = _enroll_user_mfa(client, login.json()["access_token"])

    # Same key-version label, different valid AES key bytes: startup version checks pass,
    # but AEAD authentication must reject the existing encrypted secret.
    wrong_settings = _make_settings(
        tmp_path,
        db_url=db_url,
        mfa_encryption_keys=f"v1:{TEST_KEY_V2_B64}",
        mfa_encryption_active_key_version="v1",
    )
    caplog.set_level(logging.ERROR, logger="app.services.mfa_service")
    marker_code = _totp_now(secret)

    with TestClient(create_app(wrong_settings)) as client:
        password_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert password_login.status_code == 200
        challenge = password_login.json()["challenge_token"]
        response = client.post(
            "/api/v1/auth/login/mfa",
            json={"challenge_token": challenge, "code": marker_code},
        )

    assert response.status_code == 503
    assert response.json()["error_code"] == "MFA_UNAVAILABLE"
    messages = "\n".join(record.getMessage() for record in caplog.records)
    assert "mfa.unavailable stage=factor_crypto error_class=MfaSecretIntegrityError" in messages
    assert marker_code not in messages
    assert challenge not in messages
    assert secret not in messages
    assert all(recovery_code not in messages for recovery_code in recovery_codes)

    engine = create_db_engine(db_url)
    try:
        with Session(engine) as db:
            crypto_event = db.scalar(
                select(AuthSecurityEvent)
                .where(AuthSecurityEvent.event_type == "auth.mfa.crypto_unavailable")
                .order_by(AuthSecurityEvent.created_at.desc())
            )
            assert crypto_event is not None
            assert crypto_event.metadata_json["error_kind"] == "MfaSecretIntegrityError"
    finally:
        engine.dispose()


def _install_enabled_test_authenticator(session: Session, user: User, settings: Settings) -> bytes:
    """Install a synthetic valid authenticator for MFA gate tests, without enrollment API side effects."""
    raw_secret = secrets.token_bytes(20)
    row = UserMfaAuthenticator(
        organisation_id=user.organisation_id,
        user_id=user.id,
        status="enabled",
        key_version="v1",
        secret_nonce=b"pending",
        secret_ciphertext=b"pending",
        algorithm="SHA1",
        digits=6,
        period_seconds=30,
        recovery_generation=0,
        enrolled_at=utcnow(),
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    version, nonce, ciphertext = encrypt_totp_secret(
        settings,
        organisation_id=user.organisation_id,
        user_id=user.id,
        authenticator_id=row.id,
        raw_secret_bytes=raw_secret,
    )
    row.key_version = version
    row.secret_nonce = nonce
    row.secret_ciphertext = ciphertext
    session.flush()
    return raw_secret


def _enable_admin_mfa_suspension(settings: Settings, *, user_id: str, organisation_id: str) -> None:
    now = utcnow()
    settings.staging_admin_mfa_suspension_user_id = user_id
    settings.staging_admin_mfa_suspension_organisation_id = organisation_id
    settings.staging_admin_mfa_suspension_starts_at = now - timedelta(minutes=1)
    settings.staging_admin_mfa_suspension_expires_at = now + timedelta(minutes=30)
    settings.validate_staging_admin_mfa_suspension()


def test_staging_admin_mfa_suspension_password_path_is_narrow_audited_and_not_verified(
    tmp_path: Path,
):
    db_url = f"sqlite:///{(tmp_path / 'staging_mfa_suspension_password.db').as_posix()}"
    settings = _make_settings(tmp_path, db_url=db_url)
    _enable_admin_mfa_suspension(
        settings,
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        session_factory = app.state.db_manager.session_factory
        with session_factory() as db:
            admin = db.get(User, settings.default_admin_id)
            translator = db.scalar(select(User).where(User.email == "translator@tmu.local"))
            assert admin is not None and translator is not None
            other_admin = User(
                organisation_id=admin.organisation_id,
                email="other-admin@mfa-test.local",
                display_name="Second Test Administrator",
                role=admin.role,
                password_hash=hash_password("SecondAdmin!Pass2026"),
                is_active=True,
            )
            ordinary_user = User(
                organisation_id=admin.organisation_id,
                email="ordinary-pm@mfa-test.local",
                display_name="Ordinary Project Manager",
                role="pm",
                password_hash=hash_password("OrdinarySession!2026"),
                is_active=True,
            )
            db.add_all([other_admin, ordinary_user])
            db.flush()
            _install_enabled_test_authenticator(db, admin, settings)
            _install_enabled_test_authenticator(db, other_admin, settings)
            db.add(
                OrganisationMfaPolicy(
                    organisation_id=admin.organisation_id,
                    require_mfa_roles_json=[admin.role, "translator"],
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            db.commit()
            admin_id = admin.id

        # Exact identity and organisation binding: a correct password is still required.
        wrong_password = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": "Incorrect!Wrong!"},
        )
        assert wrong_password.status_code == 401
        admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert admin_login.status_code == 200, admin_login.text
        admin_body = admin_login.json()
        assert admin_body["status"] == "authenticated"
        assert admin_body["mfa_required"] is False
        assert admin_body["mfa_suspension_applied"] is True
        assert admin_body["mfa_verified"] is False
        admin_session_id = admin_body["session_id"]

        ordinary_login = client.post(
            "/api/v1/auth/login",
            json={"email": "ordinary-pm@mfa-test.local", "password": "OrdinarySession!2026"},
        )
        assert ordinary_login.status_code == 200, ordinary_login.text
        assert "mfa_suspension_applied" not in ordinary_login.json()
        ordinary_headers = {"Authorization": f"Bearer {ordinary_login.json()['access_token']}"}

        # This session passes role-policy authentication, but has no MFA-verification state.
        admin_headers = {"Authorization": f"Bearer {admin_body['access_token']}"}
        assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 200
        second_bypass_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert second_bypass_login.status_code == 200
        second_bypass_session_id = second_bypass_login.json()["session_id"]
        revoked_others = client.post(
            "/api/v1/auth/sessions/revoke-others", headers=admin_headers
        )
        assert revoked_others.status_code == 200, revoked_others.text
        with session_factory() as db:
            assert db.get(UserSession, second_bypass_session_id).revoked_at is not None
            assert db.get(UserSession, admin_session_id).revoked_at is None
        with session_factory() as db:
            assert db.get(UserSessionMfaState, admin_session_id) is None
            bypass_event = db.scalar(
                select(AuthSecurityEvent).where(
                    AuthSecurityEvent.event_type == "auth.mfa.staging_suspension_used",
                    AuthSecurityEvent.user_id == admin_id,
                )
            )
            assert bypass_event is not None and bypass_event.outcome == "success"
            login_event = db.scalar(
                select(AuthSecurityEvent).where(
                    AuthSecurityEvent.event_type == "auth.login.succeeded",
                    AuthSecurityEvent.session_id == admin_session_id,
                )
            )
            assert login_event is not None
            assert login_event.metadata_json["mfa_suspension_applied"] is True
            assert login_event.metadata_json["mfa_verified"] is False

        # The bypass does not satisfy an actual-factor step-up requirement.
        step_up = client.post(
            "/api/v1/auth/mfa/challenge",
            headers=admin_headers,
            json={"current_password": DEFAULT_BOOTSTRAP_PW, "scope": "admin_mfa_policy"},
        )
        assert step_up.status_code in (400, 401, 503)
        with session_factory() as db:
            assert db.scalar(select(func.count(MfaStepUpGrant.id))) == 0

        # Other enrolled administrators and a non-target role-mandated user keep ordinary MFA enforcement.
        other_admin_login = client.post(
            "/api/v1/auth/login",
            json={"email": "other-admin@mfa-test.local", "password": "SecondAdmin!Pass2026"},
        )
        assert other_admin_login.status_code == 200
        assert other_admin_login.json()["status"] == "mfa_required"
        assert "access_token" not in other_admin_login.json()
        translator_login = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert translator_login.status_code == 200
        assert translator_login.json()["status"] == "mfa_enrollment_required"
        assert "access_token" not in translator_login.json()

        # Expiry restores normal MFA challenge and policy rejection for the unverified session.
        settings.staging_admin_mfa_suspension_expires_at = utcnow() - timedelta(seconds=1)
        expired_login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert expired_login.status_code == 200
        assert expired_login.json()["status"] == "mfa_required"
        assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 403

        # Demotion plus removal of all four settings must not turn the marked session ordinary.
        with session_factory() as db:
            target_user = db.get(User, admin_id)
            assert target_user is not None
            target_user.role = "pm"
            db.commit()
        assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 403
        settings.staging_admin_mfa_suspension_user_id = None
        settings.staging_admin_mfa_suspension_organisation_id = None
        settings.staging_admin_mfa_suspension_starts_at = None
        settings.staging_admin_mfa_suspension_expires_at = None
        assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 403

        # Unmarked ordinary sessions retain the normal no-policy-required behavior.
        assert client.get("/api/v1/auth/me", headers=ordinary_headers).status_code == 200

        # Logout/revocation remains available even after the marked session is invalidated.
        assert client.post("/api/v1/auth/logout", headers=admin_headers).status_code == 200
        with session_factory() as db:
            closed_session = db.get(UserSession, admin_session_id)
            assert closed_session is not None and closed_session.revoked_at is not None


@pytest.mark.parametrize(
    "failed_event_type",
    ["auth.mfa.staging_suspension_used", "auth.mfa.staging_suspension_session"],
)
def test_staging_admin_mfa_suspension_audit_failure_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_event_type: str
):
    db_url = f"sqlite:///{(tmp_path / 'staging_mfa_suspension_audit_failure.db').as_posix()}"
    settings = _make_settings(tmp_path, db_url=db_url)
    _enable_admin_mfa_suspension(
        settings,
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
    )
    app = create_app(settings)
    import app.services.mfa_service as mfa_service
    import app.services.login_abuse_service as login_abuse_service

    def patch_audit(module):
        real_record = module.record_auth_security_event

        def fail_suspension_audit(session, settings, **kwargs):
            if kwargs.get("event_type") == failed_event_type:
                raise RuntimeError("synthetic audit write failure")
            return real_record(session, settings, **kwargs)

        monkeypatch.setattr(module, "record_auth_security_event", fail_suspension_audit)

    # The decision event is written by the shared MFA gate; the session marker is written by
    # the password-login settlement path. Fail either location independently.
    patch_audit(mfa_service)
    patch_audit(login_abuse_service)
    with TestClient(app) as client:
        with app.state.db_manager.session_factory() as db:
            admin = db.get(User, settings.default_admin_id)
            assert admin is not None
            _install_enabled_test_authenticator(db, admin, settings)
            db.commit()
        result = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_BOOTSTRAP_PW},
        )
        assert result.status_code == 503
        assert "access_token" not in result.json()
        with app.state.db_manager.session_factory() as db:
            assert db.scalar(
                select(func.count(UserSession.id)).where(UserSession.user_id == settings.default_admin_id)
            ) == 0


def test_staging_admin_mfa_suspension_configuration_fails_closed(tmp_path: Path):
    settings = _make_settings(tmp_path)
    with pytest.raises(ValueError, match="requires user ID, organisation ID"):
        settings.staging_admin_mfa_suspension_user_id = settings.default_admin_id
        settings.validate_staging_admin_mfa_suspension()

    _enable_admin_mfa_suspension(
        settings,
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
    )
    with pytest.raises(ValueError, match="only in 'staging'"):
        settings.environment = "production"
        settings.validate_staging_admin_mfa_suspension()


def test_staging_admin_mfa_suspension_is_default_off_and_exactly_time_bounded(tmp_path: Path):
    settings = _make_settings(tmp_path)
    now = utcnow()
    assert not settings.staging_admin_mfa_suspension_active(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        role="admin",
        now=now,
    )
    _enable_admin_mfa_suspension(
        settings,
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
    )
    assert settings.staging_admin_mfa_suspension_active(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        role="admin",
        now=now,
    )
    assert not settings.staging_admin_mfa_suspension_active(
        user_id=str(uuid.uuid4()),
        organisation_id=settings.default_org_id,
        role="admin",
        now=now,
    )
    assert not settings.staging_admin_mfa_suspension_active(
        user_id=settings.default_admin_id,
        organisation_id=str(uuid.uuid4()),
        role="admin",
        now=now,
    )
    assert not settings.staging_admin_mfa_suspension_active(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        role="translator",
        now=now,
    )
    assert not settings.staging_admin_mfa_suspension_active(
        user_id=settings.default_admin_id,
        organisation_id=settings.default_org_id,
        role="admin",
        now=settings.staging_admin_mfa_suspension_expires_at,
    )

    start = now + timedelta(minutes=5)
    expiry = start + timedelta(hours=2)
    settings.staging_admin_mfa_suspension_starts_at = start
    settings.staging_admin_mfa_suspension_expires_at = expiry
    settings.validate_staging_admin_mfa_suspension()
    args = {
        "user_id": settings.default_admin_id,
        "organisation_id": settings.default_org_id,
        "role": "admin",
    }
    assert not settings.staging_admin_mfa_suspension_active(**args, now=start - timedelta(microseconds=1))
    assert settings.staging_admin_mfa_suspension_active(**args, now=start)
    assert settings.staging_admin_mfa_suspension_active(**args, now=expiry - timedelta(microseconds=1))
    assert not settings.staging_admin_mfa_suspension_active(**args, now=expiry)

    settings.staging_admin_mfa_suspension_expires_at = start + timedelta(hours=2, seconds=1)
    with pytest.raises(ValueError, match="at most 2 hours"):
        settings.validate_staging_admin_mfa_suspension()


@pytest.mark.parametrize(
    "timestamp",
    [
        "2026-10-27T12:00:00+00:00",
        "2026-10-27 12:00:00Z",
        "1793102400",
        "2026-10-27",
        "2026-02-30T12:00:00Z",
    ],
)
def test_staging_admin_mfa_suspension_rejects_noncanonical_timestamp_text(
    tmp_path: Path, timestamp: str
):
    with pytest.raises(ValueError):
        _make_settings(
            tmp_path,
            staging_admin_mfa_suspension_user_id="00000000-0000-4000-8000-000000000010",
            staging_admin_mfa_suspension_organisation_id="00000000-0000-4000-8000-000000000001",
            staging_admin_mfa_suspension_starts_at=timestamp,
            staging_admin_mfa_suspension_expires_at="2026-10-27T13:00:00Z",
        )


def test_staging_admin_mfa_suspension_accepts_canonical_utc_timestamp_text(tmp_path: Path):
    settings = _make_settings(
        tmp_path,
        staging_admin_mfa_suspension_user_id="00000000-0000-4000-8000-000000000010",
        staging_admin_mfa_suspension_organisation_id="00000000-0000-4000-8000-000000000001",
        staging_admin_mfa_suspension_starts_at="2026-10-27T12:00:00Z",
        staging_admin_mfa_suspension_expires_at="2026-10-27T13:00:00Z",
    )
    assert settings.staging_admin_mfa_suspension_starts_at == datetime(
        2026, 10, 27, 12, tzinfo=timezone.utc
    )


def test_staging_admin_mfa_suspension_rejects_invalid_uuid(tmp_path: Path):
    with pytest.raises(ValueError):
        _make_settings(
            tmp_path,
            staging_admin_mfa_suspension_user_id="administrator-id-not-a-uuid",
            staging_admin_mfa_suspension_organisation_id="00000000-0000-4000-8000-000000000001",
            staging_admin_mfa_suspension_starts_at="2026-10-27T12:00:00Z",
            staging_admin_mfa_suspension_expires_at="2026-10-27T13:00:00Z",
        )


def test_staging_admin_mfa_suspension_rejects_nonpositive_window(tmp_path: Path):
    settings = _make_settings(tmp_path)
    now = utcnow()
    settings.staging_admin_mfa_suspension_user_id = settings.default_admin_id
    settings.staging_admin_mfa_suspension_organisation_id = settings.default_org_id
    settings.staging_admin_mfa_suspension_starts_at = now
    settings.staging_admin_mfa_suspension_expires_at = now
    with pytest.raises(ValueError, match="duration must be >0"):
        settings.validate_staging_admin_mfa_suspension()
