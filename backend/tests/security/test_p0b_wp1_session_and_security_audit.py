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

from collections.abc import Generator, Mapping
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
from sqlalchemy import create_engine, event, func, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import DEFAULT_DEV_DEMO_PASSWORD, Settings
from app.db.models import (
    AuditEvent,
    AuthSecurityEvent,
    Organisation,
    Project,
    QaFinding,
    Segment,
    SegmentRevision,
    SegmentTrackedChange,
    SourceFileVersion,
    Term,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.db.session import create_db_engine
from app.domain.diagnostics import CatDomainError
from app.main import create_app
from app.security.auth import (
    _hash_session_token,
    ensure_sqlite_immediate_write_tx,
    hash_password,
    resolve_actor,
    revalidate_live_actor,
    revoke_user_sessions,
    touch_session_activity_if_due,
)
from app.services.document_service import pretranslate_document_from_tm
from app.services.review_service import decide_tracked_change, restore_segment_revision
import app.services.security_audit_service as security_audit_mod
from app.services.security_audit_service import (
    ClientRequestMetadata,
    _is_trusted_proxy_peer,
    compute_email_hmac,
    compute_ip_hmac,
    mask_ip_address,
    record_auth_security_event,
    sanitize_security_metadata,
    sanitize_user_agent,
)
from app.services.segment_service import find_and_replace_in_document
from app.services.term_service import quick_add_term_to_project
from app.services.tm_service import create_manual_tm_entry, update_manual_tm_entry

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

        # ── #7A. Self-service profile password change revokes ALL sessions INCLUDING current session (WP-3 WP3-F02) ──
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
        assert prof_res.json()["reauthentication_required"] is True
        assert prof_res.json()["session_revoked"] is True
        # Both the performing session (`tr_s1`) AND sibling session (`tr_s2`) are immediately 401!
        assert client.get("/api/v1/auth/me", headers=tr_s1).status_code == 401
        assert client.get("/api/v1/auth/me", headers=tr_s2).status_code == 401

        _, tr_s_reauth, _ = _login(client, "translator@tmu.local", password=pw_1)
        tr_hist = client.get(
            "/api/v1/auth/sessions?include_inactive=true", headers=tr_s_reauth
        ).json()["items"]
        by_id = {s["id"]: s for s in tr_hist}
        assert by_id[tr_l2["session_id"]]["revoked_reason"] == "password_changed"
        assert by_id[tr_l1["session_id"]]["revoked_reason"] == "password_changed"

        # ── #8. Administrator password reset revokes ALL active sessions of target user ──
        _, tr_s3, tr_l3 = _login(client, "translator@tmu.local", password=pw_1)
        pw_2 = "AdminResetPw#2026B"
        reset_res = client.patch(
            f"/api/v1/admin/users/{settings.default_translator_id}",
            headers=ad_hdr,
            json={"reset_password": pw_2},
        )
        assert reset_res.status_code == 200
        assert client.get("/api/v1/auth/me", headers=tr_s_reauth).status_code == 401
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
        # Re-authenticate after all-session revocation (`WP3-F02`) to exercise logout audit event
        _, tr_hdr_after_pw, _ = _login(client, "translator@tmu.local", password=new_tr_pw)
        assert client.post("/api/v1/auth/logout", headers=tr_hdr_after_pw).status_code == 200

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
        # Attempt login while deactivated -> uniform 401 (WP-2 enumeration resistance) + `auth.login.failed_inactive_account`
        deact_login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": reset_tr_pw},
        )
        assert deact_login_res.status_code == 401
        assert deact_login_res.json()["message"] == "Invalid email address or password."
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
    settings_cidr = _make_settings(
        tmp_path,
        db_name="proxy_blocked.db",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="10.0.0.0/8, 2001:db8:abcd::/48",
    )
    app_cidr = create_app(settings_cidr)

    # 1. Non-IP / untrusted peer (`testclient` and `192.0.2.55` outside `10.0.0.0/8`) cannot spoof CF-Connecting-IP
    with TestClient(app_cidr) as c1:
        _, hdr1, _ = _login(
            c1,
            "admin@tmu.local",
            extra_headers={"CF-Connecting-IP": "198.51.100.88"},
        )
        sess1 = c1.get("/api/v1/auth/sessions", headers=hdr1).json()["items"][0]
        assert sess1["ip_masked"] == ""

    with TestClient(app_cidr, client=("192.0.2.55", 50000)) as c_untrusted:
        _, hdr_u, _ = _login(
            c_untrusted,
            "admin@tmu.local",
            extra_headers={
                "CF-Connecting-IP": "198.51.100.88",
                "X-Forwarded-For": "198.51.100.88",
                "X-Real-IP": "198.51.100.88",
            },
        )
        sess_u = c_untrusted.get("/api/v1/auth/sessions", headers=hdr_u).json()["items"][0]
        # Spoofed headers ignored; untrusted peer's own IPv4 /24 recorded instead
        assert sess_u["ip_masked"] == "192.0.2.0/24"

    # 2. Verified proxy peer inside `10.0.0.0/8` -> forwarded client IP is masked to /24
    with TestClient(app_cidr, client=("10.12.34.56", 50000)) as c_trusted:
        _, hdr2, _ = _login(
            c_trusted,
            "admin@tmu.local",
            extra_headers={"CF-Connecting-IP": "198.51.100.88"},
        )
        sess2 = c_trusted.get("/api/v1/auth/sessions", headers=hdr2).json()["items"][0]
        assert sess2["ip_masked"] == "198.51.100.0/24"


# ─────────────────────────────────────────────────────────────────────────────
# 21. Migration 0009 Backfill (Option B), Constraints, Downgrade & Re-Upgrade (SQLite + PG16)
# ─────────────────────────────────────────────────────────────────────────────


def _run_0008_to_0009_backfill_and_downgrade_assertions(
    db_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", db_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    # 1. Migrate to pre-WP-1 baseline `0008`
    command.upgrade(cfg, "0008_p0a_platform_admin_role_constraint")

    mig_secret = "f02_mig_secret_0123456789abcdef0123456789abcdef0123456789abcdef"
    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    old_valid_sid = str(uuid.uuid4())
    old_valid_raw_tok = "tmucat_pre0009_old_valid_session_token"
    recent_valid_sid = str(uuid.uuid4())
    recent_valid_raw_tok = "tmucat_pre0009_recent_valid_session_token"
    revoked_sid = str(uuid.uuid4())
    revoked_raw_tok = "tmucat_pre0009_revoked_session_token"
    expired_sid = str(uuid.uuid4())
    expired_raw_tok = "tmucat_pre0009_expired_session_token"

    now_ref = utcnow()
    # Old but unrevoked & unexpired: created 72h ago (>12h idle window!), expires in +96h
    old_valid_created = now_ref - timedelta(hours=72)
    old_valid_expires = now_ref + timedelta(hours=96)
    # Recently created valid: created 10m ago, expires in +167h
    recent_created = now_ref - timedelta(minutes=10)
    recent_expires = now_ref + timedelta(hours=167)
    # Revoked session: created 48h ago, revoked 24h ago, expires in +120h
    revoked_created = now_ref - timedelta(hours=48)
    revoked_at_ts = now_ref - timedelta(hours=24)
    revoked_expires = now_ref + timedelta(hours=120)
    # Already-expired unrevoked session: created 200h ago, expired 32h ago
    expired_created = now_ref - timedelta(hours=200)
    expired_expires = now_ref - timedelta(hours=32)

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
                    "created_at": old_valid_created,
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
                    "created_at": old_valid_created,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO user_sessions (id, organisation_id, user_id, token_hash, expires_at, revoked_at, created_at) "
                    "VALUES (:id, :org_id, :uid, :th, :exp, :rev, :cr)"
                ),
                [
                    {
                        "id": old_valid_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": _hash_session_token(old_valid_raw_tok, mig_secret),
                        "exp": old_valid_expires,
                        "rev": None,
                        "cr": old_valid_created,
                    },
                    {
                        "id": recent_valid_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": _hash_session_token(recent_valid_raw_tok, mig_secret),
                        "exp": recent_expires,
                        "rev": None,
                        "cr": recent_created,
                    },
                    {
                        "id": revoked_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": _hash_session_token(revoked_raw_tok, mig_secret),
                        "exp": revoked_expires,
                        "rev": revoked_at_ts,
                        "cr": revoked_created,
                    },
                    {
                        "id": expired_sid,
                        "org_id": org_id,
                        "uid": user_id,
                        "th": _hash_session_token(expired_raw_tok, mig_secret),
                        "exp": expired_expires,
                        "rev": None,
                        "cr": expired_created,
                    },
                ],
            )
    finally:
        engine.dispose()

    # 2. Upgrade `0008 -> 0009` (`head`) and verify Option B backfill + constraints
    before_upgrade = utcnow() - timedelta(seconds=2)
    command.upgrade(cfg, "head")
    after_upgrade = utcnow() + timedelta(seconds=2)

    engine2 = create_db_engine(db_url)
    try:
        with Session(engine2) as db:
            old_row = db.get(UserSession, old_valid_sid)
            rec_row = db.get(UserSession, recent_valid_sid)
            rev_row = db.get(UserSession, revoked_sid)
            exp_row = db.get(UserSession, expired_sid)
            assert old_row and rec_row and rev_row and exp_row

            # Option B: unrevoked & unexpired rows get `migration_ts` without extending `expires_at`
            old_last = ensure_utc(old_row.last_active_at)
            rec_last = ensure_utc(rec_row.last_active_at)
            assert old_last is not None and rec_last is not None
            assert before_upgrade <= old_last <= after_upgrade
            assert before_upgrade <= rec_last <= after_upgrade
            assert old_last == rec_last  # Deterministic single migration timestamp
            assert ensure_utc(old_row.expires_at) == old_valid_expires
            assert ensure_utc(rec_row.expires_at) == recent_expires
            assert old_row.revoked_at is None and old_row.revoked_reason is None
            assert old_row.ip_masked == "" and old_row.user_agent_summary == ""

            # Revoked session preserves historical `created_at` and is NOT reactivated
            assert ensure_utc(rev_row.last_active_at) == revoked_created
            assert ensure_utc(rev_row.revoked_at) == revoked_at_ts
            assert ensure_utc(rev_row.expires_at) == revoked_expires
            assert rev_row.revoked_reason == "legacy_revoked"

            # Already-expired session preserves historical `created_at` and stays expired
            assert ensure_utc(exp_row.last_active_at) == expired_created
            assert ensure_utc(exp_row.expires_at) == expired_expires
            assert exp_row.revoked_at is None

            # Insert valid & invalid `AuthSecurityEvent` to verify `ck_auth_sec_events_outcome`
            valid_ev = AuthSecurityEvent(
                organisation_id=org_id,
                user_id=user_id,
                actor_id=user_id,
                session_id=old_valid_sid,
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

    # Verify live HTTP behavior after Option B upgrade:
    # - 72h-old valid session continues working (`200 OK`, not logged out!)
    # - recent valid session continues working (`200 OK`)
    # - revoked and expired sessions fail (`401`)
    # - new post-migration sessions still enforce idle timeout strictly (`401` once idle)
    mig_app_settings = Settings(
        environment="staging",
        database_url=db_url,
        storage_backend="local",
        storage_root=tmp_path / f"mig_store_{uuid.uuid4().hex[:6]}",
        session_secret=mig_secret,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="BackfillBootstrap!2026",
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        session_idle_timeout_seconds=12 * 3600,
        session_activity_touch_interval_seconds=300,
    )
    with TestClient(create_app(mig_app_settings)) as mig_client:
        assert (
            mig_client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {old_valid_raw_tok}"},
            ).status_code
            == 200
        )
        assert (
            mig_client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {recent_valid_raw_tok}"},
            ).status_code
            == 200
        )
        assert (
            mig_client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {revoked_raw_tok}"},
            ).status_code
            == 401
        )
        assert (
            mig_client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {expired_raw_tok}"},
            ).status_code
            == 401
        )

        # Post-migration idle timeout remains strictly enforced on newly created sessions
        _, post_hdr, post_login = _login(
            mig_client, "backfill@tmu.local", password="BackfillPw!2026"
        )
        eng_idle = create_db_engine(db_url)
        try:
            with Session(eng_idle) as db_idle:
                db_idle.execute(
                    update(UserSession)
                    .where(UserSession.id == post_login["session_id"])
                    .values(last_active_at=utcnow() - timedelta(hours=13))
                )
                db_idle.commit()
        finally:
            eng_idle.dispose()
        assert mig_client.get("/api/v1/auth/me", headers=post_hdr).status_code == 401

    # 3. Repeated Downgrade -> Re-Upgrade -> Downgrade -> Re-Upgrade (`0009 <-> 0008`)
    for _cycle in range(2):
        command.downgrade(cfg, "0008_p0a_platform_admin_role_constraint")
        engine_down = create_db_engine(db_url)
        try:
            with engine_down.connect() as conn:
                tables = set(inspect(conn).get_table_names())
                assert "auth_security_events" not in tables
                sess_cols = {c["name"] for c in inspect(conn).get_columns("user_sessions")}
                assert "last_active_at" not in sess_cols
                assert "revoked_reason" not in sess_cols
                surviving = conn.execute(
                    text("SELECT COUNT(*) FROM user_sessions WHERE user_id = :uid"),
                    {"uid": user_id},
                ).scalar_one()
                assert int(surviving) == 5
        finally:
            engine_down.dispose()

        reup_before = utcnow() - timedelta(seconds=2)
        command.upgrade(cfg, "head")
        reup_after = utcnow() + timedelta(seconds=2)
        engine_up = create_db_engine(db_url)
        try:
            with Session(engine_up) as db_up:
                tables = set(inspect(engine_up).get_table_names())
                assert "auth_security_events" in tables
                sess_cols = {c["name"] for c in inspect(engine_up).get_columns("user_sessions")}
                assert {
                    "last_active_at",
                    "revoked_reason",
                    "revoked_by_user_id",
                    "ip_masked",
                    "user_agent_summary",
                }.issubset(sess_cols)
                re_old = db_up.get(UserSession, old_valid_sid)
                re_rev = db_up.get(UserSession, revoked_sid)
                re_exp = db_up.get(UserSession, expired_sid)
                assert re_old and re_rev and re_exp
                assert reup_before <= ensure_utc(re_old.last_active_at) <= reup_after
                assert ensure_utc(re_old.expires_at) == old_valid_expires
                assert ensure_utc(re_rev.last_active_at) == revoked_created
                assert re_rev.revoked_reason == "legacy_revoked"
                assert ensure_utc(re_exp.last_active_at) == expired_created
        finally:
            engine_up.dispose()


