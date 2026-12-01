"""Serve the **real** application for the browser integration test.

`test_phase24_sso_browser_flow.py` proves that a browser will accept the cookie arrangement. This script exists to
prove the *other* half, which review round 4 correctly called unfinished: that the shipped frontend and the
shipped FastAPI application actually produce that arrangement.

Nothing here re-implements the flow. The application under test is the one `app.main.create_app()` builds, with the
phase's real settings object; the database is a synthetic SQLite file seeded by the phase's own helper; the identity
provider is the phase's protocol-level `FakeIdentityProvider`, injected through the *production* seam —
`app.dependency_overrides[get_transport_factory]` — which is the same mechanism the integration suite uses. What
this script adds is only a socket, so a browser can talk to it:

* the API on one HTTPS origin (`api.<domain>`);
* the frontend's production bundle on another (`app.<domain>`), built by `npm run build` with
  `VITE_API_BASE_URL` pointing at the API — so the code in the browser is the code that ships, not a copy;
* the identity provider's own authorization endpoint, which redirects straight back to the API's callback with a
  grant it has just recorded. That is exactly what a real provider does, minus the interactive login.

Both hosts are served over HTTPS from a throwaway certificate, because every cookie in this flow is `Secure` and a
browser will not store or send one over plaintext.

Run standalone (from `backend/`, with the venv) for a manual look at the flow:

    .venv/bin/python -m tests.browser.serve_real_app --port 8443

It prints the URL to open and the tenant slug to type into the SSO form.
"""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select

from app.config import Settings


#: The two public origins of the deployment under test. Same registrable domain, different origins — the
#: architecture Decision 14 requires, and the only layout in which these cookies are first-party.
FRONTEND_HOST = "app.cat.example.org"
API_HOST = "api.cat.example.org"
#: The identity provider. A different site from the application, which is the point: the callback is a
#: cross-site top-level navigation and the binding cookie has to survive it.
IDP_HOST = "idp.phase24.test"

#: The password the phase's own seed data uses; the browser flow never types it, but the helper signs in with it.
from tests.integration.phase24_support import PASSWORD as DEFAULT_PASSWORD  # noqa: E402


