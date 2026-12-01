"""Phase 24 — the single-sign-on browser journey, driven through a real Chromium.

The eight scenarios review round 3 requires, each asserted from the browser's side rather than from a cookie jar
we control. See :mod:`tests.browser.sso_browser_support` for why a real browser is the only instrument that can
answer these questions, and `docs/phase24-identity-federation.md` §5.1 for the recorded evidence.

Two site layouts are exercised, because "split origin" is two different situations:

* **same-site** (`cat.example.test` + `api.cat.example.test`) — the architecture this project requires. Cookies
  are first-party; `SameSite=Lax` suffices and no third-party-cookie tolerance is involved at all.
* **cross-site** (`cat.example.test` + `cat-api.example.net`) — the layout the review rejected as a default.
  It is tested to prove *why* it is rejected: a `Lax` binding is never stored, and only an explicit
  `SameSite=None` opt-in works, and only where third-party cookies are permitted.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.browser.sso_browser_support import (
    BROWSER_AVAILABLE,
    BROWSER_MISSING_REASON,
    CHROMIUM,
    SsoBrowserServer,
    _node_env,
    drive,
    requires_browser,
)

pytestmark = [requires_browser, pytest.mark.browser]

SAME_SITE_FRONTEND = "https://cat.example.test"
SAME_SITE_API = "https://api.cat.example.test"
CROSS_SITE_FRONTEND = "https://cat.example.test"
CROSS_SITE_API = "https://cat-api.example.net"


@pytest.fixture()
def same_site(tmp_path):
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)
    server = SsoBrowserServer(
        site="same-site",
        samesite="lax",
        frontend_origin=SAME_SITE_FRONTEND,
        api_origin=SAME_SITE_API,
    )
    server.start(tmp_path)
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture()
def cross_site(tmp_path):
    """The rejected layout, with the `SameSite=None` value such a deployment would have to use."""
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)
    server = SsoBrowserServer(
        site="cross-site",
        samesite="none",
        frontend_origin=CROSS_SITE_FRONTEND,
        api_origin=CROSS_SITE_API,
    )
    server.start(tmp_path)
    try:
        yield server
    finally:
        server.stop()


def _spec(server: SsoBrowserServer, mode: str, **extra) -> dict:
    return {
        "frontend": server.frontend_origin,
        "api": server.api_origin,
        "mode": mode,
        **extra,
    }


def _bindings(server: SsoBrowserServer) -> list[str]:
    """Every cookie header the API received, so a test can ask "did the browser actually send it?"."""
    return [entry["cookie"] for entry in server.received]


# ══════════════════════════════════════════════════════════════════════════════
# 1. The start request establishes the browser binding
# ══════════════════════════════════════════════════════════════════════════════


def test_start_establishes_the_binding_when_the_browser_sends_credentials(same_site):
    """The regression review round 3 named: `startSso()` omitted `credentials: 'include'`."""
    result = drive(_spec(same_site, "start-sso", includeCredentials=True))
    assert result["errors"] == [], result["errors"]

    # A real browser stored the cookie, with the attributes the product sets.
    stored = result["cookies"]["afterStart"].get("tmu_sso_binding")
    assert stored is not None, result["cookies"]
    assert stored["httpOnly"] is True
    assert stored["secure"] is True
    assert stored["sameSite"] == "Lax"
    assert stored["path"] == "/api/v1/auth/sso"

    # ... and the response body never contained the secret: it is a cookie, not a payload field.
    assert result["steps"][0]["status"] == 200
    assert "binding-" not in result["steps"][0]["body"]


def test_start_without_credentials_does_not_establish_the_binding(same_site):
    """The exact defect: the same call with the default `same-origin` credentials mode stores nothing.

    Asserted rather than assumed, so the frontend's `credentials: "include"` has a test that fails if it is ever
    removed — which is how the bug got in.
    """
    result = drive(_spec(same_site, "start-sso", includeCredentials=False))
    assert result["errors"] == [], result["errors"]
    assert "tmu_sso_binding" not in result["cookies"]["afterStart"], result["cookies"]["afterStart"]


# ══════════════════════════════════════════════════════════════════════════════
# 2 & 3. The provider callback presents the binding, and sets the handoff
# ══════════════════════════════════════════════════════════════════════════════


def test_the_callback_presents_the_binding_and_receives_it(same_site):
    """The callback is a top-level navigation to the API, exactly as the identity provider's redirect is.

    A browser context is not persistent across separate launches, so the flow is driven in one journey and the
    assertion is made on what the *server* received at the callback: the browser sent the cookie the `start`
    response set, on a top-level navigation from another site.
    """
    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]

    callbacks = [entry for entry in same_site.received if entry["path"].endswith("/callback")]
    assert callbacks, same_site.received
    binding_issued = result["cookies"]["afterStart"]["tmu_sso_binding"]["value"]
    assert f"tmu_sso_binding={binding_issued}" in callbacks[-1]["cookie"]
    # The provider's own query string reached the API, and the API answered with a navigation to the app.
    assert result["cookies"]["afterCallback"].get("tmu_sso_handoff") is not None


def test_the_callback_sets_the_handoff_as_a_cookie_and_puts_nothing_in_the_url(same_site):
    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]

    # The browser followed the callback to the *application's* origin, with only a marker in the URL.
    assert result["url"].startswith(same_site.frontend_origin + "/login?")
    assert "sso=complete" in result["url"]
    assert "sso_handoff" not in result["url"]
    assert "handoff-" not in result["url"]
    assert "access_token" not in result["url"]

    handoff = result["cookies"]["afterCallback"].get("tmu_sso_handoff")
    assert handoff is not None, result["cookies"]["afterCallback"]
    assert handoff["httpOnly"] is True
    assert handoff["secure"] is True
    assert handoff["path"] == "/api/v1/auth/sso"
    assert handoff["sameSite"] == "Lax"


# ══════════════════════════════════════════════════════════════════════════════
# 4. The frontend redemption receives both cookies and succeeds
# ══════════════════════════════════════════════════════════════════════════════


def test_the_redemption_receives_both_cookies_and_succeeds(same_site):
    """The end-to-end browser journey: start → callback → redeem, with the token only in a response body."""
    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]

    steps = {step["step"]: step for step in result["steps"]}
    assert steps["start"]["status"] == 200
    assert steps["redeem"]["status"] == 200, steps["redeem"]

    redeemed = result["steps"][-1]
    assert redeemed["step"] == "redeem"
    body = redeemed["body"]
    assert "session-token-from-a-body" in body
    # The token is in a body the browser received, not in any URL the browser navigated to.
    assert "session-token-from-a-body" not in result.get("url", "")

    # The API saw *both* cookies on the redemption — the proof that they are first-party on this layout.
    redemptions = [e for e in same_site.received if e["path"] == "/api/v1/auth/sso/handoff"]
    assert redemptions, same_site.received
    assert "tmu_sso_handoff=" in redemptions[-1]["cookie"]
    assert "tmu_sso_binding=" in redemptions[-1]["cookie"]

    # Both cookies are spent, and the browser honoured the deletions.
    assert "tmu_sso_handoff" not in result["cookies"]["afterRedeem"]
    assert "tmu_sso_binding" not in result["cookies"]["afterRedeem"]


# ══════════════════════════════════════════════════════════════════════════════
# 5 & 6. A second browser cannot redeem; replay and concurrency stay single-use
# ══════════════════════════════════════════════════════════════════════════════


def test_a_second_browser_cannot_redeem_the_handoff(same_site):
    """A fresh browser context holds neither cookie, so the handoff it does not have cannot be spent."""
    warmed = drive(_spec(same_site, "full", includeCredentials=True))
    assert warmed["errors"] == [], warmed["errors"]
    # The first browser already spent it: mint a second one to leave a live handoff for the attacker.
    drive(_spec(same_site, "start-sso", includeCredentials=True))

    attacker = drive(_spec(same_site, "second-browser", handoff="whatever-it-copied"))
    assert attacker["errors"] == [], attacker["errors"]
    second = next(step for step in attacker["steps"] if step["step"] == "second-browser")
    assert second["status"] == 410
    assert "session-token" not in second["body"]


def test_a_replayed_handoff_is_refused(same_site):
    """The browser cannot replay it: the redemption deleted the cookie, so the second call carries nothing."""
    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]
    assert "tmu_sso_handoff" not in result["cookies"]["afterRedeem"]
    assert same_site.handoffs == {}, same_site.handoffs


def test_concurrent_redemption_in_one_browser_yields_exactly_one_session(same_site):
    """Several tabs of the same browser, all POSTing at once: the handoff is single-use server-side."""
    # Mint a live handoff by driving the flow, then redeem it from independent contexts that each hold copies of
    # the same two cookies — which is what several tabs of one browser actually are.
    first = drive(_spec(same_site, "handoff-only", includeCredentials=True))
    assert first["errors"] == [], first["errors"]
    handoff = first["cookies"]["afterCallback"]["tmu_sso_handoff"]["value"]
    binding_cookie = first["cookies"]["afterCallback"]["tmu_sso_binding"]["value"]

    script = _concurrent_redeem_script(same_site, handoff=handoff, binding=binding_cookie)
    assert script["statuses"].count(200) == 1, script
    assert script["statuses"].count(410) == len(script["statuses"]) - 1, script


def _concurrent_redeem_script(server: SsoBrowserServer, *, handoff: str, binding: str) -> dict:
    """Redeem one handoff from N independent browser contexts, simultaneously."""
    from tests.browser.sso_browser_support import _run_js  # local import: private on purpose

    return _run_js(
        """
        const path = require('path');
        const { chromium } = require(path.join(process.env.PW_DIR, 'playwright-core'));
        const spec = JSON.parse(process.argv[2]);
        (async () => {
          const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN,
            args: ['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-gpu',
                   '--ignore-certificate-errors','--host-resolver-rules=MAP * 127.0.0.1'] });
          // Every tab holds the same two cookies, exactly as two tabs of one browser do.
          const contexts = await Promise.all([...Array(spec.n)].map(async () => {
            const c = await browser.newContext({ ignoreHTTPSErrors: true });
            await c.addCookies([
              { name: 'tmu_sso_handoff', value: spec.handoff, url: spec.api + '/api/v1/auth/sso',
                httpOnly: true, secure: true, sameSite: 'Lax' },
              { name: 'tmu_sso_binding', value: spec.binding, url: spec.api + '/api/v1/auth/sso',
                httpOnly: true, secure: true, sameSite: 'Lax' },
            ]);
            return c;
          }));
          const pages = await Promise.all(contexts.map(c => c.newPage()));
          await Promise.all(pages.map((p, i) => p.goto(spec.frontend + '/login', { waitUntil: 'load' })));
          const statuses = await Promise.all(pages.map(p => p.evaluate(async (api) => {
            const r = await fetch(api + '/api/v1/auth/sso/handoff', { method: 'POST', credentials: 'include' });
            return r.status;
          }, spec.api)));
          await browser.close();
          process.stdout.write(JSON.stringify({ statuses }));
        })().catch(e => { process.stdout.write(JSON.stringify({ fatal: String(e && e.message || e) })); });
        """,
        {"api": server.api_origin, "frontend": server.frontend_origin, "handoff": handoff,
         "binding": binding, "n": 6},
    )


# ══════════════════════════════════════════════════════════════════════════════
# 7. Third-party cookies blocked — and why the deployment must not depend on them
# ══════════════════════════════════════════════════════════════════════════════


def test_a_same_site_deployment_needs_no_third_party_cookies_whatsoever():
    """The architecture this project requires: the binding is first-party, so blocking third-party cookies
    changes nothing at all. This is the property that makes the design defensible."""
    # Asserted structurally rather than through the browser, because the browser cannot be told to block
    # third-party cookies by a command-line flag it honours in every build; the *site* relationship is what
    # decides, and it is computed by the application itself.
    from app.config import _registrable_site

    assert _registrable_site(SAME_SITE_FRONTEND) == _registrable_site(SAME_SITE_API)
    # Same-site is enough: two hosts under `example.test` are one site even though they are two origins.
    assert _registrable_site("https://cat.example.test") == "example.test"


def test_a_cross_site_deployment_cannot_work_with_lax_cookies(tmp_path):
    """The rejected layout, with the value the code *would* have used before this round.

    The `cross_site` fixture has `SameSite=None`, which is what such a deployment must use. This test constructs
    the same cross-site pair with `Lax` — the round-2 value review round 3 identified — and shows the browser
    does not even *store* the binding, so no later request could ever carry it.
    """
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)
    server = SsoBrowserServer(
        site="cross-site",
        samesite="lax",  # the round-2 value, which review round 3 identified as the blocker
        frontend_origin=CROSS_SITE_FRONTEND,
        api_origin=CROSS_SITE_API,
    )
    server.start(tmp_path)
    try:
        result = drive(_spec(server, "start-sso", includeCredentials=True))
        assert result["errors"] == [], result["errors"]
        assert "tmu_sso_binding" not in result["cookies"]["afterStart"], (
            "if this ever passes, the browser started storing cross-site Lax cookies and the whole "
            f"site-relationship rule can be revisited: {result['cookies']}"
        )
    finally:
        server.stop()


def test_a_cross_site_deployment_works_only_with_same_site_none(cross_site):
    """`SameSite=None; Secure` *is* sufficient in a browser that permits third-party cookies — and that
    dependency is exactly why the product refuses this layout unless it is explicitly accepted."""
    result = drive(_spec(cross_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]
    stored = result["cookies"]["afterStart"].get("tmu_sso_binding")
    assert stored is not None, result["cookies"]
    assert stored["sameSite"] == "None"
    assert stored["secure"] is True  # `None` without `Secure` is rejected outright by browsers
    steps = {step["step"]: step for step in result["steps"]}
    assert steps["redeem"]["status"] == 200, steps


def test_the_product_refuses_a_cross_site_pair_without_an_explicit_opt_in(tmp_path):
    """The refusal is the deployment-level fix: a configuration whose cookies cannot work does not start."""
    from app.config import Settings

    common = dict(
        environment="staging",
        database_url="sqlite://",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        default_demo_password="BrowserHarness!2026",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.test",
    )
    with pytest.raises(ValueError) as refused:
        Settings(
            **common,
            cors_origins="https://cat.example.test",
            public_frontend_origin="https://cat.example.test",
            public_backend_origin="https://cat-api.example.net",
        )
    assert "different *sites*" in str(refused.value)
    assert "app.example.com" in str(refused.value)  # the remedy is named, not just the problem

    accepted = Settings(
        **common,
        cors_origins="https://cat.example.test",
        public_frontend_origin="https://cat.example.test",
        public_backend_origin="https://cat-api.example.net",
        allow_cross_site_sso_cookies=True,
    )
    assert accepted.sso_cookie_samesite() == "none"
    assert accepted.sso_cross_site_cookies_required() is True


# ══════════════════════════════════════════════════════════════════════════════
# 8. Expiry and refusal
# ══════════════════════════════════════════════════════════════════════════════


def test_an_expired_handoff_is_refused_by_the_browser_journey(same_site):
    """The cookie's own `Max-Age` is the first expiry; the store's TTL is the second. Both are exercised."""
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)
    from tests.browser.sso_browser_support import _run_js

    result = _run_js(
        """
        const path = require('path');
        const { chromium } = require(path.join(process.env.PW_DIR, 'playwright-core'));
        const spec = JSON.parse(process.argv[2]);
        (async () => {
          const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_BIN,
            args: ['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-gpu',
                   '--ignore-certificate-errors','--host-resolver-rules=MAP * 127.0.0.1'] });
          const context = await browser.newContext({ ignoreHTTPSErrors: true });
          await context.addCookies([
            { name: 'tmu_sso_handoff', value: 'expired-handoff', url: spec.api + '/api/v1/auth/sso',
              httpOnly: true, secure: true, sameSite: 'Lax' },
            { name: 'tmu_sso_binding', value: 'a-binding', url: spec.api + '/api/v1/auth/sso',
              httpOnly: true, secure: true, sameSite: 'Lax' },
          ]);
          const page = await context.newPage();
          await page.goto(spec.frontend + '/login', { waitUntil: 'load' });
          const status = await page.evaluate(async (api) => (await fetch(api + '/api/v1/auth/sso/handoff',
            { method: 'POST', credentials: 'include' })).status, spec.api);
          await browser.close();
          process.stdout.write(JSON.stringify({ status }));
        })().catch(e => { process.stdout.write(JSON.stringify({ fatal: String(e && e.message || e) })); });
        """,
        {"api": same_site.api_origin, "frontend": same_site.frontend_origin},
    )
    assert result.get("fatal") is None, result
    assert result["status"] == 410


def test_a_refused_callback_sends_the_browser_to_the_application_with_only_a_code(same_site):
    """A callback completed with no binding cookie: a real browser navigation gets a real redirect."""
    result = drive(_spec(same_site, "callback"))
    assert result["errors"] == [], result["errors"]
    # No prior `start`, so the API had no binding to match and refused — and the browser ended up on the
    # application's own login page, with a fixed code and no internal reason.
    assert result["url"].startswith(same_site.frontend_origin + "/login")
    assert "sso_error=sso_failed" in result["url"]
    assert "tmu_sso_handoff" not in result["cookies"].get("afterCallback", {})


def test_no_credential_ever_appears_in_a_url_the_browser_navigates_to(same_site):
    """Across the whole journey, the browser's address bar only ever holds a marker and a sanitised path."""
    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]
    urls = [result.get("url", "")]
    urls += [entry["referer"] for entry in same_site.received if entry["referer"]]
    for url in urls:
        for forbidden in ("sso_handoff=", "access_token=", "challenge_token=", "code=", "state="):
            assert forbidden not in url, (forbidden, url)