def test_wp1_sqlite_migration_0009_backfill_downgrade_and_reupgrade(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify WP-1 Requirement #21 & WP1-F02 Option B on SQLite."""
    db_url = f"sqlite:///{(tmp_path / 'wp1_mig_sqlite.db').as_posix()}"
    _run_0008_to_0009_backfill_and_downgrade_assertions(db_url, tmp_path, monkeypatch)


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
    _run_0008_to_0009_backfill_and_downgrade_assertions(mig_pg_url, tmp_path, monkeypatch)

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


# ─────────────────────────────────────────────────────────────────────────────
# Focused Security Remediation Suite (WP1-F01 through WP1-F05)
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_f01_session_inventory_sql_filtering_not_obscured_by_240_inactive_rows(
    tmp_path: Path,
) -> None:
    """WP1-F01: >200 newer revoked/expired/idle-expired rows must never hide older active sessions."""
    settings = _make_settings(tmp_path, db_name="wp1_f01_inventory.db")
    app = create_app(settings)

    with TestClient(app) as client:
        seeded = _seed_second_org_and_platform_admins(settings)
        _, tr_hdr_current, tr_login_current = _login(client, "translator@tmu.local")
        _, tr_hdr_older_a, tr_login_older_a = _login(client, "translator@tmu.local")
        _, tr_hdr_older_b, tr_login_older_b = _login(client, "translator@tmu.local")
        _, pm_hdr, _ = _login(client, "pm@tmu.local")
        _, org_b_hdr, _ = _login(client, "translator_b@orgb.local")
        assert pm_hdr and org_b_hdr and seeded

        now = utcnow()
        older_a_id = tr_login_older_a["session_id"]
        older_b_id = tr_login_older_b["session_id"]
        current_id = tr_login_current["session_id"]

        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                # Backdate the two older active sessions (4h and 6h ago — still active inside 12h idle window)
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == older_a_id)
                    .values(
                        created_at=now - timedelta(hours=5),
                        last_active_at=now - timedelta(hours=4),
                    )
                )
                db.execute(
                    update(UserSession)
                    .where(UserSession.id == older_b_id)
                    .values(
                        created_at=now - timedelta(hours=7),
                        last_active_at=now - timedelta(hours=6),
                    )
                )

                # Insert 240 NEWER inactive sessions (120 revoked, 60 absolute-expired, 60 idle-expired)
                # whose `last_active_at` timestamps are more recent than `older_a` / `older_b`
                bulk_inactive: list[UserSession] = []
                for i in range(120):
                    bulk_inactive.append(
                        UserSession(
                            id=str(uuid.uuid4()),
                            organisation_id=settings.default_org_id,
                            user_id=settings.default_translator_id,
                            token_hash=f"rev_{i:04d}_" + ("1" * 55),
                            created_at=now - timedelta(minutes=30),
                            last_active_at=now - timedelta(seconds=30 + i),
                            expires_at=now + timedelta(hours=100),
                            revoked_at=now - timedelta(seconds=10),
                            revoked_reason="user_logout",
                        )
                    )
                for i in range(60):
                    bulk_inactive.append(
                        UserSession(
                            id=str(uuid.uuid4()),
                            organisation_id=settings.default_org_id,
                            user_id=settings.default_translator_id,
                            token_hash=f"exp_{i:04d}_" + ("2" * 55),
                            created_at=now - timedelta(days=8),
                            last_active_at=now - timedelta(minutes=2, seconds=i),
                            expires_at=now - timedelta(seconds=5 + i),
                            revoked_at=None,
                        )
                    )
                for i in range(60):
                    bulk_inactive.append(
                        UserSession(
                            id=str(uuid.uuid4()),
                            organisation_id=settings.default_org_id,
                            user_id=settings.default_translator_id,
                            token_hash=f"idl_{i:04d}_" + ("3" * 55),
                            created_at=now - timedelta(hours=20),
                            last_active_at=now - timedelta(hours=13, seconds=i),
                            expires_at=now + timedelta(hours=100),
                            revoked_at=None,
                        )
                    )
                db.add_all(bulk_inactive)
                db.commit()
        finally:
            engine.dispose()

        # Default `include_inactive=false` must return all 3 active sessions in descending activity order
        res = client.get("/api/v1/auth/sessions", headers=tr_hdr_current)
        assert res.status_code == 200
        body = res.json()
        assert body["current_session_id"] == current_id
        assert body["idle_timeout_seconds"] == settings.session_idle_timeout_seconds
        returned_ids = [item["id"] for item in body["items"]]
        assert returned_ids == [current_id, older_a_id, older_b_id]
        assert all(item["status"] == "active" for item in body["items"])
        assert all(
            item["user_id"] == settings.default_translator_id
            and item["organisation_id"] == settings.default_org_id
            for item in body["items"]
        )

        # Verify SQL pagination (`limit` + `offset`) over active sessions
        p1 = client.get("/api/v1/auth/sessions?limit=2&offset=0", headers=tr_hdr_current).json()
        p2 = client.get("/api/v1/auth/sessions?limit=2&offset=2", headers=tr_hdr_current).json()
        assert [x["id"] for x in p1["items"]] == [current_id, older_a_id]
        assert [x["id"] for x in p2["items"]] == [older_b_id]

        # Verify `include_inactive=true` pagination remains bounded and ordered
        inc1 = client.get(
            "/api/v1/auth/sessions?include_inactive=true&limit=50&offset=0",
            headers=tr_hdr_current,
        ).json()
        inc2 = client.get(
            "/api/v1/auth/sessions?include_inactive=true&limit=50&offset=50",
            headers=tr_hdr_current,
        ).json()
        assert len(inc1["items"]) == 50
        assert len(inc2["items"]) == 50
        assert set(x["id"] for x in inc1["items"]).isdisjoint(x["id"] for x in inc2["items"])
        assert tr_hdr_older_a and tr_hdr_older_b


def test_wp1_f03_inflight_actor_revalidation_and_dirty_session_touch_safety(
    tmp_path: Path,
    wp1_pg16_admin_url: str,
) -> None:
    """WP1-F03: Stale actors fail sensitive writes after revocation/deactivation/role-change,
    activity touches never commit unrelated ORM objects, and P0-A delivery/tenant boundaries hold.
    """
    pg_url = _create_wp1_pg_db(wp1_pg16_admin_url, "wp1_f03")
    for dialect_label, db_url in (
        ("sqlite", f"sqlite:///{(tmp_path / 'wp1_f03.db').as_posix()}"),
        ("postgresql", pg_url),
    ):
        settings = Settings(
            environment="staging",
            database_url=db_url,
            storage_backend="local",
            storage_root=tmp_path / f"f03_store_{dialect_label}",
            session_secret="f03_secret_0123456789abcdef0123456789abcdef0123456789abcdef0123",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="Wp1F03Password!2026",
            cors_origins="https://tmu-cat-staging-frontend.pages.dev",
            session_idle_timeout_seconds=3600,
            session_activity_touch_interval_seconds=5,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            tr_tok, tr_hdr, tr_login = _login(
                client, "translator@tmu.local", password="Wp1F03Password!2026"
            )
            pm_tok, pm_hdr, pm_login = _login(
                client, "pm@tmu.local", password="Wp1F03Password!2026"
            )
            ad_tok, ad_hdr, _ = _login(
                client, "admin@tmu.local", password="Wp1F03Password!2026"
            )
            assert ad_tok and tr_hdr and pm_hdr

            engine = create_db_engine(db_url)
            try:
                # 1. Shared-session ORM safety (`5.8`): stage an uncommitted Project on `s_dirty`
                #    (both unflushed AND pre-flushed), trigger a due `resolve_actor` activity touch,
                #    then `rollback()` -> uncommitted Project MUST NOT be committed in either case!
                for pre_flush in (False, True):
                    with Session(engine) as prep:
                        prep.execute(
                            update(UserSession)
                            .where(UserSession.id == tr_login["session_id"])
                            .values(last_active_at=utcnow() - timedelta(seconds=60))
                        )
                        prep.commit()

                    dirty_proj_id = str(uuid.uuid4())
                    with Session(engine) as s_dirty:
                        s_dirty.add(
                            Project(
                                id=dirty_proj_id,
                                organisation_id=settings.default_org_id,
                                name=f"Uncommitted Staged Project pre_flush={pre_flush}",
                                source_locale="en-US",
                                target_locale="fa-AF",
                            )
                        )
                        if pre_flush:
                            s_dirty.flush()
                        actor_from_dirty = resolve_actor(
                            s_dirty,
                            settings,
                            authorization_header=f"Bearer {tr_tok}",
                        )
                        assert actor_from_dirty.session_id == tr_login["session_id"]
                        s_dirty.rollback()

                    with Session(engine) as verify_db:
                        assert verify_db.get(Project, dirty_proj_id) is None

                # 2. Request authenticated BEFORE concurrent session revocation -> sensitive write rejected (`401`)
                with Session(engine) as req_a:
                    stale_tr_actor = resolve_actor(
                        req_a,
                        settings,
                        authorization_header=f"Bearer {tr_tok}",
                    )
                    # Concurrent admin revokes translator's sessions in separate transaction
                    rev_res = client.post(
                        f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
                        headers=ad_hdr,
                    )
                    assert rev_res.status_code == 200

                    with pytest.raises(CatDomainError) as exc_rev:
                        revalidate_live_actor(req_a, stale_tr_actor, settings)
                    assert exc_rev.value.http_status == 401

                # 3. Request authenticated BEFORE concurrent role demotion (`pm -> translator`) -> sensitive write rejected (`403`)
                with Session(engine) as req_role:
                    stale_pm_actor = resolve_actor(
                        req_role,
                        settings,
                        authorization_header=f"Bearer {pm_tok}",
                    )
                    # Concurrent DB role change (even if session row were still present)
                    with Session(engine) as role_tx:
                        role_tx.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(role="translator")
                        )
                        role_tx.commit()

                    with pytest.raises(CatDomainError) as exc_role:
                        revalidate_live_actor(req_role, stale_pm_actor, settings)
                    assert exc_role.value.http_status == 403
                    assert pm_login["session_id"]

                    # Restore PM role for next check
                    with Session(engine) as restore_tx:
                        restore_tx.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(role="pm")
                        )
                        restore_tx.commit()

                # 4. Request authenticated BEFORE concurrent account deactivation -> sensitive write rejected (`403`)
                pm_tok2, _, _ = _login(
                    client, "pm@tmu.local", password="Wp1F03Password!2026"
                )
                with Session(engine) as req_deact:
                    stale_pm_actor2 = resolve_actor(
                        req_deact,
                        settings,
                        authorization_header=f"Bearer {pm_tok2}",
                    )
                    deact_res = client.patch(
                        f"/api/v1/admin/users/{settings.default_pm_id}",
                        json={"is_active": False},
                        headers=ad_hdr,
                    )
                    assert deact_res.status_code == 200

                    with pytest.raises(CatDomainError) as exc_deact:
                        revalidate_live_actor(req_deact, stale_pm_actor2, settings)
                    assert exc_deact.value.http_status == 403

                # 5. Route-level end-to-end verification via dependency override simulating an actor
                #    resolved milliseconds before concurrent deactivation/revocation on sensitive writes
                app.dependency_overrides.clear()
                # Re-activate PM and issue fresh session, then revoke right after actor snapshot is built
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_pm_id}",
                        json={"is_active": True},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                pm_tok3, pm_hdr3, _ = _login(
                    client, "pm@tmu.local", password="Wp1F03Password!2026"
                )
                with Session(engine) as snap_db:
                    frozen_pm = resolve_actor(
                        snap_db,
                        settings,
                        authorization_header=f"Bearer {pm_tok3}",
                    )

                # Revoke PM's session while `frozen_pm` is already constructed
                assert (
                    client.post(
                        f"/api/v1/admin/users/{settings.default_pm_id}/revoke-sessions",
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )

                # Inject `frozen_pm` directly into route handlers via FastAPI `get_actor` override
                # to prove sensitive write handlers reject stale `ActorContext` (`401`)!
                get_actor_dep = next(
                    dep.call
                    for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects"
                    for dep in getattr(route, "dependant", ()).dependencies
                    if getattr(dep.call, "__name__", "") == "get_actor"
                )
                app.dependency_overrides[get_actor_dep] = lambda: frozen_pm
                try:
                    # Sensitive profile write blocked (`401`)
                    prof_res = client.patch(
                        "/api/v1/auth/profile",
                        json={"display_name": "Should Not Commit"},
                        headers=pm_hdr3,
                    )
                    assert prof_res.status_code == 401
                    # Sensitive project creation blocked (`401`)
                    proj_res = client.post(
                        "/api/v1/projects",
                        json={
                            "name": "Stale Actor Project",
                            "source_locale": "en-US",
                            "target_locale": "fa-AF",
                        },
                        headers=pm_hdr3,
                    )
                    assert proj_res.status_code == 401
                finally:
                    app.dependency_overrides.clear()

                # Verify PM's display_name did NOT change in DB
                with Session(engine) as check_db:
                    pm_row = check_db.get(User, settings.default_pm_id)
                    assert pm_row is not None and pm_row.display_name != "Should Not Commit"
            finally:
                engine.dispose()


def test_wp1_f04_trusted_proxy_cidr_startup_and_runtime_validation(
    tmp_path: Path,
) -> None:
    """WP1-F04: Validate IPv4/IPv6 CIDRs, reject malformed/empty hardened configs, preserve origin token."""
    # 1. Safe default (`trust_proxy_headers=False`, `trusted_proxy_cidrs=""`) passes in staging/production
    safe_default = _make_settings(
        tmp_path,
        db_name="f04_default.db",
        trust_proxy_headers=False,
        trusted_proxy_cidrs="",
    )
    safe_default.validate_deployment_security()
    assert safe_default.parsed_trusted_proxy_networks() == ()
    assert _is_trusted_proxy_peer("10.0.0.1", safe_default) is False

    # 2. Malformed CIDRs & invalid values rejected at startup in ALL environments (even when trust_proxy_headers=False)
    malformed_samples = [
        "10.0.0.0/33",
        "2001:db8::/129",
        "not-a-cidr",
        "10.0.0.0/8, ",
        ",10.0.0.0/8",
        "10.0.0.0/8,,192.168.0.0/16",
        "fe80::1%eth0/64",
        "https://10.0.0.1/24",
        "999.999.999.999/24",
    ]
    for bad_cidr in malformed_samples:
        for env_name in ("standalone", "staging", "production"):
            bad_settings = Settings(
                environment=env_name,
                database_url=f"sqlite:///{(tmp_path / 'f04_bad.db').as_posix()}",
                session_secret="a" * 64,
                default_demo_password="ValidPassword!2026",
                require_authenticated_session=True,
                allow_dev_actor_header=False,
                cors_origins="https://cat.example.org",
                trust_proxy_headers=False,
                trusted_proxy_cidrs=bad_cidr,
            )
            with pytest.raises(ValueError, match="TMU_CAT_TRUSTED_PROXY_CIDRS"):
                bad_settings.validate_deployment_security()

    # 3. `trust_proxy_headers=True` with empty `trusted_proxy_cidrs` fails startup in staging/production/vercel-production
    for hardened_env in ("staging", "production", "vercel-production"):
        empty_hardened = Settings(
            environment=hardened_env,
            database_url=f"sqlite:///{(tmp_path / 'f04_empty.db').as_posix()}",
            session_secret="b" * 64,
            default_demo_password="ValidPassword!2026",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            cors_origins="https://cat.example.org",
            trust_proxy_headers=True,
            trusted_proxy_cidrs="",
        )
        with pytest.raises(ValueError, match="TMU_CAT_TRUST_PROXY_HEADERS=true"):
            empty_hardened.validate_deployment_security()

    # And in standalone mode, empty `trusted_proxy_cidrs` still fails closed at runtime (`False`)
    standalone_empty = Settings(
        environment="standalone",
        database_url=f"sqlite:///{(tmp_path / 'f04_standalone.db').as_posix()}",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="",
    )
    assert _is_trusted_proxy_peer("127.0.0.1", standalone_empty) is False
    assert _is_trusted_proxy_peer("10.0.0.5", standalone_empty) is False

    # 4. Valid IPv4 + IPv6 CIDRs + Origin Shared Token boundary preserved
    dual_settings = Settings(
        environment="production",
        database_url=f"sqlite:///{(tmp_path / 'f04_dual.db').as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "f04_dual_store",
        session_secret="c" * 64,
        security_audit_hmac_secret="d" * 64,
        default_demo_password="ValidPassword!2026",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        cors_origins="https://cat.example.org",
        origin_shared_token="edge_origin_lock_secret_token_123456",
        trust_proxy_headers=True,
        trusted_proxy_cidrs="10.40.0.0/16, 2001:db8:cafe::/48",
    )
    app_dual = create_app(dual_settings)

    # Without `X-TMU-Origin-Token`, origin lock rejects API traffic (`403`) while `/api/v1/health` stays open
    with TestClient(app_dual, client=("10.40.1.9", 50000)) as c_no_origin:
        assert c_no_origin.get("/api/v1/health").status_code == 200
        blocked = c_no_origin.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": "ValidPassword!2026"},
        )
        assert blocked.status_code == 403
        assert blocked.json()["error_code"] == "ORIGIN_TOKEN_REJECTED"

    # Trusted IPv6 proxy peer (`2001:db8:cafe::77`) forwarding IPv6 client via `X-Forwarded-For`
    with TestClient(app_dual, client=("2001:db8:cafe::77", 50000)) as c_v6_trusted:
        _, hdr_v6, _ = _login(
            c_v6_trusted,
            "admin@tmu.local",
            password="ValidPassword!2026",
            extra_headers={
                "X-TMU-Origin-Token": "edge_origin_lock_secret_token_123456",
                "X-Forwarded-For": "2001:db8:9999:1234::abcd, 2001:db8:cafe::77",
            },
        )
        sess_v6 = c_v6_trusted.get(
            "/api/v1/auth/sessions",
            headers={**hdr_v6, "X-TMU-Origin-Token": "edge_origin_lock_secret_token_123456"},
        ).json()["items"][0]
        assert sess_v6["ip_masked"] == "2001:db8:9999::/48"

    # Untrusted IPv6 peer (`2001:db8:dead::9`) cannot spoof forwarded headers
    with TestClient(app_dual, client=("2001:db8:dead::9", 50000)) as c_v6_untrusted:
        _, hdr_v6_u, _ = _login(
            c_v6_untrusted,
            "admin@tmu.local",
            password="ValidPassword!2026",
            extra_headers={
                "X-TMU-Origin-Token": "edge_origin_lock_secret_token_123456",
                "CF-Connecting-IP": "198.51.100.44",
                "X-Forwarded-For": "198.51.100.44",
            },
        )
        sess_v6_u = c_v6_untrusted.get(
            "/api/v1/auth/sessions",
            headers={**hdr_v6_u, "X-TMU-Origin-Token": "edge_origin_lock_secret_token_123456"},
        ).json()["items"][0]
        assert sess_v6_u["ip_masked"] == "2001:db8:dead::/48"


