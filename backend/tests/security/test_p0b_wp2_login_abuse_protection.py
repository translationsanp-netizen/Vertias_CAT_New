"""P0-B WP-2 Enterprise Login Abuse Protection Security, Concurrency & Migration Suite.

Covers the complete WP-2 mandatory test matrix across SQLite and live PostgreSQL 16:
1. Configuration & startup fail-fast validation + domain-separated HMAC derivation & rotation.
2. Core `account_ip`, `ip`, and `account` rate limiting, progressive bounded lockouts,
   non-extension under blocked floods, post-expiry recovery, strike decay, and valid-login reset.
3. Account-DoS resistance (clean-IP login succeeds while hostile IPs are locked out and under
   elevated multi-IP defense; global burst lockout bounded to `<= 120s`; unknown-account parity).
4. Multi-connection concurrency on SQLite (`BEGIN IMMEDIATE`) and live PostgreSQL 16 (`FOR UPDATE`):
   zero lost increments on single-account and multi-account IP bursts, `in_flight_count` burst
   threshold-bypass prevention, and crash-safe `in_flight_until` self-healing.
5. Enumeration resistance & `scrypt` timing equalization across all 7 login failure states
   plus statistical latency review with documented methodology.
6. WP-1 `auth_security_events` integration, zero PII/secret storage, zero `/api/v1/activity`
   leakage, tenant/`platform_admin` isolation, flood write-amplification bounds, audit-failure
   safety, and fail-closed `503` database-outage handling.
7. Retention/cleanup (`FOR UPDATE SKIP LOCKED` on PG16) and additive migration `0010`
   `0009 -> 0010 -> 0009 -> 0010` round-trip + SQL `CHECK`/`UNIQUE` constraints on SQLite & PG16.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path
import statistics
import tempfile
import threading
import time
from typing import Any
from unittest.mock import patch
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text, update
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.config import (
    DEFAULT_DEV_SESSION_SECRET,
    MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS,
    Settings,
)
from app.db.models import (
    AuditEvent,
    AuthSecurityEvent,
    LoginRateLimitBucket,
    Organisation,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.db.session import create_db_engine
from app.domain.diagnostics import CatDomainError
from app.main import create_app
from app.security.auth import (
    SCRYPT_DKLEN,
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    _hash_session_token,
    create_user_session,
    hash_password,
    needs_scrypt_rehash,
    parse_approved_scrypt_hash,
    verify_password,
)
from app.services.login_abuse_service import (
    UNIFORM_AUTH_UNAVAILABLE_MESSAGE,
    UNIFORM_LOGIN_FAILURE_MESSAGE,
    UNIFORM_LOGIN_FAILURE_RECOVERY_HINT,
    authenticate_with_login_abuse_protection,
    build_dummy_password_hash,
    compute_login_bucket_keys,
    is_valid_configured_scrypt_hash,
    purge_expired_login_rate_limit_buckets,
)
from app.services.security_audit_service import (
    compute_email_hmac,
    compute_ip_hmac,
    resolve_effective_client_ip,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
VALID_SECRET_A = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90"
VALID_SECRET_B = "f0e1d2c3b4a5968778695a4b3c2d1e0ff0e1d2c3b4a5968778695a4b3c2d1e0f"
VALID_SECRET_C = "99887766554433221100ffeeddccbbaa99887766554433221100ffeeddccbbaa"
TEST_PW = "Wp2EnterprisePass!2026"


def _normalize_psycopg_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _raw_libpq_url(sa_url: str) -> str:
    if sa_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + sa_url[len("postgresql+psycopg://") :]
    return sa_url


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    ext_url = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if ext_url:
        yield _normalize_psycopg_url(ext_url)
        return
    pgserver = pytest.importorskip(
        "pgserver",
        reason="Neither TMU_CAT_TEST_POSTGRES_URL nor pgserver is available for live PostgreSQL 16 tests.",
    )
    pg_tmp_root = Path(tempfile.mkdtemp(prefix="tmu-cat-wp2-pg16-"))
    server = pgserver.get_server(str(pg_tmp_root / "pgdata"))
    try:
        yield _normalize_psycopg_url(server.get_uri())
    finally:
        server.cleanup()


def _create_isolated_pg_database(admin_sa_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin_libpq = _raw_libpq_url(admin_sa_url)
    with psycopg.connect(admin_libpq, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    target_sa_url = (
        make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)
    )
    with psycopg.connect(_raw_libpq_url(target_sa_url), autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm'")
            if cur.fetchone() is not None:
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    return target_sa_url


def _alembic_cfg(db_url: str, monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def _make_hardened_settings(
    tmp_path: Path,
    db_url: str,
    **overrides: Any,
) -> Settings:
    base: dict[str, Any] = {
        "environment": "staging",
        "database_url": db_url,
        "storage_backend": "local",
        "storage_root": tmp_path / f"store_{uuid.uuid4().hex[:8]}",
        "session_secret": VALID_SECRET_A,
        "security_audit_hmac_secret": VALID_SECRET_B,
        "login_rate_limit_hmac_secret": VALID_SECRET_C,
        "require_authenticated_session": True,
        "allow_dev_actor_header": False,
        "default_demo_password": TEST_PW,
        "cors_origins": "https://tmu-cat-staging-frontend.pages.dev",
        # Trust test proxy 10.10.0.0/16 so tests can simulate multi-IP traffic cleanly via headers
        "trust_proxy_headers": True,
        "trusted_proxy_cidrs": "10.10.0.0/16,2001:db8:10::/48",
    }
    base.update(overrides)
    return Settings(**base)


def _proxy_client(app: Any) -> TestClient:
    """Return a TestClient connected from trusted proxy peer `10.10.0.5`."""
    return TestClient(app, client=("10.10.0.5", 50000))


def _ip_headers(client_ip: str, user_agent: str = "VeritasCAT-WP2-Test/1.0") -> dict[str, str]:
    return {
        "CF-Connecting-IP": client_ip,
        "User-Agent": user_agent,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 1. Unit, Configuration, Proxy-Trust & HMAC Domain Separation Tests
# ─────────────────────────────────────────────────────────────────────────────


def test_wp2_configuration_validation_and_hmac_domain_separation(tmp_path: Path) -> None:
    """Verify eager startup validation, HMAC domain separation, key rotation, and canonicalization."""
    db_url = f"sqlite:///{(tmp_path / 'cfg.db').as_posix()}"

    # 1A. Valid defaults load cleanly in both standalone and hardened modes
    default_settings = Settings(database_url=db_url, storage_root=tmp_path / "s0")
    default_settings.validate_deployment_security()
    hardened = _make_hardened_settings(tmp_path, db_url)
    hardened.validate_deployment_security()

    # 1B. Invalid numeric bounds, zero/negative values, and inverted intervals fail fast on construction
    invalid_kwargs_cases: list[dict[str, Any]] = [
        {"login_account_ip_max_attempts": 0},
        {"login_account_ip_max_attempts": -3},
        {"login_ip_max_attempts": 0},
        {"login_account_max_attempts": 0},
        {"login_account_ip_window_seconds": 0},
        {"login_ip_window_seconds": -10},
        {"login_account_window_seconds": 2},
        {"login_account_ip_lockout_base_seconds": 0},
        # Inverted base > max
        {
            "login_account_ip_lockout_base_seconds": 300,
            "login_account_ip_lockout_max_seconds": 60,
        },
        {
            "login_ip_lockout_base_seconds": 500,
            "login_ip_lockout_max_seconds": 120,
        },
        {
            "login_account_lockout_base_seconds": 180,
            "login_account_lockout_max_seconds": 60,
        },
        # WP2-F06: Global `account` lockout max strictly capped at <= 120s (`MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS`)
        {"login_account_lockout_max_seconds": 121},
        {"login_account_lockout_max_seconds": 3600},
        {"login_account_lockout_max_seconds": 7200},
        {
            "login_account_lockout_base_seconds": 121,
            "login_account_lockout_max_seconds": 121,
        },
        # Elevated per-IP attempts cannot exceed standard max attempts
        {
            "login_account_ip_max_attempts": 4,
            "login_account_ip_elevated_max_attempts": 5,
        },
        # Elevated account threshold cannot exceed hard account max attempts
        {
            "login_account_elevated_threshold": 30,
            "login_account_max_attempts": 20,
        },
        # Escalation window < rate-limit window
        {
            "login_account_ip_window_seconds": 900,
            "login_escalation_window_seconds": 300,
        },
        # Retention < escalation window
        {
            "login_escalation_window_seconds": 3600,
            "login_rate_limit_retention_seconds": 1800,
        },
        {"login_rate_limit_cleanup_interval_seconds": 0},
        {"login_rate_limit_cleanup_batch_size": 0},
        {"login_blocked_audit_interval_seconds": 0},
        {"login_in_flight_ttl_seconds": 1},
        # Weak, short, default, or unreplaced placeholder HMAC secrets
        {"login_rate_limit_hmac_secret": "too-short-secret"},
        {"login_rate_limit_hmac_secret": DEFAULT_DEV_SESSION_SECRET},
        {"login_rate_limit_hmac_secret": "<REPLACE_WITH_64_HEX_CHAR_LOGIN_RL_HMAC_SECRET>"},
        {"login_rate_limit_hmac_secret": "changeme_changeme_changeme_changeme_1234"},
    ]
    for bad_case in invalid_kwargs_cases:
        with pytest.raises(ValueError):
            _make_hardened_settings(tmp_path, db_url, **bad_case)

    # Also verify placeholder `security_audit_hmac_secret` and `session_secret` fail in hardened mode
    with pytest.raises(ValueError):
        s_bad_aud = _make_hardened_settings(
            tmp_path,
            db_url,
            security_audit_hmac_secret="<REPLACE_WITH_64_HEX_CHAR_AUDIT_HMAC_SECRET>",
        )
        s_bad_aud.validate_deployment_security()

    # 1C. Strict HMAC domain separation even when all optional secrets fall back to `session_secret`
    shared_only = _make_hardened_settings(
        tmp_path,
        db_url,
        security_audit_hmac_secret="",
        login_rate_limit_hmac_secret="",
    )
    sample_input = "admin@tmu.local"
    sample_ip = "203.0.113.42"
    sess_digest = _hash_session_token(sample_input, shared_only.session_secret)
    aud_email_digest = compute_email_hmac(sample_input, shared_only)
    aud_ip_digest = compute_ip_hmac(sample_ip, shared_only)
    rl_keys = compute_login_bucket_keys(sample_input, sample_ip, shared_only)
    dummy_hash = build_dummy_password_hash(sample_input, shared_only)

    all_digests = {
        sess_digest,
        aud_email_digest,
        aud_ip_digest,
        rl_keys.account_key,
        rl_keys.ip_key,
        rl_keys.account_ip_key,
    }
    assert len(all_digests) == 6, "Every HMAC domain must produce a distinct 64-hex digest"
    assert all(isinstance(d, str) and len(d) == 64 for d in all_digests)
    assert dummy_hash.startswith(f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$")

    # 1D. Rotating `login_rate_limit_hmac_secret` changes ONLY rate-limit keys, preserving session & audit HMACs
    rotated = _make_hardened_settings(
        tmp_path,
        db_url,
        login_rate_limit_hmac_secret="1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
    )
    assert _hash_session_token("tmucat_tok", hardened.session_secret) == _hash_session_token(
        "tmucat_tok", rotated.session_secret
    )
    assert compute_email_hmac(sample_input, hardened) == compute_email_hmac(sample_input, rotated)
    assert compute_ip_hmac(sample_ip, hardened) == compute_ip_hmac(sample_ip, rotated)
    assert (
        compute_login_bucket_keys(sample_input, sample_ip, hardened)
        != compute_login_bucket_keys(sample_input, sample_ip, rotated)
    )

    # 1E. Email & IPv6 canonicalization + untrusted proxy spoofing rejection
    k_v6_long = compute_login_bucket_keys(
        "admin@tmu.local", "2001:db8:0:0:0:0:0:1", hardened
    )
    k_v6_comp = compute_login_bucket_keys("admin@tmu.local", "2001:db8::1", hardened)
    assert k_v6_long.ip_key != compute_login_bucket_keys("admin@tmu.local", None, hardened).ip_key

    # Verify WP-1 `resolve_effective_client_ip` canonicalizes expanded IPv6 & ignores untrusted peers
    untrusted_settings = _make_hardened_settings(
        tmp_path, db_url, trust_proxy_headers=False, trusted_proxy_cidrs=""
    )
    app_untrusted = create_app(untrusted_settings)
    with TestClient(app_untrusted, client=("198.51.100.77", 51000)) as c_untrusted:
        # Spoofed CF-Connecting-IP from untrusted peer is ignored; peer IP 198.51.100.77 is used
        for _ in range(5):
            r = c_untrusted.post(
                "/api/v1/auth/login",
                headers={"CF-Connecting-IP": f"203.0.113.{uuid.uuid4().int % 200 + 1}"},
                json={"email": "admin@tmu.local", "password": "wrong"},
            )
            assert r.status_code == 401
        # 6th attempt with VALID password from same direct peer 198.51.100.77 MUST be blocked (rotating header failed!)
        r_valid = c_untrusted.post(
            "/api/v1/auth/login",
            headers={"CF-Connecting-IP": "203.0.113.250"},
            json={"email": "admin@tmu.local", "password": TEST_PW},
        )
        assert r_valid.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# 2 & 3. Progressive Bounded Lockout, Decay, Reset & Account-DoS Resistance
# ─────────────────────────────────────────────────────────────────────────────


def test_wp2_progressive_bounded_lockout_decay_reset_and_account_dos_resistance(
    tmp_path: Path,
) -> None:
    """Verify progressive lockouts, max cap, non-extension while blocked, decay, and DoS isolation."""
    db_path = tmp_path / "progressive_dos.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_ip_max_attempts=3,
        login_account_ip_elevated_max_attempts=2,
        login_account_ip_window_seconds=600,
        login_account_ip_lockout_base_seconds=30,
        login_account_ip_lockout_max_seconds=100,  # 30 -> 60 -> 100 (capped!)
        login_ip_max_attempts=6,
        login_ip_window_seconds=600,
        login_ip_lockout_base_seconds=45,
        login_ip_lockout_max_seconds=90,
        login_account_elevated_threshold=5,
        login_account_max_attempts=12,
        login_account_window_seconds=300,
        login_account_lockout_base_seconds=20,
        login_account_lockout_max_seconds=60,
        login_escalation_window_seconds=1800,
        login_rate_limit_retention_seconds=7200,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    try:
        with _proxy_client(app) as client:
            t0 = utcnow()
            attacker_ip = "203.0.113.10"
            clean_victim_ip = "198.51.100.88"

            # 2A. Attempts 1 & 2 (< threshold 3): fail without restriction; valid login on #3 resets counter
            with Session(engine) as db:
                for step in range(2):
                    with pytest.raises(CatDomainError) as exc:
                        authenticate_with_login_abuse_protection(
                            db,
                            settings,
                            raw_email="  PM@TMU.LOCAL ",
                            raw_password="bad-pw",
                            request=None,
                            now_override=t0 + timedelta(seconds=step),
                        )
                    assert exc.value.http_status == 401
                ok_res = authenticate_with_login_abuse_protection(
                    db,
                    settings,
                    raw_email="pm@tmu.local",
                    raw_password=TEST_PW,
                    request=None,
                    now_override=t0 + timedelta(seconds=3),
                )
                assert ok_res.user.email == "pm@tmu.local"
                pm_keys = compute_login_bucket_keys("pm@tmu.local", None, settings)
                pm_acct_ip = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == pm_keys.account_ip_key,
                    )
                )
                assert pm_acct_ip is not None
                assert pm_acct_ip.failure_count == 0
                assert pm_acct_ip.strike_level == 0
                assert pm_acct_ip.restricted_until is None

            # 2B. Progressive escalation (`30s -> 60s -> 100s` capped!) + non-extension during blocked hits
            victim_email = "admin@tmu.local"
            for i in range(3):
                res = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(attacker_ip),
                    json={"email": victim_email, "password": f"wrong-{i}"},
                )
                assert res.status_code == 401

            v_keys = compute_login_bucket_keys(victim_email, attacker_ip, settings)
            with Session(engine) as db:
                b1 = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                    )
                )
                assert b1 is not None and b1.strike_level == 1
                first_restricted_until = ensure_utc(b1.restricted_until)
                assert first_restricted_until is not None
                rem_1 = (first_restricted_until - utcnow()).total_seconds()
                assert 20 <= rem_1 <= 31

            # 5 blocked attempts from attacker IP (including correct password!) fail AND do NOT extend `restricted_until`
            for _ in range(4):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(attacker_ip),
                        json={"email": victim_email, "password": "still-wrong"},
                    ).status_code
                    == 401
                )
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(attacker_ip),
                    json={"email": victim_email, "password": TEST_PW},
                ).status_code
                == 401
            )
            with Session(engine) as db:
                b_same = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                    )
                )
                assert b_same is not None
                assert ensure_utc(b_same.restricted_until) == first_restricted_until
                assert b_same.strike_level == 1
                assert b_same.blocked_count == 5

            # 3A. ACCOUNT-DOS RESISTANCE: Even if `attacker_ip` sends 25+ blocked flood requests
            # (> `login_account_max_attempts=12`), an already-locked IP MUST NOT pollute the global
            # `account` counter — legitimate `victim_email` from `clean_victim_ip` STILL SUCCEEDS!
            for _ in range(20):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(attacker_ip),
                        json={"email": victim_email, "password": "blocked-flood-do-not-escalate-global"},
                    ).status_code
                    == 401
                )
            clean_login = client.post(
                "/api/v1/auth/login",
                headers=_ip_headers(clean_victim_ip),
                json={"email": victim_email, "password": TEST_PW},
            )
            assert clean_login.status_code == 200
            assert clean_login.json()["user"]["email"] == victim_email

            # Fast-forward Strike 1 expiry -> 1 wrong password from `attacker_ip` escalates to Strike 2 (`60s`),
            # then Strike 3 (`100s` cap), then Strike 4 (`100s` cap — NEVER exceeds max!)
            expected_durations = [(2, 60), (3, 100), (4, 100)]
            for exp_strike, exp_secs in expected_durations:
                with Session(engine) as db:
                    db.execute(
                        update(LoginRateLimitBucket)
                        .where(
                            LoginRateLimitBucket.scope == "account_ip",
                            LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                        )
                        .values(restricted_until=utcnow() - timedelta(seconds=2))
                    )
                    # Also ensure `ip` bucket doesn't mask `account_ip` progression during this check
                    db.execute(
                        update(LoginRateLimitBucket)
                        .where(
                            LoginRateLimitBucket.scope == "ip",
                            LoginRateLimitBucket.bucket_key == v_keys.ip_key,
                        )
                        .values(failure_count=0, restricted_until=None, strike_level=0)
                    )
                    db.commit()

                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(attacker_ip),
                        json={"email": victim_email, "password": "wrong-post-expiry"},
                    ).status_code
                    == 401
                )
                with Session(engine) as db:
                    b_esc = db.scalar(
                        select(LoginRateLimitBucket).where(
                            LoginRateLimitBucket.scope == "account_ip",
                            LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                        )
                    )
                    assert b_esc is not None
                    assert b_esc.strike_level == exp_strike
                    dur = (ensure_utc(b_esc.restricted_until) - ensure_utc(b_esc.updated_at)).total_seconds()
                    assert abs(dur - exp_secs) < 1.0

            # Valid login from `attacker_ip` AFTER restriction expires succeeds and resets `account_ip`
            with Session(engine) as db:
                db.execute(
                    update(LoginRateLimitBucket)
                    .where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                    )
                    .values(restricted_until=utcnow() - timedelta(seconds=2))
                )
                db.commit()
            rec_res = client.post(
                "/api/v1/auth/login",
                headers=_ip_headers(attacker_ip),
                json={"email": victim_email, "password": TEST_PW},
            )
            assert rec_res.status_code == 200
            with Session(engine) as db:
                b_reset = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == v_keys.account_ip_key,
                    )
                )
                assert b_reset is not None
                assert b_reset.failure_count == 0
                assert b_reset.strike_level == 0
                assert b_reset.restricted_until is None

            # 2C. Single-IP multi-account password spray (`ip` threshold = 6) + anti-interleaving check:
            # Interleaving a valid login on `reviewer@tmu.local` MUST NOT reset `ip` spray counter!
            spray_ip = "203.0.113.99"
            for idx in range(5):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(spray_ip),
                        json={"email": f"spray-target-{idx}@unknown.example", "password": "Winter2026!"},
                    ).status_code
                    == 401
                )
            # Attacker logs into a valid account after 5 spray failures to try resetting `spray_ip`
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(spray_ip),
                    json={"email": "reviewer@tmu.local", "password": TEST_PW},
                ).status_code
                == 200
            )
            # 6th spray failure MUST still trigger `ip` lockout because valid login did NOT reset `ip`!
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(spray_ip),
                    json={"email": "spray-target-6@unknown.example", "password": "Winter2026!"},
                ).status_code
                == 401
            )
            # Now even a valid login on `translator@tmu.local` from `spray_ip` is blocked!
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(spray_ip),
                    json={"email": "translator@tmu.local", "password": TEST_PW},
                ).status_code
                == 401
            )

            # 3B. Multi-IP harassment triggers elevated per-IP sensitivity (`2` attempts) while STILL
            # allowing legitimate user on a clean IP to sign in on attempt #1!
            target_rv = "translator@tmu.local"
            for bot_i in range(1, 6):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(f"198.51.100.{10 + bot_i}"),
                        json={"email": target_rv, "password": "bot-guess"},
                    ).status_code
                    == 401
                )
            # `account(translator)` now has 5 failures == `login_account_elevated_threshold` (5).
            # A new bot IP `198.51.100.70` is now restricted after just 2 wrong guesses (instead of 3)!
            for _ in range(2):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.70"),
                        json={"email": target_rv, "password": "bot-guess-2"},
                    ).status_code
                    == 401
                )
            # 3rd attempt from `198.51.100.70` even with valid password fails (locked at 2!):
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("198.51.100.70"),
                    json={"email": target_rv, "password": TEST_PW},
                ).status_code
                == 401
            )
            # Meanwhile legitimate translator on clean IP `198.51.100.200` STILL logs in (`200 OK`)!
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("198.51.100.200"),
                    json={"email": target_rv, "password": TEST_PW},
                ).status_code
                == 200
            )

            # 3B-ii. Distributed 12+ IP botnet flood hits `login_account_max_attempts=12`:
            # Global `account` cooldown is strictly bounded (`<= 60s` configured max) and recovers automatically!
            for bot_j in range(1, 7):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(f"198.51.100.{120 + bot_j}"),
                        json={"email": target_rv, "password": "botnet-wave-2"},
                    ).status_code
                    == 401
                )
            rv_keys = compute_login_bucket_keys(target_rv, "198.51.100.201", settings)
            with Session(engine) as db:
                rv_acct = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == rv_keys.account_key,
                    )
                )
                assert rv_acct is not None and rv_acct.restricted_until is not None
                acct_dur = (
                    ensure_utc(rv_acct.restricted_until) - ensure_utc(rv_acct.updated_at)
                ).total_seconds()
                assert 0 < acct_dur <= settings.login_account_lockout_max_seconds
                # Fast-forward short global cooldown expiry -> clean IP signs in immediately!
                db.execute(
                    update(LoginRateLimitBucket)
                    .where(LoginRateLimitBucket.id == rv_acct.id)
                    .values(restricted_until=utcnow() - timedelta(seconds=1))
                )
                db.commit()
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("198.51.100.205"),
                    json={"email": target_rv, "password": TEST_PW},
                ).status_code
                == 200
            )

            # 3C. Unknown accounts behave identically (rate-limited, zero User rows created, zero raw email stored)
            ghost_email = "nonexistent.executive@phantom-tenant.org"
            ghost_ip = "203.0.113.177"
            for _ in range(3):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ghost_ip),
                        json={"email": ghost_email, "password": "guess"},
                    ).status_code
                    == 401
                )
            with Session(engine) as db:
                assert (
                    db.scalar(select(func.count(User.id)).where(func.lower(User.email) == ghost_email))
                    == 0
                )
                g_keys = compute_login_bucket_keys(ghost_email, ghost_ip, settings)
                g_bucket = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == g_keys.account_ip_key,
                    )
                )
                assert g_bucket is not None
                assert g_bucket.strike_level == 1
                assert g_bucket.restricted_until is not None
                # Quiet-period escalation decay (`>= 1800s`): decays strike & failures back to 0 automatically
                stale_ts = utcnow() - timedelta(seconds=2000)
                b_id = g_bucket.id
                db.execute(
                    update(LoginRateLimitBucket)
                    .where(LoginRateLimitBucket.id == b_id)
                    .values(
                        last_failure_at=stale_ts,
                        window_started_at=stale_ts,
                        restricted_until=stale_ts + timedelta(seconds=30),
                    )
                )
                db.commit()

            # Next single wrong attempt starts fresh at `failure_count = 1, strike_level = 0, restricted_until = None`
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(ghost_ip),
                    json={"email": ghost_email, "password": "after-quiet-period"},
                ).status_code
                == 401
            )
            with Session(engine) as db:
                g_decayed = db.get(LoginRateLimitBucket, b_id)
                assert g_decayed is not None
                assert g_decayed.failure_count == 1
                assert g_decayed.strike_level == 0
                assert g_decayed.restricted_until is None
    finally:
        engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 4. Concurrency Safety (SQLite & Live PostgreSQL 16 Multi-Connection Bursts)
# ─────────────────────────────────────────────────────────────────────────────


def _run_concurrent_login_burst_assertions(db_url: str, tmp_path: Path) -> None:
    """Verify zero lost increments, zero burst threshold bypass, and crash-safe in-flight recovery."""
    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        db_pool_size=15,
        db_max_overflow=20,
        login_account_ip_max_attempts=5,
        login_ip_max_attempts=10,
        login_account_elevated_threshold=50,
        login_account_max_attempts=100,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    try:
        with _proxy_client(app):
            # 4A. 12 concurrent failed attempts from 12 distinct IPs against ONE account:
            # Verify `account.failure_count == 12` (ZERO lost increments!)
            n_threads_acct = 12
            barrier_acct = threading.Barrier(n_threads_acct)
            acct_errors: list[BaseException] = []
            acct_statuses: list[int] = []
            acct_lock = threading.Lock()

            def _worker_same_account(idx: int) -> None:
                try:
                    with TestClient(app, client=("10.10.0.5", 50000 + idx)) as local_c:
                        barrier_acct.wait(timeout=15)
                        r = local_c.post(
                            "/api/v1/auth/login",
                            headers=_ip_headers(f"198.51.100.{idx + 1}"),
                            json={"email": "admin@tmu.local", "password": f"wrong-{idx}"},
                        )
                        with acct_lock:
                            acct_statuses.append(r.status_code)
                except BaseException as exc:
                    with acct_lock:
                        acct_errors.append(exc)

            threads = [
                threading.Thread(target=_worker_same_account, args=(i,))
                for i in range(n_threads_acct)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=30)

            assert acct_errors == [], f"Unexpected concurrency errors: {acct_errors}"
            assert acct_statuses == [401] * n_threads_acct

            with Session(engine) as db:
                k_admin = compute_login_bucket_keys("admin@tmu.local", "198.51.100.1", settings)
                acct_row = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == k_admin.account_key,
                    )
                )
                assert acct_row is not None
                assert acct_row.failure_count == n_threads_acct
                assert acct_row.in_flight_count == 0

            # 4B. 14 concurrent failed attempts from ONE IP across 14 distinct accounts (`ip` limit = 10):
            # Verify zero lost increments AND `ip` bucket transitions to `restricted_until IS NOT NULL`!
            n_threads_ip = 14
            spray_ip = "203.0.113.222"
            barrier_ip = threading.Barrier(n_threads_ip)
            ip_errors: list[BaseException] = []
            ip_statuses: list[int] = []

            def _worker_same_ip(idx: int) -> None:
                try:
                    with TestClient(app, client=("10.10.0.5", 51000 + idx)) as local_c:
                        barrier_ip.wait(timeout=15)
                        r = local_c.post(
                            "/api/v1/auth/login",
                            headers=_ip_headers(spray_ip),
                            json={
                                "email": f"parallel-user-{idx}@example.org",
                                "password": "bad-spray-password",
                            },
                        )
                        with acct_lock:
                            ip_statuses.append(r.status_code)
                except BaseException as exc:
                    with acct_lock:
                        ip_errors.append(exc)

            threads_ip = [
                threading.Thread(target=_worker_same_ip, args=(i,))
                for i in range(n_threads_ip)
            ]
            for t in threads_ip:
                t.start()
            for t in threads_ip:
                t.join(timeout=30)

            assert ip_errors == []
            assert ip_statuses == [401] * n_threads_ip

            with Session(engine) as db:
                k_ip = compute_login_bucket_keys("parallel-user-0@example.org", spray_ip, settings)
                ip_row = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "ip",
                        LoginRateLimitBucket.bucket_key == k_ip.ip_key,
                    )
                )
                assert ip_row is not None
                assert ip_row.restricted_until is not None
                assert ip_row.failure_count == 10
                assert ip_row.blocked_count == 4
                assert ip_row.in_flight_count == 0

            # 4C. Concurrent threshold-bypass defense (`in_flight_count` reservation) & crash self-healing:
            # Pre-fill `pm@tmu.local` from `203.0.113.55` to 4 failures + 1 active `in_flight_count` (= 5 max).
            # An immediate concurrent request with the CORRECT password MUST be denied (`401`) because all
            # 5 allowed slots are already consumed/in-flight! Then once `in_flight_until` expires (simulating
            # a crashed worker), `in_flight_count` self-heals to 0 and the valid password succeeds (`200 OK`)!
            burst_ip = "203.0.113.55"
            with TestClient(app, client=("10.10.0.5", 52000)) as c_burst:
                for _ in range(4):
                    assert (
                        c_burst.post(
                            "/api/v1/auth/login",
                            headers=_ip_headers(burst_ip),
                            json={"email": "pm@tmu.local", "password": "wrong"},
                        ).status_code
                        == 401
                    )
                k_pm = compute_login_bucket_keys("pm@tmu.local", burst_ip, settings)
                with Session(engine) as db:
                    db.execute(
                        update(LoginRateLimitBucket)
                        .where(
                            LoginRateLimitBucket.scope == "account_ip",
                            LoginRateLimitBucket.bucket_key == k_pm.account_ip_key,
                        )
                        .values(
                            in_flight_count=1,
                            in_flight_until=utcnow() + timedelta(seconds=25),
                        )
                    )
                    db.commit()

                # Overflow attempt #6 arriving while #5 is still in-flight MUST fail closed (`401`) even with valid password!
                overflow_valid = c_burst.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(burst_ip),
                    json={"email": "pm@tmu.local", "password": TEST_PW},
                )
                assert overflow_valid.status_code == 401

                # Simulate worker crash recovery: `in_flight_until` in the past -> self-heals and admits valid login!
                with Session(engine) as db:
                    db.execute(
                        update(LoginRateLimitBucket)
                        .where(
                            LoginRateLimitBucket.scope == "account_ip",
                            LoginRateLimitBucket.bucket_key == k_pm.account_ip_key,
                        )
                        .values(
                            in_flight_count=1,
                            in_flight_until=utcnow() - timedelta(seconds=1),
                        )
                    )
                    db.commit()

                healed_valid = c_burst.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(burst_ip),
                    json={"email": "pm@tmu.local", "password": TEST_PW},
                )
                assert healed_valid.status_code == 200
    finally:
        engine.dispose()


def test_wp2_sqlite_concurrent_login_bursts(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'conc_sqlite.db').as_posix()}"
    _run_concurrent_login_burst_assertions(db_url, tmp_path)


def test_wp2_postgres16_concurrent_login_bursts(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    pg_url = _create_isolated_pg_database(pg16_admin_url, "wp2_conc_pg")
    _run_concurrent_login_burst_assertions(pg_url, tmp_path)


# ─────────────────────────────────────────────────────────────────────────────
# 5. Enumeration Resistance, Dummy `scrypt` Proof & Statistical Timing Review
# ─────────────────────────────────────────────────────────────────────────────


def test_wp2_enumeration_uniformity_dummy_scrypt_and_statistical_timing(
    tmp_path: Path,
) -> None:
    """Verify uniform `401` payload, identical `hashlib.scrypt` execution across all 7 states, and timing parity."""
    db_url = f"sqlite:///{(tmp_path / 'enum_timing.db').as_posix()}"
    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_ip_max_attempts=3,
        login_ip_max_attempts=500,
        login_account_elevated_threshold=500,
        login_account_max_attempts=1000,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    try:
        with _proxy_client(app) as client:
            # Prepare test identities:
            # 1) Active user (`pm@tmu.local`)
            # 2) Deactivated user (`deactivated@tmu.local`) with known valid password
            # 3) Ineligible user (`ineligible@tmu.local`) with non-scrypt / empty password_hash
            # 4) Caller-scoped restricted user (`locked@tmu.local`) locked on `account_ip` (`203.0.113.80`)
            # 5) Cross-IP `account`-only restricted user (`acct_locked@tmu.local`) probed from clean IPs
            now_seed = utcnow()
            acct_locked_keys = compute_login_bucket_keys(
                "acct_locked@tmu.local", "203.0.113.1", settings
            )
            with Session(engine) as db:
                deact_u = User(
                    organisation_id=settings.default_org_id,
                    email="deactivated@tmu.local",
                    display_name="Deactivated Linguist",
                    role="translator",
                    password_hash=hash_password(TEST_PW),
                    is_active=False,
                )
                inelig_u = User(
                    organisation_id=settings.default_org_id,
                    email="ineligible@tmu.local",
                    display_name="SSO Placeholder User",
                    role="translator",
                    password_hash="",
                    is_active=True,
                )
                locked_u = User(
                    organisation_id=settings.default_org_id,
                    email="locked@tmu.local",
                    display_name="Locked User",
                    role="reviewer",
                    password_hash=hash_password(TEST_PW),
                    is_active=True,
                )
                acct_locked_u = User(
                    organisation_id=settings.default_org_id,
                    email="acct_locked@tmu.local",
                    display_name="Globally Restricted User",
                    role="reviewer",
                    password_hash=hash_password(TEST_PW),
                    is_active=True,
                )
                acct_only_bucket = LoginRateLimitBucket(
                    scope="account",
                    bucket_key=acct_locked_keys.account_key,
                    failure_count=25,
                    strike_level=1,
                    in_flight_count=0,
                    blocked_count=0,
                    window_started_at=now_seed,
                    last_failure_at=now_seed,
                    restricted_until=now_seed + timedelta(minutes=15),
                    expires_at=now_seed + timedelta(hours=24),
                    created_at=now_seed,
                    updated_at=now_seed,
                )
                db.add_all([deact_u, inelig_u, locked_u, acct_locked_u, acct_only_bucket])
                db.commit()

            # Trigger `account_ip` lockout for `locked@tmu.local` from `203.0.113.80` (3 wrong tries)
            for _ in range(3):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("203.0.113.80"),
                        json={"email": "locked@tmu.local", "password": "wrong"},
                    ).status_code
                    == 401
                )

            # 5A. Spy on `hashlib.scrypt`:
            # - All 7 externally timing-equalized states (including `account`-only restriction probed
            #   from clean observer IPs) MUST return identical `401` JSON AND execute 1 `scrypt(8192,8,1,32)`.
            # - Caller-scoped `account_ip` restricted requests (`203.0.113.80` -> `locked@tmu.local`)
            #   MUST return the exact same `401` JSON while executing `0` `scrypt` calls (`WP2-F01`).
            equalized_failure_cases = [
                ("unknown_email", "203.0.113.81", "nobody.exists@tmu.local", "AnyPassword!1"),
                ("active_wrong_pw", "203.0.113.82", "pm@tmu.local", "WrongPassword!1"),
                ("deactivated_wrong_pw", "203.0.113.83", "deactivated@tmu.local", "WrongPassword!1"),
                ("deactivated_valid_pw", "203.0.113.84", "deactivated@tmu.local", TEST_PW),
                ("ineligible_empty_hash", "203.0.113.85", "ineligible@tmu.local", TEST_PW),
                ("acct_only_restricted_wrong_pw", "203.0.113.86", "acct_locked@tmu.local", "WrongPassword!1"),
                ("acct_only_restricted_valid_pw", "203.0.113.87", "acct_locked@tmu.local", TEST_PW),
            ]
            fast_reject_cases = [
                ("source_restricted_wrong_pw", "203.0.113.80", "locked@tmu.local", "WrongPassword!1"),
                ("source_restricted_valid_pw", "203.0.113.80", "locked@tmu.local", TEST_PW),
            ]

            real_scrypt = hashlib.scrypt
            scrypt_calls: list[tuple[int, int, int, int]] = []

            def _spy_scrypt(password: bytes, *, salt: bytes, n: int, r: int, p: int, dklen: int = 64, **kw: Any) -> bytes:
                scrypt_calls.append((n, r, p, dklen))
                return real_scrypt(password, salt=salt, n=n, r=r, p=p, dklen=dklen, **kw)

            baseline_json: dict[str, Any] | None = None
            with patch("app.security.auth.hashlib.scrypt", side_effect=_spy_scrypt):
                for label, ip_addr, email_addr, pw_val in equalized_failure_cases:
                    before_len = len(scrypt_calls)
                    resp = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_addr),
                        json={"email": email_addr, "password": pw_val},
                    )
                    assert resp.status_code == 401, f"Non-401 status for {label}: {resp.status_code}"
                    assert "retry-after" not in {k.lower() for k in resp.headers.keys()}
                    assert len(scrypt_calls) == before_len + 1, f"Expected 1 scrypt call for {label}"
                    assert scrypt_calls[-1] == (SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)

                    body = resp.json()
                    assert body["error_code"] == "AUTHORIZATION_DENIED"
                    assert body["message"] == UNIFORM_LOGIN_FAILURE_MESSAGE
                    assert body["recovery_hint"] == UNIFORM_LOGIN_FAILURE_RECOVERY_HINT
                    assert body["retryable"] is False
                    assert body["diagnostics"] == {}
                    if baseline_json is None:
                        baseline_json = body
                    else:
                        assert body == baseline_json, f"Response body mismatch on {label}: {body}"

                for label, ip_addr, email_addr, pw_val in fast_reject_cases:
                    before_len = len(scrypt_calls)
                    resp = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_addr),
                        json={"email": email_addr, "password": pw_val},
                    )
                    assert resp.status_code == 401, f"Non-401 status for {label}: {resp.status_code}"
                    assert "retry-after" not in {k.lower() for k in resp.headers.keys()}
                    assert len(scrypt_calls) == before_len, (
                        f"Expected 0 scrypt calls for source-restricted {label}"
                    )
                    assert resp.json() == baseline_json

            # 5B. Fast SQLite pytest timing gate (`n_rounds = 20` per condition; for the full `N = 40`
            # live PostgreSQL 16.2 statistical benchmark see `scripts/benchmark_wp2_login_timing.py`
            # per `WP2-F03`): interleave 20 rounds across all 4 equalized probe classes using fresh
            # per-round clean observer IPs to cancel CPU scheduling drift.
            samples_ms: dict[str, list[float]] = {
                "unknown_account": [],
                "wrong_password": [],
                "deactivated_valid_pw": [],
                "acct_only_restricted_clean_ip": [],
            }
            for w in range(3):
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(f"198.18.0.{w + 1}"),
                    json={"email": "warmup@unknown.local", "password": "warmup"},
                )

            n_rounds = 20
            for rnd in range(n_rounds):
                round_probes = [
                    ("unknown_account", f"198.18.1.{rnd + 1}", f"unk-{rnd}@tmu.local", "ProbePass!2026"),
                    ("wrong_password", f"198.18.2.{rnd + 1}", "pm@tmu.local", "ProbePass!2026"),
                    ("deactivated_valid_pw", f"198.18.3.{rnd + 1}", "deactivated@tmu.local", TEST_PW),
                    (
                        "acct_only_restricted_clean_ip",
                        f"198.18.4.{rnd + 1}",
                        "acct_locked@tmu.local",
                        TEST_PW,
                    ),
                ]
                for key_name, ip_s, em_s, pw_s in round_probes:
                    t_start = time.perf_counter()
                    r_probe = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_s),
                        json={"email": em_s, "password": pw_s},
                    )
                    elapsed_ms = (time.perf_counter() - t_start) * 1000.0
                    assert r_probe.status_code == 401
                    samples_ms[key_name].append(elapsed_ms)

            medians = {k: statistics.median(v) for k, v in samples_ms.items()}
            for k, med in medians.items():
                assert med >= 8.0, f"Fast-path timing leak suspected for {k}: median={med:.2f}ms"
            ratio = max(medians.values()) / min(medians.values())
            assert ratio < 2.0, f"Excessive median timing divergence across states: {medians}"
    finally:
        engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 6. Security Audit Integration, Flood Deduplication, PII Redaction & DB Outage
# ─────────────────────────────────────────────────────────────────────────────


def test_wp2_security_audit_isolation_flood_bounds_audit_failure_and_db_outage(
    tmp_path: Path,
) -> None:
    """Verify WP-1 audit integration, flood write bounds, zero PII/activity leak, and fail-closed errors."""
    db_url = f"sqlite:///{(tmp_path / 'audit_outage.db').as_posix()}"
    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_ip_max_attempts=3,
        login_blocked_audit_interval_seconds=120,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    try:
        with _proxy_client(app) as client:
            # Seed second organisation (`org_b`) with `admin` and `platform_admin`, plus Org A `platform_admin`
            with Session(engine) as db:
                org_b = Organisation(name="Tenant B", slug="tenant-b")
                db.add(org_b)
                db.flush()
                org_a_pa = User(
                    organisation_id=settings.default_org_id,
                    email="pa_a@tmu.local",
                    display_name="Org A Platform Admin",
                    role="platform_admin",
                    password_hash=hash_password(TEST_PW),
                    is_active=True,
                )
                org_b_admin = User(
                    organisation_id=org_b.id,
                    email="admin_b@tenantb.local",
                    display_name="Org B Admin",
                    role="admin",
                    password_hash=hash_password(TEST_PW),
                    is_active=True,
                )
                org_b_pa = User(
                    organisation_id=org_b.id,
                    email="pa_b@tenantb.local",
                    display_name="Org B Platform Admin",
                    role="platform_admin",
                    password_hash=hash_password(TEST_PW),
                    is_active=True,
                )
                db.add_all([org_a_pa, org_b_admin, org_b_pa])
                db.commit()
                org_b_id = org_b.id

            # Record baseline operational `audit_events` count (`/api/v1/activity`)
            with Session(engine) as db:
                baseline_activity_count = int(
                    db.scalar(select(func.count(AuditEvent.id))) or 0
                )

            # 6A. Hostile flood with secret-stuffed User-Agent & emails:
            # 3 attempts trigger lockout (`2` `failed_invalid_credentials`, then on 3rd: `1` `failed_invalid_credentials` + `1` `lockout_triggered`),
            # followed by 35 blocked flood requests inside the 120s audit interval -> ONLY 1 `auth.login.rate_limited` row emitted!
            flood_ip = "203.0.113.199"
            hostile_ua = (
                "Mozilla/5.0 password='SuperSecretPlaintextPw!' "
                "Authorization: Bearer tmucat_secret_tok_999 victim@tmu.local"
            )
            for attempt in range(38):
                r_fl = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(flood_ip, user_agent=hostile_ua),
                    json={"email": "pm@tmu.local", "password": f"FloodSecretPass!{attempt}"},
                )
                assert r_fl.status_code == 401

            # Also send 5 unknown-account failures (`organisation_id=NULL`)
            for attempt in range(5):
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("203.0.113.201", user_agent=hostile_ua),
                        json={"email": "unknown.target@external.org", "password": f"UnkSecret!{attempt}"},
                    ).status_code
                    == 401
                )

            # Also exercise Phase 3 `account`-only restriction (`translator@tmu.local`) from a clean IP
            # so Org A receives a tenant-attributed `auth.login.rate_limited` row alongside the
            # `NULL`-org Phase 1 fast-rejected `auth.login.rate_limited` row (`WP2-F05`), without
            # disturbing `reviewer@tmu.local` used in section 6C below.
            now_aud = utcnow()
            tr_aud_keys = compute_login_bucket_keys(
                "translator@tmu.local", "203.0.113.202", settings
            )
            with Session(engine) as db:
                db.add(
                    LoginRateLimitBucket(
                        scope="account",
                        bucket_key=tr_aud_keys.account_key,
                        failure_count=25,
                        strike_level=1,
                        in_flight_count=0,
                        blocked_count=0,
                        window_started_at=now_aud,
                        last_failure_at=now_aud,
                        restricted_until=now_aud + timedelta(seconds=90),
                        expires_at=now_aud + timedelta(hours=24),
                        created_at=now_aud,
                        updated_at=now_aud,
                    )
                )
                db.commit()
            assert (
                client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.202", user_agent=hostile_ua),
                    json={"email": "translator@tmu.local", "password": TEST_PW},
                ).status_code
                == 401
            )

            with Session(engine) as db:
                # Zero operational `/api/v1/activity` (`audit_events`) rows created by login abuse!
                assert int(db.scalar(select(func.count(AuditEvent.id))) or 0) == baseline_activity_count

                # Verify bounded write amplification on `pm@tmu.local` during the 35-hit blocked flood:
                # - Pre-lockout attempts 1..3 emit `lockout_triggered` with `organisation_id == default_org_id`.
                # - Post-lockout attempts 4..38 fast-reject BEFORE `User` lookup (`WP2-F05`), emitting
                #   ONLY 1 throttled `auth.login.rate_limited` row with `organisation_id IS NULL` and `user_id IS NULL`!
                pm_email_hmac = compute_email_hmac("pm@tmu.local", settings)
                pm_events = list(
                    db.scalars(
                        select(AuthSecurityEvent)
                        .where(AuthSecurityEvent.organisation_id == settings.default_org_id)
                        .order_by(AuthSecurityEvent.created_at.asc())
                    ).all()
                )
                lock_events = [e for e in pm_events if e.event_type == "auth.login.lockout_triggered"]
                assert len(lock_events) == 1

                pm_fast_rl_events = list(
                    db.scalars(
                        select(AuthSecurityEvent).where(
                            AuthSecurityEvent.event_type == "auth.login.rate_limited",
                            AuthSecurityEvent.email_hmac == pm_email_hmac,
                        )
                    ).all()
                )
                assert len(pm_fast_rl_events) == 1, (
                    f"Expected 1 throttled auth.login.rate_limited row for 35 blocked flood hits, got {len(pm_fast_rl_events)}"
                )
                assert pm_fast_rl_events[0].organisation_id is None
                assert pm_fast_rl_events[0].user_id is None
                assert pm_fast_rl_events[0].metadata_json.get("fast_rejected") is True

                # Phase 3 `account`-only restriction on `reviewer@tmu.local` retains Org A attribution
                org_rl_events = [e for e in pm_events if e.event_type == "auth.login.rate_limited"]
                assert len(org_rl_events) == 1

                # Verify ZERO raw emails, raw passwords, raw tokens, or unmasked client IPs anywhere in DB!
                all_sec_rows = list(db.scalars(select(AuthSecurityEvent)).all())
                all_bucket_rows = list(db.scalars(select(LoginRateLimitBucket)).all())
                forbidden_substrings = (
                    "FloodSecretPass",
                    "UnkSecret",
                    "SuperSecretPlaintextPw",
                    "tmucat_secret_tok_999",
                    "unknown.target@external.org",
                    "victim@tmu.local",
                    "pm@tmu.local",
                    "203.0.113.199",
                    "203.0.113.201",
                )
                for ev in all_sec_rows:
                    serialized_ev = f"{ev.email_hmac}|{ev.ip_hmac}|{ev.ip_masked}|{ev.user_agent_summary}|{ev.metadata_json}"
                    for secret_s in forbidden_substrings:
                        assert secret_s not in serialized_ev
                for bk in all_bucket_rows:
                    assert len(bk.bucket_key) == 64
                    for secret_s in forbidden_substrings:
                        assert secret_s not in bk.bucket_key

            # 6B. Verify `/api/v1/admin/security-audit` tenant & `platform_admin` boundaries + `/api/v1/activity` isolation
            def _hdr_for(email: str, ip_s: str) -> dict[str, str]:
                res = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(ip_s),
                    json={"email": email, "password": TEST_PW},
                )
                assert res.status_code == 200
                return {"Authorization": f"Bearer {res.json()['access_token']}", **_ip_headers(ip_s)}

            ad_a_hdr = _hdr_for("admin@tmu.local", "198.51.100.210")
            pa_a_hdr = _hdr_for("pa_a@tmu.local", "198.51.100.211")
            ad_b_hdr = _hdr_for("admin_b@tenantb.local", "198.51.100.212")
            pa_b_hdr = _hdr_for("pa_b@tenantb.local", "198.51.100.213")

            for hdr_a in (ad_a_hdr, pa_a_hdr):
                aud_a = client.get("/api/v1/admin/security-audit?limit=100", headers=hdr_a)
                assert aud_a.status_code == 200
                items_a = aud_a.json()["items"]
                assert any(it["event_type"] == "auth.login.lockout_triggered" for it in items_a)
                assert any(it["event_type"] == "auth.login.rate_limited" for it in items_a)
                # Every visible item MUST belong strictly to Org A (never NULL-org unknown-account events or Org B!)
                assert all(it["organisation_id"] == settings.default_org_id for it in items_a)

            for hdr_b in (ad_b_hdr, pa_b_hdr):
                aud_b = client.get("/api/v1/admin/security-audit?limit=100", headers=hdr_b)
                assert aud_b.status_code == 200
                items_b = aud_b.json()["items"]
                assert all(it["organisation_id"] == org_b_id for it in items_b)
                assert not any(it["event_type"] == "auth.login.lockout_triggered" for it in items_b)

            act_a = client.get("/api/v1/activity", headers=ad_a_hdr)
            assert act_a.status_code == 200
            assert not any(
                str(ev.get("action", "")).startswith("auth.login.")
                for ev in act_a.json()["items"]
            )

            # 6C. Audit logging failure MUST NOT skip rate limiting or grant access!
            audit_fail_ip = "203.0.113.240"
            with patch(
                "app.services.login_abuse_service.record_auth_security_event",
                side_effect=RuntimeError("Simulated audit write failure"),
            ):
                # Wrong password during audit failure -> STILL returns 401 AND increments bucket counter!
                r_aud_fail_bad = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(audit_fail_ip),
                    json={"email": "reviewer@tmu.local", "password": "wrong-pw"},
                )
                assert r_aud_fail_bad.status_code == 401

                # Valid password during audit failure -> fails closed (503) and rolls back UserSession!
                with Session(engine) as db:
                    sess_before = int(db.scalar(select(func.count(UserSession.id))) or 0)
                r_aud_fail_good = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers(audit_fail_ip),
                    json={"email": "reviewer@tmu.local", "password": TEST_PW},
                )
                assert r_aud_fail_good.status_code == 503
                assert r_aud_fail_good.json()["message"] == UNIFORM_AUTH_UNAVAILABLE_MESSAGE

            with Session(engine) as db:
                assert int(db.scalar(select(func.count(UserSession.id))) or 0) == sess_before
                k_rv = compute_login_bucket_keys("reviewer@tmu.local", audit_fail_ip, settings)
                rv_b = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account_ip",
                        LoginRateLimitBucket.bucket_key == k_rv.account_ip_key,
                    )
                )
                assert rv_b is not None and rv_b.failure_count == 1

            # 6D. Database outage during precheck -> fails closed (`503`), never bypasses protection or leaks SQL!
            with patch(
                "app.services.login_abuse_service._lock_and_load_buckets",
                side_effect=OperationalError("SELECT 1", {}, Exception("connection refused pg_hba")),
            ):
                r_db_down = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.241"),
                    json={"email": "admin@tmu.local", "password": TEST_PW},
                )
                assert r_db_down.status_code == 503
                err_payload = r_db_down.json()
                assert err_payload["message"] == UNIFORM_AUTH_UNAVAILABLE_MESSAGE
                assert "pg_hba" not in str(err_payload)
                assert "SELECT" not in str(err_payload)
    finally:
        engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 7. Retention/Cleanup & Migration `0010` Round-Trip (SQLite & PostgreSQL 16)
# ─────────────────────────────────────────────────────────────────────────────


def _run_retention_and_migration_0010_assertions(
    db_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `0009 -> 0010 -> 0009 -> 0010` round-trip, SQL constraints, and bounded batch cleanup."""
    cfg = _alembic_cfg(db_url, monkeypatch)
    command.upgrade(cfg, "0009_p0b_wp1_session_hardening_and_security_audit")

    # Seed pre-0010 user, active session, and security audit event at revision 0009
    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_rate_limit_cleanup_batch_size=3,
    )
    engine_0009 = create_db_engine(db_url)
    try:
        with Session(engine_0009) as db:
            org = Organisation(name="Mig0010 Org", slug="mig0010-org")
            db.add(org)
            db.flush()
            u = User(
                organisation_id=org.id,
                email="mig0010@tmu.local",
                display_name="Migration 0010 User",
                role="admin",
                password_hash=hash_password(TEST_PW),
                is_active=True,
            )
            db.add(u)
            db.flush()
            raw_tok, sess_row = create_user_session(db, u, settings, ip_masked="198.51.100.0/24")
            ev_row = AuthSecurityEvent(
                organisation_id=org.id,
                user_id=u.id,
                actor_id=u.id,
                session_id=sess_row.id,
                event_type="auth.login.succeeded",
                outcome="success",
                ip_masked="198.51.100.0/24",
                user_agent_summary="Pre0010/1.0",
                metadata_json={"pre_0010": True},
            )
            db.add(ev_row)
            db.commit()
            seeded_user_id = u.id
            seeded_sess_id = sess_row.id
            seeded_ev_id = ev_row.id
    finally:
        engine_0009.dispose()

    # 7A. Upgrade `0009 -> 0010`
    command.upgrade(cfg, "0010_p0b_wp2_login_abuse_protection")
    engine_0010 = create_db_engine(db_url)
    try:
        with engine_0010.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == "0010_p0b_wp2_login_abuse_protection"
            tables = set(inspect(conn).get_table_names())
            assert "login_rate_limit_buckets" in tables
            idx_names = {ix["name"] for ix in inspect(conn).get_indexes("login_rate_limit_buckets")}
            assert "ix_login_rl_buckets_expires_at" in idx_names
            assert "ix_login_rl_buckets_restricted_until" in idx_names

        # Verify SQL constraints (`scope`, `length(bucket_key)=64`, non-negative counters, unique `(scope, bucket_key)`)
        with Session(engine_0010) as db:
            now = utcnow()
            valid_key = "a" * 64

            bad_scope = LoginRateLimitBucket(
                scope="invalid_scope",
                bucket_key=valid_key,
                window_started_at=now,
                expires_at=now + timedelta(hours=1),
            )
            db.add(bad_scope)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            bad_key_len = LoginRateLimitBucket(
                scope="account",
                bucket_key="raw_email_not_64_hex@tmu.local",
                window_started_at=now,
                expires_at=now + timedelta(hours=1),
            )
            db.add(bad_key_len)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            bad_neg = LoginRateLimitBucket(
                scope="ip",
                bucket_key=valid_key,
                failure_count=-1,
                window_started_at=now,
                expires_at=now + timedelta(hours=1),
            )
            db.add(bad_neg)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # Insert 5 expired rows and 2 active rows -> verify bounded batch cleanup (`batch_size=3`)
            for idx in range(5):
                db.add(
                    LoginRateLimitBucket(
                        scope="ip",
                        bucket_key=f"{idx:064x}",
                        failure_count=1,
                        window_started_at=now - timedelta(hours=26),
                        expires_at=now - timedelta(minutes=10 + idx),
                    )
                )
            for idx in range(2):
                db.add(
                    LoginRateLimitBucket(
                        scope="account",
                        bucket_key=f"{idx + 100:064x}",
                        failure_count=2,
                        window_started_at=now,
                        expires_at=now + timedelta(hours=24),
                    )
                )
            db.commit()

            # Duplicate `(scope, bucket_key)` rejected by unique constraint
            db.add(
                LoginRateLimitBucket(
                    scope="account",
                    bucket_key=f"{100:064x}",
                    failure_count=1,
                    window_started_at=now,
                    expires_at=now + timedelta(hours=24),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            purged_1 = purge_expired_login_rate_limit_buckets(db, settings, now=now)
            db.commit()
            assert purged_1 == 3  # Bounded by `cleanup_batch_size=3`
            purged_2 = purge_expired_login_rate_limit_buckets(db, settings, now=now)
            db.commit()
            assert purged_2 == 2  # Remaining 2 expired rows purged
            purged_3 = purge_expired_login_rate_limit_buckets(db, settings, now=now)
            db.commit()
            assert purged_3 == 0
            surviving = int(db.scalar(select(func.count(LoginRateLimitBucket.id))) or 0)
            assert surviving == 2  # Active unexpired rows untouched!
    finally:
        engine_0010.dispose()

    # 7B. Downgrade `0010 -> 0009` and verify pre-existing users, sessions, and security audit rows survive intact!
    command.downgrade(cfg, "0009_p0b_wp1_session_hardening_and_security_audit")
    engine_down = create_db_engine(db_url)
    try:
        with Session(engine_down) as db_d:
            tables_d = set(inspect(engine_down).get_table_names())
            assert "login_rate_limit_buckets" not in tables_d
            assert "auth_security_events" in tables_d
            assert db_d.get(User, seeded_user_id) is not None
            assert db_d.get(UserSession, seeded_sess_id) is not None
            assert db_d.get(AuthSecurityEvent, seeded_ev_id) is not None
    finally:
        engine_down.dispose()

    # 7C. Re-upgrade `0009 -> 0010` (`head`) and verify pre-0010 bearer session still authenticates cleanly!
    command.upgrade(cfg, "head")
    with TestClient(create_app(settings), client=("10.10.0.5", 53000)) as client_reup:
        me_res = client_reup.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {raw_tok}"},
        )
        assert me_res.status_code == 200
        assert me_res.json()["user"]["id"] == seeded_user_id


def test_wp2_sqlite_retention_and_migration_0010_roundtrip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'mig0010_sqlite.db').as_posix()}"
    _run_retention_and_migration_0010_assertions(db_url, tmp_path, monkeypatch)


