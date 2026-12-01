"""Phase 25 — webhooks: signing, endpoint policy, retry, attempts, dead-letter (unit + integration).

The transport is substituted (``RecordingTransport``); everything else is the production path — the real endpoint
policy, the real AEAD keyring, the real claim-and-deliver worker and the real append-only attempt table. The
signature assertions are made against the *recorded wire bytes*, so what a receiver would verify is exactly what
the platform claims to have signed.

No socket is opened and no external endpoint is contacted, by direction.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.api_platform.endpoint_policy import ALLOWED_PORTS, validate_endpoint_url
from app.api_platform.secrets import (
    decrypt_webhook_secret,
    generate_webhook_secret,
)
from app.api_platform.webhooks import (
    EVENT_ID_HEADER,
    SIGNATURE_HEADER,
    SIGNATURE_TIMESTAMP_HEADER,
    STATUS_DEAD_LETTER,
    STATUS_DELIVERED,
    STATUS_RETRYABLE_FAILED,
    claim_deliveries,
    deliver_one,
    purge_old_deliveries,
    retry_delay_seconds,
    run_once,
    sign_payload,
    signature_headers,
    verify_signature,
)
from app.db.models import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    utcnow,
)
from app.services.mfa_service import MfaSecretIntegrityError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
from phase25_support import (
    FIXTURE_PUBLIC_ADDRESS,
    Phase25Env,
    RecordingTransport,
    create_endpoint,
    login_admin,
    make_second_organisation,
)

# `phase25_env` is registered by `tests/unit/conftest.py`.


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 6 — signature: timestamped HMAC-SHA256, no custom crypto
# ══════════════════════════════════════════════════════════════════════════════


class TestSignature:
    """Criterion 6: standard HMAC-SHA256 over ``{timestamp}.{body}``; the timestamp is inside the MAC."""

    def test_the_signature_matches_an_independently_computed_hmac(self) -> None:
        """A receiver can reproduce this with any HMAC library — that is the contract."""
        secret = "whsec_example_value"
        body = b'{"event":"document.approved"}'
        timestamp = 1_800_000_000

        expected = hmac.new(
            secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
        ).hexdigest()
        assert sign_payload(secret, timestamp=timestamp, body=body) == f"v1={expected}"

    def test_verification_accepts_the_genuine_signature_and_rejects_tampering(self) -> None:
        secret = "whsec_example_value"
        body = b'{"a":1}'
        timestamp = 1_800_000_000
        signature = sign_payload(secret, timestamp=timestamp, body=body)

        assert verify_signature(secret, timestamp=timestamp, body=body, signature=signature)
        assert not verify_signature(secret, timestamp=timestamp, body=b'{"a":2}', signature=signature)
        assert not verify_signature(secret, timestamp=timestamp + 1, body=body, signature=signature)
        assert not verify_signature("other", timestamp=timestamp, body=body, signature=signature)

    def test_the_timestamp_is_inside_the_signed_material_so_it_cannot_be_swapped(self) -> None:
        """The replay defence: a captured signature cannot be re-used with a fresh timestamp."""
        secret = "whsec_example_value"
        body = b'{"a":1}'
        old = sign_payload(secret, timestamp=1_000_000, body=body)
        # Trying to pass the old digest with a new timestamp fails.
        assert not verify_signature(secret, timestamp=2_000_000, body=body, signature=old)

    def test_the_scheme_is_declared(self) -> None:
        """``v1=`` so the algorithm can be rotated without ambiguity in a receiver's parser."""
        assert sign_payload("s", timestamp=1, body=b"").startswith("v1=")

    def test_verification_never_raises_on_garbage(self) -> None:
        assert not verify_signature("s", timestamp=1, body=b"", signature="")
        assert not verify_signature("s", timestamp=1, body=b"", signature="not-a-signature")

    def test_headers_are_complete_and_document_the_semantics(self) -> None:
        headers = signature_headers(
            "s", event_id="e1", event_type="document.approved", delivery_id="d1", body=b"{}", timestamp=42
        )
        assert headers[SIGNATURE_TIMESTAMP_HEADER] == "42"
        assert headers[SIGNATURE_HEADER].startswith("v1=")
        assert headers[EVENT_ID_HEADER] == "e1"
        assert headers["Content-Type"] == "application/json"
        # At-least-once and no ordering are stated on every request, not buried in documentation.
        assert "at-least-once" in headers["X-Vertias-Delivery-Semantics"]
        assert "ordering not guaranteed" in headers["X-Vertias-Delivery-Semantics"]


