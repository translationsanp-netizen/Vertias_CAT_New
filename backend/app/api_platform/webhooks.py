"""Phase 25 — webhook signing, delivery and retry.

Delivery model
--------------
This module reuses the delivery discipline that Phase 19 established for notification email, because the problem
is the same shape: a row in PostgreSQL *is* the queue, a bounded batch is claimed, one transaction per delivery,
and an append-only attempt history is the evidence.

* **Claiming** mirrors ``app.services.notification_worker.claim_deliveries``: ``SELECT … FOR UPDATE SKIP LOCKED``
  on PostgreSQL so concurrent runners take disjoint batches, with a guarded ``UPDATE … WHERE id = ? AND status IN
  (...)`` per row and a ``rowcount == 1`` check so a loser skips rather than double-sends. On SQLite (used by the
  unit-test fixtures, not by production) the guarded UPDATE alone is the guarantee.
* **Attempt history is append-only.** One row per attempt, ``(delivery_id, attempt_number)`` unique, written
  *before* the HTTP call with outcome ``retryable_failure`` and rewritten... no: rewritten would not be
  append-only. The attempt row is written *after* the call with its true outcome, and the delivery row carries
  the running ``attempt_count``. A crash between the call and the write loses the attempt record, which is why
  the delivery is retried and the receiver may see a duplicate — that is what at-least-once means, and it is
  documented rather than papered over.
* **Terminal on exhaustion.** After ``webhook_delivery_max_attempts`` the delivery becomes ``dead_letter``:
  never claimed again, visible to administrators, retried only by an explicit authorised action. There is no
  silent infinite retry.

Signing
-------
Standard HMAC-SHA256 over ``{timestamp}.{raw_body}`` with the endpoint's secret, delivered as a header set
resembling the widely implemented Stripe scheme, because "no custom crypto" includes not inventing a novel
signature *envelope*. The timestamp is inside the signed material, so a captured signature cannot be replayed
with a new time; the receiver rejects an old timestamp.

* **At-least-once, no ordering.** Documented in the response headers and the admin UI. Receivers must dedupe on
  ``X-Vertias-Event-Id`` and must not assume event ``n+1`` arrives after event ``n`` — retries of an older event
  can and will land later than a newer one.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.api_platform.endpoint_policy import PinnedURL, WebhookAddressRefused, resolve_and_pin
from app.api_platform.secrets import decrypt_webhook_secret
from app.config import Settings
from app.db.models import (
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    utcnow,
)
from app.services.mfa_service import MfaSecretIntegrityError

# Delivery states. Terminal states are never claimed again.
STATUS_PENDING = "pending"
STATUS_DELIVERING = "delivering"
STATUS_DELIVERED = "delivered"
STATUS_RETRYABLE_FAILED = "retryable_failed"
STATUS_DEAD_LETTER = "dead_letter"
TERMINAL_STATUSES = frozenset({STATUS_DELIVERED, STATUS_DEAD_LETTER})
CLAIMABLE_STATUSES = (STATUS_PENDING, STATUS_RETRYABLE_FAILED)

SIGNATURE_TIMESTAMP_HEADER = "X-Vertias-Timestamp"
SIGNATURE_HEADER = "X-Vertias-Signature"
EVENT_ID_HEADER = "X-Vertias-Event-Id"
EVENT_TYPE_HEADER = "X-Vertias-Event-Type"
DELIVERY_ID_HEADER = "X-Vertias-Delivery-Id"

#: Recommended tolerance for receivers. Documented, not enforced here — we sign, the receiver verifies.
SIGNATURE_TOLERANCE_SECONDS = 300


def sign_payload(secret: str, *, timestamp: int, body: bytes) -> str:
    """``v1=<hex hmac-sha256>`` over ``"{timestamp}.{body}"``.

    The scheme name (``v1=``) is included so the algorithm can be rotated later without ambiguity, and so a
    receiver's parser can reject a scheme it does not implement rather than misinterpreting the digest.
    """
    signed = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"v1={digest}"


def verify_signature(secret: str, *, timestamp: int, body: bytes, signature: str) -> bool:
    """The reference verification, exposed so integrators can be tested against our exact construction."""
    try:
        return hmac.compare_digest(sign_payload(secret, timestamp=timestamp, body=body), signature)
    except (TypeError, ValueError):
        return False


def signature_headers(
    secret: str, *, event_id: str, event_type: str, delivery_id: str, body: bytes, timestamp: int | None = None
) -> dict[str, str]:
    """Build the full header set for one delivery."""
    ts = int(datetime.now(UTC).timestamp()) if timestamp is None else int(timestamp)
    return {
        SIGNATURE_TIMESTAMP_HEADER: str(ts),
        SIGNATURE_HEADER: sign_payload(secret, timestamp=ts, body=body),
        EVENT_ID_HEADER: event_id,
        EVENT_TYPE_HEADER: event_type,
        DELIVERY_ID_HEADER: delivery_id,
        "Content-Type": "application/json",
        "User-Agent": "VertiasCAT-Webhooks/1",
        # Explicitly documented on every request, so an integrator who reads only the traffic still learns this.
        "X-Vertias-Delivery-Semantics": "at-least-once; ordering not guaranteed",
    }


# ── HTTP transport ───────────────────────────────────────────────────────────


class WebhookTransport(Protocol):
    """The seam between delivery bookkeeping and the network.

    An interface rather than a direct ``httpx`` call so tests can assert signing and retry behaviour without a
    socket, and so a deployment can substitute a transport that egresses through a proxy.
    """

    def post(
        self, url: Any, *, body: bytes, headers: dict[str, str], timeout: float
    ) -> tuple[int, str]:
        """``url`` is a :class:`PinnedURL` (an address literal plus the registered name), not a hostname.

        Typed loosely because the seam must also accept a plain string in tests and in a substitute transport;
        an implementation that receives a string is expected to call
        :func:`~app.api_platform.endpoint_policy.resolve_and_pin` itself. Return ``(status_code, response_text)``;
        raise on a transport-level failure.
        """
        ...


@dataclass
class HttpWebhookTransport:
    """The real transport. Two properties, both load-bearing against SSRF:

    * **Redirects are not followed.** A 30x to another host would move the signed body to an origin the
      administrator never approved — and, because the redirect target is chosen by the responder, it would bypass
      the per-attempt address check entirely.
    * **It connects to a pinned address.** It receives a
      :class:`~app.api_platform.endpoint_policy.PinnedURL`, whose ``connect_host`` was validated immediately
      before the call, and connects there directly. The registered hostname is *not* resolved again inside the
      HTTP client.

    The original name is preserved for TLS SNI, certificate verification and the ``Host`` header, so the receiver
    sees an ordinary request for its own domain while the socket can only reach the address we checked. ``httpcore``
    reads ``request.extensions["sni_hostname"]`` and passes it to ``start_tls`` as ``server_hostname``, which is
    both what is presented in SNI and what the certificate is verified against; without that override it would
    default to the URL host — now a literal — and every request to a name-based receiver would fail verification.

    That is the difference between "the policy once validated this hostname" and "this socket reaches the address
    that was validated".
    """

    def post(self, url: Any, *, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, str]:
        import httpx

        pinned = url if isinstance(url, PinnedURL) else resolve_and_pin(str(url))
        request_headers = dict(headers)
        # The connection URL carries the literal; the ``Host`` header must still be the registered name.
        request_headers["Host"] = pinned.host_header()
        with httpx.Client(follow_redirects=False, timeout=timeout, verify=True) as client:
            request = client.build_request(
                "POST", pinned.request_url(), content=body, headers=request_headers
            )
            # Verify and present the registered hostname, not the address we dialled.
            request.extensions["sni_hostname"] = pinned.sni_hostname()
            response = client.send(request)
            # Bounded: a receiver returning a megabyte of HTML must not bloat the delivery row.
            return response.status_code, response.text[:500]


# ── Retry schedule ───────────────────────────────────────────────────────────


def retry_delay_seconds(
    attempt_number: int, *, base_seconds: int, max_seconds: int
) -> int:
    """Bounded exponential backoff: ``base * 2**(attempt-1)`` capped at ``max_seconds``.

    Exponential rather than linear so a receiver that is down for an hour is not hammered during it, and capped
    so the last retry is still within the retention window. No jitter: the schedule must be predictable for
    administrators reading the delivery history, and the receiver population is small enough that thundering-herd
    is not the dominant risk.
    """
    exponent = max(0, int(attempt_number) - 1)
    # Cap the shift before it overflows; 2**62 is already far beyond any configured max.
    if exponent > 62:
        return int(max_seconds)
    return int(min(max_seconds, base_seconds * (2**exponent)))


# ── Delivery claim / execute ─────────────────────────────────────────────────


def _due_condition(now: datetime) -> Any:
    return (
        WebhookDelivery.status.in_(CLAIMABLE_STATUSES)
        & or_(WebhookDelivery.next_attempt_at.is_(None), WebhookDelivery.next_attempt_at <= now)
    )


def claim_deliveries(
    db: Session, *, limit: int = 20, now: datetime | None = None, organisation_id: str | None = None
) -> list[str]:
    """Claim a bounded batch of due deliveries, disjoint across concurrent runners."""
    moment = now or utcnow()
    dialect = db.get_bind().dialect.name
    stmt = select(WebhookDelivery.id).where(_due_condition(moment))
    if organisation_id:
        stmt = stmt.where(WebhookDelivery.organisation_id == organisation_id)
    stmt = stmt.order_by(WebhookDelivery.next_attempt_at.asc(), WebhookDelivery.id.asc()).limit(limit)
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    candidates = list(db.scalars(stmt).all())
    if not candidates:
        return []

    claimed: list[str] = []
    for delivery_id in candidates:
        result = db.execute(
            update(WebhookDelivery)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.status.in_(CLAIMABLE_STATUSES),
                or_(
                    WebhookDelivery.next_attempt_at.is_(None),
                    WebhookDelivery.next_attempt_at <= moment,
                ),
            )
            .values(status=STATUS_DELIVERING)
        )
        if result.rowcount == 1:
            claimed.append(delivery_id)
    db.commit()
    return claimed


def _record_attempt(
    db: Session,
    *,
    delivery: WebhookDelivery,
    outcome: str,
    response_status: int | None,
    error: str = "",
) -> WebhookDeliveryAttempt:
    """Append one attempt row.

    ``delivery.attempt_count`` is incremented exactly once per attempt *before* this is called, so it already holds
    this attempt's 1-based number. Deriving the number here instead of at the call site is what keeps the two
    representations (the running counter and the append-only history) from drifting.
    """
    attempt = WebhookDeliveryAttempt(
        delivery_id=delivery.id,
        organisation_id=delivery.organisation_id,
        attempt_number=int(delivery.attempt_count or 0),
        outcome=outcome,
        response_status=response_status,
        error=error[:500],
    )
    db.add(attempt)
    return attempt


def deliver_one(
    db: Session,
    *,
    settings: Settings,
    delivery: WebhookDelivery,
    transport: WebhookTransport,
    now: datetime | None = None,
) -> str:
    """Attempt one delivery and record the truth about what happened. Returns the resulting status.

    Every branch writes exactly one attempt row, so the history is complete even for the refusals: an endpoint that
    was disabled mid-flight, a secret that fails AEAD authentication, and a receiver that answered ``500`` are
    each evidence, not an absence.
    """
    moment = now or utcnow()
    endpoint = db.get(WebhookEndpoint, delivery.endpoint_id)
    # One place counts the attempt, so every branch below (including the refusals that never reach the network)
    # increments exactly once and the append-only history stays in step with the counter.
    delivery.attempt_count = int(delivery.attempt_count or 0) + 1

    def _fail(outcome: str, *, status: int | None, error: str, retry: bool) -> str:
        # The attempt has already been counted by the caller (exactly once, before every branch), so this only
        # records the outcome and decides what happens next.
        _record_attempt(
            db, delivery=delivery, outcome=outcome, response_status=status, error=error
        )
        if not retry:
            delivery.status = STATUS_DEAD_LETTER
            delivery.next_attempt_at = None
            delivery.last_error = error[:500]
            return delivery.status

        if delivery.attempt_count >= settings.webhook_delivery_max_attempts:
            delivery.status = STATUS_DEAD_LETTER
            delivery.next_attempt_at = None
            delivery.last_error = f"max attempts reached: {error}"[:500]
            return delivery.status

        delivery.status = STATUS_RETRYABLE_FAILED
        delay = retry_delay_seconds(
            delivery.attempt_count,
            base_seconds=settings.webhook_retry_base_seconds,
            max_seconds=settings.webhook_retry_max_seconds,
        )
        delivery.next_attempt_at = moment + timedelta(seconds=delay)
        delivery.last_error = error[:500]
        return delivery.status

    if endpoint is None or endpoint.status != "active":
        return _fail(
            "terminal_failure", status=None, error="endpoint_missing_or_disabled", retry=False
        )

    try:
        secret = decrypt_webhook_secret(
            settings,
            organisation_id=delivery.organisation_id,
            endpoint_id=endpoint.id,
            ciphertext=endpoint.secret_ciphertext,
            nonce=endpoint.secret_nonce,
            key_version=endpoint.secret_key_version,
        )
    except MfaSecretIntegrityError:
        # Terminal: a delivery signed with a secret we cannot authenticate is worse than no delivery, and
        # retrying cannot repair a keyring problem.
        return _fail(
            "terminal_failure", status=None, error="signing_secret_integrity_failed", retry=False
        )

    body = delivery.payload.encode("utf-8")
    headers = signature_headers(
        secret,
        event_id=delivery.event_id,
        event_type=delivery.event_type,
        delivery_id=delivery.id,
        body=body,
    )

    # Re-validate and pin the destination on *every* attempt. This is the SSRF control that matters: the URL was
    # checked when the subscription was created, but a hostname that was public then can resolve privately now
    # (DNS rebinding) and no write-time check can see that. Doing it here — in the delivery path, once per attempt
    # — is what makes the guarantee hold for retries too.
    try:
        pinned = resolve_and_pin(endpoint.url)
    except WebhookAddressRefused as exc:
        # Terminal, not retryable: the operator registered a destination that does not currently resolve to a
        # public address. Retrying would keep resolving the same name and could connect to an internal service the
        # moment the attacker flips the record. An administrator has to fix the endpoint.
        return _fail("terminal_failure", status=None, error=f"address_refused:{exc}", retry=False)

    try:
        # The response body is deliberately discarded: persisting any part of a receiver's response would put
        # arbitrary remote content in our database, and the status code plus the exception class are what an
        # administrator can act on.
        status_code, _text = transport.post(
            pinned,
            body=body,
            headers=headers,
            timeout=float(settings.webhook_delivery_timeout_seconds),
        )
    except Exception as exc:  # noqa: BLE001 - any transport failure is a retryable failure, never a crash
        # Only the exception *class* is persisted: a message can contain a URL, a header or a resolved address.
        return _fail(
            "retryable_failure", status=None, error=f"transport_{type(exc).__name__}", retry=True
        )

    if 200 <= status_code < 300:
        _record_attempt(
            db, delivery=delivery, outcome="delivered", response_status=status_code, error=""
        )
        delivery.status = STATUS_DELIVERED
        delivery.delivered_at = moment
        delivery.next_attempt_at = None
        delivery.last_error = ""
        return delivery.status

    # 4xx (except 408/429) means the receiver will not accept this payload as sent: retrying is pointless and
    # looks like an attack to the receiver. 408/429 are "try again".
    if 400 <= status_code < 500 and status_code not in (408, 429):
        return _fail(
            "terminal_failure",
            status=status_code,
            error=f"receiver_rejected_{status_code}",
            retry=False,
        )
    return _fail(
        "retryable_failure",
        status=status_code,
        error=f"receiver_error_{status_code}" if status_code else "receiver_empty_status",
        retry=True,
    )


def run_once(
    db: Session,
    *,
    settings: Settings,
    transport: WebhookTransport | None = None,
    limit: int = 20,
    organisation_id: str | None = None,
) -> dict[str, int]:
    """Claim and attempt a batch; one transaction per delivery so one poisoned row cannot stall the rest."""
    active_transport: WebhookTransport = transport or HttpWebhookTransport()
    claimed = claim_deliveries(db, limit=limit, organisation_id=organisation_id)
    counts = {"claimed": len(claimed), "delivered": 0, "retryable_failed": 0, "dead_letter": 0}
    for delivery_id in claimed:
        delivery = db.get(WebhookDelivery, delivery_id)
        if delivery is None:  # pragma: no cover - claimed under the same session
            continue
        try:
            final = deliver_one(
                db, settings=settings, delivery=delivery, transport=active_transport
            )
            db.commit()
        except Exception:  # noqa: BLE001 - isolate the batch
            db.rollback()
            continue
        if final in counts:
            counts[final] += 1
    return counts


def purge_old_deliveries(db: Session, *, settings: Settings, limit: int = 500) -> int:
    """Delete terminal deliveries past the retention window in bounded batches.

    Attempt rows cascade with their delivery (configured in the migration), so history does not outlive its
    subject and no orphan attempt rows accumulate.
    """
    cutoff = utcnow() - timedelta(days=settings.webhook_delivery_retention_days)
    rows = (
        db.execute(
            select(WebhookDelivery.id)
            .where(
                WebhookDelivery.status.in_(tuple(TERMINAL_STATUSES)),
                WebhookDelivery.created_at <= cutoff,
            )
            .limit(limit)
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    from sqlalchemy import delete

    db.execute(delete(WebhookDeliveryAttempt).where(WebhookDeliveryAttempt.delivery_id.in_(rows)))
    db.execute(delete(WebhookDelivery).where(WebhookDelivery.id.in_(rows)))
    return len(rows)


__all__ = [
    "CLAIMABLE_STATUSES",
    "EVENT_ID_HEADER",
    "SIGNATURE_HEADER",
    "SIGNATURE_TIMESTAMP_HEADER",
    "SIGNATURE_TOLERANCE_SECONDS",
    "STATUS_DEAD_LETTER",
    "STATUS_DELIVERED",
    "STATUS_DELIVERING",
    "STATUS_PENDING",
    "STATUS_RETRYABLE_FAILED",
    "TERMINAL_STATUSES",
    "HttpWebhookTransport",
    "WebhookTransport",
    "claim_deliveries",
    "deliver_one",
    "purge_old_deliveries",
    "retry_delay_seconds",
    "run_once",
    "sign_payload",
    "signature_headers",
    "verify_signature",
]
