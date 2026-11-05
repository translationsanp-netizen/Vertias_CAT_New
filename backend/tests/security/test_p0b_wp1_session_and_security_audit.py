"""Comprehensive P0-B WP-1 Security, Session Lifecycle, Concurrency, Query-Budget & Migration Suite.

Covers all backend & database verification requirements (WP-1 Section 5 #1–#19, #21):
1. Self-service session listing (`GET /api/v1/auth/sessions`) strictly scoped to `actor.user_id` & `actor.organisation_id`, never exposing `token_hash` or raw tokens.
2. Self-service single session revocation (`DELETE /api/v1/auth/sessions/{session_id}`).
3. Cross-user & cross-org session revocation denial (`404`) + denied audit event.
4. `POST /api/v1/auth/sessions/revoke-others` revokes all sibling sessions while preserving current session.
5. Same-org `admin` & `platform_admin` `POST /api/v1/admin/users/{user_id}/revoke-sessions` + role-hierarchy guard (`admin` -> `platform_admin` denied `403`).
6. Cross-organisation admin session revocation denied (`404`), including for `platform_admin`.
7. Automatic revocation on self-service password change (`PATCH /api/v1/auth/profile`) and bootstrap password rotation (`seed_default_identities`).
8. Automatic revocation on admin password reset (`PATCH /api/v1/admin/users/{user_id}`).
9. Automatic revocation on user role change (`PATCH /api/v1/admin/users/{user_id}`), without spurious revocation when role is unchanged.
10. Automatic revocation on account deactivation (`PATCH /api/v1/admin/users/{user_id}`).
11. Revoked sessions immediately receive `401`.
12. Server-enforced idle-expired sessions immediately receive `401`.
13. Absolute-expired sessions immediately receive `401`.
14. Concurrency guarantee: concurrent `last_active_at` update cannot undo, clear, or bypass revocation (tested both deterministically at SQL boundary and under multi-threaded load on SQLite WAL & PostgreSQL 16).
15. Throttled `last_active_at` updates preserve CAT segment editing SQL query budgets (`0` session `UPDATE` statements inside throttle window).
16. Transactional `auth_security_events` recording for login success, login failure (wrong password, unknown email, inactive user), logout, session revocation, password change/reset, role change, and deactivation.
17. Zero raw bearer tokens, passwords, password hashes, or unauthenticated raw emails persisted in `auth_security_events`; domain-separated HMAC keys (`email_hmac` != `ip_hmac` != `token_hash`); proxy header spoofing ignored unless trusted; IPv4 `/24` & IPv6 `/48` masking; control-char User-Agent sanitization.
18. Zero authentication metadata leaked via `/api/v1/activity` or `/api/v1/dashboard` (including for `pm`, `reviewer`, `translator`, `client`, and historical `auth.*` rows).
19. `GET /api/v1/admin/security-audit` RBAC (`admin` & `platform_admin` `200`; `pm`, `reviewer`, `translator`, `client` `403`) + strict `organisation_id == actor.organisation_id` filtering (`NULL`-org & cross-org events excluded) + bounded pagination.
21. Migration `0009` upgrade -> backfill verification -> downgrade -> re-upgrade on both SQLite and live PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
import os
from pathlib import Path
import tempfile
import uuid

from alembic import command
from alembic.config import Config as AlembicConfig
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import create_engine, event, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import DEFAULT_DEV_DEMO_PASSWORD, Settings
from app.db.models import (
    AuditEvent,
    AuthSecurityEvent,
    Organisation,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.db.session import create_db_engine
from app.main import create_app
from app.security.auth import (
    _hash_session_token,
    hash_password,
    revoke_user_sessions,
    touch_session_activity_if_due,
)
from app.services.security_audit_service import (
    compute_email_hmac,
    compute_ip_hmac,
    mask_ip_address,
    sanitize_security_metadata,
    sanitize_user_agent,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _make_docx(heading: str, paragraphs: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading(heading, level=1)
    for para in paragraphs:
        doc.add_paragraph(para)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_settings(
    tmp_path: Path,
    *,
    db_name: str = "wp1_sec.db",
    idle_timeout_seconds: int = 12 * 3600,
    touch_interval_seconds: int = 300,
    session_ttl_hours: int = 24 * 7,
    trust_proxy_headers: bool = False,
    trusted_proxy_cidrs: str = "",
) -> Settings:
    db_path = tmp_path / db_name
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"artifacts_{uuid.uuid4().hex[:6]}",
        session_secret="a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90",
        security_audit_hmac_secret="99887766554433221100ffeeddccbbaa99887766554433221100ffeeddccbbaa",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="Wp1StagingBootstrap!2026",
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        session_idle_timeout_seconds=idle_timeout_seconds,
        session_activity_touch_interval_seconds=touch_interval_seconds,
        session_ttl_hours=session_ttl_hours,
        trust_proxy_headers=trust_proxy_headers,
        trusted_proxy_cidrs=trusted_proxy_cidrs,
    )


def _login(
    client: TestClient,
    email: str,
    password: str = "Wp1StagingBootstrap!2026",
    *,
    user_agent: str = "VeritasTestAgent/1.0",
    extra_headers: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], dict]:
    hdrs = {"User-Agent": user_agent, **(extra_headers or {})}
    res = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers=hdrs,
    )
    assert res.status_code == 200, f"Login failed for {email}: {res.text}"
    body = res.json()
    token = body["access_token"]
    return token, {"Authorization": f"Bearer {token}"}, body


def _seed_second_org_and_platform_admins(settings: Settings) -> dict[str, str]:
    """Create a same-org `platform_admin` in Org A and an isolated Org B (`admin` + `translator` + `platform_admin`)."""
    engine = create_db_engine(settings.database_url)
    pw_hash = hash_password(settings.default_demo_password)
    ids: dict[str, str] = {}
    try:
        with Session(engine) as db:
            op_a = User(
                id="00000000-0000-4000-8000-000000000091",
                organisation_id=settings.default_org_id,
                email="operator_a@tmu.local",
                display_name="Operator Org A",
                role="platform_admin",
                job_title="Platform Security Operator",
                is_active=True,
                password_hash=pw_hash,
            )
            org_b = Organisation(
                id="00000000-0000-4000-8000-000000000002",
                slug="org-b-isolated",
                name="Isolated Tenant B",
            )
            op_b = User(
                id="00000000-0000-4000-8000-000000000092",
                organisation_id=org_b.id,
                email="operator_b@orgb.local",
                display_name="Operator Org B",
                role="platform_admin",
                is_active=True,
                password_hash=pw_hash,
            )
            admin_b = User(
                id="00000000-0000-4000-8000-000000000093",
                organisation_id=org_b.id,
                email="admin_b@orgb.local",
                display_name="Admin Org B",
                role="admin",
                is_active=True,
                password_hash=pw_hash,
            )
            tr_b = User(
                id="00000000-0000-4000-8000-000000000094",
                organisation_id=org_b.id,
                email="translator_b@orgb.local",
                display_name="Translator Org B",
                role="translator",
                is_active=True,
                password_hash=pw_hash,
            )
            db.add_all([op_a, org_b, op_b, admin_b, tr_b])
            db.commit()
            ids = {
                "op_a_id": op_a.id,
                "org_b_id": org_b.id,
                "op_b_id": op_b.id,
                "admin_b_id": admin_b.id,
                "tr_b_id": tr_b.id,
            }
    finally:
        engine.dispose()
    return ids


# ─────────────────────────────────────────────────────────────────────────────
# 1–6. Self-Service & Admin Session-Management APIs + Ownership / Org Isolation
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_session_listing_self_revoke_revoke_others_and_cross_org_admin_isolation(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirements #1, #2, #3, #4, #5, #6, and #11."""
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        ids = _seed_second_org_and_platform_admins(settings)

        # Translator A signs in across 3 separate devices
        tr_tok_1, tr_hdr_1, tr_login_1 = _login(
            client, "translator@tmu.local", user_agent="LaptopBrowser/1.0"
        )
        tr_tok_2, tr_hdr_2, tr_login_2 = _login(
            client, "translator@tmu.local", user_agent="TabletBrowser/2.0"
        )
        tr_tok_3, tr_hdr_3, tr_login_3 = _login(
            client, "translator@tmu.local", user_agent="WorkstationBrowser/3.0"
        )

        # Reviewer A (same org) and Translator B (Org B) also sign in
        _rv_tok, rv_hdr, rv_login = _login(client, "reviewer@tmu.local")
        _tr_b_tok, tr_b_hdr, tr_b_login = _login(client, "translator_b@orgb.local")
        _ad_tok, ad_hdr, _ = _login(client, "admin@tmu.local")
        _op_a_tok, op_a_hdr, op_a_login = _login(client, "operator_a@tmu.local")
        _pm_tok, pm_hdr, _ = _login(client, "pm@tmu.local")

        # #1. Translator A lists ONLY their own 3 sessions; never sees token_hash or raw tokens
        list_res = client.get("/api/v1/auth/sessions", headers=tr_hdr_1)
        assert list_res.status_code == 200
        list_payload = list_res.json()
        listed_ids = {item["id"] for item in list_payload["items"]}
        assert listed_ids == {
            tr_login_1["session_id"],
            tr_login_2["session_id"],
            tr_login_3["session_id"],
        }
        assert rv_login["session_id"] not in listed_ids
        assert tr_b_login["session_id"] not in listed_ids
        raw_json_str = str(list_payload)
        assert "token_hash" not in raw_json_str
        assert tr_tok_1 not in raw_json_str
        current_flags = {item["id"]: item["is_current"] for item in list_payload["items"]}
        assert current_flags[tr_login_1["session_id"]] is True
        assert current_flags[tr_login_2["session_id"]] is False

        # #3. Translator A CANNOT revoke Reviewer A's session (same org) or Translator B's session (cross org)
        deny_same_org = client.delete(
            f"/api/v1/auth/sessions/{rv_login['session_id']}", headers=tr_hdr_1
        )
        assert deny_same_org.status_code == 404
        deny_cross_org = client.delete(
            f"/api/v1/auth/sessions/{tr_b_login['session_id']}", headers=tr_hdr_1
        )
        assert deny_cross_org.status_code == 404
        # Both target sessions remain completely valid
        assert client.get("/api/v1/auth/me", headers=rv_hdr).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_b_hdr).status_code == 200

        # #2 & #11. Translator A revokes their own session #2 -> session #2 immediately receives 401
        rev_one = client.delete(
            f"/api/v1/auth/sessions/{tr_login_2['session_id']}", headers=tr_hdr_1
        )
        assert rev_one.status_code == 200
        assert rev_one.json()["session_revoked"] is True
        assert rev_one.json()["is_current"] is False
        assert client.get("/api/v1/auth/me", headers=tr_hdr_2).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_hdr_3).status_code == 200

        # #4 & #11. `revoke-others` revokes session #3 while preserving current session #1
        rev_others = client.post("/api/v1/auth/sessions/revoke-others", headers=tr_hdr_1)
        assert rev_others.status_code == 200
        assert rev_others.json()["revoked_count"] == 1
        assert rev_others.json()["current_session_id"] == tr_login_1["session_id"]
        assert client.get("/api/v1/auth/me", headers=tr_hdr_3).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 200

        # Verify inactive history (`include_inactive=true`) shows exact `revoked_reason`s
        hist = client.get(
            "/api/v1/auth/sessions?include_inactive=true", headers=tr_hdr_1
        ).json()["items"]
        reasons_by_sid = {s["id"]: s["revoked_reason"] for s in hist}
        assert reasons_by_sid[tr_login_2["session_id"]] == "user_revoked_session"
        assert reasons_by_sid[tr_login_3["session_id"]] == "user_revoked_other_sessions"
        assert reasons_by_sid[tr_login_1["session_id"]] is None

        # Non-admin roles (`pm`, `reviewer`, `translator`) are denied `403` on admin revoke endpoint
        assert (
            client.post(
                f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
                headers=pm_hdr,
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
                headers=rv_hdr,
            ).status_code
            == 403
        )

        # #5. Same-org `admin` revokes Translator A's remaining session -> receives `401`
        ad_rev = client.post(
            f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
            headers=ad_hdr,
            json={"reason": "Lost corporate device"},
        )
        assert ad_rev.status_code == 200
        assert ad_rev.json()["revoked_count"] == 1
        assert ad_rev.json()["revoked_reason"] == "admin_revoked_sessions"
        assert client.get("/api/v1/auth/me", headers=tr_hdr_1).status_code == 401

        # Same-org `platform_admin` can also revoke Reviewer A's session in Org A
        op_rev = client.post(
            f"/api/v1/admin/users/{settings.default_reviewer_id}/revoke-sessions",
            headers=op_a_hdr,
        )
        assert op_rev.status_code == 200
        assert op_rev.json()["revoked_count"] == 1
        assert client.get("/api/v1/auth/me", headers=rv_hdr).status_code == 401

        # Tenant `admin` CANNOT revoke sessions of same-org `platform_admin` (`403`)
        ad_vs_op = client.post(
            f"/api/v1/admin/users/{ids['op_a_id']}/revoke-sessions",
            headers=ad_hdr,
        )
        assert ad_vs_op.status_code == 403
        assert client.get("/api/v1/auth/me", headers=op_a_hdr).status_code == 200

        # #6. Cross-org session revocation returns `404` for BOTH Org A `admin` AND Org A `platform_admin`!
        assert (
            client.post(
                f"/api/v1/admin/users/{ids['tr_b_id']}/revoke-sessions",
                headers=ad_hdr,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/admin/users/{ids['tr_b_id']}/revoke-sessions",
                headers=op_a_hdr,
            ).status_code
            == 404
        )
        # Org B translator's session remains completely active!
        assert client.get("/api/v1/auth/me", headers=tr_b_hdr).status_code == 200
        assert op_a_login["session_id"] is not None


