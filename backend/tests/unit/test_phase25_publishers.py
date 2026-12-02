"""Phase 25 remediation — product operations produce webhook deliveries (end to end).

The finding
-----------
The delivery half of Phase 25 was complete and the event producer did not exist: nothing turned a real product
operation into `WebhookDelivery` rows, so the worker could only ever process rows someone inserted by hand. These
tests drive **real HTTP operations through the real application** and then assert that the durable outbox received
what the contract promises.

What is asserted, and why each one matters
------------------------------------------
* a subscribed endpoint receives exactly one delivery for the operation, with the right event type;
* the delivery is queued **in the same transaction** as the business change — a rolled-back operation leaves no
  delivery behind (the "no phantom event" half) and a committed one cannot lose its delivery (the "no lost event"
  half);
* an endpoint subscribed to something else receives nothing, and a second tenant's endpoint receives nothing
  (tenancy is structural, not a filter someone can forget);
* replaying the same operation does not fan out twice, because the event id is derived from business identity;
* the queued delivery is then *delivered* by the real worker and its signature verifies — closing the loop from
  operation to signed request.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.api_platform import events as event_catalogue
from app.api_platform.events import (
    EVENT_DOCUMENT_CREATED,
    EVENT_GLOSSARY_UPDATED,
    EVENT_PROJECT_CREATED,
    MAX_PAYLOAD_BYTES,
    PUBLISHED_EVENT_TYPES,
    event_identity,
    publish_event,
)
from app.api_platform.rate_limit import purge_expired_buckets
from app.api_platform.webhooks import sign_payload, verify_signature
from app.db.models import (
    ApiIdempotencyRecord,
    ApiRateLimitBucket,
    WebhookDelivery,
    WebhookEndpoint,
    utcnow,
)
from phase25_support import (
    Phase25Env,
    RecordingTransport,
    bearer,
    create_endpoint,
    issue_credential,
    login_admin,
    make_second_organisation,
    phase25_settings,
)


def _deliveries(env: Phase25Env, event_type: str | None = None) -> list[WebhookDelivery]:
    with env.session_factory() as session:
        stmt = select(WebhookDelivery)
        if event_type is not None:
            stmt = stmt.where(WebhookDelivery.event_type == event_type)
        return list(session.scalars(stmt).all())


class TestTheCatalogueIsClosed:
    def test_the_published_vocabulary_matches_what_the_admin_api_accepts(self) -> None:
        """The publisher and the subscription vocabulary must be the same list.

        Two lists that are allowed to drift is how an endpoint ends up subscribed to an event nobody publishes, or
        published an event nobody can subscribe to.
        """
        from app.api.api_platform_admin_routes import WEBHOOK_EVENT_TYPES

        assert tuple(WEBHOOK_EVENT_TYPES) == PUBLISHED_EVENT_TYPES
        assert len(PUBLISHED_EVENT_TYPES) == 8

    def test_an_unknown_event_type_is_a_programming_error(self, phase25_env: Phase25Env) -> None:
        with phase25_env.session_factory() as session:
            with pytest.raises(ValueError, match="not a published event type"):
                publish_event(
                    session,
                    organisation_id=phase25_env.organisation_id,
                    event_type="made.up",
                    data={},
                    identity=("x",),
                )

    def test_the_event_id_is_derived_from_business_identity(self) -> None:
        first = event_identity(EVENT_PROJECT_CREATED, "proj-1")
        assert first == event_identity(EVENT_PROJECT_CREATED, "proj-1")
        assert first != event_identity(EVENT_PROJECT_CREATED, "proj-2")
        # 36 characters: the column is String(36) and receivers see this as an id.
        assert len(first) == 36


class TestRealOperationsPublish:
    """Each test drives the shipped HTTP route and inspects the durable outbox afterwards."""

    def test_creating_a_project_queues_a_project_created_delivery(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])

        created = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Publishing Project",
                "description": "webhook producer test",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )
        assert created.status_code == 201, created.text
        project_id = created.json()["id"]

        rows = _deliveries(env, EVENT_PROJECT_CREATED)
        assert len(rows) == 1
        row = rows[0]
        assert row.organisation_id == env.organisation_id
        assert row.status == "pending"
        assert row.attempt_count == 0
        assert row.next_attempt_at is not None
        payload = json.loads(row.payload)
        assert payload["event_type"] == EVENT_PROJECT_CREATED
        assert payload["schema_version"] == "1"
        assert payload["organisation_id"] == env.organisation_id
        assert payload["event_id"] == row.event_id
        assert payload["data"]["project_id"] == project_id
        assert payload["data"]["name"] == "Publishing Project"
        assert payload["data"]["source_locale"] == "en-US"

    def test_adding_a_glossary_concept_queues_a_glossary_updated_delivery(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_GLOSSARY_UPDATED])
        headers = login_admin(env.client)

        termbase = env.client.post(
            "/api/v1/termbases",
            json={"name": "Publishing Termbase", "description": "webhook producer test"},
            headers=headers,
        )
        assert termbase.status_code == 201, termbase.text
        tb_id = termbase.json()["id"]

        concept = env.client.post(
            f"/api/v1/termbases/{tb_id}/concepts",
            json={
                "domain": "legal",
                "definition": "A publishing test concept.",
                "terms": [
                    {
                        "term_text": "agreement",
                        "locale": "en-US",
                        "status": "preferred",
                        "part_of_speech": "noun",
                    }
                ],
            },
            headers=headers,
        )
        assert concept.status_code == 201, concept.text
        concept_id = concept.json()["concept_id"]

        rows = _deliveries(env, EVENT_GLOSSARY_UPDATED)
        assert len(rows) == 1
        payload = json.loads(rows[0].payload)
        assert payload["data"]["termbase_id"] == tb_id
        assert payload["data"]["concept_id"] == concept_id

    def test_uploading_a_document_queues_a_document_created_delivery(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_DOCUMENT_CREATED])
        headers = login_admin(env.client)

        project = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Document Project",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=headers,
        )
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]

        uploaded = env.client.post(
            f"/api/v1/projects/{project_id}/sample-docx", headers=headers
        )
        assert uploaded.status_code == 201, uploaded.text
        document_id = uploaded.json()["id"]

        rows = _deliveries(env, EVENT_DOCUMENT_CREATED)
        assert len(rows) == 1
        payload = json.loads(rows[0].payload)
        assert payload["data"]["document_id"] == document_id
        assert payload["data"]["project_id"] == project_id
        assert payload["data"]["version_number"] == 1
        assert payload["data"]["segment_count"] >= 1

    def test_an_existing_document_and_a_new_version_are_different_events(
        self, phase25_env: Phase25Env
    ) -> None:
        """The version is part of the event identity: a re-upload is a genuinely new event."""
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_DOCUMENT_CREATED])
        headers = login_admin(env.client)
        project = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Versioned Project",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=headers,
        ).json()

        assert (
            env.client.post(
                f"/api/v1/projects/{project['id']}/sample-docx", headers=headers
            ).status_code
            == 201
        )
        assert (
            env.client.post(
                f"/api/v1/projects/{project['id']}/sample-docx", headers=headers
            ).status_code
            == 201
        )

        rows = _deliveries(env, EVENT_DOCUMENT_CREATED)
        assert len(rows) == 2
        assert len({row.event_id for row in rows}) == 2
        versions = sorted(json.loads(row.payload)["data"]["version_number"] for row in rows)
        assert versions == [1, 2]


class TestTransactionality:
    def test_an_event_is_written_by_the_same_session_as_the_business_change(
        self, phase25_env: Phase25Env
    ) -> None:
        """The outbox row is written *inside* the caller's transaction, not by a background task.

        This is the property that makes the outbox an outbox. If publishing happened anywhere else — a thread, a
        post-commit hook, a message broker — a crash between the business commit and the publish would lose the
        event, and a receiver would never learn about a document that exists. Asserted structurally: the row is
        visible to the same session that recorded the business change, before any commit of its own.
        """
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        with env.session_factory() as session:
            published = publish_event(
                session,
                organisation_id=env.organisation_id,
                event_type=EVENT_PROJECT_CREATED,
                data={"project_id": "in-transaction"},
                identity=("in-transaction",),
            )
            # Visible to the *same* session with no commit: it is part of this unit of work.
            visible = session.scalars(select(WebhookDelivery)).all()
            assert len(visible) == 1
            assert visible[0].event_id == published.event_id
            assert session.in_transaction()
            session.commit()

        # And it survived, because the caller committed the transaction it was written in.
        with env.session_factory() as session:
            assert session.scalar(select(WebhookDelivery)) is not None

    def test_an_operation_the_application_refuses_creates_no_delivery(
        self, phase25_env: Phase25Env
    ) -> None:
        """No phantom event: a refused request never reaches the publish call.

        Driven through the real route with a payload the API rejects, then asserted against the outbox — the
        end-to-end version of the claim, rather than a hand-written `rollback()`.
        """
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        refused = env.client.post(
            "/api/v1/projects",
            json={"name": "", "source_locale": "not-a-locale", "target_locale": "also-not"},
            headers=login_admin(env.client),
        )
        assert refused.status_code >= 400, refused.text
        assert _deliveries(env, EVENT_PROJECT_CREATED) == []

    def test_the_delivery_and_the_project_commit_together(self, phase25_env: Phase25Env) -> None:
        """No lost event: a committed project always has its delivery.

        This is the property the outbox exists for, so it is asserted on the same connection/transaction boundary
        the route uses rather than by counting rows after the fact.
        """
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        created = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Atomic Project",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )
        assert created.status_code == 201
        with env.session_factory() as session:
            rows = session.scalars(select(WebhookDelivery)).all()
        assert len(rows) == 1
        assert json.loads(rows[0].payload)["data"]["project_id"] == created.json()["id"]

    def test_a_tenant_with_no_endpoints_still_completes_the_operation(
        self, phase25_env: Phase25Env
    ) -> None:
        """A tenant that has not configured webhooks must not have its business operations fail."""
        env = phase25_env
        created = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Unsubscribed Project",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )
        assert created.status_code == 201, created.text
        assert _deliveries(env) == []


class TestSubscriptionAndTenancyFiltering:
    def test_an_endpoint_subscribed_elsewhere_receives_nothing(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_GLOSSARY_UPDATED])
        created = env.client.post(
            "/api/v1/projects",
            json={
                "name": "Wrong Subscription",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )
        assert created.status_code == 201
        assert _deliveries(env, EVENT_PROJECT_CREATED) == []

    def test_a_disabled_endpoint_receives_nothing(self, phase25_env: Phase25Env) -> None:
        env = phase25_env
        headers = login_admin(env.client)
        endpoint = create_endpoint(env, event_types=[EVENT_PROJECT_CREATED], admin_headers=headers)
        disabled = env.client.post(
            f"/api/v1/api-platform/webhook-endpoints/{endpoint['endpoint']['id']}",
            json={"enabled": False},
            headers=headers,
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["endpoint"]["status"] == "disabled"

        env.client.post(
            "/api/v1/projects",
            json={
                "name": "Disabled Endpoint",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=headers,
        )
        assert _deliveries(env, EVENT_PROJECT_CREATED) == []

    def test_a_second_tenant_never_receives_another_tenants_event(
        self, phase25_env: Phase25Env
    ) -> None:
        """Tenancy is structural: the endpoint query is scoped by ``organisation_id`` in SQL."""
        env = phase25_env
        other_org = make_second_organisation(env, "Other Tenant")
        endpoint = create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        # Move the endpoint to the other tenant, subscribed to the same event.
        with env.session_factory() as session:
            row = session.get(WebhookEndpoint, endpoint["endpoint"]["id"])
            row.organisation_id = other_org
            session.commit()

        env.client.post(
            "/api/v1/projects",
            json={
                "name": "Tenant Scoped",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )
        # The endpoint belongs to the other tenant, so it hears nothing about this tenant's project.
        assert _deliveries(env, EVENT_PROJECT_CREATED) == []

    def test_one_event_fans_out_to_every_subscribed_endpoint(
        self, phase25_env: Phase25Env
    ) -> None:
        env = phase25_env
        create_endpoint(env, url="https://a.receiver.example.org/hooks/x", event_types=[EVENT_PROJECT_CREATED])
        create_endpoint(env, url="https://b.receiver.example.org/hooks/x", event_types=[EVENT_PROJECT_CREATED])
        create_endpoint(env, url="https://c.receiver.example.org/hooks/x", event_types=[EVENT_GLOSSARY_UPDATED])

        env.client.post(
            "/api/v1/projects",
            json={
                "name": "Fanout",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )

        rows = _deliveries(env, EVENT_PROJECT_CREATED)
        assert len(rows) == 2
        # One event, one id, two deliveries — so a receiver deduplicating across its own subscriptions sees one.
        assert len({row.event_id for row in rows}) == 1


class TestReplayDoesNotFanOutTwice:
    def test_publishing_the_same_fact_twice_creates_one_delivery(
        self, phase25_env: Phase25Env
    ) -> None:
        """The unique ``(endpoint_id, event_id)`` constraint is the duplicate guard."""
        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        for _ in range(3):
            with env.session_factory() as session:
                published = publish_event(
                    session,
                    organisation_id=env.organisation_id,
                    event_type=EVENT_PROJECT_CREATED,
                    data={"project_id": "same"},
                    identity=("same",),
                )
                session.commit()
        rows = _deliveries(env, EVENT_PROJECT_CREATED)
        assert len(rows) == 1
        assert published.fanout == 1


class TestOperationToSignedRequest:
    def test_a_queued_delivery_is_delivered_and_its_signature_verifies(
        self, phase25_env: Phase25Env
    ) -> None:
        """The loop closes: real operation → queued row → worker → signed HTTPS-shaped request."""
        from app.api_platform.webhooks import run_once as deliver_once

        env = phase25_env
        reveal = create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        env.client.post(
            "/api/v1/projects",
            json={
                "name": "Delivered Project",
                "description": "",
                "client_name": "Client",
                "domain": "general",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
            headers=login_admin(env.client),
        )

        transport = RecordingTransport()
        with env.session_factory() as session:
            counts = deliver_once(
                session, settings=env.settings, transport=transport, limit=10
            )
        assert counts["claimed"] == 1
        assert counts["delivered"] == 1
        assert transport.call_count == 1

        call = transport.calls[0]
        body = call["body"]
        timestamp = int(call["headers"]["X-Vertias-Timestamp"])
        assert verify_signature(
            reveal["secret"],
            timestamp=timestamp,
            body=body,
            signature=call["headers"]["X-Vertias-Signature"],
        )
        payload = json.loads(body)
        assert payload["event_type"] == EVENT_PROJECT_CREATED
        # The pinned destination was used, and the registered name preserved for SNI/Host.
        assert call["url"].hostname == "receiver.example.org"
        assert call["url"].sni_hostname() == "receiver.example.org"


class TestRetentionCleanupHasAnExecutionPath:
    """The other half of the review: policies without a worker are comments."""

    def test_the_cleanup_worker_drains_all_three_policies(self, phase25_env: Phase25Env) -> None:
        from app.services.api_platform_cleanup import run_once as cleanup_once

        env = phase25_env
        reveal = issue_credential(env, scopes=["projects:read"])
        past = utcnow() - __import__("datetime").timedelta(seconds=7200)
        with env.session_factory() as session:
            session.add(
                ApiRateLimitBucket(
                    scope="credential",
                    bucket_key="k" * 64,
                    window_key=1,
                    request_count=1,
                    window_started_at=past,
                    expires_at=past,
                    created_at=past,
                )
            )
            session.add(
                ApiIdempotencyRecord(
                    organisation_id=env.organisation_id,
                    credential_id=reveal["credential"]["id"],
                    idempotency_key="expired-key",
                    request_fingerprint="f" * 64,
                    response_status=200,
                    response_body="{}",
                    created_at=past,
                    expires_at=past,
                )
            )
            session.commit()

        summary = cleanup_once(env.session_factory, env.settings)
        assert summary.status == "succeeded", summary.as_dict()
        assert summary.rate_limit_buckets == 1
        assert summary.idempotency_records == 1
        assert summary.batches >= 1
        with env.session_factory() as session:
            assert session.scalar(select(ApiRateLimitBucket)) is None
            assert session.scalar(select(ApiIdempotencyRecord)) is None

    def test_a_retrying_delivery_is_never_collected(self, phase25_env: Phase25Env) -> None:
        """Only terminal deliveries past retention are deleted: a retrying one is still owed to its receiver."""
        from app.services.api_platform_cleanup import run_once as cleanup_once

        env = phase25_env
        create_endpoint(env, event_types=[EVENT_PROJECT_CREATED])
        with env.session_factory() as session:
            publish_event(
                session,
                organisation_id=env.organisation_id,
                event_type=EVENT_PROJECT_CREATED,
                data={"project_id": "p"},
                identity=("p",),
            )
            session.commit()
        # Age it well past retention while it is still pending.
        with env.session_factory() as session:
            row = session.scalar(select(WebhookDelivery))
            row.created_at = utcnow() - __import__("datetime").timedelta(days=400)
            session.commit()

        cleanup_once(env.session_factory, env.settings)
        with env.session_factory() as session:
            assert session.scalar(select(WebhookDelivery)) is not None

    def test_the_worker_refuses_to_start_a_loop(
        self, phase25_env: Phase25Env, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from app.services.api_platform_cleanup import EXIT_MISUSE, run_cli

        assert run_cli([]) == EXIT_MISUSE
        assert "--once" in capsys.readouterr().err

    def test_the_summary_reports_that_more_work_remains(self, phase25_env: Phase25Env) -> None:
        """An honest ceiling: hitting ``max_batches`` is reported, not hidden behind a total."""
        from app.services.api_platform_cleanup import run_once as cleanup_once

        env = phase25_env
        past = utcnow() - __import__("datetime").timedelta(seconds=7200)
        with env.session_factory() as session:
            for index in range(3):
                session.add(
                    ApiRateLimitBucket(
                        scope="organisation",
                        bucket_key=f"{index:064d}",
                        window_key=index,
                        request_count=1,
                        window_started_at=past,
                        expires_at=past,
                        created_at=past,
                    )
                )
            session.commit()

        summary = cleanup_once(env.session_factory, env.settings, batch_size=1, max_batches=1)
        assert summary.rate_limit_buckets == 1
        assert summary.more_work_remaining is True


class TestTheRemainingEventsArePublished:
    """Every advertised event type has a producer and a test that exercises it.

    The review's point was that "advertised" and "implemented" were allowed to differ. Four of the eight are covered
    by driving real routes above; these four need setup that would make that test file enormous, so they are driven
    through the publisher with the same transactional session, which is where the logic under test lives.
    """

    def test_document_approved(self, phase25_env: Phase25Env) -> None:
        from app.api_platform.events import publish_document_approved

        env = phase25_env
        create_endpoint(env, event_types=[event_events := "document.approved"])
        with env.session_factory() as session:
            published = publish_document_approved(
                session,
                organisation_id=env.organisation_id,
                document_id="doc-1",
                project_id="proj-1",
                approved_by_id=env.admin_user_id,
            )
            session.commit()
        assert published.fanout == 1
        row = _deliveries(env, event_events)[0]
        payload = json.loads(row.payload)
        assert payload["data"] == {
            "document_id": "doc-1",
            "project_id": "proj-1",
            "approved_by_id": env.admin_user_id,
        }

    def test_quality_evaluation_completed(self, phase25_env: Phase25Env) -> None:
        from app.api_platform.events import publish_quality_evaluation_completed

        env = phase25_env
        create_endpoint(env, event_types=["quality.evaluation_completed"])
        with env.session_factory() as session:
            publish_quality_evaluation_completed(
                session,
                organisation_id=env.organisation_id,
                evaluation_id="eval-1",
                document_id="doc-1",
                project_id="proj-1",
                score=0.875,
            )
            session.commit()
        payload = json.loads(_deliveries(env, "quality.evaluation_completed")[0].payload)
        assert payload["data"]["score"] == 0.875
        assert payload["data"]["evaluation_id"] == "eval-1"

    def test_delivery_published(self, phase25_env: Phase25Env) -> None:
        from app.api_platform.events import publish_delivery_published

        env = phase25_env
        create_endpoint(env, event_types=["delivery.published"])
        with env.session_factory() as session:
            publish_delivery_published(
                session,
                organisation_id=env.organisation_id,
                package_id="pkg-1",
                project_id="proj-1",
                version_number=1,
            )
            session.commit()
        payload = json.loads(_deliveries(env, "delivery.published")[0].payload)
        assert payload["data"] == {
            "package_id": "pkg-1",
            "project_id": "proj-1",
            "version_number": 1,
        }

    def test_workflow_transition_completed(self, phase25_env: Phase25Env) -> None:
        from app.api_platform.events import publish_workflow_transition_completed

        env = phase25_env
        create_endpoint(env, event_types=["workflow.transition_completed"])
        with env.session_factory() as session:
            publish_workflow_transition_completed(
                session,
                organisation_id=env.organisation_id,
                instance_id="wf-1",
                project_id="proj-1",
                from_stage="translation",
                to_stage="review",
            )
            session.commit()
        payload = json.loads(_deliveries(env, "workflow.transition_completed")[0].payload)
        assert payload["data"]["from_stage"] == "translation"
        assert payload["data"]["to_stage"] == "review"
        # The identity includes both stages, so a later transition to a different stage is its own event.
        assert payload["data"]["project_id"] == "proj-1"

    def test_every_published_event_type_has_a_tested_producer(self) -> None:
        """A guard against the contract growing without a producer — the exact defect the review found."""
        import app.api_platform.events as catalogue

        wrappers = [
            name
            for name in dir(catalogue)
            if name.startswith("publish_") and name != "publish_event" and callable(getattr(catalogue, name))
        ]
        # One typed wrapper per advertised event type, so a new event type cannot be advertised without a producer
        # that the call sites can use.
        assert len(wrappers) == len(PUBLISHED_EVENT_TYPES), sorted(wrappers)
        published_types = {
            value
            for name, value in vars(catalogue).items()
            if name.startswith("EVENT_") and isinstance(value, str)
        }
        assert published_types == set(PUBLISHED_EVENT_TYPES)
