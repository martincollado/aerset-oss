# SPDX-License-Identifier: AGPL-3.0-or-later
"""A credential minted for ONE turn of an assistant, signed by whoever will verify it.

Written once here, used by two pairs: the PANEL signs for the platform assistant
(`agent_admin.mint_turn_token`, since 2026-09-17) and the API signs for the
studio assistant (`aerset_api.auth`, since 2026-09-18). Both carry the same
argument, which is why the arithmetic lives in one module and the two callers
only decide WHAT goes in the payload:

* **Forwarding the person's credential** would let the agent act AS them against
  every route, including the ones that move money — a far bigger surface than the
  two or four things its tools read.
* **A shared service secret** is a standing credential held by two pods for ever,
  and both servers are internet-facing, so the network does not narrow it.
* **A token per turn** — this. Only the verifier holds the key; the agent holds a
  string that is useless in five minutes; and it names who the agent was reading
  for, so a log line can say so.

No table, deliberately: what it carries is an identity the verifier already knows
and a deadline, so the token IS its own store (the shape of `notice-token.ts`).

`compare_digest` and never `==`, and the length is checked first because that
function RAISES on a length mismatch — a token truncated by a proxy would be a 500
on a read route instead of a refusal.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

#: How long a turn token is worth anything. Long enough for a slow turn that walks
#: several routes, short enough that a leaked one is not a session.
TURN_TOKEN_TTL_S = 300

#: The key of the deadline inside the payload. Reserved: a caller's payload may not
#: carry it, because the verifier is the one that decides how long a turn lives.
_EXPIRES_KEY = "x"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def mint(
    secret: str,
    payload: dict[str, Any],
    *,
    now: float | None = None,
    ttl_s: int = TURN_TOKEN_TTL_S,
) -> str:
    """Sign «this payload, until then». Empty secret → empty token (nothing minted).

    `ttl_s` is the verifier's to choose: five minutes for an assistant's turn, one for
    the ticket that opens a live socket (`live_socket.TICKET_TTL_S`).
    """
    if not secret:
        return ""
    if _EXPIRES_KEY in payload:
        raise ValueError(f"the payload may not carry {_EXPIRES_KEY!r}: the deadline is ours")
    body = {
        **payload,
        _EXPIRES_KEY: int((now if now is not None else time.time()) + ttl_s),
    }
    raw = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    signature = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest()
    return f"{raw}.{_b64(signature)}"


def read(secret: str, token: str, *, now: float | None = None) -> dict[str, Any] | None:
    """Verify and open it, or `None`. Never raises on a malformed string."""
    if not secret or not token or token.count(".") != 1:
        return None
    raw, given = token.split(".", 1)
    expected = _b64(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    if len(given) != len(expected) or not hmac.compare_digest(given, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    try:
        if float(payload.get(_EXPIRES_KEY, 0)) < (now if now is not None else time.time()):
            return None
    except TypeError, ValueError:
        return None
    payload.pop(_EXPIRES_KEY, None)
    return payload
