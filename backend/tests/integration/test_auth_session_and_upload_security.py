"""Hardened staging authentication, multipart Bearer upload, logout revocation, and RBAC tests."""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document as PythonDocx
from fastapi.testclient import TestClient

from app.config import DEFAULT_DEV_DEMO_PASSWORD, Settings
from app.main import create_app


def _make_synthetic_docx() -> bytes:
    doc = PythonDocx()
    doc.add_heading("Synthetic Staging Auth Upload Check", level=1)
    doc.add_paragraph("Verify authenticated multipart upload with Bearer token.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_hardened_staging_auth_login_upload_logout_and_rbac(tmp_path: Path) -> None:
    db_path = tmp_path / "hardened_auth.db"
    storage_dir = tmp_path / "artifacts"
    staging_pw = "StagingHardenedPass!2026"

    settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
        session_secret="a1b2c3d4e5f60718293a4b5c6d7e8f90112233445566778899aabbccddeeff00",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=staging_pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )

    app = create_app(settings)
    docx_bytes = _make_synthetic_docx()

    with TestClient(app) as client:
        # 1. Public health check remains available; every workspace/actor/upload endpoint rejects unauthenticated requests
        assert client.get("/api/v1/health").status_code == 200
        for protected_get in (
            "/api/v1/auth/me",
            "/api/v1/actors",
            "/api/v1/dashboard",
            "/api/v1/projects",
            "/api/v1/tms",
            "/api/v1/termbases",
            "/api/v1/qa/overview",
            "/api/v1/reports/summary",
            "/api/v1/admin/users",
        ):
            res = client.get(protected_get)
            assert res.status_code == 401, f"Expected 401 for {protected_get}, got {res.status_code}"
            assert res.json()["error_code"] == "AUTHORIZATION_DENIED"

        # Forged X-TMU-Actor-Id header is rejected in hardened mode
        spoofed = client.get(
            "/api/v1/auth/me",
            headers={"X-TMU-Actor-Id": settings.default_admin_id},
        )
        assert spoofed.status_code == 401

        # 2. Invalid credentials return 401
        bad_login = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        # 3. Valid Translator & PM logins -> enforce P0-A RBAC (Translator denied project/upload creation; PM authorized)
        tr_login = client.post(
            "/api/v1/auth/login",
            json={"email": "translator@tmu.local", "password": staging_pw},
        )
        assert tr_login.status_code == 200
        tr_body = tr_login.json()
        assert tr_body["token_type"] == "bearer"
        tr_token = tr_body["access_token"]
        tr_headers = {"Authorization": f"Bearer {tr_token}"}

        me_res = client.get("/api/v1/auth/me", headers=tr_headers)
        assert me_res.status_code == 200
        assert me_res.json()["auth_method"] == "session"
        assert me_res.json()["security_mode"]["dev_quick_switch_enabled"] is False
        tr_user_id = me_res.json()["user"]["id"]

        # Translator cannot create projects (403)
        tr_proj_denied = client.post(
            "/api/v1/projects",
            headers=tr_headers,
            json={
                "name": "Translator Unauthorized Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert tr_proj_denied.status_code == 403
        assert tr_proj_denied.json()["error_code"] == "AUTHORIZATION_DENIED"

        pm_token = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": staging_pw},
        ).json()["access_token"]
        pm_headers = {"Authorization": f"Bearer {pm_token}"}

        proj_res = client.post(
            "/api/v1/projects",
            headers=pm_headers,
            json={
                "name": "Auth Upload Verification",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": tr_user_id,
            },
        )
        assert proj_res.status_code == 201
        project_id = proj_res.json()["id"]

        unauth_upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            files={
                "file": (
                    "unauth.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert unauth_upload.status_code == 401
        assert unauth_upload.json()["error_code"] == "AUTHORIZATION_DENIED"

        # Translator cannot upload source documents (403)
        tr_upload_denied = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=tr_headers,
            files={
                "file": (
                    "tr_denied.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert tr_upload_denied.status_code == 403

        auth_upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_headers,
            files={
                "file": (
                    "authenticated.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={
                "translate_headers_footers": "true",
                "translate_footnotes": "true",
                "translate_comments": "true",
            },
        )
        assert auth_upload.status_code == 201
        assert auth_upload.json()["total_segments"] >= 2
        # Assigned translator can access segments on the assigned project
        assert client.get(f"/api/v1/documents/{auth_upload.json()['id']}/segments", headers=tr_headers).status_code == 200

        # 4. RBAC checks across Translator, Reviewer, PM, and Admin
        assert client.get("/api/v1/admin/users", headers=tr_headers).status_code == 403
        assert client.get("/api/v1/admin/users", headers=pm_headers).status_code == 200
        assert client.get("/api/v1/admin/diagnostics", headers=pm_headers).status_code == 403

        admin_token = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": staging_pw},
        ).json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        assert client.get("/api/v1/admin/diagnostics", headers=admin_headers).status_code == 200

        # 5. Logout revokes Bearer token immediately
        logout_res = client.post("/api/v1/auth/logout", headers=tr_headers)
        assert logout_res.status_code == 200
        assert logout_res.json()["session_revoked"] is True
        assert client.get("/api/v1/auth/me", headers=tr_headers).status_code == 401


def test_seed_default_identities_rotates_legacy_dev_default_password_on_hardening(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "upgrade_seed.db"
    storage_dir = tmp_path / "artifacts"

    # Simulate initial standalone bootstrap (like pre-hardened Neon DB)
    standalone_settings = Settings(
        environment="standalone",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
    )
    with TestClient(create_app(standalone_settings)) as c1:
        assert (
            c1.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": DEFAULT_DEV_DEMO_PASSWORD},
            ).status_code
            == 200
        )

    # Now reboot against the same DB in hardened staging mode with a rotated password
    new_staging_pw = "RotatedCloudStagingPw!2026"
    staging_settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
        session_secret="f0e1d2c3b4a5968778695a4b3c2d1e0ffeeddccbbaa99887766554433221100",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=new_staging_pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )
    with TestClient(create_app(staging_settings)) as c2:
        # Old public repo password MUST be rejected
        assert (
            c2.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": DEFAULT_DEV_DEMO_PASSWORD},
            ).status_code
            == 401
        )
        # New configured staging password succeeds
        assert (
            c2.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": new_staging_pw},
            ).status_code
            == 200
        )


def test_manual_admin_password_is_never_overwritten_by_seed_rotation(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "manual_pw_preserved.db"
    storage_dir = tmp_path / "artifacts"
    initial_staging_pw = "InitialStagingBootPw!2026"
    custom_admin_pw = "AdminCustomPersonalPw#8899"
    custom_translator_pw = "TranslatorResetByAdmin#7766"

    settings_v1 = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=initial_staging_pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )

    with TestClient(create_app(settings_v1)) as c1:
        login_res = c1.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": initial_staging_pw},
        )
        assert login_res.status_code == 200
        admin_hdr = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        # Admin resets translator's password via Admin API
        r_reset = c1.patch(
            f"/api/v1/admin/users/{settings_v1.default_translator_id}",
            headers=admin_hdr,
            json={"reset_password": custom_translator_pw},
        )
        assert r_reset.status_code == 200

        # Admin changes own password via Profile API
        r_prof = c1.patch(
            "/api/v1/auth/profile",
            headers=admin_hdr,
            json={
                "current_password": initial_staging_pw,
                "new_password": custom_admin_pw,
            },
        )
        assert r_prof.status_code == 200

    # Reboot with a brand-new TMU_CAT_DEFAULT_DEMO_PASSWORD in env
    settings_v2 = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="UpdatedEnvDefaultPassword!9999",
        cors_origins="https://tmu-cat-staging-frontend.pages.dev/",
    )

    with TestClient(create_app(settings_v2)) as c2:
        # Both manually changed passwords MUST remain intact and never be overwritten!
        assert (
            c2.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": custom_admin_pw},
            ).status_code
            == 200
        )
        assert (
            c2.post(
                "/api/v1/auth/login",
                json={"email": "translator@tmu.local", "password": custom_translator_pw},
            ).status_code
            == 200
        )
        assert (
            c2.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": "UpdatedEnvDefaultPassword!9999"},
            ).status_code
            == 401
        )


