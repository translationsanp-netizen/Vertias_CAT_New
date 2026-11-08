"""P0-B WP-3 Security, Concurrency, Rollback & Migration Suite:
Enterprise Password Policy, Authenticated Password Change & Secure Password Reset.

Covers all required WP-3 acceptance gates across both SQLite and live PostgreSQL 16:
1. Centralized password policy (`15`..`256` Unicode code points, `<= 1024` UTF-8 bytes,
   passphrases with spaces, Dari/Pashto/CJK/emoji Unicode without silent trimming or
   NFC/NFKC mutation, unsafe control/bidi/surrogate rejection, deterministic local
   common-password blocklist, account-identifier rejection, pre-WP-3 hash login
   compatibility, dev/hardened bootstrap validation, and zero raw password leakage).
2. Enforcement across ALL password-writing paths (`POST /api/v1/auth/password/change`,
   `PATCH /api/v1/auth/profile`, `POST /api/v1/admin/users`,
   `PATCH /api/v1/admin/users/{user_id}`, `POST /api/v1/auth/password-reset/confirm`,
   and `Settings` / `seed_default_identities`).
3. Authenticated password change (`POST /api/v1/auth/password/change`) revoking ALL
   sessions for the user INCLUDING the performing session, rejecting current-password
   reuse, revoking outstanding reset tokens, and preserving other users' sessions.
4. Enumeration-safe password reset request (`POST /api/v1/auth/password-reset/request`),
   DB-backed pseudonymous HMAC rate limiting (`email`, `ip`, `email_ip`), active token
   cap & superseding, inactive/unknown non-dispatch, and delivery adapter safety
   (`InMemoryTest`, `SafeLocalDev`, `Disabled` fail-closed in hardened envs, and TLS `SMTP`).
5. Single-use password reset confirmation (`POST /api/v1/auth/password-reset/confirm`),
   non-consumption of valid tokens on policy failure (both global and account-identifier
   rules), replay/expiry/revocation/tamper/malformed uniform rejection, session & sibling
   token revocation, and non-session-authenticating token boundary.
6. Concurrency races (simultaneous reset token double-redemption & simultaneous password
   change) and atomic transaction rollback / fail-closed `503` guarantees on both SQLite
   and live PostgreSQL 16.2, plus `0011_p0b_wp3_password_reset` round-trip verification.
"""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import logging
import os
from pathlib import Path
import random
import statistics
import tempfile
import threading
import time
from typing import Any
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, undefer

from app.config import (
    DEFAULT_DEV_DEMO_PASSWORD,
    LEGACY_DEV_DEMO_PASSWORD,
    Settings,
)
from app.db.models import (
    AuditEvent,
    AuthSecurityEvent,
    LoginRateLimitBucket,
    Organisation,
    PasswordResetDeliveryOutbox,
    PasswordResetRateLimitBucket,
    PasswordResetToken,
    ProcessingJob,
    User,
    UserSession,
    utcnow,
)
from app.db.session import create_db_engine
from app.main import create_app
from app.security.auth import create_user_session, hash_password, verify_password
from app.services.password_policy_service import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    AccountPasswordContext,
    PasswordPolicyViolationError,
    validate_password_policy,
)
from app.services.password_reset_delivery import (
    DisabledPasswordResetDeliveryAdapter,
    InMemoryTestPasswordResetDeliveryAdapter,
    PasswordResetDeliveryError,
    PasswordResetDeliveryRequest,
    SafeLocalDevPasswordResetDeliveryAdapter,
    SmtpPasswordResetDeliveryAdapter,
)
from app.services.password_reset_outbox import process_password_reset_outbox_batch
from app.services.password_reset_service import (
    compute_reset_token_hmac,
    purge_expired_password_reset_records,
)
from app.services.security_audit_service import record_auth_security_event

BACKEND_DIR = Path(__file__).resolve().parents[2]
TEST_BOOTSTRAP_PW = "Wp3EnterpriseBootstrap#2026!"
TEST_SESSION_SECRET = "99887766554433221100ffeeddccbbaa99887766554433221100ffeeddccbbaa"
TEST_AUDIT_SECRET = "1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef"
TEST_RESET_SECRET = "fedcba0987654321fedcba0987654321fedcba0987654321fedcba0987654321"


def _make_settings(
    tmp_path: Path,
    *,
    db_url: str | None = None,
    environment: str = "staging",
    **overrides: Any,
) -> Settings:
    target_db = db_url or f"sqlite:///{(tmp_path / f'wp3_{uuid.uuid4().hex[:8]}.db').as_posix()}"
    base: dict[str, Any] = {
        "environment": environment,
        "database_url": target_db,
        "storage_backend": "local",
        "storage_root": tmp_path / f"store_{uuid.uuid4().hex[:8]}",
        "session_secret": TEST_SESSION_SECRET,
        "security_audit_hmac_secret": TEST_AUDIT_SECRET,
        "password_reset_hmac_secret": TEST_RESET_SECRET,
        "require_authenticated_session": True,
        "allow_dev_actor_header": False,
        "default_demo_password": TEST_BOOTSTRAP_PW,
        "cors_origins": "https://tmu-cat-staging-frontend.pages.dev",
        "password_reset_url_template": "https://tmu-cat-staging-frontend.pages.dev/reset-password?token={token}",
        "password_reset_outbox_worker_enabled": False,
    }
    base.update(overrides)
    return Settings(**base)


def _drain_outbox(app: Any) -> Any:
    return app.state.password_reset_outbox_worker.drain_now()