def test_wp2_postgres16_retention_skip_locked_and_migration_0010_roundtrip(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pg_url = _create_isolated_pg_database(pg16_admin_url, "wp2_mig0010_pg")
    _run_retention_and_migration_0010_assertions(pg_url, tmp_path, monkeypatch)

    # Extra PostgreSQL 16 verification: `FOR UPDATE SKIP LOCKED` during retention cleanup
    # never blocks on an expired row locked by another transaction!
    settings = _make_hardened_settings(tmp_path, pg_url, login_rate_limit_cleanup_batch_size=10)
    engine = create_db_engine(pg_url)
    try:
        now = utcnow()
        locked_id = str(uuid.uuid4())
        free_id = str(uuid.uuid4())
        with Session(engine) as setup_db:
            setup_db.add_all(
                [
                    LoginRateLimitBucket(
                        id=locked_id,
                        scope="ip",
                        bucket_key="b" * 64,
                        failure_count=1,
                        window_started_at=now - timedelta(days=2),
                        expires_at=now - timedelta(hours=1),
                    ),
                    LoginRateLimitBucket(
                        id=free_id,
                        scope="ip",
                        bucket_key="c" * 64,
                        failure_count=1,
                        window_started_at=now - timedelta(days=2),
                        expires_at=now - timedelta(minutes=30),
                    ),
                ]
            )
            setup_db.commit()

        with Session(engine) as tx_holder, Session(engine) as tx_cleaner:
            # `tx_holder` holds an exclusive `FOR UPDATE` lock on `locked_id`
            locked_row = tx_holder.scalar(
                select(LoginRateLimitBucket)
                .where(LoginRateLimitBucket.id == locked_id)
                .with_for_update()
            )
            assert locked_row is not None

            # `tx_cleaner` skips `locked_id` immediately without blocking and purges `free_id`!
            purged = purge_expired_login_rate_limit_buckets(tx_cleaner, settings, now=now)
            tx_cleaner.commit()
            assert purged == 1

            tx_holder.rollback()

        with Session(engine) as verify_db:
            assert verify_db.get(LoginRateLimitBucket, free_id) is None
            assert verify_db.get(LoginRateLimitBucket, locked_id) is not None
    finally:
        engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 8. WP-2 Independent Security Review Remediation Regressions (WP2-F01..WP2-F04)
# ─────────────────────────────────────────────────────────────────────────────


def test_wp2_f01_restricted_flood_zero_scrypt_and_mixed_concurrent_postgres16(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP2-F01: Verify zero scrypt work on source-restricted floods & mixed concurrent requests."""
    db_url = _create_isolated_pg_database(pg16_admin_url, "wp2_f01_pg16")
    command.upgrade(_alembic_cfg(db_url, monkeypatch), "head")

    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_ip_max_attempts=3,
        login_account_ip_elevated_max_attempts=2,
        login_ip_max_attempts=6,
        login_account_elevated_threshold=10,
        login_account_max_attempts=25,
        login_account_lockout_base_seconds=30,
        login_account_lockout_max_seconds=120,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    real_scrypt = hashlib.scrypt
    scrypt_lock = threading.Lock()
    scrypt_counter = [0]

    def _counting_scrypt(*args: Any, **kwargs: Any) -> bytes:
        with scrypt_lock:
            scrypt_counter[0] += 1
        return real_scrypt(*args, **kwargs)

    try:
        with _proxy_client(app) as client:
            # 1) Trigger `account_ip` restriction on `pm@tmu.local` from `198.51.100.11` (3 failures)
            with patch("app.security.auth.hashlib.scrypt", side_effect=_counting_scrypt):
                scrypt_counter[0] = 0
                for _ in range(3):
                    r = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.11"),
                        json={"email": "pm@tmu.local", "password": "WrongPassword!1"},
                    )
                    assert r.status_code == 401
                assert scrypt_counter[0] == 3

                # Sustained 50-request blocked flood on `account_ip` (including valid password attempts!):
                # MUST execute ZERO `scrypt` calls and never bypass restriction!
                scrypt_counter[0] = 0
                for idx in range(50):
                    pw = TEST_PW if idx % 5 == 0 else f"FloodGuess!{idx}"
                    r = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.11"),
                        json={"email": "pm@tmu.local", "password": pw},
                    )
                    assert r.status_code == 401
                assert scrypt_counter[0] == 0

                # 2) Trigger `ip`-wide restriction on `198.51.100.12` (6 spray failures across unknown emails)
                scrypt_counter[0] = 0
                for idx in range(6):
                    r = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.12"),
                        json={"email": f"spray-{idx}@tmu.local", "password": "SprayGuess!1"},
                    )
                    assert r.status_code == 401
                assert scrypt_counter[0] == 6

                # Sustained 50-request blocked flood from `ip`-restricted `198.51.100.12` across
                # existing, unknown, and valid-credential accounts -> ZERO `scrypt` calls!
                scrypt_counter[0] = 0
                for idx in range(50):
                    target_em = "admin@tmu.local" if idx % 2 == 0 else f"rand-{idx}@tmu.local"
                    pw = TEST_PW if idx % 4 == 0 else "WrongPass!1"
                    r = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.12"),
                        json={"email": target_em, "password": pw},
                    )
                    assert r.status_code == 401
                assert scrypt_counter[0] == 0

                # 3) Mixed concurrent burst on live PostgreSQL 16 during active `account_ip` restriction:
                #    - 8 threads from restricted `198.51.100.11` with wrong passwords
                #    - 2 threads from restricted `198.51.100.11` with VALID password (`TEST_PW`)
                #    - 2 threads from clean `198.51.100.222` with VALID password (`TEST_PW`)
                #    Expected: all 10 restricted-IP threads -> 401 & 0 scrypt calls;
                #              both clean-IP threads -> 200 OK & 2 scrypt calls total!
                scrypt_counter[0] = 0
                barrier = threading.Barrier(12)
                results: list[tuple[str, int]] = []
                res_lock = threading.Lock()

                def _mixed_worker(tag: str, ip_addr: str, pw_val: str) -> None:
                    w_client = TestClient(app, client=("10.10.0.5", 50000))
                    barrier.wait(timeout=15)
                    resp = w_client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_addr),
                        json={"email": "pm@tmu.local", "password": pw_val},
                    )
                    with res_lock:
                        results.append((tag, resp.status_code))

                threads: list[threading.Thread] = []
                for i in range(8):
                    threads.append(
                        threading.Thread(
                            target=_mixed_worker,
                            args=("restricted_wrong", "198.51.100.11", f"Bad!{i}"),
                        )
                    )
                for _ in range(2):
                    threads.append(
                        threading.Thread(
                            target=_mixed_worker,
                            args=("restricted_valid", "198.51.100.11", TEST_PW),
                        )
                    )
                for i in range(2):
                    threads.append(
                        threading.Thread(
                            target=_mixed_worker,
                            args=("clean_valid", f"198.51.100.{220 + i}", TEST_PW),
                        )
                    )
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=30)

                assert len(results) == 12
                for tag, code in results:
                    if tag == "clean_valid":
                        assert code == 200
                    else:
                        assert code == 401
                assert scrypt_counter[0] == 2

                # 4) Cross-IP `account`-only restriction behavior (`WP2-F01` distinction):
                #    Seed active `account`-only restriction on `reviewer@tmu.local` (`failure_count=25`).
                #    - Clean attacker IP `198.51.100.99` probing repeatedly executes `scrypt` on
                #      attempts #1 and #2 (`elevated_max = 2`), locks `account_ip` on attempt #2,
                #      and executes `0` `scrypt` calls on attempts #3..#15!
                #    - Concurrent valid-credential requests from clean IPs during active `account`
                #      restriction ALL fail closed (`401`) without poisoning clean `account_ip` buckets,
                #      then succeed (`200`) once `account.restricted_until` expires!
                now_t = utcnow()
                rev_keys = compute_login_bucket_keys(
                    "reviewer@tmu.local", "198.51.100.99", settings
                )
                with Session(engine) as db:
                    db.add(
                        LoginRateLimitBucket(
                            scope="account",
                            bucket_key=rev_keys.account_key,
                            failure_count=25,
                            strike_level=1,
                            in_flight_count=0,
                            blocked_count=0,
                            window_started_at=now_t,
                            last_failure_at=now_t,
                            restricted_until=now_t + timedelta(seconds=60),
                            expires_at=now_t + timedelta(hours=24),
                            created_at=now_t,
                            updated_at=now_t,
                        )
                    )
                    db.commit()

                scrypt_counter[0] = 0
                for attempt in range(15):
                    r = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers("198.51.100.99"),
                        json={"email": "reviewer@tmu.local", "password": "BadProbe!1"},
                    )
                    assert r.status_code == 401
                # Exactly 2 scrypt calls before `account_ip` locked; 0 scrypt on attempts 3..15!
                assert scrypt_counter[0] == 2

                # Concurrent valid + invalid requests from clean IPs during active `account` restriction
                acct_barrier = threading.Barrier(6)
                acct_codes: list[int] = []

                def _acct_worker(idx: int) -> None:
                    w_client = TestClient(app, client=("10.10.0.5", 50000))
                    acct_barrier.wait(timeout=15)
                    pw = TEST_PW if idx % 2 == 0 else "Wrong!1"
                    resp = w_client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(f"203.0.113.{150 + idx}"),
                        json={"email": "reviewer@tmu.local", "password": pw},
                    )
                    with res_lock:
                        acct_codes.append(resp.status_code)

                acct_threads = [threading.Thread(target=_acct_worker, args=(i,)) for i in range(6)]
                for t in acct_threads:
                    t.start()
                for t in acct_threads:
                    t.join(timeout=30)
                assert acct_codes == [401] * 6

                # Expire `account.restricted_until`: clean valid-credential IP `203.0.113.150`
                # was NOT poisoned during the cooldown and immediately logs in `200 OK`!
                with Session(engine) as db:
                    acct_row = db.scalar(
                        select(LoginRateLimitBucket).where(
                            LoginRateLimitBucket.scope == "account",
                            LoginRateLimitBucket.bucket_key == rev_keys.account_key,
                        )
                    )
                    assert acct_row is not None
                    acct_row.restricted_until = now_t - timedelta(seconds=1)
                    db.commit()

                r_ok = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.150"),
                    json={"email": "reviewer@tmu.local", "password": TEST_PW},
                )
                assert r_ok.status_code == 200
    finally:
        engine.dispose()


def test_wp2_f02_scrypt_parameter_policy_bounds_and_controlled_rehash(
    tmp_path: Path,
) -> None:
    """WP2-F02: Verify approved scrypt bounds, weak/excessive/malformed rejection, and rehash."""
    # 1) Canonical approved hash generated by `hash_password()`
    canonical = hash_password(TEST_PW)
    parsed_canon = parse_approved_scrypt_hash(canonical)
    assert parsed_canon is not None
    assert parsed_canon.is_canonical is True
    assert is_valid_configured_scrypt_hash(canonical) is True
    assert needs_scrypt_rehash(canonical) is False
    assert verify_password(TEST_PW, canonical) is True
    assert verify_password("WrongPass!", canonical) is False

    # 2) Lower-than-approved work factors (`N < 8192`, non-power-of-two `N`, `r < 8`, `p < 1`, short salt)
    salt16 = b"0123456789abcdef"
    weak_n16_digest = hashlib.scrypt(TEST_PW.encode(), salt=salt16, n=16, r=8, p=1, dklen=32)
    weak_n4096_digest = hashlib.scrypt(TEST_PW.encode(), salt=salt16, n=4096, r=8, p=1, dklen=32)
    weak_r4_digest = hashlib.scrypt(TEST_PW.encode(), salt=salt16, n=8192, r=4, p=1, dklen=32)
    short_salt_digest = hashlib.scrypt(
        TEST_PW.encode(), salt=b"12345678", n=8192, r=8, p=1, dklen=32
    )
    weak_hashes = [
        f"scrypt$2$8$1${salt16.hex()}${weak_n16_digest.hex()}",
        f"scrypt$16$8$1${salt16.hex()}${weak_n16_digest.hex()}",
        f"scrypt$1024$8$1${salt16.hex()}${weak_n16_digest.hex()}",
        f"scrypt$4096$8$1${salt16.hex()}${weak_n4096_digest.hex()}",
        f"scrypt$8193$8$1${salt16.hex()}${weak_n4096_digest.hex()}",  # non-power-of-two N
        f"scrypt$8192$4$1${salt16.hex()}${weak_r4_digest.hex()}",
        f"scrypt$8192$8$0${salt16.hex()}${weak_n16_digest.hex()}",
        f"scrypt$8192$8$1${b'12345678'.hex()}${short_salt_digest.hex()}",  # 8B < 16B salt
    ]

    # 3) Excessively high N, r, and p values (CPU / memory DoS bombs)
    excessive_hashes = [
        f"scrypt$32768$8$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$65536$8$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$1048576$8$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$16$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$64$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$8$3${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$8$16${salt16.hex()}${'aa' * 32}",
        f"scrypt$16384$8$3${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$8$1${'ab' * 40}${'aa' * 32}",  # 40B > 32B salt
    ]

    # 4) Malformed, truncated, signed/leading-zero, non-hex, wrong-dklen, and oversized strings
    malformed_hashes: list[Any] = [
        None,
        "",
        "pbkdf2_sha256$260000$salt$digest",
        "scrypt$8192$8$1$onlyfiveparts",
        "scrypt$8192$8$1$aa$bb$extra",
        f"scrypt$08192$8$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$+8192$8$1${salt16.hex()}${'aa' * 32}",
        f"scrypt$8192$8$1$zzzz{'00' * 14}${'aa' * 32}",
        f"scrypt$8192$8$1${salt16.hex()}${'aa' * 16}",  # truncated 16B digest
        f"scrypt$8192$8$1${salt16.hex()}${'aa' * 31}a",  # odd-length hex
        "scrypt$8192$8$1$" + ("ab" * 200) + "$" + ("cd" * 32),  # > 256 chars
    ]

    # Direct `verify_password()` MUST reject every weak, excessive, and malformed hash with ZERO `scrypt` calls!
    with patch("app.security.auth.hashlib.scrypt") as mock_scrypt:
        for bad_h in [*weak_hashes, *excessive_hashes, *malformed_hashes]:
            assert parse_approved_scrypt_hash(bad_h) is None
            assert is_valid_configured_scrypt_hash(bad_h) is False
            assert needs_scrypt_rehash(bad_h) is False
            assert verify_password(TEST_PW, bad_h) is False
        assert mock_scrypt.call_count == 0

    # 5) End-to-end `/api/v1/auth/login` behavior:
    #    - Weak & excessive stored hashes execute canonical `(8192, 8, 1, 32)` dummy `scrypt`
    #      and fail closed (`401`, `reason="ineligible_account"`) with zero DoS & zero timing leak.
    #    - Bounded legacy hash (`scrypt$16384$8$1$<16B-salt>$<32B-digest>` and 24B-salt hash)
    #      authenticates valid password (`200 OK`), preserves hash on wrong password (`401`),
    #      and atomically upgrades `user.password_hash` to canonical `(8192, 8, 1, 16B)` on valid login!
    db_url = f"sqlite:///{(tmp_path / 'wp2_f02.db').as_posix()}"
    settings = _make_hardened_settings(tmp_path, db_url)
    app = create_app(settings)
    engine = create_db_engine(db_url)

    legacy_n16384_digest = hashlib.scrypt(
        TEST_PW.encode(), salt=salt16, n=16384, r=8, p=1, maxmem=36 * 1024 * 1024, dklen=32
    )
    legacy_n16384_hash = f"scrypt$16384$8$1${salt16.hex()}${legacy_n16384_digest.hex()}"
    assert is_valid_configured_scrypt_hash(legacy_n16384_hash) is True
    assert needs_scrypt_rehash(legacy_n16384_hash) is True

    salt24 = b"0123456789abcdef01234567"
    legacy_salt24_digest = hashlib.scrypt(
        TEST_PW.encode(), salt=salt24, n=8192, r=8, p=1, dklen=32
    )
    legacy_salt24_hash = f"scrypt$8192$8$1${salt24.hex()}${legacy_salt24_digest.hex()}"
    assert is_valid_configured_scrypt_hash(legacy_salt24_hash) is True
    assert needs_scrypt_rehash(legacy_salt24_hash) is True

    try:
        with _proxy_client(app) as client:
            with Session(engine) as db:
                db.add_all(
                    [
                        User(
                            organisation_id=settings.default_org_id,
                            email="weak_user@tmu.local",
                            display_name="Weak Hash User",
                            role="translator",
                            password_hash=weak_hashes[1],  # N=16 even with matching password!
                            is_active=True,
                        ),
                        User(
                            organisation_id=settings.default_org_id,
                            email="bomb_user@tmu.local",
                            display_name="Excessive Hash User",
                            role="translator",
                            password_hash=excessive_hashes[2],  # N=1048576
                            is_active=True,
                        ),
                        User(
                            organisation_id=settings.default_org_id,
                            email="legacy16k@tmu.local",
                            display_name="Legacy 16k User",
                            role="translator",
                            password_hash=legacy_n16384_hash,
                            is_active=True,
                        ),
                        User(
                            organisation_id=settings.default_org_id,
                            email="legacysalt24@tmu.local",
                            display_name="Legacy 24B Salt User",
                            role="reviewer",
                            password_hash=legacy_salt24_hash,
                            is_active=True,
                        ),
                    ]
                )
                db.commit()

            real_scrypt = hashlib.scrypt
            recorded_params: list[tuple[int, int, int, int]] = []

            def _record_scrypt(password: bytes, *, salt: bytes, n: int, r: int, p: int, dklen: int = 64, **kw: Any) -> bytes:
                recorded_params.append((n, r, p, dklen))
                return real_scrypt(password, salt=salt, n=n, r=r, p=p, dklen=dklen, **kw)

            with patch("app.security.auth.hashlib.scrypt", side_effect=_record_scrypt):
                # Weak hash (even with correct password!) -> runs canonical (8192, 8, 1, 32) dummy & returns 401
                recorded_params.clear()
                r_weak = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.201"),
                    json={"email": "weak_user@tmu.local", "password": TEST_PW},
                )
                assert r_weak.status_code == 401
                assert recorded_params == [(SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)]

                # Excessive N=1048576 hash -> runs canonical (8192, 8, 1, 32) dummy & returns 401
                recorded_params.clear()
                r_bomb = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.202"),
                    json={"email": "bomb_user@tmu.local", "password": TEST_PW},
                )
                assert r_bomb.status_code == 401
                assert recorded_params == [(SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)]

                # Wrong password on bounded legacy hash -> 401 and does NOT overwrite stored hash
                r_leg_bad = client.post(
                    "/api/v1/auth/login",
                    headers=_ip_headers("203.0.113.203"),
                    json={"email": "legacy16k@tmu.local", "password": "WrongPassword!1"},
                )
                assert r_leg_bad.status_code == 401
                with Session(engine) as db:
                    u16 = db.scalar(select(User).where(User.email == "legacy16k@tmu.local"))
                    assert u16 is not None
                    assert u16.password_hash == legacy_n16384_hash

                # Valid password on bounded legacy hashes -> 200 OK AND transparent atomic rehash to canonical!
                for legacy_email, ip_s in [
                    ("legacy16k@tmu.local", "203.0.113.204"),
                    ("legacysalt24@tmu.local", "203.0.113.205"),
                ]:
                    r_leg_ok = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_s),
                        json={"email": legacy_email, "password": TEST_PW},
                    )
                    assert r_leg_ok.status_code == 200
                    with Session(engine) as db:
                        u_row = db.scalar(select(User).where(User.email == legacy_email))
                        assert u_row is not None
                        assert u_row.password_hash.startswith(
                            f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}$"
                        )
                        assert needs_scrypt_rehash(u_row.password_hash) is False
                        assert verify_password(TEST_PW, u_row.password_hash) is True
                        ev = db.scalar(
                            select(AuthSecurityEvent)
                            .where(
                                AuthSecurityEvent.user_id == u_row.id,
                                AuthSecurityEvent.event_type == "auth.login.succeeded",
                            )
                            .order_by(AuthSecurityEvent.created_at.desc())
                        )
                        assert ev is not None
                        assert ev.metadata_json.get("password_hash_rehashed") is True

                    # Subsequent login with the newly canonicalized hash succeeds without rehash
                    r_again = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(ip_s),
                        json={"email": legacy_email, "password": TEST_PW},
                    )
                    assert r_again.status_code == 200
    finally:
        engine.dispose()


def test_wp2_f03_reproducible_benchmark_script_contract(pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """WP2-F03: Ensure committed `scripts/benchmark_wp2_login_timing.py` runs cleanly on PostgreSQL 16."""
    import importlib.util

    script_path = BACKEND_DIR.parent / "scripts" / "benchmark_wp2_login_timing.py"
    assert script_path.is_file(), f"Missing reproducible benchmark script: {script_path}"

    spec = importlib.util.spec_from_file_location("benchmark_wp2_login_timing", script_path)
    assert spec is not None and spec.loader is not None
    bench_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bench_mod)

    monkeypatch.setenv("TMU_CAT_TEST_POSTGRES_URL", pg16_admin_url)
    result = bench_mod.run_benchmark(engine_kind="postgres16", rounds=3, warmup_rounds=1)
    assert result["engine"] == "postgres16"
    assert "16." in result["server_version"]
    for name, summary in result["timing_equalized_conditions"].items():
        assert summary["samples"] == 3, name
        assert summary["scrypt_calls"] == 3, name
    for name, summary in result["source_restricted_fast_reject_conditions"].items():
        assert summary["samples"] == 3, name
        assert summary["scrypt_calls"] == 0, name
        assert summary["user_lookup_queries"] == 0, name


def test_wp2_f04_aggregate_account_threshold_math_and_max_cooldown_cap(
    tmp_path: Path,
) -> None:
    """WP2-F04: Verify exact default piecewise aggregate-counter math (10-IP burst) & 120s cap."""
    db_url = f"sqlite:///{(tmp_path / 'wp2_f04.db').as_posix()}"
    # Use exact production/staging default thresholds (`5, 2, 10, 25, 300s, 30s..120s`)
    settings = _make_hardened_settings(tmp_path, db_url)
    app = create_app(settings)
    engine = create_db_engine(db_url)
    t0 = utcnow()

    from starlette.requests import Request as StarletteRequest

    def _attempt(ip_addr: str, email_addr: str, pw_val: str, at_time: datetime) -> bool:
        req = StarletteRequest(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/auth/login",
                "client": ("10.10.0.5", 50000),
                "headers": [
                    (b"cf-connecting-ip", ip_addr.encode("ascii")),
                    (b"user-agent", b"VeritasCAT-WP2-F04-Test/1.0"),
                ],
            }
        )
        with Session(engine) as db:
            try:
                authenticate_with_login_abuse_protection(
                    db,
                    settings,
                    raw_email=email_addr,
                    raw_password=pw_val,
                    request=req,
                    now_override=at_time,
                )
                return True
            except CatDomainError as exc:
                assert exc.http_status == 401
                return False

    try:
        with _proxy_client(app):
            # 1) Single-IP attacker hammering `pm@tmu.local` across the full 300s window
            #    (including waiting out the 60s and 120s progressive `account_ip` lockouts!)
            #    can contribute AT MOST `5 + 1 + 1 = 7 < 25` failures -> NEVER triggers `account` lockout!
            for _ in range(10):
                assert _attempt("198.51.100.1", "pm@tmu.local", "Wrong!1", t0) is False
            # At t0 + 61s (`account_ip` Strike 1 expired): 1 failure -> locks for 120s (`t0 + 181s`)
            for _ in range(4):
                assert (
                    _attempt("198.51.100.1", "pm@tmu.local", "Wrong!1", t0 + timedelta(seconds=61))
                    is False
                )
            # At t0 + 182s (`account_ip` Strike 2 expired): 1 failure -> locks for 240s (`t0 + 422s > 300s`)
            for _ in range(4):
                assert (
                    _attempt("198.51.100.1", "pm@tmu.local", "Wrong!1", t0 + timedelta(seconds=182))
                    is False
                )

            pm_keys = compute_login_bucket_keys("pm@tmu.local", "198.51.100.1", settings)
            with Session(engine) as db:
                pm_acct = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == pm_keys.account_key,
                    )
                )
                assert pm_acct is not None
                assert pm_acct.failure_count == 7
                assert pm_acct.restricted_until is None

            # Legitimate user signing into `pm@tmu.local` from clean IP succeeds immediately!
            assert (
                _attempt("198.51.100.250", "pm@tmu.local", TEST_PW, t0 + timedelta(seconds=183))
                is True
            )

            # 2) Exact immediate multi-IP burst math on `admin@tmu.local`:
            #    - IP #1: 5 failures (+2 blocked) -> `account.failure_count == 5`
            #    - IP #2: 5 failures (+2 blocked) -> `account.failure_count == 10` (elevated!)
            #    - IPs #3..#9 (7 IPs): 2 failures each (+2 blocked) -> `10 + 14 = 24` (`restricted_until` STILL None!)
            #    - IP #10: 1st failure -> `25 >= 25` -> triggers Strike 1 `30s` global cooldown!
            adm_keys = compute_login_bucket_keys("admin@tmu.local", "203.0.113.1", settings)
            for ip_idx in (1, 2):
                for _ in range(7):
                    assert (
                        _attempt(f"203.0.113.{ip_idx}", "admin@tmu.local", "Wrong!1", t0)
                        is False
                    )
            for ip_idx in range(3, 10):
                for _ in range(4):
                    assert (
                        _attempt(f"203.0.113.{ip_idx}", "admin@tmu.local", "Wrong!1", t0)
                        is False
                    )

            with Session(engine) as db:
                adm_acct = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == adm_keys.account_key,
                    )
                )
                assert adm_acct is not None
                assert adm_acct.failure_count == 24
                assert adm_acct.restricted_until is None

            # 10th distinct IP sends 1 failure -> hits 25 -> triggers 30s Strike 1 `account` cooldown!
            assert _attempt("203.0.113.10", "admin@tmu.local", "Wrong!1", t0) is False
            with Session(engine) as db:
                adm_acct = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == adm_keys.account_key,
                    )
                )
                assert adm_acct is not None
                assert adm_acct.failure_count == 25
                assert adm_acct.strike_level == 1
                assert ensure_utc(adm_acct.restricted_until) == ensure_utc(
                    t0 + timedelta(seconds=30)
                )

            # 3) Progressive global `account` cooldown schedule: `30s -> 60s -> 120s -> 120s (hard cap)`
            # Strike 2 at `t0 + 31s` -> `60s`
            assert (
                _attempt("203.0.113.11", "admin@tmu.local", "Wrong!1", t0 + timedelta(seconds=31))
                is False
            )
            # Strike 3 at `t0 + 92s` -> `120s`
            assert (
                _attempt("203.0.113.12", "admin@tmu.local", "Wrong!1", t0 + timedelta(seconds=92))
                is False
            )
            # Strike 4 at `t0 + 213s` -> strictly capped at `120s` (`t0 + 333s`), never 240s!
            t_s4 = t0 + timedelta(seconds=213)
            assert _attempt("203.0.113.13", "admin@tmu.local", "Wrong!1", t_s4) is False
            with Session(engine) as db:
                adm_acct = db.scalar(
                    select(LoginRateLimitBucket).where(
                        LoginRateLimitBucket.scope == "account",
                        LoginRateLimitBucket.bucket_key == adm_keys.account_key,
                    )
                )
                assert adm_acct is not None
                assert adm_acct.strike_level == 4
                assert ensure_utc(adm_acct.restricted_until) == ensure_utc(
                    t_s4 + timedelta(seconds=120)
                )

            # During the 120s global cooldown (`t_s4 + 60s`), clean-IP valid login is denied (`401`),
            # and immediately after the 120s cap expires (`t_s4 + 121s`), clean-IP valid login succeeds!
            assert (
                _attempt("203.0.113.250", "admin@tmu.local", TEST_PW, t_s4 + timedelta(seconds=60))
                is False
            )
            assert (
                _attempt("203.0.113.250", "admin@tmu.local", TEST_PW, t_s4 + timedelta(seconds=121))
                is True
            )
    finally:
        engine.dispose()


def test_wp2_f05_fast_reject_skips_user_lookup_and_equalizes_existing_unknown_deactivated(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP2-F05: Verify zero `User` lookups, zero `scrypt` work, `NULL` user/org audit fields,
    identical public responses, and timing parity across existing, unknown, and deactivated
    accounts under active `account_ip` restriction, active `ip` restriction, and concurrent
    burst overflow on live PostgreSQL 16.
    """
    db_url = _create_isolated_pg_database(pg16_admin_url, "wp2_f05_pg16")
    command.upgrade(_alembic_cfg(db_url, monkeypatch), "head")

    settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_ip_max_attempts=3,
        login_ip_max_attempts=5,
        login_blocked_audit_interval_seconds=120,
    )
    app = create_app(settings)
    engine = create_db_engine(db_url)

    real_scrypt = hashlib.scrypt
    scrypt_calls = [0]
    user_sql_queries = [0]
    tracking_enabled = [False]

    def _spy_scrypt(*args: Any, **kwargs: Any) -> bytes:
        if tracking_enabled[0]:
            scrypt_calls[0] += 1
        return real_scrypt(*args, **kwargs)

    def _on_before_cursor_execute(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if tracking_enabled[0]:
            normalized_sql = " ".join(statement.lower().split())
            if (
                " from users " in normalized_sql
                or ' from "users" ' in normalized_sql
                or normalized_sql.endswith(" from users")
                or normalized_sql.endswith(' from "users"')
            ):
                user_sql_queries[0] += 1

    event.listen(Engine, "before_cursor_execute", _on_before_cursor_execute)

    try:
        with _proxy_client(app) as client:
            now = utcnow()
            lock_until = now + timedelta(minutes=15)
            exp_until = now + timedelta(hours=24)

            existing_email = "pm@tmu.local"
            deactivated_email = "f05_deactivated@tmu.local"
            unknown_email = "f05_nonexistent@tmu.local"

            acct_ip_source = "198.51.100.51"
            ip_only_source = "198.51.100.52"
            burst_acct_ip_source = "198.51.100.53"
            burst_ip_source = "198.51.100.54"

            with Session(engine) as db:
                db.add(
                    User(
                        organisation_id=settings.default_org_id,
                        email=deactivated_email,
                        display_name="F05 Deactivated User",
                        role="translator",
                        password_hash=hash_password(TEST_PW),
                        is_active=False,
                    )
                )

                # 1) Seed active `account_ip` restrictions for existing, deactivated, and unknown emails
                for em in (existing_email, deactivated_email, unknown_email):
                    k = compute_login_bucket_keys(em, acct_ip_source, settings)
                    db.add(
                        LoginRateLimitBucket(
                            scope="account_ip",
                            bucket_key=k.account_ip_key,
                            failure_count=3,
                            strike_level=1,
                            in_flight_count=0,
                            blocked_count=0,
                            window_started_at=now,
                            last_failure_at=now,
                            restricted_until=lock_until,
                            expires_at=exp_until,
                            created_at=now,
                            updated_at=now,
                        )
                    )

                # 2) Seed active `ip` restriction on `ip_only_source`
                k_ip = compute_login_bucket_keys("any@tmu.local", ip_only_source, settings)
                db.add(
                    LoginRateLimitBucket(
                        scope="ip",
                        bucket_key=k_ip.ip_key,
                        failure_count=5,
                        strike_level=1,
                        in_flight_count=0,
                        blocked_count=0,
                        window_started_at=now,
                        last_failure_at=now,
                        restricted_until=lock_until,
                        expires_at=exp_until,
                        created_at=now,
                        updated_at=now,
                    )
                )

                # 3) Seed concurrent `in_flight` burst overflow (`in_flight_count == effective_max`,
                #    `restricted_until IS NULL`) on both `account_ip` and `ip`
                for em in (existing_email, deactivated_email, unknown_email):
                    kb = compute_login_bucket_keys(em, burst_acct_ip_source, settings)
                    db.add(
                        LoginRateLimitBucket(
                            scope="account_ip",
                            bucket_key=kb.account_ip_key,
                            failure_count=0,
                            strike_level=0,
                            in_flight_count=settings.login_account_ip_max_attempts,
                            in_flight_until=now + timedelta(seconds=25),
                            blocked_count=0,
                            window_started_at=now,
                            restricted_until=None,
                            expires_at=exp_until,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                kb_ip = compute_login_bucket_keys("any@tmu.local", burst_ip_source, settings)
                db.add(
                    LoginRateLimitBucket(
                        scope="ip",
                        bucket_key=kb_ip.ip_key,
                        failure_count=0,
                        strike_level=0,
                        in_flight_count=settings.login_ip_max_attempts,
                        in_flight_until=now + timedelta(seconds=25),
                        blocked_count=0,
                        window_started_at=now,
                        restricted_until=None,
                        expires_at=exp_until,
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.commit()

            hostile_ua = (
                "Mozilla/5.0 Authorization: Bearer tmucat_f05_secret "
                "password=PlainSecret123 pm@tmu.local"
            )

            matrix_cases = [
                # Active `account_ip` restriction (existing, unknown, deactivated; valid & wrong passwords)
                ("acct_ip_existing_valid_pw", acct_ip_source, existing_email, TEST_PW),
                ("acct_ip_existing_wrong_pw", acct_ip_source, existing_email, "Wrong!1"),
                ("acct_ip_unknown", acct_ip_source, unknown_email, "Wrong!1"),
                ("acct_ip_deactivated_valid_pw", acct_ip_source, deactivated_email, TEST_PW),
                ("acct_ip_deactivated_wrong_pw", acct_ip_source, deactivated_email, "Wrong!1"),
                # Active `ip` restriction (existing, unknown, deactivated)
                ("ip_existing_valid_pw", ip_only_source, existing_email, TEST_PW),
                ("ip_unknown", ip_only_source, unknown_email, "Wrong!1"),
                ("ip_deactivated_valid_pw", ip_only_source, deactivated_email, TEST_PW),
                # Concurrent `in_flight` burst overflow (`account_ip` and `ip`; existing, unknown, deactivated)
                ("burst_acct_ip_existing", burst_acct_ip_source, existing_email, TEST_PW),
                ("burst_acct_ip_unknown", burst_acct_ip_source, unknown_email, "Wrong!1"),
                ("burst_acct_ip_deactivated", burst_acct_ip_source, deactivated_email, TEST_PW),
                ("burst_ip_existing", burst_ip_source, existing_email, TEST_PW),
                ("burst_ip_unknown", burst_ip_source, unknown_email, "Wrong!1"),
                ("burst_ip_deactivated", burst_ip_source, deactivated_email, TEST_PW),
            ]

            baseline_body: dict[str, Any] | None = None
            with patch("app.security.auth.hashlib.scrypt", side_effect=_spy_scrypt):
                tracking_enabled[0] = True
                scrypt_calls[0] = 0
                user_sql_queries[0] = 0

                for label, src_ip, em, pw in matrix_cases:
                    resp = client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(src_ip, user_agent=hostile_ua),
                        json={"email": em, "password": pw},
                    )
                    assert resp.status_code == 401, label
                    assert "retry-after" not in {h.lower() for h in resp.headers.keys()}, label
                    body = resp.json()
                    assert body["error_code"] == "AUTHORIZATION_DENIED"
                    assert body["message"] == UNIFORM_LOGIN_FAILURE_MESSAGE
                    assert body["recovery_hint"] == UNIFORM_LOGIN_FAILURE_RECOVERY_HINT
                    if baseline_body is None:
                        baseline_body = body
                    else:
                        assert body == baseline_body, f"Body mismatch on {label}"

                tracking_enabled[0] = False

            # Hard WP2-F05 invariants: ZERO `scrypt` calls AND ZERO `users`-table SQL queries!
            assert scrypt_calls[0] == 0
            assert user_sql_queries[0] == 0

            # Verify fast-rejected audit rows carry `organisation_id IS NULL` & `user_id IS NULL`,
            # preserve throttling (1 row per restricting bucket despite multiple hits), sanitize UA,
            # and do not leak across tenant `/api/v1/admin/security-audit` endpoints.
            with Session(engine) as db:
                fast_events = list(
                    db.scalars(
                        select(AuthSecurityEvent).where(
                            AuthSecurityEvent.event_type == "auth.login.rate_limited"
                        )
                    ).all()
                )
                # 3 `account_ip` buckets + 1 `ip` bucket + 3 `burst_acct_ip` + 1 `burst_ip` = 8 throttled rows
                # (14 requests sent; repeated requests on the same restricting bucket were throttled!)
                assert len(fast_events) == 8
                for ev in fast_events:
                    assert ev.organisation_id is None
                    assert ev.user_id is None
                    assert ev.metadata_json.get("fast_rejected") is True
                    serialized = f"{ev.user_agent_summary}|{ev.metadata_json}"
                    assert "tmucat_f05_secret" not in serialized
                    assert "PlainSecret123" not in serialized
                    assert "pm@tmu.local" not in serialized

            admin_login = client.post(
                "/api/v1/auth/login",
                headers=_ip_headers("198.51.100.250"),
                json={"email": "admin@tmu.local", "password": TEST_PW},
            )
            assert admin_login.status_code == 200
            admin_token = admin_login.json()["access_token"]
            aud_resp = client.get(
                "/api/v1/admin/security-audit?limit=100",
                headers={
                    "Authorization": f"Bearer {admin_token}",
                    **_ip_headers("198.51.100.250"),
                },
            )
            assert aud_resp.status_code == 200
            # NULL-org fast-rejected rows never leak into tenant-scoped security-audit results
            assert all(
                item["organisation_id"] == settings.default_org_id
                for item in aud_resp.json()["items"]
            )

            # Timing parity verification (`WP2-F05` Req #8): 30 interleaved rounds across
            # existing, unknown, and deactivated accounts under both `account_ip` and `ip`
            # fast-rejection on live PostgreSQL 16.
            fast_timing_cases = [
                ("acct_ip_existing", acct_ip_source, existing_email, TEST_PW),
                ("acct_ip_unknown", acct_ip_source, unknown_email, TEST_PW),
                ("acct_ip_deactivated", acct_ip_source, deactivated_email, TEST_PW),
                ("ip_existing", ip_only_source, existing_email, TEST_PW),
                ("ip_unknown", ip_only_source, unknown_email, TEST_PW),
                ("ip_deactivated", ip_only_source, deactivated_email, TEST_PW),
            ]
            timing_samples: dict[str, list[float]] = {k: [] for k, *_ in fast_timing_cases}

            # Warmup
            for _, src_ip, em, pw in fast_timing_cases:
                assert (
                    client.post(
                        "/api/v1/auth/login",
                        headers=_ip_headers(src_ip),
                        json={"email": em, "password": pw},
                    ).status_code
                    == 401
                )

            with patch("app.security.auth.hashlib.scrypt", side_effect=_spy_scrypt):
                tracking_enabled[0] = True
                scrypt_calls[0] = 0
                user_sql_queries[0] = 0
                n_fast_rounds = 30
                for rnd in range(n_fast_rounds):
                    off = rnd % len(fast_timing_cases)
                    rotated = fast_timing_cases[off:] + fast_timing_cases[:off]
                    for label, src_ip, em, pw in rotated:
                        t_s = time.perf_counter()
                        r_t = client.post(
                            "/api/v1/auth/login",
                            headers=_ip_headers(src_ip),
                            json={"email": em, "password": pw},
                        )
                        dt_ms = (time.perf_counter() - t_s) * 1000.0
                        assert r_t.status_code == 401
                        timing_samples[label].append(dt_ms)
                tracking_enabled[0] = False

            assert scrypt_calls[0] == 0
            assert user_sql_queries[0] == 0

            fast_medians = {k: statistics.median(v) for k, v in timing_samples.items()}
            spread_ms = max(fast_medians.values()) - min(fast_medians.values())
            assert spread_ms < 5.0, (
                f"Material fast-reject timing divergence between existing/unknown/deactivated: "
                f"medians={fast_medians}, spread={spread_ms:.2f}ms"
            )
    finally:
        event.remove(Engine, "before_cursor_execute", _on_before_cursor_execute)
        engine.dispose()


def test_wp2_f06_global_account_lockout_hard_120s_configuration_cap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP2-F06: Enforce strict 120s absolute upper bound on global `account` lockout duration
    while preserving configurability of `account_ip` and `ip` dimensions.
    """
    assert MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS == 120
    db_url = f"sqlite:///{(tmp_path / 'wp2_f06.db').as_posix()}"

    # 1) Values up to 120s succeed, and `account_ip` / `ip` remain configurable up to 86,400s
    valid_max = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_lockout_base_seconds=120,
        login_account_lockout_max_seconds=120,
        login_account_ip_lockout_base_seconds=120,
        login_account_ip_lockout_max_seconds=3600,
        login_ip_lockout_base_seconds=180,
        login_ip_lockout_max_seconds=7200,
        login_rate_limit_retention_seconds=86400,
    )
    valid_max.validate_deployment_security()
    assert valid_max.login_account_lockout_max_seconds == 120
    assert valid_max.login_account_ip_lockout_max_seconds == 3600
    assert valid_max.login_ip_lockout_max_seconds == 7200

    # 2) Any `login_account_lockout_max_seconds` or `login_account_lockout_base_seconds` > 120 fails validation
    for bad_max in (121, 125, 180, 300, 900, 3600, 86400):
        with pytest.raises(ValueError, match="TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS"):
            _make_hardened_settings(
                tmp_path,
                db_url,
                login_account_lockout_base_seconds=30,
                login_account_lockout_max_seconds=bad_max,
            )

    for bad_base in (121, 180, 3600):
        with pytest.raises(ValueError, match="TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_BASE_SECONDS"):
            _make_hardened_settings(
                tmp_path,
                db_url,
                login_account_lockout_base_seconds=bad_base,
                login_account_lockout_max_seconds=120,
            )

    # Also verify environment-variable ingestion fails fast when > 120s
    monkeypatch.setenv("TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS", "121")
    with pytest.raises(ValueError, match="TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS"):
        Settings(database_url=db_url, storage_root=tmp_path / "env_s")
    monkeypatch.delenv("TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS", raising=False)

    # 3) Defense-in-depth strike calculation: even at high strike levels or if a Settings
    #    attribute were mutated post-construction, `_record_failure_on_buckets` cannot exceed 120s!
    from app.services.login_abuse_service import _record_failure_on_buckets

    tampered_settings = _make_hardened_settings(
        tmp_path,
        db_url,
        login_account_max_attempts=1,
        login_account_elevated_threshold=1,
        login_account_lockout_base_seconds=60,
        login_account_lockout_max_seconds=120,
    )
    object.__setattr__(tampered_settings, "login_account_lockout_max_seconds", 3600)
    object.__setattr__(tampered_settings, "login_account_lockout_base_seconds", 600)

    now = utcnow()
    for strike in (0, 1, 2, 5, 20):
        buckets = {
            scope: LoginRateLimitBucket(
                scope=scope,
                bucket_key=scope[0] * 64,
                failure_count=0,
                strike_level=strike,
                in_flight_count=0,
                blocked_count=0,
                window_started_at=now,
                expires_at=now + timedelta(hours=24),
                created_at=now,
                updated_at=now,
            )
            for scope in ("account", "ip", "account_ip")
        }
        triggered, _, _ = _record_failure_on_buckets(buckets, tampered_settings, now)
        assert "account" in triggered
        acct_until = ensure_utc(buckets["account"].restricted_until)
        assert acct_until is not None
        acct_seconds = int(round((acct_until - now).total_seconds()))
        assert 1 <= acct_seconds <= MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS


