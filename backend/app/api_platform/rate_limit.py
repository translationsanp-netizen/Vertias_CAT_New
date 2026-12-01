"""Phase 25 — PostgreSQL-backed request rate limiting for API credentials.

No Redis, no broker, no in-process counter. The platform's approved coordination layer is PostgreSQL, and the
login-abuse buckets already prove the pattern works: a keyed row, an atomic upsert, bounded retention, a cleanup
pass.

Design notes that matter
------------------------
* **The increment is server-side.** ``request_count = request_count + 1`` in SQL, never a read-modify-write in
  Python. See `_consume` for the measurement that forced this.
* **Fixed windows, not a sliding log.** A window is an epoch-second bucket index, so the whole check is one
  atomic upsert per request rather than an unbounded set of timestamps. The trade-off is honest and documented:
  a client can emit up to `limit` requests at the end of one window and `limit` again at the start of the next.
  For abuse protection that is acceptable; a sliding log would be the right choice if the limit were a billing
  quota.
* **Two independent limits.** Per-credential and per-organisation. A single credential cannot exhaust its
  organisation, and one noisy credential cannot be hidden behind its tenant's headroom.
* **Fail closed.** If a limit that the operator configured is unusable (non-positive), startup refuses rather
  than running unlimited. A "protection" that silently disables itself is worse than none, because it is
  believed.
* **Keys are digests.** The bucket key is a domain-separated HMAC of the credential/organisation id, so the
  table never reveals which tenant a row belongs to beyond correlation by someone who already holds the key.
* **Key material is dedicated.** ``TMU_CAT_API_RATE_LIMIT_HMAC_SECRET``, not ``session_secret``. Buckets are
  ephemeral, so the key is rotatable on its own schedule, and rotating it merely resets live counters. Deriving it
  from the session secret would have coupled two unrelated lifecycles: an operator rotating the session secret
  would have reset every API client's counter (harmless) *and* — because the code path was shared — silently
  invalidated machine credentials (not harmless; see `app.api_platform.secrets`).
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ApiRateLimitBucket, new_uuid

_BUCKET_KEY_DOMAIN = b"veritascat:phase25:api-rate-limit-bucket:v1"


def _bucket_key(settings: Settings, *, scope: str, identifier: str) -> str:
    """A 64-character hex digest of the credential/organisation id, domain- and scope-separated.

    Keyed from the dedicated rate-limit secret. ``validate_deployment_security`` refuses to start with API rate
    limiting on and this unset, so the empty fallback below is never a production path — it exists only so a
    settings object built directly in a unit test cannot raise here instead of at validation.
    """
    root = settings.api_rate_limit_hmac_secret.encode("utf-8")
    key = hmac.new(root, _BUCKET_KEY_DOMAIN + scope.encode("utf-8"), hashlib.sha256).digest()
    return hmac.new(key, identifier.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class RateLimitDecision:
    """The outcome of one rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_at_epoch: int
    scope: str

    def headers(self) -> dict[str, str]:
        """Standard rate-limit headers, so a client can back off without guessing."""
        return {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": str(self.reset_at_epoch),
        }