def _login(
    client: TestClient,
    email: str,
    password: str = TEST_BOOTSTRAP_PW,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, f"Login failed for {email}: {res.status_code} {res.text}"
    body = res.json()
    tok = body["access_token"]
    return tok, {"Authorization": f"Bearer {tok}"}, body


def _normalize_psycopg_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql://" + url[len("postgresql://") :]
    return url


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    ext_url = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if ext_url:
        sa_url = (
            "postgresql+psycopg://" + ext_url.split("://", 1)[1]
            if not ext_url.startswith("postgresql+psycopg://")
            else ext_url
        )
        yield sa_url
        return

    pgserver = pytest.importorskip("pgserver")
    pg_tmp = Path(tempfile.mkdtemp(prefix="tmu-wp3-pg16-"))
    srv = pgserver.get_server(str(pg_tmp / "pgdata"))
    try:
        raw_uri = srv.get_uri()
        sa_uri = (
            "postgresql+psycopg://" + raw_uri.split("://", 1)[1]
            if not raw_uri.startswith("postgresql+psycopg://")
            else raw_uri
        )
        yield sa_uri
    finally:
        srv.cleanup()


def _create_pg16_db(admin_sa_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    admin_libpq = admin_sa_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(admin_libpq, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    return make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)


# ── 1. Centralized Password Policy & All Password-Writing Paths ───────────────


def test_wp3_password_policy_boundaries_unicode_no_mutation_blocklist_and_identifiers() -> None:
    ctx = AccountPasswordContext(
        email="mariam.karimi@tmu.local",
        display_name="Mariam Karimi",
        organisation_slug="tmu-standalone",
        organisation_name="Translation Management Unit",
        role="translator",
    )

    # Exact length boundaries: 14 rejected, 15 accepted, 256 accepted, 257 rejected
    with pytest.raises(PasswordPolicyViolationError) as e_short:
        validate_password_policy("Abcdefghijk!14", account_context=ctx)
    assert e_short.value.rule == "min_length"
    assert "Abcdefghijk!14" not in str(e_short.value)

    validate_password_policy("DistinctPhrase1", account_context=ctx)  # 15 chars
    pw_256 = (" SolarWindRiver8!" * 16)[:256]
    assert len(pw_256) == PASSWORD_MAX_LENGTH
    validate_password_policy(pw_256, account_context=ctx)

    with pytest.raises(PasswordPolicyViolationError) as e_long:
        validate_password_policy(pw_256 + "X", account_context=ctx)
    assert e_long.value.rule == "max_length"

    # Passphrases with spaces, Dari/Pashto with ZWNJ (\u200c), CJK, accented Latin, and emoji with ZWJ (\u200d)
    for valid_pw in (
        "quiet mountain river lantern sky",  # pure lowercase + spaces (zero composition rules!)
        "دریای کابل می‌درخشد در بهار ۲۰۲۶",  # Dari with ZWNJ U+200C
        "د هندوکش غرونه او شنه دره ۲۰۲۶",  # Pashto passphrase
        "Café 東京 Brücke 👩‍🔬 Horizon 2026",  # Accents + CJK + ZWJ emoji sequence
        "  Intentional Outer Spaces Kept  ",  # Outer spaces permitted & never trimmed
    ):
        validate_password_policy(valid_pw, account_context=ctx)

    # Unsafe control characters, bidi spoofing overrides, lone surrogates, blank whitespace, non-str
    for bad_input, expected_rule in (
        (1234567890123456, "malformed_input"),
        (None, "malformed_input"),
        ("               ", "blank_or_whitespace"),
        ("ValidPrefix\x00 NullByteSuffix", "unsafe_control_character"),
        ("ValidPrefix\nNewlineSuffix!", "unsafe_control_character"),
        ("ValidPrefix\rCarriageReturn", "unsafe_control_character"),
        ("ValidPrefix\tTabCharacter!!", "unsafe_control_character"),
        ("ValidPrefix\x7fDeleteControl!", "unsafe_control_character"),
        ("ValidPrefix\u202eSpoofedBidi!", "unsafe_control_character"),
        ("ValidPrefix\ud800LoneSurrogate", "malformed_unicode"),
    ):
        with pytest.raises(PasswordPolicyViolationError) as exc_info:
            validate_password_policy(bad_input, account_context=ctx)
        assert exc_info.value.rule == expected_rule

    # Common/breached blocklist, weak leet roots, repetitive & sequential/keyboard patterns
    for weak_pw in (
        "password1234567",
        "Password123456789!",
        "P@ssw0rd2026!2026!",
        "correcthorsebatterystaple",
        "correct horse battery staple",
        "Welcome2026#2026#",
        "qwertyuiopasdfg",
        "123456789012345",
        "abcdefghijklmno",
        "aaaaaaaaaaaaaaa",
        "abababababababa",
        "abcabcabcabcabc",
        LEGACY_DEV_DEMO_PASSWORD + "2026",
        DEFAULT_DEV_DEMO_PASSWORD,
    ):
        with pytest.raises(PasswordPolicyViolationError) as weak_exc:
            validate_password_policy(weak_pw, account_context=ctx)
        assert weak_exc.value.rule in {
            "common_password",
            "repetitive_pattern",
            "sequential_or_keyboard_pattern",
        }, f"Expected rejection for {weak_pw!r}"
        assert weak_pw not in str(weak_exc.value)
        assert weak_pw not in str(weak_exc.value.to_domain_error().to_payload())

    # Account identifier matches & trivial identifier derivations
    for id_pw in (
        "mariam.karimi@tmu.local",
        "MyLogin:mariam.karimi@tmu.local!",
        "mariam.karimi2026!!!",
        "MariamKarimi#2026!",
        "tmu-standalone-2026!",
        "TranslationManagementUnit!2026",
    ):
        with pytest.raises(PasswordPolicyViolationError) as id_exc:
            validate_password_policy(id_pw, account_context=ctx)
        assert id_exc.value.rule in {"contains_account_identifier", "common_password"}


def test_wp3_no_silent_trim_or_unicode_normalization_and_256_char_login_compatibility(
    tmp_path: Path,
) -> None:
    """Verify passwords are NEVER trimmed, lowercased, or NFC-normalized, and 256-char passwords log in."""
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")

        # 1. Leading & trailing spaces + mixed case + NFD combining accent (`e\u0301`)
        nfd_spaced_pw = "  Cafe\u0301 Silver Lantern 2026  "
        nfc_variant = "  Caf\u00e9 Silver Lantern 2026  "
        trimmed_variant = nfd_spaced_pw.strip()
        lowered_variant = nfd_spaced_pw.lower()
        assert nfd_spaced_pw != nfc_variant

        create_res = client.post(
            "/api/v1/admin/users",
            headers=ad_hdr,
            json={
                "email": "unicode.exact@tmu.local",
                "display_name": "Exact Unicode Tester",
                "role": "translator",
                "password": nfd_spaced_pw,
            },
        )
        assert create_res.status_code == 201

        # Trimmed, lowercased, and NFC-normalized variants MUST all fail login (401)!
        for wrong_variant in (trimmed_variant, lowered_variant, nfc_variant):
            r_bad = client.post(
                "/api/v1/auth/login",
                json={"email": "unicode.exact@tmu.local", "password": wrong_variant},
            )
            assert r_bad.status_code == 401

        # Exact untrimmed NFD sequence logs in cleanly!
        _, u_hdr, _ = _login(client, "unicode.exact@tmu.local", nfd_spaced_pw)

        # 2. Maximum 256-character password accepted on change AND logs in cleanly!
        pw_256 = ("MountainBreeze9#" * 16)[:256]
        assert len(pw_256) == 256
        chg = client.post(
            "/api/v1/auth/password/change",
            headers=u_hdr,
            json={"current_password": nfd_spaced_pw, "new_password": pw_256},
        )
        assert chg.status_code == 200
        assert chg.json()["reauthentication_required"] is True

        _, u_hdr_256, _ = _login(client, "unicode.exact@tmu.local", pw_256)
        assert client.get("/api/v1/auth/me", headers=u_hdr_256).status_code == 200


def test_wp3_all_password_writing_paths_enforced_and_pre_wp3_hashes_remain_usable(
    tmp_path: Path,
) -> None:
    """Verify every password-writing path enforces WP-3 policy while pre-existing shorter hashes still log in."""
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        _, tr_hdr, _ = _login(client, "translator@tmu.local")

        weak_candidates = [
            "",  # empty string
            "TooShort!14Ch",  # 13 chars
            "password1234567",  # common blocklist
            "translator@tmu.local!2026",  # identifier match
        ]

        # Path 1: POST /api/v1/auth/password/change
        for bad_pw in weak_candidates:
            r = client.post(
                "/api/v1/auth/password/change",
                headers=tr_hdr,
                json={"current_password": TEST_BOOTSTRAP_PW, "new_password": bad_pw},
            )
            assert r.status_code == 422
            assert r.json()["error_code"] == "PASSWORD_POLICY_VIOLATION"
            if bad_pw:
                assert bad_pw not in r.text

        # Path 2: PATCH /api/v1/auth/profile (`new_password`)
        for bad_pw in weak_candidates:
            r = client.patch(
                "/api/v1/auth/profile",
                headers=tr_hdr,
                json={"current_password": TEST_BOOTSTRAP_PW, "new_password": bad_pw},
            )
            assert r.status_code == 422
            assert r.json()["error_code"] == "PASSWORD_POLICY_VIOLATION"
            if bad_pw:
                assert bad_pw not in r.text

        # Path 3: POST /api/v1/admin/users (`password`)
        for bad_pw in ("", "ShortAdminPw1!", "password1234567", "newhire@tmu.local2026"):
            r = client.post(
                "/api/v1/admin/users",
                headers=ad_hdr,
                json={
                    "email": "newhire@tmu.local",
                    "display_name": "New Hire",
                    "role": "translator",
                    "password": bad_pw,
                },
            )
            assert r.status_code == 422
            assert r.json()["error_code"] == "PASSWORD_POLICY_VIOLATION"
            if bad_pw:
                assert bad_pw not in r.text

        # Path 4: PATCH /api/v1/admin/users/{id} (`reset_password`)
        for bad_pw in weak_candidates:
            r = client.patch(
                f"/api/v1/admin/users/{settings.default_translator_id}",
                headers=ad_hdr,
                json={"reset_password": bad_pw},
            )
            assert r.status_code == 422
            assert r.json()["error_code"] == "PASSWORD_POLICY_VIOLATION"
            if bad_pw:
                assert bad_pw not in r.text

        # Oversized 5000-char payload rejected at 422 AND raw password is REDACTED in Pydantic response!
        huge_secret_marker = "UltraSecretMarker_" + ("Z" * 5000)
        r_huge = client.post(
            "/api/v1/auth/password/change",
            headers=tr_hdr,
            json={"current_password": TEST_BOOTSTRAP_PW, "new_password": huge_secret_marker},
        )
        assert r_huge.status_code == 422
        assert "UltraSecretMarker_" not in r_huge.text
        assert "[REDACTED]" in r_huge.text

        # Compatibility: pre-existing user with a valid 10-character pre-WP-3 scrypt hash
        # is NOT locked out on login and is NOT forced into bulk reset, and can upgrade cleanly!
        legacy_short_pw = "Legacy!99A"  # 10 chars (< 15)
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                legacy_user = User(
                    organisation_id=settings.default_org_id,
                    email="legacy.account@tmu.local",
                    display_name="Legacy Pre-WP3 User",
                    role="reviewer",
                    password_hash=hash_password(legacy_short_pw),
                    is_active=True,
                )
                db.add(legacy_user)
                db.commit()
        finally:
            engine.dispose()

        _, leg_hdr, _ = _login(client, "legacy.account@tmu.local", legacy_short_pw)
        assert client.get("/api/v1/auth/me", headers=leg_hdr).status_code == 200

        # When the legacy user changes their password, the new 15-char policy IS enforced
        upgraded_pw = "UpgradedHorizonPassphrase#2026"
        up_res = client.post(
            "/api/v1/auth/password/change",
            headers=leg_hdr,
            json={"current_password": legacy_short_pw, "new_password": upgraded_pw},
        )
        assert up_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=leg_hdr).status_code == 401
        _, leg_new_hdr, _ = _login(client, "legacy.account@tmu.local", upgraded_pw)
        assert client.get("/api/v1/auth/me", headers=leg_new_hdr).status_code == 200


def test_wp3_bootstrap_and_hardened_startup_configuration_validation(tmp_path: Path) -> None:
    """Verify dev bootstrap stays compatible while hardened environments reject weak/dev credentials & unsafe reset configs."""
    # Standalone dev defaults validate cleanly with 23-char `DEFAULT_DEV_DEMO_PASSWORD`
    assert len(DEFAULT_DEV_DEMO_PASSWORD) >= PASSWORD_MIN_LENGTH
    dev_settings = Settings(
        environment="standalone",
        database_url=f"sqlite:///{(tmp_path / 'dev_ok.db').as_posix()}",
    )
    dev_settings.validate_deployment_security()
    assert dev_settings.effective_password_reset_delivery_backend() == "dev_safe_log"

    # Custom weak dev bootstrap password (<15 chars) is rejected
    with pytest.raises(ValueError, match="TMU_CAT_DEFAULT_DEMO_PASSWORD"):
        Settings(
            environment="standalone",
            database_url=f"sqlite:///{(tmp_path / 'dev_bad.db').as_posix()}",
            default_demo_password="Short12Chars",
        ).validate_deployment_security()

    # Hardened staging rejects DEFAULT_DEV_DEMO_PASSWORD, LEGACY_DEV_DEMO_PASSWORD, 14-char, and blocklisted passwords
    for bad_stg_pw in (
        DEFAULT_DEV_DEMO_PASSWORD,
        LEGACY_DEV_DEMO_PASSWORD,
        "Only14Chars!99",
        "password123456789",
    ):
        with pytest.raises(ValueError, match="TMU_CAT_DEFAULT_DEMO_PASSWORD"):
            _make_settings(tmp_path, default_demo_password=bad_stg_pw).validate_deployment_security()

    # Hardened staging defaults `auto` delivery backend to `disabled` (fail-closed)
    stg_default = _make_settings(tmp_path)
    stg_default.validate_deployment_security()
    assert stg_default.effective_password_reset_delivery_backend() == "disabled"

    # Hardened staging rejects `dev_safe_log`, `memory_test`, unencrypted SMTP, and HTTP reset URL templates
    for bad_overrides, match_pat in (
        ({"password_reset_delivery_backend": "dev_safe_log"}, "dev_safe_log"),
        ({"password_reset_delivery_backend": "memory_test"}, "memory_test"),
        (
            {
                "password_reset_delivery_backend": "smtp",
                "password_reset_smtp_host": "smtp.example.org",
                "password_reset_smtp_from_address": "noreply@example.org",
                "password_reset_smtp_use_tls": False,
                "password_reset_smtp_use_starttls": False,
            },
            "unencrypted SMTP",
        ),
        (
            {
                "password_reset_delivery_backend": "smtp",
                "password_reset_smtp_host": "smtp.example.org",
                "password_reset_smtp_from_address": "noreply@example.org",
                "password_reset_smtp_use_starttls": True,
                "password_reset_url_template": "http://insecure.example.org/reset-password?token={token}",
            },
            "TMU_CAT_PASSWORD_RESET_URL_TEMPLATE",
        ),
        ({"password_reset_hmac_secret": "too-short"}, "TMU_CAT_PASSWORD_RESET_HMAC_SECRET"),
    ):
        with pytest.raises(ValueError, match=match_pat):
            _make_settings(tmp_path, **bad_overrides).validate_deployment_security()


# ── 2. Authenticated Password Change (`POST /api/v1/auth/password/change`) ────


def test_wp3_authenticated_password_change_full_session_invalidation_and_guards(
    tmp_path: Path,
) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, session_idle_timeout_seconds=120)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        # Unauthenticated request rejected (401)
        assert (
            client.post(
                "/api/v1/auth/password/change",
                json={"current_password": TEST_BOOTSTRAP_PW, "new_password": "ValidNewPassphrase#2026"},
            ).status_code
            == 401
        )

        # Login 2 sessions for translator + 1 session for PM (other user must stay untouched!)
        _, tr_hdr_1, tr_login_1 = _login(client, "translator@tmu.local")
        _, tr_hdr_2, tr_login_2 = _login(client, "translator@tmu.local")
        _, pm_hdr, _ = _login(client, "pm@tmu.local")
        _, ad_hdr, _ = _login(client, "admin@tmu.local")

        # Issue a pending password reset token for translator to prove password change revokes it
        req_reset = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "translator@tmu.local"},
        )
        assert req_reset.status_code == 200
        _drain_outbox(app)
        assert len(adapter.outbox) == 1
        pending_reset_token = adapter.outbox[0].raw_token

        # Wrong current_password fails (400) WITHOUT revoking sessions or changing hash
        wrong_cur = client.post(
            "/api/v1/auth/password/change",
            headers=tr_hdr_1,
            json={"current_password": "WrongCurrentPassword#999", "new_password": "ValidNewPassphrase#2026"},
        )
        assert wrong_cur.status_code == 400
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_hdr_2).status_code == 200

        # Reusing current password fails (422, password_reuse) WITHOUT revoking sessions
        reuse_res = client.post(
            "/api/v1/auth/password/change",
            headers=tr_hdr_1,
            json={"current_password": TEST_BOOTSTRAP_PW, "new_password": TEST_BOOTSTRAP_PW},
        )
        assert reuse_res.status_code == 422
        assert reuse_res.json()["diagnostics"]["policy_rule"] == "password_reuse"
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 200

        # Valid password change revokes BOTH `tr_hdr_1` (performing session) AND `tr_hdr_2` (sibling session)
        new_tr_pw = "Kabul Cedar Falcon Passphrase 2026!"
        ok_res = client.post(
            "/api/v1/auth/password/change",
            headers=tr_hdr_1,
            json={"current_password": TEST_BOOTSTRAP_PW, "new_password": new_tr_pw},
        )
        assert ok_res.status_code == 200
        body = ok_res.json()
        assert body["status"] == "password_changed"
        assert body["reauthentication_required"] is True
        assert body["session_revoked"] is True
        assert body["revoked_sessions_count"] == 2

        # Performing session AND sibling session are immediately 401!
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_hdr_2).status_code == 401
        # Revoked session cannot call /password/change again
        assert (
            client.post(
                "/api/v1/auth/password/change",
                headers=tr_hdr_1,
                json={"current_password": new_tr_pw, "new_password": "AnotherDistinctPassphrase#2026"},
            ).status_code
            == 401
        )
        # Other user's session (`pm@tmu.local`) is completely unaffected!
        assert client.get("/api/v1/auth/me", headers=pm_hdr).status_code == 200

        # Old password no longer works; pending reset token was revoked; new password works!
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": TEST_BOOTSTRAP_PW},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": pending_reset_token, "new_password": "YetAnotherPassphrase#2026"},
            ).status_code
            == 400
        )
        _, tr_fresh_hdr, _ = _login(client, "translator@tmu.local", new_tr_pw)
        assert client.get("/api/v1/auth/me", headers=tr_fresh_hdr).status_code == 200

        # Idle-expired session rejected on /password/change
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                active_sess = db.scalars(
                    select(UserSession).where(
                        UserSession.user_id == settings.default_translator_id,
                        UserSession.revoked_at.is_(None),
                    )
                ).one()
                active_sess.last_active_at = utcnow() - timedelta(seconds=600)
                db.commit()
        finally:
            engine.dispose()

        assert (
            client.post(
                "/api/v1/auth/password/change",
                headers=tr_fresh_hdr,
                json={"current_password": new_tr_pw, "new_password": "PostIdleAttemptPassphrase#2026"},
            ).status_code
            == 401
        )

        # Verify security audit events recorded with zero secret leakage
        sec_audit = client.get("/api/v1/admin/security-audit", headers=ad_hdr).json()["items"]
        ev_types = [e["event_type"] for e in sec_audit]
        assert "auth.password.changed" in ev_types
        assert "auth.password.change_failed" in ev_types
        serialized_audit = str(sec_audit)
        assert new_tr_pw not in serialized_audit
        assert TEST_BOOTSTRAP_PW not in serialized_audit
        assert pending_reset_token not in serialized_audit


def test_wp3_dev_actor_header_cannot_bypass_session_requirement_for_password_change(
    tmp_path: Path,
) -> None:
    """Even in standalone dev mode (`allow_dev_actor_header=True`), `/auth/password/change` requires a real Bearer session."""
    dev_settings = Settings(
        environment="standalone",
        database_url=f"sqlite:///{(tmp_path / 'dev_hdr.db').as_posix()}",
        storage_root=tmp_path / "dev_store",
        require_authenticated_session=False,
        allow_dev_actor_header=True,
    )
    with TestClient(create_app(dev_settings)) as client:
        res = client.post(
            "/api/v1/auth/password/change",
            headers={"X-TMU-Actor-Id": dev_settings.default_translator_id},
            json={
                "current_password": DEFAULT_DEV_DEMO_PASSWORD,
                "new_password": "DevHeaderMustNotChangePw#2026",
            },
        )
        assert res.status_code == 401


# ── 3. Password Reset Request, Rate Limiting & Delivery Adapters ──────────────


def test_wp3_password_reset_request_enumeration_safety_superseding_and_inactive_guard(
    tmp_path: Path,
) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        password_reset_max_active_tokens_per_user=1,
        password_reset_max_requests_per_email=4,
        password_reset_max_requests_per_email_ip=4,
        password_reset_max_requests_per_ip=20,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        # Deactivate reviewer@tmu.local to test inactive-account behavior
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_reviewer_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 200
        )

        # Request reset for: (A) active user, (B) unknown email, (C) deactivated user
        r_active = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "  Translator@TMU.local  "},
        )
        r_unknown = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "nonexistent.person@example.org"},
        )
        r_inactive = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "reviewer@tmu.local"},
        )

        assert r_active.status_code == 200
        assert r_unknown.status_code == 200
        assert r_inactive.status_code == 200
        assert r_active.json() == r_unknown.json() == r_inactive.json()
        assert set(r_active.json().keys()) == {"status", "message"}

        # ONLY the active eligible user triggered outbound delivery!
        _drain_outbox(app)
        assert len(adapter.outbox) == 1
        msg_1 = adapter.outbox[0]
        assert msg_1.recipient_email == "translator@tmu.local"
        assert msg_1.raw_token.startswith("tmucat_pwr_")
        assert msg_1.raw_token not in r_active.text

        # Second reset request for translator supersedes msg_1's token!
        r_active_2 = client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "translator@tmu.local"},
        )
        assert r_active_2.status_code == 200
        _drain_outbox(app)
        assert len(adapter.outbox) == 2
        msg_2 = adapter.outbox[1]
        assert msg_2.raw_token != msg_1.raw_token

        # Verify DB stores ONLY 64-hex HMAC digests (never raw tokens) and first token is revoked="superseded"
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                tok_rows = db.scalars(
                    select(PasswordResetToken).order_by(PasswordResetToken.created_at.asc())
                ).all()
                assert len(tok_rows) == 2
                assert tok_rows[0].token_hmac == compute_reset_token_hmac(msg_1.raw_token, settings)
                assert tok_rows[0].revoked_at is not None
                assert tok_rows[0].revoked_reason == "superseded"
                assert tok_rows[1].token_hmac == compute_reset_token_hmac(msg_2.raw_token, settings)
                assert tok_rows[1].revoked_at is None
                assert tok_rows[1].consumed_at is None
                for tr in tok_rows:
                    assert msg_1.raw_token not in tr.token_hmac
                    assert msg_2.raw_token not in tr.token_hmac
        finally:
            engine.dispose()

        # Superseded token #1 fails confirmation; latest token #2 succeeds!
        bad_old = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": msg_1.raw_token, "new_password": "SupersededTokenMustFail#2026"},
        )
        assert bad_old.status_code == 400
        assert bad_old.json()["error_code"] == "PASSWORD_RESET_INVALID"

        ok_new = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": msg_2.raw_token, "new_password": "LatestTokenSucceedsCleanly#2026"},
        )
        assert ok_new.status_code == 200


