"""Real-browser harness for the Phase 24 single-sign-on cookie flow.

Why this exists
---------------
Every other Phase 24 test drives the application through `httpx`/`TestClient`, which has a cookie jar and no
browser inside it. That is exactly the wrong instrument for a question about **cookies**, because the properties
that decide whether the flow works do not live in our code:

* whether a browser *stores* a `Set-Cookie` at all (a cross-site response setting `SameSite=Lax` is dropped by
  Chromium before it reaches the jar — it is not a "sent or not sent" question);
* whether it *sends* that cookie on a subsequent `fetch`, which depends on `SameSite`, the credentials mode, and
  whether the two origins are one *site* — not one origin;
* how a browser behaves when third-party cookies are blocked, which no server-side test can express.

So this module runs two real servers, on two genuinely distinct origins, with real TLS, and drives Chromium
through the flow with Playwright. The assertions are made from the browser's side: which cookies exist in the
context, which ones the server actually received, and what the redemption answered.

Two site layouts, because the deployment question is a *site* question
---------------------------------------------------------------------
* ``same-site`` (the architecture this project requires): ``cat.example.test`` and ``api.cat.example.test`` —
  different origins, one registrable domain. Cookies are first-party; no third-party-cookie dependency.
* ``cross-site`` (the layout review round 3 rejected as a default): ``cat.example.test`` and
  ``cat-api.example.net`` — different sites, where only ``SameSite=None`` can work and only in a browser that
  permits third-party cookies.

A journey is expressed as composable stages, so a test can own any single step: `start-sso` (the application's
`start` call), `callback` (a top-level navigation to the API, which is what the identity provider performs),
`probe` (a credentials-carrying cross-origin `fetch` made before the callback), `redeem-only`, `full`
(start → callback → redemption, the whole journey), `handoff-only` (the whole journey *except* the redemption, so
a test can spend the single-use handoff itself) and `second-browser` (a fresh context, which must fail).

Both are served over HTTPS from a throwaway self-signed certificate, because every cookie in this flow is
``Secure`` and a real browser refuses to store a ``Secure`` cookie from an insecure origin. Hostnames are mapped
to the loopback interface with ``--host-resolver-rules``, which is the same mechanism a developer uses to test a
deployment locally and does not touch DNS.

The skip contract
-----------------
A missing browser is a **skipped** test with a message naming what was missing, never a pass. The runner is
``scripts/verify_sso_browser_flow.sh``; see `docs/phase24-identity-federation.md` §5.1 for how the sandbox that
produced the recorded evidence supplied Chromium.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

#: Where the harness looks for a Chromium binary. `TMU_CAT_TEST_CHROMIUM` is the supported way in, because only
#: the machine running the suite knows where its browser is: `scripts/verify_sso_browser_flow.sh` provisions one
#: under `TMU_CAT_BROWSER_WORKDIR` (default `/tmp/tmu-browser`) and sets the variable. The system paths afterwards
#: cover a machine that simply has `chromium` installed.
CHROMIUM_CANDIDATES = (
    os.environ.get("TMU_CAT_TEST_CHROMIUM", ""),
    os.path.join(os.environ.get("TMU_CAT_BROWSER_WORKDIR", "/tmp/tmu-browser"), "chromium"),
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
)

#: The Playwright-core module the harness drives. Installed by `scripts/verify_sso_browser_flow.sh`, not by the
#: application's package.json: the running application does not need a browser, and only this test does.
PLAYWRIGHT_DIRS = (
    os.environ.get("TMU_CAT_TEST_PLAYWRIGHT_CORE", ""),
    os.path.join(os.environ.get("TMU_CAT_BROWSER_WORKDIR", "/tmp/tmu-browser"), "node_modules"),
    str(Path(__file__).resolve().parents[3] / "node_modules"),
)


def _find_chromium() -> str:
    for candidate in CHROMIUM_CANDIDATES:
        if not candidate:
            continue
        if "*" in candidate:
            matches = sorted(Path("/").glob(candidate.lstrip("/"))) if candidate.startswith("/") else []
            if matches:
                return str(matches[-1])
            continue
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return ""


def _find_playwright() -> str:
    for candidate in PLAYWRIGHT_DIRS:
        if candidate and Path(candidate, "playwright-core").is_dir():
            return candidate
    return ""


CHROMIUM = _find_chromium()
PLAYWRIGHT = _find_playwright()
NODE = os.environ.get("TMU_CAT_TEST_NODE", "node")

#: Chromium needs its own shared libraries; a sandbox that built NSS from source points here. Empty is fine when
#: the browser is a normal distribution package.
EXTRA_LIBRARY_PATH = os.environ.get("TMU_CAT_TEST_CHROMIUM_LDPATH", "")

def _node_env() -> dict[str, str]:
    """Environment for every child process: where Playwright and Chromium are, plus any extra library path."""
    env = dict(os.environ)
    env["PW_DIR"] = PLAYWRIGHT
    env["CHROMIUM_BIN"] = CHROMIUM
    if EXTRA_LIBRARY_PATH:
        env["LD_LIBRARY_PATH"] = (
            EXTRA_LIBRARY_PATH + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        )
    return env


def _probe_browser() -> str:
    """Empty when the browser actually starts, otherwise what it said when it did not.

    A Chromium that exists but cannot load its shared libraries is a broken *setup*, not a failing test: without
    this check a missing `libnspr4.so` would surface as fourteen assertion failures that look like product bugs.
    """
    if not CHROMIUM or not PLAYWRIGHT:
        return ""
    try:
        probe = subprocess.run([CHROMIUM, "--version"], capture_output=True, text=True, timeout=120, env=_node_env())
    except (OSError, subprocess.SubprocessError) as error:  # pragma: no cover - environment-specific
        return f"could not execute {CHROMIUM}: {error}"
    if probe.returncode != 0:
        return (probe.stderr or probe.stdout).strip()[:400]
    return ""


#: The harness's own preconditions. A missing or unstartable browser is a *setup* problem, not a passing test
#: suite, so the module skips — loudly, with the reason printed — and the run that produced the evidence in the
#: ADR is reproducible with `scripts/verify_sso_browser_flow.sh`.
BROWSER_PROBLEM = _probe_browser()
BROWSER_MISSING_REASON = (
    "a real browser is required and none usable was found: set TMU_CAT_TEST_CHROMIUM to a Chromium binary and "
    "TMU_CAT_TEST_PLAYWRIGHT_CORE to a directory containing playwright-core, or run "
    "scripts/verify_sso_browser_flow.sh provision (see docs/phase24-identity-federation.md §5.1). "
    f"chromium={CHROMIUM or '<missing>'} playwright_core={PLAYWRIGHT or '<missing>'} node={NODE!r} "
    f"problem={BROWSER_PROBLEM or '<none>'}"
)
BROWSER_AVAILABLE = bool(CHROMIUM and PLAYWRIGHT and not BROWSER_PROBLEM)
requires_browser = pytest.mark.skipif(not BROWSER_AVAILABLE, reason=BROWSER_MISSING_REASON)


# ══════════════════════════════════════════════════════════════════════════════
# TLS material
# ══════════════════════════════════════════════════════════════════════════════


def _certificate(tmp_path: Path, hosts: tuple[str, ...]) -> tuple[str, str]:
    """A throwaway self-signed certificate covering every host the flow uses.

    Real TLS, not a mock: `Secure` cookies are only stored over HTTPS, and the whole point of this module is to
    observe what a real browser does. The browser is launched with `--ignore-certificate-errors`, which is what
    makes a self-signed certificate usable here without weakening anything the tests assert.
    """
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    if cert.is_file() and key.is_file():
        return str(cert), str(key)
    san = ",".join(f"DNS:{host}" for host in hosts)
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert), "-days", "2",
            "-subj", f"/CN={hosts[0]}", "-addext", f"subjectAltName={san}",
        ],
        check=True,
        capture_output=True,
    )
    return str(cert), str(key)


# ══════════════════════════════════════════════════════════════════════════════
# The two servers: an API and an application, on genuinely different origins
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class SsoBrowserServer:
    """A real HTTP/HTTPS server that speaks the *production* cookie policy for this phase.

    It is not the FastAPI application: the application's routes are already covered by the integration suite, and
    re-implementing them here would test the harness rather than the product. What is re-implemented is the
    **cookie contract** — names, attributes, paths, expiry, single use, binding — taken from
    `app/api/identity_sso_routes.py` and `app/identity/sso_handoff.py`, and a test asserts the constants match so
    the harness cannot drift from the product.
    """

    site: str
    samesite: str
    frontend_origin: str
    api_origin: str = ""
    received: list[dict[str, Any]] = field(default_factory=list)
    handoffs: dict[str, str] = field(default_factory=dict)  # raw handoff -> binding, one use each
    live_bindings: set[str] = field(default_factory=set)
    _api: ThreadingHTTPServer | None = None
    _frontend: ThreadingHTTPServer | None = None
    _threads: list[threading.Thread] = field(default_factory=list)
    #: Set by `start_plaintext`: no TLS, so the browser must be the thing that refuses the `Secure` cookie.
    _plain: bool = False

    # ── helpers ───────────────────────────────────────────────────────────────
    @property
    def cookies_received(self) -> list[str]:
        return [entry["cookie"] for entry in self.received]

    def reset(self) -> None:
        self.received.clear()
        self.handoffs.clear()
        self.live_bindings.clear()

    def _attributes(self) -> str:
        # Mirrors the product exactly: HttpOnly, Secure, the derived SameSite, and the SSO path prefix.
        return f"Path=/api/v1/auth/sso; HttpOnly; Secure; SameSite={self.samesite}"

    # ── API ───────────────────────────────────────────────────────────────────
    def _api_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:  # noqa: D401 - silence the default access log
                return

            def _cors(self) -> dict[str, str]:
                return {
                    "Access-Control-Allow-Origin": server.frontend_origin,
                    "Access-Control-Allow-Credentials": "true",
                    "Access-Control-Allow-Headers": "content-type",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                    "Vary": "Origin",
                }

            def _record_set_cookie(self, value: str) -> None:
                """Remember the `Set-Cookie` this response sent, so a test can distinguish "not sent" from
                "sent and refused by the browser" — the distinction the schemeful rule exists for."""
                if server.received:
                    server.received[-1]["set_cookie"] += value

            def _json(self, status: int, payload: dict[str, Any], extra: dict[str, str] | None = None) -> None:
                body = json.dumps(payload).encode()
                headers = {"Content-Type": "application/json", "Content-Length": str(len(body))}
                headers.update(self._cors())
                headers.update(extra or {})
                self.send_response(status)
                for key, value in headers.items():
                    if key == "Set-Cookie":
                        continue
                    self.send_header(key, value)
                for cookie in (extra or {}).get("Set-Cookie", []) if isinstance(
                    (extra or {}).get("Set-Cookie", []), list
                ) else []:
                    self.send_header("Set-Cookie", cookie)
                single = (extra or {}).get("Set-Cookie")
                if isinstance(single, str):
                    self._record_set_cookie(single)
                    self.send_header("Set-Cookie", single)
                self.end_headers()
                self.wfile.write(body)

            def _cookie(self, name: str) -> str:
                raw = self.headers.get("Cookie", "")
                for part in raw.split(";"):
                    if "=" in part:
                        key, value = part.split("=", 1)
                        if key.strip() == name:
                            return value.strip()
                return ""

            def do_OPTIONS(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's API
                self.send_response(204)
                for key, value in self._cors().items():
                    self.send_header(key, value)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                self._route("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._route("POST")

            def _route(self, method: str) -> None:
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                server.received.append(
                    {
                        "method": method,
                        "path": parsed.path,
                        "cookie": self.headers.get("Cookie", ""),
                        "origin": self.headers.get("Origin", ""),
                        "referer": self.headers.get("Referer", ""),
                        "set_cookie": "",
                    }
                )
                if parsed.path == "/api/v1/auth/sso/browser-idp/start" and method == "POST":
                    return self._start()
                if parsed.path == "/api/v1/auth/sso/browser-idp/callback":
                    return self._callback(query)
                if parsed.path == "/api/v1/auth/sso/handoff" and method == "POST":
                    return self._redeem()
                if parsed.path == "/api/v1/auth/sso/x/start":
                    # Direct probe endpoint used by the site-layout tests: issues the binding only.
                    return self._issue_binding()
                if parsed.path == "/api/v1/auth/sso/x/handoff":
                    return self._json(200, {"cookies": self.headers.get("Cookie", "")})
                self._json(404, {"error": "not found"})

            def _issue_binding(self) -> None:
                binding = "binding-" + os.urandom(8).hex()
                server.live_bindings.add(binding)
                self._json(
                    200,
                    {"authorization_url": "about:blank", "state": "s"},
                    {"Set-Cookie": f"tmu_sso_binding={binding}; {server._attributes()}; Max-Age=300"},
                )

            def _start(self) -> None:
                binding = "binding-" + os.urandom(8).hex()
                server.live_bindings.add(binding)
                self._json(
                    200,
                    {"authorization_url": f"{server.api_origin}/authorize", "state": "state-value"},
                    {"Set-Cookie": f"tmu_sso_binding={binding}; {server._attributes()}; Max-Age=300"},
                )

            def _callback(self, query: dict[str, list[str]]) -> None:
                """The identity provider's top-level redirect: must present the binding, mints the handoff."""
                binding = self._cookie("tmu_sso_binding")
                if not binding or binding not in server.live_bindings:
                    location = f"{server.frontend_origin}/login?sso_error=sso_failed"
                    self.send_response(303)
                    for key, value in self._cors().items():
                        self.send_header(key, value)
                    self.send_header("Location", location)
                    self.send_header("Set-Cookie", f"tmu_sso_binding=\"\"; {server._attributes()}; Max-Age=0")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                server.live_bindings.discard(binding)
                raw = "handoff-" + os.urandom(8).hex()
                server.handoffs[raw] = binding
                # Only the marker in the URL; the handoff is a cookie. Same attributes as production.
                location = f"{server.frontend_origin}/login?sso=complete&return_path=%2Fprojects"
                self.send_response(303)
                for key, value in self._cors().items():
                    self.send_header(key, value)
                self.send_header("Location", location)
                self._record_set_cookie(f"tmu_sso_handoff={raw}")
                self.send_header("Set-Cookie", f"tmu_sso_handoff={raw}; {server._attributes()}; Max-Age=60")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _redeem(self) -> None:
                raw = self._cookie("tmu_sso_handoff")
                binding = self._cookie("tmu_sso_binding")
                expected = server.handoffs.get(raw or "")
                if not raw or expected is None:
                    return self._json(410, {"error_code": "IDENTITY_CALLBACK_INVALID"})
                if not binding or binding != expected:
                    # A wrong browser does NOT burn the handoff — same rule as the product.
                    return self._json(410, {"error_code": "IDENTITY_CALLBACK_INVALID"})
                server.handoffs.pop(raw, None)  # single use
                self._json(
                    200,
                    {"status": "authenticated", "access_token": "session-token-from-a-body", "return_path": "/projects"},
                    {
                        "Cache-Control": "no-store",
                        "Set-Cookie": [
                            'tmu_sso_handoff=""; Path=/api/v1/auth/sso; Max-Age=0; HttpOnly; Secure',
                            'tmu_sso_binding=""; Path=/api/v1/auth/sso; Max-Age=0; HttpOnly; Secure',
                        ],
                    },
                )

        return Handler

    # ── frontend ──────────────────────────────────────────────────────────────
    def _frontend_handler(self):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                body = (
                    "<!doctype html><html><head><title>app</title></head><body>"
                    "<h1 id=app>TMU CAT</h1></body></html>"
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    # ── a plaintext variant, for the schemeful rule ───────────────────────────
    def start_plaintext(self, tmp_path: Path) -> None:
        """Serve the same contract over **http**, to observe what a browser does with a `Secure` cookie there.

        The two hosts here share a registrable domain, so a domain-only same-site rule would call this pair
        same-site and choose `SameSite=Lax`. Only a browser can say that the `Secure` cookie is refused outright,
        which is why the rule considers the scheme as well as the site.
        """
        self._plain = True
        self.start(tmp_path)

    # ── lifecycle ─────────────────────────────────────────────────────────────
    def start(self, tmp_path: Path) -> None:
        hosts = sorted({urlsplit(self.api_origin).hostname or "", urlsplit(self.frontend_origin).hostname or ""})
        context = None
        if not self._plain:
            cert, key = _certificate(tmp_path, tuple(h for h in hosts if h))
            import ssl

            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
        self._api = ThreadingHTTPServer(("0.0.0.0", _free_port()), self._api_handler())
        if context is not None:
            self._api.socket = context.wrap_socket(self._api.socket, server_side=True)
        self._frontend = ThreadingHTTPServer(("0.0.0.0", _free_port()), self._frontend_handler())
        if context is not None:
            self._frontend.socket = context.wrap_socket(self._frontend.socket, server_side=True)
        for server in (self._api, self._frontend):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self._threads.append(thread)
        scheme = "http" if self._plain else "https"
        self.api_origin = f"{scheme}://{urlsplit(self.api_origin).hostname}:{self._api.server_address[1]}"
        self.frontend_origin = f"{scheme}://{urlsplit(self.frontend_origin).hostname}:{self._frontend.server_address[1]}"

    def stop(self) -> None:
        for server in (self._api, self._frontend):
            if server is not None:
                server.shutdown()
                server.server_close()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("0.0.0.0", 0))
        return probe.getsockname()[1]


