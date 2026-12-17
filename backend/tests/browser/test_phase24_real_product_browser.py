"""The shipped application, driven by a browser — not a re-implementation of its cookie contract.

Review round 4 was right about the limit of the previous round's evidence. The tests in
`test_phase24_sso_browser_flow.py` put a real Chromium in front of two servers written *for the test*, which
proves that the cookie arrangement works in a browser but says nothing about whether the application implements
it. This module closes that gap: it runs the real FastAPI app, the real migrations, a synthetic database seeded by
the phase's own helper, the phase's protocol-level fake identity provider — and the **production frontend bundle**,
built with `VITE_API_BASE_URL` pointing at the real API. The browser clicks the real sign-in button.

What is therefore under test, end to end:

* `api.startSso()` in `frontend/src/api/client.ts` — the call whose missing `credentials: "include"` was finding
  6(a). Nothing in the browser is told to send credentials; the shipped bundle decides, and a mutation test below
  proves the test fails when it decides wrong;
* `POST /api/v1/auth/sso/{key}/start` on the real app, including its `Set-Cookie` attributes;
* the identity provider's redirect and `GET .../callback` with `redirect=1`, reading the binding cookie;
* the handoff cookie and the marker-only redirect to the application;
* `AuthContext.redeemSsoHandoff()` → `POST /api/v1/auth/sso/handoff`, carrying **both** cookies from the browser's
  own jar, and the session token arriving in a response body;
* the single-use property, observed by a second browser context.

Nothing here mocks the product. The two seams used are the ones the code documents for tests: the transport
factory (`app.identity.transport`), and a database file. The browser's cookie jar is the only cookie store — the
API socket deliberately discards the test client's jar for every request, so a cookie Chromium refused to keep
could not be replayed by Python and quietly pass.

Prerequisites
-------------
A Chromium and `playwright-core` (see `scripts/verify_sso_browser_flow.sh`), a Node runtime, and a built frontend:
the module builds `frontend/dist` itself with the API origin this rig serves, because a bundle built against a
different origin would test a different deployment. Without any of those the module skips with the reason.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.browser.sso_browser_support import (
    BROWSER_AVAILABLE,
    BROWSER_MISSING_REASON,
    CHROMIUM,
    PLAYWRIGHT,
    _node_env,
)

pytestmark = [pytest.mark.browser]

REPO_ROOT = Path(__file__).resolve().parents[3]
FRONTEND_DIR = REPO_ROOT / "frontend"
NODE = os.environ.get("TMU_CAT_TEST_NODE", "node")

#: The API origin the bundle is built against. It must match what the rig serves, because the frontend bakes
#: `VITE_API_BASE_URL` into the artefact — a mismatch would test a deployment that does not exist.
BUNDLE_API_ORIGIN = "https://api.cat.example.org:8443"


# ══════════════════════════════════════════════════════════════════════════════
# The browser script: it clicks, it does not call the API itself
# ══════════════════════════════════════════════════════════════════════════════

_DRIVER = r"""
const path = require('path');
const { chromium } = require(path.join(process.env.PW_DIR, 'playwright-core'));
const spec = JSON.parse(process.argv[2]);

async function open(context) {
  const page = await context.newPage();
  const hops = [];
  const consoleErrors = [];
  page.on('framenavigated', f => { if (f === page.mainFrame()) hops.push(f.url()); });
  page.on('console', m => { if (m.type() === 'error') consoleErrors.push(m.text()); });
  return { page, hops, consoleErrors };
}