def test_wp1_f05_adversarial_security_metadata_sanitization(tmp_path: Path) -> None:
    """WP1-F05: Scrub emails, JWTs, Bearer/Basic, hashes, cookies, MFA/reset secrets, bytes,
    exceptions, plural/camelCase keys, and custom objects while preserving useful metadata.
    """

    class LeakySecretObject:
        def __str__(self) -> str:
            raise AssertionError("sanitize_security_metadata must NEVER call __str__ on unknown objects")

        def __repr__(self) -> str:
            raise AssertionError("sanitize_security_metadata must NEVER call __repr__ on unknown objects")

    jwt_sample = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyLTEyMyIsImVtYWlsIjoiYWxpY2VAZXhhbXBsZS5jb20ifQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    jws_two_part = "eyJhbGciOiJub25lIn0.eyJzdWIiOiJhZG1pbiJ9."
    argon_hash = "$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$RdescudvJCsgt3ub+b+dWRWJTmaaJObG"
    bcrypt_hash = "$2b$12$KIXQ1f9t0y5k8X6v5p9eOeW9uN7xZ1q2w3e4r5t6y7u8i9o0p1q2w"
    exc_with_secrets = RuntimeError(
        f"Auth failed for victim.user+tag@sub.example.co.uk via postgresql://dbadmin:Sup3rS3cret!@db.internal:5432/cat "
        f"with Authorization: Bearer secret_bearer_999 and reset_token=rst_live_888 and jwt={jwt_sample}"
    )

    adversarial_input: dict[str, object] = {
        # Legitimate non-sensitive audit fields MUST remain useful and intact
        "revoked_count": 4,
        "revoked_sessions_count": 2,
        "previous_role": "pm",
        "new_role": "reviewer",
        "target_session_id": "00000000-0000-4000-8000-000000000999",
        "preserved_session_id": "00000000-0000-4000-8000-000000000888",
        "reason": "target_is_platform_admin",
        "newly_revoked": True,
        # Singular, plural, and camelCase sensitive field names
        "passwords": ["pw1", "pw2"],
        "newPassword": "MyNewPassword!2026",
        "accessTokens": ["tok_a", "tok_b"],
        "clientSecrets": {"primary": "sec_1"},
        "setCookies": "session=xyz; HttpOnly",
        "authorizationHeaders": "Bearer hidden",
        "resetTokens": ["rst_123"],
        "mfaSecrets": "JBSWY3DPEHPK3PXP",
        "recoveryCodes": ["rec-1111-2222", "rec-3333-4444"],
        "targetEmails": ["alice@example.org", "bob@example.org"],
        # Free-form strings under benign key names containing embedded credentials/emails/JWTs
        "note": (
            f"Admin reported compromise of secops@tenant.example.org using token {jwt_sample} "
            f"and unsigned {jws_two_part} plus tmucat_raw_session_secret_abc"
        ),
        "header_dump": "Cookie: sid=secretcookie123; Path=/ | Basic dXNlcjpwYXNz",
        "inline_kv": (
            f"url=https://cat.example.org/reset?reset_token=rst_secret_777&api_key=ak_live_555 "
            f"otp=otpauth://totp/TMU:op@example.org?secret=JBSWY3DPEHPK3PXP&issuer=TMU "
            f"hashes={argon_hash} {bcrypt_hash}"
        ),
        # Nested dicts, arrays/sets, bytes, exceptions, and arbitrary objects
        "raw_bytes": b"\x00\x01super_secret_key_material",
        "exception_obj": exc_with_secrets,
        "custom_obj": LeakySecretObject(),
        "nested_array": [
            "plain_safe_status",
            "contact leak@hidden.org immediately",
            f"embedded bearer SecretTokenXYZ and {jwt_sample}",
            {"deep_secret_list": ["password=InlinePw999!", b"secret_bytes"]},
        ],
        "deep_1": {
            "deep_2": {
                "deep_3": {
                    "deep_4_exceeds_limit": {"secret": "never_reached"},
                }
            }
        },
    }

    sanitized = sanitize_security_metadata(adversarial_input)
    serialized_dump = str(sanitized)

    # 1. Verify zero raw secrets, hashes, tokens, JWTs, cookies, or emails survived anywhere
    forbidden_fragments = [
        "MyNewPassword!2026",
        "tok_a",
        "sec_1",
        "HttpOnly",
        "rst_123",
        "JBSWY3DPEHPK3PXP",
        "rec-1111-2222",
        "alice@example.org",
        "bob@example.org",
        "secops@tenant.example.org",
        "victim.user+tag@sub.example.co.uk",
        "leak@hidden.org",
        "op@example.org",
        "eyJhbGci",
        "tmucat_raw_session_secret_abc",
        "secretcookie123",
        "dXNlcjpwYXNz",
        "rst_secret_777",
        "ak_live_555",
        "otpauth://",
        "$argon2id$",
        "$2b$12$",
        "Sup3rS3cret!",
        "secret_bearer_999",
        "rst_live_888",
        "SecretTokenXYZ",
        "InlinePw999!",
        "super_secret_key_material",
        "never_reached",
    ]
    for frag in forbidden_fragments:
        assert frag not in serialized_dump, f"Sensitive fragment leaked in metadata: {frag}"

    # 2. Verify specific redaction markers & depth bounds
    assert sanitized["passwords"] == "[REDACTED]"
    assert sanitized["newPassword"] == "[REDACTED]"
    assert sanitized["accessTokens"] == "[REDACTED]"
    assert sanitized["clientSecrets"] == "[REDACTED]"
    assert sanitized["setCookies"] == "[REDACTED]"
    assert sanitized["authorizationHeaders"] == "[REDACTED]"
    assert sanitized["resetTokens"] == "[REDACTED]"
    assert sanitized["mfaSecrets"] == "[REDACTED]"
    assert sanitized["recoveryCodes"] == "[REDACTED]"
    assert sanitized["targetEmails"] == "[REDACTED]"
    assert sanitized["raw_bytes"] == "[REDACTED_BYTES]"
    assert sanitized["custom_obj"] == "[REDACTED_OBJECT:LeakySecretObject]"
    assert str(sanitized["exception_obj"]).startswith("RuntimeError:")
    assert "postgresql://[REDACTED]@db.internal:5432/cat" in str(sanitized["exception_obj"])
    assert (
        sanitized["deep_1"]["deep_2"]["deep_3"]["deep_4_exceeds_limit"]
        == "[MAX_DEPTH_EXCEEDED]"
    )

    # 3. Verify legitimate non-sensitive audit metadata remains completely intact
    assert sanitized["revoked_count"] == 4
    assert sanitized["revoked_sessions_count"] == 2
    assert sanitized["previous_role"] == "pm"
    assert sanitized["new_role"] == "reviewer"
    assert sanitized["target_session_id"] == "00000000-0000-4000-8000-000000000999"
    assert sanitized["preserved_session_id"] == "00000000-0000-4000-8000-000000000888"
    assert sanitized["reason"] == "target_is_platform_admin"
    assert sanitized["newly_revoked"] is True
    assert sanitized["nested_array"][0] == "plain_safe_status"

    # 4. Verify end-to-end admin session revocation `reason` note scrubs embedded emails & JWTs in DB
    settings = _make_settings(tmp_path, db_name="f05_e2e.db")
    with TestClient(create_app(settings)) as client:
        _, ad_hdr, _ = _login(client, "admin@tmu.local")
        rev = client.post(
            f"/api/v1/admin/users/{settings.default_translator_id}/revoke-sessions",
            json={"reason": f"Compromise reported by cert@agency.org with {jwt_sample}"},
            headers=ad_hdr,
        )
        assert rev.status_code == 200
        audit_items = client.get("/api/v1/admin/security-audit", headers=ad_hdr).json()["items"]
        admin_rev_ev = next(
            ev for ev in audit_items if ev["event_type"] == "auth.session.admin_revoked"
        )
        note_stored = admin_rev_ev["metadata"]["note"]
        assert "cert@agency.org" not in note_stored
        assert "eyJhbGci" not in note_stored
        assert "Compromise reported by [REDACTED]" in note_stored


# ─────────────────────────────────────────────────────────────────────────────
# Targeted Follow-Up Remediation Tests: Reviewer Governance (WP1-F03) &
# Zero-__str__/__repr__ Exception Sanitization (WP1-F05)
# ─────────────────────────────────────────────────────────────────────────────


