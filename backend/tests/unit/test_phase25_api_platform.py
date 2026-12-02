"""Phase 25 — API platform: credentials, scopes, rate limits, idempotency (unit + integration).

These run against a real application and a real database (SQLite via ``create_all``). The PostgreSQL-specific
behaviour — concurrent bucket upserts, ``SKIP LOCKED`` claiming, the migration path and its downgrade — is
exercised in ``tests/postgres/test_postgresql16_api_platform.py``, because a SQLite test cannot honestly claim to
have proven it.

The ten acceptance criteria of ``docs/phase25-api-platform-design.md`` are mapped one-to-one to test classes below;
each class docstring names the criterion it defends.
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.api_platform.idempotency import request_fingerprint
from app.api_platform.rate_limit import check_rate_limits
from app.api_platform.scopes import (
    API_CREDENTIAL_SCOPES,
    expand_scopes,
    has_scope,
    missing_scopes,
    parse_scopes,
    serialise_scopes,
)
from app.api_platform.secrets import (
    API_TOKEN_PREFIX,
    generate_api_token,
    hash_api_token,
    is_plausible_api_token,
    verify_api_token,
)
from app.config import Settings
from app.db.models import (
    ApiCredential,
    ApiIdempotencyRecord,
    ApiRateLimitBucket,
    utcnow,
)
from app.identity.secrets import hash_scim_token

# The Phase 25 support module lives beside the integration fixtures, as the Phase 24 one does.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
from phase25_support import (
    CREDENTIAL_HASH_SECRET_V1,
    CREDENTIAL_HASH_SECRET_V2,
    PASSWORD,
    Phase25Env,
    bearer,
    insert_credential,
    issue_credential,
    login_admin,
    make_second_organisation,
    phase25_settings,
)

# `phase25_env` is registered by `tests/unit/conftest.py`; the helpers below are what each module calls directly.


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 2 — hash-only storage, one-time reveal, terminal revocation
# ══════════════════════════════════════════════════════════════════════════════


class TestCredentialSecretHandling:
    """Criterion 2: a credential is stored as a hash, revealed once, and revocation is terminal."""

    def test_token_is_returned_once_and_never_persisted(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["projects:read"])
        raw = reveal["token"]
        assert raw.startswith(API_TOKEN_PREFIX)

        # The raw value appears in no column of the row, and the hash is what is stored.
        with env.session_factory() as session:
            row = session.scalar(select(ApiCredential).where(ApiCredential.id == reveal["credential"]["id"]))
            assert row is not None
            assert row.token_hash != raw
            assert len(row.token_hash) == 64
            assert row.token_hash == hash_api_token(env.settings, raw)
            for column in ApiCredential.__table__.columns:
                value = getattr(row, column.name)
                if isinstance(value, str):
                    assert raw not in value, f"raw token found in column {column.name}"

    def test_raw_token_is_absent_from_the_audit_trail(self, phase25_env: Phase25Env) -> None:
        """An audit trail that records a credential is a second credential store."""
        env = phase25_env
        reveal = issue_credential(env, scopes=["quality:read"])
        raw = reveal["token"]
        with env.session_factory() as session:
            from app.db.models import AuditEvent

            rows = list(session.scalars(select(AuditEvent)))
            assert rows, "the mutation must be audited"
            blob = json.dumps([{"m": r.metadata_json, "s": r.summary} for r in rows], default=str)
            assert raw not in blob
            assert reveal["credential"]["token_prefix"] in blob  # the prefix *is* recorded

    def test_reveal_is_the_only_response_that_carries_the_token(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["projects:read"])
        raw = reveal["token"]
        admin = login_admin(env.client)
        listing = env.client.get("/api/v1/api-platform/credentials", headers=admin)
        assert listing.status_code == 200
        assert raw not in listing.text
        assert "token" not in listing.json()["credentials"][0]

    def test_revocation_is_terminal_and_revoking_twice_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["projects:read"])
        admin = login_admin(env.client)
        credential_id = reveal["credential"]["id"]

        first = env.client.post(
            f"/api/v1/api-platform/credentials/{credential_id}/revoke",
            json={"reason": "rotation complete"},
            headers=admin,
        )
        assert first.status_code == 200, first.text
        assert first.json()["credential"]["status"] == "revoked"
        assert first.json()["credential"]["revoked_at"] is not None

        second = env.client.post(
            f"/api/v1/api-platform/credentials/{credential_id}/revoke",
            json={"reason": "again"},
            headers=admin,
        )
        assert second.status_code == 409
        assert second.json()["error_code"] == "API_CREDENTIAL_INVALID"

        # The revoked credential no longer authenticates, and the failure is the same generic 401 an unknown
        # token produces: a holder must not learn that the token used to be real.
        denied = env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"]))
        assert denied.status_code == 401
        assert denied.json()["error_code"] == "API_CREDENTIAL_INVALID"

    def test_rotation_creates_a_new_credential_rather_than_mutating(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        admin = login_admin(env.client)
        old = issue_credential(env, scopes=["projects:read"], label="before rotation")
        new = issue_credential(env, scopes=["projects:read"], label="after rotation")
        assert old["credential"]["id"] != new["credential"]["id"]

        env.client.post(
            f"/api/v1/api-platform/credentials/{old['credential']['id']}/revoke",
            json={"reason": "rotated"},
            headers=admin,
        )
        assert env.client.get("/api/v1/api/whoami", headers=bearer(old["token"])).status_code == 401
        assert env.client.get("/api/v1/api/whoami", headers=bearer(new["token"])).status_code == 200

        # The old row still exists with its original hash, so the history is answerable.
        with env.session_factory() as session:
            row = session.scalar(select(ApiCredential).where(ApiCredential.id == old["credential"]["id"]))
            assert row is not None and row.status == "revoked"

    def test_expired_credential_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        _row, raw = insert_credential(
            env, scopes="projects:read", expires_at=utcnow() - timedelta(minutes=1)
        )
        response = env.client.get("/api/v1/api/whoami", headers=bearer(raw))
        assert response.status_code == 401

    def test_malformed_and_unknown_tokens_are_indistinguishable(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        missing = env.client.get("/api/v1/api/whoami")
        malformed = env.client.get("/api/v1/api/whoami", headers=bearer("not-a-token"))
        unknown = env.client.get(
            "/api/v1/api/whoami", headers=bearer(f"{API_TOKEN_PREFIX}{'A' * 43}")
        )
        assert missing.status_code == malformed.status_code == unknown.status_code == 401
        bodies = {json.dumps(r.json()["message"]) for r in (missing, malformed, unknown)}
        assert len(bodies) == 1, "the refusal body must not distinguish failure modes"


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 3 — the closed scope vocabulary
# ══════════════════════════════════════════════════════════════════════════════


class TestScopeVocabulary:
    """Criterion 3: scopes are a closed vocabulary, enforced in application logic *and* PostgreSQL."""

    def test_vocabulary_is_closed_and_has_no_wildcard(self) -> None:
        assert "*" not in API_CREDENTIAL_SCOPES
        assert "admin" not in API_CREDENTIAL_SCOPES
        assert len(API_CREDENTIAL_SCOPES) == 12
        # The ORM metadata, the application vocabulary and the migration must agree.
        from app.api_platform.scopes import API_CREDENTIAL_SCOPES as app_scopes
        from app.db.models import API_CREDENTIAL_SCOPES as model_scopes

        assert frozenset(app_scopes) == model_scopes

    @pytest.mark.parametrize(
        "value", ["tm:admin", "ADMIN", "*", "tm:read:everything", "projects", "tm:rea"]
    )
    def test_unknown_scopes_are_rejected(self, value: str) -> None:
        """An unknown scope raises rather than being dropped: a silently dropped scope looks granted."""
        with pytest.raises(ValueError):
            parse_scopes(value)

    @pytest.mark.parametrize(("value", "expected"), [("", ()), (" tm:read", ("tm:read",)), ("tm:read ", ("tm:read",))])
    def test_parsing_normalises_whitespace_but_never_invents_a_scope(
        self, value: str, expected: tuple[str, ...]
    ) -> None:
        """`parse_scopes` normalises; strictness about the *stored* form is the database's job (see Criterion 3)."""
        assert parse_scopes(value) == expected

    def test_write_implies_read(self) -> None:
        assert has_scope(["tm:write"], "tm:read")
        assert "tm:read" in expand_scopes(["tm:write"])
        # ...and not the other way round.
        assert not has_scope(["tm:read"], "tm:write")

    def test_serialisation_is_order_independent(self) -> None:
        assert serialise_scopes(["tm:write", "projects:read", "tm:write"]) == serialise_scopes(
            ["projects:read", "tm:write"]
        )

    def test_missing_scopes_reports_only_what_is_absent(self) -> None:
        assert missing_scopes(["tm:read"], ["tm:read", "glossary:write"]) == ("glossary:write",)

    def test_creating_a_credential_with_an_unknown_scope_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        response = env.client.post(
            "/api/v1/api-platform/credentials",
            json={"label": "bad", "scopes": ["tm:read", "tm:superuser"], "expires_in_days": 7},
            headers=login_admin(env.client),
        )
        assert response.status_code == 400
        # Nothing was written.
        with env.session_factory() as session:
            assert session.scalar(select(func.count(ApiCredential.id))) == 0

    def test_a_credential_with_no_scopes_cannot_be_created(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        response = env.client.post(
            "/api/v1/api-platform/credentials",
            json={"label": "empty", "scopes": [], "expires_in_days": 7},
            headers=login_admin(env.client),
        )
        assert response.status_code == 422  # rejected by the request model's min_length

    def test_scope_enforcement_returns_the_platform_error_envelope(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        response = env.client.get("/api/v1/api/projects", headers=bearer(reveal["token"]))
        assert response.status_code == 403
        body = response.json()
        assert body["error_code"] == "API_SCOPE_DENIED"
        assert body["diagnostics"]["required_scopes"] == ["projects:read"]
        # The refusal names no organisation and no other credential.
        assert "organisation" not in json.dumps(body["diagnostics"])

    def test_present_scope_is_sufficient_and_rate_headers_are_present(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["projects:read"])
        response = env.client.get("/api/v1/api/projects", headers=bearer(reveal["token"]))
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Limit"] == "10"
        assert int(response.headers["X-RateLimit-Remaining"]) >= 0


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 1 — tenant isolation
# ══════════════════════════════════════════════════════════════════════════════


class TestTenantIsolation:
    """Criterion 1: no credential reaches another tenant's data, and a foreign id is indistinguishable."""

    def test_a_credential_only_reads_its_own_tenants_projects(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        other_org = make_second_organisation(env)
        from app.db.models import Project

        with env.session_factory() as session:
            session.add(
                Project(
                    organisation_id=other_org,
                    name="Other tenant project",
                    source_locale="en",
                    target_locale="fr",
                )
            )
            session.add(
                Project(
                    organisation_id=env.organisation_id,
                    name="Own tenant project",
                    source_locale="en",
                    target_locale="de",
                )
            )
            session.commit()

        reveal = issue_credential(env, scopes=["projects:read"])
        response = env.client.get("/api/v1/api/projects", headers=bearer(reveal["token"]))
        assert response.status_code == 200
        names = [item["name"] for item in response.json()["items"]]
        assert names == ["Own tenant project"]
        assert response.json()["total"] == 1

    def test_another_tenants_credential_cannot_be_administered(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        other_org = make_second_organisation(env)
        foreign_row, _raw = insert_credential(
            env, scopes="projects:read", organisation_id=other_org, label="foreign"
        )
        admin = login_admin(env.client)

        # Listing shows only this tenant's credentials.
        listing = env.client.get("/api/v1/api-platform/credentials", headers=admin)
        ids = [item["id"] for item in listing.json()["credentials"]]
        assert foreign_row.id not in ids

        # Revoking it is a 404, identical to an id that never existed.
        revoke = env.client.post(
            f"/api/v1/api-platform/credentials/{foreign_row.id}/revoke",
            json={"reason": "attempt"},
            headers=admin,
        )
        assert revoke.status_code == 404
        nonexistent = env.client.post(
            "/api/v1/api-platform/credentials/does-not-exist/revoke",
            json={"reason": "attempt"},
            headers=admin,
        )
        assert revoke.json()["message"] == nonexistent.json()["message"]

        # And the foreign credential is untouched.
        with env.session_factory() as session:
            row = session.scalar(select(ApiCredential).where(ApiCredential.id == foreign_row.id))
            assert row is not None and row.status == "active"

    def test_a_credential_cannot_authenticate_into_another_tenants_data_via_query(
        self, phase25_env: Phase25Env
    ) -> None:
        """The organisation id is taken from the credential row, never from the request."""
        env = phase25_env
        other_org = make_second_organisation(env)
        from app.db.models import Project

        with env.session_factory() as session:
            session.add(
                Project(
                    organisation_id=other_org,
                    name="Secret project",
                    source_locale="en",
                    target_locale="fr",
                )
            )
            session.commit()

        reveal = issue_credential(env, scopes=["projects:read"])
        # Even naming the other tenant explicitly, the handler ignores it.
        response = env.client.get(
            f"/api/v1/api/projects?organisation_id={other_org}", headers=bearer(reveal["token"])
        )
        assert response.status_code == 200
        assert response.json()["items"] == []


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 7 — tenant-isolated rate limiting, fail closed
# ══════════════════════════════════════════════════════════════════════════════


class TestRateLimiting:
    """Criterion 7: per-credential and per-tenant limits, with no tenant affecting another."""

    def test_the_per_credential_limit_is_enforced(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        statuses = [
            env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"])).status_code
            for _ in range(12)
        ]
        # The configured limit is 10 per 60-second window.
        assert statuses[:10] == [200] * 10
        assert statuses[10] == statuses[11] == 429

    def test_the_over_limit_response_is_the_platform_envelope(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        for _ in range(10):
            env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"]))
        response = env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"]))
        assert response.status_code == 429
        body = response.json()
        assert body["error_code"] == "API_RATE_LIMITED"
        assert body["retryable"] is True
        assert body["diagnostics"]["limit"] == 10

    def test_one_credential_cannot_exhaust_another(self, phase25_env: Phase25Env) -> None:
        """Per-credential isolation: burning one credential's budget leaves its sibling's intact."""
        env = phase25_env
        first = issue_credential(env, scopes=["tm:read"], label="first")
        second = issue_credential(env, scopes=["tm:read"], label="second")
        for _ in range(11):
            env.client.get("/api/v1/api/whoami", headers=bearer(first["token"]))
        assert env.client.get("/api/v1/api/whoami", headers=bearer(first["token"])).status_code == 429
        assert env.client.get("/api/v1/api/whoami", headers=bearer(second["token"])).status_code == 200

    def test_a_different_tenant_has_an_independent_organisation_budget(
        self, phase25_env: Phase25Env
    ) -> None:
        """Per-organisation isolation: one tenant's noise cannot throttle another tenant."""
        env = phase25_env
        other_org = make_second_organisation(env)
        own = issue_credential(env, scopes=["tm:read"])
        # Three credentials in the *other* tenant, together exceeding its own organisation limit of 25.
        foreign = [
            insert_credential(env, scopes="tm:read", organisation_id=other_org, label=f"f{i}")
            for i in range(3)
        ]
        for _row, raw in foreign:
            for _ in range(9):
                env.client.get("/api/v1/api/whoami", headers=bearer(raw))

        # The other tenant is now over its organisation limit...
        blocked = env.client.get("/api/v1/api/whoami", headers=bearer(foreign[0][1]))
        assert blocked.status_code == 429

        # ...and this tenant is entirely unaffected.
        assert env.client.get("/api/v1/api/whoami", headers=bearer(own["token"])).status_code == 200

    def test_bucket_keys_are_digests_not_identifiers(self, phase25_env: Phase25Env) -> None:
        """The bucket table must not reveal which tenant a row belongs to."""
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"]))
        with env.session_factory() as session:
            buckets = list(session.scalars(select(ApiRateLimitBucket)))
            assert buckets
            for bucket in buckets:
                assert len(bucket.bucket_key) == 64
                assert env.organisation_id not in bucket.bucket_key
                assert reveal["credential"]["id"] not in bucket.bucket_key

    def test_an_unauthenticated_caller_consumes_no_quota(self, phase25_env: Phase25Env) -> None:
        """The rate limit is charged only after authentication, so it cannot be used to exhaust a tenant."""
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        for _ in range(30):
            env.client.get("/api/v1/api/whoami", headers=bearer("bogus-token"))
        with env.session_factory() as session:
            assert session.scalar(select(func.count(ApiRateLimitBucket.id))) in (0, None)
        assert env.client.get("/api/v1/api/whoami", headers=bearer(reveal["token"])).status_code == 200

    def test_expired_buckets_are_purgeable(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        from app.api_platform.rate_limit import purge_expired_buckets

        with env.session_factory() as session:
            session.add(
                ApiRateLimitBucket(
                    scope="credential",
                    bucket_key="a" * 64,
                    window_key=1,
                    request_count=1,
                    expires_at=utcnow() - timedelta(hours=1),
                )
            )
            session.commit()
            removed = purge_expired_buckets(session, settings=env.settings)
            session.commit()
            assert removed == 1
            assert session.scalar(select(func.count(ApiRateLimitBucket.id))) == 0

    def test_the_limiter_counts_within_a_window_and_resets_after_it(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        with _session(env) as session:
            decision_now = check_rate_limits(
                session, settings=env.settings, credential_id="c1", organisation_id="o1", now=1000.0
            )
            session.commit()
        assert decision_now.allowed and decision_now.remaining == 9

        # A later window is a fresh budget, which is the documented fixed-window trade-off.
        with _session(env) as session:
            later = check_rate_limits(
                session,
                settings=env.settings,
                credential_id="c1",
                organisation_id="o1",
                now=1000.0 + env.settings.api_rate_limit_window_seconds + 1,
            )
            session.commit()
        assert later.allowed and later.remaining == 9


def _session(env: Phase25Env):
    """A session for direct service calls. Callers must close it, so no write lock is held across assertions."""
    return env.session_factory()


class TestRateLimitConfigurationFailsClosed:
    """Criterion 7 (fail-closed half): an unusable limit refuses to start; it never silently disables."""

    def test_enabling_the_platform_without_rate_limiting_is_refused(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="requires TMU_CAT_API_RATE_LIMIT_ENABLED"):
            phase25_settings(tmp_path, api_rate_limit_enabled=False)

    def test_a_zero_limit_is_refused(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="TMU_CAT_API_RATE_LIMIT_PER_CREDENTIAL"):
            phase25_settings(tmp_path, api_rate_limit_per_credential=0)

    def test_a_credential_limit_above_the_organisation_limit_is_refused(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="cannot exceed"):
            phase25_settings(tmp_path, api_rate_limit_per_credential=100, api_rate_limit_per_organisation=50)

    def test_a_retention_shorter_than_the_window_is_refused(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="RETENTION_SECONDS"):
            phase25_settings(tmp_path, api_rate_limit_window_seconds=600, api_rate_limit_retention_seconds=60)

    def test_a_deployment_without_a_dedicated_bucket_key_is_refused(self, tmp_path) -> None:
        """A dedicated bucket key is required — the *login* key is not a substitute for it.

        The old rule required ``login_rate_limit_hmac_secret`` and then derived bucket keys from
        ``session_secret``: a real requirement on one variable and a silent fallback to another. This asserts the
        rule that actually matches the code path.
        """
        with pytest.raises(ValueError, match="API_RATE_LIMIT_HMAC_SECRET"):
            phase25_settings(tmp_path, api_rate_limit_hmac_secret="")

    def test_the_login_key_no_longer_stands_in_for_the_api_keys(self, tmp_path) -> None:
        """Setting only the login key must fail: it is not used by the API limiter or the credential hasher."""
        with pytest.raises(ValueError, match="API_RATE_LIMIT_HMAC_SECRET"):
            phase25_settings(tmp_path, api_rate_limit_hmac_secret="", login_rate_limit_hmac_secret="x" * 40)

    def test_a_hardened_deployment_refuses_a_short_bucket_key(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="at least 32 characters"):
            phase25_settings(tmp_path, api_rate_limit_hmac_secret="short")

    def test_the_platform_is_refused_without_credential_hash_keys(self, tmp_path) -> None:
        """Credential key material is mandatory and has no session-secret fallback."""
        with pytest.raises(ValueError, match="API_CREDENTIAL_HASH_KEYS"):
            phase25_settings(tmp_path, api_credential_hash_keys="")

    def test_the_active_hash_generation_must_exist_in_the_keyring(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="ACTIVE_KEY_VERSION"):
            phase25_settings(tmp_path, api_credential_hash_active_key_version="v9")

    def test_a_duplicate_key_generation_is_refused(self, tmp_path) -> None:
        with pytest.raises(ValueError, match="more than once"):
            phase25_settings(tmp_path, api_credential_hash_keys="v2:one-secret-that-is-long-enough,v2:another-" + "x" * 20)

    def test_a_malformed_keyring_entry_is_refused_rather_than_skipped(self, tmp_path) -> None:
        """Silently skipping a bad entry would invalidate every credential hashed under it."""
        with pytest.raises(ValueError, match="<version>:<secret>"):
            phase25_settings(tmp_path, api_credential_hash_keys="v2:" + "k" * 40 + ",broken-entry")

    def test_the_platform_is_off_by_default(self) -> None:
        base = Settings(
            environment="development",
            database_url="sqlite://",
            session_secret="f" * 64,
            require_authenticated_session=True,
            default_demo_password=PASSWORD,
            email_backend="memory_test",
            email_smtp_from_address="noreply@example.org",
        )
        assert base.api_platform_enabled is False
        assert base.api_rate_limit_enabled is False


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 4 — idempotency with exactly one side effect
# ══════════════════════════════════════════════════════════════════════════════


class TestIdempotency:
    """Criterion 4: a replay returns the original outcome and performs no second side effect."""

    def _headers(self, env: Phase25Env, token: str, key: str) -> dict[str, str]:
        return {**bearer(token), "Idempotency-Key": key}

    def _body(self) -> dict[str, str]:
        return {"name": "Weekly TM", "source_locale": "en", "target_locale": "de"}

    def test_a_replay_returns_the_original_response_and_creates_nothing(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:write"])
        headers = self._headers(env, reveal["token"], "order-1234-abcdef")
        from app.db.models import TranslationMemory

        first = env.client.post("/api/v1/api/translation-memories", json=self._body(), headers=headers)
        second = env.client.post("/api/v1/api/translation-memories", json=self._body(), headers=headers)
        assert first.status_code == 201 and second.status_code == 201
        assert first.json() == second.json()
        assert "Idempotent-Replayed" not in first.headers
        assert second.headers["Idempotent-Replayed"] == "true"

        with env.session_factory() as session:
            # Exactly one row: the side effect happened once.
            assert session.scalar(select(func.count(TranslationMemory.id))) == 1

    def test_the_same_key_with_a_different_body_is_a_conflict(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:write"])
        headers = self._headers(env, reveal["token"], "order-5678-abcdef")
        first = env.client.post("/api/v1/api/translation-memories", json=self._body(), headers=headers)
        assert first.status_code == 201

        changed = {**self._body(), "name": "A different TM"}
        second = env.client.post("/api/v1/api/translation-memories", json=changed, headers=headers)
        assert second.status_code == 409
        assert second.json()["error_code"] == "API_IDEMPOTENCY_CONFLICT"

    def test_keys_are_scoped_per_credential(self, phase25_env: Phase25Env) -> None:
        """Two credentials using the same key are two independent requests, not a cross-tenant replay."""
        env = phase25_env
        one = issue_credential(env, scopes=["tm:write"], label="one")
        two = issue_credential(env, scopes=["tm:write"], label="two")
        key = "shared-key-abcdef"
        first = env.client.post(
            "/api/v1/api/translation-memories", json=self._body(), headers=self._headers(env, one["token"], key)
        )
        second = env.client.post(
            "/api/v1/api/translation-memories", json=self._body(), headers=self._headers(env, two["token"], key)
        )
        assert first.status_code == 201 and second.status_code == 201
        assert first.json()["id"] != second.json()["id"]

    def test_no_key_means_no_idempotency_and_two_rows(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:write"])
        from app.db.models import TranslationMemory

        a = env.client.post(
            "/api/v1/api/translation-memories", json=self._body(), headers=bearer(reveal["token"])
        )
        b = env.client.post(
            "/api/v1/api/translation-memories", json=self._body(), headers=bearer(reveal["token"])
        )
        assert a.status_code == b.status_code == 201
        assert a.json()["id"] != b.json()["id"]
        with env.session_factory() as session:
            assert session.scalar(select(func.count(TranslationMemory.id))) == 2

    def test_a_malformed_key_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:write"])
        response = env.client.post(
            "/api/v1/api/translation-memories",
            json=self._body(),
            headers=self._headers(env, reveal["token"], "no"),
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "API_IDEMPOTENCY_KEY_INVALID"

    def test_an_expired_record_is_treated_as_absent(self, phase25_env: Phase25Env) -> None:
        """The documented expiry: after the retention window the key is a fresh request."""
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:write"])
        key = "expiry-test-key"
        body = self._body()
        headers = self._headers(env, reveal["token"], key)
        assert env.client.post("/api/v1/api/translation-memories", json=body, headers=headers).status_code == 201

        # Age the record past its expiry.
        with env.session_factory() as session:
            row = session.scalar(select(ApiIdempotencyRecord))
            assert row is not None
            row.expires_at = utcnow() - timedelta(seconds=1)
            session.commit()

        second = env.client.post("/api/v1/api/translation-memories", json=body, headers=headers)
        assert second.status_code == 201
        assert "Idempotent-Replayed" not in second.headers

    def test_the_fingerprint_ignores_key_order(self) -> None:
        assert request_fingerprint({"a": 1, "b": 2}) == request_fingerprint({"b": 2, "a": 1})
        assert request_fingerprint({"a": 1}) != request_fingerprint({"a": 2})

    def test_storage_is_bounded_by_purging_expired_records(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        from app.api_platform.idempotency import purge_expired_records

        reveal = issue_credential(env, scopes=["tm:write"])
        env.client.post(
            "/api/v1/api/translation-memories",
            json=self._body(),
            headers=self._headers(env, reveal["token"], "purge-me-please"),
        )
        with env.session_factory() as session:
            row = session.scalar(select(ApiIdempotencyRecord))
            assert row is not None
            row.expires_at = utcnow() - timedelta(hours=1)
            session.commit()
            assert purge_expired_records(session) == 1
            session.commit()
            assert session.scalar(select(func.count(ApiIdempotencyRecord.id))) == 0


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 8 — backward compatibility with the session surface
# ══════════════════════════════════════════════════════════════════════════════


class TestBackwardCompatibility:
    """Criterion 8: the existing session behaviour is untouched, and the two credential classes never mix."""

    def test_session_login_still_works_and_is_separate(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        response = env.client.post(
            "/api/v1/auth/login", json={"email": "admin@tmu.local", "password": PASSWORD}
        )
        assert response.status_code == 200
        session_token = response.json()["access_token"]
        assert env.client.get("/api/v1/auth/me", headers=bearer(session_token)).status_code == 200

    def test_an_api_credential_cannot_be_used_as_a_session(self, phase25_env: Phase25Env) -> None:
        """The two credential classes are not interchangeable, in either direction."""
        env = phase25_env
        reveal = issue_credential(env, scopes=["tm:read"])
        assert env.client.get("/api/v1/auth/me", headers=bearer(reveal["token"])).status_code == 401

    def test_a_session_token_cannot_be_used_as_an_api_credential(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        session_token = login_admin(env.client)["Authorization"].split(" ", 1)[1]
        assert env.client.get("/api/v1/api/whoami", headers=bearer(session_token)).status_code == 401

    def test_the_hash_domains_are_disjoint(self, phase25_env: Phase25Env) -> None:
        """A hash from one credential class can never authenticate as another."""
        env = phase25_env
        raw = "shared-looking-token-value"
        assert hash_api_token(env.settings, raw) != hash_scim_token(env.settings, raw)

    def test_non_admin_roles_cannot_administer_credentials(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        from app.db.models import User
        from app.security.auth import hash_password

        with env.session_factory() as session:
            session.add(
                User(
                    organisation_id=env.organisation_id,
                    email=f"translator-{env.organisation_id[:8]}@tmu.local",
                    display_name="A Translator",
                    role="translator",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()

        login = env.client.post(
            "/api/v1/auth/login",
            json={"email": f"translator-{env.organisation_id[:8]}@tmu.local", "password": PASSWORD},
        )
        assert login.status_code == 200
        translator_headers = bearer(login.json()["access_token"])
        denied = env.client.get("/api/v1/api-platform/credentials", headers=translator_headers)
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "AUTHORIZATION_DENIED"

    def test_the_admin_surface_requires_authentication(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        assert env.client.get("/api/v1/api-platform/credentials").status_code == 401
        assert env.client.get("/api/v1/api-platform/webhook-endpoints").status_code == 401
        assert env.client.get("/api/v1/api-platform/webhook-deliveries").status_code == 401


# ══════════════════════════════════════════════════════════════════════════════
# Credential primitives
# ══════════════════════════════════════════════════════════════════════════════


class TestCredentialPrimitives:
    def test_tokens_are_unique_and_prefixed(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        tokens = {generate_api_token(env.settings)[0] for _ in range(50)}
        assert len(tokens) == 50
        assert all(token.startswith(API_TOKEN_PREFIX) for token in tokens)

    def test_verification_rejects_a_wrong_token(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        raw, digest, _prefix, _version = generate_api_token(env.settings)
        assert verify_api_token(env.settings, raw, digest)
        assert not verify_api_token(env.settings, raw + "x", digest)
        assert not verify_api_token(env.settings, raw, "")

    @pytest.mark.parametrize("value", [None, "", "tmucat_ak_", "nope", "tmucat_ak_" + "!" * 50])
    def test_implausible_tokens_are_refused_before_hashing(self, value) -> None:
        assert not is_plausible_api_token(value)

    def test_the_hash_is_deterministic_and_keyed(self, phase25_env: Phase25Env, tmp_path) -> None:
        env = phase25_env
        raw = "tmucat_ak_deterministic-value"
        assert hash_api_token(env.settings, raw) == hash_api_token(env.settings, raw)
        # Keyed: different key material, different digest.
        other = phase25_settings(
            tmp_path, "other.db", api_credential_hash_keys="v2:" + "9" * 64
        )
        assert hash_api_token(env.settings, raw) != hash_api_token(other, raw)
        # Different *generation* of the same deployment is also a different digest, so a row hashed under one
        # generation can never verify under another by accident.
        assert hash_api_token(env.settings, raw, key_version="v1") != hash_api_token(
            env.settings, raw, key_version="v2"
        )

    def test_rotating_the_session_secret_does_not_change_credential_hashes(
        self, phase25_env: Phase25Env, tmp_path
    ) -> None:
        """The defect this fixed: credential validity was silently coupled to ``session_secret``.

        Rotating a session secret is a routine recovery action for an unrelated incident. Before this change it
        silently invalidated every API credential in the deployment, because the hashing key was derived from it.
        """
        env = phase25_env
        raw, digest, _prefix, version = generate_api_token(env.settings)
        rotated = phase25_settings(tmp_path, "rotated.db", session_secret="7" * 64)
        assert rotated.session_secret != env.settings.session_secret
        assert hash_api_token(rotated, raw, key_version=version) == digest
        assert verify_api_token(rotated, raw, digest, key_version=version)

    def test_rotating_the_credential_keyring_does_not_invalidate_live_credentials(
        self, phase25_env: Phase25Env, tmp_path
    ) -> None:
        """A rotation adds a generation; rows written under the old one keep verifying.

        This is what ``api_credentials.hash_key_version`` buys: the request path verifies against the generation
        recorded on the row, so promoting ``v3`` does not lock out every client issued under ``v2``.
        """
        env = phase25_env
        raw, digest, _prefix, written_under = generate_api_token(env.settings)
        assert written_under == "v2"
        after_rotation = phase25_settings(
            tmp_path,
            "after-rotation.db",
            api_credential_hash_keys=(
                "v1:" + CREDENTIAL_HASH_SECRET_V1 + ",v2:" + CREDENTIAL_HASH_SECRET_V2 + ",v3:" + "n" * 40
            ),
            api_credential_hash_active_key_version="v3",
        )
        # New credentials use the new generation...
        _raw3, _digest3, _prefix3, version3 = generate_api_token(after_rotation)
        assert version3 == "v3"
        # ...and the old credential still verifies against the generation it was hashed with.
        assert verify_api_token(after_rotation, raw, digest, key_version=written_under)

    def test_a_stored_generation_missing_from_the_keyring_is_refused(self, phase25_env: Phase25Env) -> None:
        """A row whose generation this deployment no longer holds must not verify under another one."""
        env = phase25_env
        raw = "tmucat_ak_some-value"
        # A settings object holding only v2, asked to verify a hash written under v1.
        only_v2 = Settings(
            **{
                **{
                    field: getattr(env.settings, field)
                    for field in type(env.settings).model_fields
                    if field != "api_credential_hash_keys"
                },
                "api_credential_hash_keys": "v2:" + CREDENTIAL_HASH_SECRET_V2,
            }
        )
        v1_hash = hash_api_token(env.settings, raw, key_version="v1")
        assert not verify_api_token(only_v2, raw, v1_hash, key_version="v1")
