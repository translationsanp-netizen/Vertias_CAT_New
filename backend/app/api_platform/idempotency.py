"""Phase 25 — idempotency for API-platform write requests.

The platform already has an ``idempotency_key`` convention: ``document_service.create_document`` looks the key up
inside the tenant and returns the original outcome for a repeat, and ``ProcessingJob``/email messages carry keys
too. This module generalises that convention for the public API **without inventing a second meaning for it**:

* the key is still *client-supplied, tenant-scoped, opaque and optional*;
* a repeat with the same key returns the **original stored response** rather than re-running the handler, so
  there is exactly one set of side effects;
* a repeat with the same key but a **different request** is refused rather than silently answered with the
  earlier result — that is the failure mode that makes teams believe an update applied when it did not.

Two things this module adds, both because a public API needs them and the internal service calls do not:

1. **A request fingerprint.** The stored row keeps a digest of the normalised request body, so "same key,
   different body" is detectable. Without it, idempotency is a footgun: reusing a key by accident silently
   discards a legitimate write.
2. **An explicit expiry.** A key is replayable for ``api_idempotency_retention_seconds`` (default 24h) and then
   is treated as absent — the key space is bounded, and the table does not grow without limit. An expired key
   being reused is an ordinary new request, which is the documented, expected behaviour.

Scope of the guarantee
----------------------
Idempotency protects against *retries*, not against *concurrency*. Two simultaneous requests with the same key
can both pass the pre-check; the unique constraint on `(organisation_id, credential_id, idempotency_key)` then
allows only one to commit, and the loser gets the platform's ``API_IDEMPOTENCY_CONFLICT`` and should retry. That
is a deliberate choice: silently blocking the second request for the duration of the first would tie up
connections for however long a handler runs.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ApiIdempotencyRecord, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

#: Header the client sends. Chosen to match the convention already used by the platform's clients.
IDEMPOTENCY_HEADER = "Idempotency-Key"

#: Deliberately narrow: a length-bounded, printable-ASCII token. Anything else is refused rather than normalised,
#: because normalising a key means two different client strings could collide onto one stored key.
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def validate_idempotency_key(raw: str | None) -> str | None:
    """Return the key if it is usable, ``None`` if absent, and raise if it is present but malformed."""
    if raw is None:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if not _KEY_PATTERN.fullmatch(candidate):
        raise CatDomainError(
            DiagnosticErrorCode.API_IDEMPOTENCY_KEY_INVALID,
            "The Idempotency-Key header is malformed.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint=(
                "Send 8-128 characters from [A-Za-z0-9._:-]; a UUID is a good choice."
            ),
        )
    return candidate


def request_fingerprint(payload: Any) -> str:
    """A stable digest of the request body.

    JSON with sorted keys, so key order in the client's serialiser cannot produce a false "different request".
    This is compared for equality only; it is not a security boundary.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class StoredOutcome:
    """A previous response, replayed verbatim."""

    status: int
    body: str

    def parsed(self) -> Any:
        try:
            return json.loads(self.body)
        except json.JSONDecodeError:  # pragma: no cover - we only ever store what we serialised
            return self.body


def lookup(
    db: Session,
    *,
    organisation_id: str,
    credential_id: str,
    key: str,
    fingerprint: str,
) -> StoredOutcome | None:
    """Return the stored outcome for a replay, ``None`` for a fresh request, or raise on a key/body mismatch.

    An *expired* record is treated as absent. It is not deleted here: deleting on the read path would put a write
    on every replay check, and the retention sweep already handles it in bounded batches.
    """
    row = db.scalar(
        select(ApiIdempotencyRecord).where(
            ApiIdempotencyRecord.organisation_id == organisation_id,
            ApiIdempotencyRecord.credential_id == credential_id,
            ApiIdempotencyRecord.idempotency_key == key,
        )
    )
    if row is None:
        return None

    expires_at = ensure_utc(row.expires_at)
    if expires_at is not None and expires_at <= utcnow():
        # An expired key is *absent*, which means its slot must be free. Merely returning ``None`` here would leave
        # the stale row holding the unique constraint, so the fresh write's record insert would collide with it and
        # the key could never be reused after expiry — the opposite of the documented behaviour. Recycling the row
        # at read time keeps the promise; the retention sweep remains the path for keys that are never reused.
        db.delete(row)
        db.flush()
        return None

    if row.request_fingerprint != fingerprint:
        raise CatDomainError(
            DiagnosticErrorCode.API_IDEMPOTENCY_CONFLICT,
            "This Idempotency-Key was already used for a different request.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint=(
                "Reuse the key only for an identical request, or send a new key for a new request."
            ),
        )
    return StoredOutcome(status=row.response_status, body=row.response_body)


def record(
    db: Session,
    *,
    settings: Settings,
    organisation_id: str,
    credential_id: str,
    key: str,
    fingerprint: str,
    status: int,
    body: Any,
) -> None:
    """Persist the outcome of a successful write so a later replay can return it verbatim."""
    payload = body if isinstance(body, str) else json.dumps(body, sort_keys=True, default=str)
    row = ApiIdempotencyRecord(
        organisation_id=organisation_id,
        credential_id=credential_id,
        idempotency_key=key,
        request_fingerprint=fingerprint,
        response_status=status,
        response_body=payload,
        expires_at=utcnow() + timedelta(seconds=settings.api_idempotency_retention_seconds),
    )
    try:
        # A savepoint, not ``db.rollback()``: rolling the whole session back would discard the caller's write along
        # with the failed record, leaving the request in a half-state that reported no conflict. The savepoint
        # undoes only this insert.
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:
        # Two concurrent first-attempts with one key. Only one side effect happened; the other caller must retry
        # rather than be told it succeeded.
        raise CatDomainError(
            DiagnosticErrorCode.API_IDEMPOTENCY_CONFLICT,
            "A request with this Idempotency-Key is already in progress.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Retry shortly; the original request will complete.",
            retryable=True,
        ) from exc


@contextmanager
def idempotent_write(
    db: Session,
    *,
    settings: Settings,
    organisation_id: str,
    credential_id: str,
    raw_key: str | None,
    payload: Any,
) -> Iterator[StoredOutcome | None]:
    """Enforce idempotency around a write.

    Yields ``None`` when the caller should perform the write, or the ``StoredOutcome`` to return immediately.
    The caller is responsible for calling :func:`record` after a successful write; doing it here would require
    this module to know the response shape and would make it easy to record a half-built body.

    Used as::

        with idempotent_write(...) as replay:
            if replay is not None:
                return replay.status, replay.parsed()
            ...perform the write...
            record(...)
    """
    key = validate_idempotency_key(raw_key)
    if key is None:
        yield None
        return
    fingerprint = request_fingerprint(payload)
    yield lookup(
        db,
        organisation_id=organisation_id,
        credential_id=credential_id,
        key=key,
        fingerprint=fingerprint,
    )


def purge_expired_records(db: Session, *, limit: int = 500) -> int:
    """Delete expired idempotency records in bounded batches; returns the number removed."""
    from sqlalchemy import delete

    now = utcnow()
    rows = (
        db.execute(
            select(ApiIdempotencyRecord.id)
            .where(ApiIdempotencyRecord.expires_at <= now)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0
    db.execute(delete(ApiIdempotencyRecord).where(ApiIdempotencyRecord.id.in_(rows)))
    return len(rows)


__all__ = [
    "IDEMPOTENCY_HEADER",
    "StoredOutcome",
    "idempotent_write",
    "lookup",
    "purge_expired_records",
    "record",
    "request_fingerprint",
    "validate_idempotency_key",
]