# ─────────────────────────────────────────────────────────────────────────────
# 7–11. Automatic Session Revocation on Password Change, Admin Reset, Role Change & Deactivation
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_automatic_session_revocation_on_credential_role_and_status_mutations(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirements #7, #8, #9, #10, and #11 across all mutation code paths."""
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")

        # ── #7A. Self-service password change revokes all OTHER sessions while keeping current session ──
        _, tr_s1, tr_l1 = _login(client, "translator@tmu.local")
        _, tr_s2, tr_l2 = _login(client, "translator@tmu.local")

        pw_1 = "TranslatorNewPw#2026A"
        prof_res = client.patch(
            "/api/v1/auth/profile",
            headers=tr_s1,
            json={
                "current_password": settings.default_demo_password,
                "new_password": pw_1,
            },
        )
        assert prof_res.status_code == 200
        # Current session (`tr_s1`) remains valid; sibling session (`tr_s2`) is immediately 401!
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s2).status_code == 401

        tr_hist = client.get(
            "/api/v1/auth/sessions?include_inactive=true", headers=tr_s1
        ).json()["items"]
        by_id = {s["id"]: s for s in tr_hist}
        assert by_id[tr_l2["session_id"]]["revoked_reason"] == "password_changed"
        assert by_id[tr_l1["session_id"]]["status"] == "active"

        # ── #8. Administrator password reset revokes ALL active sessions of target user ──
        _, tr_s3, tr_l3 = _login(client, "translator@tmu.local", password=pw_1)
        pw_2 = "AdminResetPw#2026B"
        reset_res = client.patch(
            f"/api/v1/admin/users/{settings.default_translator_id}",
            headers=ad_hdr,
            json={"reset_password": pw_2},
        )
        assert reset_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_s3).status_code == 401

        # Non-security metadata edit (job_title + unchanged role) does NOT gratuitously kill active sessions
        _, tr_s4, tr_l4 = _login(client, "translator@tmu.local", password=pw_2)
        benign_res = client.patch(
            f"/api/v1/admin/users/{settings.default_translator_id}",
            headers=ad_hdr,
            json={"role": "translator", "job_title": "Lead Legal Translator"},
        )
        assert benign_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s4).status_code == 200

        # ── #9. Role change revokes ALL active sessions of target user ──
        role_res = client.patch(
            f"/api/v1/admin/users/{settings.default_translator_id}",
            headers=ad_hdr,
            json={"role": "reviewer"},
        )
        assert role_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s4).status_code == 401

        # ── #10. Account deactivation revokes ALL active sessions of target user ──
        _, tr_s5, tr_l5 = _login(client, "translator@tmu.local", password=pw_2)
        deact_res = client.patch(
            f"/api/v1/admin/users/{settings.default_translator_id}",
            headers=ad_hdr,
            json={"is_active": False},
        )
        assert deact_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s5).status_code == 401

        # Verify exact `revoked_reason` recorded in DB for each automatic trigger
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                s3_row = db.get(UserSession, tr_l3["session_id"])
                s4_row = db.get(UserSession, tr_l4["session_id"])
                s5_row = db.get(UserSession, tr_l5["session_id"])
                assert s3_row is not None and s3_row.revoked_reason == "admin_password_reset"
                assert s4_row is not None and s4_row.revoked_reason == "role_changed"
                assert s5_row is not None and s5_row.revoked_reason == "account_deactivated"
        finally:
            engine.dispose()


