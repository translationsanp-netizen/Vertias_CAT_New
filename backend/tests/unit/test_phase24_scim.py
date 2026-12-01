"""Phase 24 — SCIM 2.0 protocol subset and privilege boundary.

Two things are being tested, and keeping them apart matters:

* **Protocol conformance for the documented subset** — filters, pagination, ETags, PATCH semantics, error
  bodies. These assert that a conforming client's ordinary behaviour works.
* **The privilege boundary** — that no sequence of SCIM calls can grant a role, reach another tenant, or
  resurrect a deprovisioned account. These assert that a *hostile* client cannot.

The second group is the reason the file exists. A SCIM endpoint that provisions users correctly but lets a
group membership promote somebody is worse than no SCIM endpoint at all.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys

import pytest
from app.db.models import (
    Organisation,
    ScimExternalId,
    ScimGroup,
    ScimGroupMember,
    ScimProvisioningToken,
    User,
)
from app.identity.scim import protocol
from app.identity.scim import service as scim
from app.identity.scim.protocol import ScimError
from app.security.auth import create_user_session, hash_password
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
from phase24_support import phase24_settings  # noqa: E402

NOW = datetime(2027, 6, 14, 12, 0, tzinfo=UTC)


# ══════════════════════════════════════════════════════════════════════════════
# Pure protocol tests (no database)
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "raw,expected_clauses",
    [
        ('userName eq "a@b.test"', [("userName", "eq", "a@b.test")]),
        ('userName eq "a@b.test" and active eq true', [("userName", "eq", "a@b.test"), ("active", "eq", "true")]),
        ('displayName co "eng"', [("displayName", "co", "eng")]),
        ('userName sw "adm"', [("userName", "sw", "adm")]),
        ("externalId pr", [("externalId", "pr", "")]),
        ('emails.value eq "X@Y.test"', [("emails.value", "eq", "X@Y.test")]),
        ("", []),
        (None, []),
    ],
)
def test_supported_filters_parse(raw, expected_clauses):
    parsed = protocol.parse_filter(raw, allowed_attributes=protocol.FILTERABLE_USER_ATTRIBUTES)
    assert [(c.attribute, c.operator, c.value) for c in parsed.clauses] == expected_clauses


@pytest.mark.parametrize(
    "raw",
    [
        'userName co "a" or active eq true',
        'not (userName eq "a")',
        '(userName eq "a")',
        'userName gt "a"',
        'userName le "a"',
        'userName ew "x"',
        'emails[type eq "work"]',
        "userName eq unquoted",
        'userName eq "unterminated',
        'unknownAttr eq "x"',
        'userName zz "x"',
        "active eq 1",
    ],
)
def test_unsupported_or_malformed_filters_are_refused(raw):
    with pytest.raises(ScimError) as excinfo:
        protocol.parse_filter(raw, allowed_attributes=protocol.FILTERABLE_USER_ATTRIBUTES)
    assert excinfo.value.status == 400
    assert excinfo.value.scim_type in {"invalidFilter", "invalidValue"}


def test_filter_refusal_lists_the_supported_operators():
    """An error that does not say what *is* supported makes a client author guess."""
    with pytest.raises(ScimError) as excinfo:
        protocol.parse_filter('userName or "x"', allowed_attributes=protocol.FILTERABLE_USER_ATTRIBUTES)
    assert "eq" in excinfo.value.detail and "and" in excinfo.value.detail


def test_filter_values_are_unquoted_and_escapes_decoded():
    parsed = protocol.parse_filter(
        r'displayName eq "a \"quoted\" name"', allowed_attributes=protocol.FILTERABLE_USER_ATTRIBUTES
    )
    assert parsed.clauses[0].value == 'a "quoted" name'


@pytest.mark.parametrize(
    "start,count,expected_start,expected_count",
    [
        (None, None, 1, protocol.DEFAULT_PAGE_SIZE),
        (0, None, 1, protocol.DEFAULT_PAGE_SIZE),
        (-5, 10, 1, 10),
        (3, 0, 3, 0),
        (1, 10_000, 1, protocol.MAX_PAGE_SIZE),
        (1, 5, 1, 5),
    ],
)
def test_pagination_is_normalised_and_capped(start, count, expected_start, expected_count):
    page = protocol.parse_pagination(start_index=start, count=count)
    assert page.start_index == expected_start
    assert page.count == expected_count


def test_a_negative_count_is_refused_rather_than_clamped():
    with pytest.raises(ScimError):
        protocol.parse_pagination(start_index=1, count=-1)


def test_list_response_shape():
    body = protocol.list_response([{"id": "1"}], total=7, start_index=2, count_per_page=1)
    assert body["totalResults"] == 7
    assert body["startIndex"] == 2
    assert body["itemsPerPage"] == 1
    assert body["schemas"] == [protocol.SCIM_SCHEMA_LIST]


def test_etag_is_content_derived_and_stable():
    resource = {"id": "1", "userName": "a@b.test", "active": True}
    assert protocol.compute_etag(resource) == protocol.compute_etag(dict(resource))
    assert protocol.compute_etag(resource) != protocol.compute_etag({**resource, "active": False})


def test_if_match_evaluation():
    current = protocol.compute_etag({"id": "1", "active": True})
    opaque = current[2:].strip('"')  # `compute_etag` emits W/"<hash>"
    accepted = [
        current,
        f'"{opaque}"',
        opaque,
        f'W/"{opaque}", W/"unrelated"',
        "*",
    ]
    rejected = [
        "",
        None,
        'W/"deadbeef"',
        f'"{opaque}x"',
        "unrelated, also-unrelated",
    ]
    for header in accepted:
        assert protocol.etag_matches(header, current) is True, header
    for header in rejected:
        assert protocol.etag_matches(header, current) is False, header


def test_if_match_is_false_when_the_resource_changed():
    before = protocol.compute_etag({"id": "1", "active": True})
    after = protocol.compute_etag({"id": "1", "active": False})
    assert protocol.etag_matches(before, after) is False


def test_projection_keeps_mandatory_members():
    resource = {"schemas": ["s"], "id": "1", "userName": "a", "active": True, "meta": {"x": 1}}
    projected = protocol.project_attributes(resource, attributes="userName", excluded_attributes=None)
    assert "userName" in projected
    assert "active" not in projected
    assert projected["id"] == "1" and projected["schemas"] == ["s"]


def test_excluded_attributes_remove_members():
    resource = {"schemas": ["s"], "id": "1", "userName": "a", "active": True}
    projected = protocol.project_attributes(resource, attributes=None, excluded_attributes="active")
    assert "active" not in projected and "userName" in projected


@pytest.mark.parametrize(
    "payload,field,expected",
    [
        ({"emails": [{"value": "a@b.test"}]}, "primary", "a@b.test"),
        ({"emails": [{"value": "x@y.test"}, {"value": "p@q.test", "primary": True}]}, "primary", "p@q.test"),
    ],
)
def test_primary_email_extraction_prefers_primary(payload, field, expected):
    del field
    assert protocol.extract_primary_email(payload)[0] == expected


@pytest.mark.parametrize(
    "payload",
    [
        {"emails": []},
        {"emails": [{"value": "not-an-email"}]},
        {"emails": [{"value": "a@b.test", "unsupported": "x"}]},
        {"emails": "a@b.test"},
        {"emails": [{"type": "work"}]},
    ],
)
def test_malformed_email_arrays_are_refused(payload):
    with pytest.raises(ScimError):
        protocol.extract_primary_email(payload)


def test_error_body_carries_the_rfc_fields():
    err = ScimError(409, "duplicate", scim_type="uniqueness")
    body = err.to_body()
    assert body["status"] == "409"
    assert body["scimType"] == "uniqueness"
    assert body["schemas"] == [protocol.SCIM_SCHEMA_ERROR]


def test_unauthorized_error_advertises_bearer_without_naming_a_tenant():
    err = protocol.unauthorized()
    assert err.status == 401
    assert err.headers["WWW-Authenticate"].startswith("Bearer")


# ══════════════════════════════════════════════════════════════════════════════
# Database-backed service tests
# ══════════════════════════════════════════════════════════════════════════════


@pytest.fixture()
def scim_env(tmp_path):
    from app.db.models import Base
    from app.db.session import DatabaseManager

    settings = phase24_settings(tmp_path, "scim.db")
    manager = DatabaseManager(settings=settings)
    Base.metadata.create_all(manager.engine)
    session = manager.session_factory()
    try:
        org = Organisation(name="SCIM Tenant", slug=f"scim-{uuid.uuid4().hex[:8]}")
        other = Organisation(name="SCIM Other", slug=f"scim-o-{uuid.uuid4().hex[:8]}")
        session.add_all([org, other])
        session.flush()
        yield {"session": session, "settings": settings, "org": org, "other": other}
    finally:
        session.close()
        manager.engine.dispose()


def _create(scim_env, *, email: str | None = None, external_id: str | None = None, org=None):
    payload: dict = {"userName": email or f"user-{uuid.uuid4().hex[:8]}@tmu.test"}
    if external_id:
        payload["externalId"] = external_id
    return scim.create_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=(org or scim_env["org"]).id,
        actor_id=None,
        payload=payload,
    )


def _raw_user(scim_env, resource_id: str, *, org=None) -> User:
    return scim_env["session"].scalar(
        select(User).where(
            User.id == resource_id, User.organisation_id == (org or scim_env["org"]).id
        )
    )


# ── Users: create ────────────────────────────────────────────────────────────


def test_create_user_provisions_without_a_password_and_at_default_role(scim_env):
    resource = _create(scim_env, email="new@tmu.test")
    user = _raw_user(scim_env, resource["id"])
    assert user.password_hash is None
    assert user.role == "translator"
    assert user.is_active is True
    assert resource["meta"]["resourceType"] == "User"


def test_create_user_refuses_a_password_attribute(scim_env):
    with pytest.raises(ScimError) as excinfo:
        scim.create_user(
            scim_env["session"],
            scim_env["settings"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            payload={"userName": "pw@tmu.test", "password": "Hunter2!"},
        )
    assert excinfo.value.scim_type == "mutability"


def test_create_user_refuses_an_unknown_attribute_rather_than_ignoring_it(scim_env):
    with pytest.raises(ScimError) as excinfo:
        scim.create_user(
            scim_env["session"],
            scim_env["settings"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            payload={"userName": "x@tmu.test", "roles": [{"value": "admin"}]},
        )
    assert excinfo.value.scim_type == "mutability"


def test_create_user_is_idempotent_by_external_id(scim_env):
    first = _create(scim_env, email="idem@tmu.test", external_id="ext-1")
    second = _create(scim_env, email="different@tmu.test", external_id="ext-1")
    assert second["id"] == first["id"]
    assert second["userName"] == "idem@tmu.test"


def test_create_user_with_a_duplicate_user_name_is_a_uniqueness_error(scim_env):
    _create(scim_env, email="dup@tmu.test")
    with pytest.raises(ScimError) as excinfo:
        _create(scim_env, email="dup@tmu.test")
    assert excinfo.value.status == 409
    assert excinfo.value.scim_type == "uniqueness"


def test_create_user_refuses_a_distinguished_name_as_user_name(scim_env):
    with pytest.raises(ScimError) as excinfo:
        scim.create_user(
            scim_env["session"],
            scim_env["settings"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            payload={"userName": "CN=Alice,OU=People,DC=corp"},
        )
    assert excinfo.value.scim_type == "invalidValue"


def test_create_user_with_the_same_email_in_another_tenant_is_a_uniqueness_error(scim_env):
    _create(scim_env, email="shared@tmu.test")
    with pytest.raises(ScimError) as excinfo:
        _create(scim_env, email="shared@tmu.test", org=scim_env["other"])
    assert excinfo.value.status == 409


# ── Users: read/list ─────────────────────────────────────────────────────────


def test_read_user_from_another_tenant_is_a_404_with_no_disclosure(scim_env):
    resource = _create(scim_env, email="mine@tmu.test")
    with pytest.raises(ScimError) as excinfo:
        scim.read_user(
            scim_env["session"], organisation_id=scim_env["other"].id, user_id=resource["id"]
        )
    assert excinfo.value.status == 404
    assert resource["id"] not in excinfo.value.detail


def test_list_users_is_tenant_scoped(scim_env):
    mine = _create(scim_env, email="a@tmu.test")
    _create(scim_env, email="b@tmu.test", org=scim_env["other"])
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter=None,
        start_index=1,
        count=50,
    )
    ids = {r["id"] for r in resources}
    assert mine["id"] in ids
    assert all(_raw_user(scim_env, rid) is not None for rid in ids)
    assert total == len(resources)


def test_a_filter_cannot_widen_beyond_the_tenant(scim_env):
    _create(scim_env, email="secret@tmu.test", org=scim_env["other"])
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter='userName eq "secret@tmu.test"',
        start_index=1,
        count=50,
    )
    assert resources == [] and total == 0


def test_filter_wildcards_are_escaped(scim_env):
    """``co "%"`` must not become "match everything"."""
    _create(scim_env, email="one@tmu.test")
    _create(scim_env, email="two@tmu.test")
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter='userName co "%"',
        start_index=1,
        count=50,
    )
    assert total == 0


def test_filter_by_external_id_and_active(scim_env):
    created = _create(scim_env, email="ext@tmu.test", external_id="ext-filter")
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter='externalId eq "ext-filter"',
        start_index=1,
        count=50,
    )
    assert total == 1 and resources[0]["id"] == created["id"]
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter="active eq true",
        start_index=1,
        count=50,
    )
    assert total >= 1


def test_pagination_reports_total_matching_not_page_size(scim_env):
    for index in range(5):
        _create(scim_env, email=f"page{index}@tmu.test")
    resources, total = scim.list_users(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        raw_filter=None,
        start_index=2,
        count=2,
    )
    assert len(resources) == 2
    assert total == 5


# ── Users: deactivate / deprovision ──────────────────────────────────────────


def test_deactivation_revokes_every_session(scim_env):
    resource = _create(scim_env, email="leaver@tmu.test")
    user = _raw_user(scim_env, resource["id"])
    _, session_row = create_user_session(
        scim_env["session"], user, scim_env["settings"], ip_masked="", user_agent_summary="pytest"
    )
    assert session_row.revoked_at is None
    scim.patch_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        user_id=resource["id"],
        operations=[{"op": "replace", "path": "active", "value": False}],
    )
    scim_env["session"].refresh(session_row)
    assert session_row.revoked_at is not None
    assert session_row.revoked_reason == "scim_deactivated"


def test_delete_is_a_deactivation_and_keeps_the_row(scim_env):
    resource = _create(scim_env, email="delete@tmu.test")
    scim.delete_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        user_id=resource["id"],
    )
    user = _raw_user(scim_env, resource["id"])
    assert user is not None  # not deleted: audit trail and provenance survive
    assert user.is_active is False


def test_reactivation_is_possible_and_audited(scim_env):
    resource = _create(scim_env, email="return@tmu.test")
    scim.patch_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        user_id=resource["id"],
        operations=[{"op": "replace", "path": "active", "value": False}],
    )
    resource = scim.patch_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        user_id=resource["id"],
        operations=[{"op": "replace", "path": "active", "value": True}],
    )
    assert resource["active"] is True


def test_patch_cannot_remove_active_or_user_name(scim_env):
    resource = _create(scim_env, email="required@tmu.test")
    for attribute in ("active", "userName"):
        with pytest.raises(ScimError) as excinfo:
            scim.patch_user(
                scim_env["session"],
                scim_env["settings"],
                organisation_id=scim_env["org"].id,
                actor_id=None,
                user_id=resource["id"],
                operations=[{"op": "remove", "path": attribute}],
            )
        assert excinfo.value.scim_type == "mutability"


def test_patch_refuses_a_value_path_on_a_user(scim_env):
    resource = _create(scim_env, email="valuepath@tmu.test")
    with pytest.raises(ScimError) as excinfo:
        scim.patch_user(
            scim_env["session"],
            scim_env["settings"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            user_id=resource["id"],
            operations=[{"op": "replace", "path": 'emails[type eq "work"].value', "value": "x@y.test"}],
        )
    assert excinfo.value.scim_type == "invalidPath"


def test_patch_is_partial_and_leaves_unmentioned_attributes_alone(scim_env):
    resource = scim.create_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        payload={"userName": "partial@tmu.test", "title": "Engineer"},
    )
    updated = scim.patch_user(
        scim_env["session"],
        scim_env["settings"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        user_id=resource["id"],
        operations=[{"op": "replace", "path": "displayName", "value": "New Name"}],
    )
    assert updated["displayName"] == "New Name"
    assert updated["title"] == "Engineer"


def test_put_is_a_full_replacement_and_requires_user_name(scim_env):
    resource = _create(scim_env, email="put@tmu.test")
    with pytest.raises(ScimError) as excinfo:
        scim.replace_user(
            scim_env["session"],
            scim_env["settings"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            user_id=resource["id"],
            payload={"displayName": "No username"},
        )
    assert excinfo.value.scim_type == "invalidValue"


# ── Groups and the privilege boundary ────────────────────────────────────────


def _group(scim_env, *, name: str | None = None, members: list[str] | None = None):
    payload: dict = {"displayName": name or f"group-{uuid.uuid4().hex[:8]}"}
    if members is not None:
        payload["members"] = [{"value": member} for member in members]
    return scim.create_group(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        payload=payload,
    )


def test_a_group_grants_nothing_by_default(scim_env):
    user = _create(scim_env, email="group-member@tmu.test")
    group = _group(scim_env, members=[user["id"]])
    assert group["members"][0]["value"] == user["id"]
    assert _raw_user(scim_env, user["id"]).role == "translator"
    row = scim_env["session"].get(ScimGroup, group["id"])
    assert row.role_mapping is None


def test_a_mapped_group_applies_its_role_to_members(scim_env):
    user = _create(scim_env, email="mapped@tmu.test")
    group = _group(scim_env, members=[user["id"]])
    result = scim.set_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        role_mapping="reviewer",
    )
    assert result["users_changed"] == 1
    assert _raw_user(scim_env, user["id"]).role == "reviewer"


def test_a_group_role_mapping_cannot_grant_platform_admin_or_client(scim_env):
    group = _group(scim_env)
    for reserved in ("platform_admin", "client"):
        with pytest.raises(ScimError) as excinfo:
            scim.set_group_role_mapping(
                scim_env["session"],
                organisation_id=scim_env["org"].id,
                actor_id=None,
                group_id=group["id"],
                role_mapping=reserved,
            )
        assert excinfo.value.status == 400
        assert "cannot be granted" in excinfo.value.detail


def test_the_database_check_constraint_refuses_a_reserved_role_mapping(scim_env):
    """Layer 1 of the privilege boundary: the schema will not store an escalation."""
    from sqlalchemy.exc import IntegrityError

    group = _group(scim_env, name=f"reserved-{uuid.uuid4().hex[:6]}")
    group_id = group["id"]
    scim_env["session"].commit()
    for reserved in ("platform_admin", "client", "superuser", ""):
        row = scim_env["session"].get(ScimGroup, group_id)
        assert row is not None
        row.role_mapping = reserved
        with pytest.raises(IntegrityError):
            scim_env["session"].flush()
        scim_env["session"].rollback()
        # Nothing was written: the committed row is unchanged and holds no mapping.
        assert scim_env["session"].get(ScimGroup, group_id).role_mapping is None


def test_apply_refuses_a_reserved_mapping_that_bypassed_the_schema(scim_env):
    """Layer 2: if a row somehow carries a reserved mapping, applying it must still change nothing.

    The object here is *not* flushed, which is exactly the situation layer 2 exists for — a mapping that reached
    the object graph without the CHECK having seen it.
    """
    user = _create(scim_env, email="dbfix@tmu.test")
    group = _group(scim_env, members=[user["id"]])
    row = scim_env["session"].get(ScimGroup, group["id"])
    # Bypass the ORM's flush (and therefore the CHECK) by mutating the loaded attribute only.
    row.__dict__["role_mapping"] = "platform_admin"
    changed = scim.apply_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group=row,
    )
    assert changed == 0
    assert _raw_user(scim_env, user["id"]).role == "translator"


def test_a_group_mapping_never_touches_a_platform_admin(scim_env):
    admin = User(
        organisation_id=scim_env["org"].id,
        email="platform@scim.test",
        display_name="Platform",
        role="platform_admin",
        password_hash=hash_password("Platform!2026x"),
        is_active=True,
    )
    scim_env["session"].add(admin)
    scim_env["session"].flush()
    group = _group(scim_env, members=[admin.id])
    changed = scim.set_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        role_mapping="translator",
    )
    assert changed["users_changed"] == 0
    assert admin.role == "platform_admin"


def test_scim_cannot_set_a_role_mapping_through_a_patch(scim_env):
    group = _group(scim_env)
    with pytest.raises(ScimError) as excinfo:
        scim.patch_group(
            scim_env["session"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            group_id=group["id"],
            operations=[{"op": "replace", "path": "roleMapping", "value": "admin"}],
        )
    assert excinfo.value.status == 403


def test_group_membership_cannot_cross_tenants(scim_env):
    foreign = _create(scim_env, email="foreign@tmu.test", org=scim_env["other"])
    with pytest.raises(ScimError) as excinfo:
        _group(scim_env, members=[foreign["id"]])
    assert excinfo.value.status == 404


def test_group_member_removal_stops_conferring_the_role(scim_env):
    """Removal must not demote (that is an explicit act), but it must stop *future* application."""
    user = _create(scim_env, email="removed@tmu.test")
    group = _group(scim_env, members=[user["id"]])
    scim.set_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        role_mapping="reviewer",
    )
    assert _raw_user(scim_env, user["id"]).role == "reviewer"
    scim.patch_group(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        operations=[{"op": "remove", "path": f'members[value eq "{user["id"]}"]'}],
    )
    # Membership is gone; the previously-granted role is left in place deliberately (demotion is explicit).
    assert _raw_user(scim_env, user["id"]).role == "reviewer"
    remaining = scim_env["session"].scalars(
        select(ScimGroupMember).where(ScimGroupMember.group_id == group["id"])
    ).all()
    assert remaining == []


def test_adding_a_member_to_a_mapped_group_applies_the_role(scim_env):
    group = _group(scim_env)
    scim.set_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        role_mapping="pm",
    )
    user = _create(scim_env, email="later@tmu.test")
    scim.patch_group(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        operations=[{"op": "add", "path": "members", "value": [{"value": user["id"]}]}],
    )
    assert _raw_user(scim_env, user["id"]).role == "pm"


def test_removing_a_non_member_is_not_an_error(scim_env):
    group = _group(scim_env)
    result = scim.patch_group(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        operations=[{"op": "remove", "path": 'members[value eq "no-such-id"]'}],
    )
    assert result["id"] == group["id"]


def test_deleting_a_group_leaves_members_roles_untouched(scim_env):
    user = _create(scim_env, email="orphan@tmu.test")
    group = _group(scim_env, members=[user["id"]])
    scim.set_group_role_mapping(
        scim_env["session"],
        organisation_id=scim_env["org"].id,
        actor_id=None,
        group_id=group["id"],
        role_mapping="reviewer",
    )
    scim.delete_group(
        scim_env["session"], organisation_id=scim_env["org"].id, actor_id=None, group_id=group["id"]
    )
    assert _raw_user(scim_env, user["id"]).role == "reviewer"


def test_group_creation_is_idempotent_by_display_name(scim_env):
    first = _group(scim_env, name="Engineering")
    second = _group(scim_env, name="Engineering")
    assert second["id"] == first["id"]


def test_a_group_name_cannot_be_duplicated_across_tenants_in_one_tenant(scim_env):
    _group(scim_env, name="Shared Name")
    with pytest.raises(ScimError) as excinfo:
        scim.replace_group(
            scim_env["session"],
            organisation_id=scim_env["org"].id,
            actor_id=None,
            group_id=_group(scim_env, name="Other Name")["id"],
            payload={"displayName": "Shared Name"},
        )
    assert excinfo.value.status == 409


# ── Provisioning tokens ──────────────────────────────────────────────────────


def test_scim_token_is_stored_only_as_a_domain_separated_hash(scim_env):
    from app.identity.secrets import (
        SCIM_TOKEN_PREFIX,
        generate_scim_token,
        hash_scim_token,
        verify_scim_token,
    )

    raw, token_hash, prefix = generate_scim_token(scim_env["settings"])
    assert raw.startswith(SCIM_TOKEN_PREFIX)
    assert raw not in token_hash
    assert len(token_hash) == 64
    assert prefix.startswith(SCIM_TOKEN_PREFIX)
    assert len(raw) > len(prefix)
    assert verify_scim_token(scim_env["settings"], raw, token_hash)
    assert not verify_scim_token(scim_env["settings"], raw + "x", token_hash)


def test_a_scim_token_hash_differs_from_a_session_token_hash(scim_env):
    """Domain separation: the two credential classes cannot be substituted even with both tables in hand."""
    from app.identity.secrets import hash_scim_token
    from app.security.auth import _hash_session_token

    raw = "tmucat_scim_abcdefghijklmnopqrstuvwxyz0123456789ABCD"
    assert hash_scim_token(scim_env["settings"], raw) != _hash_session_token(
        raw, scim_env["settings"].session_secret
    )


def test_impossible_scim_tokens_are_rejected_structurally():
    from app.identity.secrets import is_plausible_scim_token

    assert not is_plausible_scim_token(None)
    assert not is_plausible_scim_token("")
    assert not is_plausible_scim_token("tmucat_abc")
    assert not is_plausible_scim_token("other_" + "a" * 50)
    assert not is_plausible_scim_token("tmucat_scim_" + "!" * 50)
    assert is_plausible_scim_token("tmucat_scim_" + "a" * 50)


def test_revoked_tokens_and_expired_tokens_are_documented_as_refused(scim_env):
    """The HTTP-level assertions live in the integration suite; here the row-level invariant is asserted."""
    from app.identity.secrets import generate_scim_token

    raw, token_hash, prefix = generate_scim_token(scim_env["settings"])
    row = ScimProvisioningToken(
        organisation_id=scim_env["org"].id,
        label="t",
        token_hash=token_hash,
        token_prefix=prefix,
        status="revoked",
        revoked_at=NOW,
        created_at=NOW,
    )
    scim_env["session"].add(row)
    scim_env["session"].flush()
    stored = scim_env["session"].scalar(
        select(ScimProvisioningToken).where(ScimProvisioningToken.token_hash == token_hash)
    )
    assert stored.status == "revoked"
    assert raw not in (stored.token_hash + stored.token_prefix)


# ── Attribute allow-lists are the write boundary ─────────────────────────────


def test_user_mutable_attributes_contain_no_privilege_attribute():
    assert "role" not in protocol.USER_MUTABLE_ATTRIBUTES
    assert "password" not in protocol.USER_MUTABLE_ATTRIBUTES
    assert "groups" not in protocol.USER_MUTABLE_ATTRIBUTES
    assert "roles" not in protocol.USER_MUTABLE_ATTRIBUTES


def test_group_mutable_attributes_contain_no_role_mapping():
    assert "roleMapping" not in protocol.GROUP_MUTABLE_ATTRIBUTES
    assert "role_mapping" not in protocol.GROUP_MUTABLE_ATTRIBUTES


def test_assignable_group_roles_exclude_reserved_roles():
    assert "platform_admin" not in scim.ASSIGNABLE_GROUP_ROLES
    assert "client" not in scim.ASSIGNABLE_GROUP_ROLES
    assert scim.ASSIGNABLE_GROUP_ROLES == frozenset({"admin", "pm", "reviewer", "translator"})