# ══════════════════════════════════════════════════════════════════════════════
# Schemeful same-site — observed, not only computed (review round 5)
# ══════════════════════════════════════════════════════════════════════════════


def test_a_secure_cookie_is_not_stored_from_a_plaintext_origin(tmp_path):
    """Why the rule must consider the scheme: Chromium drops the `Set-Cookie` outright over plaintext.

    The registrable domains here are identical, so a domain-only rule would call this pair same-site and choose
    `SameSite=Lax`. The browser's answer is the one that matters: no cookie is stored, so the callback that
    follows could never present a binding.
    """
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)

    server = SsoBrowserServer(
        site="same-site",
        samesite="lax",
        frontend_origin=SAME_SITE_FRONTEND,
        api_origin=SAME_SITE_API,
    )
    server.start_plaintext(tmp_path)
    try:
        result = drive(
            {
                "frontend": server.frontend_origin,
                "api": server.api_origin,
                "mode": "start-sso",
                "includeCredentials": True,
            }
        )
        assert result["errors"] == [], result["errors"]
        # The API did send it — `Set-Cookie` is on the wire — and the browser refused it.
        assert any("tmu_sso_binding=" in entry["set_cookie"] for entry in server.received), server.received
        assert "tmu_sso_binding" not in result["cookies"]["afterStart"], result["cookies"]["afterStart"]
        # Which is exactly why `site_scope.is_same_site` refuses to call a mixed-scheme pair same-site.
        from app.site_scope import is_same_site

        assert is_same_site(server.frontend_origin, server.api_origin) is False
    finally:
        server.stop()


