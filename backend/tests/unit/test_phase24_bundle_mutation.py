"""The Phase 24 bundle mutation must rewrite the product's credential mode — and nothing else.

Context
-------
`tests/browser/test_phase24_real_product_browser.py` proves finding 6(a) by rewriting the *built* frontend bundle:
`SSO_CREDENTIALS` is `include` in `frontend/src/api/client.ts`, and the test re-serves the chunk with that compiled
literal set to `same-origin`, then asserts the sign-in journey fails. That only works if the replacement matches
exactly what it intends to change.

It has been wrong in both directions, and both are pinned here:

1. **Too narrow.** The fallback pattern was the literal `hp="include"` — a name esbuild had assigned. Adding one
   unrelated module to the chunk in Phase 25 renamed it to `pp`, the mutation matched nothing, and a *correct*
   frontend change failed the browser suite looking like an SSO regression.
2. **Too broad.** Accepting any `<identifier>="include"` binding also matches React's internal
   `r.credentials="include"`. Rewriting that would mutate the bundled framework, contradicting the test's own claim
   that the only edit is one string in the product.

The fix is to derive the identifier but require evidence that it really is the credential mode: the same chunk must
pass it as `credentials: <identifier>`. These tests hold that line. They live in the unit suite because they are a
pure function over a string — and because the browser job asserts that exactly 26 tests execute, so a 27th test
there would fail its own assertion.
"""

from __future__ import annotations

import pytest

from tests.browser.test_phase24_real_product_browser import _mutate_sso_credentials


def test_the_unminified_form_is_mutated_and_the_surrounding_code_is_untouched() -> None:
    source = (
        'function f(t){return fetch(t,{credentials: "include"})}'
        'const ROUTE="/api/v1/auth/sso/default/start";'
    )
    mutated, how = _mutate_sso_credentials(source)
    assert how != "no match"
    assert 'credentials: "same-origin"' in mutated
    assert '"include"' not in mutated
    # Nothing but the literal changed: the route the browser test locates the chunk by is still there.
    assert 'const ROUTE="/api/v1/auth/sso/default/start";' in mutated


@pytest.mark.parametrize("identifier", ["hp", "pp", "a1", "$z", "__x"])
def test_any_minified_identifier_the_bundler_chooses_is_mutated(identifier: str) -> None:
    """The regression: `hp` was hardcoded, and esbuild renamed the constant to `pp`."""
    source = (
        f'{identifier}="include";'
        f'function Wu(t){{return fetch(t,{{credentials:{identifier}}})}}'
    )
    mutated, how = _mutate_sso_credentials(source)
    assert how != "no match"
    assert f'{identifier}="same-origin"' in mutated
    assert '"include"' not in mutated
    # The identifier itself is never renamed — only the literal it holds.
    assert f"credentials:{identifier}" in mutated


def test_a_frameworks_member_assignment_is_never_rewritten() -> None:
    """The second regression: React ships `r.credentials="include"`, and that is not the product's constant.

    This mirrors the real chunk, where the framework's assignment and the client's constant live side by side.
    """
    source = (
        'a.crossOrigin==="use-credentials"?r.credentials="include":r.credentials="omit";'
        'pp="include";function Wu(t){return fetch(t,{credentials:pp})}'
    )
    mutated, how = _mutate_sso_credentials(source)
    assert how != "no match"
    assert 'r.credentials="include"' in mutated, "React's member assignment must be left alone"
    assert 'pp="include"' not in mutated, "the product's constant must be the one rewritten"
    assert 'pp="same-origin"' in mutated


def test_member_assignments_alone_are_not_a_match() -> None:
    """If a chunk holds only framework member assignments, there is nothing of ours to mutate — say so."""
    source = 'r.credentials="include";x.credentials="include";'
    assert _mutate_sso_credentials(source) == (source, "no match")


def test_a_bundle_without_the_literal_reports_no_match_rather_than_mutating_something_else() -> None:
    """The mutation must never silently succeed on a bundle it does not understand.

    Returning the input unchanged (with an explicit "no match") is what makes the caller's assertion — and the job
    that runs it — fail loudly instead of proving nothing.
    """
    source = "const x=1;const CREDENTIALS='omit';"
    assert _mutate_sso_credentials(source) == (source, "no match")


def test_the_real_built_bundle_is_mutated_exactly_once() -> None:
    """The end-to-end shape, against `frontend/dist` when a build is present.

    Skipped when the bundle has not been built: the browser job builds it before running, and a unit run should not
    depend on that having happened. This is the only test here that could catch a future bundler emitting a form
    none of the synthetic cases above anticipate.
    """
    from pathlib import Path

    assets = Path(__file__).resolve().parents[3] / "frontend" / "dist" / "assets"
    chunks = [
        p for p in assets.glob("*.js") if "sso/default/start" in p.read_text(errors="ignore")
    ] if assets.is_dir() else []
    if not chunks:
        pytest.skip("frontend/dist has not been built; the browser job builds it before this would matter")

    original = chunks[0].read_text()
    mutated, how = _mutate_sso_credentials(original)
    assert how == "rewrote 1 compiled credential binding(s)", how
    # Exactly one literal changed: a single `"include"` is gone and a single `"same-origin"` replaced it.
    assert original.count('"include"') - mutated.count('"include"') == 1
    assert mutated.count('"same-origin"') - original.count('"same-origin"') == 1
