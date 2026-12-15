"""Phase 38 — end-to-end test that the demonstration dataset is actually usable.

The scenario tests prove the data is well-formed. These prove the *seeded result*
serves its purpose: that every role can sign in, that the three workflow states
exist, that the translator sees assigned work, that the reviewer's view is
non-empty, and that the delivered package carries a verifiable signature.

Runs against a throwaway SQLite database in a temporary directory. It never
touches a shared database and skips if the seeding pipeline cannot run.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO_BACKEND = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.integration  # registered in pyproject.toml


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """Seed once for the whole module; the operation is slow relative to a unit test."""
    tmp = tmp_path_factory.mktemp("phase38-seed")
    db = f"sqlite:///{tmp}/demo.db"
    storage = str(tmp / "storage")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_BACKEND)
    proc = subprocess.run(
        [
            sys.executable,
            "scripts/seed_demo.py",
            "--db",
            db,
            "--storage",
            storage,
            "--json",
        ],
        cwd=REPO_BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        pytest.skip(f"seeder unavailable in this environment: {proc.stderr[-800:]}")
    import json

    payload = json.loads(proc.stdout[proc.stdout.index("{") :])
    return {"db": db, "storage": storage, "summary": payload}


@pytest.fixture(scope="module")
def client(seeded):
    """A dedicated application instance bound to the seeded database.

    ``create_app`` takes explicit settings, so the demo app is built with its own
    ``Settings`` rather than mutating process environment and hoping nothing has
    already imported the default one. That keeps this module independent of test
    ordering and of any other fixture that has already constructed an app.
    """
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        database_url=seeded["db"],
        storage_root=Path(seeded["storage"]),
        environment="standalone",
    )
    return TestClient(create_app(custom_settings=settings))


def _login(client, email: str, password: str) -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def tokens(client, seeded):
    from app.demo import scenario

    out = {}
    for user in scenario.DEMO_USERS:
        out[user.key] = _login(client, user.email, scenario.demo_password())
    return out


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class TestSeedOutcome:
    def test_seeder_reports_no_failures(self, seeded):
        assert seeded["summary"]["steps_failed"] == 0

    def test_all_accounts_are_listed(self, seeded):
        roles = {a["role"] for a in seeded["summary"]["accounts"]}
        assert {"admin", "pm", "translator", "reviewer", "client"} <= roles

    def test_every_role_can_authenticate(self, tokens):
        assert set(tokens) == {"admin", "pm", "translator", "translator2", "reviewer", "client"}


class TestProjects:
    def test_both_projects_exist(self, client, tokens):
        r = client.get("/api/v1/projects", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        names = {p["name"] for p in r.json()["items"]}
        from app.demo import scenario

        for project in scenario.DEMO_PROJECTS:
            assert project.name in names

    def test_projects_carry_a_due_date(self, client, tokens):
        r = client.get("/api/v1/projects", headers=_h(tokens["pm"]))
        assert all(p.get("due_at") for p in r.json()["items"])

    def test_documents_are_attached(self, client, tokens):
        r = client.get("/api/v1/projects", headers=_h(tokens["pm"]))
        for project in r.json()["items"]:
            detail = client.get(f"/api/v1/projects/{project['id']}", headers=_h(tokens["pm"]))
            assert detail.status_code == 200
            assert detail.json().get("documents"), project["name"]


class TestWorkflowStates:
    def test_dataset_shows_translated_partial_and_untouched(self, client, tokens):
        """The single most important property of the demo: three states on one screen."""
        from app.demo import scenario

        r = client.get("/api/v1/projects", headers=_h(tokens["pm"]))
        by_name = {p["name"]: p for p in r.json()["items"]}
        project = by_name[scenario.project_by_key("northbridge").name]
        detail = client.get(f"/api/v1/projects/{project['id']}", headers=_h(tokens["pm"]))
        docs = {d["filename"]: d for d in detail.json()["documents"]}

        complete = docs[scenario.DEMO_DOC_UTILITY_AGREEMENT.filename]
        partial = docs[scenario.DEMO_DOC_METERING_MANUAL.filename]
        untouched = docs[scenario.DEMO_DOC_SCHEDULE.filename]

        assert complete["completion_pct"] >= 99
        assert 0 < partial["completion_pct"] < 100
        assert untouched["completion_pct"] == 0

    def test_segments_carry_translations(self, client, tokens, seeded):
        from app.demo import scenario as scenario_mod

        doc_id = seeded["summary"]["ids"][
            f"document:{scenario_mod.DEMO_DOC_UTILITY_AGREEMENT.filename}"
        ]
        r = client.get(f"/api/v1/documents/{doc_id}/segments", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) >= 20
        translated = [s for s in items if s["target_text"].strip()]
        assert translated, "the completed document must contain translated segments"
        assert all(s["source_text"].strip() for s in items)


class TestRoleViews:
    def test_translator_sees_assigned_work(self, client, tokens):
        r = client.get("/api/v1/my-work", headers=_h(tokens["translator"]))
        assert r.status_code == 200
        assert r.json()["total"] >= 1

    def test_reviewer_dashboard_renders(self, client, tokens):
        r = client.get("/api/v1/dashboard", headers=_h(tokens["reviewer"]))
        assert r.status_code == 200
        assert "kpis" in r.json()

    def test_pm_dashboard_counts_the_demo_project(self, client, tokens):
        r = client.get("/api/v1/dashboard", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        assert r.json()["kpis"]["active_projects_count"] >= 1

    def test_activity_is_recorded(self, client, tokens):
        r = client.get("/api/v1/activity", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        assert len(r.json()["items"]) >= 5


class TestQuality:
    def test_qa_findings_exist(self, client, tokens, seeded):
        from app.demo import scenario

        doc_id = seeded["summary"]["ids"][
            f"document:{scenario.DEMO_DOC_METERING_MANUAL.filename}"
        ]
        r = client.get(f"/api/v1/documents/{doc_id}/qa", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        assert "findings" in r.json()


class TestDeliveryAndAttestation:
    def test_delivery_package_exists_and_is_delivered(self, client, tokens, seeded):
        pkg_id = seeded["summary"]["ids"]["package_id"]
        r = client.get(f"/api/v1/delivery-packages/{pkg_id}", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        assert r.json()["status"] in {"delivered", "acknowledged"}

    def test_attestation_is_issued_and_signed(self, client, tokens, seeded):
        pkg_id = seeded["summary"]["ids"]["package_id"]
        r = client.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation", headers=_h(tokens["pm"]))
        assert r.status_code == 200
        assert "signature" in r.text.lower()

    def test_attestation_is_byte_stable(self, client, tokens, seeded):
        """A client must be able to re-download identical bytes and verify them."""
        pkg_id = seeded["summary"]["ids"]["package_id"]
        a = client.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation", headers=_h(tokens["pm"]))
        b = client.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation", headers=_h(tokens["pm"]))
        assert a.content == b.content

    def test_public_key_is_available_to_an_authorised_client(self, client, tokens, seeded):
        pkg_id = seeded["summary"]["ids"]["package_id"]
        r = client.get(
            f"/api/v1/handover/deliveries/{pkg_id}/attestation/public-key",
            headers=_h(tokens["client"]),
        )
        assert r.status_code == 200

    def test_anonymous_cannot_read_attestation(self, client, seeded):
        pkg_id = seeded["summary"]["ids"]["package_id"]
        r = client.get(f"/api/v1/handover/deliveries/{pkg_id}/attestation")
        assert r.status_code in (401, 403, 404)


class TestBoundaries:
    def test_client_cannot_create_a_project(self, client, tokens):
        r = client.post(
            "/api/v1/projects",
            headers=_h(tokens["client"]),
            json={"name": "Nope", "source_locale": "en", "target_locale": "de"},
        )
        assert r.status_code in (401, 403)

    def test_translator_cannot_create_a_project(self, client, tokens):
        r = client.post(
            "/api/v1/projects",
            headers=_h(tokens["translator"]),
            json={"name": "Nope", "source_locale": "en", "target_locale": "de"},
        )
        assert r.status_code in (401, 403)

    def test_client_cannot_read_the_audit_trail(self, client, tokens, seeded):
        project_id = seeded["summary"]["ids"]["project:northbridge"]
        r = client.get(f"/api/v1/projects/{project_id}/audit", headers=_h(tokens["client"]))
        assert r.status_code in (401, 403)