def test_wp1_f03_reviewer_governance_mutations_revalidation_locks_and_dirty_rollback(
    tmp_path: Path,
    wp1_pg16_admin_url: str,
) -> None:
    """Verify WP1-F03 across SQLite and live PostgreSQL 16 for reviewer-governance mutations:
    `perform_segment_review_action`, `restore_prior_segment_revision`, tracked-change decisions,
    `return_for_correction` comments, and QA overrides — including revoked/deactivated/demoted/
    stale-identity-map/cross-org rejections, unchanged segment/revision state, zero accidental
    commit of unrelated pending ORM state, and PostgreSQL FOR SHARE + FOR UPDATE locks.
    """
    pg_url = _create_wp1_pg_db(wp1_pg16_admin_url, "wp1_f03_revgov")
    for dialect_label, db_url in (
        ("sqlite", f"sqlite:///{(tmp_path / 'wp1_f03_revgov.db').as_posix()}"),
        ("postgresql", pg_url),
    ):
        settings = Settings(
            environment="staging",
            database_url=db_url,
            storage_backend="local",
            storage_root=tmp_path / f"f03_revgov_store_{dialect_label}",
            session_secret="f03_revgov_secret_0123456789abcdef0123456789abcdef0123456789ab",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="Wp1RevGovPassword!2026",
            cors_origins="https://tmu-cat-staging-frontend.pages.dev",
            session_idle_timeout_seconds=3600,
            session_activity_touch_interval_seconds=300,
        )
        app = create_app(settings)

        with TestClient(app) as client:
            seeded = _seed_second_org_and_platform_admins(settings)
            engine = create_db_engine(db_url)
            try:
                # Seed an active Reviewer in Org B as well for cross-org reviewer boundary testing
                with Session(engine) as seed_db:
                    rev_b = User(
                        id="00000000-0000-4000-8000-000000000095",
                        organisation_id=seeded["org_b_id"],
                        email="reviewer_b@orgb.local",
                        display_name="Reviewer Org B",
                        role="reviewer",
                        is_active=True,
                        password_hash=hash_password("Wp1RevGovPassword!2026"),
                    )
                    unassigned_rev_a = User(
                        id="00000000-0000-4000-8000-000000000096",
                        organisation_id=settings.default_org_id,
                        email="unassigned_rev@tmu.local",
                        display_name="Unassigned Reviewer A",
                        role="reviewer",
                        is_active=True,
                        password_hash=hash_password("Wp1RevGovPassword!2026"),
                    )
                    seed_db.add_all([rev_b, unassigned_rev_a])
                    seed_db.commit()

                _, ad_hdr, _ = _login(
                    client, "admin@tmu.local", password="Wp1RevGovPassword!2026"
                )
                _, pm_hdr, _ = _login(
                    client, "pm@tmu.local", password="Wp1RevGovPassword!2026"
                )
                _, tr_hdr, _ = _login(
                    client, "translator@tmu.local", password="Wp1RevGovPassword!2026"
                )
                rev_tok, rev_hdr, rev_login = _login(
                    client, "reviewer@tmu.local", password="Wp1RevGovPassword!2026"
                )
                _, unrev_hdr, _ = _login(
                    client, "unassigned_rev@tmu.local", password="Wp1RevGovPassword!2026"
                )
                _, rev_b_hdr, _ = _login(
                    client, "reviewer_b@orgb.local", password="Wp1RevGovPassword!2026"
                )

                # Create project, upload DOCX, assign Translator + Reviewer, translate & submit to review
                proj = client.post(
                    "/api/v1/projects",
                    json={
                        "name": f"Reviewer Governance Project ({dialect_label})",
                        "source_locale": "en-US",
                        "target_locale": "fa-AF",
                    },
                    headers=pm_hdr,
                )
                assert proj.status_code == 201
                proj_id = proj.json()["id"]

                up = client.post(
                    f"/api/v1/projects/{proj_id}/documents",
                    files={
                        "file": (
                            "gov.docx",
                            _make_docx("Governance", ["First sentence.", "Second sentence."]),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                    headers=pm_hdr,
                )
                assert up.status_code == 201
                doc_id = up.json()["id"]

                assign = client.patch(
                    f"/api/v1/documents/{doc_id}",
                    json={
                        "assigned_translator_id": settings.default_translator_id,
                        "assigned_reviewer_id": settings.default_reviewer_id,
                        "workflow_status": "in_translation",
                    },
                    headers=pm_hdr,
                )
                assert assign.status_code == 200

                segs = client.get(
                    f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr
                ).json()["items"]
                seg_id = segs[0]["id"]
                seg2_id = segs[1]["id"]

                # Translator creates r1 and r2 on segment 1, and confirms all remaining segments
                r1 = client.put(
                    f"/api/v1/segments/{seg_id}/target",
                    json={
                        "target_text": "جمله نخست نسخه اول.",
                        "status": "confirmed",
                        "based_on_revision_no": 0,
                        "idempotency_key": f"tr-r1-{dialect_label}",
                    },
                    headers=tr_hdr,
                )
                assert r1.status_code == 200
                r2 = client.put(
                    f"/api/v1/segments/{seg_id}/target",
                    json={
                        "target_text": "جمله نخست نسخه دوم.",
                        "status": "confirmed",
                        "based_on_revision_no": 1,
                        "idempotency_key": f"tr-r2-{dialect_label}",
                    },
                    headers=tr_hdr,
                )
                assert r2.status_code == 200
                for idx_rem, rem_seg in enumerate(segs[1:], start=2):
                    assert (
                        client.put(
                            f"/api/v1/segments/{rem_seg['id']}/target",
                            json={
                                "target_text": f"جمله تایید شده شماره {idx_rem}.",
                                "status": "confirmed",
                                "based_on_revision_no": 0,
                                "idempotency_key": f"tr-seg{idx_rem}-r1-{dialect_label}",
                            },
                            headers=tr_hdr,
                        ).status_code
                        == 200
                    )

                assert (
                    client.post(
                        f"/api/v1/documents/{doc_id}/workflow",
                        json={"target_workflow_status": "in_review"},
                        headers=tr_hdr,
                    ).status_code
                    == 200
                )

                # ── A. Valid reviewer performs authorized actions + revalidated display_name attribution ──
                # Update reviewer's live display_name in DB after `rev_tok` login to verify revalidated
                # actor attributes are used in audit records rather than stale ActorContext fields!
                with Session(engine) as snap_db:
                    stale_display_actor = resolve_actor(
                        snap_db,
                        settings,
                        authorization_header=f"Bearer {rev_tok}",
                    )
                    assert stale_display_actor.display_name != "Live Revalidated Reviewer"
                with Session(engine) as name_tx:
                    name_tx.execute(
                        update(User)
                        .where(User.id == settings.default_reviewer_id)
                        .values(display_name="Live Revalidated Reviewer")
                    )
                    name_tx.commit()

                get_actor_dep = next(
                    dep.call
                    for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects"
                    for dep in getattr(route, "dependant", ()).dependencies
                    if getattr(dep.call, "__name__", "") == "get_actor"
                )
                get_db_dep = next(
                    dep.call
                    for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects"
                    for dep in getattr(route, "dependant", ()).dependencies
                    if getattr(dep.call, "__name__", "") == "get_db"
                )

                app.dependency_overrides[get_actor_dep] = lambda: stale_display_actor
                try:
                    ok_approve = client.post(
                        f"/api/v1/segments/{seg_id}/review-action",
                        json={"action": "approve", "note": "Verified accurate"},
                        headers=rev_hdr,
                    )
                    assert ok_approve.status_code == 200
                    assert ok_approve.json()["status"] == "reviewed"
                    assert ok_approve.json()["current_revision_no"] == 3

                    ok_restore = client.post(
                        f"/api/v1/segments/{seg_id}/revisions/1/restore",
                        json={
                            "based_on_revision_no": 3,
                            "reason": "Prefer r1 phrasing",
                            "idempotency_key": f"rev-restore-ok-{dialect_label}",
                        },
                        headers=rev_hdr,
                    )
                    assert ok_restore.status_code == 200
                    assert ok_restore.json()["restored_from_revision_no"] == 1
                    assert ok_restore.json()["segment"]["current_revision_no"] == 4
                    assert ok_restore.json()["segment"]["target_text"] == "جمله نخست نسخه اول."
                finally:
                    app.dependency_overrides.clear()

                # Verify audit summaries used the LIVE revalidated display_name ("Live Revalidated Reviewer")
                with Session(engine) as aud_db:
                    rev_audits = aud_db.scalars(
                        select(AuditEvent)
                        .where(
                            AuditEvent.entity_id == seg_id,
                            AuditEvent.action.in_(("segment.review_approve", "segment.revision_restored")),
                        )
                        .order_by(AuditEvent.created_at.asc())
                    ).all()
                    assert len(rev_audits) == 2
                    assert all("Live Revalidated Reviewer" in a.summary for a in rev_audits)
                    assert all(a.actor_id == settings.default_reviewer_id for a in rev_audits)

                # Also verify assigned translator RBAC/SoD (`403`) & unassigned same-org reviewer SFV isolation (`404`)
                assert (
                    client.post(
                        f"/api/v1/segments/{seg_id}/review-action",
                        json={"action": "approve"},
                        headers=tr_hdr,
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        f"/api/v1/segments/{seg_id}/review-action",
                        json={"action": "approve"},
                        headers=unrev_hdr,
                    ).status_code
                    == 404
                )
                # Propose tracked change on seg2 so we can test tracked-change decision revalidation too
                tc_prop = client.post(
                    f"/api/v1/segments/{seg2_id}/tracked-changes",
                    json={
                        "target_text": "جمله دوم بازنگری شده.",
                        "based_on_revision_no": 1,
                        "idempotency_key": f"tc-prop-{dialect_label}",
                    },
                    headers=rev_hdr,
                )
                assert tc_prop.status_code == 200
                seg2_rev_after_tc = tc_prop.json()["segment"]["current_revision_no"]
                tc_list = client.get(
                    f"/api/v1/segments/{seg2_id}/tracked-changes", headers=rev_hdr
                ).json()["items"]
                assert len(tc_list) >= 1
                tc_id = tc_list[0]["id"]

                # Create an overridable QA warning on seg2 (or inspect QA override route revalidation)
                with Session(engine) as qa_seed_db:
                    qa_row = QaFinding(
                        id=str(uuid.uuid4()),
                        document_id=doc_id,
                        segment_id=seg2_id,
                        revision_no=seg2_rev_after_tc,
                        rule_id="length.ratio_warning",
                        severity="warning",
                        scope="segment",
                        can_override=True,
                        overridden=False,
                        message="Length warning",
                        details_json={},
                    )
                    qa_seed_db.add(qa_row)
                    qa_seed_db.commit()
                    qa_finding_id = qa_row.id

                # Helper to snapshot segment 1 + segment 2 + audit counts before rejected attempts
                def _snapshot_state() -> dict[str, object]:
                    with Session(engine) as sdb:
                        s1 = sdb.get(Segment, seg_id)
                        s2 = sdb.get(Segment, seg2_id)
                        qf = sdb.get(QaFinding, qa_finding_id)
                        tc_row = sdb.get(SegmentTrackedChange, tc_id)
                        rev_cnt_1 = sdb.scalar(
                            select(func.count(SegmentRevision.id)).where(
                                SegmentRevision.segment_id == seg_id
                            )
                        )
                        rev_cnt_2 = sdb.scalar(
                            select(func.count(SegmentRevision.id)).where(
                                SegmentRevision.segment_id == seg2_id
                            )
                        )
                        aud_cnt = sdb.scalar(
                            select(func.count(AuditEvent.id)).where(
                                AuditEvent.project_id == proj_id
                            )
                        )
                        assert s1 and s2 and qf and tc_row
                        return {
                            "s1_status": s1.status,
                            "s1_rev": s1.current_revision_no,
                            "s1_text": s1.current_target_text,
                            "s2_status": s2.status,
                            "s2_rev": s2.current_revision_no,
                            "qf_overridden": qf.overridden,
                            "tc_status": tc_row.status,
                            "rev_cnt_1": int(rev_cnt_1 or 0),
                            "rev_cnt_2": int(rev_cnt_2 or 0),
                            "aud_cnt": int(aud_cnt or 0),
                        }

                baseline_snap = _snapshot_state()

                # Helper to verify rejection ALSO never commits unrelated pending ORM state
                # (testing BOTH `pre_flush=False` and `pre_flush=True` on shared `Session`!)
                def _assert_rejected_with_dirty_orm_rollback(
                    frozen_actor_obj: object,
                    expected_status: int,
                ) -> None:
                    for pre_flush in (False, True):
                        for endpoint_kind in ("review_action", "restore_revision"):
                            dirty_proj_id = str(uuid.uuid4())
                            shared_sess = Session(engine)
                            try:
                                shared_sess.add(
                                    Project(
                                        id=dirty_proj_id,
                                        organisation_id=settings.default_org_id,
                                        name=f"Dirty {endpoint_kind} flush={pre_flush}",
                                        source_locale="en-US",
                                        target_locale="fa-AF",
                                    )
                                )
                                if pre_flush:
                                    shared_sess.flush()

                                def _override_db() -> Generator[Session, None, None]:
                                    yield shared_sess

                                app.dependency_overrides[get_actor_dep] = lambda: frozen_actor_obj
                                app.dependency_overrides[get_db_dep] = _override_db
                                if endpoint_kind == "review_action":
                                    resp = client.post(
                                        f"/api/v1/segments/{seg_id}/review-action",
                                        json={"action": "lock", "note": "Should reject"},
                                        headers=rev_hdr,
                                    )
                                else:
                                    resp = client.post(
                                        f"/api/v1/segments/{seg_id}/revisions/2/restore",
                                        json={
                                            "based_on_revision_no": 4,
                                            "reason": "Should reject",
                                        },
                                        headers=rev_hdr,
                                    )
                                assert resp.status_code == expected_status
                                shared_sess.rollback()
                            finally:
                                app.dependency_overrides.clear()
                                shared_sess.close()

                            with Session(engine) as vdb:
                                assert vdb.get(Project, dirty_proj_id) is None
                            assert _snapshot_state() == baseline_snap

                # ── B. Cross-organization reviewer (`404`) + dirty-ORM rollback safety ──
                with Session(engine) as orgb_snap_db:
                    org_b_actor = resolve_actor(
                        orgb_snap_db,
                        settings,
                        authorization_header=rev_b_hdr["Authorization"],
                    )
                assert (
                    client.post(
                        f"/api/v1/segments/{seg_id}/review-action",
                        json={"action": "approve"},
                        headers=rev_b_hdr,
                    ).status_code
                    == 404
                )
                assert (
                    client.post(
                        f"/api/v1/segments/{seg_id}/revisions/2/restore",
                        json={"based_on_revision_no": 4, "reason": "Cross-org attempt"},
                        headers=rev_b_hdr,
                    ).status_code
                    == 404
                )
                assert (
                    client.post(
                        f"/api/v1/tracked-changes/{tc_id}/decision",
                        json={"decision": "accept", "based_on_revision_no": seg2_rev_after_tc},
                        headers=rev_b_hdr,
                    ).status_code
                    == 404
                )
                _assert_rejected_with_dirty_orm_rollback(org_b_actor, 404)

                # Capture a fresh valid `ActorContext` snapshot for Reviewer A BEFORE concurrent mutations
                with Session(engine) as snap2_db:
                    frozen_rev_actor = resolve_actor(
                        snap2_db,
                        settings,
                        authorization_header=f"Bearer {rev_tok}",
                    )
                    assert frozen_rev_actor.role == "reviewer"
                    assert frozen_rev_actor.session_id == rev_login["session_id"]

                # ── C. Concurrent session revocation (`401`) with stale ActorContext & stale ORM cache ──
                assert (
                    client.post(
                        f"/api/v1/admin/users/{settings.default_reviewer_id}/revoke-sessions",
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                _assert_rejected_with_dirty_orm_rollback(frozen_rev_actor, 401)

                app.dependency_overrides[get_actor_dep] = lambda: frozen_rev_actor
                try:
                    assert (
                        client.post(
                            f"/api/v1/tracked-changes/{tc_id}/decision",
                            json={"decision": "accept", "based_on_revision_no": seg2_rev_after_tc},
                            headers=rev_hdr,
                        ).status_code
                        == 401
                    )
                    assert (
                        client.post(
                            f"/api/v1/segments/{seg2_id}/tracked-changes/decision-all",
                            json={"decision": "accept", "based_on_revision_no": seg2_rev_after_tc},
                            headers=rev_hdr,
                        ).status_code
                        == 401
                    )
                    assert (
                        client.post(
                            f"/api/v1/segments/{seg_id}/tracked-changes",
                            json={
                                "target_text": "جمله تغییر یافته.",
                                "based_on_revision_no": 4,
                                "idempotency_key": f"stale-tc-{dialect_label}",
                            },
                            headers=rev_hdr,
                        ).status_code
                        == 401
                    )
                    assert (
                        client.post(
                            f"/api/v1/segments/{seg_id}/comments",
                            json={"body": "Return with stale actor", "comment_kind": "return_for_correction"},
                            headers=rev_hdr,
                        ).status_code
                        == 401
                    )
                    assert (
                        client.post(
                            f"/api/v1/qa-findings/{qa_finding_id}/override",
                            json={"reason": "Stale actor override attempt"},
                            headers=rev_hdr,
                        ).status_code
                        == 401
                    )
                finally:
                    app.dependency_overrides.clear()
                assert _snapshot_state() == baseline_snap

                # ── D. Role demotion (`reviewer -> translator` => `403`) + stale ORM identity-map proof ──
                rev_tok2, rev_hdr2, _ = _login(
                    client, "reviewer@tmu.local", password="Wp1RevGovPassword!2026"
                )
                with Session(engine) as cache_db:
                    # Pre-populate `cache_db` identity map with `role == "reviewer"` and active `UserSession`
                    cached_actor = resolve_actor(
                        cache_db,
                        settings,
                        authorization_header=f"Bearer {rev_tok2}",
                    )
                    cached_user_in_map = cache_db.get(User, settings.default_reviewer_id)
                    assert cached_user_in_map is not None and cached_user_in_map.role == "reviewer"

                    # Out-of-band transaction demotes role in DB while `cache_db` still holds stale `User` in memory!
                    with Session(engine) as demote_tx:
                        demote_tx.execute(
                            update(User)
                            .where(User.id == settings.default_reviewer_id)
                            .values(role="translator")
                        )
                        demote_tx.commit()

                    # Direct service calls on `cache_db` MUST bypass stale identity-map `User` via `populate_existing=True`!
                    with pytest.raises(CatDomainError) as exc_demote_restore:
                        restore_segment_revision(
                            cache_db,
                            segment_id=seg_id,
                            target_revision_no=2,
                            based_on_revision_no=4,
                            reason="Stale identity map restore",
                            actor=cached_actor,
                            settings=settings,
                        )
                    assert exc_demote_restore.value.http_status == 403

                    with pytest.raises(CatDomainError) as exc_demote_tc:
                        decide_tracked_change(
                            cache_db,
                            change_id=tc_id,
                            decision="accept",
                            based_on_revision_no=seg2_rev_after_tc,
                            actor=cached_actor,
                            settings=settings,
                        )
                    assert exc_demote_tc.value.http_status == 403

                assert rev_hdr2
                _assert_rejected_with_dirty_orm_rollback(cached_actor, 403)

                # Restore `reviewer` role, then test concurrent deactivation (`is_active=False` => `403`)
                with Session(engine) as restore_role_tx:
                    restore_role_tx.execute(
                        update(User)
                        .where(User.id == settings.default_reviewer_id)
                        .values(role="reviewer")
                    )
                    restore_role_tx.commit()

                # ── E. Account deactivation (`is_active=False` => `403`) + dirty-ORM rollback safety ──
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_reviewer_id}",
                        json={"is_active": False},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                _assert_rejected_with_dirty_orm_rollback(cached_actor, 403)

                # ── F. Reactivate reviewer: verify authorized tracked-change decision, QA override,
                #       return_for_correction comment, and PostgreSQL single-tx FOR SHARE + FOR UPDATE locks ──
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_reviewer_id}",
                        json={"is_active": True},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                rev_tok_live, rev_hdr_live, _ = _login(
                    client, "reviewer@tmu.local", password="Wp1RevGovPassword!2026"
                )
                assert (
                    client.post(
                        f"/api/v1/qa-findings/{qa_finding_id}/override",
                        json={"reason": "Reviewed stylistic length variance"},
                        headers=rev_hdr_live,
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        f"/api/v1/tracked-changes/{tc_id}/decision",
                        json={"decision": "accept", "based_on_revision_no": seg2_rev_after_tc},
                        headers=rev_hdr_live,
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        f"/api/v1/segments/{seg_id}/comments",
                        json={"body": "Please double-check terminology.", "comment_kind": "return_for_correction"},
                        headers=rev_hdr_live,
                    ).status_code
                    in (200, 201)
                )

                if dialect_label == "postgresql":
                    with Session(engine) as lock_sess:
                        pg_actor = resolve_actor(
                            lock_sess,
                            settings,
                            authorization_header=f"Bearer {rev_tok_live}",
                        )
                        reval = revalidate_live_actor(lock_sess, pg_actor, settings)
                        txid_after_reval = lock_sess.scalar(text("SELECT txid_current()"))
                        locked_seg = lock_sess.scalar(
                            select(Segment)
                            .where(Segment.id == seg_id)
                            .execution_options(populate_existing=True)
                            .with_for_update()
                        )
                        txid_after_seg_lock = lock_sess.scalar(text("SELECT txid_current()"))
                        assert locked_seg is not None
                        assert reval.user_id == settings.default_reviewer_id
                        assert txid_after_reval == txid_after_seg_lock
                        locked_rels = set(
                            lock_sess.scalars(
                                text(
                                    "SELECT c.relname FROM pg_locks l "
                                    "JOIN pg_class c ON c.oid = l.relation "
                                    "WHERE l.pid = pg_backend_pid() AND l.granted = true "
                                    "AND l.mode = 'RowShareLock'"
                                )
                            ).all()
                        )
                        assert {"users", "user_sessions", "segments"}.issubset(locked_rels)
                        lock_sess.rollback()
            finally:
                engine.dispose()


def test_wp1_f05_exception_sanitizer_never_invokes_hostile_str_or_repr() -> None:
    """WP1-F05: Prove hostile `__str__`, `__repr__`, `__format__`, `@property def args`,
    and `__getattribute__` on exceptions, primitive subclasses, mappings, and custom objects
    are NEVER called, while normal exceptions retain safe bounded diagnostic metadata.
    """
    call_counters = {
        "raising_str": 0,
        "leaky_str": 0,
        "raising_repr": 0,
        "hostile_prop": 0,
        "hostile_obj": 0,
        "hostile_str_sub": 0,
    }

    # 1. Custom Exception subclass whose `__str__` raises
    class RaisingStrError(Exception):
        def __str__(self) -> str:
            call_counters["raising_str"] += 1
            raise RuntimeError("__str__ must never be invoked")

    # 2. Custom Exception subclass whose `__str__` returns fake password, email, bearer & session token
    class LeakyStrError(Exception):
        def __str__(self) -> str:
            call_counters["leaky_str"] += 1
            return (
                "password=UltraSecretPw!99 email=ceo@secret.example.org "
                "Authorization: Bearer live_bearer_tok_999 session=tmucat_stolen_session_777"
            )

    # 3. Custom Exception with sensitive values nested in attributes & non-string/multi-arg constructor args
    class SensitiveAttrAndArgsError(Exception):
        def __init__(self, *args: object) -> None:
            super().__init__(*args)
            self.password = "AttrPassword!123"
            self.session_token = "tmucat_attr_session_token"
            self.nested_context = {
                "email": "attr.victim@example.org",
                "bearer": "Bearer attr_bearer_secret",
            }

    # 5. Exception whose `__repr__`, `__format__`, `@property def args`, and `__getattribute__` raise
    class HostileDescriptorsError(Exception):
        @property
        def args(self) -> tuple[object, ...]:  # type: ignore[override]
            call_counters["hostile_prop"] += 1
            raise RuntimeError("overridden args property must never be invoked")

        def __getattribute__(self, name: str) -> object:
            call_counters["hostile_prop"] += 1
            raise RuntimeError("__getattribute__ must never be invoked")

        def __str__(self) -> str:
            call_counters["raising_str"] += 1
            raise RuntimeError("__str__ must never be invoked")

        def __repr__(self) -> str:
            call_counters["raising_repr"] += 1
            raise RuntimeError("__repr__ must never be invoked")

        def __format__(self, spec: str) -> str:
            call_counters["raising_repr"] += 1
            raise RuntimeError("__format__ must never be invoked")

    # 6. Arbitrary object & custom `str` / `int` subclasses with hostile `__str__` and `__repr__`
    class HostileArbitraryObject:
        def __str__(self) -> str:
            call_counters["hostile_obj"] += 1
            raise RuntimeError("object __str__ must never be called")

        def __repr__(self) -> str:
            call_counters["hostile_obj"] += 1
            raise RuntimeError("object __repr__ must never be called")

    class HostileStrSubclass(str):
        def __str__(self) -> str:
            call_counters["hostile_str_sub"] += 1
            return "tmucat_from_str_subclass_override"

        def __repr__(self) -> str:
            call_counters["hostile_str_sub"] += 1
            raise RuntimeError("str subclass __repr__ must never be called")

    # 4. Extremely long exception message (50,000 chars + embedded credentials)
    huge_exc = ValueError(
        ("L" * 200)
        + " user=long.leak@example.org token=tmucat_long_secret_123 "
        + ("M" * 50_000)
        + " trailing_secret=ShouldBeBeyondScanWindow"
    )

    pem_key = (
        "-----BEGIN PRIVATE KEY-----\n"
        "MIIEvgIBADANBgkqhkiG9w0BAQEFAASCBKgwggSkAgEAAoIBAQC7secretkeymaterial\n"
        "-----END PRIVATE KEY-----"
    )

    payload: dict[str, object] = {
        "raising_str_exc": RaisingStrError("safe static reason"),
        "raising_str_empty": RaisingStrError(),
        "leaky_str_exc": LeakyStrError("controlled message"),
        "leaky_str_no_args": LeakyStrError(),
        "attr_exc_dict_arg": SensitiveAttrAndArgsError(
            {"password": "DictArgPassword!", "token": "tmucat_dict_arg_tok"}
        ),
        "attr_exc_multi_arg": SensitiveAttrAndArgsError(
            "primary safe message",
            {"password": "SecondArgPassword!", "bearer": "Bearer second_arg_tok"},
        ),
        "hostile_descriptors_exc": HostileDescriptorsError("c-slot message intact"),
        "huge_message_exc": huge_exc,
        "normal_safe_exc": ValueError("Invalid CIDR prefix length"),
        "normal_redacted_exc": RuntimeError(
            "Auth rejected for ops@tenant.example.org using Bearer normal_secret_tok"
        ),
        "hostile_object": HostileArbitraryObject(),
        "hostile_str_subclass": HostileStrSubclass("innocent base"),
        "nested_mix": [
            {
                "exc": LeakyStrError("nested controlled"),
                "raw_buf": bytearray(b"secret_bytearray_payload"),
                "mem_view": memoryview(b"secret_memoryview_payload"),
                "pem_note": f"Uploaded key {pem_key} rejected",
            },
            (HostileArbitraryObject(), RaisingStrError("tuple exc")),
        ],
    }

    out = sanitize_security_metadata(payload)

    # Prove ZERO hostile `__str__`, `__repr__`, `__format__`, `args` property, or `__getattribute__` ran!
    assert call_counters == {
        "raising_str": 0,
        "leaky_str": 0,
        "raising_repr": 0,
        "hostile_prop": 0,
        "hostile_obj": 0,
        "hostile_str_sub": 0,
    }

    # Verify exact controlled representations
    assert out["raising_str_exc"] == "RaisingStrError: safe static reason"
    assert out["raising_str_empty"] == "RaisingStrError"
    assert out["leaky_str_exc"] == "LeakyStrError: controlled message"
    assert out["leaky_str_no_args"] == "LeakyStrError"
    assert out["attr_exc_dict_arg"] == "SensitiveAttrAndArgsError: [REDACTED_EXCEPTION_MESSAGE]"
    assert out["attr_exc_multi_arg"] == "SensitiveAttrAndArgsError: primary safe message"
    assert out["hostile_descriptors_exc"] == "HostileDescriptorsError: c-slot message intact"
    assert out["normal_safe_exc"] == "ValueError: Invalid CIDR prefix length"
    assert out["normal_redacted_exc"] == "RuntimeError: Auth rejected for [REDACTED] using [REDACTED]"
    assert out["hostile_object"] == "[REDACTED_OBJECT:HostileArbitraryObject]"
    assert out["hostile_str_subclass"] == "[REDACTED_OBJECT:HostileStrSubclass]"
    assert isinstance(out["huge_message_exc"], str)
    assert out["huge_message_exc"].startswith("ValueError: ")
    assert len(out["huge_message_exc"]) <= 512

    nested_out = out["nested_mix"]
    assert isinstance(nested_out, list)
    assert nested_out[0]["exc"] == "LeakyStrError: nested controlled"
    assert nested_out[0]["raw_buf"] == "[REDACTED_BYTES]"
    assert nested_out[0]["mem_view"] == "[REDACTED_BYTES]"
    assert "BEGIN PRIVATE KEY" not in nested_out[0]["pem_note"]
    assert "MIIEvgIBADANBgkqhkiG9w0BAQEF" not in nested_out[0]["pem_note"]
    assert nested_out[1] == [
        "[REDACTED_OBJECT:HostileArbitraryObject]",
        "RaisingStrError: tuple exc",
    ]

    dump = repr(out)
    for forbidden in (
        "UltraSecretPw!99",
        "ceo@secret.example.org",
        "live_bearer_tok_999",
        "tmucat_stolen_session_777",
        "AttrPassword!123",
        "tmucat_attr_session_token",
        "attr.victim@example.org",
        "attr_bearer_secret",
        "DictArgPassword!",
        "tmucat_dict_arg_tok",
        "SecondArgPassword!",
        "second_arg_tok",
        "long.leak@example.org",
        "tmucat_long_secret_123",
        "ops@tenant.example.org",
        "normal_secret_tok",
        "tmucat_from_str_subclass_override",
        "secret_bytearray_payload",
        "secret_memoryview_payload",
        "MIIEvgIBADANBgkqhkiG9w0BAQEF",
    ):
        assert forbidden not in dump, f"Leaked secret in sanitized output: {forbidden}"

    # 8. Sanitizer failure itself fails closed without leaking raw exception content
    class ExplodingMapping(Mapping[str, object]):
        def __getitem__(self, key: str) -> object:
            raise RuntimeError("mapping_secret=ExplodingMappingSecret!999")

        def __iter__(self):  # type: ignore[override]
            raise RuntimeError("mapping_secret=ExplodingMappingSecret!999")

        def __len__(self) -> int:
            return 1

    failed_out = sanitize_security_metadata(ExplodingMapping())
    assert failed_out == {"sanitizer_status": "[REDACTED_SANITIZER_ERROR]"}
    assert "ExplodingMappingSecret" not in repr(failed_out)


def test_wp1_f05a_user_agent_sanitization_and_security_audit_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """WP1-F05-A: Verify User-Agent sanitization redacts emails, Bearer/Basic credentials,
    JWTs, tmucat_ tokens, embedded passwords/keys/hashes/MFA URIs, and DSNs while preserving
    legitimate browser/client product tokens, bounding length <= 240, and failing closed
    without storing or logging raw User-Agent values.
    """
    import logging

    caplog.set_level(logging.DEBUG)

    jwt_sample = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiJ1c2VyLTQyIiwicm9sZSI6ImFkbWluIn0."
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )

    cases: list[tuple[str, list[str], list[str]]] = [
        # 1. Embedded email in realistic browser UA
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; contact=sec.lead@corp.example.org) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            ["sec.lead@corp.example.org", "@corp.example.org"],
            ["Mozilla/5.0", "Windows NT 10.0; Win64; x64", "Chrome/131.0.0.0", "Safari/537.36"],
        ),
        # 2. Bearer & Basic credentials + Cookie/Authorization headers
        (
            "VeritasDesktop/2.4.1 (Macintosh; Intel Mac OS X 14_6) "
            "Authorization: Bearer live_secret_bearer_token_991122 "
            "Proxy-Auth: Basic dXNlcjpVbHRyYVNlY3JldFBhc3N3b3JkIQ== "
            "Cookie: sid=cookie_secret_abc123",
            [
                "live_secret_bearer_token_991122",
                "dXNlcjpVbHRyYVNlY3JldFBhc3N3b3JkIQ==",
                "cookie_secret_abc123",
            ],
            ["VeritasDesktop/2.4.1", "Macintosh; Intel Mac OS X 14_6"],
        ),
        # 3. Standalone JWT & tmucat_ session token
        (
            f"Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/132.0 "
            f"trace={jwt_sample} upstream=tmucat_live_session_secret_887766",
            [
                "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
                "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
                "tmucat_live_session_secret_887766",
            ],
            ["Mozilla/5.0", "Firefox/132.0"],
        ),
        # 4. Embedded passwords, inline camelCase secret KVs, password hashes, and otpauth URI
        (
            "VeritasCLI/1.8.0\r\npassword=InlinePass!2026\tclientSecret:MyClientSecret99 "
            "apiKey=sk_prod_554433 hash=scrypt$16384$8$1$saltsalt$deadbeefcafebabe "
            "otpauth://totp/Veritas:ops@example.org?secret=JBSWY3DPEHPK3PXP",
            [
                "InlinePass!2026",
                "MyClientSecret99",
                "sk_prod_554433",
                "deadbeefcafebabe",
                "JBSWY3DPEHPK3PXP",
                "ops@example.org",
                "\r",
                "\n",
                "\t",
            ],
            ["VeritasCLI/1.8.0"],
        ),
        # 5. PostgreSQL & password-only Redis DSN connection strings
        (
            "Mozilla/5.0 Chrome/131.0.0.0 "
            "postgresql+psycopg://veritas_app:PgProdPass!7788@db.internal:5432/veritas "
            "redis://:RedisCacheSecret!4455@cache.internal:6379/0",
            ["PgProdPass!7788", "veritas_app:PgProdPass!7788", "RedisCacheSecret!4455"],
            ["Mozilla/5.0", "Chrome/131.0.0.0"],
        ),
    ]

    for raw_ua, forbidden_tokens, expected_retained in cases:
        cleaned = sanitize_user_agent(raw_ua)
        assert isinstance(cleaned, str)
        assert len(cleaned) <= 240
        for bad in forbidden_tokens:
            assert bad not in cleaned, f"User-Agent leaked {bad!r}: {cleaned!r}"
        for retained in expected_retained:
            assert retained in cleaned, f"User-Agent stripped safe browser token {retained!r}: {cleaned!r}"

    # Pure legitimate browser UA passes through completely unchanged
    pure_ua = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    assert sanitize_user_agent(pure_ua) == pure_ua
    assert sanitize_user_agent(None) == ""
    assert sanitize_user_agent("") == ""
    assert sanitize_user_agent("   \r\n\t  ") == ""

    # Oversized UA (10,000 chars) with secrets is scanned and strictly bounded to 240 chars
    oversized_ua = (
        "Mozilla/5.0 Chrome/131.0.0.0 user=giant.leak@example.org "
        "token=tmucat_giant_ua_secret_token_123456 "
        + ("X" * 10_000)
    )
    cleaned_oversized = sanitize_user_agent(oversized_ua)
    assert len(cleaned_oversized) == 240
    assert "giant.leak@example.org" not in cleaned_oversized
    assert "tmucat_giant_ua_secret_token_123456" not in cleaned_oversized
    assert "Mozilla/5.0 Chrome/131.0.0.0" in cleaned_oversized

    # Fail-closed checks: non-str / hostile objects / internal sanitizer exception
    hostile_calls = {"called": 0}

    class HostileUserAgent:
        def __str__(self) -> str:
            hostile_calls["called"] += 1
            return "tmucat_hostile_ua_str_leak"

        def __repr__(self) -> str:
            hostile_calls["called"] += 1
            return "tmucat_hostile_ua_repr_leak"

    class HostileUaSubclass(str):
        def __str__(self) -> str:
            hostile_calls["called"] += 1
            return "tmucat_hostile_subclass_leak"

    assert sanitize_user_agent(HostileUserAgent()) == "[REDACTED_USER_AGENT]"
    assert sanitize_user_agent(HostileUaSubclass("raw_subclass_secret_value")) == "[REDACTED_USER_AGENT]"
    assert sanitize_user_agent(b"Bearer raw_bytes_ua_secret") == "[REDACTED_USER_AGENT]"
    assert hostile_calls["called"] == 0

    def _boom_sanitizer(*_args: object, **_kwargs: object) -> str:
        raise RuntimeError("boom_internal_error")

    monkeypatch.setattr(security_audit_mod, "_sanitize_metadata_string", _boom_sanitizer)
    caplog.clear()
    raw_secret_ua = "Mozilla/5.0 Bearer ultra_sensitive_unlogged_ua_secret_999"
    assert sanitize_user_agent(raw_secret_ua) == "[REDACTED_USER_AGENT]"
    assert "ultra_sensitive_unlogged_ua_secret_999" not in caplog.text
    monkeypatch.undo()

    # End-to-end HTTP login (both failed and succeeded) + direct `record_auth_security_event` persistence
    settings = _make_settings(tmp_path, db_name="wp1_f05a_ua.db")
    combined_ua = (
        f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 "
        f"leaked_user=alice.sec@corp.example.org Authorization: Bearer http_ua_bearer_777 "
        f"jwt={jwt_sample} sess=tmucat_http_ua_sess_888 password=HttpUaPassword!99 "
        f"postgresql://u:HttpDbPass!11@db.local:5432/cat"
    )
    with TestClient(create_app(settings)) as client:
        # Failed login with secret-laden User-Agent
        fail_res = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": "WrongPassword!000"},
            headers={"User-Agent": combined_ua},
        )
        assert fail_res.status_code == 401

        # Successful login with secret-laden User-Agent
        tok, tr_hdr, login_body = _login(
            client,
            "translator@tmu.local",
            user_agent=combined_ua,
        )
        assert tok
        _, ad_hdr, _ = _login(client, "admin@tmu.local", user_agent=pure_ua)

        # Verify self-service session list returns sanitized UA with browser prefix preserved
        own_sessions = client.get("/api/v1/auth/sessions", headers=tr_hdr)
        assert own_sessions.status_code == 200
        sess_items = own_sessions.json()["items"]
        matched_sess = next(s for s in sess_items if s["id"] == login_body["session_id"])
        assert "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0" in matched_sess["user_agent_summary"]

        # Verify admin security-audit endpoint & raw SQLite rows contain ZERO secrets
        audit_res = client.get("/api/v1/admin/security-audit", headers=ad_hdr)
        assert audit_res.status_code == 200
        audit_dump = repr(audit_res.json())

        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                direct_ev = record_auth_security_event(
                    db,
                    settings=settings,
                    event_type="auth.session.revoked",
                    outcome="success",
                    organisation_id=settings.default_org_id,
                    user_id=settings.default_translator_id,
                    actor_id=settings.default_admin_id,
                    client_meta=ClientRequestMetadata(
                        ip_masked="",
                        ip_hmac=None,
                        user_agent_summary=combined_ua,
                    ),
                )
                db.commit()
                assert len(direct_ev.user_agent_summary) <= 240
                all_events = db.scalars(select(AuthSecurityEvent)).all()
                all_sessions = db.scalars(select(UserSession)).all()
                raw_db_dump = repr(
                    [(e.user_agent_summary, e.metadata_json) for e in all_events]
                    + [s.user_agent_summary for s in all_sessions]
                )
        finally:
            engine.dispose()

        for forbidden in (
            "alice.sec@corp.example.org",
            "http_ua_bearer_777",
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
            "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
            "tmucat_http_ua_sess_888",
            "HttpUaPassword!99",
            "HttpDbPass!11",
        ):
            assert forbidden not in audit_dump
            assert forbidden not in raw_db_dump