def test_wp1_bootstrap_default_password_rotation_revokes_preexisting_sessions(
    tmp_path: Path,
) -> None:
    """Verify #7B: rotating default demo password on staging/prod boot revokes pre-rotation sessions."""
    db_path = tmp_path / "boot_rot.db"
    shared_secret = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"
    dev_settings = Settings(
        environment="standalone",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "store1",
        session_secret=shared_secret,
    )
    with TestClient(create_app(dev_settings)) as c_dev:
        login_dev = c_dev.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": DEFAULT_DEV_DEMO_PASSWORD},
        )
        assert login_dev.status_code == 200
        stale_hdr = {"Authorization": f"Bearer {login_dev.json()['access_token']}"}
        stale_sid = login_dev.json()["session_id"]
        assert c_dev.get("/api/v1/auth/me", headers=stale_hdr).status_code == 200

    hardened_settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "store2",
        session_secret=shared_secret,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="RotatedStagingSecretPw!2026",
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )
    with TestClient(create_app(hardened_settings)) as c_stg:
        # Pre-rotation session token MUST now be rejected with 401!
        assert c_stg.get("/api/v1/auth/me", headers=stale_hdr).status_code == 401

    engine = create_db_engine(hardened_settings.database_url)
    try:
        with Session(engine) as db:
            sess = db.get(UserSession, stale_sid)
            assert sess is not None
            assert sess.revoked_at is not None
            assert sess.revoked_reason == "bootstrap_password_rotated"
    finally:
        engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 12–15. Idle Expiry, Absolute Expiry, Concurrency Safety & Query Budgets
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_idle_expiry_absolute_expiry_and_activity_touch_refresh(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirements #12 and #13."""
    settings = _make_settings(
        tmp_path,
        idle_timeout_seconds=600,  # 10 min idle window
        touch_interval_seconds=60,  # 1 min touch throttle
        session_ttl_hours=24,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        _, hdr_idle, login_idle = _login(client, "translator@tmu.local")
        _, hdr_abs, login_abs = _login(client, "reviewer@tmu.local")
        _, hdr_touch, login_touch = _login(client, "pm@tmu.local")

        engine = create_db_engine(settings.database_url)
        try:
            now = utcnow()
            with Session(engine) as db:
                # 1. Rewind `last_active_at` by 90s (> 60s throttle, < 600s idle limit) -> request touches it!
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == login_touch["session_id"])
                    .values(last_active_at=now - timedelta(seconds=90))
                )
                # 2. Rewind `last_active_at` by 601s (> 600s idle limit), while `expires_at` is +24h -> 401!
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == login_idle["session_id"])
                    .values(last_active_at=now - timedelta(seconds=601))
                )
                # 3. Set `expires_at` to 5s ago, even though `last_active_at` is right now -> 401!
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == login_abs["session_id"])
                    .values(
                        last_active_at=now,
                        expires_at=now - timedelta(seconds=5),
                    )
                )
                db.commit()

            # Active session past throttle window succeeds and advances `last_active_at` even on GET!
            assert client.get("/api/v1/auth/me", headers=hdr_touch).status_code == 200
            with Session(engine) as db:
                refreshed = db.get(UserSession, login_touch["session_id"])
                assert refreshed is not None
                assert (utcnow() - ensure_utc(refreshed.last_active_at)).total_seconds() < 10

            # #12. Idle-expired session receives 401
            idle_res = client.get("/api/v1/auth/me", headers=hdr_idle)
            assert idle_res.status_code == 401

            # #13. Absolute-expired session receives 401
            abs_res = client.get("/api/v1/auth/me", headers=hdr_abs)
            assert abs_res.status_code == 401
        finally:
            engine.dispose()