# ══════════════════════════════════════════════════════════════════════════════
# Driving Chromium
# ══════════════════════════════════════════════════════════════════════════════

#: The script Playwright runs. Kept as a string so no JavaScript build step is needed: `node` is the only
#: dependency, and the module resolution path is explicit.
_DRIVER = r"""
const path = require('path');
const { chromium } = require(path.join(process.env.PW_DIR, 'playwright-core'));
const spec = JSON.parse(process.argv[2]);

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_BIN,
    args: [
      '--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu',
      '--ignore-certificate-errors', '--host-resolver-rules=MAP * 127.0.0.1',
      ...(spec.launchArgs || []),
    ],
  });
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();
  const out = { steps: [], cookies: {}, errors: [] };
  const snapshot = async () => Object.fromEntries(
    (await context.cookies()).map(c => [c.name, { value: c.value, sameSite: c.sameSite,
      secure: c.secure, httpOnly: c.httpOnly, path: c.path, domain: c.domain }]));
  try {
    await page.goto(spec.frontend + '/login', { waitUntil: 'load' });
    out.cookies.afterFrontendLoad = await snapshot();

    if (spec.mode === 'start-sso' || spec.mode === 'full' || spec.mode === 'handoff-only') {
      const started = await page.evaluate(async ([api, incl]) => {
        const r = await fetch(api + '/api/v1/auth/sso/browser-idp/start',
          { method: 'POST', credentials: incl ? 'include' : 'same-origin' });
        return { status: r.status, body: await r.text() };
      }, [spec.api, spec.includeCredentials]);
      out.steps.push({ step: 'start', ...started });
      out.cookies.afterStart = await snapshot();
    }

    if (spec.mode === 'probe' || spec.mode === 'full' || spec.mode === 'handoff-only') {
      // A cross-origin fetch that must be able to carry the binding (same-site deployment) or must fail
      // (cross-site deployment with Lax).
      const probe = await page.evaluate(async (api) => {
        const r = await fetch(api + '/api/v1/auth/sso/x/handoff', { method: 'POST', credentials: 'include' });
        return { status: r.status, body: await r.text() };
      }, spec.api);
      out.steps.push({ step: 'probe', ...probe });
    }

    if (spec.mode === 'callback' || spec.mode === 'full' || spec.mode === 'handoff-only') {
      // A real top-level navigation to the API — what the identity provider's redirect is.
      await page.goto(spec.api + '/api/v1/auth/sso/browser-idp/callback?code=c&state=s', { waitUntil: 'load' });
      out.url = page.url();
      out.cookies.afterCallback = await snapshot();
    }

    if (spec.mode === 'redeem-only' || spec.mode === 'full') {
      // Back on the application, which is where the callback redirected the browser.
      await page.goto(spec.frontend + '/login?sso=complete', { waitUntil: 'load' });
      const redeemed = await page.evaluate(async (api) => {
        const r = await fetch(api + '/api/v1/auth/sso/handoff', { method: 'POST', credentials: 'include' });
        return { status: r.status, body: await r.text() };
      }, spec.api);
      out.steps.push({ step: 'redeem', ...redeemed });
      out.cookies.afterRedeem = await snapshot();
    }

    if (spec.mode === 'second-browser') {
      // A second browser: fresh context, so nothing is shared except what is copied in explicitly.
      const attacker = await browser.newContext({ ignoreHTTPSErrors: true });
      const attackerPage = await attacker.newPage();
      await attackerPage.goto(spec.frontend + '/login', { waitUntil: 'load' });
      const stolen = await attackerPage.evaluate(async ([api, handoff]) => {
        document.cookie = 'nothing=1';
        const r = await fetch(api + '/api/v1/auth/sso/handoff', { method: 'POST', credentials: 'include' });
        return { status: r.status, body: await r.text() };
      }, [spec.api, spec.handoff]);
      out.steps.push({ step: 'second-browser', ...stolen });
      await attacker.close();
    }
  } catch (error) {
    out.errors.push(String(error && error.message || error));
  }
  await browser.close();
  process.stdout.write(JSON.stringify(out));
})().catch(error => {
  process.stdout.write(JSON.stringify({ fatal: String(error && error.message || error) }));
  process.exit(1);
});
"""