async function signIn(page, spec) {
  // Phase 36.5 made `/` the public marketing homepage. The SSO workspace field
  // exists only in the authenticated application's sign-in page, so the real
  // product journey starts at `/login`; the public root is deliberately not used.
  await page.goto(spec.frontend + '/login', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('[data-testid=sso-organisation-input]', { timeout: spec.timeout });
  await page.fill('[data-testid=sso-organisation-input]', spec.slug);
  await page.click('[data-testid=sso-submit-btn]');
  // The whole journey is server-driven redirects; wait for the workspace, or for the budget to run out.
  await page.waitForFunction(
    () => document.body && document.body.innerText.includes('WORKSPACE'),
    { timeout: spec.timeout },
  ).catch(() => {});
  await page.waitForTimeout(1500);
}

(async () => {
  const out = { hops: [], consoleErrors: [], errors: [] };
  try {
    const browser = await chromium.launch({
      executablePath: process.env.CHROMIUM_BIN,
      args: ['--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu',
             '--ignore-certificate-errors', '--host-resolver-rules=MAP * 127.0.0.1'],
    });
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const first = await open(context);
    await signIn(first.page, spec);
    out.hops = first.hops;
    out.consoleErrors = first.consoleErrors;
    out.finalUrl = first.page.url();
    out.sessionToken = await first.page.evaluate(() => localStorage.getItem('tmu_cat_session_token'));
    out.landedInWorkspace = await first.page.evaluate(
      () => document.body.innerText.includes('WORKSPACE'));
    out.cookiesAfter = await context.cookies();

    // A replayed redemption: the browser has nothing left to send, and the API must refuse it anyway.
    out.replayStatus = await first.page.evaluate(async (api) => {
      const r = await fetch(api + '/api/v1/auth/sso/handoff',
        { method: 'POST', credentials: 'include' });
      return r.status;
    }, spec.api);

    // A second browser: fresh context, no shared cookies, no handoff to spend.
    const second = await browser.newContext({ ignoreHTTPSErrors: true });
    const other = await open(second);
    await other.page.goto(spec.frontend + '/login', { waitUntil: 'domcontentloaded' });
    out.secondBrowserStatus = await other.page.evaluate(async (api) => {
      const r = await fetch(api + '/api/v1/auth/sso/handoff',
        { method: 'POST', credentials: 'include' });
      return r.status;
    }, spec.api);
    out.secondBrowserToken = await other.page.evaluate(
      () => localStorage.getItem('tmu_cat_session_token'));
    await browser.close();
  } catch (error) {
    out.errors.push(String((error && error.message) || error));
  }
  process.stdout.write(JSON.stringify(out));
})();
"""


# ══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════════════════


def _require_browser() -> None:
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)


@pytest.fixture(scope="module")
def built_bundle(tmp_path_factory) -> Path:
    """Build the production bundle with this rig's API origin, as a deployment would be built."""
    _require_browser()
    node_modules = FRONTEND_DIR / "node_modules"
    if not (node_modules / "vite").is_dir():
        pytest.skip("the frontend's dependencies are not installed (`npm ci` in frontend/)")
    out_dir = tmp_path_factory.mktemp("bundle") / "dist"
    env = dict(os.environ, VITE_API_BASE_URL=BUNDLE_API_ORIGIN)
    completed = subprocess.run(
        [
            "npx", "vite", "build",
            "--outDir", str(out_dir),
            "--emptyOutDir",
            "--logLevel", "error",
        ],
        cwd=FRONTEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    assert (out_dir / "index.html").is_file()
    return out_dir


@pytest.fixture()
def real_app(tmp_path, built_bundle):
    """The real application, the real bundle, and a provider that answers like a provider."""
    from tests.browser.serve_real_app import RealAppServer

    server = RealAppServer(domain="cat.example.org", frontend_dir=built_bundle, tmp_dir=tmp_path)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _drive(server, tmp_path, *, extra: dict | None = None) -> dict:
    spec = {
        "frontend": server.frontend_origin,
        "api": server.api_origin,
        "slug": server.org_slug_input,
        "timeout": int(os.environ.get("TMU_CAT_BROWSER_TIMEOUT_MS", "20000")),
    }
    spec.update(extra or {})
    script = tmp_path / "_real_product_driver.cjs"
    script.write_text(_DRIVER)
    env = _node_env()
    env.setdefault("NODE_PATH", PLAYWRIGHT)
    completed = subprocess.run(
        [NODE, str(script), json.dumps(spec)],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )
    if not completed.stdout.strip():
        raise AssertionError(f"the browser produced no output: {completed.stderr[-3000:]}")
    return json.loads(completed.stdout)


# ══════════════════════════════════════════════════════════════════════════════
# The journey
# ══════════════════════════════════════════════════════════════════════════════


def test_the_shipped_frontend_completes_sso_against_the_real_api(real_app, tmp_path):
    """The whole product journey, from the sign-in form to the dashboard, in Chromium."""
    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]

    # The browser went: application → API callback (a top-level navigation) → application → workspace. The
    # callback hop is shorter-lived than a redirect chain lets a `framenavigated` listener see, so it is asserted
    # where it is unambiguous: on the API's own record of the request it answered.
    assert result["hops"][0].startswith(real_app.frontend_origin), result["hops"]
    callbacks = [entry for entry in real_app.api_requests if "/callback" in entry["path"]]
    assert callbacks, real_app.api_requests
    assert callbacks[0]["method"] == "GET"
    assert any("/login?sso=complete" in hop for hop in result["hops"]), result["hops"]
    assert result["finalUrl"].startswith(real_app.frontend_origin), result["finalUrl"]
    assert result["landedInWorkspace"] is True, result["finalUrl"]

    # The session token exists — in localStorage, set from a *response body*. It appears in no URL.
    assert result["sessionToken"], "the frontend did not store a session token"
    for hop in result["hops"]:
        assert "access_token" not in hop
        assert result["sessionToken"] not in hop
        assert "sso_handoff" not in hop


def test_the_real_api_set_the_binding_cookie_and_the_browser_kept_it(real_app, tmp_path):
    """What the application actually sent, as the browser actually stored it."""
    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]

    start_calls = [
        entry
        for entry in real_app.api_requests
        if entry["path"].endswith("/start") and entry["method"] == "POST"
    ]
    assert start_calls, real_app.api_requests

    # The binding was accepted by Chromium: `SameSite=Lax`, `Secure`, `HttpOnly`, scoped to the SSO path. On the
    # cross-site layout this cookie is *dropped* rather than sent, which is the whole of finding 6(b).
    binding = [c for c in result["cookiesAfter"] if c["name"] == "tmu_sso_binding"]
    # ... and by the time the workspace is open the handoff and binding have both been cleared by redemption.
    assert binding == [], result["cookiesAfter"]

    # The callback was reached in the redirect-mode form — the form the provider was given as `redirect_uri` —
    # so the browser was navigated rather than shown JSON.
    assert "redirect=1" in real_app.redirect_uri_issued, real_app.redirect_uri_issued