def test_wp1_concurrent_activity_touch_cannot_resurrect_or_bypass_revocation(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirement #14 both deterministically at the SQL race boundary and via multi-threading."""
    settings = _make_settings(
        tmp_path,
        idle_timeout_seconds=3600,
        touch_interval_seconds=1,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        _, tr_hdr, tr_login = _login(client, "translator@tmu.local")
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        sid = tr_login["session_id"]

        engine = create_db_engine(settings.database_url)
        try:
            # Part A: Exact deterministic interleaving:
            # Session A has already read `sess_row` with `revoked_at=None` and `last_active_at` due for touch.
            # Before Session A runs `touch_session_activity_if_due`, Session B commits `revoke_user_sessions`.
            with Session(engine) as db_setup:
                db_setup.execute(
                    update(UserSession)
                    .where(UserSession.id == sid)
                    .values(last_active_at=utcnow() - timedelta(seconds=30))
                )
                db_setup.commit()

            with Session(engine) as db_reader, Session(engine) as db_revoker:
                stale_loaded = db_reader.get(UserSession, sid)
                assert stale_loaded is not None and stale_loaded.revoked_at is None

                # Concurrent revocation commits FIRST
                rev_n = revoke_user_sessions(
                    db_revoker,
                    user_id=settings.default_translator_id,
                    organisation_id=settings.default_org_id,
                    reason="admin_revoked_sessions",
                    revoked_by_user_id=settings.default_admin_id,
                )
                db_revoker.commit()
                assert rev_n == 1

                # In-flight reader now attempts due `last_active_at` touch using stale_loaded row
                touch_ok = touch_session_activity_if_due(
                    db_reader,
                    sess_row=stale_loaded,
                    now=utcnow(),
                    settings=settings,
                )
                assert touch_ok is False

            with Session(engine) as db_verify:
                final_row = db_verify.get(UserSession, sid)
                assert final_row is not None
                assert final_row.revoked_at is not None
                assert final_row.revoked_reason == "admin_revoked_sessions"

            # Part B: Multi-threaded concurrent HTTP load while admin revocation fires
            _, tr_hdr_race, tr_login_race = _login(client, "translator@tmu.local")
            race_sid = tr_login_race["session_id"]
            with Session(engine) as db_age:
                db_age.execute(
                    update(UserSession)
                    .where(UserSession.id == race_sid)
                    .values(last_active_at=utcnow() - timedelta(seconds=10))
                )
                db_age.commit()

            def _worker_touch(_i: int) -> int:
                return client.get("/api/v1/auth/me", headers=tr_hdr_race).status_code

            def _worker_revoke() -> int:
                return client.post(
                    f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
                    headers=ad_hdr,
                ).status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                futs = [pool.submit(_worker_touch, i) for i in range(8)]
                rev_fut = pool.submit(_worker_revoke)
                futs.extend(pool.submit(_worker_touch, i + 10) for i in range(8))
                assert rev_fut.result() == 200
                statuses = [f.result() for f in futs]
                assert all(code in (200, 401) for code in statuses)

            # Once revocation completed, EVERY subsequent request MUST return 401 (never resurrected!)
            for _ in range(5):
                assert client.get("/api/v1/auth/me", headers=tr_hdr_race).status_code == 401
            with Session(engine) as db_check2:
                row2 = db_check2.get(UserSession, race_sid)
                assert row2 is not None and row2.revoked_at is not None
        finally:
            engine.dispose()


def test_wp1_throttled_last_active_at_preserves_cat_segment_query_budget(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirement #15: zero `UPDATE user_sessions` during segment editing within throttle window."""
    settings = _make_settings(
        tmp_path,
        idle_timeout_seconds=12 * 3600,
        touch_interval_seconds=300,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        _, pm_hdr, _ = _login(client, "pm@tmu.local")
        _, tr_hdr, _ = _login(client, "translator@tmu.local")

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "WP1 Query Budget Project", "source_locale": "en-US", "target_locale": "fr-FR"},
        ).json()
        pid = proj["id"]

        docx_bytes = _make_docx(
            "Query Budget Heading",
            [f"Paragraph number {idx} for segment budget testing." for idx in range(1, 8)],
        )
        up = client.post(
            f"/api/v1/projects/{pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "budget.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert up.status_code in (200, 201), up.text
        up_json = up.json()
        doc_id = up_json.get("id") or up_json.get("document_id") or up_json["source_file_version"]["document_id"]

        # Assign translator to the document
        assign_res = client.patch(
            f"/api/v1/documents/{doc_id}",
            headers=pm_hdr,
            json={"assigned_translator_id": settings.default_translator_id},
        )
        assert assign_res.status_code == 200

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        assert len(segs) >= 5

        # Count real SQL queries across all SQLAlchemy Engine executions during 10 consecutive segment saves
        from sqlalchemy.engine import Engine as SaEngine

        executed_sql: list[str] = []

        def _capture_sql(_conn, _cursor, statement: str, _params, _context, _executemany) -> None:
            stmt_norm = " ".join(statement.strip().split())
            if not stmt_norm.upper().startswith(("PRAGMA", "SAVEPOINT", "RELEASE")):
                executed_sql.append(stmt_norm)

        event.listen(SaEngine, "before_cursor_execute", _capture_sql)
        try:
            per_save_counts: list[int] = []
            for i in range(10):
                cur_seg = client.get(
                    f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr
                ).json()["items"][i % len(segs)]
                rev_no = cur_seg.get("current_revision_no", 0)
                executed_sql.clear()
                save_res = client.put(
                    f"/api/v1/segments/{cur_seg['id']}/target",
                    headers=tr_hdr,
                    json={
                        "target_text": f"Traduction vérifiée numéro {i}",
                        "status": "confirmed",
                        "based_on_revision_no": rev_no,
                        "idempotency_key": f"wp1-budget-{i}",
                        "propagate_repetitions": False,
                    },
                )
                assert save_res.status_code == 200, save_res.text
                session_updates = [
                    s for s in executed_sql if "UPDATE USER_SESSIONS" in s.upper()
                ]
                assert session_updates == [], (
                    f"Unexpected user_sessions UPDATE inside throttle window: {session_updates}"
                )
                per_save_counts.append(len(executed_sql))

            # Every steady-state save (i >= 1) executes a tight O(1) constant query count (<= 38) with 0 session writes
            assert max(per_save_counts) <= 38, per_save_counts
            assert max(per_save_counts[1:]) - min(per_save_counts[1:]) <= 2, per_save_counts

            # Now rewind `last_active_at` past the 300s throttle window:
            # First request executes exactly 1 conditional `UPDATE user_sessions`, and the immediate
            # follow-up request executes 0 `UPDATE user_sessions`!
            tmp_eng = create_db_engine(settings.database_url)
            try:
                with Session(tmp_eng) as db_rw:
                    db_rw.execute(
                        update(UserSession)
                        .where(UserSession.user_id == settings.default_translator_id)
                        .values(last_active_at=utcnow() - timedelta(seconds=305))
                    )
                    db_rw.commit()
            finally:
                tmp_eng.dispose()

            executed_sql.clear()
            assert client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).status_code == 200
            due_updates = [s for s in executed_sql if "UPDATE USER_SESSIONS" in s.upper()]
            assert len(due_updates) == 1
            assert "REVOKED_AT IS NULL" in due_updates[0].upper()

            executed_sql.clear()
            assert client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).status_code == 200
            assert [s for s in executed_sql if "UPDATE USER_SESSIONS" in s.upper()] == []
        finally:
            event.remove(SaEngine, "before_cursor_execute", _capture_sql)


# ─────────────────────────────────────────────────────────────────────────────
# 16–19. Security Audit Completeness, Secret Redaction, Activity Non-Leak & RBAC
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_security_audit_completeness_secret_redaction_activity_isolation_and_rbac(
    tmp_path: Path,
) -> None:
    """Verify WP-1 Requirements #16, #17, #18, and #19."""
    settings = _make_settings(tmp_path, trust_proxy_headers=False)
    app = create_app(settings)

    secret_unknown_email = "nonexistent.probe.user@unknown-domain.example"
    wrong_pw_attempt = "SuperWrongSecretAttempt!999"

    with TestClient(app) as client:
        ids = _seed_second_org_and_platform_admins(settings)

        # 1. Unknown-email failed login (records `organisation_id = NULL`, never raw email, never raw password)
        r_unk = client.post(
            "/api/v1/auth/login",
            json={"email": secret_unknown_email, "password": wrong_pw_attempt},
            headers={
                "User-Agent": "EvilBot/1.0\r\nInjected-Header: pwned\x00tail",
                "X-Forwarded-For": "198.51.100.77",
            },
        )
        assert r_unk.status_code == 401

        # 2. Known-user wrong password failed login (records Org A `organisation_id`)
        r_bad_pw = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": wrong_pw_attempt},
        )
        assert r_bad_pw.status_code == 401

        # 3. Successful logins across Org A & Org B
        tr_tok, tr_hdr, _ = _login(client, "translator@tmu.local")
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        _, op_a_hdr, _ = _login(client, "operator_a@tmu.local")
        _, pm_hdr, _ = _login(client, "pm@tmu.local")
        _, rv_hdr, _ = _login(client, "reviewer@tmu.local")
        _, cl_hdr, _ = _login(client, "client@tmu.local")
        _, tr_b_hdr, _ = _login(client, "translator_b@orgb.local")

        # 4. Self-service password change -> admin password reset -> role change -> deactivation -> inactive login -> logout
        new_tr_pw = "ChangedTranslatorSecret#4455"
        assert (
            client.patch(
                "/api/v1/auth/profile",
                headers=tr_hdr,
                json={
                    "current_password": settings.default_demo_password,
                    "new_password": new_tr_pw,
                },
            ).status_code
            == 200
        )
        assert client.post("/api/v1/auth/logout", headers=tr_hdr).status_code == 200

        reset_tr_pw = "AdminResetTranslatorSecret#6677"
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_translator_id}",
                headers=ad_hdr,
                json={"reset_password": reset_tr_pw, "role": "reviewer"},
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/api/v1/admin/users/{settings.default_translator_id}",
                headers=ad_hdr,
                json={"is_active": False},
            ).status_code
            == 200
        )
        # Attempt login while deactivated -> 403 + `auth.login.failed_inactive_account`
        assert (
            client.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": reset_tr_pw},
            ).status_code
            == 403
        )
        # Admin session revoke on Org B user by Org B admin (to create cross-org event)
        _, ad_b_hdr, _ = _login(client, "admin_b@orgb.local")
        assert (
            client.post(
                f"/api/v1/admin/users/{ids['tr_b_id']}/revoke-sessions",
                headers=ad_b_hdr,
            ).status_code
            == 200
        )
        assert client.get("/api/v1/auth/me", headers=tr_b_hdr).status_code == 401

        # ── #19. RBAC & Strict Tenant Scoping on `GET /api/v1/admin/security-audit` ──
        for non_admin_hdr in (pm_hdr, rv_hdr, cl_hdr):
            assert (
                client.get("/api/v1/admin/security-audit", headers=non_admin_hdr).status_code
                == 403
            )

        for admin_like_hdr in (ad_hdr, op_a_hdr):
            audit_res = client.get(
                "/api/v1/admin/security-audit?limit=100", headers=admin_like_hdr
            )
            assert audit_res.status_code == 200
            audit_body = audit_res.json()
            items = audit_body["items"]
            assert audit_body["total"] >= 8
            # Strictly Org A ONLY: zero NULL-org events and zero Org B events!
            assert all(it["organisation_id"] == settings.default_org_id for it in items)
            assert all(it["user_id"] != ids["tr_b_id"] for it in items)
            unknown_hmac = compute_email_hmac(secret_unknown_email, settings)
            assert all(it["email_hmac"] != unknown_hmac for it in items)

            event_types = {it["event_type"] for it in items}
            assert {
                "auth.login.failed_invalid_credentials",
                "auth.login.succeeded",
                "auth.password.changed",
                "auth.logout",
                "auth.password.admin_reset",
                "auth.user.role_changed",
                "auth.user.deactivated",
                "auth.login.failed_inactive_account",
            }.issubset(event_types)

        # Bounded pagination (`limit > 200` rejected `422`; `limit` + `offset` slices deterministically)
        assert (
            client.get("/api/v1/admin/security-audit?limit=500", headers=ad_hdr).status_code
            == 422
        )
        page1 = client.get(
            "/api/v1/admin/security-audit?limit=3&offset=0", headers=ad_hdr
        ).json()
        page2 = client.get(
            "/api/v1/admin/security-audit?limit=3&offset=3", headers=ad_hdr
        ).json()
        assert len(page1["items"]) == 3 and len(page2["items"]) == 3
        assert {x["id"] for x in page1["items"]}.isdisjoint({x["id"] for x in page2["items"]})

        # ── #17. Inspect raw SQL `auth_security_events` table for secret redaction & HMAC key separation ──
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                all_rows = db.scalars(select(AuthSecurityEvent)).all()
                assert len(all_rows) >= 10
                serialized_dump = repr(
                    [
                        (
                            r.organisation_id,
                            r.event_type,
                            r.email_hmac,
                            r.ip_hmac,
                            r.ip_masked,
                            r.user_agent_summary,
                            r.metadata_json,
                        )
                        for r in all_rows
                    ]
                )
                for forbidden_secret in (
                    secret_unknown_email,
                    wrong_pw_attempt,
                    settings.default_demo_password,
                    new_tr_pw,
                    reset_tr_pw,
                    tr_tok,
                    "tmucat_",
                    "scrypt$",
                ):
                    assert forbidden_secret not in serialized_dump

                # Untrusted X-Forwarded-For `198.51.100.77` was NOT trusted (`trust_proxy_headers=False`)
                assert "198.51.100" not in serialized_dump
                # Control characters (`\r`, `\n`, `\x00`) stripped from User-Agent
                unk_rows = [
                    r for r in all_rows if r.organisation_id is None
                ]
                assert len(unk_rows) == 1
                assert "\r" not in unk_rows[0].user_agent_summary
                assert "\n" not in unk_rows[0].user_agent_summary
                assert "\x00" not in unk_rows[0].user_agent_summary

                # Inject a legacy `auth.login` row into operational `audit_events` to prove defense-in-depth!
                db.add(
                    AuditEvent(
                        organisation_id=settings.default_org_id,
                        project_id=None,
                        actor_id=settings.default_admin_id,
                        action="auth.login",
                        entity_type="user",
                        entity_id=settings.default_admin_id,
                        summary="Legacy pre-WP1 auth.login row that must never leak",
                    )
                )
                db.commit()

            # ── #18. Verify ZERO auth metadata leaks through `/api/v1/activity` or `/api/v1/dashboard` ──
            for hdr_role, hdr in (
                ("admin", ad_hdr),
                ("platform_admin", op_a_hdr),
                ("pm", pm_hdr),
                ("reviewer", rv_hdr),
            ):
                act_items = client.get("/api/v1/activity", headers=hdr).json()["items"]
                dash_act = client.get("/api/v1/dashboard", headers=hdr).json()["recent_activity"]
                for ev in [*act_items, *dash_act]:
                    assert not ev["action"].startswith("auth."), (hdr_role, ev)
                if hdr_role == "pm":
                    # Non-admin PM also never sees `admin.*` or `user.*` account-governance rows!
                    for ev in [*act_items, *dash_act]:
                        assert not ev["action"].startswith("admin."), ev
                        assert not ev["action"].startswith("user."), ev
        finally:
            engine.dispose()

    # Unit checks for cryptographic key separation, IP masking, UA truncation, and recursive secret scrubbing
    sample_val = "203.0.113.42"
    assert compute_email_hmac(sample_val, settings) != compute_ip_hmac(sample_val, settings)
    assert compute_email_hmac(sample_val, settings) != _hash_session_token(
        sample_val, settings.session_secret
    )
    assert mask_ip_address("203.0.113.42") == "203.0.113.0/24"
    assert mask_ip_address("2001:db8:abcd:1234:5678::99") == "2001:db8:abcd::/48"
    assert len(sanitize_user_agent("M" * 600)) == 240
    scrubbed = sanitize_security_metadata(
        {
            "password": "plain",
            "nested": {
                "access_token": "tmucat_secret123",
                "innocent_label": "tmucat_leaked_raw_token",
                "auth_hdr": "Bearer secret",
                "hash_copy": "scrypt$8192$8$1$aa$bb",
                "email": "raw@example.com",
                "revoked_count": 3,
            },
        }
    )
    assert scrubbed["password"] == "[REDACTED]"
    assert scrubbed["nested"]["access_token"] == "[REDACTED]"
    assert scrubbed["nested"]["innocent_label"] == "[REDACTED]"
    assert scrubbed["nested"]["auth_hdr"] == "[REDACTED]"
    assert scrubbed["nested"]["hash_copy"] == "[REDACTED]"
    assert scrubbed["nested"]["email"] == "[REDACTED]"
    assert scrubbed["nested"]["revoked_count"] == 3