@dataclass
class RealAppServer:
    """The real application, the real bundle, and a provider that answers like a provider."""

    domain: str
    frontend_dir: Path
    tmp_dir: Path
    password: str = DEFAULT_PASSWORD
    #: Set by the test to model "someone removed `credentials: "include"` from the frontend".
    frontend_overrides: dict[str, str] = field(default_factory=dict)
    #: Kept for assertions: every request the API answered, in order.
    api_requests: list[dict[str, Any]] = field(default_factory=list)

    # populated by start()
    app: Any = None
    client: Any = None
    env: Any = None
    frontend_origin: str = ""
    api_origin: str = ""
    #: The same two listeners, addressed as loopback, for calls the test process makes itself.
    api_loopback_origin: str = ""
    frontend_loopback_origin: str = ""
    org_slug: str = ""
    #: What a person types into the login form's organisation field (the slug, lowercased as the resolver does).
    org_slug_input: str = ""
    provider_key: str = ""
    provider_id: str = ""
    #: The address the stub provider releases, and a real account in the tenant, so linking is a production path.
    federated_email: str = "browser-flow@tmu.local"
    #: The `redirect_uri` the application sent to the provider — the URL an operator registers with it.
    redirect_uri_issued: str = ""
    _servers: list[ThreadingHTTPServer] = field(default_factory=list)
    _threads: list[threading.Thread] = field(default_factory=list)
    _cert: str = ""
    _key: str = ""

    # ── application assembly ──────────────────────────────────────────────────
    def _settings(self) -> Settings:
        from tests.integration.phase24_support import MFA_KEY_HEX

        database = self.tmp_dir / "browser-flow.db"
        return Settings(
            environment="staging",
            database_url=f"sqlite:///{database.as_posix()}",
            storage_backend="local",
            storage_root=self.tmp_dir / "store",
            session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password=self.password,
            cors_origins=self.frontend_origin,
            email_backend="memory_test",
            email_smtp_from_address="no-reply@cat.example.org",
            public_app_base_url="",
            public_frontend_origin=self.frontend_origin,
            public_backend_origin=self.api_origin,
            mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
            mfa_encryption_active_key_version="v1",
        )

    def start(self) -> None:
        from tests.integration.phase24_support import FakeIdentityProvider, build_phase24_env

        self._servers = []
        self.api_origin = f"https://{API_HOST}:{self._port_api()}"
        self.frontend_origin = f"https://{FRONTEND_HOST}:{self._port_frontend()}"
        self.api_loopback_origin = f"https://127.0.0.1:{self._port_api()}"
        self.frontend_loopback_origin = f"https://127.0.0.1:{self._port_frontend()}"

        # The phase's own environment: real app, real migrations, real seeded users, and a TestClient whose
        # dependency override points the application at the fake provider. The sockets below wrap the same ASGI
        # app, so the browser reaches the *same* objects the integration suite asserts on.
        settings = self._settings()
        # Everything the *test process* dials directly uses loopback; only the browser sees the public names,
        # because the browser is given a host-resolver rule. The application's own configuration stays public.
        env_iterator = build_phase24_env(settings, self.tmp_dir, alias=self.api_loopback_origin)
        self.env = next(env_iterator)
        self.app = self.env.app
        self.client = self.env.client
        self.org_slug = self.env.org_slug
        # `resolve_provider_for_tenant` matches `Organisation.slug` exactly (it lowercases the input), and the
        # phase's helper assigns a mixed-case slug, so remember the form of it the login page must be given.
        self.org_slug_input = self.env.org_slug.lower()
        # The shipped login page does not name a provider: it calls `/api/v1/auth/sso/default/start` and lets the
        # API resolve the tenant's sole active provider by the organisation slug. That is the route this rig must
        # therefore exercise, so nothing here pre-selects a key.
        self.provider_key = "browser-idp"
        self._env_iterator = env_iterator
        self._activate_provider()
        self._seed_federated_person()

        # The provider's authorization endpoint: what a real provider does after the person authenticates.
        self._start_authorization_server()
        self._start_frontend_server()
        self._start_api_server()

    def _activate_provider(self) -> None:
        """Register and enable an identity provider through the real admin API, answering on the local listener.

        Two production seams, nothing else. The provider is created and enabled through the same endpoints an
        operator uses (enabling runs a genuine discovery + JWKS exchange), and the transport factory — the seam
        `app.identity.transport` documents for exactly this — is pointed at a stub provider whose *authorization*
        endpoint is the HTTPS listener started below. The stub answers discovery and the token endpoint from
        memory, as the phase's fake always does; only the browser-facing authorization URL is a real socket,
        because a browser has to be able to follow it.
        """
        from tests.integration.phase24_support import FakeIdentityProvider

        # The provider's origin is the local listener, so every URL in its discovery document is one this
        # process can answer — the transport's same-origin guard is satisfied without being weakened.
        # The provider's origin is the browser-facing name of the listener below. The browser reaches it through
        # the same host-resolver rule it uses for the two application hosts; the *stub* answers discovery and the
        # token endpoint from memory, so nothing here depends on that name resolving in this process.
        self.provider_origin = f"https://{IDP_HOST}:{self._authorization_port()}"
        provider = FakeIdentityProvider(issuer=self.provider_origin)
        self.env.provider = provider
        self.env.use_provider(provider)

        created = self.env.client.post(
            "/api/v1/identity/providers",
            json={
                "display_name": "Browser Flow IdP",
                "provider_key": self.provider_key,
                "issuer": self.env.provider.issuer,
                "client_id": provider.client_id,
                "client_secret": provider.client_secret,
                "link_policy": "verified_email",
            },
            headers=self.env.admin_headers,
        )
        assert created.status_code in (200, 201), created.text
        self.provider_id = created.json()["id"]
        enabled = self.env.client.post(
            f"/api/v1/identity/providers/{self.provider_id}/status",
            json={"enabled": True},
            headers=self.env.admin_headers,
        )
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["status"] == "active"

    def _seed_federated_person(self) -> None:
        """A real user in the tenant, so the callback completes instead of refusing an unlinked identity.

        The provider's link policy is `verified_email`, which links an *existing* account whose address the
        provider has verified. Seeding a person rather than exempting them from the policy keeps the test on the
        production path: the linking decision is the product's, not the rig's.
        """
        from app.db.models import User
        from app.security.auth import hash_password

        with self.app.state.db_manager.session_factory() as session:
            existing = session.scalar(select(User).where(User.email == self.federated_email))
            if existing is not None:
                return
            session.add(
                User(
                    organisation_id=self.env.org_id,
                    email=self.federated_email,
                    display_name="Browser Flow Person",
                    role="translator",
                    password_hash=hash_password(self.password),
                    is_active=True,
                )
            )
            session.commit()

    def _port_api(self) -> int:
        return 8443

    def _port_frontend(self) -> int:
        return 8444

    def _authorization_port(self) -> int:
        """The provider's own origin. It is a *different site* from the application, which is the point: the
        callback is a cross-site top-level navigation, and the binding cookie has to survive it."""
        return 8445

    # ── certificate ───────────────────────────────────────────────────────────
    def _certificate(self) -> tuple[str, str]:
        import subprocess

        if self._cert and Path(self._cert).is_file():
            return self._cert, self._key
        cert = self.tmp_dir / "cert.pem"
        key = self.tmp_dir / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "2",
                "-subj", f"/CN={API_HOST}",
                "-addext", f"subjectAltName=DNS:{API_HOST},DNS:{FRONTEND_HOST}",
            ],
            check=True,
            capture_output=True,
        )
        self._cert, self._key = str(cert), str(key)
        return self._cert, self._key

    def _tls(self) -> ssl.SSLContext:
        cert, key = self._certificate()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        return context

    # ── the provider's authorization endpoint ─────────────────────────────────
    def _start_authorization_server(self) -> None:
        """Answer `/authorize` the way the provider would: record the grant, then redirect to the callback."""
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlsplit(self.path)
                query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
                if parsed.path == "/authorize":
                    # What the application registered as its callback, as the provider received it.
                    server.redirect_uri_issued = query.get("redirect_uri", "")
                    code = server.env.provider.issue_code(
                        state=query.get("state", ""),
                        nonce=query.get("nonce", ""),
                        code_challenge=query.get("code_challenge", ""),
                        redirect_uri=query.get("redirect_uri", ""),
                        subject="browser-subject-1",
                        email=server.federated_email,
                    )
                    # A conforming provider merges its response parameters into the registered redirect URI,
                    # which already carries `?redirect=1`, rather than replacing its query string.
                    separator = "&" if "?" in query["redirect_uri"] else "?"
                    location = (
                        f"{query['redirect_uri']}{separator}code={code}&state={query['state']}"
                    )
                    self.send_response(302)
                    self.send_header("Location", location)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        httpd = ThreadingHTTPServer(("127.0.0.1", self._authorization_port()), Handler)
        httpd.socket = self._tls().wrap_socket(httpd.socket, server_side=True)
        self._authorization = httpd
        self._servers.append(httpd)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self._threads.append(thread)

    # ── the built frontend ────────────────────────────────────────────────────
    def _start_frontend_server(self) -> None:
        """Serve `frontend/dist` — the production bundle, built with this API origin baked in."""
        root = self.frontend_dir
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                return

            def do_GET(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                # Read the override table on every request: a test that mutates the *served artefact* (the
                # `credentials: "include"` regression) must be able to replace one chunk after the server is up.
                if path in server.frontend_overrides:
                    body = server.frontend_overrides[path].encode()
                    content_type = "application/javascript"
                else:
                    target = root / path.lstrip("/") if path not in ("", "/") else root / "index.html"
                    # A single-page application: an unknown path is the index, not a 404.
                    if not target.is_file() or target.is_dir():
                        target = root / "index.html"
                    try:
                        body = target.read_bytes()
                    except OSError:
                        self.send_response(404)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    content_type = {
                        ".html": "text/html; charset=utf-8",
                        ".js": "application/javascript",
                        ".css": "text/css",
                        ".json": "application/json",
                        ".svg": "image/svg+xml",
                        ".woff2": "font/woff2",
                    }.get(target.suffix, "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", self._port_frontend()), Handler)
        httpd.socket = self._tls().wrap_socket(httpd.socket, server_side=True)
        self._frontend = httpd
        self._servers.append(httpd)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self._threads.append(thread)

    # ── the API ───────────────────────────────────────────────────────────────
    def _start_api_server(self) -> None:
        """Put the real ASGI app on a socket, with the *browser* as the only cookie store.

        Every request is dispatched through the phase's `TestClient` — the app object the integration suite
        asserts on, with its lifespan already running — but the client's own cookie jar is replaced by an empty
        one for each call and restored afterwards. That detail is the whole point of this rig: the cookie store
        under test must be Chromium's, not httpx's. If the client kept its jar, a cookie the browser refused to
        store would still be replayed from Python and the test would prove nothing.
        """
        import httpx

        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                return

            def _dispatch(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                headers = {
                    key: value
                    for key, value in self.headers.items()
                    if key.lower() not in {"host", "content-length", "connection", "accept-encoding"}
                }
                headers["Host"] = API_HOST
                server.api_requests.append(
                    {
                        "method": method,
                        "path": urlsplit(self.path).path,
                        "cookie": self.headers.get("Cookie", ""),
                        "origin": self.headers.get("Origin", ""),
                    }
                )
                client = server.env.client
                saved_jar = client.cookies
                client.cookies = httpx.Cookies()
                try:
                    response = client.request(
                        method, self.path, headers=headers, content=body or None, follow_redirects=False
                    )
                finally:
                    client.cookies = saved_jar
                payload = response.content
                self.send_response(response.status_code)
                for key, value in response.headers.multi_items():
                    if key.lower() in {"content-length", "transfer-encoding", "connection"}:
                        continue
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if method != "HEAD":
                    self.wfile.write(payload)

            def do_GET(self) -> None:  # noqa: N802
                self._dispatch("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._dispatch("POST")

            def do_OPTIONS(self) -> None:  # noqa: N802
                self._dispatch("OPTIONS")

            def do_PUT(self) -> None:  # noqa: N802
                self._dispatch("PUT")

        httpd = ThreadingHTTPServer(("127.0.0.1", self._port_api()), Handler)
        httpd.socket = self._tls().wrap_socket(httpd.socket, server_side=True)
        self._api = httpd
        self._servers.append(httpd)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self._threads.append(thread)

    def stop(self) -> None:
        for httpd in getattr(self, "_servers", []):
            httpd.shutdown()
            httpd.server_close()
        for thread in getattr(self, "_threads", []):
            thread.join(timeout=5)
        try:
            next(self._env_iterator, None)
        except (StopIteration, AttributeError):
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend-dir", default=str(Path(__file__).resolve().parents[3] / "frontend" / "dist"))
    parser.add_argument("--tmp", default="/tmp/tmu-sso-real-app")
    args = parser.parse_args(argv)

    tmp = Path(args.tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    server = RealAppServer(domain="cat.example.org", frontend_dir=Path(args.frontend_dir), tmp_dir=tmp)
    server.start()
    print(json.dumps({"frontend": server.frontend_origin, "api": server.api_origin, "slug": server.org_slug}))
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