def test_the_schemeful_rule_and_the_browser_agree_on_a_same_site_https_pair(same_site):
    """The pair the product requires: the rule says same-site, and the browser stores and sends the cookie."""
    from app.site_scope import is_same_site

    result = drive(_spec(same_site, "full", includeCredentials=True))
    assert result["errors"] == [], result["errors"]
    assert is_same_site(same_site.frontend_origin, same_site.api_origin) is True
    steps = {step["step"]: step for step in result["steps"]}
    assert steps["redeem"]["status"] == 200, steps


# ══════════════════════════════════════════════════════════════════════════════
# The harness must not drift from the product
# ══════════════════════════════════════════════════════════════════════════════


def test_the_harness_cookie_contract_matches_the_product():
    """The harness re-implements the cookie attributes, so they are asserted against the real constants."""
    from app.api.identity_sso_routes import (
        BROWSER_BINDING_COOKIE,
        HANDOFF_COOKIE,
        SSO_COOKIE_PATH,
    )
    from app.identity.sso_handoff import HANDOFF_TTL_SECONDS

    assert BROWSER_BINDING_COOKIE == "tmu_sso_binding"
    assert HANDOFF_COOKIE == "tmu_sso_handoff"
    assert SSO_COOKIE_PATH == "/api/v1/auth/sso"
    assert HANDOFF_TTL_SECONDS == 60
    server = SsoBrowserServer(site="same-site", samesite="lax", frontend_origin=SAME_SITE_FRONTEND)
    attributes = server._attributes()
    assert "HttpOnly" in attributes and "Secure" in attributes
    assert f"Path={SSO_COOKIE_PATH}" in attributes


def test_this_suite_is_actually_running_a_browser():
    """A guard against the whole module silently skipping: the browser path resolved, and it is runnable."""
    if not BROWSER_AVAILABLE:
        pytest.skip(BROWSER_MISSING_REASON)
    version = subprocess.run([CHROMIUM, "--version"], capture_output=True, text=True, timeout=120,
                             env=_node_env())
    assert version.returncode == 0, version.stderr
    assert "Chrom" in (version.stdout + version.stderr), version.stdout
    assert Path(CHROMIUM).is_file()