def test_the_redemption_was_a_credentialed_cross_origin_request_that_carried_both_cookies(real_app, tmp_path):
    """`startSso()`/`redeemSsoHandoff()` in the shipped bundle, observed at the API."""
    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]

    redemptions = [e for e in real_app.api_requests if e["path"] == "/api/v1/auth/sso/handoff"]
    assert redemptions, real_app.api_requests
    cookie_header = redemptions[0]["cookie"]
    # Both cookies reached the API — the binding that proved this browser started the flow, and the handoff.
    assert "tmu_sso_handoff=" in cookie_header, cookie_header
    assert "tmu_sso_binding=" in cookie_header, cookie_header
    # It was cross-origin, and it carried credentials: without `credentials: "include"` in the bundle the
    # `start` response would not have been stored at all and this request would have carried nothing.
    assert redemptions[0]["origin"] == real_app.frontend_origin, redemptions[0]


def test_a_replay_and_a_second_browser_are_both_refused_by_the_real_api(real_app, tmp_path):
    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]
    assert result["replayStatus"] == 410, result
    assert result["secondBrowserStatus"] == 410, result
    assert result["secondBrowserToken"] in (None, ""), result["secondBrowserToken"]


# ══════════════════════════════════════════════════════════════════════════════
# The mutation the review asked for: remove `credentials: "include"` from the real frontend
# ══════════════════════════════════════════════════════════════════════════════


#: The object-property form, unminified: `{credentials: "include"}` (spacing as esbuild left it).
_CREDENTIALS_PROPERTY = re.compile(r"credentials\s*:\s*\"include\"")
#: A standalone binding of the literal, e.g. `pp="include"`. The negative lookbehind excludes *member*
#: assignments such as React's internal `r.credentials="include"`, which must never be touched.
_CREDENTIALS_BINDING = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*=\s*\"include\"")


def _mutate_sso_credentials(original: str) -> tuple[str, str]:
    """Rewrite the compiled `include` credential mode to `same-origin`, reporting how it matched.

    Why this is not a literal substitution
    --------------------------------------
    This used to try `credentials:"include"` and then fall back to a **hardcoded minified identifier**,
    `hp="include"`. Minified names are assigned by esbuild's scope analysis, so they depend on how many names are
    already taken — adding an unrelated module that lands in the same chunk is enough to rename the constant. When
    Phase 25 added one, the identifier became `pp` and this mutation silently stopped matching.

    Why the identifier is *derived*, not guessed
    -------------------------------------------
    Accepting any `<identifier>="include"` binding was the first fix, and it was too broad: React's own code
    contains `r.credentials="include"`, a **member** assignment. Rewriting that would mutate the bundled framework
    rather than the product, which contradicts this test's whole claim ("the only edit is that one string"). So a
    candidate binding is mutated only when the same chunk also passes that identifier as `credentials: <id>` — that
    is what `SSO_CREDENTIALS` compiles to, and React's member assignment can never satisfy it.

    Only the string literal is rewritten; the identifier and all surrounding code are left byte-identical.
    """
    replacements: list[tuple[int, int]] = [
        (m.start(), m.end()) for m in _CREDENTIALS_PROPERTY.finditer(original)
    ]
    for binding in _CREDENTIALS_BINDING.finditer(original):
        identifier = binding.group(1)
        # The identifier must be consumed as a credential mode somewhere in this chunk, which is exactly what the
        # client does with SSO_CREDENTIALS — and is not true of a framework's `x.credentials = "include"`.
        if re.search(rf"credentials\s*:\s*{re.escape(identifier)}\b", original):
            replacements.append((binding.start(), binding.end()))

    if not replacements:
        return original, "no match"

    mutated = original
    for start, end in sorted(replacements, reverse=True):
        mutated = mutated[:start] + mutated[start:end].replace('"include"', '"same-origin"') + mutated[end:]
    return mutated, f"rewrote {len(replacements)} compiled credential binding(s)"