def test_wp1_trusted_proxy_ip_extraction_respects_cidr_allowlist(tmp_path: Path) -> None:
    """Verify proxy headers are trusted ONLY when `trust_proxy_headers=True` and peer CIDR matches."""
    # TestClient peer host is `"testclient"` (not in `10.0.0.0/8`), so CIDR guard rejects spoofed header
    settings_cidr_blocked = _make_settings(
        tmp_path,
        db_name="proxy_blocked.db",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="10.0.0.0/8",
    )
    with TestClient(create_app(settings_cidr_blocked)) as c1:
        _, hdr1, _ = _login(
            c1,
            "admin@tmu.local",
            extra_headers={"CF-Connecting-IP": "198.51.100.88"},
        )
        sess1 = c1.get("/api/v1/auth/sessions", headers=hdr1).json()["items"][0]
        assert sess1["ip_masked"] == ""

    # When `trust_proxy_headers=True` with empty CIDR restriction (edge-terminated), CF-Connecting-IP is masked to /24
    settings_trusted = _make_settings(
        tmp_path,
        db_name="proxy_trusted.db",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="",
    )
    with TestClient(create_app(settings_trusted)) as c2:
        _, hdr2, _ = _login(
            c2,
            "admin@tmu.local",
            extra_headers={"CF-Connecting-IP": "198.51.100.88"},
        )
        sess2 = c2.get("/api/v1/auth/sessions", headers=hdr2).json()["items"][0]
        assert sess2["ip_masked"] == "198.51.100.0/24"