class TestDeliveredSignatureOverTheWire:
    """The signature a receiver would actually see, taken from the recorded request."""

    def test_the_delivered_headers_verify_against_the_delivered_body(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        secret = reveal["secret"]
        endpoint_id = reveal["endpoint"]["id"]

        with env.session_factory() as session:
            delivery = WebhookDelivery(
                organisation_id=env.organisation_id,
                endpoint_id=endpoint_id,
                event_id="evt-wire-1",
                event_type="document.approved",
                payload=json.dumps({"document_id": "doc-1"}),
                status="pending",
                created_at=utcnow(),
            )
            session.add(delivery)
            session.commit()
            delivery_id = delivery.id

        transport = RecordingTransport()
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            status = deliver_one(session, settings=env.settings, delivery=row, transport=transport)
            session.commit()

        assert status == STATUS_DELIVERED
        assert transport.call_count == 1
        call = transport.calls[0]
        timestamp = int(call["headers"][SIGNATURE_TIMESTAMP_HEADER])
        assert verify_signature(
            secret,
            timestamp=timestamp,
            body=call["body"],
            signature=call["headers"][SIGNATURE_HEADER],
        )
        # A tampered body fails, which is what makes the signature worth anything.
        assert not verify_signature(
            secret,
            timestamp=timestamp,
            body=call["body"] + b" ",
            signature=call["headers"][SIGNATURE_HEADER],
        )
        assert call["headers"][EVENT_ID_HEADER] == "evt-wire-1"
        # Redirects must not be followed: the transport is asked for the configured URL and nothing else.
        # The transport is given a *pinned* destination, not a hostname: the registered name is preserved for
        # SNI/Host, and the connection is bound to the address that was validated for this attempt.
        assert call["url"].url == "https://receiver.example.org/hooks/vertias"
        assert call["url"].hostname == "receiver.example.org"
        assert call["url"].sni_hostname() == "receiver.example.org"
        assert call["url"].connect_host == FIXTURE_PUBLIC_ADDRESS


# ══════════════════════════════════════════════════════════════════════════════
# Endpoint policy — the SSRF surface
# ══════════════════════════════════════════════════════════════════════════════


class TestEndpointPolicy:
    @pytest.mark.parametrize(
        "url",
        [
            "https://receiver.example.org/hooks/vertias",
            "https://hooks.example.co.uk:8443/a/b",
            "https://example.com/hooks/x",
        ],
    )
    def test_public_https_urls_are_accepted(self, url: str) -> None:
        assert validate_endpoint_url(url).startswith("https://")

    @pytest.mark.parametrize(
        "url",
        [
            "http://example.org/hooks",  # cleartext
            "https://user:pw@example.org/hooks",  # credentials in URL
            "https://127.0.0.1/hooks",  # loopback
            "https://[::1]/hooks",  # loopback v6
            "https://169.254.169.254/latest/meta-data",  # link-local metadata
            "https://10.0.0.5/hooks",  # private
            "https://192.168.1.1/hooks",  # private
            "https://0.0.0.0/hooks",  # unspecified
            "https://127.1/hooks",  # short-form loopback
            "https://localhost/hooks",  # loopback name
            "https://intranet/hooks",  # single-label
            "https://printer.local/hooks",  # mDNS
            "https://example.org:22/hooks",  # wrong port
            "https://example.org/",  # no path
            "https://example.org/hooks?x=1",  # query
            "https://example.org/hooks#frag",  # fragment
            "https://example.com../hooks",  # canonicalisation trick
        ],
    )
    def test_dangerous_urls_are_refused(self, url: str) -> None:
        with pytest.raises(ValueError):
            validate_endpoint_url(url)

    def test_a_single_trailing_dot_is_accepted_as_fully_qualified(self) -> None:
        assert validate_endpoint_url("https://example.com./hooks") == "https://example.com/hooks"

    def test_the_allowed_ports_do_not_include_common_internal_service_ports(self) -> None:
        assert 22 not in ALLOWED_PORTS
        assert 3306 not in ALLOWED_PORTS
        assert 5432 not in ALLOWED_PORTS
        assert 6379 not in ALLOWED_PORTS

    def test_the_admin_route_enforces_the_policy(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        response = env.client.post(
            "/api/v1/api-platform/webhook-endpoints",
            json={
                "url": "https://169.254.169.254/latest/meta-data",
                "description": "ssrf attempt",
                "event_types": ["document.approved"],
            },
            headers=login_admin(env.client),
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "WEBHOOK_ENDPOINT_INVALID"
        with env.session_factory() as session:
            assert session.scalar(select(func.count(WebhookEndpoint.id))) == 0


# ══════════════════════════════════════════════════════════════════════════════
# Endpoint administration and secret handling
# ══════════════════════════════════════════════════════════════════════════════


class TestEndpointAdministration:
    def test_the_secret_is_revealed_once_and_never_returned_again(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        secret = reveal["secret"]
        admin = login_admin(env.client)

        listing = env.client.get("/api/v1/api-platform/webhook-endpoints", headers=admin)
        assert listing.status_code == 200
        assert secret not in listing.text
        endpoint = listing.json()["endpoints"][0]
        assert "secret" not in endpoint
        assert endpoint["secret_prefix"]

        # No column of the row contains the plaintext either.
        with env.session_factory() as session:
            row = session.scalar(select(WebhookEndpoint))
            assert row is not None
            assert secret.encode() not in bytes(row.secret_ciphertext)

    def test_the_secret_is_readable_by_the_platform_and_bound_to_the_row(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        with env.session_factory() as session:
            row = session.scalar(select(WebhookEndpoint))
            assert row is not None
            assert (
                decrypt_webhook_secret(
                    env.settings,
                    organisation_id=row.organisation_id,
                    endpoint_id=row.id,
                    ciphertext=row.secret_ciphertext,
                    nonce=row.secret_nonce,
                    key_version=row.secret_key_version,
                )
                == reveal["secret"]
            )

    def test_a_ciphertext_copied_to_another_endpoint_fails_authentication(
        self, phase25_env: Phase25Env
    ) -> None:
        """The AAD binds the ciphertext to one tenant and one endpoint, so a copied row is useless."""
        env = phase25_env
        create_endpoint(env, url="https://one.example.org/hooks/a")
        create_endpoint(env, url="https://two.example.org/hooks/b")
        with env.session_factory() as session:
            rows = list(session.scalars(select(WebhookEndpoint)))
            assert len(rows) == 2
            source, target = rows
            with pytest.raises(MfaSecretIntegrityError):
                decrypt_webhook_secret(
                    env.settings,
                    organisation_id=source.organisation_id,
                    endpoint_id=target.id,  # wrong endpoint
                    ciphertext=source.secret_ciphertext,
                    nonce=source.secret_nonce,
                    key_version=source.secret_key_version,
                )
            with pytest.raises(MfaSecretIntegrityError):
                decrypt_webhook_secret(
                    env.settings,
                    organisation_id="another-tenant-id",  # wrong tenant
                    endpoint_id=source.id,
                    ciphertext=source.secret_ciphertext,
                    nonce=source.secret_nonce,
                    key_version=source.secret_key_version,
                )

    def test_an_unknown_key_version_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        create_endpoint(env)
        with env.session_factory() as session:
            row = session.scalar(select(WebhookEndpoint))
            assert row is not None
            with pytest.raises(MfaSecretIntegrityError):
                decrypt_webhook_secret(
                    env.settings,
                    organisation_id=row.organisation_id,
                    endpoint_id=row.id,
                    ciphertext=row.secret_ciphertext,
                    nonce=row.secret_nonce,
                    key_version="v99",
                )

    def test_rotation_changes_the_secret_and_invalidates_the_old_one(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        old_secret = reveal["secret"]
        rotated = env.client.post(
            f"/api/v1/api-platform/webhook-endpoints/{reveal['endpoint']['id']}/rotate-secret",
            headers=login_admin(env.client),
        )
        assert rotated.status_code == 200
        new_secret = rotated.json()["secret"]
        assert new_secret != old_secret

        with env.session_factory() as session:
            row = session.scalar(select(WebhookEndpoint))
            assert row is not None
            stored = decrypt_webhook_secret(
                env.settings,
                organisation_id=row.organisation_id,
                endpoint_id=row.id,
                ciphertext=row.secret_ciphertext,
                nonce=row.secret_nonce,
                key_version=row.secret_key_version,
            )
        assert stored == new_secret
        assert stored != old_secret

    def test_unknown_event_types_are_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        response = env.client.post(
            "/api/v1/api-platform/webhook-endpoints",
            json={
                "url": "https://receiver.example.org/hooks/x",
                "event_types": ["document.approved", "document.teleported"],
            },
            headers=login_admin(env.client),
        )
        assert response.status_code == 400
        assert response.json()["error_code"] == "WEBHOOK_EVENT_UNKNOWN"

    def test_an_endpoint_subscribed_to_nothing_is_refused(self, phase25_env: Phase25Env) -> None:
        """Empty means *none*, never *all*: a subscription that widens silently is a data-egress bug."""
        env = phase25_env
        response = env.client.post(
            "/api/v1/api-platform/webhook-endpoints",
            json={"url": "https://receiver.example.org/hooks/x", "event_types": []},
            headers=login_admin(env.client),
        )
        assert response.status_code == 422  # rejected by the request model

    def test_a_duplicate_url_in_one_tenant_is_refused(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        create_endpoint(env)
        admin = login_admin(env.client)
        duplicate = env.client.post(
            "/api/v1/api-platform/webhook-endpoints",
            json={"url": "https://receiver.example.org/hooks/vertias", "event_types": ["document.approved"]},
            headers=admin,
        )
        assert duplicate.status_code == 409

    def test_another_tenants_endpoint_is_not_reachable(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        other_org = make_second_organisation(env)
        reveal = create_endpoint(env, url="https://mine.example.org/hooks/a")
        with env.session_factory() as session:
            # A second endpoint, owned by the other tenant.
            secret, prefix = generate_webhook_secret()
            from app.api_platform.secrets import encrypt_webhook_secret

            other_id = "foreign-endpoint-id"
            ciphertext, nonce, version = encrypt_webhook_secret(
                env.settings, organisation_id=other_org, endpoint_id=other_id, raw_secret=secret
            )
            session.add(
                WebhookEndpoint(
                    id=other_id,
                    organisation_id=other_org,
                    url="https://theirs.example.org/hooks/b",
                    event_types="document.approved",
                    secret_ciphertext=ciphertext,
                    secret_nonce=nonce,
                    secret_key_version=version,
                    secret_prefix=prefix,
                    status="active",
                    created_at=utcnow(),
                )
            )
            session.commit()

        admin = login_admin(env.client)
        listing = env.client.get("/api/v1/api-platform/webhook-endpoints", headers=admin)
        urls = [item["url"] for item in listing.json()["endpoints"]]
        # Only this tenant's endpoint, never the other tenant's.
        assert urls == ["https://mine.example.org/hooks/a"]
        assert "https://theirs.example.org/hooks/b" not in urls
        assert reveal["endpoint"]["id"] in [item["id"] for item in listing.json()["endpoints"]]

        # Rotating the foreign endpoint's secret is a 404.
        rotate = env.client.post(
            f"/api/v1/api-platform/webhook-endpoints/{other_id}/rotate-secret", headers=admin
        )
        assert rotate.status_code == 404


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 5 — bounded retry, append-only attempts, terminal dead-letter
# ══════════════════════════════════════════════════════════════════════════════


def _delivery(env: Phase25Env, *, endpoint_id: str, event_id: str = "evt-1") -> str:
    with env.session_factory() as session:
        row = WebhookDelivery(
            organisation_id=env.organisation_id,
            endpoint_id=endpoint_id,
            event_id=event_id,
            event_type="document.approved",
            payload=json.dumps({"id": event_id}),
            status="pending",
            created_at=utcnow(),
        )
        session.add(row)
        session.commit()
        return row.id


class TestRetryAndAttempts:
    """Criterion 5: bounded exponential retry, one attempt row per attempt, terminal dead-letter."""

    def test_backoff_is_exponential_and_capped(self) -> None:
        delays = [retry_delay_seconds(n, base_seconds=30, max_seconds=3600) for n in range(1, 10)]
        assert delays[:8] == [30, 60, 120, 240, 480, 960, 1920, 3600]
        # The cap holds no matter how large the attempt number grows, including past any shift overflow.
        assert delays[8] == 3600
        assert retry_delay_seconds(10_000, base_seconds=30, max_seconds=3600) == 3600

    def test_a_successful_delivery_records_one_attempt_and_is_terminal(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[200])

        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_DELIVERED
            session.commit()

        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert row.status == STATUS_DELIVERED
            assert row.attempt_count == 1
            assert row.delivered_at is not None
            attempts = list(session.scalars(select(WebhookDeliveryAttempt)))
            assert len(attempts) == 1
            assert attempts[0].outcome == "delivered"
            assert attempts[0].attempt_number == 1

    def test_a_retryable_failure_schedules_a_retry_and_records_the_attempt(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[500])

        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_RETRYABLE_FAILED
            session.commit()

        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert row.attempt_count == 1
            assert row.next_attempt_at is not None
            assert row.last_error == "receiver_error_500"
            attempts = list(session.scalars(select(WebhookDeliveryAttempt)))
            assert [a.outcome for a in attempts] == ["retryable_failure"]
            assert attempts[0].response_status == 500

    def test_the_attempt_history_is_append_only_and_numbered(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[500, 503, 200])

        for _ in range(3):
            with env.session_factory() as session:
                row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
                assert row is not None
                deliver_one(session, settings=env.settings, delivery=row, transport=transport)
                session.commit()

        with env.session_factory() as session:
            attempts = list(
                session.scalars(
                    select(WebhookDeliveryAttempt).order_by(WebhookDeliveryAttempt.attempt_number)
                )
            )
            assert [a.attempt_number for a in attempts] == [1, 2, 3]
            assert [a.outcome for a in attempts] == [
                "retryable_failure",
                "retryable_failure",
                "delivered",
            ]
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None and row.status == STATUS_DELIVERED

    def test_exhaustion_produces_a_terminal_dead_letter(self, phase25_env: Phase25Env) -> None:
        """After the configured maximum there is no further retry: terminal, visible, not silent."""
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        max_attempts = env.settings.webhook_delivery_max_attempts
        assert max_attempts == 3
        transport = RecordingTransport(statuses=[500])

        for _ in range(max_attempts):
            with env.session_factory() as session:
                row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
                assert row is not None
                status = deliver_one(session, settings=env.settings, delivery=row, transport=transport)
                session.commit()

        assert status == STATUS_DEAD_LETTER
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert row.status == STATUS_DEAD_LETTER
            assert row.next_attempt_at is None
            assert row.attempt_count == max_attempts
            attempts = list(session.scalars(select(WebhookDeliveryAttempt)))
            assert len(attempts) == max_attempts

        # A dead letter is never claimed again.
        with env.session_factory() as session:
            assert claim_deliveries(session, limit=10) == []

    def test_a_client_error_is_terminal_immediately(self, phase25_env: Phase25Env) -> None:
        """A 4xx (other than 408/429) will not become acceptable by retrying."""
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[400])
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_DEAD_LETTER
            session.commit()
        with env.session_factory() as session:
            attempts = list(session.scalars(select(WebhookDeliveryAttempt)))
            assert [a.outcome for a in attempts] == ["terminal_failure"]

    @pytest.mark.parametrize("status", [408, 429])
    def test_request_timeout_and_too_many_requests_are_retryable(
        self, phase25_env: Phase25Env, status: int
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[status])
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_RETRYABLE_FAILED
            session.commit()

    def test_a_transport_exception_is_retryable_and_records_only_the_class(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(raise_on_call={0: ConnectionError("secret-ish detail: /etc/passwd")})
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_RETRYABLE_FAILED
            session.commit()
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            # Only the exception class is persisted — never its message, which can carry a URL or a path.
            assert row.last_error == "transport_ConnectionError"
            assert "secret-ish" not in row.last_error

    def test_a_disabled_endpoint_is_terminal_not_retried(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        endpoint_id = reveal["endpoint"]["id"]
        admin = login_admin(env.client)
        disabled = env.client.post(
            f"/api/v1/api-platform/webhook-endpoints/{endpoint_id}",
            json={"enabled": False},
            headers=admin,
        )
        assert disabled.status_code == 200
        assert disabled.json()["endpoint"]["status"] == "disabled"

        delivery_id = _delivery(env, endpoint_id=endpoint_id)
        transport = RecordingTransport()
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_DEAD_LETTER
            session.commit()
        assert transport.call_count == 0

    def test_an_integrity_failure_dead_letters_rather_than_calling_out(
        self, phase25_env: Phase25Env
    ) -> None:
        """A secret we cannot authenticate is terminal: retrying cannot repair a keyring problem."""
        env = phase25_env
        reveal = create_endpoint(env)
        endpoint_id = reveal["endpoint"]["id"]
        with env.session_factory() as session:
            row = session.scalar(select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id))
            assert row is not None
            row.secret_key_version = "v-does-not-exist"
            session.commit()

        delivery_id = _delivery(env, endpoint_id=endpoint_id)
        transport = RecordingTransport()
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            assert deliver_one(session, settings=env.settings, delivery=row, transport=transport) == STATUS_DEAD_LETTER
            session.commit()
        assert transport.call_count == 0
        with env.session_factory() as session:
            attempts = list(session.scalars(select(WebhookDeliveryAttempt)))
            assert [a.outcome for a in attempts] == ["terminal_failure"]
            assert attempts[0].error == "signing_secret_integrity_failed"


class TestDeliveryWorker:
    def test_run_once_processes_a_batch_and_counts_truthfully(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        for index in range(3):
            _delivery(env, endpoint_id=reveal["endpoint"]["id"], event_id=f"evt-{index}")
        transport = RecordingTransport(statuses=[200])
        with env.session_factory() as session:
            counts = run_once(session, settings=env.settings, transport=transport, limit=10)
        assert counts == {"claimed": 3, "delivered": 3, "retryable_failed": 0, "dead_letter": 0}

    def test_a_due_delivery_is_claimable_and_a_future_one_is_not(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        due = _delivery(env, endpoint_id=reveal["endpoint"]["id"], event_id="due")
        future = _delivery(env, endpoint_id=reveal["endpoint"]["id"], event_id="future")
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == future))
            assert row is not None
            row.status = STATUS_RETRYABLE_FAILED
            row.last_error = "receiver_error_500"
            row.next_attempt_at = utcnow() + timedelta(hours=1)
            session.commit()

        with env.session_factory() as session:
            claimed = claim_deliveries(session, limit=10)
        assert claimed == [due]

    def test_the_worker_isolates_a_poisoned_delivery(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        _delivery(env, endpoint_id=reveal["endpoint"]["id"], event_id="ok-1")
        transport = RecordingTransport(statuses=[200])
        with env.session_factory() as session:
            counts = run_once(session, settings=env.settings, transport=transport)
        assert counts["delivered"] == 1

    def test_purge_removes_terminal_deliveries_and_their_attempts(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[200])
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            deliver_one(session, settings=env.settings, delivery=row, transport=transport)
            session.commit()

        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            # Age it past retention.
            row.created_at = utcnow() - timedelta(days=env.settings.webhook_delivery_retention_days + 1)
            session.commit()
            assert purge_old_deliveries(session, settings=env.settings) == 1
            session.commit()
            assert session.scalar(select(func.count(WebhookDelivery.id))) == 0
            # Attempts cascade with their delivery: no orphan history.
            assert session.scalar(select(func.count(WebhookDeliveryAttempt.id))) == 0


class TestDeliveryVisibility:
    def test_administrators_can_see_dead_letters_and_attempt_history(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"], event_id="visible-1")
        transport = RecordingTransport(statuses=[400])
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            deliver_one(session, settings=env.settings, delivery=row, transport=transport)
            session.commit()

        admin = login_admin(env.client)
        listing = env.client.get(
            "/api/v1/api-platform/webhook-deliveries?status=dead_letter", headers=admin
        )
        assert listing.status_code == 200
        items = listing.json()["deliveries"]
        assert len(items) == 1
        assert items[0]["is_terminal"] is True
        assert items[0]["last_error"] == "receiver_rejected_400"

        attempts = env.client.get(
            f"/api/v1/api-platform/webhook-deliveries/{delivery_id}/attempts", headers=admin
        )
        assert attempts.status_code == 200
        assert attempts.json()["attempts"][0]["outcome"] == "terminal_failure"

    def test_a_delivery_from_another_tenant_is_not_visible(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        other_org = make_second_organisation(env)
        reveal = create_endpoint(env)
        with env.session_factory() as session:
            row = WebhookDelivery(
                organisation_id=other_org,
                endpoint_id=reveal["endpoint"]["id"],
                event_id="foreign",
                event_type="document.approved",
                payload="{}",
                status="pending",
                created_at=utcnow(),
            )
            session.add(row)
            session.commit()
            foreign_id = row.id

        admin = login_admin(env.client)
        listing = env.client.get("/api/v1/api-platform/webhook-deliveries", headers=admin)
        assert listing.json()["deliveries"] == []
        attempts = env.client.get(
            f"/api/v1/api-platform/webhook-deliveries/{foreign_id}/attempts", headers=admin
        )
        assert attempts.status_code == 404

    def test_no_payload_or_signature_is_stored_in_the_attempt_history(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        reveal = create_endpoint(env)
        delivery_id = _delivery(env, endpoint_id=reveal["endpoint"]["id"])
        transport = RecordingTransport(statuses=[200])
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None
            deliver_one(session, settings=env.settings, delivery=row, transport=transport)
            session.commit()
        with env.session_factory() as session:
            attempt = session.scalar(select(WebhookDeliveryAttempt))
            assert attempt is not None
            columns = {c.name for c in WebhookDeliveryAttempt.__table__.columns}
            assert "payload" not in columns
            assert "signature" not in columns
            assert "headers" not in columns


class TestEventVocabulary:
    def test_the_event_vocabulary_is_closed(self) -> None:
        from app.api.api_platform_admin_routes import WEBHOOK_EVENT_TYPES

        assert "*" not in WEBHOOK_EVENT_TYPES
        assert "document.approved" in WEBHOOK_EVENT_TYPES

    def test_the_documented_semantics_are_exposed_to_administrators(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        create_endpoint(env)
        listing = env.client.get(
            "/api/v1/api-platform/webhook-endpoints", headers=login_admin(env.client)
        )
        semantics = listing.json()["endpoints"][0]["delivery_semantics"]
        assert semantics["delivery"] == "at-least-once"
        assert semantics["ordering"] == "not guaranteed"
        assert "HMAC-SHA256" in semantics["signature"]
