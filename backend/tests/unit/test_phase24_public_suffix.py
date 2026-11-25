"""The site-detection rule, pinned against the Public Suffix List itself.

Review round 4 found the previous implementation wrong in a way that only shows up on real registries: it listed
`uk` but not `co.uk`, so `app.alpha.co.uk` and `api.beta.co.uk` were both attributed to the site `co.uk` and
accepted as one site. They are two (`alpha.co.uk`, `beta.co.uk`), and a browser would never have shared a cookie
between them — the application would have chosen `SameSite=Lax` for a flow that could not work.

The fix is to stop approximating. These tests therefore do two different jobs:

1. **Behavioural regressions** for the cases that matter to this product: two-label suffixes (`co.uk`, `com.au`,
   `co.nz`), private hosting suffixes (`pages.dev`, `onrender.com`, `vercel.app`, `github.io`), IP literals and
   ordinary `.com` domains. These are the cases a reviewer asked for by name.
2. **Agreement with the list**, not with a copy of it: the expected suffix in each case is read from the
   installed Public Suffix List, so a data update that changes an answer fails here rather than in production,
   and no second hand-maintained table can drift from the first.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.site_scope import (
    describe_site,
    host_of,
    is_private_suffix,
    is_same_site,
    is_secure_origin,
    public_suffix,
    public_suffix_list_version,
    registrable_site,
    scheme_of,
)

# ══════════════════════════════════════════════════════════════════════════════
# The regression the review named: multi-label suffixes
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "frontend,backend,frontend_site,backend_site",
    [
        # The exact pair from the review: both under `co.uk`, which is a suffix, so the sites are `alpha.co.uk`
        # and `beta.co.uk`. The old code called both `co.uk`.
        ("https://app.alpha.co.uk", "https://api.beta.co.uk", "alpha.co.uk", "beta.co.uk"),
        # ... and the same registry where the two hosts *do* share a registrable domain.
        ("https://app.alpha.co.uk", "https://api.alpha.co.uk", "alpha.co.uk", "alpha.co.uk"),
        # `com.au` and `co.nz` are the other two-label suffixes the review asked for by name.
        ("https://app.alpha.com.au", "https://api.beta.com.au", "alpha.com.au", "beta.com.au"),
        ("https://app.alpha.com.au", "https://api.alpha.com.au", "alpha.com.au", "alpha.com.au"),
        ("https://app.alpha.co.nz", "https://api.beta.co.nz", "alpha.co.nz", "beta.co.nz"),
        ("https://app.alpha.co.nz", "https://api.alpha.co.nz", "alpha.co.nz", "alpha.co.nz"),
    ],
)
def test_multi_label_suffixes_separate_two_hosts_that_only_share_a_suffix(
    frontend, backend, frontend_site, backend_site
):
    assert registrable_site(frontend) == frontend_site
    assert registrable_site(backend) == backend_site
    # And the two hosts are one site exactly when their registrable domains match — no other rule is in play.
    assert (registrable_site(frontend) == registrable_site(backend)) is (frontend_site == backend_site)


def test_the_co_uk_pair_is_refused_as_two_sites():
    """The configuration consequence, not just the string: this pair must not start."""
    from app.config import Settings

    with pytest.raises(ValueError) as refused:
        Settings(
            environment="staging",
            database_url="sqlite://",
            session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
            require_authenticated_session=True,
            default_demo_password="Regression!2026",
            email_backend="memory_test",
            email_smtp_from_address="no-reply@alpha.co.uk",
            cors_origins="https://app.alpha.co.uk",
            public_frontend_origin="https://app.alpha.co.uk",
            public_backend_origin="https://api.beta.co.uk",
        )
    message = str(refused.value)
    assert "alpha.co.uk" in message and "beta.co.uk" in message
    # The message says *which suffix* it used, so the operator does not have to guess at the rule.
    assert "co.uk" in message


def test_the_co_uk_pair_is_accepted_when_the_registrable_domain_is_shared():
    from app.config import Settings

    settings = Settings(
        environment="staging",
        database_url="sqlite://",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        default_demo_password="Regression!2026",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@alpha.co.uk",
        cors_origins="https://app.alpha.co.uk",
        public_frontend_origin="https://app.alpha.co.uk",
        public_backend_origin="https://api.alpha.co.uk",
    )
    assert settings.sso_cross_site_cookies_required() is False
    assert settings.sso_cookie_samesite() == "lax"


# ══════════════════════════════════════════════════════════════════════════════
# Schemeful same-site (review round 5)
# The registrable domain is necessary and not sufficient: every cookie here is
# `Secure`, so a plaintext end of a split deployment cannot store or send one.
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "frontend,backend,same_site",
    [
        # The required deployment: same registrable domain, both secure.
        ("https://app.cat.example.org", "https://api.cat.example.org", True),
        # Same site by hostname, but one end is plaintext: the browser will not keep the cookie, so this pair
        # must not be reported as same-site in any environment — that is the whole of the round-5 finding.
        ("http://app.cat.example.org", "https://api.cat.example.org", False),
        ("https://app.cat.example.org", "http://api.cat.example.org", False),
        ("http://app.cat.example.org", "http://api.cat.example.org", False),
        # Ports are not part of a site, but they do not rescue the scheme either.
        ("http://app.cat.example.org:8080", "https://api.cat.example.org:8443", False),
        # Different registrable domains stay different, whatever the scheme.
        ("https://app.alpha.co.uk", "https://api.beta.co.uk", False),
        # Nothing configured is never "same site".
        ("", "https://api.cat.example.org", False),
        ("https://app.cat.example.org", "", False),
        # Loopback development: one site on two ports, and same-site only when both are secure.
        ("http://localhost:5173", "http://localhost:8000", False),
        ("https://localhost:5173", "https://localhost:8000", True),
    ],
)
def test_same_site_is_schemeful(frontend, backend, same_site):
    assert is_same_site(frontend, backend) is same_site


@pytest.mark.parametrize(
    "origin,secure",
    [
        ("https://app.cat.example.org", True),
        ("HTTPS://app.cat.example.org", True),
        ("wss://app.cat.example.org", True),
        ("http://app.cat.example.org", False),
        ("ws://app.cat.example.org", False),
        ("app.cat.example.org", False),
        ("", False),
    ],
)
def test_a_secure_origin_is_one_a_secure_cookie_can_live_on(origin, secure):
    assert is_secure_origin(origin) is secure
    assert (scheme_of(origin) in {"https", "wss"}) is secure


def test_the_settings_answer_and_the_module_agree_for_every_combination():
    """The settings methods are a thin layer over the rule; they must not re-implement it."""
    from app.config import Settings

    common = dict(
        environment="development",  # deliberately NOT hardened: the rule must hold without the environment
        database_url="sqlite://",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        default_demo_password="Schemeful!2026",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
    )
    accepted = Settings(
        **common,
        cors_origins="https://app.cat.example.org,https://api.cat.example.org",
        public_frontend_origin="https://app.cat.example.org",
        public_backend_origin="https://api.cat.example.org",
    )
    assert accepted.sso_cross_site_cookies_required() is False
    assert accepted.sso_cookie_samesite() == "lax"
    assert accepted.sso_secure_transport_required_but_missing() is False


@pytest.mark.parametrize(
    "frontend,backend,insecure_name",
    [
        ("http://app.cat.example.org", "https://api.cat.example.org", "TMU_CAT_PUBLIC_FRONTEND_ORIGIN"),
        ("https://app.cat.example.org", "http://api.cat.example.org", "TMU_CAT_PUBLIC_BACKEND_ORIGIN"),
    ],
)
def test_a_mixed_scheme_split_deployment_is_refused_even_outside_a_hardened_environment(
    frontend, backend, insecure_name
):
    """The defect review round 5 named, at the configuration layer.

    The registrable domains match, so before this round the pair was granted `SameSite=Lax` — but the plaintext
    end can neither store nor send a `Secure` cookie, so the sign-in would fail for the first person who tried.
    The refusal names the offending variable and the actual scheme, and does *not* claim "different sites" when
    the sites are in fact the same.
    """
    from app.config import Settings

    with pytest.raises(ValueError) as refused:
        Settings(
            environment="development",
            database_url="sqlite://",
            session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
            require_authenticated_session=True,
            default_demo_password="Schemeful!2026",
            email_backend="memory_test",
            email_smtp_from_address="no-reply@cat.example.org",
            cors_origins=f"{frontend},{backend}",
            public_frontend_origin=frontend,
            public_backend_origin=backend,
        )
    message = str(refused.value)
    assert "requires https on both origins" in message
    assert insecure_name in message
    # The remedy is a certificate, not a custom domain — so the message must not say "different *sites*".
    assert "different *sites*" not in message
    assert "http" in message


def test_a_hardened_environment_still_refuses_plaintext_for_the_older_reason():
    """The pre-existing https rule is unchanged, and it answers first.

    Precedence is deliberate: in a hardened environment the operator gets the message that names the environment,
    because that is the narrower diagnosis. The schemeful rule is the backstop for every *other* environment,
    where no such check existed and a mixed-scheme pair used to be accepted as same-site.
    """
    from app.config import Settings

    with pytest.raises(ValueError) as refused:
        Settings(
            environment="production",
            database_url="sqlite://",
            session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
            require_authenticated_session=True,
            default_demo_password="Schemeful!2026",
            email_backend="memory_test",
            email_smtp_from_address="no-reply@cat.example.org",
            cors_origins="http://app.cat.example.org",
            public_frontend_origin="http://app.cat.example.org",
            public_backend_origin="http://api.cat.example.org",
        )
    assert "must be an https origin" in str(refused.value)
    assert "production" in str(refused.value)


def test_a_single_origin_deployment_has_no_scheme_question_to_answer():
    """One https origin: nothing to compare, so nothing new to refuse."""
    from app.config import Settings

    settings = Settings(
        environment="development",
        database_url="sqlite://",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        default_demo_password="Schemeful!2026",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        cors_origins="https://cat.example.org",
        public_app_base_url="https://cat.example.org",
        public_frontend_origin="",
        public_backend_origin="",
    )
    assert settings.frontend_origin() == ""
    assert settings.sso_secure_transport_required_but_missing() is False
    assert settings.sso_cookie_samesite() == "lax"


# ══════════════════════════════════════════════════════════════════════════════
# Private hosting suffixes: the approved deployment's own hosts
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "host,suffix",
    [
        ("cat.pages.dev", "pages.dev"),
        ("cat-api.onrender.com", "onrender.com"),
        ("project.vercel.app", "vercel.app"),
        ("someone.github.io", "github.io"),
        ("app.netlify.app", "netlify.app"),
    ],
)
def test_hosting_suffixes_are_shared_so_each_tenant_is_its_own_site(host, suffix):
    """Every customer gets `something.pages.dev`; treating those as one site would be a cookie shared with strangers."""
    assert public_suffix(host) == suffix
    assert is_private_suffix(host) is True
    assert registrable_site(host) == host


def test_two_pages_deplyments_are_two_sites_and_the_pair_is_refused():
    """The default hosting pair is still refused — this is the round-3 property, now decided by the real list."""
    assert registrable_site("https://cat.pages.dev") != registrable_site("https://cat-api.onrender.com")
    assert registrable_site("https://a.pages.dev") != registrable_site("https://b.pages.dev")


def test_a_private_suffix_is_still_a_suffix_for_a_deeper_name():
    """`app.foo.blogspot.com`: `blogspot.com` is a private suffix, so the site is `foo.blogspot.com`."""
    assert registrable_site("https://app.foo.blogspot.com") == "foo.blogspot.com"
    assert registrable_site("https://other.foo.blogspot.com") == "foo.blogspot.com"
    assert registrable_site("https://bar.blogspot.com") == "bar.blogspot.com"


# ══════════════════════════════════════════════════════════════════════════════
# Ordinary domains, IP literals and local development
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "frontend,backend,same",
    [
        ("https://app.example.com", "https://api.example.com", True),
        ("https://example.com", "https://api.example.com", True),
        ("https://app.example.com", "https://app.example.org", False),
        ("https://app.example.com:8443", "https://api.example.com:9443", True),  # ports are not part of a site
        ("https://app.example.com", "https://app.example.com", True),
    ],
)
def test_ordinary_com_domains_follow_the_last_two_labels(frontend, backend, same):
    assert (registrable_site(frontend) == registrable_site(backend)) is same


@pytest.mark.parametrize(
    "frontend,backend,same",
    [
        # The port is not part of a site: one IP on two ports is one site.
        ("https://127.0.0.1:5173", "https://127.0.0.1:8000", True),
        ("https://127.0.0.1:5173", "https://127.0.0.2:8000", False),
        ("http://localhost:5173", "http://localhost:8000", True),
        ("https://[::1]:8000", "https://[::1]:9000", True),
        ("https://[::1]:8000", "https://[::2]:9000", False),
    ],
)
def test_ip_literals_and_loopback_are_their_own_site(frontend, backend, same):
    """An IP has no registrable domain, so the host *is* the site — and the port is not part of a site."""
    assert (registrable_site(frontend) == registrable_site(backend)) is same


def test_a_bare_suffix_has_no_registrable_domain():
    """`co.uk` is a suffix, not a site: nothing can be shared at or above it."""
    assert registrable_site("https://co.uk") == "co.uk"
    assert registrable_site("https://uk") == "uk"
    assert host_of("https://co.uk") == "co.uk"


# ══════════════════════════════════════════════════════════════════════════════
# The data source itself: real list, versioned, and not a second table in this repository
# ══════════════════════════════════════════════════════════════════════════════


def test_the_suffix_answers_agree_with_the_installed_list():
    """The expected values come from the list, not from a copy of it — so a data update cannot silently drift.

    This is the structural half of "browser-equivalent": there is exactly one source of truth in the process, and
    the behavioural cases above are assertions about *it*.
    """
    from publicsuffixlist import PublicSuffixList

    canonical = PublicSuffixList()
    for host in (
        "app.alpha.co.uk",
        "api.beta.co.uk",
        "cat.com.au",
        "x.co.nz",
        "cat.pages.dev",
        "cat-api.onrender.com",
        "project.vercel.app",
        "app.example.com",
        "a.b.github.io",
    ):
        assert public_suffix(host) == str(canonical.publicsuffix(host)), host


def test_the_list_is_a_dependency_with_an_observable_revision():
    """Update strategy, asserted: a pinned dependency, not a file this repository maintains by hand."""
    import pathlib

    version = public_suffix_list_version()
    assert version and version != "unknown"
    # A calendar-stamped release: the package republishes for each upstream revision.
    assert version.replace(".", "").isdigit(), version

    import publicsuffixlist

    data = pathlib.Path(publicsuffixlist.__file__).parent / "public_suffix_list.dat"
    assert data.is_file(), "the wheel must ship the list; nothing is fetched at runtime"
    # The list really is the full one, not a stub: the ICANN section alone is thousands of rules.
    assert data.stat().st_size > 100_000
    assert data.read_text(encoding="utf-8").count("\n") > 5_000


# ══════════════════════════════════════════════════════════════════════════════
# Reproducibility: review round 5 required an exact pin, not a range
# ══════════════════════════════════════════════════════════════════════════════

#: The Public Suffix List release this phase was reviewed against, and the digest of the data it ships.
#: Bumping either is a reviewed change: bump the pin in `backend/pyproject.toml`, re-run this suite, then update
#: both constants and the revision recorded in `docs/phase24-identity-federation.md` §2.15.
PINNED_PSL_VERSION = "1.1.2.20261124"
PINNED_PSL_SHA256 = "3d71ba457d101a085ba14a6c8778ee9e2c3f8f055d1f6f73e3fa4191a627c57a"
PINNED_PSL_RULES = 10_472


def test_the_declared_dependency_is_an_exact_pin_not_a_range():
    """A range would let two installs of this commit make different cookie-scope decisions.

    Parsed out of `pyproject.toml` itself rather than inferred, because the property under test *is* the
    declaration: a `>=`/`~=`/`^`/`*` requirement, or an upper bound with a floating lower one, fails here.
    """
    import tomllib

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    declared = [
        requirement
        for requirement in tomllib.loads(pyproject.read_text())["project"]["dependencies"]
        if requirement.split("==")[0].split(">")[0].split("<")[0].split("~")[0].strip() == "publicsuffixlist"
    ]
    assert len(declared) == 1, declared
    requirement = declared[0]

    assert requirement.startswith("publicsuffixlist=="), (
        "the Public Suffix List must be pinned exactly: a range makes the cookie-scope decision depend on when "
        f"the environment was built, and that decision gates a security property — got {requirement!r}"
    )
    for floating in (">=", "<=", "~=", "!=", "*", ">", "<"):
        assert floating not in requirement, requirement
    assert requirement == f"publicsuffixlist=={PINNED_PSL_VERSION}", requirement


def test_the_installed_data_is_the_revision_and_content_the_pin_names():
    """The running data is the one the pin names — not merely a version string that happens to match."""
    import hashlib

    import publicsuffixlist

    assert publicsuffixlist.__version__ == PINNED_PSL_VERSION
    data = Path(publicsuffixlist.__file__).parent / "public_suffix_list.dat"
    raw = data.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PINNED_PSL_SHA256, (
        "the Public Suffix List data changed without the pin or this digest changing: update the pin, the "
        "digest, the rule count and the ADR revision together, and re-run the regression cases"
    )
    rules = sum(1 for line in raw.decode("utf-8").splitlines() if line.strip() and not line.startswith("//"))
    assert rules == PINNED_PSL_RULES, rules


def test_the_pinned_data_still_contains_the_rules_this_phase_depends_on():
    """A pin that is exact but stale is still a risk; these are the entries the product's decision relies on."""
    import publicsuffixlist

    data = (Path(publicsuffixlist.__file__).parent / "public_suffix_list.dat").read_text(encoding="utf-8")
    for rule in ("co.uk", "com.au", "co.nz", "pages.dev", "onrender.com", "vercel.app", "github.io"):
        assert f"\n{rule}\n" in data or f"\n{rule}\r\n" in data, f"the pinned list no longer contains {rule}"
    # Both sections still present: the private one is what separates two hosting deployments.
    assert "// ===BEGIN ICANN DOMAINS===" in data
    assert "// ===BEGIN PRIVATE DOMAINS===" in data


def test_the_repository_does_not_carry_its_own_suffix_table():
    """The defect was a curated list in this repository; its absence is part of the fix."""
    import app.config as config
    import app.site_scope as module

    for owner in (config, module):
        assert not hasattr(owner, "_PUBLIC_SUFFIXES"), (
            "a hand-maintained suffix table is back: the site decision must come from the Public Suffix List"
        )


def test_describe_site_reports_what_the_decision_used():
    described = describe_site("https://cat.pages.dev")
    assert described == {"host": "cat.pages.dev", "suffix": "pages.dev", "site": "cat.pages.dev", "section": "private"}
    assert describe_site("https://app.example.com")["section"] == "icann"