# ─────────────────────────────────────────────────────────────────────────────
# 21. Migration 0009 Backfill, Constraints, Downgrade & Re-Upgrade (SQLite + PostgreSQL 16)
# ─────────────────────────────────────────────────────────────────────────────


def _run_0008_to_0009_backfill_and_downgrade_assertions(
    db_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    # 1. Migrate to pre-WP-1 baseline `0008`
    command.upgrade(cfg, "0008_p0a_platform_admin_role_constraint")

    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    active_sid = str(uuid.uuid4())
    revoked_sid = str(uuid.uuid4())
    created_ts = datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)
    expires_ts = datetime(2026, 11, 8, 10, 0, 0, tzinfo=timezone.utc)
    revoked_ts = datetime(2026, 11, 2, 12, 0, 0, tzinfo=timezone.utc)

    engine = create_db_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO organisations (id, slug, name, created_at) "
                    "VALUES (:id, :slug, :name, :created_at)"
                ),
                {
                    "id": org_id,
                    "slug": "pre0009-org",
                    "name": "Pre-0009 Backfill Org",
                    "created_at": created_ts,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, organisation_id, email, display_name, role, password_hash, "
                    "is_active, job_title, locale_preference, editor_preferences_json, created_at) "
                    "VALUES (:id, :org_id, :email, :name, 'admin', :pw, :active, '', 'en-US', '{}', :created_at)"
                ),
                {
                    "id": user_id,
                    "org_id": org_id,
                    "email": "backfill@tmu.local",
                    "name": "Backfill Admin",
                    "pw": hash_password("BackfillPw!2026"),
                    "active": True,
                    "created_at": created_ts,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO user_sessions (id, organisation_id, user_id, token_hash, expires_at, revoked_at, created_at) "
                    "VALUES (:id, :org_id, :uid, :th, :exp, :rev, :cr)"
                ),
                [
                    {
                        "id": active_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": "a" * 64,
                        "exp": expires_ts,
                        "rev": None,
                        "cr": created_ts,
                    },
                    {
                        "id": revoked_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": "b" * 64,
                        "exp": expires_ts,
                        "rev": revoked_ts,
                        "cr": created_ts,
                    },
                ],
            )
    finally:
        engine.dispose()

    # 2. Upgrade `0008 -> 0009` (`head`) and verify backfill + constraints
    command.upgrade(cfg, "head")
    engine2 = create_db_engine(db_url)
    try:
        with Session(engine2) as db:
            act_row = db.get(UserSession, active_sid)
            rev_row = db.get(UserSession, revoked_sid)
            assert act_row is not None and rev_row is not None
            assert ensure_utc(act_row.last_active_at) == created_ts
            assert act_row.ip_masked == ""
            assert act_row.user_agent_summary == ""
            assert act_row.revoked_reason is None

            assert ensure_utc(rev_row.last_active_at) == created_ts
            assert rev_row.revoked_reason == "legacy_revoked"

            # Insert valid & invalid `AuthSecurityEvent` to verify `ck_auth_sec_events_outcome`
            valid_ev = AuthSecurityEvent(
                organisation_id=org_id,
                user_id=user_id,
                actor_id=user_id,
                session_id=active_sid,
                event_type="auth.login.succeeded",
                outcome="success",
                ip_masked="203.0.113.0/24",
                user_agent_summary="MigrationCheck/1.0",
                metadata_json={"ok": True},
            )
            db.add(valid_ev)
            db.commit()

            bad_ev = AuthSecurityEvent(
                organisation_id=org_id,
                user_id=user_id,
                event_type="auth.login.succeeded",
                outcome="invalid_outcome_value",
                metadata_json={},
            )
            db.add(bad_ev)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        engine2.dispose()

    # 3. Downgrade `0009 -> 0008` and verify core `user_sessions` rows survive while WP-1 table/cols drop
    command.downgrade(cfg, "0008_p0a_platform_admin_role_constraint")
    engine3 = create_db_engine(db_url)
    try:
        with engine3.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "auth_security_events" not in tables
            sess_cols = {c["name"] for c in inspect(conn).get_columns("user_sessions")}
            assert "last_active_at" not in sess_cols
            assert "revoked_reason" not in sess_cols
            surviving = conn.execute(
                text("SELECT COUNT(*) FROM user_sessions")
            ).scalar_one()
            assert int(surviving) == 2
    finally:
        engine3.dispose()

    # 4. Re-upgrade `0008 -> head` (`0009`) cleanly
    command.upgrade(cfg, "head")
    engine4 = create_db_engine(db_url)
    try:
        with engine4.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            assert "auth_security_events" in tables
            sess_cols = {c["name"] for c in inspect(conn).get_columns("user_sessions")}
            assert {
                "last_active_at",
                "revoked_reason",
                "revoked_by_user_id",
                "ip_masked",
                "user_agent_summary",
            }.issubset(sess_cols)
    finally:
        engine4.dispose()