def _run_js(source: str, spec: dict[str, Any], *, timeout: int = 180) -> dict[str, Any]:
    """Run a Playwright script and parse the JSON it writes to stdout.

    Used for the scenarios that are easier to express as their own script than as another mode of `_DRIVER`
    (several independent contexts redeeming one handoff at once; an already-expired cookie).
    """
    script = Path(os.environ.get("TMU_CAT_TEST_TMP", "/tmp"), "_sso_browser_extra.cjs")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(source)
    completed = subprocess.run(
        [NODE, str(script), json.dumps(spec)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_node_env(),
    )
    stdout = completed.stdout.strip()
    if not stdout:
        raise AssertionError(f"the browser produced no output (stderr: {completed.stderr[-2000:]})")
    return json.loads(stdout)


def drive(spec: dict[str, Any], *, timeout: int = 180) -> dict[str, Any]:
    """Run one browser scenario and return what the browser observed."""
    script = Path(os.environ.get("TMU_CAT_TEST_TMP", "/tmp"), "_sso_browser_driver.cjs")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(_DRIVER)
    completed = subprocess.run(
        [NODE, str(script), json.dumps(spec)],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_node_env(),
    )
    stdout = completed.stdout.strip()
    if not stdout:
        raise AssertionError(f"the browser produced no output (stderr: {completed.stderr[-2000:]})")
    return json.loads(stdout)