def test_wp3_password_reset_db_rate_limiting_and_anti_token_supersede_dos(
    tmp_path: Path,
) -> None:
    """Verify DB-backed per-(email,IP), per-IP, and cross-IP per-email rate limits without touching WP-2 login buckets."""
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        trust_proxy_headers=True,
        trusted_proxy_cidrs="127.0.0.0/8",
        password_reset_max_requests_per_email=2,
        password_reset_max_requests_per_email_ip=2,
        password_reset_max_requests_per_ip=5,
        password_reset_cooldown_seconds=600,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        # 1. Unknown email from IP A: 2 allowed (200), 3rd blocked with 429 + Retry-After!
        for _ in range(2):
            res = client.post(
                "/api/v1/auth/password-reset/request",
                headers={"X-Forwarded-For": "198.51.100.10"},
                json={"email": "unknown.probe@example.org"},
            )
            assert res.status_code == 200
        res_429_unknown = client.post(
            "/api/v1/auth/password-reset/request",
            headers={"X-Forwarded-For": "198.51.100.10"},
            json={"email": "unknown.probe@example.org"},
        )
        assert res_429_unknown.status_code == 429
        assert res_429_unknown.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
        assert int(res_429_unknown.headers["Retry-After"]) > 0

        # 2. Existing email from IP B: exact same 2 allowed (200), 3rd blocked with identical 429!
        for _ in range(2):
            res = client.post(
                "/api/v1/auth/password-reset/request",
                headers={"X-Forwarded-For": "198.51.100.20"},
                json={"email": "pm@tmu.local"},
            )
            assert res.status_code == 200
            _drain_outbox(app)
        res_429_existing = client.post(
            "/api/v1/auth/password-reset/request",
            headers={"X-Forwarded-For": "198.51.100.20"},
            json={"email": "pm@tmu.local"},
        )
        assert res_429_existing.status_code == 429
        assert res_429_existing.json()["error_code"] == res_429_unknown.json()["error_code"]
        assert res_429_existing.json()["message"] == res_429_unknown.json()["message"]

        assert len(adapter.outbox) == 2
        legitimate_pm_token = adapter.outbox[-1].raw_token

        # 3. Attacker on distinct IP C tries to flood `pm@tmu.local` once global per-email limit (2) is reached:
        #    Returns uniform 200 (zero cross-IP enumeration!) while SUPPRESSING email & preserving PM's valid token!
        res_cross_ip = client.post(
            "/api/v1/auth/password-reset/request",
            headers={"X-Forwarded-For": "203.0.113.77"},
            json={"email": "pm@tmu.local"},
        )
        assert res_cross_ip.status_code == 200
        _drain_outbox(app)
        assert len(adapter.outbox) == 2  # No 3rd email sent and PM's token NOT superseded!

        # PM's legitimate token #2 STILL works!
        confirm_pm = client.post(
            "/api/v1/auth/password-reset/confirm",
            headers={"X-Forwarded-For": "198.51.100.20"},
            json={"token": legitimate_pm_token, "new_password": "PmRecoveredCleanlyAfterFlood#2026"},
        )
        assert confirm_pm.status_code == 200

        # Verify WP-2 `login_rate_limit_buckets` was NOT polluted by reset rate-limit traffic,
        # and `password_reset_rate_limit_buckets` contains ONLY 64-hex HMAC keys (never raw email/IP).
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                login_bkt_count = int(db.scalar(select(func.count(LoginRateLimitBucket.id))) or 0)
                assert login_bkt_count == 0
                reset_bkts = db.scalars(select(PasswordResetRateLimitBucket)).all()
                assert len(reset_bkts) >= 4
                for b in reset_bkts:
                    assert len(b.bucket_key) == 64
                    assert "pm@tmu.local" not in b.bucket_key
                    assert "198.51.100" not in b.bucket_key
        finally:
            engine.dispose()


def test_wp3_delivery_adapters_fail_closed_runtime_failure_dev_log_and_smtp_tls(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 1. Hardened disabled adapter fails closed (503) identically for existing and unknown emails
    disabled_settings = _make_settings(tmp_path, password_reset_delivery_backend="disabled")
    with TestClient(
        create_app(
            disabled_settings,
            password_reset_delivery_adapter=DisabledPasswordResetDeliveryAdapter(),
        )
    ) as c_dis:
        r1 = c_dis.post("/api/v1/auth/password-reset/request", json={"email": "admin@tmu.local"})
        r2 = c_dis.post("/api/v1/auth/password-reset/request", json={"email": "nobody@example.org"})
        assert r1.status_code == 503
        assert r2.status_code == 503
        assert r1.json() == r2.json()
        assert r1.json()["error_code"] == "PASSWORD_RESET_DELIVERY_UNAVAILABLE"

    # 2. Runtime delivery failure revokes the undelivered token and hides failure from unauthenticated caller
    failing_adapter = InMemoryTestPasswordResetDeliveryAdapter(available=True, simulate_failure=True)
    fail_settings = _make_settings(tmp_path, password_reset_outbox_max_attempts=1)
    fail_app = create_app(fail_settings, password_reset_delivery_adapter=failing_adapter)
    with TestClient(fail_app) as c_fail:
        r_ex = c_fail.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        r_un = c_fail.post("/api/v1/auth/password-reset/request", json={"email": "unknown@example.org"})
        assert r_ex.status_code == 200
        assert r_un.status_code == 200
        assert r_ex.json() == r_un.json()
        _drain_outbox(fail_app)

        engine = create_db_engine(fail_settings.database_url)
        try:
            with Session(engine) as db:
                tok = db.scalars(select(PasswordResetToken)).one()
                assert tok.revoked_at is not None
                assert tok.revoked_reason == "delivery_failed"
                fail_ev = db.scalars(
                    select(AuthSecurityEvent).where(
                        AuthSecurityEvent.event_type == "auth.password_reset.delivery_failed"
                    )
                ).one()
                assert fail_ev.outcome == "failure"
        finally:
            engine.dispose()

    # 3. SafeLocalDevPasswordResetDeliveryAdapter NEVER logs raw token, URL, or recipient local-part
    dev_adapter = SafeLocalDevPasswordResetDeliveryAdapter()
    sample_tok = "tmucat_pwr_SecretRawTokenNeverLogMe1234567890"
    sample_url = f"http://localhost:5173/reset-password?token={sample_tok}"
    with caplog.at_level(logging.INFO):
        receipt = dev_adapter.deliver_reset_instructions(
            PasswordResetDeliveryRequest(
                organisation_id="org-1",
                user_id="usr-1",
                recipient_email="confidential.person@agency.example",
                recipient_display_name="Confidential Person",
                raw_token=sample_tok,
                reset_url=sample_url,
                expires_at=utcnow() + timedelta(minutes=30),
                expires_in_minutes=30,
                app_name="TMU CAT Platform",
            )
        )
    assert receipt.delivered is True
    logged_text = caplog.text
    assert sample_tok not in logged_text
    assert sample_url not in logged_text
    assert "confidential.person" not in logged_text

    # 4. SmtpPasswordResetDeliveryAdapter enforces STARTTLS, strips header CRLF, and hides SMTP errors
    smtp_calls: list[Any] = []

    class _FakeSmtpClient:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            smtp_calls.append(("connect", host, port, timeout))

        def __enter__(self) -> _FakeSmtpClient:
            return self

        def __exit__(self, *args: Any) -> None:
            smtp_calls.append(("quit",))

        def ehlo(self) -> None:
            smtp_calls.append(("ehlo",))

        def starttls(self, *, context: Any) -> None:
            assert context is not None
            smtp_calls.append(("starttls",))

        def login(self, username: str, password: str) -> None:
            smtp_calls.append(("login", username, bool(password)))

        def send_message(self, msg: Any) -> None:
            smtp_calls.append(("send_message", msg["To"], msg["Subject"]))

    smtp_settings = _make_settings(
        tmp_path,
        password_reset_delivery_backend="smtp",
        password_reset_smtp_host="smtp.internal.example",
        password_reset_smtp_port=587,
        password_reset_smtp_username="mailer-user",
        password_reset_smtp_password="smtp-secret-value",
        password_reset_smtp_from_address="noreply@internal.example",
        password_reset_smtp_use_starttls=True,
        password_reset_smtp_use_tls=False,
    )
    smtp_adapter = SmtpPasswordResetDeliveryAdapter(smtp_settings, smtp_factory=_FakeSmtpClient)  # type: ignore[arg-type]
    assert smtp_adapter.is_available() is True
    smtp_receipt = smtp_adapter.deliver_reset_instructions(
        PasswordResetDeliveryRequest(
            organisation_id="org-1",
            user_id="usr-1",
            recipient_email="translator@tmu.local\r\nBcc:evil@attacker.example",
            recipient_display_name="Mariam\r\nInjected",
            raw_token=sample_tok,
            reset_url=f"https://tmu-cat-staging-frontend.pages.dev/reset-password?token={sample_tok}",
            expires_at=utcnow() + timedelta(minutes=30),
            expires_in_minutes=30,
            app_name="TMU CAT Platform",
        )
    )
    assert smtp_receipt.delivered is True
    ops = [c[0] for c in smtp_calls]
    assert ops == ["connect", "ehlo", "starttls", "ehlo", "login", "send_message", "quit"]
    sent_to = [c[1] for c in smtp_calls if c[0] == "send_message"][0]
    assert "\r" not in sent_to and "\n" not in sent_to

    # Verify SMTP exception never leaks raw token or credentials
    class _BrokenSmtpClient(_FakeSmtpClient):
        def send_message(self, msg: Any) -> None:
            raise RuntimeError(f"550 rejected {msg.get_content()} smtp-secret-value")

    broken_smtp = SmtpPasswordResetDeliveryAdapter(smtp_settings, smtp_factory=_BrokenSmtpClient)  # type: ignore[arg-type]
    with pytest.raises(PasswordResetDeliveryError) as smtp_err:
        broken_smtp.deliver_reset_instructions(
            PasswordResetDeliveryRequest(
                organisation_id="org-1",
                user_id="usr-1",
                recipient_email="translator@tmu.local",
                recipient_display_name="Mariam",
                raw_token=sample_tok,
                reset_url=f"https://tmu-cat-staging-frontend.pages.dev/reset-password?token={sample_tok}",
                expires_at=utcnow() + timedelta(minutes=30),
                expires_in_minutes=30,
                app_name="TMU CAT Platform",
            )
        )
    assert sample_tok not in str(smtp_err.value)
    assert "smtp-secret-value" not in str(smtp_err.value)


# ── 4. Password Reset Confirmation, Non-Consumption on Policy Error & Audit ───


def test_wp3_password_reset_confirm_policy_non_consumption_uniform_errors_and_isolation(
    tmp_path: Path,
) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        password_reset_max_active_tokens_per_user=2,
        password_reset_max_requests_per_email=5,
        password_reset_max_requests_per_email_ip=5,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, tr_s1, _ = _login(client, "translator@tmu.local")
        _, tr_s2, _ = _login(client, "translator@tmu.local")
        _, ad_hdr, _ = _login(client, "admin@tmu.local")

        # Issue 2 active tokens for translator (since max_active_tokens_per_user=2)
        client.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        client.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        _drain_outbox(app)
        assert len(adapter.outbox) == 2
        tok_1 = adapter.outbox[0].raw_token
        tok_2 = adapter.outbox[1].raw_token

        # 1. Reset token MUST NEVER authenticate regular API endpoints (`401`)!
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {tok_1}"},
            ).status_code
            == 401
        )

        # 2. Policy failure (global rule: too short / common) MUST NOT consume `tok_1`!
        pol_fail_1 = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": tok_1, "new_password": "TooShort!12"},
        )
        assert pol_fail_1.status_code == 422
        assert pol_fail_1.json()["error_code"] == "PASSWORD_POLICY_VIOLATION"

        # 3. Policy failure (account-contextual rule: contains `translator@tmu.local`) MUST ALSO NOT consume `tok_1`!
        pol_fail_2 = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": tok_1, "new_password": "MyEmail:translator@tmu.local!2026"},
        )
        assert pol_fail_2.status_code == 422
        assert pol_fail_2.json()["diagnostics"]["policy_rule"] == "contains_account_identifier"

        # 4. Now retry `tok_1` with a compliant password -> SUCCEEDS, consumes `tok_1`,
        #    revokes `tr_s1` & `tr_s2`, AND revokes sibling `tok_2`!
        reset_pw = "Pamir Glacier Morning Star 2026!"
        ok_confirm = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": tok_1, "new_password": reset_pw},
        )
        assert ok_confirm.status_code == 200
        assert ok_confirm.json()["status"] == "password_reset_completed"
        assert ok_confirm.json()["reauthentication_required"] is True
        assert ok_confirm.json()["revoked_sessions_count"] == 2
        assert "access_token" not in ok_confirm.json()

        # Both pre-reset sessions are immediately revoked (401)!
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_s2).status_code == 401

        # Old password fails; new password logs in!
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": TEST_BOOTSTRAP_PW},
            ).status_code
            == 401
        )
        _, tr_post_hdr, _ = _login(client, "translator@tmu.local", reset_pw)
        assert client.get("/api/v1/auth/me", headers=tr_post_hdr).status_code == 200

        # 5. Replay (`tok_1`), sibling-revoked (`tok_2`), tampered, unknown, malformed, and expired tokens
        #    ALL return the EXACT SAME uniform 400 PASSWORD_RESET_INVALID response!
        client.post("/api/v1/auth/password-reset/request", json={"email": "pm@tmu.local"})
        _drain_outbox(app)
        pm_tok = adapter.outbox[-1].raw_token
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                pm_tok_row = db.scalar(
                    select(PasswordResetToken).where(
                        PasswordResetToken.token_hmac == compute_reset_token_hmac(pm_tok, settings)
                    )
                )
                assert pm_tok_row is not None
                pm_tok_row.created_at = utcnow() - timedelta(minutes=35)
                pm_tok_row.expires_at = utcnow() - timedelta(minutes=5)
                db.commit()
        finally:
            engine.dispose()

        tampered_tok = tok_1[:-4] + ("AAAA" if not tok_1.endswith("AAAA") else "BBBB")
        unknown_tok = "tmucat_pwr_" + ("A" * 43)
        malformed_tok = "not-a-valid-reset-token!!"

        uniform_payloads = []
        for bad_tok in (tok_1, tok_2, pm_tok, tampered_tok, unknown_tok, malformed_tok):
            res = client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": bad_tok, "new_password": "UniformErrorCheckPassphrase#2026"},
            )
            assert res.status_code == 400
            uniform_payloads.append(res.json())

        first_payload = uniform_payloads[0]
        assert first_payload["error_code"] == "PASSWORD_RESET_INVALID"
        for p in uniform_payloads[1:]:
            assert p == first_payload

        # 6. Verify `/api/v1/activity` NEVER exposes `auth.password_reset.*` events, and
        #    `/api/v1/admin/security-audit` scrubs reset URLs/tokens while hiding NULL-org unknown-email events
        client.post(
            "/api/v1/auth/password-reset/request",
            headers={
                "User-Agent": f"BrowserLeak/1.0 https://tmu.example/reset-password?token={tok_1}"
            },
            json={"email": "translator@tmu.local"},
        )
        client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "unknown.outside.tenant@example.org"},
        )

        op_activity = client.get("/api/v1/activity", headers=tr_post_hdr).json()["items"]
        assert all(not a["action"].startswith("auth.") for a in op_activity)

        sec_items = client.get("/api/v1/admin/security-audit?limit=100", headers=ad_hdr).json()["items"]
        assert any(i["event_type"] == "auth.password_reset.completed" for i in sec_items)
        assert all(i["organisation_id"] == settings.default_org_id for i in sec_items)
        sec_dump = str(sec_items)
        assert tok_1 not in sec_dump
        assert tok_2 not in sec_dump
        assert reset_pw not in sec_dump