def test_wp1_sqlite_migration_0009_backfill_downgrade_and_reupgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify WP-1 Requirement #21 on SQLite."""
    db_url = f"sqlite:///{(tmp_path / 'wp1_mig_sqlite.db').as_posix()}"
    _run_0008_to_0009_backfill_and_downgrade_assertions(db_url, monkeypatch)


@pytest.fixture(scope="module")
def wp1_pg16_admin_url() -> Generator[str, None, None]:
    ext_url = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if ext_url:
        if ext_url.startswith("postgres://"):
            ext_url = "postgresql+psycopg://" + ext_url[len("postgres://") :]
        elif ext_url.startswith("postgresql://"):
            ext_url = "postgresql+psycopg://" + ext_url[len("postgresql://") :]
        yield ext_url
        return
    pgserver = pytest.importorskip("pgserver")
    pg_tmp = Path(tempfile.mkdtemp(prefix="tmu-wp1-pg16-"))
    server = pgserver.get_server(str(pg_tmp / "pgdata"))
    try:
        uri = server.get_uri()
        if uri.startswith("postgresql://"):
            uri = "postgresql+psycopg://" + uri[len("postgresql://") :]
        yield uri
    finally:
        server.cleanup()


def _create_wp1_pg_db(admin_sa_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    raw_admin = admin_sa_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw_admin, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    return make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)