def test_wp1_f05a_r3_01_quoted_whitespace_credentials_redacted_end_to_end(
    tmp_path: Path,
) -> None:
    """WP1-F05-A-R3-01: Verify single- and double-quoted credentials containing spaces,
    tabs/newlines normalized to spaces, escaped quotes, unterminated quotes, and multiple
    credentials in one User-Agent are redacted in their entirety (including trailing words
    and surrounding quotes), while preserving normal browser/client identification tokens,
    enforcing <= 240 output / 4096 scan bounds, and persisting zero secrets in
    `UserSession.user_agent_summary` or `AuthSecurityEvent.user_agent_summary`.
    """
    # 1–4. Exact required single- and double-quoted multi-word credential cases + tabs/escapes
    individual_cases: list[tuple[str, str, list[str], list[str]]] = [
        (
            'Mozilla/5.0 password="my confidential password" Chrome/131.0.0.0 Safari/537.36',
            "Mozilla/5.0 [REDACTED] Chrome/131.0.0.0 Safari/537.36",
            ["my", "confidential", 'password="', '"'],
            ["Mozilla/5.0", "Chrome/131.0.0.0", "Safari/537.36"],
        ),
        (
            "Mozilla/5.0 password='my confidential password' Firefox/132.0",
            "Mozilla/5.0 [REDACTED] Firefox/132.0",
            ["my", "confidential", "password='", "'"],
            ["Mozilla/5.0", "Firefox/132.0"],
        ),
        (
            'VeritasCLI/1.8.0 clientSecret="a multi word secret" Chrome/131.0.0.0',
            "VeritasCLI/1.8.0 [REDACTED] Chrome/131.0.0.0",
            ["clientSecret", "multi", "word", "secret", '"'],
            ["VeritasCLI/1.8.0", "Chrome/131.0.0.0"],
        ),
        (
            "Mozilla/5.0 apiKey='a key containing spaces' Safari/537.36",
            "Mozilla/5.0 [REDACTED] Safari/537.36",
            ["apiKey", "containing", "spaces", "'"],
            ["Mozilla/5.0", "Safari/537.36"],
        ),
        (
            'Mozilla/5.0 sessionToken="a session token with spaces" Firefox/132.0',
            "Mozilla/5.0 [REDACTED] Firefox/132.0",
            ["sessionToken", "session", "token", "with", "spaces", '"'],
            ["Mozilla/5.0", "Firefox/132.0"],
        ),
        (
            'VeritasCLI/1.8.0 dsn="postgresql://user:password with spaces@host/database" Chrome/131.0.0.0',
            "VeritasCLI/1.8.0 [REDACTED] Chrome/131.0.0.0",
            ["dsn", "postgresql://", "user:password", "spaces", "host/database", '"'],
            ["VeritasCLI/1.8.0", "Chrome/131.0.0.0"],
        ),
        # Tabs and CRLF normalized to spaces inside both double- and single-quoted values
        (
            'Mozilla/5.0\tpassword="tab\tseparated\tpassphrase"\r\napiKey=\'newline\r\nspaced\tkey\'\tSafari/537.36',
            "Mozilla/5.0 [REDACTED] [REDACTED] Safari/537.36",
            ["tab", "separated", "passphrase", "newline", "spaced", "apiKey", '"', "'"],
            ["Mozilla/5.0", "Safari/537.36"],
        ),
        # Escaped inner quotes & unterminated trailing quote
        (
            'VeritasCLI/1.8.0 password="escaped \\"inner\\" secret" token=\'it\\\'s secret\' Firefox/132.0',
            "VeritasCLI/1.8.0 [REDACTED] [REDACTED] Firefox/132.0",
            ["escaped", "inner", "it's", "secret"],
            ["VeritasCLI/1.8.0", "Firefox/132.0"],
        ),
        (
            'Mozilla/5.0 Chrome/131.0.0.0 password="unterminated multi word secret',
            "Mozilla/5.0 Chrome/131.0.0.0 [REDACTED]",
            ["unterminated", "multi", "word", "secret", '"'],
            ["Mozilla/5.0", "Chrome/131.0.0.0"],
        ),
    ]

    for raw_ua, expected_exact, forbidden_parts, required_tokens in individual_cases:
        out = sanitize_user_agent(raw_ua)
        assert out == expected_exact, f"Expected {expected_exact!r}, got {out!r} for {raw_ua!r}"
        assert len(out) <= 240
        for part in forbidden_parts:
            assert part not in out, f"Leaked {part!r} in {out!r}"
        for tok in required_tokens:
            assert tok in out, f"Missing safe browser token {tok!r} in {out!r}"

    # 5. Multiple quoted & unquoted credentials in one User-Agent preserve intervening browser tokens
    multi_cred_ua = (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'password="my confidential password" '
        "password='second single quoted password' "
        'Chrome/131.0.0.0 '
        'clientSecret="a multi word secret" '
        "apiKey='a key containing spaces' "
        'Safari/537.36 '
        'sessionToken="a session token with spaces" '
        'Firefox/132.0 '
        'dsn="postgresql://user:password with spaces@host/database" '
        'VeritasCLI/1.8.0'
    )
    cleaned_multi = sanitize_user_agent(multi_cred_ua)
    assert len(cleaned_multi) <= 240
    for retained in (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Chrome/131.0.0.0",
        "Safari/537.36",
        "Firefox/132.0",
        "VeritasCLI/1.8.0",
    ):
        assert retained in cleaned_multi
    for leaked_word in (
        "confidential",
        "second single quoted",
        "multi word",
        "containing spaces",
        "token with spaces",
        "password with spaces",
        "host/database",
        "clientSecret",
        "apiKey",
        "sessionToken",
        "dsn=",
    ):
        assert leaked_word not in cleaned_multi, f"Leaked {leaked_word!r} in {cleaned_multi!r}"

    # 6. 240-char output bound & 4096-char scan bound when quoted credentials cross boundaries
    straddling_240_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        + ("B" * 180)
        + ' password="boundary straddling confidential secret" Chrome/131.0.0.0'
    )
    cleaned_240 = sanitize_user_agent(straddling_240_ua)
    assert len(cleaned_240) <= 240
    for word in ("boundary", "straddling", "confidential", "secret"):
        assert word not in cleaned_240

    straddling_4096_ua = (
        "Mozilla/5.0 Chrome/131.0.0.0 "
        + ("P" * 4050)
        + ' password="crosses 4096 scan window confidential secret"'
    )
    cleaned_4096 = sanitize_user_agent(straddling_4096_ua)
    assert len(cleaned_4096) == 240
    assert "crosses" not in cleaned_4096
    assert "confidential" not in cleaned_4096

    # Verify innocent quoted text NOT attached to a credential key is NOT blindly destroyed
    benign_quoted_ua = 'Mozilla/5.0 (compatible; VeritasCLI/1.8.0; "Edition Standard Build") Chrome/131.0.0.0'
    assert sanitize_user_agent(benign_quoted_ua) == benign_quoted_ua

    # 7 & 8. Verify persisted `UserSession.user_agent_summary` and `AuthSecurityEvent.user_agent_summary`
    settings = _make_settings(tmp_path, db_name="wp1_f05a_r3_01.db")
    persisted_test_ua = (
        'Mozilla/5.0\tpassword="my confidential password" '
        "apiKey='a key containing spaces' "
        'clientSecret="a multi word secret" '
        'sessionToken="a session token with spaces" '
        'dsn="postgresql://user:password with spaces@host/database" '
        "Chrome/131.0.0.0 Safari/537.36 Firefox/132.0 VeritasCLI/1.8.0"
    )
    with TestClient(create_app(settings)) as client:
        # Failed login -> persists `AuthSecurityEvent`
        fail_login = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": "InvalidPassword!999"},
            headers={"User-Agent": persisted_test_ua},
        )
        assert fail_login.status_code == 401

        # Successful login -> persists BOTH `UserSession` and `AuthSecurityEvent`
        _, tr_hdr, tr_login_body = _login(
            client,
            "translator@tmu.local",
            user_agent=persisted_test_ua,
        )
        _, ad_hdr, _ = _login(
            client,
            "admin@tmu.local",
            user_agent="Mozilla/5.0 Chrome/131.0.0.0",
        )

        # Inspect API responses (`/api/v1/auth/sessions` and `/api/v1/admin/security-audit`)
        sess_resp = client.get("/api/v1/auth/sessions", headers=tr_hdr)
        assert sess_resp.status_code == 200
        own_sess = next(
            s for s in sess_resp.json()["items"] if s["id"] == tr_login_body["session_id"]
        )
        audit_resp = client.get("/api/v1/admin/security-audit", headers=ad_hdr)
        assert audit_resp.status_code == 200

        # Inspect raw persisted database columns directly (`UserSession.user_agent_summary` & `AuthSecurityEvent.user_agent_summary`)
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db:
                direct_ev = record_auth_security_event(
                    db,
                    settings=settings,
                    event_type="auth.session.revoked",
                    outcome="success",
                    organisation_id=settings.default_org_id,
                    user_id=settings.default_translator_id,
                    actor_id=settings.default_admin_id,
                    client_meta=ClientRequestMetadata(
                        ip_masked="",
                        ip_hmac=None,
                        user_agent_summary=persisted_test_ua,
                    ),
                )
                db.commit()

                db_sess = db.get(UserSession, tr_login_body["session_id"])
                assert db_sess is not None
                db_events = db.scalars(select(AuthSecurityEvent)).all()
                assert len(db_events) >= 3

                persisted_summaries = [
                    own_sess["user_agent_summary"],
                    db_sess.user_agent_summary,
                    direct_ev.user_agent_summary,
                    *[ev.user_agent_summary for ev in db_events if ev.user_agent_summary],
                ]
        finally:
            engine.dispose()

        for summary in persisted_summaries:
            assert len(summary) <= 240
            for forbidden_secret_fragment in (
                "my confidential password",
                "confidential",
                "a key containing spaces",
                "containing",
                "a multi word secret",
                "multi",
                "a session token with spaces",
                "password with spaces",
                "host/database",
                "clientSecret",
                "apiKey",
                "sessionToken",
                "dsn=",
            ):
                assert forbidden_secret_fragment not in summary, (
                    f"Persisted summary leaked {forbidden_secret_fragment!r}: {summary!r}"
                )

        # Confirm browser/client product tokens survived in the persisted UserSession & AuthSecurityEvent summaries
        for expected_browser_tok in (
            "Mozilla/5.0",
            "Chrome/131.0.0.0",
            "Safari/537.36",
            "Firefox/132.0",
            "VeritasCLI/1.8.0",
        ):
            assert expected_browser_tok in db_sess.user_agent_summary
            assert expected_browser_tok in direct_ev.user_agent_summary