# ── 5. Concurrency Races & Atomic Transaction Rollback (`SQLite` + `PG 16.2`) ─


def _run_concurrent_double_redemption_and_password_change_suite(
    db_url: str,
    tmp_path: Path,
) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_confirm_max_attempts_per_ip=50,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as main_client:
        _, tr_s1, _ = _login(main_client, "translator@tmu.local")
        _, tr_s2, _ = _login(main_client, "translator@tmu.local")

        # Part A: 8 concurrent threads race to redeem the EXACT SAME single-use reset token
        req = main_client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": "translator@tmu.local"},
        )
        assert req.status_code == 200
        _drain_outbox(app)
        shared_token = adapter.outbox[-1].raw_token
        barrier_reset = threading.Barrier(8)

        def _race_confirm(idx: int) -> tuple[int, str]:
            candidate_pw = f"ConcurrentResetWinner#{idx:02d}_SolarFalcon!"
            thread_client = TestClient(app, raise_server_exceptions=False)
            barrier_reset.wait(timeout=10)
            resp = thread_client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": shared_token, "new_password": candidate_pw},
            )
            return resp.status_code, candidate_pw

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_race_confirm, range(8)))

        winners = [pw for code, pw in results if code == 200]
        losers = [code for code, _ in results if code != 200]
        assert len(winners) == 1, f"Expected exactly 1 winning redemption, got {results}"
        assert all(code == 400 for code in losers)

        winning_reset_pw = winners[0]
        losing_pws = [pw for code, pw in results if code != 200]
        # Both pre-existing translator sessions were revoked
        assert main_client.get("/api/v1/auth/me", headers=tr_s1).status_code == 401
        assert main_client.get("/api/v1/auth/me", headers=tr_s2).status_code == 401

        # Verify winning password authenticates via HTTP login AND none of the 7 losing passwords match DB hash
        assert (
            main_client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": losing_pws[0]},
            ).status_code
            == 401
        )
        assert (
            main_client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": winning_reset_pw},
            ).status_code
            == 200
        )
        eng_chk = create_db_engine(settings.database_url)
        try:
            with Session(eng_chk) as db_chk:
                u_chk = db_chk.get(User, settings.default_translator_id)
                assert u_chk is not None
                assert verify_password(winning_reset_pw, u_chk.password_hash) is True
                for lpw in losing_pws:
                    assert verify_password(lpw, u_chk.password_hash) is False
        finally:
            eng_chk.dispose()

        # Part B: 6 concurrent threads race to call `POST /api/v1/auth/password/change`
        #         using sibling active sessions and the same `current_password`
        change_headers = [_login(main_client, "translator@tmu.local", winning_reset_pw)[1] for _ in range(6)]
        barrier_chg = threading.Barrier(6)

        def _race_change(idx: int) -> tuple[int, str]:
            cand_pw = f"ConcurrentChangeWinner#{idx:02d}_LunarRiver!"
            thread_client = TestClient(app, raise_server_exceptions=False)
            barrier_chg.wait(timeout=10)
            resp = thread_client.post(
                "/api/v1/auth/password/change",
                headers=change_headers[idx],
                json={"current_password": winning_reset_pw, "new_password": cand_pw},
            )
            return resp.status_code, cand_pw

        with ThreadPoolExecutor(max_workers=6) as pool:
            chg_results = list(pool.map(_race_change, range(6)))

        chg_winners = [pw for code, pw in chg_results if code == 200]
        chg_losers = [code for code, _ in chg_results if code != 200]
        assert len(chg_winners) == 1, f"Expected 1 winning password change, got {chg_results}"
        assert all(code in {400, 401} for code in chg_losers)

        final_pw = chg_winners[0]
        for hdr in change_headers:
            assert main_client.get("/api/v1/auth/me", headers=hdr).status_code == 401
        assert (
            main_client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": final_pw},
            ).status_code
            == 200
        )


def test_wp3_sqlite_concurrent_double_redemption_and_password_change_races(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'wp3_race_sqlite.db').as_posix()}"
    _run_concurrent_double_redemption_and_password_change_suite(db_url, tmp_path)


def test_wp3_postgres16_concurrent_double_redemption_and_password_change_races(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_race_pg16")
    _run_concurrent_double_redemption_and_password_change_suite(pg_url, tmp_path)


def test_wp3_atomic_rollback_on_mid_operation_db_or_audit_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify DB / audit failure mid-confirm or mid-change fails closed (503) and leaves ZERO partial mutations."""
    import app.services.password_reset_service as reset_svc

    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, tr_hdr, _ = _login(client, "translator@tmu.local")
        client.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        _drain_outbox(app)
        valid_tok = adapter.outbox[0].raw_token

        # Inject a SQLAlchemy OperationalError right inside `record_auth_security_event` AFTER
        # token consumption, password hash update, and session revocation have executed in-tx!
        real_record = reset_svc.record_auth_security_event

        def _boom_on_terminal_event(session: Session, s: Settings, **kwargs: Any) -> Any:
            if kwargs.get("event_type") in {
                "auth.password_reset.completed",
                "auth.password.changed",
            }:
                raise OperationalError("INSERT INTO auth_security_events", {}, Exception("simulated DB outage"))
            return real_record(session, s, **kwargs)

        monkeypatch.setattr(reset_svc, "record_auth_security_event", _boom_on_terminal_event)

        # 1. Mid-confirm outage -> 503 AND token is NOT consumed, password hash is NOT changed, session is STILL active!
        r_confirm_503 = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": valid_tok, "new_password": "ShouldRollbackCompletely#2026"},
        )
        assert r_confirm_503.status_code == 503
        assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 200

        # 2. Mid-password-change outage -> 503 AND password hash is NOT changed, session is STILL active!
        r_change_503 = client.post(
            "/api/v1/auth/password/change",
            headers=tr_hdr,
            json={"current_password": TEST_BOOTSTRAP_PW, "new_password": "ShouldAlsoRollbackCleanly#2026"},
        )
        assert r_change_503.status_code == 503
        assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 200

        # Restore audit recording and prove the untouched reset token STILL redeems cleanly!
        monkeypatch.setattr(reset_svc, "record_auth_security_event", real_record)
        r_ok = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": valid_tok, "new_password": "CommittedCleanlyAfterRecovery#2026"},
        )
        assert r_ok.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 401


# ── 6. Migration `0011_p0b_wp3_password_reset` & Retention (`SQLite` + `PG16`) ─


def _run_migration_0011_constraints_and_retention_suite(
    db_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))

    # Upgrade to 0010, seed pre-existing user & session, then upgrade 0010 -> 0011
    command.upgrade(cfg, "0010_p0b_wp2_login_abuse_protection")
    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_cleanup_batch_size=2,
        password_reset_retention_seconds=3600,
    )
    eng_0010 = create_db_engine(db_url)
    try:
        with Session(eng_0010) as db:
            org = Organisation(name="Mig0011 Org", slug="mig0011-org")
            db.add(org)
            db.flush()
            pre_pw = "ShortPre0011!"  # 13-char pre-WP-3 password preserved untouched!
            pre_hash = hash_password(pre_pw)
            u = User(
                organisation_id=org.id,
                email="pre0011@tmu.local",
                display_name="Pre-0011 User",
                role="translator",
                password_hash=pre_hash,
                is_active=True,
            )
            db.add(u)
            db.flush()
            raw_sess_tok, sess_row = create_user_session(db, u, settings)
            db.commit()
            org_id, user_id, sess_id = org.id, u.id, sess_row.id
    finally:
        eng_0010.dispose()

    # Forward upgrade 0010 -> 0011
    command.upgrade(cfg, "0011_p0b_wp3_password_reset")
    eng_0011 = create_db_engine(db_url)
    try:
        with eng_0011.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == "0011_p0b_wp3_password_reset"
            tables = set(inspect(conn).get_table_names())
            assert "password_reset_tokens" in tables
            assert "password_reset_rate_limit_buckets" in tables
            assert "password_reset_delivery_outbox" in tables

        with Session(eng_0011) as db:
            # Pre-existing hash & session were NOT rewritten or invalidated by migration!
            u_after = db.get(User, user_id)
            s_after = db.get(UserSession, sess_id)
            assert u_after is not None and u_after.password_hash == pre_hash
            assert s_after is not None and s_after.revoked_at is None

            now = utcnow()
            # SQL CHECK constraint: `length(token_hmac) = 64` rejects raw/short digests
            db.add(
                PasswordResetToken(
                    organisation_id=org_id,
                    user_id=user_id,
                    token_hmac="raw_short_not_64",
                    created_at=now,
                    expires_at=now + timedelta(minutes=30),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # SQL CHECK constraint: `expires_at > created_at` rejects inverted timestamps
            db.add(
                PasswordResetToken(
                    organisation_id=org_id,
                    user_id=user_id,
                    token_hmac="a" * 64,
                    created_at=now,
                    expires_at=now - timedelta(seconds=1),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # SQL CHECK constraint on `password_reset_rate_limit_buckets.scope` & `length(bucket_key)=64`
            db.add(
                PasswordResetRateLimitBucket(
                    scope="bad_scope",
                    bucket_key="b" * 64,
                    window_started_at=now,
                    expires_at=now + timedelta(hours=1),
                )
            )
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # Seed 3 stale expired tokens + 1 active token and 3 expired buckets + 1 active bucket
            for i in range(3):
                db.add(
                    PasswordResetToken(
                        organisation_id=org_id,
                        user_id=user_id,
                        token_hmac=f"{i + 1:064x}",
                        created_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                    )
                )
            db.add(
                PasswordResetToken(
                    organisation_id=org_id,
                    user_id=user_id,
                    token_hmac=f"{999:064x}",
                    created_at=now,
                    expires_at=now + timedelta(minutes=30),
                )
            )
            for i in range(3):
                db.add(
                    PasswordResetRateLimitBucket(
                        scope="ip",
                        bucket_key=f"{i + 50:064x}",
                        attempt_count=1,
                        window_started_at=now - timedelta(hours=3),
                        expires_at=now - timedelta(minutes=5),
                    )
                )
            db.add(
                PasswordResetRateLimitBucket(
                    scope="email",
                    bucket_key=f"{888:064x}",
                    attempt_count=1,
                    window_started_at=now,
                    expires_at=now + timedelta(hours=2),
                )
            )
            db.commit()

            # Bounded batch retention cleanup (`batch_size=2`)
            c1 = purge_expired_password_reset_records(db, settings, now=now, force=True)
            db.commit()
            assert c1 == {"purged_tokens": 2, "purged_buckets": 2, "purged_outbox": 0}
            c2 = purge_expired_password_reset_records(db, settings, now=now, force=True)
            db.commit()
            assert c2 == {"purged_tokens": 1, "purged_buckets": 1, "purged_outbox": 0}
            assert int(db.scalar(select(func.count(PasswordResetToken.id))) or 0) == 1
            assert int(db.scalar(select(func.count(PasswordResetRateLimitBucket.id))) or 0) == 1
    finally:
        eng_0011.dispose()

    # Downgrade 0011 -> 0010 and verify pre-existing user & session remain intact!
    command.downgrade(cfg, "0010_p0b_wp2_login_abuse_protection")
    eng_down = create_db_engine(db_url)
    try:
        with Session(eng_down) as db_d:
            tables_d = set(inspect(eng_down).get_table_names())
            assert "password_reset_tokens" not in tables_d
            assert "password_reset_rate_limit_buckets" not in tables_d
            assert "password_reset_delivery_outbox" not in tables_d
            assert db_d.get(User, user_id) is not None
            assert db_d.get(UserSession, sess_id) is not None
    finally:
        eng_down.dispose()

    # Re-upgrade 0010 -> 0011 (`head`) and verify pre-0011 session + login still work!
    command.upgrade(cfg, "head")
    with TestClient(create_app(settings)) as client:
        assert (
            client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {raw_sess_tok}"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "pre0011@tmu.local", "password": "ShortPre0011!"},
            ).status_code
            == 200
        )


def test_wp3_sqlite_migration_0011_constraints_and_retention(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'wp3_mig_sqlite.db').as_posix()}"
    _run_migration_0011_constraints_and_retention_suite(db_url, tmp_path, monkeypatch)


def test_wp3_postgres16_migration_0011_constraints_and_retention(
    pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_mig_pg16")
    _run_migration_0011_constraints_and_retention_suite(pg_url, tmp_path, monkeypatch)


def test_wp3_postgres16_concurrent_reset_confirm_vs_active_session_requests(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify concurrent password reset confirmation and active session requests on live PostgreSQL 16."""
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_sess_race_pg16")
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(tmp_path, db_url=pg_url)
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as main_client:
        _, tr_hdr, _ = _login(main_client, "translator@tmu.local")
        assert (
            main_client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "translator@tmu.local"},
            ).status_code
            == 200
        )
        _drain_outbox(app)
        tok = adapter.outbox[-1].raw_token
        barrier = threading.Barrier(5)

        def _active_reader() -> list[int]:
            tc = TestClient(app, raise_server_exceptions=False)
            barrier.wait(timeout=10)
            codes: list[int] = []
            for _ in range(6):
                r = tc.get("/api/v1/auth/me", headers=tr_hdr)
                codes.append(r.status_code)
            return codes

        def _resetter() -> int:
            tc = TestClient(app, raise_server_exceptions=False)
            barrier.wait(timeout=10)
            return tc.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok, "new_password": "Pg16LiveSessionRaceResetPw#2026!"},
            ).status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            reader_futs = [pool.submit(_active_reader) for _ in range(4)]
            reset_fut = pool.submit(_resetter)
            reset_status = reset_fut.result()
            reader_codes = [c for fut in reader_futs for c in fut.result()]

        assert reset_status == 200
        # During the overlap every request returned either 200 (pre-commit) or 401 (post-commit) — zero 500/503s!
        assert set(reader_codes).issubset({200, 401})
        # Post-reset, 100% of subsequent requests on that Bearer session are strictly 401!
        assert main_client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 401
        assert main_client.get("/api/v1/projects", headers=tr_hdr).status_code == 401


def test_wp3_client_portal_password_change_and_admin_actions_revoke_pending_reset_tokens(
    tmp_path: Path,
) -> None:
    """Verify `client` role can change own password and admin deactivation/reset revokes pending reset tokens."""
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        password_reset_max_requests_per_email=6,
        password_reset_max_requests_per_email_ip=6,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, cl_hdr, _ = _login(client, "client@tmu.local")
        _, ad_hdr, _ = _login(client, "admin@tmu.local")

        # Client portal user can change own password via POST /api/v1/auth/password/change
        cl_new_pw = "ClientPortalOwnPassphrase#2026!"
        cl_chg = client.post(
            "/api/v1/auth/password/change",
            headers=cl_hdr,
            json={"current_password": TEST_BOOTSTRAP_PW, "new_password": cl_new_pw},
        )
        assert cl_chg.status_code == 200
        assert client.get("/api/v1/auth/me", headers=cl_hdr).status_code == 401
        _, cl_hdr_2, _ = _login(client, "client@tmu.local", cl_new_pw)
        assert client.get("/api/v1/auth/me", headers=cl_hdr_2).status_code == 200

        # Pending reset token is revoked immediately if admin resets user's password
        client.post("/api/v1/auth/password-reset/request", json={"email": "reviewer@tmu.local"})
        _drain_outbox(app)
        tok_before_admin_pw = adapter.outbox[-1].raw_token
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_reviewer_id}",
                headers=ad_hdr,
                json={"reset_password": "AdminRotatedReviewerPassphrase#2026"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok_before_admin_pw, "new_password": "ShouldBeRejectedAfterAdminReset#2026"},
            ).status_code
            == 400
        )

        # Pending reset token is also revoked immediately if admin deactivates the user
        client.post("/api/v1/auth/password-reset/request", json={"email": "reviewer@tmu.local"})
        _drain_outbox(app)
        tok_before_deact = adapter.outbox[-1].raw_token
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_reviewer_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": tok_before_deact, "new_password": "ShouldBeRejectedAfterDeact#2026"},
            ).status_code
            == 400
        )