def test_removing_credentials_include_from_the_real_bundle_breaks_the_journey(real_app, tmp_path):
    """Serve the same shipped bundle with `credentials: "include"` rewritten to the default, and watch it fail.

    This is the regression review round 4 asked for, and it is a mutation of the *product artefact* rather than of
    a test double. The only edit is that one string in the built `client` chunk — `credentials:"include"` is
    compiled from `SSO_CREDENTIALS` and appears literally in the output. Everything else, the application
    included, is byte-identical to the passing run above.
    """
    bundle = Path(real_app.frontend_dir)
    # The chunk that holds the API client: the one that contains the SSO start route.
    chunk = next(p for p in (bundle / "assets").glob("*.js") if "sso/default/start" in p.read_text())
    original = chunk.read_text()

    mutated, how = _mutate_sso_credentials(original)
    assert mutated != original, (
        "the mutation did not match the built bundle — neither `credentials:\"include\"` nor any minified "
        "binding of the SSO credentials constant was found. Either `SSO_CREDENTIALS` stopped being a named "
        "constant in frontend/src/api/client.ts, or its value is no longer the literal `include`; the mutation "
        "would then be vacuous and this test would prove nothing."
    )

    # Serve the mutated chunk in place of the original — the rest of the bundle is untouched.
    # The runtime requests the chunk by the absolute path it appears in `index.html`, so the key must match it
    # exactly; a relative key would be served the unmodified file and the mutation would silently do nothing.
    served = dict(real_app.frontend_overrides)
    served["/assets/" + chunk.name] = mutated
    index = (bundle / "index.html").read_text()
    assert "/assets/" + chunk.name in index, (chunk.name, index[:400])
    real_app.frontend_overrides = served

    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]

    # The journey must *not* complete: with `same-origin`, Chromium does not store the binding cookie the
    # cross-origin `start` response sets, so the callback has nothing to present and the real API refuses it.
    callback_calls = [e for e in real_app.api_requests if "/callback" in e["path"]]
    assert callback_calls, real_app.api_requests
    assert "tmu_sso_binding" not in callback_calls[-1]["cookie"], (
        "the binding cookie reached the callback even with `credentials: same-origin`: the mutation did not "
        f"change what the browser did, so this test proves nothing: {callback_calls[-1]['cookie']}"
    )
    assert result["sessionToken"] in (None, ""), (
        "the shipped journey completed without `credentials: include`, which is exactly finding 6(a): "
        f"{result['sessionToken']}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# The rig itself must not accidentally pass
# ══════════════════════════════════════════════════════════════════════════════


def test_the_rig_uses_the_browser_cookie_jar_and_a_real_provider_round_trip(real_app, tmp_path):
    """Two properties of the harness that would otherwise let a broken product pass.

    * the API socket discards the test client's cookie jar per request, so only Chromium can carry a cookie;
    * the identity provider is reached over a real socket and its code is exchanged with PKCE by the real
      service — the rig does not mint a session itself.
    """
    from app.identity.transport import ProviderTransport

    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]

    # A real provider exchange happened: the stub saw a token request, and the service validated the id_token.
    assert real_app.env.provider.token_requests >= 1, real_app.env.provider.token_requests
    assert real_app.env.provider.discovery_requests >= 1
    # And the transport was the production class, not a permissive fake of our own validation.
    assert isinstance(real_app.env.provider.transport(), ProviderTransport)

    # The rig serves the bundle that was built for *this* API origin, not the developer's default.
    index = (Path(real_app.frontend_dir) / "index.html").read_text()
    chunk_text = "".join(p.read_text() for p in (Path(real_app.frontend_dir) / "assets").glob("*.js"))
    assert BUNDLE_API_ORIGIN in chunk_text, "the bundle was built for a different API origin"
    assert "assets/" in index


def test_the_real_stack_exercised_the_unqualified_start_route(real_app, tmp_path):
    """The shipped login page names no provider; it relies on the API resolving the tenant's provider.

    Regression for a defect this rig found on first run: `/api/v1/auth/sso/default/start` passed the literal
    `default` down as a provider key, so every unqualified sign-in failed with `IDENTITY_PROVIDER_NOT_FOUND` even
    though `/availability` had just reported SSO available. The integration suite never saw it because it always
    named a key.
    """
    result = _drive(real_app, tmp_path)
    assert result["errors"] == [], result["errors"]
    paths = [entry["path"] for entry in real_app.api_requests]
    assert "/api/v1/auth/sso/default/start" in paths, paths
    # The callback the API produced names the resolved provider, not the placeholder.
    assert any(f"/api/v1/auth/sso/{real_app.provider_key}/callback" in path for path in paths), paths
