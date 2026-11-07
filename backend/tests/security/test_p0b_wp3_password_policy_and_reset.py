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
import tempfile
import threading
from typing import Any
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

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
    PasswordResetRateLimitBucket,
    PasswordResetToken,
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
    }
    base.update(overrides)
    return Settings(**base)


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
    fail_settings = _make_settings(tmp_path)
    with TestClient(create_app(fail_settings, password_reset_delivery_adapter=failing_adapter)) as c_fail:
        r_ex = c_fail.post("/api/v1/auth/password-reset/request", json={"email": "translator@tmu.local"})
        r_un = c_fail.post("/api/v1/auth/password-reset/request", json={"email": "unknown@example.org"})
        assert r_ex.status_code == 200
        assert r_un.status_code == 200
        assert r_ex.json() == r_un.json()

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

    # Forward upgrade 0010 -> 0011 (`head`)
    command.upgrade(cfg, "head")
    eng_0011 = create_db_engine(db_url)
    try:
        with eng_0011.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert rev == "0011_p0b_wp3_password_reset"
            tables = set(inspect(conn).get_table_names())
            assert "password_reset_tokens" in tables
            assert "password_reset_rate_limit_buckets" in tables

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
            assert c1 == {"purged_tokens": 2, "purged_buckets": 2}
            c2 = purge_expired_password_reset_records(db, settings, now=now, force=True)
            db.commit()
            assert c2 == {"purged_tokens": 1, "purged_buckets": 1}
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

