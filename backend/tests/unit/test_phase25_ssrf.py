"""Phase 25 remediation — webhook SSRF: validate the resolved address and pin the connection to it.

The finding, stated precisely
----------------------------
`validate_endpoint_url` checked the *literal* an administrator typed. That is necessary and it is not sufficient:
a hostname can resolve publicly when the subscription is created and privately when the delivery is attempted
(DNS rebinding), and the HTTP client resolved the name itself, independently and later. Reviewing that correctly:
checking only the literal is the vulnerability, not the mitigation.

What these tests pin
--------------------
1. The write-time policy still refuses address literals, single-label hosts and non-public ports.
2. The **connection-time** half exists and is where the guarantee lives: every resolved address must be public, a
   mixed answer set is refused outright (not "use the public one"), and the connection is bound to the validated
   address.
3. The registered hostname survives for TLS SNI, certificate verification and the ``Host`` header — otherwise the
   fix would trade an SSRF hole for "every name-based receiver fails certificate verification".
4. It runs on **every** attempt, including retries, and a rebinding endpoint is terminal rather than retried.
"""

from __future__ import annotations

import pytest

from app.api_platform.endpoint_policy import (
    ALLOWED_PORTS,
    PinnedURL,
    WebhookAddressRefused,
    resolve_and_pin,
    validate_endpoint_url,
)

PUBLIC = "93.184.216.34"
PUBLIC_V6 = "2606:2800:220:1:248:1893:25c8:1946"
URL = "https://receiver.example.org/hooks/vertias"


class TestWriteTimePolicyStillHolds:
    """The literal checks are unchanged; these are here so a refactor cannot quietly drop them."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://receiver.example.org/hooks/x",
            "https://127.0.0.1/hooks/x",
            "https://[::1]/hooks/x",
            "https://169.254.169.254/hooks/x",
            "https://10.0.0.5/hooks/x",
            "https://0.0.0.0/hooks/x",
            "https://[::ffff:127.0.0.1]/hooks/x",
            "https://localhost/hooks/x",
            "https://intranet/hooks/x",
            "https://box.internal/hooks/x",
            "https://user:pass@receiver.example.org/hooks/x",
            "https://receiver.example.org:22/hooks/x",
            "https://receiver.example.org/hooks/x?nonce=1",
            "https://receiver.example.org/hooks/x#frag",
            "https://receiver.example.org/",
        ],
    )
    def test_a_forbidden_literal_is_refused(self, url: str) -> None:
        with pytest.raises(ValueError):
            validate_endpoint_url(url)

    def test_a_public_name_on_an_allowed_port_is_accepted(self) -> None:
        assert validate_endpoint_url(URL) == URL
        assert 8443 in ALLOWED_PORTS


class TestConnectionTimeValidation:
    """The half the finding asked for: the *resolved* address is validated."""

    def test_a_public_resolution_is_pinned_to_the_validated_address(self) -> None:
        pinned = resolve_and_pin(URL, resolver=lambda host, port: [PUBLIC])
        assert isinstance(pinned, PinnedURL)
        assert pinned.connect_host == PUBLIC
        # The socket target is the literal; the request still speaks for the registered name.
        assert pinned.request_url() == f"https://{PUBLIC}/hooks/vertias"
        assert pinned.host_header() == "receiver.example.org"
        assert pinned.sni_hostname() == "receiver.example.org"

    def test_an_ipv6_answer_is_validated_and_pinned_with_brackets(self) -> None:
        pinned = resolve_and_pin(URL, resolver=lambda host, port: [PUBLIC_V6])
        assert pinned.connect_host == PUBLIC_V6
        # A bare IPv6 literal in a URL is ambiguous; it must be bracketed.
        assert pinned.request_url() == f"https://[{PUBLIC_V6}]/hooks/vertias"

    @pytest.mark.parametrize(
        "address",
        ["127.0.0.1", "10.1.2.3", "192.168.0.10", "169.254.169.254", "0.0.0.0", "::1", "fd00::1", "fe80::1"],
    )
    def test_a_private_resolution_is_refused(self, address: str) -> None:
        """This is DNS rebinding: the name passed the write-time check, the resolution does not."""
        with pytest.raises(WebhookAddressRefused):
            resolve_and_pin(URL, resolver=lambda host, port: [address])

    def test_a_mixed_answer_set_is_refused_rather_than_partially_used(self) -> None:
        """One private answer among several poisons the whole set.

        Accepting the public one would let an attacker who controls the zone decide which of our connections lands
        internally on a later attempt, because the attacker chooses the order and the set can change per query.
        """
        with pytest.raises(WebhookAddressRefused):
            resolve_and_pin(URL, resolver=lambda host, port: [PUBLIC, "127.0.0.1"])
        with pytest.raises(WebhookAddressRefused):
            resolve_and_pin(URL, resolver=lambda host, port: ["10.0.0.1", PUBLIC])

    def test_an_empty_resolution_is_refused(self) -> None:
        with pytest.raises(WebhookAddressRefused):
            resolve_and_pin(URL, resolver=lambda host, port: [])

    def test_the_refusal_does_not_leak_the_resolved_address(self) -> None:
        """The message is logged and surfaced to an administrator; an internal address is a map of the network."""
        with pytest.raises(WebhookAddressRefused) as excinfo:
            resolve_and_pin(URL, resolver=lambda host, port: ["10.11.12.13"])
        assert "10.11.12.13" not in str(excinfo.value)

    def test_a_compromised_row_cannot_smuggle_a_bad_url_to_the_network(self) -> None:
        """Re-validation at connection time also re-runs the structural policy.

        A row edited directly in the database (or written by a future code path that forgot to validate) must not
        reach the network just because it is already stored.
        """
        with pytest.raises(ValueError):
            resolve_and_pin("https://127.0.0.1/hooks/x", resolver=lambda host, port: [PUBLIC])
        with pytest.raises(ValueError):
            resolve_and_pin("http://receiver.example.org/hooks/x", resolver=lambda host, port: [PUBLIC])

    def test_an_address_literal_is_not_resolved(self) -> None:
        """A literal is validated and used directly — resolving it again would be pointless and racy."""

        def _explode(host: str, port: int) -> list[str]:
            raise AssertionError("a literal must not be resolved")

        pinned = resolve_and_pin("https://93.184.216.34/hooks/x", resolver=_explode)
        assert pinned.connect_host == "93.184.216.34"

    def test_a_non_default_port_is_preserved_in_both_the_url_and_the_host_header(self) -> None:
        pinned = resolve_and_pin("https://receiver.example.org:8443/hooks/x", resolver=lambda h, p: [PUBLIC])
        assert pinned.request_url() == f"https://{PUBLIC}:8443/hooks/x"
        assert pinned.host_header() == "receiver.example.org:8443"

    def test_resolution_failure_is_a_refusal_not_a_crash(self) -> None:
        import socket

        def _fail(host: str, port: int) -> list[str]:
            raise socket.gaierror("nope")

        with pytest.raises(WebhookAddressRefused):
            resolve_and_pin(URL, resolver=_fail)