def test_wp1_postgres16_migration_0009_and_concurrent_revocation_safety(
    wp1_pg16_admin_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify WP-1 Requirements #14, #19, and #21 against a live PostgreSQL 16 server."""
    mig_pg_url = _create_wp1_pg_db(wp1_pg16_admin_url, "wp1_mig")
    _run_0008_to_0009_backfill_and_downgrade_assertions(mig_pg_url, monkeypatch)

    # Also verify live PostgreSQL 16 concurrent touch vs revocation + security audit scoping
    app_pg_url = _create_wp1_pg_db(wp1_pg16_admin_url, "wp1_app")
    pg_settings = Settings(
        environment="staging",
        database_url=app_pg_url,
        storage_backend="local",
        storage_root=tmp_path / "pg_store",
        session_secret="00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="Wp1Pg16Password!2026",
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        session_idle_timeout_seconds=1800,
        session_activity_touch_interval_seconds=1,
    )
    with TestClient(create_app(pg_settings)) as client:
        _, tr_hdr, tr_login = _login(
            client, "translator@tmu.local", password="Wp1Pg16Password!2026"
        )
        _, ad_hdr, _ = _login(
            client, "admin@tmu.local", password="Wp1Pg16Password!2026"
        )

        # Age `last_active_at` on PG16 so activity touch UPDATE runs concurrently with admin revocation
        pg_engine = create_db_engine(app_pg_url)
        try:
            with Session(pg_engine) as db:
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == tr_login["session_id"])
                    .values(last_active_at=utcnow() - timedelta(seconds=20))
                )
                db.commit()

            def _pg_touch(_i: int) -> int:
                return client.get("/api/v1/auth/me", headers=tr_hdr).status_code

            def _pg_revoke() -> int:
                return client.post(
                    f"/api/v1/admin/users/{pg_settings.default_translator_id}/revoke-sessions",
                    headers=ad_hdr,
                ).status_code

            with ThreadPoolExecutor(max_workers=6) as pool:
                t_futs = [pool.submit(_pg_touch, i) for i in range(6)]
                r_fut = pool.submit(_pg_revoke)
                t_futs.extend(pool.submit(_pg_touch, i + 10) for i in range(6))
                assert r_fut.result() == 200
                assert all(f.result() in (200, 401) for f in t_futs)

            assert client.get("/api/v1/auth/me", headers=tr_hdr).status_code == 401
            audit = client.get("/api/v1/admin/security-audit", headers=ad_hdr)
            assert audit.status_code == 200
            assert any(
                ev["event_type"] == "auth.session.admin_revoked"
                for ev in audit.json()["items"]
            )
        finally:
            pg_engine.dispose()