def _consume(
    db: Session, *, settings: Settings, scope: str, identifier: str, limit: int, now: float
) -> RateLimitDecision:
    """Atomically count one request in the current window and decide.

    The increment is a **server-side** ``request_count = request_count + 1``, not a read-modify-write in Python.
    That distinction is the whole correctness of this limiter and it was measured, not assumed: an earlier version
    of this function loaded the row, added one and flushed, and under ten concurrent PostgreSQL connections against
    a limit of five, *ten* requests were allowed — every transaction read the same stale counter and wrote back the
    same value (a classic lost update). The unique constraint only prevents duplicate *inserts*; it cannot prevent
    two transactions overwriting each other's update.

    Sequence, and why each step is needed:

    1. ``UPDATE … SET request_count = request_count + 1 WHERE (scope, bucket_key, window_key)`` — atomic under
       READ COMMITTED, because PostgreSQL re-reads the row under a row lock for the mutation.
    2. If no row was updated, this is the first request in the window: ``INSERT`` a fresh row. A concurrent worker
       may win the insert; the ``IntegrityError`` is then handled by retrying step 1, which now finds its row.
    3. Re-read the counter in the same transaction. The row is locked by our own update, so the value read is the
       one this transaction produced — no extra locking needed.

    The consequence is exact accounting: every request is counted, and the limit is honoured precisely rather than
    approximately.
    """
    from datetime import UTC, datetime

    from sqlalchemy import update

    window_seconds = settings.api_rate_limit_window_seconds
    window_key = int(now // window_seconds)
    key = _bucket_key(settings, scope=scope, identifier=identifier)
    reset_at = (window_key + 1) * window_seconds

    def _increment() -> int | None:
        result = db.execute(
            update(ApiRateLimitBucket)
            .where(
                ApiRateLimitBucket.scope == scope,
                ApiRateLimitBucket.bucket_key == key,
                ApiRateLimitBucket.window_key == window_key,
            )
            .values(request_count=ApiRateLimitBucket.request_count + 1)
        )
        if result.rowcount != 1:
            return None
        return db.execute(
            select(ApiRateLimitBucket.request_count).where(
                ApiRateLimitBucket.scope == scope,
                ApiRateLimitBucket.bucket_key == key,
                ApiRateLimitBucket.window_key == window_key,
            )
        ).scalar_one()

    count = _increment()

    if count is None:
        # A Core INSERT, deliberately not an ORM object: a failed ``db.add(...)`` leaves the row pending in the
        # session, so the next flush (at commit) would retry the insert and raise again — turning a handled race
        # into a 500. A statement leaves nothing behind to retry.
        from sqlalchemy import insert

        statement = insert(ApiRateLimitBucket).values(
            id=new_uuid(),
            scope=scope,
            bucket_key=key,
            window_key=window_key,
            request_count=1,
            window_started_at=datetime.fromtimestamp(window_key * window_seconds, UTC),
            expires_at=datetime.fromtimestamp(
                reset_at + settings.api_rate_limit_retention_seconds, UTC
            ),
            created_at=datetime.now(UTC),
        )
        try:
            # A savepoint so a lost insert race does not undo anything else in the caller's transaction.
            with db.begin_nested():
                db.execute(statement)
            count = 1
        except IntegrityError:
            # Another worker created this window's row first. Its row exists now, so take the update path.
            count = _increment()
            if count is None:  # pragma: no cover - only if the row vanished between flush and re-read
                return RateLimitDecision(False, limit, 0, reset_at, scope)

    remaining = limit - count
    return RateLimitDecision(remaining >= 0, limit, remaining, reset_at, scope)


def check_rate_limits(
    db: Session, *, settings: Settings, credential_id: str, organisation_id: str, now: float | None = None
) -> RateLimitDecision:
    """Apply the per-credential limit, then the per-organisation limit.

    The credential limit is consumed first so a credential that is already over its own limit does not also
    spend its organisation's headroom on the refused request. The stricter of the two decisions is returned.
    """
    moment = time.time() if now is None else now

    credential_decision = _consume(
        db,
        settings=settings,
        scope="credential",
        identifier=credential_id,
        limit=settings.api_rate_limit_per_credential,
        now=moment,
    )
    if not credential_decision.allowed:
        return credential_decision

    organisation_decision = _consume(
        db,
        settings=settings,
        scope="organisation",
        identifier=organisation_id,
        limit=settings.api_rate_limit_per_organisation,
        now=moment,
    )
    if not organisation_decision.allowed:
        return organisation_decision
    return credential_decision


def purge_expired_buckets(db: Session, *, settings: Settings, limit: int = 500) -> int:
    """Delete expired bucket rows in bounded batches; returns how many were removed.

    Bounded on purpose: an unbounded DELETE after a long outage would hold locks on a hot table.
    """
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    rows = (
        db.execute(
            select(ApiRateLimitBucket.id)
            .where(ApiRateLimitBucket.expires_at <= now)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    db.execute(delete(ApiRateLimitBucket).where(ApiRateLimitBucket.id.in_(rows)))
    return len(rows)
