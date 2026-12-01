"""Phase 25 remediation — a real TLS round trip proving the address pin, SNI and ``Host`` all survive.

Why a socket test
-----------------
Every other SSRF test asserts what the code *decides*. This one asserts what the network actually *sees*, because
the failure mode being guarded against is subtle: if you pin the connection to an IP literal and forget to preserve
the registered hostname, you have not fixed SSRF — you have broken TLS for every name-based receiver, and a unit
test that only inspects a header dict would never notice.

The rig is a real HTTPS server on ``127.0.0.1`` presenting a certificate issued for ``receiver.example.org``. The
transport is given a :class:`PinnedURL` whose ``connect_host`` is ``127.0.0.1`` and whose ``sni_hostname`` is the
registered name. Three things must then all be true:

* the handshake **succeeds** — which is only possible if the certificate was verified against
  ``receiver.example.org`` and not against the literal ``127.0.0.1`` (a mismatch would raise);
* the server observes the registered name in **SNI**;
* the server observes the registered name in the **Host** header, not the address it was dialled on.

Together those are the whole claim: the socket can only reach the validated address, while everything the receiver
sees — and everything the certificate is checked against — is still its own domain.
"""

from __future__ import annotations

import datetime
import http.server
import ipaddress
import ssl
import threading
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.api_platform.endpoint_policy import PinnedURL
from app.api_platform.webhooks import HttpWebhookTransport

REGISTERED_NAME = "receiver.example.org"


def _certificate(directory: Path) -> tuple[Path, Path]:
    """A self-signed certificate for the registered name, plus its key."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, REGISTERED_NAME)])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(REGISTERED_NAME)]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    cert_path = directory / "cert.pem"
    key_path = directory / "key.pem"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


class _Receiver(http.server.BaseHTTPRequestHandler):
    """Records what the TLS/HTTP layer actually observed."""

    seen: dict[str, object] = {}

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's spelling
        _Receiver.seen["host"] = self.headers.get("Host")
        _Receiver.seen["body"] = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _Receiver.seen["path"] = self.path
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args: object) -> None:  # silence the per-request log line
        pass


@pytest.fixture
def receiver(tmp_path: Path):
    """A real HTTPS server bound to loopback, presenting a certificate for the registered name."""
    cert_path, key_path = _certificate(tmp_path)
    _Receiver.seen = {}

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    observed_sni: list[str] = []

    def _sni_callback(ssl_object, server_name, _context):  # noqa: ANN001 - ssl callback signature
        observed_sni.append(server_name or "")
        return None

    context.sni_callback = _sni_callback

    server = http.server.HTTPServer(("127.0.0.1", 0), _Receiver)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {"port": port, "cert_path": cert_path, "sni": observed_sni}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_the_connection_goes_to_the_pinned_address_while_tls_and_host_use_the_registered_name(
    receiver, monkeypatch
) -> None:
    pytest.importorskip("httpx")
    import httpx

    # Trust *only* this test's certificate, so a successful handshake proves the certificate was verified against
    # the registered name. If the transport had presented the literal, this would raise a hostname mismatch.
    real_client = httpx.Client

    def _client(**kwargs):  # noqa: ANN003
        kwargs["verify"] = str(receiver["cert_path"])
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _client)

    pinned = PinnedURL(
        url=f"https://{REGISTERED_NAME}/hooks/vertias",
        scheme="https",
        hostname=REGISTERED_NAME,
        connect_host="127.0.0.1",
        port=receiver["port"],
        path="/hooks/vertias",
    )

    status, text = HttpWebhookTransport().post(
        pinned, body=b'{"event":"document.created"}', headers={"X-Test": "1"}, timeout=5
    )

    assert status == 200
    assert text == "ok"

    # The server was reached on loopback, at the registered path...
    assert _Receiver.seen["path"] == "/hooks/vertias"
    # ...it observed the registered name in SNI, which is what the certificate was checked against...
    assert receiver["sni"] == [REGISTERED_NAME]
    # ...and the Host header is the registered name (with the non-default port), never the address we dialled.
    assert _Receiver.seen["host"] == f"{REGISTERED_NAME}:{receiver['port']}"
    assert str(_Receiver.seen["body"]) == str(b'{"event":"document.created"}')


def test_a_certificate_for_a_different_name_is_refused_even_though_the_socket_reaches(
    receiver, monkeypatch, tmp_path
) -> None:
    """The negative control: the pin must not have disabled certificate verification.

    Without this, the previous test would pass equally well against a transport that simply ignored TLS.
    """
    pytest.importorskip("httpx")
    import httpx

    other = tmp_path / "other"
    other.mkdir()
    other_cert, _other_key = _certificate(other)  # same name; make a genuinely different one below
    # Issue a certificate for a *different* name and trust only that, so the registered name cannot verify.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "not-the-receiver.example.org")])
    now = datetime.datetime.now(datetime.UTC)
    wrong = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("not-the-receiver.example.org")]), critical=False
        )
        .sign(key, hashes.SHA256())
    )
    wrong_cert = other / "wrong.pem"
    wrong_cert.write_bytes(wrong.public_bytes(serialization.Encoding.PEM))

    real_client = httpx.Client

    def _client(**kwargs):  # noqa: ANN003
        kwargs["verify"] = str(wrong_cert)
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", _client)

    pinned = PinnedURL(
        url=f"https://{REGISTERED_NAME}/hooks/vertias",
        scheme="https",
        hostname=REGISTERED_NAME,
        connect_host="127.0.0.1",
        port=receiver["port"],
        path="/hooks/vertias",
    )

    with pytest.raises(Exception) as excinfo:
        HttpWebhookTransport().post(pinned, body=b"{}", headers={}, timeout=5)
    # Verification failed against the *registered name*, which is the property we care about. Asserting the
    # certificate error rather than "any error" keeps the test honest.
    message = str(excinfo.value)
    assert "certificate" in message.lower() or "ssl" in message.lower(), message
