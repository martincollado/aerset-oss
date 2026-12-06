# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's signed webhooks, as the API and the worker share them (#294).

What lives here is everything BOTH sides must agree on and nothing that touches a socket: the
event names, the envelope, the signature, the retry schedule, and the guard that decides whether a
URL may be called at all. The API validates a URL when an endpoint is created; the worker runs the
same guard again on EVERY attempt, because a name that pointed at the internet yesterday may point
at `169.254.169.254` today.

## The signature, `X-Aerset-Signature: t=<unix seconds>,v1=<hex>`

`v1` is `HMAC-SHA256(secret, "<t>." + body)` over the BODY EXACTLY AS SENT. The timestamp is inside
the signed text, so replaying an old request with a new `t` fails, and a receiver that refuses a
`t` older than `TIMESTAMP_TOLERANCE_S` refuses a captured request replayed later. The shape is
Stripe's on purpose: every language already has a verifier for it, and `verify` below is the
reference one the documentation points at. A retry of the same event is signed again with a NEW
`t` (the body does not change); the event `id` is what a receiver deduplicates on.

## The guard

`resolve_public` resolves the host and refuses it if ANY address it answers is not a public one:
loopback, private, link-local (where every cloud's metadata endpoint lives), shared address space,
multicast, reserved, and the IPv6 forms that smuggle an IPv4 address in (`::ffff:a.b.c.d`, NAT64,
6to4, Teredo). The worker connects to the address it got from HERE, never to the name, so there is
no second resolution for a rebinding answer to win. Redirects are never followed (that is the
sender's, `apps/worker/.../webhook_delivery.py`).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

#: The contract's version, in every envelope. Additive changes keep it; a changed meaning gets a
#: new one (the briefing's rule, `api_keys.BRIEFING_SCHEMA_VERSION`).
WEBHOOK_SCHEMA_VERSION = "2026-12-04"

EVENT_SHOOT_UPDATED = "shoot.updated"
EVENT_FLIGHT_LOGGED = "flight.logged"
EVENT_EXPIRATION_UPCOMING = "expiration.upcoming"
#: Sent only by `POST .../test`, never subscribable: it proves the endpoint answers and verifies.
EVENT_TEST = "webhook.test"

SUBSCRIBABLE_EVENTS: tuple[str, ...] = (
    EVENT_SHOOT_UPDATED,
    EVENT_FLIGHT_LOGGED,
    EVENT_EXPIRATION_UPCOMING,
)
ALL_EVENTS: tuple[str, ...] = (*SUBSCRIBABLE_EVENTS, EVENT_TEST)

SIGNATURE_HEADER = "X-Aerset-Signature"
EVENT_HEADER = "X-Aerset-Event"
DELIVERY_HEADER = "X-Aerset-Delivery"

#: A receiver refuses a signature older than this (and newer than this: clock skew goes both ways).
TIMESTAMP_TOLERANCE_S = 300

#: Endpoints a studio may hold. Hygiene and not money, the `MAX_ACTIVE_KEYS` argument.
MAX_ENDPOINTS = 10
MAX_URL_LENGTH = 2048
MAX_DESCRIPTION = 200

#: Delays BEFORE each retry, in seconds: 30 s, 2 min, 10 min, 1 h, 6 h, 24 h. With the first try
#: that is `MAX_ATTEMPTS` = 7 and a little over 31 hours, long enough to survive a weekend deploy
#: of the receiver and short enough that a dead endpoint stops costing us within two days.
RETRY_DELAYS_S: tuple[int, ...] = (30, 120, 600, 3600, 6 * 3600, 24 * 3600)
MAX_ATTEMPTS = len(RETRY_DELAYS_S) + 1

#: Consecutive FAILED ATTEMPTS (any delivery, no success in between) after which the endpoint is
#: disabled by itself. Ten is a bit more than one exhausted delivery (7), so one bad event never
#: disables it and a receiver that is really gone does within a day or two.
MAX_CONSECUTIVE_FAILURES = 10

#: What the worker waits for an answer, and the most of the answer it will read.
CONNECT_TIMEOUT_S = 5.0
TOTAL_TIMEOUT_S = 10.0
MAX_RESPONSE_BYTES = 4096

#: A delivery's own record keeps the last error short and never a response body.
MAX_ERROR_CHARS = 200

SECRET_PREFIX = "whsec_"


def new_secret() -> str:
    """A fresh endpoint secret: 32 random bytes, URL-safe, with a prefix a scanner can find."""
    return SECRET_PREFIX + secrets.token_urlsafe(32)


# ---------------------------------------------------------------------------
# Signature
# ---------------------------------------------------------------------------


def _mac(secret: str, timestamp: int, body: bytes) -> str:
    return hmac.new(
        secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()


def sign(secret: str, body: bytes, *, timestamp: int | None = None) -> str:
    """The `X-Aerset-Signature` value for `body`."""
    t = int(time.time()) if timestamp is None else timestamp
    return f"t={t},v1={_mac(secret, t, body)}"


def verify(
    secret: str,
    header: str,
    body: bytes,
    *,
    now: int | None = None,
    tolerance_s: int = TIMESTAMP_TOLERANCE_S,
) -> bool:
    """The reference check a receiver runs. Constant-time, and `False` for anything malformed."""
    parts: dict[str, list[str]] = {}
    for piece in header.split(","):
        key, _, value = piece.strip().partition("=")
        if key and value:
            parts.setdefault(key, []).append(value)
    try:
        t = int(parts["t"][0])
    except KeyError, ValueError, IndexError:
        return False
    current = int(time.time()) if now is None else now
    if abs(current - t) > tolerance_s:
        return False
    expected = _mac(secret, t, body)
    return any(hmac.compare_digest(expected, candidate) for candidate in parts.get("v1", []))


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------


def build_envelope(
    event_id: str, event_type: str, data: dict[str, Any], *, created_at: datetime | None = None
) -> dict[str, Any]:
    """What is sent: a stable `id` (the receiver's idempotency key), the type and the data."""
    when = created_at or datetime.now(UTC)
    return {
        "id": event_id,
        "type": event_type,
        "api_version": WEBHOOK_SCHEMA_VERSION,
        "created_at": when.isoformat(),
        "data": data,
    }


def serialize(envelope: dict[str, Any]) -> bytes:
    """Compact, key-sorted UTF-8 JSON: the exact bytes that are signed and sent."""
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    ).encode()


def retry_delay_s(attempts_made: int) -> int | None:
    """Seconds to wait before the next try once `attempts_made` have failed, or `None` when the
    delivery is exhausted."""
    if attempts_made < 1 or attempts_made > len(RETRY_DELAYS_S):
        return None
    return RETRY_DELAYS_S[attempts_made - 1]


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------


class UnsafeUrl(ValueError):
    """A URL that may not be called. `reason` is a stable key (`webhook.url_*`)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".corp")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")
_TEREDO = ipaddress.ip_network("2001::/32")


def is_public_ip(raw: str) -> bool:
    """Whether `raw` is an address on the public internet. Everything else is refused."""
    try:
        ip = ipaddress.ip_address(raw.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_ip(str(ip.ipv4_mapped))
        if ip in _NAT64:
            return is_public_ip(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
        if ip in _SIX_TO_FOUR:
            return is_public_ip(str(ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)))
        if ip in _TEREDO:
            return False
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_private
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def check_url_shape(url: str) -> tuple[str, int]:
    """The part of the guard that needs no network: `(host, port)` or `UnsafeUrl`.

    https only, a host, no credentials in the address, no fragment, and a host that is not an
    obviously internal name. An IP literal is judged here; a name is judged after resolving.
    """
    if not url or len(url) > MAX_URL_LENGTH or any(c.isspace() or ord(c) < 32 for c in url):
        raise UnsafeUrl("webhook.url_invalid")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise UnsafeUrl("webhook.url_invalid") from None
    if parts.scheme != "https":
        raise UnsafeUrl("webhook.url_not_https")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or parts.username is not None or parts.password is not None or parts.fragment:
        raise UnsafeUrl("webhook.url_invalid")
    if port is not None and not (1 <= port <= 65535):
        raise UnsafeUrl("webhook.url_invalid")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not is_public_ip(str(literal)):
            raise UnsafeUrl("webhook.url_private")
    elif host == "localhost" or "." not in host or host.endswith(_BLOCKED_SUFFIXES):
        raise UnsafeUrl("webhook.url_private")
    return host, port or 443


#: `(host, port) -> [ip, ...]`. The seam: production uses the loop's `getaddrinfo`; a test passes
#: a dictionary-backed one. There is no «allow private» switch anywhere, on purpose.
Resolver = Callable[[str, int], Awaitable[list[str]]]


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    seen: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in seen:
            seen.append(address)
    return seen


async def resolve_public(url: str, resolver: Resolver | None = None) -> tuple[str, int, list[str]]:
    """The full guard: the shape, then the addresses the name resolves to, ALL of which must be
    public. Returns `(host, port, addresses)`; the caller connects to `addresses[0]`, not to `host`.
    """
    host, port = check_url_shape(url)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return host, port, [host]
    try:
        addresses = await (resolver or system_resolver)(host, port)
    except OSError, UnicodeError:
        raise UnsafeUrl("webhook.url_unresolvable") from None
    if not addresses:
        raise UnsafeUrl("webhook.url_unresolvable")
    if not all(is_public_ip(a) for a in addresses):
        raise UnsafeUrl("webhook.url_private")
    return host, port, addresses