def test_cross_origin_cors_and_authenticated_tmx_glossary_multipart_imports(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "cors_and_imports.db"
    storage_dir = tmp_path / "artifacts"
    staging_pw = "CrossOriginStagingPw!2026"
    pages_origin = "https://tmu-cat-staging-frontend.pages.dev"

    # Intentionally include trailing slash in cors_origins to verify normalization
    settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_backend="local",
        storage_root=storage_dir,
        session_secret="abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=staging_pw,
        cors_origins=f"{pages_origin}/",
    )

    tmx_bytes = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<tmx version="1.4">\n'
        b'  <header creationtool="TMU" srclang="en-US" adminlang="en-US" datatype="PlainText" segtype="sentence"/>\n'
        b"  <body>\n"
        b"    <tu>\n"
        b'      <tuv xml:lang="en-US"><seg>Education grant agreement</seg></tuv>\n'
        b'      <tuv xml:lang="fa-AF"><seg>\xd9\x85\xd9\x88\xd8\xa7\xd9\x81\xd9\x82\xd8\xaa\xe2\x80\x8c\xd9\x86\xd8\xa7\xd9\x85\xd9\x87 \xda\xa9\xd9\x85\xda\xa9 \xd9\x85\xd8\xa7\xd9\x84\xdb\x8c \xd9\x85\xd8\xb9\xd8\xa7\xd8\xb1\xd9\x81</seg></tuv>\n'
        b"    </tu>\n"
        b"  </body>\n"
        b"</tmx>\n"
    )
    csv_bytes = "source_term,target_term\ngrant,کمک مالی\n".encode("utf-8")

    with TestClient(create_app(settings)) as client:
        # 1. Cross-origin preflight OPTIONS from Cloudflare Pages origin
        preflight = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": pages_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == pages_origin

        # 2. Cross-origin login & /auth/me
        login = client.post(
            "/api/v1/auth/login",
            headers={"Origin": pages_origin},
            json={"email": "pm@tmu.local", "password": staging_pw},
        )
        assert login.status_code == 200
        assert login.headers.get("access-control-allow-origin") == pages_origin
        assert "content-disposition" in (
            login.headers.get("access-control-expose-headers", "").lower()
        )
        auth_hdr = {
            "Authorization": f"Bearer {login.json()['access_token']}",
            "Origin": pages_origin,
        }

        # 3. Create TM & Termbase, verify unauthenticated imports return 401 and Bearer multipart imports return 200
        tm_id = client.post(
            "/api/v1/tms",
            headers=auth_hdr,
            json={
                "name": "Dari Grant TM",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()["id"]
        tb_id = client.post(
            "/api/v1/termbases",
            headers=auth_hdr,
            json={"name": "Dari Grant Glossary"},
        ).json()["id"]

        assert (
            client.post(
                f"/api/v1/tms/{tm_id}/import-tmx",
                files={"file": ("mem.tmx", tmx_bytes, "application/xml")},
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/termbases/{tb_id}/import",
                files={"file": ("gloss.csv", csv_bytes, "text/csv")},
            ).status_code
            == 401
        )

        r_tmx = client.post(
            f"/api/v1/tms/{tm_id}/import-tmx",
            headers=auth_hdr,
            files={"file": ("mem.tmx", tmx_bytes, "application/xml")},
            data={"conflict_policy": "overwrite_with_imported"},
        )
        assert r_tmx.status_code == 200
        assert r_tmx.json()["inserted"] == 1

        r_csv = client.post(
            f"/api/v1/termbases/{tb_id}/import",
            headers=auth_hdr,
            files={"file": ("gloss.csv", csv_bytes, "text/csv")},
            data={"source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert r_csv.status_code == 200
        assert r_csv.json()["concepts_imported"] == 1

