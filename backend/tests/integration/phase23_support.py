"""Build a Phase 23 environment: real app, real services, real SQLite, real HTTP.

The fixture deliberately does **not** pre-build reports. Every test that wants a report drives the same two
steps a deployment does — author a subscription, then invoke the reporting tick — so nothing can pass by
writing a snapshot behind the service's back.

Nothing here seeds a scheduler, starts a thread, or wires a loop: the absence of one is the property under
test.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from app.config import Settings
from app.db.models import Organisation, User
from app.main import create_app
from app.security.auth import hash_password
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Phase23Reporting!2026"

#: The seeded canonical accounts. Using them — rather than inventing users — means the tests exercise the
#: same identities, roles and password policy a deployment has.
EMAILS: dict[str, str] = {
    "admin": "admin@tmu.local",
    "other_admin": "other-admin@p23.local",
    "pm": "pm@tmu.local",
    "reviewer": "reviewer@tmu.local",
    "translator": "translator@tmu.local",
    "client": "client@tmu.local",
}


def phase23_settings(tmp_path: Path, name: str = "phase23.db", **overrides: Any) -> Settings:
    values: dict[str, Any] = dict(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
    )
    values.update(overrides)
    return Settings(**values)


def login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def phase23(tmp_path: Path) -> Iterator[dict[str, Any]]:
    settings = phase23_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        session_factory = app.state.db_manager.session_factory

        # A second tenant, so every "not your organisation" test has a real neighbour to point at.
        with session_factory() as session:
            other_org = Organisation(
                name="Phase 23 Other Tenant", slug=f"p23-other-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email=EMAILS["other_admin"],
                    display_name="Other Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            admin_user_id = session.scalar(select(User.id).where(User.email == EMAILS["admin"]))
            org_id = session.scalar(
                select(User.organisation_id).where(User.email == EMAILS["admin"])
            )
            session.commit()
            other_org_id = other_org.id

        cache: dict[str, dict[str, str]] = {}

        def headers_for(role: str) -> dict[str, str]:
            if role not in cache:
                cache[role] = login(client, EMAILS[role])
            return cache[role]

        yield {
            "client": client,
            "app": app,
            "engine": engine,
            "settings": settings,
            "session_factory": session_factory,
            "headers": headers_for,
            "org_id": org_id,
            "other_org_id": other_org_id,
            "tmp_path": tmp_path,
            "now": _now(),
            "admin_user_id": admin_user_id,
        }


def _now():
    from datetime import UTC, datetime

    return datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


#: The route prefix the whole phase lives under.
SUBSCRIPTIONS = "/api/v1/reports/subscriptions"


def create_subscription(
    env: dict[str, Any],
    *,
    role: str = "admin",
    expect: int = 201,
    **body: Any,
) -> dict[str, Any]:
    """Author a subscription over HTTP, the way the workspace does, and return the created DTO."""
    payload = dict(body)
    payload.setdefault("subscription_key", f"p23-{uuid.uuid4().hex[:10]}")
    payload.setdefault("name", "Monthly executive pack")
    payload.setdefault("description", "Board pack.")
    payload.setdefault("report_kind", "executive")
    payload.setdefault("window_preset", "calendar_month")
    payload.setdefault("cadence", "monthly")
    payload.setdefault("timezone", "UTC")
    payload.setdefault("daily_at", "06:00")
    payload.setdefault("day_of_month", 1)
    payload.setdefault("channels", ["in_app"])
    payload.setdefault("recipient_mode", "explicit")
    payload.setdefault("reason", "Authored for the Phase 23 integration suite.")
    if "recipients" not in payload:
        payload["recipients"] = [env["admin_user_id"]]
    res = env["client"].post(
        f"{SUBSCRIPTIONS}", headers=env["headers"](role), json=payload
    )
    assert res.status_code == expect, res.text
    return res.json()


def run_tick(env: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """Invoke the reporting worker's single pass in-process, exactly as ``--once`` would.

    The CLI is a thin wrapper around this function, so this is the same code path —— including the scope
    lock, the heartbeat and the execution ledger —— with no scheduler and no thread.
    """
    from app.services.report_subscription_service import run_reporting_tick

    return run_reporting_tick(
        session_factory=env["session_factory"],
        settings=env["settings"],
        **kwargs,
    )


def user_id(env: dict[str, Any], email: str) -> str:
    with env["session_factory"]() as session:
        return session.scalar(select(User.id).where(User.email == email))

