"""Runtime #128 managed HTTPS. Keep package copies byte-identical."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
import http.client
import os
import re
import signal
import socket
import ssl
import time
from urllib.parse import SplitResult

_PROXY = re.compile(r"http://transist:([0-9a-f]{64})@127\.0\.0\.1:([1-9][0-9]{0,4})")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_ACCEPTED = b"HTTP/1.1 200 Connection Established\r\n\r\n"


class Denied(ValueError):
    """A managed invocation lacks a valid broker or destination."""


def _name(value: object) -> bool:
    if not isinstance(value, str) or len(value) > 253 or "." not in value:
        return False
    labels = value.split(".")
    return all(_LABEL.fullmatch(label) for label in labels) and not re.fullmatch(
        r"[0-9]+|0x[0-9a-f]*", labels[-1]
    )


def _broker() -> tuple[int, str]:
    url = os.environ.get("HTTPS_PROXY", "")
    match = _PROXY.fullmatch(url)
    if not match or os.environ.get("https_proxy") != url or int(match[2]) > 65535:
        raise Denied("invalid managed proxy environment")
    return int(match[2]), match[1]


def credentials() -> tuple[str, ...]:
    """Return broker credential markers for filtering managed child output."""
    _, password = _broker()
    return (
        password,
        *(
            base64.b64encode(value.encode()).decode().rstrip("=")
            for value in (password, f"transist:{password}")
        ),
    )


class ResponseGuard:
    """Reject reflected credentials before publishing managed response data."""

    def __init__(self, *secrets: str) -> None:
        markers = set(credentials())
        for secret in filter(None, secrets):
            markers.add(secret)
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                markers.add(encode(secret.encode()).decode().rstrip("="))
        self.markers = tuple(value.encode() for value in markers)
        self.overlap = max(map(len, self.markers)) - 1
        self.tail = b""

    def check(self, data: bytes) -> None:
        """Check a response chunk, retaining enough overlap for split matches."""
        combined = self.tail + data
        if any(marker in combined for marker in self.markers):
            raise Denied("managed response contains credential material")
        self.tail = combined[-self.overlap :]


def validate(network: dict, url: SplitResult | None = None) -> None:
    """Validate the entire step policy, broker and optional URL before any I/O."""
    hosts, ports = network.get("allow_hosts"), network.get("allow_ports")
    redirects = network.get("max_redirects", 0)
    if (
        network.keys()
        - {
            "mode",
            "source",
            "tls_required",
            "max_redirects",
            "allow_hosts",
            "allow_ports",
        }
        or network.get("mode") != "managed"
        or network.get("source") != "step"
        or network.get("tls_required") is not True
        or type(redirects) is not int
        or redirects != 0
        or not isinstance(hosts, list)
        or not 1 <= len(hosts) <= 32
        or not all(_name(host) for host in hosts)
        or len(set(hosts)) != len(hosts)
        or not isinstance(ports, list)
        or not 1 <= len(ports) <= 8
        or not all(type(port) is int and 1 <= port <= 65535 for port in ports)
        or len(set(ports)) != len(ports)
    ):
        raise Denied("invalid managed network policy")
    _broker()
    if url is not None:
        try:
            host, port = url.hostname, url.port
        except ValueError:
            raise Denied("invalid managed authority") from None
        if (
            url.scheme != "https"
            or host not in hosts
            or (443 if port is None else port) not in ports
            or url.netloc != (host if port is None else f"{host}:{port}")
            or url.fragment
        ):
            raise Denied("managed HTTPS destination denied")


def _expire(_signum: int, _frame: object) -> None:
    raise TimeoutError("managed request timed out")


@contextmanager
def budget(request: dict, timeout_ms: int) -> Iterator[None]:
    """Bound a process-main-thread APP operation, including trickling reads."""
    for field in ("timeout_ms", "max_timeout_ms"):
        value = request.get(field, timeout_ms)
        if type(value) is not int or value < 1:
            raise Denied("invalid managed timeout")
        timeout_ms = min(timeout_ms, value)
    previous = signal.signal(signal.SIGALRM, _expire)
    started = time.monotonic()
    old = signal.setitimer(signal.ITIMER_REAL, timeout_ms / 1000)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if old[0]:
            signal.setitimer(
                signal.ITIMER_REAL,
                max(0.000001, old[0] - (time.monotonic() - started)),
                old[1],
            )


def connect(network: dict, url: SplitResult, timeout: float) -> ssl.SSLSocket:
    """Open one authenticated broker tunnel and return a verified target socket."""
    validate(network, url)
    port, password = _broker()
    authority = f"{url.hostname}:{url.port or 443}"
    auth = base64.b64encode(f"transist:{password}".encode("ascii"))
    frame = (
        (
            f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n"
            "Proxy-Authorization: Basic "
        ).encode("ascii")
        + auth
        + b"\r\n\r\n"
    )
    # Avoid ambient SSLKEYLOGFILE. The broker never terminates TLS.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        raw.settimeout(min(timeout, 5))
        raw.connect(("127.0.0.1", port))
        raw.sendall(frame)
        reply = bytearray()
        while len(reply) < len(_ACCEPTED):
            part = raw.recv(8192)
            if not part:
                raise OSError("managed tunnel closed")
            reply.extend(part)
            if not _ACCEPTED.startswith(reply):
                raise OSError("managed tunnel rejected")
        raw.settimeout(timeout)
        return context.wrap_socket(raw, server_hostname=url.hostname)


class Connection(http.client.HTTPConnection):
    """HTTP framing over a mandatory managed TLS socket, without target DNS."""

    def __init__(self, network: dict, url: SplitResult, timeout: float) -> None:
        validate(network, url)
        super().__init__(url.hostname, url.port or 443, timeout=timeout)
        self.network, self.url = network, url

    def connect(self) -> None:
        """Connect only through the current invocation's broker."""
        self.sock = connect(self.network, self.url, self.timeout)