# ── 7. Independent Security Review Remediations (`WP3-F01`, `WP3-F02`, `WP3-F03`) ─


def test_wp3_f01_durable_async_outbox_no_sync_smtp_restart_recovery_and_envelope_security(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify WP3-F01: zero sync SMTP during HTTP request, durable restart survival, AES-256-GCM envelope protection & scrubbing."""
    import re

    db_url = f"sqlite:///{(tmp_path / 'wp3_f01_restart.db').as_posix()}"
    sent_bodies: list[tuple[str, str]] = []
    smtp_connect_count = 0
    smtp_lock = threading.Lock()
    delivered_event = threading.Event()

    class _SpySmtpClient:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            nonlocal smtp_connect_count
            with smtp_lock:
                smtp_connect_count += 1

        def __enter__(self) -> _SpySmtpClient:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def ehlo(self) -> None:
            pass

        def starttls(self, *, context: Any) -> None:
            assert context is not None

        def login(self, username: str, password: str) -> None:
            pass

        def send_message(self, msg: Any) -> None:
            with smtp_lock:
                sent_bodies.append((str(msg["To"]), str(msg.get_content())))
                delivered_event.set()

    smtp_kwargs = {
        "password_reset_delivery_backend": "smtp",
        "password_reset_smtp_host": "smtp.internal.example",
        "password_reset_smtp_port": 587,
        "password_reset_smtp_username": "mailer",
        "password_reset_smtp_password": "smtp-test-secret",
        "password_reset_smtp_from_address": "noreply@internal.example",
        "password_reset_smtp_use_starttls": True,
        "password_reset_smtp_use_tls": False,
    }

    # Boot Application Instance #1 with worker disabled to prove HTTP request NEVER invokes SMTP
    settings_1 = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_outbox_worker_enabled=False,
        **smtp_kwargs,
    )
    smtp_adapter_1 = SmtpPasswordResetDeliveryAdapter(settings_1, smtp_factory=_SpySmtpClient)  # type: ignore[arg-type]
    app_1 = create_app(settings_1, password_reset_delivery_adapter=smtp_adapter_1)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app_1) as client_1:
            _, ad_hdr, _ = _login(client_1, "admin@tmu.local")
            assert (
                client_1.patch(
                    f"/api/v1/admin/users/{settings_1.default_reviewer_id}",
                    headers=ad_hdr,
                    json={"is_active": False},
                ).status_code
                == 200
            )
            r_act = client_1.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "translator@tmu.local"},
            )
            r_inact = client_1.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "reviewer@tmu.local"},
            )
            r_unk = client_1.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "ghost.user@example.org"},
            )
            assert r_act.status_code == r_inact.status_code == r_unk.status_code == 200
            assert r_act.json() == r_inact.json() == r_unk.json()

            # Zero synchronous SMTP calls occurred during the HTTP requests!
            assert smtp_connect_count == 0
            assert len(sent_bodies) == 0

    # `app_1` has now shut down completely! Inspect on-disk SQLite state before `app_2` starts:
    eng_inspect = create_db_engine(db_url)
    try:
        with Session(eng_inspect) as db:
            # General-purpose `processing_jobs` table was NEVER used
            assert int(db.scalar(select(func.count(ProcessingJob.id))) or 0) == 0
            # Exactly 1 outbox row exists (ONLY for the active eligible account!)
            ob_rows = db.scalars(
                select(PasswordResetDeliveryOutbox).options(
                    undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                    undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                )
            ).all()
            assert len(ob_rows) == 1
            ob = ob_rows[0]
            assert ob.status == "pending"
            assert ob.envelope_nonce is not None and len(ob.envelope_nonce) == 12
            assert ob.envelope_ciphertext is not None and len(ob.envelope_ciphertext) > 32
            # Ciphertext does NOT contain plaintext token prefix or recipient email
            assert b"tmucat_pwr_" not in bytes(ob.envelope_ciphertext)
            assert b"translator@tmu.local" not in bytes(ob.envelope_ciphertext)
            # SQL CHECK constraint prevents marking row 'sent' without scrubbing envelope to NULL
            with pytest.raises(IntegrityError):
                db.execute(
                    text("UPDATE password_reset_delivery_outbox SET status = 'sent' WHERE id = :id"),
                    {"id": ob.id},
                )
                db.commit()
            db.rollback()
    finally:
        eng_inspect.dispose()

    # Boot Application Instance #2 (`worker_enabled=True`) on the SAME database -> survives restart!
    settings_2 = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_outbox_worker_enabled=True,
        password_reset_outbox_poll_interval_seconds=0.05,
        **smtp_kwargs,
    )
    smtp_adapter_2 = SmtpPasswordResetDeliveryAdapter(settings_2, smtp_factory=_SpySmtpClient)  # type: ignore[arg-type]
    app_2 = create_app(settings_2, password_reset_delivery_adapter=smtp_adapter_2)

    with caplog.at_level(logging.DEBUG):
        with TestClient(app_2) as client_2:
            assert delivered_event.wait(timeout=5.0) is True
            # Ensure finalize tx committed
            app_2.state.password_reset_outbox_worker.drain_now()
            assert len(sent_bodies) == 1
            to_addr, email_body = sent_bodies[0]
            assert to_addr == "translator@tmu.local"
            m = re.search(r"token=(tmucat_pwr_[A-Za-z0-9_\-]+)", email_body)
            assert m is not None
            extracted_tok = m.group(1)

            # Verify no raw token appeared in application logs, HTTP responses, or audit events
            assert extracted_tok not in caplog.text
            assert extracted_tok not in r_act.text

            # Verify outbox row is now 'sent' AND `envelope_nonce`/`envelope_ciphertext` are NULL!
            with Session(app_2.state.db_manager.engine) as db:
                ob_after = db.scalars(
                    select(PasswordResetDeliveryOutbox).options(
                        undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                        undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                    )
                ).one()
                assert ob_after.status == "sent"
                assert ob_after.envelope_nonce is None
                assert ob_after.envelope_ciphertext is None
                audit_dump = str(
                    [
                        (e.event_type, e.metadata_json)
                        for e in db.scalars(select(AuthSecurityEvent)).all()
                    ]
                )
                assert extracted_tok not in audit_dump

            # Delivered token redeems cleanly
            conf = client_2.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": extracted_tok, "new_password": "SurvivedRestartPassphrase#2026!"},
            )
            assert conf.status_code == 200

    # Verify AES-256-GCM AAD tamper detection: corrupting ciphertext fails closed & revokes token
    settings_tamper = _make_settings(tmp_path, password_reset_outbox_worker_enabled=False)
    mem_adapter = InMemoryTestPasswordResetDeliveryAdapter()
    app_tamper = create_app(settings_tamper, password_reset_delivery_adapter=mem_adapter)
    with TestClient(app_tamper) as c_tamp:
        assert (
            c_tamp.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "pm@tmu.local"},
            ).status_code
            == 200
        )
        with Session(app_tamper.state.db_manager.engine) as db:
            ob_t = db.scalars(
                select(PasswordResetDeliveryOutbox).options(
                    undefer(PasswordResetDeliveryOutbox.envelope_ciphertext)
                )
            ).one()
            raw_ct = bytearray(ob_t.envelope_ciphertext or b"")
            raw_ct[0] ^= 0xFF
            ob_t.envelope_ciphertext = bytes(raw_ct)
            db.commit()
            tampered_tok_id = ob_t.token_id

        summary = _drain_outbox(app_tamper)
        assert summary.failed == 1
        assert len(mem_adapter.outbox) == 0
        with Session(app_tamper.state.db_manager.engine) as db:
            tok_after = db.get(PasswordResetToken, tampered_tok_id)
            ob_after = db.scalars(
                select(PasswordResetDeliveryOutbox).options(
                    undefer(PasswordResetDeliveryOutbox.envelope_ciphertext)
                )
            ).one()
            assert tok_after is not None and tok_after.revoked_reason == "delivery_failed"
            assert ob_after.status == "failed"
            assert ob_after.last_error_code == "envelope_integrity_error"
            assert ob_after.envelope_ciphertext is None


def test_wp3_f01_postgres16_outbox_retries_terminal_revocation_lifecycle_and_duplicate_workers(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify WP3-F01 retries, terminal token revocation, expired/superseded/inactive guards, and multi-worker idempotency on PostgreSQL 16."""
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_f01_outbox_pg16")
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        db_url=pg_url,
        password_reset_outbox_worker_enabled=False,
        password_reset_outbox_max_attempts=2,
        password_reset_outbox_retry_base_seconds=10,
        password_reset_max_requests_per_email=20,
        password_reset_max_requests_per_email_ip=20,
        password_reset_max_requests_per_ip=50,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        base_now = utcnow()

        # 1. Transient failure -> schedules retry -> succeeds on attempt #2
        adapter.simulate_failure = True
        assert (
            client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "translator@tmu.local"},
            ).status_code
            == 200
        )
        t1_now = utcnow()
        s_try1 = process_password_reset_outbox_batch(
            app.state.db_manager.session_factory,
            settings,
            adapter,
            now_fn=lambda: t1_now,
        )
        assert s_try1.retried == 1
        assert len(adapter.outbox) == 0

        adapter.simulate_failure = False
        s_try2 = process_password_reset_outbox_batch(
            app.state.db_manager.session_factory,
            settings,
            adapter,
            now_fn=lambda: t1_now + timedelta(seconds=15),
        )
        assert s_try2.sent == 1
        assert len(adapter.outbox) == 1
        retried_tok = adapter.outbox[-1].raw_token
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": retried_tok, "new_password": "RetriedOutboxDeliveredCleanly#2026!"},
            ).status_code
            == 200
        )

        # 2. Terminal failure (`max_attempts=2` exhausted) revokes token so it can NEVER be used
        adapter.simulate_failure = True
        assert (
            client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": "pm@tmu.local"},
            ).status_code
            == 200
        )
        t2_now = utcnow()
        process_password_reset_outbox_batch(
            app.state.db_manager.session_factory,
            settings,
            adapter,
            now_fn=lambda: t2_now,
        )
        s_term = process_password_reset_outbox_batch(
            app.state.db_manager.session_factory,
            settings,
            adapter,
            now_fn=lambda: t2_now + timedelta(seconds=15),
        )
        assert s_term.failed == 1
        with Session(app.state.db_manager.engine) as db:
            pm_tok = db.scalars(
                select(PasswordResetToken).where(PasswordResetToken.user_id == settings.default_pm_id)
            ).one()
            assert pm_tok.revoked_at is not None
            assert pm_tok.revoked_reason == "delivery_failed"
        adapter.simulate_failure = False

        # 3. Superseded, expired, and post-enqueue deactivated accounts are NEVER delivered
        # 3a. Superseded before worker runs: request #1 cancelled immediately when request #2 arrives!
        adapter.clear()
        client.post("/api/v1/auth/password-reset/request", json={"email": "client@tmu.local"})
        client.post("/api/v1/auth/password-reset/request", json={"email": "client@tmu.local"})
        s_sup = _drain_outbox(app)
        assert s_sup.sent == 1
        assert len(adapter.outbox) == 1

        # 3b. Expired before worker runs -> marked 'expired', never sent!
        adapter.clear()
        client.post("/api/v1/auth/password-reset/request", json={"email": "client@tmu.local"})
        s_exp = process_password_reset_outbox_batch(
            app.state.db_manager.session_factory,
            settings,
            adapter,
            now_fn=lambda: utcnow() + timedelta(hours=2),
        )
        assert s_exp.expired == 1
        assert len(adapter.outbox) == 0

        # 3c. Active user deactivated AFTER enqueueing and BEFORE worker runs -> cancelled, never sent!
        client.post("/api/v1/auth/password-reset/request", json={"email": "reviewer@tmu.local"})
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_reviewer_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 200
        )
        s_deact = _drain_outbox(app)
        assert s_deact.sent == 0
        assert len(adapter.outbox) == 0

        # 4. Duplicate / 6-worker concurrent processing on live PostgreSQL 16 -> delivered EXACTLY ONCE!
        adapter.clear()
        client.post("/api/v1/auth/password-reset/request", json={"email": "admin@tmu.local"})
        barrier = threading.Barrier(6)

        def _worker_run(idx: int) -> int:
            barrier.wait(timeout=10)
            res = process_password_reset_outbox_batch(
                app.state.db_manager.session_factory,
                settings,
                adapter,
                worker_id=f"dup-worker-{idx}",
            )
            return res.sent

        with ThreadPoolExecutor(max_workers=6) as pool:
            sent_counts = list(pool.map(_worker_run, range(6)))

        assert sum(sent_counts) == 1
        assert len(adapter.outbox) == 1
        # Re-running drain again is a pure no-op
        assert _drain_outbox(app).sent == 0
        assert len(adapter.outbox) == 1


