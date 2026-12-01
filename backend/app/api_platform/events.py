"""Phase 25 — transactional webhook event publishing.

Why this module exists
----------------------
The delivery half of Phase 25 (signing, claims, retries, dead letters) had no producer: `WebhookDelivery` rows
existed in the model and in tests, but nothing turned a real product operation into them. A worker that can process
manually inserted rows is not working webhooks — it is a worker.

This is the missing link. :func:`publish_event` is called from the transaction that performs the business
operation itself, and writes one delivery row per subscribed endpoint **in that same transaction**. The consequences
are the ones that matter for an outbox:

* **No lost event.** If the business operation commits, its deliveries are already durable. There is no window in
  which the document exists and the webhook was never queued.
* **No phantom event.** If the operation rolls back, its deliveries roll back with it. Nobody is told about a
  document that was never created.
* **No duplicate on retry of the business call.** ``webhook_deliveries`` is unique on ``(endpoint_id, event_id)``,
  and the event id is derived from stable business identity, so replaying the same operation cannot fan out twice.
  That is exactly the idempotency rule the notification outbox uses (``(organisation_id, idempotency_key)``).

Fan-out shape
-------------
One **event** fans out to one **delivery per subscribed endpoint**. The event id is therefore derived from the
business fact (``document.created:<document id>:v2``), not generated per endpoint — otherwise two endpoints would
receive different ids for the same event, and a receiver that deduplicates across subscriptions would not recognise
them as one event.

Tenancy is structural: endpoints are selected by ``organisation_id`` *and* ``status='active'``, so a cross-tenant
leak here is impossible without editing the query. Publishing for an organisation with no endpoints is a no-op, not
an error: a tenant that has not configured webhooks must not have its business operations fail.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import WebhookDelivery, WebhookEndpoint, ensure_utc, utcnow

#: The closed vocabulary of published events.
#:
#: This is deliberately a small, hand-written list rather than "every audit action". An endpoint subscribes to a
#: *contract*, and a contract that grows whenever an unrelated code path adds an audit row is not a contract. Each
#: entry here is named in `docs/phase25-api-platform-implementation.md` §5.4 and covered by an end-to-end test that
#: triggers the real operation.
EVENT_DOCUMENT_CREATED = "document.created"
EVENT_DOCUMENT_APPROVED = "document.approved"
EVENT_DOCUMENT_EXPORTED = "document.exported"
EVENT_PROJECT_CREATED = "project.created"
EVENT_GLOSSARY_UPDATED = "glossary.updated"
EVENT_QUALITY_EVALUATION_COMPLETED = "quality.evaluation_completed"
EVENT_DELIVERY_PUBLISHED = "delivery.published"
EVENT_WORKFLOW_TRANSITION_COMPLETED = "workflow.transition_completed"

PUBLISHED_EVENT_TYPES: tuple[str, ...] = (
    EVENT_DOCUMENT_CREATED,
    EVENT_DOCUMENT_APPROVED,
    EVENT_DOCUMENT_EXPORTED,
    EVENT_PROJECT_CREATED,
    EVENT_GLOSSARY_UPDATED,
    EVENT_QUALITY_EVALUATION_COMPLETED,
    EVENT_DELIVERY_PUBLISHED,
    EVENT_WORKFLOW_TRANSITION_COMPLETED,
)

#: Payload schema version put on the wire, so a receiver can branch on shape rather than guess from fields.
PAYLOAD_SCHEMA_VERSION = "1"

#: Upper bound on the serialised payload. A delivery row is copied into an outbox that is scanned on every claim, so
#: an unbounded payload would slow the queue; a truncated payload is also worse than an honest failure.
MAX_PAYLOAD_BYTES = 32_768


@dataclass(frozen=True)
class PublishedEvent:
    """The outcome of one publish call."""

    event_type: str
    event_id: str
    delivery_ids: tuple[str, ...]

    @property
    def fanout(self) -> int:
        return len(self.delivery_ids)


def event_identity(event_type: str, *parts: str) -> str:
    """A stable, bounded event id derived from business identity.

    UUID-shaped (36 chars) so it fits ``webhook_deliveries.event_id`` and reads like the ids receivers already see.
    Deterministic on purpose: replaying the same business fact produces the same id, and the unique constraint then
    makes the second attempt a no-op instead of a duplicate delivery.
    """
    digest = hashlib.sha256("|".join((event_type, *parts)).encode("utf-8")).hexdigest()
    return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def subscribed_endpoints(session: Session, *, organisation_id: str, event_type: str) -> list[WebhookEndpoint]:
    """Active endpoints in this tenant that subscribe to ``event_type``.

    ``event_types`` is a space-joined closed vocabulary, matched on the whole token: a stored ``documents:read``-
    style prefix must never match ``document.created`` merely by substring.
    """
    rows = session.scalars(
        select(WebhookEndpoint).where(
            WebhookEndpoint.organisation_id == organisation_id,
            WebhookEndpoint.status == "active",
        )
    ).all()
    # Whole-token match against the stored space-joined list. Selected in SQL by tenant and status (structural
    # tenancy, so a future edit cannot widen it accidentally) and filtered here on the token, because `event_types`
    # is a short space-joined vocabulary and a `LIKE '%...%'` would let a prefix or superstring match.
    return [row for row in rows if event_type in set((row.event_types or "").split())]


def build_payload(
    *, event_type: str, event_id: str, organisation_id: str, data: Mapping[str, Any], occurred_at: datetime
) -> str:
    """The JSON body a receiver is handed.

    Keys are ordered and the schema version is explicit, because this is a published contract: a receiver parses
    it, and a field order that changed run to run would make an otherwise identical payload diff.
    """
    occurred = ensure_utc(occurred_at) or utcnow()
    document = {
        "schema_version": PAYLOAD_SCHEMA_VERSION,
        "event_id": event_id,
        "event_type": event_type,
        "organisation_id": organisation_id,
        "occurred_at": occurred.isoformat(),
        "data": dict(data),
    }
    serialised = json.dumps(document, sort_keys=True, separators=(",", ":"), default=str)
    encoded = serialised.encode("utf-8")
    if len(encoded) > MAX_PAYLOAD_BYTES:
        raise ValueError(
            f"A webhook payload of {len(encoded)} bytes exceeds the {MAX_PAYLOAD_BYTES}-byte limit; "
            "publish a reference rather than the whole object."
        )
    return serialised


def publish_event(
    session: Session,
    *,
    organisation_id: str,
    event_type: str,
    data: Mapping[str, Any],
    identity: Iterable[str],
    now: datetime | None = None,
) -> PublishedEvent:
    """Queue one event for every subscribed endpoint, **in the caller's transaction**.

    The caller must not commit before this returns, and must not catch-and-swallow its errors: that is what makes
    the delivery row and the business change atomic. An unknown ``event_type`` is a programming error and raises —
    silently publishing an event nobody can subscribe to would be a contract that lies.
    """
    if event_type not in PUBLISHED_EVENT_TYPES:
        raise ValueError(
            f"'{event_type}' is not a published event type; add it to PUBLISHED_EVENT_TYPES and its contract first."
        )
    endpoint_rows = subscribed_endpoints(session, organisation_id=organisation_id, event_type=event_type)
    event_id = event_identity(event_type, *[str(part) for part in identity])
    if not endpoint_rows:
        # A tenant with no webhook subscriptions must not pay for, or depend on, this code path.
        return PublishedEvent(event_type=event_type, event_id=event_id, delivery_ids=())

    moment = ensure_utc(now) or utcnow()
    payload = build_payload(
        event_type=event_type,
        event_id=event_id,
        organisation_id=organisation_id,
        data=data,
        occurred_at=moment,
    )

    delivery_ids: list[str] = []
    for endpoint in endpoint_rows:
        delivery = WebhookDelivery(
            organisation_id=organisation_id,
            endpoint_id=endpoint.id,
            event_id=event_id,
            event_type=event_type,
            payload=payload,
            status="pending",
            attempt_count=0,
            next_attempt_at=moment,
            created_at=moment,
        )
        # A savepoint, so a duplicate (the same event published twice in one transaction, or a replayed business
        # operation) is absorbed without poisoning the caller's transaction — the same technique the rate limiter
        # uses for its lost insert race.
        try:
            with session.begin_nested():
                session.add(delivery)
                session.flush()
        except IntegrityError:
            existing = session.scalar(
                select(WebhookDelivery.id).where(
                    WebhookDelivery.endpoint_id == endpoint.id,
                    WebhookDelivery.event_id == event_id,
                )
            )
            if existing is not None:
                delivery_ids.append(existing)
            continue
        delivery_ids.append(delivery.id)

    return PublishedEvent(
        event_type=event_type, event_id=event_id, delivery_ids=tuple(delivery_ids)
    )


# ── The eight product events ──────────────────────────────────────────────────
#
# Each wrapper exists so the *call site* reads as the business fact ("a document was approved") rather than as a
# generic publish call with a string constant. That is not cosmetic: the event type, the identity parts and the
# payload shape are the contract, and keeping them together means a reviewer can see all three at once.


def publish_document_created(
    session: Session,
    *,
    organisation_id: str,
    document_id: str,
    project_id: str,
    filename: str,
    version_number: int,
    segment_count: int,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_DOCUMENT_CREATED,
        # The version is part of the identity: superseding a document with a new source *is* a new event, while
        # re-uploading the same version is not.
        identity=(document_id, str(version_number)),
        data={
            "document_id": document_id,
            "project_id": project_id,
            "filename": filename,
            "version_number": version_number,
            "segment_count": segment_count,
        },
        now=now,
    )


def publish_document_approved(
    session: Session,
    *,
    organisation_id: str,
    document_id: str,
    project_id: str,
    approved_by_id: str | None,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_DOCUMENT_APPROVED,
        identity=(document_id,),
        data={
            "document_id": document_id,
            "project_id": project_id,
            "approved_by_id": approved_by_id,
        },
        now=now,
    )


def publish_document_exported(
    session: Session,
    *,
    organisation_id: str,
    document_id: str,
    project_id: str,
    artifact_id: str,
    filename: str,
    sha256: str,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_DOCUMENT_EXPORTED,
        # Keyed on the export artefact: exporting the same document twice is two genuine events, and each is a
        # distinct deliverable the receiver may want to fetch.
        identity=(artifact_id,),
        data={
            "document_id": document_id,
            "project_id": project_id,
            "artifact_id": artifact_id,
            "filename": filename,
            "sha256": sha256,
        },
        now=now,
    )


def publish_project_created(
    session: Session,
    *,
    organisation_id: str,
    project_id: str,
    name: str,
    source_locale: str,
    target_locale: str,
    created_by_id: str | None,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_PROJECT_CREATED,
        identity=(project_id,),
        data={
            "project_id": project_id,
            "name": name,
            "source_locale": source_locale,
            "target_locale": target_locale,
            "created_by_id": created_by_id,
        },
        now=now,
    )


def publish_glossary_updated(
    session: Session,
    *,
    organisation_id: str,
    termbase_id: str,
    concept_id: str,
    termbase_name: str,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_GLOSSARY_UPDATED,
        identity=(concept_id,),
        data={
            "termbase_id": termbase_id,
            "termbase_name": termbase_name,
            "concept_id": concept_id,
        },
        now=now,
    )


def publish_quality_evaluation_completed(
    session: Session,
    *,
    organisation_id: str,
    evaluation_id: str,
    document_id: str,
    project_id: str | None,
    score: float | None,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_QUALITY_EVALUATION_COMPLETED,
        identity=(evaluation_id,),
        data={
            "evaluation_id": evaluation_id,
            "document_id": document_id,
            "project_id": project_id,
            "score": score,
        },
        now=now,
    )


def publish_delivery_published(
    session: Session,
    *,
    organisation_id: str,
    package_id: str,
    project_id: str,
    version_number: int,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_DELIVERY_PUBLISHED,
        identity=(package_id, str(version_number)),
        data={
            "package_id": package_id,
            "project_id": project_id,
            "version_number": version_number,
        },
        now=now,
    )


def publish_workflow_transition_completed(
    session: Session,
    *,
    organisation_id: str,
    instance_id: str,
    project_id: str,
    from_stage: str,
    to_stage: str,
    now: datetime | None = None,
) -> PublishedEvent:
    return publish_event(
        session,
        organisation_id=organisation_id,
        event_type=EVENT_WORKFLOW_TRANSITION_COMPLETED,
        # A transition is identified by where it went from and to, plus the instance: re-running the same
        # transition is a replay, while a second transition to a different stage is its own event.
        identity=(instance_id, from_stage, to_stage),
        data={
            "instance_id": instance_id,
            # A workflow instance is bound to a *project*, not to a document: `workflow_instances` has no
            # document column, and publishing one would mean inventing a relationship the schema does not have.
            "project_id": project_id,
            "from_stage": from_stage,
            "to_stage": to_stage,
        },
        now=now,
    )


__all__ = [
    "EVENT_DELIVERY_PUBLISHED",
    "EVENT_DOCUMENT_APPROVED",
    "EVENT_DOCUMENT_CREATED",
    "EVENT_DOCUMENT_EXPORTED",
    "EVENT_GLOSSARY_UPDATED",
    "EVENT_PROJECT_CREATED",
    "EVENT_QUALITY_EVALUATION_COMPLETED",
    "EVENT_WORKFLOW_TRANSITION_COMPLETED",
    "MAX_PAYLOAD_BYTES",
    "PAYLOAD_SCHEMA_VERSION",
    "PUBLISHED_EVENT_TYPES",
    "PublishedEvent",
    "build_payload",
    "event_identity",
    "publish_delivery_published",
    "publish_document_approved",
    "publish_document_created",
    "publish_document_exported",
    "publish_event",
    "publish_glossary_updated",
    "publish_project_created",
    "publish_quality_evaluation_completed",
    "publish_workflow_transition_completed",
    "subscribed_endpoints",
]
