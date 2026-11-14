"""Minimal JSON-over-HTTP transport for optional external MT providers (Phase 5).

Uses the Python standard library only (zero new dependencies, zero-cost constraint).
The transport is an injectable callable so tests never perform network I/O.

Privacy invariants:
- Authorization headers are attached here and never returned, logged, or embedded in
  raised errors.
- Response bodies are size-capped before parsing; error snippets are truncated and
  cannot include request headers.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import socket
import urllib.error
import urllib.request
from typing import Any, Callable


class MtHttpError(Exception):
    """Transport-level failure classified for the adapter layer."""

    def __init__(
        self,
        *,
        kind: str,  # "timeout" | "http" | "network" | "invalid_response"
        message: str,
        status: int | None = None,
        body_snippet: str = "",
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.body_snippet = body_snippet


@dataclass(frozen=True)
class MtHttpResponse:
    status: int
    body: Any  # parsed JSON (dict/list) or raw text when not JSON


# Signature of an injectable transport: (url, payload, headers, timeout, max_bytes).
PostJsonFn = Callable[[str, dict[str, Any], dict[str, str], float, int], MtHttpResponse]
GetJsonFn = Callable[[str, dict[str, str], float, int], MtHttpResponse]


def _parse_body(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw.decode("utf-8", errors="replace")


def _urlopen_json(
    url: str,
    *,
    method: str,
    payload: dict[str, Any] | None,
    headers: dict[str, str],
    timeout: float,
    max_bytes: int,
) -> MtHttpResponse:
    data = None
    req_headers = dict(headers)
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 — base URL is admin-configured
            raw = resp.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise MtHttpError(
                    kind="invalid_response",
                    message="Provider response exceeded the configured size cap.",
                    status=getattr(resp, "status", None),
                )
            return MtHttpResponse(status=getattr(resp, "status", 200) or 200, body=_parse_body(raw))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(min(max_bytes, 4096))
        except Exception:  # noqa: BLE001 — body may be unreadable; snippet stays best-effort
            raw = b""
        raise MtHttpError(
            kind="http",
            message=f"Provider returned HTTP {exc.code}.",
            status=exc.code,
            body_snippet=raw.decode("utf-8", errors="replace")[:512],
        ) from None
    except (TimeoutError, socket.timeout):
        raise MtHttpError(kind="timeout", message="Provider request timed out.") from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise MtHttpError(kind="timeout", message="Provider request timed out.") from None
        raise MtHttpError(kind="network", message="Provider endpoint unreachable.") from None
    except OSError:
        raise MtHttpError(kind="network", message="Provider endpoint unreachable.") from None


def default_post_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
    max_bytes: int,
) -> MtHttpResponse:
    return _urlopen_json(
        url, method="POST", payload=payload, headers=headers, timeout=timeout, max_bytes=max_bytes
    )


def default_get_json(
    url: str,
    headers: dict[str, str],
    timeout: float,
    max_bytes: int,
) -> MtHttpResponse:
    return _urlopen_json(url, method="GET", payload=None, headers=headers, timeout=timeout, max_bytes=max_bytes)