def _measure_wp3_f01_reset_request_timing(
    tmp_path: Path,
    *,
    db_url: str | None = None,
    label_prefix: str = "sqlite",
) -> dict[str, dict[str, float]]:
    smtp_invocations = 0

    class _SlowNetworkSmtpClient:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            nonlocal smtp_invocations
            smtp_invocations += 1
            time.sleep(0.075)  # 75 ms simulated network RTT if ever called synchronously!

        def __enter__(self) -> _SlowNetworkSmtpClient:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def ehlo(self) -> None:
            pass

        def starttls(self, *, context: Any) -> None:
            pass

        def login(self, username: str, password: str) -> None:
            pass

        def send_message(self, msg: Any) -> None:
            time.sleep(0.025)

    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_outbox_worker_enabled=False,
        password_reset_delivery_backend="smtp",
        password_reset_smtp_host="smtp.slow.example",
        password_reset_smtp_port=587,
        password_reset_smtp_from_address="noreply@slow.example",
        password_reset_smtp_use_starttls=True,
        password_reset_max_requests_per_email=500,
        password_reset_max_requests_per_email_ip=500,
        password_reset_max_requests_per_ip=1000,
    )
    slow_smtp = SmtpPasswordResetDeliveryAdapter(settings, smtp_factory=_SlowNetworkSmtpClient)  # type: ignore[arg-type]
    app = create_app(settings, password_reset_delivery_adapter=slow_smtp)

    samples_ms: dict[str, list[float]] = {"active": [], "inactive": [], "unknown": []}
    sample_count_per_class = 40

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_reviewer_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 200
        )

        # Warm up connection pool & DB page cache across all 3 classes
        for warm_email in ("translator@tmu.local", "reviewer@tmu.local", "warmup@example.org"):
            assert (
                client.post(
                    "/api/v1/auth/password-reset/request",
                    json={"email": warm_email},
                ).status_code
                == 200
            )

        schedule = (
            [("active", "translator@tmu.local")] * sample_count_per_class
            + [("inactive", "reviewer@tmu.local")] * sample_count_per_class
            + [
                ("unknown", f"missing.{i:03d}@example.org")
                for i in range(sample_count_per_class)
            ]
        )
        rng = random.Random(20261108)
        rng.shuffle(schedule)

        for label, email_addr in schedule:
            t0 = time.perf_counter_ns()
            resp = client.post(
                "/api/v1/auth/password-reset/request",
                json={"email": email_addr},
            )
            elapsed_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
            assert resp.status_code == 200
            samples_ms[label].append(elapsed_ms)

    # Zero SMTP connections occurred during any of the 123 HTTP requests!
    assert smtp_invocations == 0

    stats_summary: dict[str, dict[str, float]] = {}
    for cls_name, vals in samples_ms.items():
        assert len(vals) == sample_count_per_class
        ordered = sorted(vals)
        q25 = ordered[len(ordered) // 4]
        q75 = ordered[(len(ordered) * 3) // 4]
        p95 = ordered[int(len(ordered) * 0.95)]
        med = statistics.median(ordered)
        stats_summary[cls_name] = {
            "n": float(len(ordered)),
            "median_ms": round(med, 3),
            "iqr_ms": round(q75 - q25, 3),
            "p95_ms": round(p95, 3),
            "min_ms": round(ordered[0], 3),
            "max_ms": round(ordered[-1], 3),
        }
        assert med < 40.0, f"Unexpectedly slow {cls_name} median: {stats_summary}"
    print(f"\nWP3_F01_TIMING_STATS[{label_prefix}]={stats_summary}")
    return stats_summary


def test_wp3_f01_reset_request_timing_comparison_active_inactive_unknown(
    tmp_path: Path,
) -> None:
    """Measure SQLite HTTP response-time distributions across active, inactive, and unknown accounts (`WP3-F01`)."""
    _measure_wp3_f01_reset_request_timing(tmp_path, label_prefix="sqlite")


def test_wp3_f01_postgres16_reset_request_timing_comparison_active_inactive_unknown(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Measure PostgreSQL 16.2 HTTP response-time distributions across active, inactive, and unknown accounts (`WP3-F01`)."""
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_f01_timing_pg16")
    _measure_wp3_f01_reset_request_timing(tmp_path, db_url=pg_url, label_prefix="postgresql16")


def _run_wp3_f02_profile_password_change_suite(db_url: str, tmp_path: Path) -> None:
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        db_url=db_url,
        password_reset_max_requests_per_email=10,
        password_reset_max_requests_per_email_ip=10,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        _, tr_s1, _ = _login(client, "translator@tmu.local")
        _, tr_s2, _ = _login(client, "translator@tmu.local")

        # 1. Profile update WITHOUT `new_password` preserves the current session (`tr_s1`) & sibling (`tr_s2`)
        benign_prof = client.patch(
            "/api/v1/auth/profile",
            headers=tr_s1,
            json={
                "display_name": "Mariam Ahmadi",
                "job_title": "Principal Legal Translator",
            },
        )
        assert benign_prof.status_code == 200
        assert benign_prof.json()["user"]["job_title"] == "Principal Legal Translator"
        assert benign_prof.json()["reauthentication_required"] is False
        assert benign_prof.json()["session_revoked"] is False
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s2).status_code == 200

        # 2. Failed profile password changes do NOT revoke sessions or partially update profile metadata!
        for bad_payload, expected_status in (
            (
                {
                    "display_name": "Should Not Save WrongPw",
                    "current_password": "WrongCurrentPassword#999",
                    "new_password": "ValidReplacementPassphrase#2026!",
                },
                400,
            ),
            (
                {
                    "display_name": "Should Not Save PolicyFail",
                    "current_password": TEST_BOOTSTRAP_PW,
                    "new_password": "short",
                },
                422,
            ),
            (
                {
                    "display_name": "Should Not Save Reuse",
                    "current_password": TEST_BOOTSTRAP_PW,
                    "new_password": TEST_BOOTSTRAP_PW,
                },
                422,
            ),
        ):
            r_fail = client.patch("/api/v1/auth/profile", headers=tr_s1, json=bad_payload)
            assert r_fail.status_code == expected_status
            me_chk = client.get("/api/v1/auth/me", headers=tr_s1)
            assert me_chk.status_code == 200
            assert me_chk.json()["user"]["display_name"] == "Mariam Ahmadi"

        # 3. Issue a pending reset token, then change password via `PATCH /api/v1/auth/profile`:
        #    MUST revoke `tr_s1` (current session!), `tr_s2` (sibling session!), AND pending reset token!
        client.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        _drain_outbox(app)
        pending_tok = adapter.outbox[-1].raw_token

        prof_new_pw = "HinduKush River Cedar Passphrase 2026!"
        prof_pw_res = client.patch(
            "/api/v1/auth/profile",
            headers=tr_s1,
            json={
                "display_name": "Mariam Ahmadi-Wardak",
                "current_password": TEST_BOOTSTRAP_PW,
                "new_password": prof_new_pw,
            },
        )
        assert prof_pw_res.status_code == 200
        prof_body = prof_pw_res.json()
        assert prof_body["user"]["display_name"] == "Mariam Ahmadi-Wardak"
        assert prof_body["reauthentication_required"] is True
        assert prof_body["session_revoked"] is True
        assert prof_body["revoked_sessions_count"] == 2

        # Current session (`tr_s1`) AND sibling session (`tr_s2`) are BOTH immediately 401!
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_s2).status_code == 401
        # Pending reset token is revoked (400)!
        assert (
            client.post(
                "/api/v1/auth/password-reset/confirm",
                json={"token": pending_tok, "new_password": "CannotRedeemAfterProfilePw#2026"},
            ).status_code
            == 400
        )
        # Old password fails (401); reauthentication with new password succeeds (200)!
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": TEST_BOOTSTRAP_PW},
            ).status_code
            == 401
        )
        _, tr_reauth_a, _ = _login(client, "translator@tmu.local", prof_new_pw)
        _, tr_reauth_b, _ = _login(client, "translator@tmu.local", prof_new_pw)

        # 4. Concurrent race: `PATCH /api/v1/auth/profile` vs `POST /api/v1/auth/password/change`
        barrier = threading.Barrier(2)
        pw_from_profile = "ConcurrentProfilePathPassphrase#2026!"
        pw_from_dedicated = "ConcurrentDedicatedPathPassphrase#2026!"

        def _run_prof_race() -> int:
            tc = TestClient(app, raise_server_exceptions=False)
            barrier.wait(timeout=10)
            return tc.patch(
                "/api/v1/auth/profile",
                headers=tr_reauth_a,
                json={"current_password": prof_new_pw, "new_password": pw_from_profile},
            ).status_code

        def _run_ded_race() -> int:
            tc = TestClient(app, raise_server_exceptions=False)
            barrier.wait(timeout=10)
            return tc.post(
                "/api/v1/auth/password/change",
                headers=tr_reauth_b,
                json={"current_password": prof_new_pw, "new_password": pw_from_dedicated},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_run_prof_race)
            f2 = pool.submit(_run_ded_race)
            c_prof, c_ded = f1.result(), f2.result()

        assert (c_prof == 200) ^ (c_ded == 200), (c_prof, c_ded)
        loser_code = c_ded if c_prof == 200 else c_prof
        assert loser_code in {400, 401}
        winner_pw = pw_from_profile if c_prof == 200 else pw_from_dedicated
        loser_pw = pw_from_dedicated if c_prof == 200 else pw_from_profile
        assert client.get("/api/v1/auth/me", headers=tr_reauth_a).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_reauth_b).status_code == 401
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": loser_pw},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": winner_pw},
            ).status_code
            == 200
        )


def test_wp3_f02_sqlite_profile_password_change_revokes_all_sessions_and_races(
    tmp_path: Path,
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'wp3_f02_sqlite.db').as_posix()}"
    _run_wp3_f02_profile_password_change_suite(db_url, tmp_path)


def test_wp3_f02_postgres16_profile_password_change_revokes_all_sessions_and_races(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    pg_url = _create_pg16_db(pg16_admin_url, "wp3_f02_pg16")
    _run_wp3_f02_profile_password_change_suite(pg_url, tmp_path)


def test_wp3_f04_postgres16_cleanup_lifecycle_invariants_and_full_lock_hierarchy_audit(
    pg16_admin_url: str,
    tmp_path: Path,
) -> None:
    """Verify WP3-F04 on PostgreSQL 16.2: non-inline request path, multi-org & rollback cleanup guarantees, and strict 5-table lock order."""
    import re
    from app.services.password_reset_outbox import encrypt_outbox_envelope
    from app.services.password_reset_service import (
        generate_raw_reset_token,
        run_password_reset_maintenance_cleanup,
    )

    pg_url = _create_pg16_db(pg16_admin_url, "wp3_f04_sec_pg16")
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        db_url=pg_url,
        password_reset_outbox_worker_enabled=False,
        password_reset_cleanup_batch_size=2,
        password_reset_cleanup_interval_seconds=10,
        password_reset_retention_seconds=3600,
        password_reset_max_requests_per_email=20,
        password_reset_max_requests_per_email_ip=20,
        password_reset_max_requests_per_ip=50,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    table_levels = {
        "password_reset_rate_limit_buckets": 1,
        "users": 2,
        "user_sessions": 3,
        "password_reset_tokens": 4,
        "password_reset_delivery_outbox": 5,
    }
    lock_patterns = [
        (
            re.compile(
                rf"\bSELECT\b.+\bFROM\s+{tbl}\b.+\bFOR\s+UPDATE\b",
                re.IGNORECASE | re.DOTALL,
            ),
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

    audit_lock = threading.Lock()
    conn_held: dict[int, dict[str, int]] = {}
    conn_trace: dict[int, list[str]] = {}
    inversions: list[str] = []

    def _on_sql(conn, cursor, statement, parameters, context, executemany):
        cid = id(conn.connection.dbapi_connection)
        norm = " ".join(statement.strip().split())
        if "FOR SHARE" in norm.upper():
            return
        hit_tbl: str | None = None
        for pat, tbl in lock_patterns:
            if pat.search(norm):
                hit_tbl = tbl
                break
        if hit_tbl is None:
            return
        lvl = table_levels[hit_tbl]
        with audit_lock:
            held = conn_held.setdefault(cid, {})
            tr = conn_trace.setdefault(cid, [])
            tr.append(f"L{lvl}:{hit_tbl}")
            if hit_tbl not in held:
                if lvl < max(held.values(), default=0):
                    inversions.append(f"Inversion {tr} on {norm[:120]}")
                held[hit_tbl] = lvl

    def _on_tx_end(conn) -> None:
        raw = getattr(getattr(conn, "connection", None), "dbapi_connection", conn)
        with audit_lock:
            conn_held.pop(id(raw), None)
            conn_trace.pop(id(raw), None)

    with TestClient(app) as client:
        db_engine = app.state.db_manager.engine
        sess_factory = app.state.db_manager.session_factory
        base_now = utcnow()

        # Seed a second organisation + user to verify multi-organisation cleanup isolation
        org_b_id = str(uuid.uuid4())
        user_b_id = str(uuid.uuid4())
        stale_tok_a = str(uuid.uuid4())
        stale_ob_a = str(uuid.uuid4())
        overdue_tok_b = str(uuid.uuid4())
        overdue_ob_b = str(uuid.uuid4())
        active_tok_b = str(uuid.uuid4())
        active_ob_b = str(uuid.uuid4())

        with Session(db_engine) as seed_db:
            seed_db.add(Organisation(id=org_b_id, slug="org-b-wp3-f04", name="Org B WP3 F04"))
            seed_db.flush()
            seed_db.add(
                User(
                    id=user_b_id,
                    organisation_id=org_b_id,
                    email="userb@orgb.example",
                    display_name="User B OrgB",
                    role="translator",
                    is_active=True,
                    password_hash=hash_password(TEST_BOOTSTRAP_PW),
                )
            )
            seed_db.flush()

            # Org A retention-stale token + sent outbox
            seed_db.add(
                PasswordResetToken(
                    id=stale_tok_a,
                    organisation_id=settings.default_org_id,
                    user_id=settings.default_pm_id,
                    token_hmac="1" * 64,
                    created_at=base_now - timedelta(hours=5),
                    expires_at=base_now - timedelta(hours=4),
                )
            )
            seed_db.flush()
            seed_db.add(
                PasswordResetDeliveryOutbox(
                    id=stale_ob_a,
                    token_id=stale_tok_a,
                    organisation_id=settings.default_org_id,
                    user_id=settings.default_pm_id,
                    status="sent",
                    attempt_count=1,
                    max_attempts=3,
                    available_at=base_now - timedelta(hours=5),
                    expires_at=base_now - timedelta(hours=4),
                    sent_at=base_now - timedelta(hours=5),
                    created_at=base_now - timedelta(hours=5),
                    updated_at=base_now - timedelta(hours=4),
                )
            )

            # Org B overdue pending token + encrypted outbox (TTL elapsed, within retention)
            raw_ov_b = generate_raw_reset_token()
            seed_db.add(
                PasswordResetToken(
                    id=overdue_tok_b,
                    organisation_id=org_b_id,
                    user_id=user_b_id,
                    token_hmac=compute_reset_token_hmac(raw_ov_b, settings),
                    created_at=base_now - timedelta(minutes=40),
                    expires_at=base_now - timedelta(minutes=10),
                )
            )
            seed_db.flush()
            ov_nonce, ov_ct = encrypt_outbox_envelope(
                settings,
                outbox_id=overdue_ob_b,
                token_id=overdue_tok_b,
                organisation_id=org_b_id,
                user_id=user_b_id,
                raw_token=raw_ov_b,
                recipient_email="userb@orgb.example",
                recipient_display_name="User B OrgB",
            )
            seed_db.add(
                PasswordResetDeliveryOutbox(
                    id=overdue_ob_b,
                    token_id=overdue_tok_b,
                    organisation_id=org_b_id,
                    user_id=user_b_id,
                    status="pending",
                    envelope_nonce=ov_nonce,
                    envelope_ciphertext=ov_ct,
                    attempt_count=0,
                    max_attempts=3,
                    available_at=base_now - timedelta(minutes=40),
                    expires_at=base_now - timedelta(minutes=10),
                    created_at=base_now - timedelta(minutes=40),
                    updated_at=base_now - timedelta(minutes=40),
                )
            )

            # Org B active unexpired pending token + encrypted outbox (MUST NOT be touched!)
            raw_act_b = generate_raw_reset_token()
            seed_db.add(
                PasswordResetToken(
                    id=active_tok_b,
                    organisation_id=org_b_id,
                    user_id=user_b_id,
                    token_hmac=compute_reset_token_hmac(raw_act_b, settings),
                    created_at=base_now - timedelta(minutes=1),
                    expires_at=base_now + timedelta(minutes=29),
                )
            )
            seed_db.flush()
            act_nonce, act_ct = encrypt_outbox_envelope(
                settings,
                outbox_id=active_ob_b,
                token_id=active_tok_b,
                organisation_id=org_b_id,
                user_id=user_b_id,
                raw_token=raw_act_b,
                recipient_email="userb@orgb.example",
                recipient_display_name="User B OrgB",
            )
            seed_db.add(
                PasswordResetDeliveryOutbox(
                    id=active_ob_b,
                    token_id=active_tok_b,
                    organisation_id=org_b_id,
                    user_id=user_b_id,
                    status="pending",
                    envelope_nonce=act_nonce,
                    envelope_ciphertext=act_ct,
                    attempt_count=0,
                    max_attempts=3,
                    available_at=base_now - timedelta(minutes=1),
                    expires_at=base_now + timedelta(minutes=29),
                    created_at=base_now - timedelta(minutes=1),
                    updated_at=base_now - timedelta(minutes=1),
                )
            )
            seed_db.commit()

        event.listen(db_engine, "before_cursor_execute", _on_sql)
        event.listen(db_engine, "commit", _on_tx_end)
        event.listen(db_engine, "rollback", _on_tx_end)
        try:
            # 1. `POST /api/v1/auth/password-reset/request` does NOT run cross-account cleanup inline!
            assert (
                client.post(
                    "/api/v1/auth/password-reset/request",
                    json={"email": "translator@tmu.local"},
                ).status_code
                == 200
            )
            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, stale_tok_a) is not None
                assert chk_db.get(PasswordResetDeliveryOutbox, stale_ob_a) is not None

            # 2. Mid-cleanup failure rolls back atomically (leaves stale_tok_a & overdue_ob_b intact)
            def _fail_on_token_delete(conn, cursor, statement, parameters, context, executemany):
                if "DELETE FROM password_reset_tokens" in " ".join(statement.split()):
                    raise OperationalError(statement, {}, Exception("injected cleanup failure"))

            event.listen(db_engine, "before_cursor_execute", _fail_on_token_delete)
            try:
                with sess_factory() as rb_s:
                    with pytest.raises(OperationalError):
                        purge_expired_password_reset_records(rb_s, settings, force=True)
                    rb_s.rollback()
            finally:
                event.remove(db_engine, "before_cursor_execute", _fail_on_token_delete)

            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, stale_tok_a) is not None
                assert chk_db.get(PasswordResetDeliveryOutbox, stale_ob_a) is not None

            # 3. Execute isolated maintenance cleanup: expires & scrubs overdue_ob_b, deletes stale_tok_a/stale_ob_a,
            #    and leaves active_tok_b/active_ob_b + translator's pending reset completely untouched!
            maint_res = run_password_reset_maintenance_cleanup(
                sess_factory,
                settings,
                force=True,
                skip_locked_users=False,
            )
            assert maint_res.ok is True
            assert maint_res.status == "succeeded"
            assert maint_res.bucket_cleanup_succeeded is True
            assert maint_res.discovery_succeeded is True
            assert maint_res.failure_count == 0
            assert maint_res["purged_tokens"] == 1
            assert maint_res["purged_buckets"] == 0
            assert maint_res["purged_outbox"] == 1

            with Session(db_engine) as chk_db:
                assert chk_db.get(PasswordResetToken, stale_tok_a) is None
                assert chk_db.get(PasswordResetDeliveryOutbox, stale_ob_a) is None
                ov_tok_after = chk_db.get(PasswordResetToken, overdue_tok_b)
                ov_ob_after = chk_db.scalars(
                    select(PasswordResetDeliveryOutbox)
                    .options(
                        undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                        undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                    )
                    .where(PasswordResetDeliveryOutbox.id == overdue_ob_b)
                ).one()
                assert ov_tok_after is not None and ov_tok_after.revoked_reason == "expired"
                assert ov_ob_after.status == "expired"
                assert ov_ob_after.envelope_nonce is None
                assert ov_ob_after.envelope_ciphertext is None

                act_ob_after = chk_db.scalars(
                    select(PasswordResetDeliveryOutbox)
                    .options(undefer(PasswordResetDeliveryOutbox.envelope_ciphertext))
                    .where(PasswordResetDeliveryOutbox.id == active_ob_b)
                ).one()
                assert act_ob_after.status == "pending"
                assert act_ob_after.envelope_ciphertext is not None

            # 4. Exercise every remaining WP-3 write path under the live 5-table lock-hierarchy auditor:
            #    outbox worker -> reset confirm (`User -> UserSession -> Token -> Outbox`) ->
            #    dedicated password change -> profile password change -> admin reset/deactivate!
            _, tr_hdr, _ = _login(client, "translator@tmu.local")
            s_drain = app.state.password_reset_outbox_worker.drain_now(run_maintenance=True)
            assert s_drain.sent == 2
            tr_msg = next(m for m in adapter.outbox if m.recipient_email == "translator@tmu.local")

            pw_after_confirm = "Wp3F04ConfirmHierarchyPass#2026!"
            assert (
                client.post(
                    "/api/v1/auth/password-reset/confirm",
                    json={"token": tr_msg.raw_token, "new_password": pw_after_confirm},
                ).status_code
                == 200
            )
            assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 401

            _, tr_hdr_2, _ = _login(client, "translator@tmu.local", pw_after_confirm)
            pw_after_change = "Wp3F04DedicatedChangePass#2026!"
            assert (
                client.post(
                    "/api/v1/auth/password/change",
                    headers=tr_hdr_2,
                    json={"current_password": pw_after_confirm, "new_password": pw_after_change},
                ).status_code
                == 200
            )

            _, tr_hdr_3, _ = _login(client, "translator@tmu.local", pw_after_change)
            pw_after_profile = "Wp3F04ProfileChangePass#2026!"
            assert (
                client.patch(
                    "/api/v1/auth/profile",
                    headers=tr_hdr_3,
                    json={"current_password": pw_after_change, "new_password": pw_after_profile},
                ).status_code
                == 200
            )

            _, ad_hdr, _ = _login(client, "admin@tmu.local")
            assert (
                client.patch(
                    f"/api/v1/admin/users/{settings.default_reviewer_id}",
                    headers=ad_hdr,
                    json={
                        "reset_password": "Wp3F04AdminRotatedReviewerPass#2026!",
                        "is_active": False,
                    },
                ).status_code
                == 200
            )

            assert inversions == []
        finally:
            event.remove(db_engine, "before_cursor_execute", _on_sql)
            event.remove(db_engine, "commit", _on_tx_end)
            event.remove(db_engine, "rollback", _on_tx_end)


def test_wp3_f05_maintenance_failure_reporting_worker_cli_and_log_sanitization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """WP3-F05: Verify maintenance DB failures are rolled back, surfaced, logged sanitized, and fail `--once`."""
    import logging
    import subprocess
    import sys

    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import undefer

    import app.services.password_reset_outbox as outbox_mod
    import app.services.password_reset_service as reset_svc_mod
    from app.db.models import (
        PasswordResetDeliveryOutbox,
        PasswordResetRateLimitBucket,
        PasswordResetToken,
        utcnow,
    )
    from app.services.password_reset_outbox import (
        PasswordResetOutboxWorker,
        encrypt_outbox_envelope,
    )
    from app.services.password_reset_service import run_password_reset_maintenance_cleanup

    # Sentinel secret values that MUST NEVER appear in logs, stderr, or operational status payloads
    SECRET_RAW_TOKEN = "tmucat_pwr_SecretSentinelRawTokenValue999888777"
    SECRET_EMAIL = "secret-victim-sentinel@tmu.local"
    SECRET_PASSWORD = "UltraSecretPasswordSentinel#2026!"
    SECRET_ENVELOPE_TAG = "CIPHERTEXT_SENTINEL_DEAD_BEEF_999888"
    SECRET_DB_CRED = "postgresql://dbadmin:SuperSecretDbPass999@db.internal:5432/veritas"
    SECRET_SENTINELS = (
        SECRET_RAW_TOKEN,
        SECRET_EMAIL,
        SECRET_PASSWORD,
        SECRET_ENVELOPE_TAG,
        SECRET_DB_CRED,
        "SuperSecretDbPass999",
    )

    def _make_toxic_operational_error(sqlstate: str | None = None) -> OperationalError:
        class _FakeDriverError(Exception):
            def __init__(self, msg: str, code: str | None) -> None:
                super().__init__(msg)
                self.sqlstate = code

        orig = _FakeDriverError(
            f"FATAL driver failure conn={SECRET_DB_CRED} token={SECRET_RAW_TOKEN} "
            f"email={SECRET_EMAIL} pw={SECRET_PASSWORD} env={SECRET_ENVELOPE_TAG}",
            sqlstate,
        )
        return OperationalError(
            f"SELECT * FROM password_reset_delivery_outbox WHERE email = '{SECRET_EMAIL}'",
            {
                "raw_token": SECRET_RAW_TOKEN,
                "recipient_email": SECRET_EMAIL,
                "password": SECRET_PASSWORD,
                "envelope": SECRET_ENVELOPE_TAG,
                "dsn": SECRET_DB_CRED,
            },
            orig,
        )

    def _assert_zero_secret_leaks(text_blobs: list[str]) -> None:
        combined = "\n".join(text_blobs)
        for sentinel in SECRET_SENTINELS:
            assert sentinel not in combined, f"Sensitive sentinel leaked: {sentinel}"

    db_path = tmp_path / "wp3_f05_maint.db"
    adapter = InMemoryTestPasswordResetDeliveryAdapter()
    settings = _make_settings(
        tmp_path,
        db_url=f"sqlite:///{db_path.as_posix()}",
        environment="development",
        password_reset_outbox_worker_enabled=False,
        password_reset_retention_seconds=3600,
        password_reset_cleanup_batch_size=50,
    )
    app = create_app(settings, password_reset_delivery_adapter=adapter)

    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
        sess_factory = app.state.db_manager.session_factory
        now = utcnow()

        # ── Check 0: Normal zero-candidate maintenance pass is distinguished from failed discovery ──
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            zero_res = run_password_reset_maintenance_cleanup(
                sess_factory,
                settings,
                force=True,
                skip_locked_users=False,
            )
        assert zero_res.ok is True
        assert zero_res.status == "succeeded"
        assert zero_res.executed is True
        assert zero_res.bucket_cleanup_succeeded is True
        assert zero_res.discovery_succeeded is True
        assert zero_res.discovered_accounts == 0
        assert zero_res.failure_count == 0
        assert zero_res.deadlock_count == 0

        # Seed expired rate-limit bucket + two independent accounts with stale & overdue reset records
        exp_bucket_id = str(uuid.uuid4())
        admin_stale_tok_id = str(uuid.uuid4())
        admin_stale_ob_id = str(uuid.uuid4())
        admin_overdue_tok_id = str(uuid.uuid4())
        admin_overdue_ob_id = str(uuid.uuid4())
        trans_stale_tok_id = str(uuid.uuid4())
        trans_stale_ob_id = str(uuid.uuid4())

        with sess_factory() as lookup_db:
            admin_row = lookup_db.get(User, settings.default_admin_id)
            assert admin_row is not None
            org_id = admin_row.organisation_id

        nonce_ov, ct_ov = encrypt_outbox_envelope(
            settings,
            outbox_id=admin_overdue_ob_id,
            token_id=admin_overdue_tok_id,
            organisation_id=org_id,
            user_id=settings.default_admin_id,
            raw_token=SECRET_RAW_TOKEN,
            recipient_email=SECRET_EMAIL,
            recipient_display_name="Admin User",
        )

        with sess_factory() as seed_db:
            seed_db.add(
                PasswordResetRateLimitBucket(
                    id=exp_bucket_id,
                    scope="ip",
                    bucket_key="b" * 64,
                    attempt_count=2,
                    blocked_count=0,
                    window_started_at=now - timedelta(hours=5),
                    expires_at=now - timedelta(hours=3),
                    created_at=now - timedelta(hours=5),
                    updated_at=now - timedelta(hours=5),
                )
            )
            seed_db.add_all(
                [
                    PasswordResetToken(
                        id=admin_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        token_hmac=compute_reset_token_hmac("tmucat_pwr_admin_stale_f05", settings),
                        expires_at=now - timedelta(hours=4),
                        revoked_at=now - timedelta(hours=4),
                        revoked_reason="expired",
                        created_at=now - timedelta(hours=5),
                    ),
                    PasswordResetToken(
                        id=admin_overdue_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        token_hmac=compute_reset_token_hmac(SECRET_RAW_TOKEN, settings),
                        expires_at=now - timedelta(minutes=15),
                        created_at=now - timedelta(minutes=45),
                    ),
                    PasswordResetToken(
                        id=trans_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_translator_id,
                        token_hmac=compute_reset_token_hmac("tmucat_pwr_trans_stale_f05", settings),
                        expires_at=now - timedelta(hours=4),
                        revoked_at=now - timedelta(hours=4),
                        revoked_reason="expired",
                        created_at=now - timedelta(hours=5),
                    ),
                ]
            )
            seed_db.flush()
            seed_db.add_all(
                [
                    PasswordResetDeliveryOutbox(
                        id=admin_stale_ob_id,
                        token_id=admin_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        status="expired",
                        envelope_nonce=None,
                        envelope_ciphertext=None,
                        attempt_count=0,
                        max_attempts=3,
                        available_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                        created_at=now - timedelta(hours=5),
                        updated_at=now - timedelta(hours=4),
                    ),
                    PasswordResetDeliveryOutbox(
                        id=admin_overdue_ob_id,
                        token_id=admin_overdue_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_admin_id,
                        status="pending",
                        envelope_nonce=nonce_ov,
                        envelope_ciphertext=ct_ov,
                        attempt_count=0,
                        max_attempts=3,
                        available_at=now - timedelta(minutes=45),
                        expires_at=now - timedelta(minutes=15),
                        created_at=now - timedelta(minutes=45),
                        updated_at=now - timedelta(minutes=45),
                    ),
                    PasswordResetDeliveryOutbox(
                        id=trans_stale_ob_id,
                        token_id=trans_stale_tok_id,
                        organisation_id=org_id,
                        user_id=settings.default_translator_id,
                        status="sent",
                        envelope_nonce=None,
                        envelope_ciphertext=None,
                        attempt_count=1,
                        max_attempts=3,
                        available_at=now - timedelta(hours=5),
                        expires_at=now - timedelta(hours=4),
                        sent_at=now - timedelta(hours=5),
                        created_at=now - timedelta(hours=5),
                        updated_at=now - timedelta(hours=4),
                    ),
                ]
            )
            seed_db.commit()

        # ── Check 1: Rate-limit bucket cleanup failure rolls back & reports failed result ──
        orig_bucket_purge = reset_svc_mod._purge_expired_rate_limit_buckets_on_session

        def _failing_bucket_purge(session, *, effective_now, batch_size):
            # Perform an uncommitted delete first so we prove transaction rollback!
            orig_bucket_purge(session, effective_now=effective_now, batch_size=batch_size)
            session.flush()
            raise _make_toxic_operational_error("08006")

        caplog.clear()
        with monkeypatch.context() as mp:
            mp.setattr(reset_svc_mod, "_purge_expired_rate_limit_buckets_on_session", _failing_bucket_purge)
            # Prevent account stages from mutating seeded account rows during Check 1
            mp.setattr(reset_svc_mod, "_discover_reset_cleanup_account_plans", lambda *a, **kw: [])
            with caplog.at_level(logging.ERROR):
                res_bucket_fail = run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                )
            # Also verify `raise_on_error=True` preserves/re-raises the exception after rollback
            with pytest.raises(OperationalError):
                run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    raise_on_error=True,
                )

        assert res_bucket_fail.ok is False
        assert res_bucket_fail.status == "failed"
        assert res_bucket_fail.bucket_cleanup_succeeded is False
        assert res_bucket_fail.purged_buckets == 0
        assert res_bucket_fail.failure_count == 1
        assert res_bucket_fail.failures[0].stage == "rate_limit_bucket_cleanup"
        assert res_bucket_fail.failures[0].error_class == "OperationalError"
        assert res_bucket_fail.failures[0].sqlstate == "08006"
        with sess_factory() as chk_db:
            # Rolled back cleanly — expired rate-limit bucket still exists!
            assert chk_db.get(PasswordResetRateLimitBucket, exp_bucket_id) is not None
        _assert_zero_secret_leaks([ caplog.text, str(dict(res_bucket_fail)) ])

        # ── Check 2: Candidate discovery failure rolls back & distinguishes from 0-candidates ──
        def _failing_discovery(session, *, effective_now, retention_cutoff, batch_size):
            raise _make_toxic_operational_error("57P01")

        caplog.clear()
        with monkeypatch.context() as mp:
            mp.setattr(reset_svc_mod, "_purge_expired_rate_limit_buckets_on_session", lambda *a, **kw: 0)
            mp.setattr(reset_svc_mod, "_discover_reset_cleanup_account_plans", _failing_discovery)
            with caplog.at_level(logging.ERROR):
                res_disc_fail = run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                )

        assert res_disc_fail.ok is False
        assert res_disc_fail.status == "failed"
        assert res_disc_fail.bucket_cleanup_succeeded is True
        assert res_disc_fail.discovery_succeeded is False
        assert res_disc_fail.discovered_accounts == 0
        assert res_disc_fail.failure_count == 1
        assert res_disc_fail.failures[0].stage == "candidate_discovery"
        assert res_disc_fail.failures[0].sqlstate == "57P01"
        _assert_zero_secret_leaks([ caplog.text, str(dict(res_disc_fail)) ])

        # ── Check 3: Per-account cleanup failure rolls back ONLY the failed account while cleaning healthy accounts ──
        orig_exec_plans = reset_svc_mod._execute_canonical_cleanup_for_plans

        def _fail_admin_only(session, plans, **kwargs):
            dt, do = orig_exec_plans(session, plans, **kwargs)
            session.flush()
            if any(p.user_id == settings.default_admin_id for p in plans):
                raise _make_toxic_operational_error("40P01")
            return (dt, do)

        caplog.clear()
        with monkeypatch.context() as mp:
            mp.setattr(reset_svc_mod, "_purge_expired_rate_limit_buckets_on_session", lambda *a, **kw: 0)
            mp.setattr(reset_svc_mod, "_execute_canonical_cleanup_for_plans", _fail_admin_only)
            with caplog.at_level(logging.ERROR):
                res_acct_fail = run_password_reset_maintenance_cleanup(
                    sess_factory,
                    settings,
                    force=True,
                    skip_locked_users=False,
                )

        assert res_acct_fail.ok is False
        assert res_acct_fail.status == "failed"
        assert res_acct_fail.discovery_succeeded is True
        assert res_acct_fail.discovered_accounts == 2
        assert res_acct_fail.cleaned_accounts == 1
        assert res_acct_fail.failed_accounts == 1
        assert res_acct_fail.purged_tokens == 1
        assert res_acct_fail.purged_outbox == 1
        assert res_acct_fail.failure_count == 1
        assert res_acct_fail.deadlock_count == 1
        assert res_acct_fail.failures[0].stage == "account_cleanup"
        assert res_acct_fail.failures[0].sqlstate == "40P01"
        assert res_acct_fail.failures[0].is_deadlock is True
        assert "sqlstate=40P01" in caplog.text
        assert "deadlock=true" in caplog.text
        _assert_zero_secret_leaks([ caplog.text, str(dict(res_acct_fail)) ])

        with sess_factory() as chk_db:
            # Admin's transaction rolled back 100% atomically (both stale & overdue rows untouched!)
            assert chk_db.get(PasswordResetToken, admin_stale_tok_id) is not None
            assert chk_db.get(PasswordResetDeliveryOutbox, admin_stale_ob_id) is not None
            ov_ob_row = chk_db.scalars(
                select(PasswordResetDeliveryOutbox)
                .options(undefer(PasswordResetDeliveryOutbox.envelope_ciphertext))
                .where(PasswordResetDeliveryOutbox.id == admin_overdue_ob_id)
            ).one()
            assert ov_ob_row.status == "pending"
            assert ov_ob_row.envelope_ciphertext is not None
            # Independent Translator account WAS cleaned safely!
            assert chk_db.get(PasswordResetToken, trans_stale_tok_id) is None
            assert chk_db.get(PasswordResetDeliveryOutbox, trans_stale_ob_id) is None

        # ── Check 4: Worker reports failed maintenance pass, exposes telemetry, and stays available ──
        bg_settings = settings.model_copy(
            update={
                "password_reset_outbox_worker_enabled": True,
                "password_reset_outbox_poll_interval_seconds": 0.2,
                "password_reset_cleanup_interval_seconds": 1,
            }
        )
        bg_worker = PasswordResetOutboxWorker(
            session_factory=sess_factory,
            settings=bg_settings,
            delivery_adapter=adapter,
        )
        caplog.clear()
        with monkeypatch.context() as mp:
            mp.setattr(reset_svc_mod, "_discover_reset_cleanup_account_plans", _failing_discovery)
            with caplog.at_level(logging.ERROR):
                bg_worker.start()
                try:
                    bg_worker.notify()
                    deadline = time.monotonic() + 5.0
                    while bg_worker.maintenance_failure_runs < 1 and time.monotonic() < deadline:
                        time.sleep(0.05)
                    assert bg_worker.maintenance_failure_runs >= 1
                    op_status = bg_worker.get_operational_status()
                    assert op_status["last_maintenance_ok"] is False
                    assert op_status["last_maintenance_status"] == "failed"
                    assert "password_reset.worker_maintenance_failed" in caplog.text
                    _assert_zero_secret_leaks([ caplog.text, str(op_status) ])
                finally:
                    bg_worker.stop()

        # Verify worker remains available and processes new outbox deliveries + succeeds once fault clears!
        bg_worker_ok = PasswordResetOutboxWorker(
            session_factory=sess_factory,
            settings=bg_settings,
            delivery_adapter=adapter,
        )
        bg_worker_ok.start()
        try:
            assert (
                client.post(
                    "/api/v1/auth/password-reset/request",
                    json={"email": "reviewer@tmu.local"},
                ).status_code
                == 200
            )
            bg_worker_ok.notify()
            deadline = time.monotonic() + 5.0
            while len(adapter.outbox) < 1 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert len(adapter.outbox) == 1
            assert adapter.outbox[0].recipient_email == "reviewer@tmu.local"
        finally:
            bg_worker_ok.stop()

        # Re-seed an expired rate-limit bucket + stale admin reset row so Check 5 & Check 6 verify CLI rollback + purge!
        cli_exp_bucket_id = str(uuid.uuid4())
        cli_admin_stale_tok_id = str(uuid.uuid4())
        cli_admin_stale_ob_id = str(uuid.uuid4())
        with sess_factory() as reseed_db:
            reseed_db.add(
                PasswordResetRateLimitBucket(
                    id=cli_exp_bucket_id,
                    scope="confirm_ip",
                    bucket_key="c" * 64,
                    attempt_count=3,
                    blocked_count=0,
                    window_started_at=now - timedelta(hours=5),
                    expires_at=now - timedelta(hours=3),
                    created_at=now - timedelta(hours=5),
                    updated_at=now - timedelta(hours=5),
                )
            )
            reseed_db.add(
                PasswordResetToken(
                    id=cli_admin_stale_tok_id,
                    organisation_id=org_id,
                    user_id=settings.default_admin_id,
                    token_hmac=compute_reset_token_hmac("tmucat_pwr_cli_admin_stale_f05", settings),
                    expires_at=now - timedelta(hours=4),
                    revoked_at=now - timedelta(hours=4),
                    revoked_reason="expired",
                    created_at=now - timedelta(hours=5),
                )
            )
            reseed_db.flush()
            reseed_db.add(
                PasswordResetDeliveryOutbox(
                    id=cli_admin_stale_ob_id,
                    token_id=cli_admin_stale_tok_id,
                    organisation_id=org_id,
                    user_id=settings.default_admin_id,
                    status="expired",
                    envelope_nonce=None,
                    envelope_ciphertext=None,
                    attempt_count=0,
                    max_attempts=3,
                    available_at=now - timedelta(hours=5),
                    expires_at=now - timedelta(hours=4),
                    created_at=now - timedelta(hours=5),
                    updated_at=now - timedelta(hours=4),
                )
            )
            reseed_db.commit()

        # ── Check 5: CLI `--once` returns nonzero (`1`) when ANY maintenance stage fails ──
        monkeypatch.setenv("TMU_CAT_ENVIRONMENT", "development")
        monkeypatch.setenv("TMU_CAT_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
        monkeypatch.setenv("TMU_CAT_SESSION_SECRET", TEST_SESSION_SECRET)
        monkeypatch.setenv("TMU_CAT_SECURITY_AUDIT_HMAC_SECRET", TEST_AUDIT_SECRET)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_HMAC_SECRET", TEST_RESET_SECRET)
        monkeypatch.setenv("TMU_CAT_DEFAULT_DEMO_PASSWORD", TEST_BOOTSTRAP_PW)
        monkeypatch.setenv("TMU_CAT_PASSWORD_RESET_RETENTION_SECONDS", "3600")
        for stage_patch_attr, stage_patch_fn, expected_stage in [
            (
                "_purge_expired_rate_limit_buckets_on_session",
                _failing_bucket_purge,
                "rate_limit_bucket_cleanup",
            ),
            (
                "_discover_reset_cleanup_account_plans",
                _failing_discovery,
                "candidate_discovery",
            ),
            (
                "_execute_canonical_cleanup_for_plans",
                _fail_admin_only,
                "account_cleanup",
            ),
        ]:
            capsys.readouterr()
            caplog.clear()
            with monkeypatch.context() as mp:
                if expected_stage == "rate_limit_bucket_cleanup":
                    mp.setattr(reset_svc_mod, "_discover_reset_cleanup_account_plans", lambda *a, **kw: [])
                else:
                    mp.setattr(reset_svc_mod, "_purge_expired_rate_limit_buckets_on_session", lambda *a, **kw: 0)
                mp.setattr(reset_svc_mod, stage_patch_attr, stage_patch_fn)
                with caplog.at_level(logging.ERROR):
                    rc = outbox_mod.main(["--once"])
            captured = capsys.readouterr()
            assert rc == 1, f"Expected nonzero exit for stage {expected_stage}, got {rc}"
            assert "ERROR: password_reset.cli_once_failed" in captured.err
            assert "maintenance_ok=false" in captured.err
            assert f"failed_stages={expected_stage}" in captured.err
            _assert_zero_secret_leaks([captured.out, captured.err, caplog.text])

        with sess_factory() as chk_pre_ok:
            assert chk_pre_ok.get(PasswordResetRateLimitBucket, cli_exp_bucket_id) is not None
            assert chk_pre_ok.get(PasswordResetToken, cli_admin_stale_tok_id) is not None
            assert chk_pre_ok.get(PasswordResetDeliveryOutbox, cli_admin_stale_ob_id) is not None

        # ── Check 6: Normal CLI `--once` (in-process AND subprocess) succeeds with exit code `0` ──
        capsys.readouterr()
        rc_ok = outbox_mod.main(["--once"])
        captured_ok = capsys.readouterr()
        assert rc_ok == 0
        assert captured_ok.err == ""

        # Verify admin's stale rows, expired bucket, and overdue envelope were all cleaned cleanly!
        with sess_factory() as chk_db:
            assert chk_db.get(PasswordResetRateLimitBucket, exp_bucket_id) is None
            assert chk_db.get(PasswordResetRateLimitBucket, cli_exp_bucket_id) is None
            assert chk_db.get(PasswordResetToken, admin_stale_tok_id) is None
            assert chk_db.get(PasswordResetDeliveryOutbox, admin_stale_ob_id) is None
            assert chk_db.get(PasswordResetToken, cli_admin_stale_tok_id) is None
            assert chk_db.get(PasswordResetDeliveryOutbox, cli_admin_stale_ob_id) is None
            ov_after = chk_db.scalars(
                select(PasswordResetDeliveryOutbox)
                .options(
                    undefer(PasswordResetDeliveryOutbox.envelope_nonce),
                    undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
                )
                .where(PasswordResetDeliveryOutbox.id == admin_overdue_ob_id)
            ).one()
            assert ov_after.status == "expired"
            assert ov_after.envelope_nonce is None
            assert ov_after.envelope_ciphertext is None

        # Real OS subprocess check: healthy `--once` exits `0`, broken DB `--once` exits nonzero without leaking DSN!
        cli_env_base = {
            **os.environ,
            "TMU_CAT_ENVIRONMENT": "development",
            "TMU_CAT_SESSION_SECRET": TEST_SESSION_SECRET,
            "TMU_CAT_SECURITY_AUDIT_HMAC_SECRET": TEST_AUDIT_SECRET,
            "TMU_CAT_PASSWORD_RESET_HMAC_SECRET": TEST_RESET_SECRET,
            "TMU_CAT_DEFAULT_DEMO_PASSWORD": TEST_BOOTSTRAP_PW,
        }
        sub_ok = subprocess.run(
            [sys.executable, "-m", "app.services.password_reset_outbox", "--once"],
            cwd=str(Path(__file__).resolve().parents[2]),
            env={
                **cli_env_base,
                "TMU_CAT_DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert sub_ok.returncode == 0, sub_ok.stderr

        missing_dir_db = tmp_path / "nonexistent_dir_wp3_f05" / "sub" / "broken.db"
        sub_fail = subprocess.run(
            [sys.executable, "-m", "app.services.password_reset_outbox", "--once"],
            cwd=str(Path(__file__).resolve().parents[2]),
            env={
                **cli_env_base,
                "TMU_CAT_DATABASE_URL": f"sqlite:///{missing_dir_db.as_posix()}",
            },
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert sub_fail.returncode != 0
        assert "ERROR: password_reset.cli_" in sub_fail.stderr
        assert str(missing_dir_db) not in sub_fail.stderr