def test_wp1_f03a_bulk_and_resource_write_endpoints_revalidation_and_rollback(
    tmp_path: Path,
    wp1_pg16_admin_url: str,
) -> None:
    """WP1-F03-A: Verify transaction-boundary `revalidate_live_actor` + `ensure_sqlite_immediate_write_tx`,
    refreshed ActorContext propagation, role-demotion/revocation/deactivation rejection, dirty-ORM
    rollback safety (both unflushed and pre-flushed), and cross-table atomicity across all 5 endpoints:
      1. POST /api/v1/documents/{document_id}/pretranslate
      2. POST /api/v1/documents/{document_id}/replace
      3. POST /api/v1/projects/{project_id}/quick-term
      4. POST /api/v1/tms/{tm_id}/entries
      5. PATCH /api/v1/tms/{tm_id}/entries/{entry_id}
    while preserving documented exclusions (`PUT /segments/{id}/target`, `POST /segments/{id}/lease`,
    and ordinary non-governance comments).
    """
    pg_db_url = _create_wp1_pg_db(wp1_pg16_admin_url, "wp1_f03a")
    sqlite_db_url = f"sqlite:///{(tmp_path / 'wp1_f03a.db').as_posix()}"

    for dialect_label, db_url in (("sqlite", sqlite_db_url), ("postgresql", pg_db_url)):
        settings = Settings(
            environment="staging",
            database_url=db_url,
            storage_backend="local",
            storage_root=tmp_path / f"f03a_store_{dialect_label}",
            session_secret="f03a_secret_0123456789abcdef0123456789abcdef0123456789abcdef0123",
            security_audit_hmac_secret="f03a_hmac_fedcba9876543210fedcba9876543210fedcba9876543210fedcba",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="Wp1F03aPassword!2026",
            cors_origins="https://tmu-cat-staging-frontend.pages.dev",
            session_idle_timeout_seconds=1800,
            session_activity_touch_interval_seconds=300,
        )
        app = create_app(settings)
        with TestClient(app) as client:
            seeded = _seed_second_org_and_platform_admins(settings)
            engine = create_db_engine(db_url)
            try:
                _, ad_hdr, _ = _login(client, "admin@tmu.local", password="Wp1F03aPassword!2026")
                pm_tok, pm_hdr, pm_login = _login(client, "pm@tmu.local", password="Wp1F03aPassword!2026")
                _, tr_hdr, _ = _login(client, "translator@tmu.local", password="Wp1F03aPassword!2026")
                _, org_b_ad_hdr, _ = _login(
                    client, "admin_b@orgb.local", password="Wp1F03aPassword!2026"
                )

                # Seed an unassigned same-org translator to verify assignment isolation (`404`)
                unassigned_tr_res = client.post(
                    "/api/v1/admin/users",
                    json={
                        "email": f"unassigned_f03a_{dialect_label}@tmu.local",
                        "display_name": "Unassigned Translator",
                        "role": "translator",
                        "password": "Wp1F03aPassword!2026",
                    },
                    headers=ad_hdr,
                )
                assert unassigned_tr_res.status_code in (200, 201)
                _, untr_hdr, _ = _login(
                    client,
                    f"unassigned_f03a_{dialect_label}@tmu.local",
                    password="Wp1F03aPassword!2026",
                )

                # Create TM, Termbase, Project (with bound TM+TB), and a second Project WITHOUT a bound TB
                tm_res = client.post(
                    "/api/v1/tms",
                    json={
                        "name": f"F03A TM {dialect_label}",
                        "source_locale": "en-US",
                        "target_locale": "fa-AF",
                    },
                    headers=pm_hdr,
                )
                assert tm_res.status_code in (200, 201)
                tm_id = tm_res.json()["id"]

                tb_res = client.post(
                    "/api/v1/termbases",
                    json={"name": f"F03A TB {dialect_label}", "description": "Bound glossary"},
                    headers=pm_hdr,
                )
                assert tb_res.status_code in (200, 201)
                tb_id = tb_res.json()["id"]

                proj_res = client.post(
                    "/api/v1/projects",
                    json={
                        "name": f"F03A Project {dialect_label}",
                        "source_locale": "en-US",
                        "target_locale": "fa-AF",
                        "domain": "legal",
                        "primary_tm_id": tm_id,
                        "primary_termbase_id": tb_id,
                    },
                    headers=pm_hdr,
                )
                assert proj_res.status_code in (200, 201)
                proj_id = proj_res.json()["id"]

                proj_notb_res = client.post(
                    "/api/v1/projects",
                    json={
                        "name": f"F03A NoTB Project {dialect_label}",
                        "source_locale": "en-US",
                        "target_locale": "fa-AF",
                        "domain": "legal",
                    },
                    headers=pm_hdr,
                )
                assert proj_notb_res.status_code in (200, 201)
                proj_notb_id = proj_notb_res.json()["id"]

                # Upload a 3-segment DOCX and assign `translator@tmu.local` + `reviewer@tmu.local`
                docx_bytes = _make_docx(
                    "Ministry Circular",
                    [
                        "Exact pretranslate source sentence.",
                        "Draft sentence with oldword token.",
                    ],
                )
                up_res = client.post(
                    f"/api/v1/projects/{proj_id}/documents",
                    files={
                        "file": (
                            "f03a_circular.docx",
                            docx_bytes,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                    headers=pm_hdr,
                )
                assert up_res.status_code in (200, 201)
                doc_id = up_res.json()["id"]
                assert (
                    client.patch(
                        f"/api/v1/documents/{doc_id}",
                        json={
                            "assigned_translator_id": settings.default_translator_id,
                            "assigned_reviewer_id": settings.default_reviewer_id,
                        },
                        headers=pm_hdr,
                    ).status_code
                    == 200
                )

                segs = client.get(
                    f"/api/v1/documents/{doc_id}/segments", headers=pm_hdr
                ).json()["items"]
                assert len(segs) >= 3
                pretrans_seg = next(
                    s for s in segs if s["source_plain"] == "Exact pretranslate source sentence."
                )
                replace_seg = next(
                    s for s in segs if s["source_plain"] == "Draft sentence with oldword token."
                )

                # Verify documented exclusions remain operational without regression:
                # 1) PUT /segments/{id}/target, 2) POST /segments/{id}/lease, 3) ordinary comment
                put_res = client.put(
                    f"/api/v1/segments/{replace_seg['id']}/target",
                    json={
                        "target_text": "جمله پیش‌نویس با واژه قدیم.",
                        "status": "draft",
                        "based_on_revision_no": replace_seg["current_revision_no"],
                        "idempotency_key": f"f03a-init-draft-{dialect_label}",
                    },
                    headers=tr_hdr,
                )
                assert put_res.status_code == 200
                assert (
                    client.post(
                        f"/api/v1/segments/{replace_seg['id']}/lease",
                        headers=tr_hdr,
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        f"/api/v1/segments/{replace_seg['id']}/comments",
                        json={"body": "Ordinary translator note", "comment_kind": "comment"},
                        headers=tr_hdr,
                    ).status_code
                    in (200, 201)
                )

                # Seed initial TM entry via Endpoint 4 (`POST /api/v1/tms/{tm_id}/entries`) while verifying
                # refreshed `ActorContext` propagation (display_name updated in DB after `resolve_actor`)!
                get_actor_dep = next(
                    dep.call
                    for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects"
                    for dep in getattr(route, "dependant", ()).dependencies
                    if getattr(dep.call, "__name__", "") == "get_actor"
                )
                get_db_dep = next(
                    dep.call
                    for route in app.routes
                    if getattr(route, "path", None) == "/api/v1/projects"
                    for dep in getattr(route, "dependant", ()).dependencies
                    if getattr(dep.call, "__name__", "") == "get_db"
                )

                with Session(engine) as stale_name_db:
                    stale_pm_actor = resolve_actor(
                        stale_name_db,
                        settings,
                        authorization_header=f"Bearer {pm_tok}",
                    )
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_pm_id}",
                        json={"display_name": "Live Revalidated PM"},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )

                app.dependency_overrides[get_actor_dep] = lambda: stale_pm_actor
                try:
                    add_e_res = client.post(
                        f"/api/v1/tms/{tm_id}/entries",
                        json={
                            "source_text": "Exact pretranslate source sentence.",
                            "target_text": "جمله دقیق پیش‌ترجمه اولیه.",
                            "status": "approved",
                        },
                        headers=pm_hdr,
                    )
                    assert add_e_res.status_code == 201, add_e_res.text
                    entry_id = add_e_res.json()["id"]

                    upd_e_res = client.patch(
                        f"/api/v1/tms/{tm_id}/entries/{entry_id}",
                        json={
                            "source_text": "Exact pretranslate source sentence.",
                            "target_text": "جمله دقیق پیش‌ترجمه نهایی.",
                            "status": "approved",
                        },
                        headers=pm_hdr,
                    )
                    assert upd_e_res.status_code == 200, upd_e_res.text

                    qt_ok = client.post(
                        f"/api/v1/projects/{proj_id}/quick-term",
                        json={
                            "source_term": "Ministry",
                            "target_term": "وزارت",
                            "target_status": "preferred",
                        },
                        headers=pm_hdr,
                    )
                    assert qt_ok.status_code == 201, qt_ok.text
                finally:
                    app.dependency_overrides.clear()

                # Prove refreshed `ActorContext` ("Live Revalidated PM") was persisted in provenance & audit!
                with Session(engine) as verify_live_db:
                    e_row = verify_live_db.get(TmEntry, entry_id)
                    assert e_row is not None
                    assert e_row.provenance_json.get("added_by_name") == "Live Revalidated PM"
                    assert e_row.provenance_json.get("updated_by_name") == "Live Revalidated PM"
                    tm_audits = verify_live_db.scalars(
                        select(AuditEvent).where(
                            AuditEvent.entity_id == tm_id,
                            AuditEvent.action.in_(("tm.entry_added", "tm.entry_updated")),
                        )
                    ).all()
                    assert len(tm_audits) == 2
                    assert all("Live Revalidated PM" in a.summary for a in tm_audits)

                # Verify cross-org (`404`) and unassigned linguist (`404` / `403`) isolation on the 5 endpoints
                for hdr_unauth, exp_doc, exp_tm in (
                    (org_b_ad_hdr, 404, 404),
                    (untr_hdr, 404, 403),
                ):
                    assert (
                        client.post(
                            f"/api/v1/documents/{doc_id}/pretranslate",
                            json={"min_score": 100, "confirm_exact": False},
                            headers=hdr_unauth,
                        ).status_code
                        == exp_doc
                    )
                    assert (
                        client.post(
                            f"/api/v1/documents/{doc_id}/replace",
                            json={"find_text": "قدیم", "replace_text": "جدید", "preview_only": False},
                            headers=hdr_unauth,
                        ).status_code
                        == exp_doc
                    )
                    assert (
                        client.post(
                            f"/api/v1/projects/{proj_id}/quick-term",
                            json={"source_term": "Circular", "target_term": "متحدالمال"},
                            headers=hdr_unauth,
                        ).status_code
                        == 404
                    )
                    assert (
                        client.post(
                            f"/api/v1/tms/{tm_id}/entries",
                            json={"source_text": "Unauthorized", "target_text": "غیرمجاز"},
                            headers=hdr_unauth,
                        ).status_code
                        == exp_tm
                    )
                    assert (
                        client.patch(
                            f"/api/v1/tms/{tm_id}/entries/{entry_id}",
                            json={"source_text": "Unauthorized", "target_text": "غیرمجاز"},
                            headers=hdr_unauth,
                        ).status_code
                        == exp_tm
                    )

                # Snapshot all primary, revision, audit, TM, termbase, and QA tables before rejection matrix
                def _snapshot_all_tables() -> dict[str, object]:
                    with Session(engine) as sdb:
                        s_pre = sdb.get(Segment, pretrans_seg["id"])
                        s_rep = sdb.get(Segment, replace_seg["id"])
                        sfv = sdb.scalar(
                            select(SourceFileVersion).where(
                                SourceFileVersion.project_id == proj_id
                            )
                        )
                        e_curr = sdb.get(TmEntry, entry_id)
                        proj_notb = sdb.get(Project, proj_notb_id)
                        assert s_pre and s_rep and sfv and e_curr and proj_notb
                        return {
                            "pre_text": s_pre.current_target_text,
                            "pre_status": s_pre.status,
                            "pre_rev": s_pre.current_revision_no,
                            "rep_text": s_rep.current_target_text,
                            "rep_status": s_rep.status,
                            "rep_rev": s_rep.current_revision_no,
                            "Notb_primary_tb": proj_notb.primary_termbase_id,
                            "entry_target": e_curr.target_text,
                            "entry_status": e_curr.status,
                            "rev_count": int(sdb.scalar(select(func.count(SegmentRevision.id))) or 0),
                            "audit_count": int(sdb.scalar(select(func.count(AuditEvent.id))) or 0),
                            "tm_entry_count": int(
                                sdb.scalar(
                                    select(func.count(TmEntry.id)).where(TmEntry.tm_id == tm_id)
                                )
                                or 0
                            ),
                            "concept_count": int(sdb.scalar(select(func.count(TermConcept.id))) or 0),
                            "term_count": int(sdb.scalar(select(func.count(Term.id))) or 0),
                            "qa_count": int(sdb.scalar(select(func.count(QaFinding.id))) or 0),
                        }

                baseline_snap = _snapshot_all_tables()

                def _assert_all_five_rejected_with_dirty_orm_rollback(
                    frozen_actor_obj: object,
                    expected_status: int,
                ) -> None:
                    calls = [
                        (
                            "pretranslate",
                            lambda: client.post(
                                f"/api/v1/documents/{doc_id}/pretranslate",
                                json={"min_score": 75, "confirm_exact": True, "overwrite_drafts": False},
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "replace_write",
                            lambda: client.post(
                                f"/api/v1/documents/{doc_id}/replace",
                                json={
                                    "find_text": "قدیم",
                                    "replace_text": "جدید",
                                    "search_in": "target",
                                    "preview_only": False,
                                },
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "replace_preview",
                            lambda: client.post(
                                f"/api/v1/documents/{doc_id}/replace",
                                json={
                                    "find_text": "قدیم",
                                    "replace_text": "جدید",
                                    "search_in": "target",
                                    "preview_only": True,
                                },
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "quick_term_bound",
                            lambda: client.post(
                                f"/api/v1/projects/{proj_id}/quick-term",
                                json={"source_term": "StaleTerm", "target_term": "اصطلاح‌باطل"},
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "quick_term_unbound",
                            lambda: client.post(
                                f"/api/v1/projects/{proj_notb_id}/quick-term",
                                json={"source_term": "UnboundTerm", "target_term": "اصطلاح‌جدید"},
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "tm_entry_create",
                            lambda: client.post(
                                f"/api/v1/tms/{tm_id}/entries",
                                json={"source_text": "Stale TM add", "target_text": "افزودن باطل"},
                                headers=pm_hdr,
                            ),
                        ),
                        (
                            "tm_entry_update",
                            lambda: client.patch(
                                f"/api/v1/tms/{tm_id}/entries/{entry_id}",
                                json={"source_text": "Exact pretranslate source sentence.", "target_text": "ویرایش باطل"},
                                headers=pm_hdr,
                            ),
                        ),
                    ]
                    for pre_flush in (False, True):
                        for label, invoke_fn in calls:
                            dirty_proj_id = str(uuid.uuid4())
                            shared_sess = Session(engine)
                            try:
                                # Warm stale ORM identity map on `shared_sess` before adding dirty state
                                _ = shared_sess.get(User, settings.default_pm_id)
                                _ = shared_sess.get(UserSession, pm_login["session_id"])
                                shared_sess.add(
                                    Project(
                                        id=dirty_proj_id,
                                        organisation_id=settings.default_org_id,
                                        name=f"Dirty {label} flush={pre_flush}",
                                        source_locale="en-US",
                                        target_locale="fa-AF",
                                    )
                                )
                                if pre_flush:
                                    shared_sess.flush()

                                def _override_db() -> Generator[Session, None, None]:
                                    yield shared_sess

                                app.dependency_overrides[get_actor_dep] = lambda: frozen_actor_obj
                                app.dependency_overrides[get_db_dep] = _override_db
                                resp = invoke_fn()
                                assert resp.status_code == expected_status, (
                                    f"{dialect_label} {label} flush={pre_flush}: "
                                    f"expected {expected_status}, got {resp.status_code} ({resp.text})"
                                )
                                shared_sess.rollback()
                            finally:
                                app.dependency_overrides.clear()
                                shared_sess.close()

                            with Session(engine) as vdb:
                                assert vdb.get(Project, dirty_proj_id) is None
                            assert _snapshot_all_tables() == baseline_snap

                # Capture fresh valid PM `ActorContext` BEFORE concurrent revocation/demotion/deactivation
                with Session(engine) as snap_pm_db:
                    frozen_pm_actor = resolve_actor(
                        snap_pm_db,
                        settings,
                        authorization_header=f"Bearer {pm_tok}",
                    )
                    assert frozen_pm_actor.role == "pm"

                # ── 1. Concurrent session revocation (`401`) across all 5 endpoints ──
                assert (
                    client.post(
                        f"/api/v1/admin/users/{settings.default_pm_id}/revoke-sessions",
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                baseline_snap = _snapshot_all_tables()
                _assert_all_five_rejected_with_dirty_orm_rollback(frozen_pm_actor, 401)

                # ── 2. Concurrent role demotion (`pm -> translator` => `403` on stale actor;
                #       and `403`/`404` even after fresh translator login for unauthorized ops) ──
                pm_tok2, _, _ = _login(client, "pm@tmu.local", password="Wp1F03aPassword!2026")
                with Session(engine) as cache_db:
                    cached_pm_actor = resolve_actor(
                        cache_db,
                        settings,
                        authorization_header=f"Bearer {pm_tok2}",
                    )
                    # Out-of-band role demotion while `cache_db` holds stale `User(role="pm")` in identity map
                    with Session(engine) as demote_db:
                        demote_db.execute(
                            update(User)
                            .where(User.id == settings.default_pm_id)
                            .values(role="translator")
                        )
                        demote_db.commit()
                    baseline_snap = _snapshot_all_tables()

                    # Direct service calls on `cache_db` MUST bypass identity-map cache via `populate_existing=True`!
                    for direct_call in (
                        lambda: pretranslate_document_from_tm(
                            cache_db,
                            document_id=doc_id,
                            actor=cached_pm_actor,
                            settings=settings,
                        ),
                        lambda: find_and_replace_in_document(
                            cache_db,
                            document_id=doc_id,
                            find_text="قدیم",
                            replace_text="جدید",
                            actor=cached_pm_actor,
                            settings=settings,
                        ),
                        lambda: quick_add_term_to_project(
                            cache_db,
                            project_id=proj_notb_id,
                            source_term="DemotedTerm",
                            target_term="اصطلاح",
                            actor=cached_pm_actor,
                            settings=settings,
                        ),
                        lambda: create_manual_tm_entry(
                            cache_db,
                            tm_id=tm_id,
                            source_text="Demoted src",
                            target_text="ترجمه",
                            actor=cached_pm_actor,
                            settings=settings,
                        ),
                        lambda: update_manual_tm_entry(
                            cache_db,
                            tm_id=tm_id,
                            entry_id=entry_id,
                            source_text="Exact pretranslate source sentence.",
                            target_text="ترجمه",
                            actor=cached_pm_actor,
                            settings=settings,
                        ),
                    ):
                        with pytest.raises(CatDomainError) as exc_dem:
                            direct_call()
                        assert exc_dem.value.http_status == 403
                    assert _snapshot_all_tables() == baseline_snap

                _assert_all_five_rejected_with_dirty_orm_rollback(cached_pm_actor, 403)

                # Restore `pm` role, then test concurrent account deactivation (`is_active=False` => `403`)
                with Session(engine) as restore_pm_db:
                    restore_pm_db.execute(
                        update(User)
                        .where(User.id == settings.default_pm_id)
                        .values(role="pm")
                    )
                    restore_pm_db.commit()

                # ── 3. Concurrent account deactivation (`is_active=False` => `403`) across all 5 endpoints ──
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_pm_id}",
                        json={"is_active": False},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                baseline_snap = _snapshot_all_tables()
                _assert_all_five_rejected_with_dirty_orm_rollback(cached_pm_actor, 403)

                # ── 4. Reactivate PM and verify positive end-to-end execution of `pretranslate` and `replace` ──
                assert (
                    client.patch(
                        f"/api/v1/admin/users/{settings.default_pm_id}",
                        json={"is_active": True},
                        headers=ad_hdr,
                    ).status_code
                    == 200
                )
                _, pm_live_hdr, _ = _login(client, "pm@tmu.local", password="Wp1F03aPassword!2026")
                ok_pre = client.post(
                    f"/api/v1/documents/{doc_id}/pretranslate",
                    json={"min_score": 100, "confirm_exact": True, "overwrite_drafts": False},
                    headers=pm_live_hdr,
                )
                assert ok_pre.status_code == 200, ok_pre.text
                assert ok_pre.json()["segments_pretranslated"] >= 1

                ok_rep = client.post(
                    f"/api/v1/documents/{doc_id}/replace",
                    json={
                        "find_text": "قدیم",
                        "replace_text": "جدید",
                        "search_in": "target",
                        "preview_only": False,
                    },
                    headers=pm_live_hdr,
                )
                assert ok_rep.status_code == 200, ok_rep.text
                assert ok_rep.json()["replacements_made"] == 1
                assert seeded["org_b_id"]
            finally:
                engine.dispose()



