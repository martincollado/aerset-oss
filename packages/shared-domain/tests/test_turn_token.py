# SPDX-License-Identifier: AGPL-3.0-or-later
"""The credential the platform assistant carries: five minutes, and READ ONLY.

The agent has to read the panel and cannot hold a person's Better Auth session —
forwarding that cookie would let it act as them against every route there,
including the ones that move money. So the panel signs a token per turn, the
agent carries it, and the panel opens it.

**Everything about it is asserted here rather than reasoned about**, because the
two ways it can be wrong are both silent: a signature check that accepts anything
turns an internal hop into a public admin API, and an expiry that is never
enforced turns a five-minute string into a standing credential.
"""

from __future__ import annotations

import time

from aerset_domain.agent_admin import (
    TURN_TOKEN_TTL_S,
    mint_turn_token,
    read_turn_token,
)

_KEY = "una-clave-de-prueba"


def test_it_opens_with_the_same_key_and_carries_who_asked() -> None:
    token = mint_turn_token(_KEY, admin_email="ops@example.com", session_id="s1")
    opened = read_turn_token(_KEY, token)
    assert opened == {"email": "ops@example.com", "session_id": "s1"}


def test_another_key_does_not_open_it() -> None:
    """The property that makes it safe for the agent to carry it.

    Only the panel holds the key, so a compromised agent pod cannot mint a turn
    for an address nobody asked from — it can only replay the one it was given,
    for five minutes, and only for reads.
    """
    token = mint_turn_token(_KEY, admin_email="ops@example.com", session_id="s1")
    assert read_turn_token("otra-clave", token) is None


def test_a_tampered_payload_does_not_open_it() -> None:
    """Changing WHO it names has to break the signature, or it names anybody."""
    import base64
    import json

    token = mint_turn_token(_KEY, admin_email="ops@example.com", session_id="s1")
    _, signature = token.split(".", 1)
    forged = json.dumps({"e": "otro@x.test", "s": "s1", "x": time.time() + 60}).encode()
    swapped = base64.urlsafe_b64encode(forged).rstrip(b"=").decode()
    assert read_turn_token(_KEY, f"{swapped}.{signature}") is None


def test_it_expires() -> None:
    token = mint_turn_token(_KEY, admin_email="ops@example.com", session_id="s1")
    assert read_turn_token(_KEY, token, now=time.time() + TURN_TOKEN_TTL_S + 1) is None


def test_the_window_is_minutes_and_not_hours() -> None:
    """A leaked one has to stop being a session quickly. Five minutes is the number:
    long enough for a slow turn that walks several panel routes, short enough that
    what leaks is not an afternoon of platform access."""
    assert 60 <= TURN_TOKEN_TTL_S <= 900


def test_garbage_does_not_raise() -> None:
    """A truncated token must be a REFUSAL and never a 500.

    `hmac.compare_digest` raises on a length mismatch, so the length is checked
    first — without that, a proxy that clipped a header would turn a read route
    into an error nobody can explain.
    """
    for bad in ("", ".", "a.b", "sin-punto", "a" * 200, "x." + "y" * 43):
        assert read_turn_token(_KEY, bad) is None


def test_no_key_means_no_token_and_no_access() -> None:
    """Empty degrades to «the assistant could not look», not to «anyone may look».

    Both halves: nothing is minted, and nothing opens. A signer that returned a
    usable token with an empty key would be an unauthenticated panel.
    """
    assert mint_turn_token("", admin_email="a@b.c", session_id="s") == ""
    token = mint_turn_token(_KEY, admin_email="a@b.c", session_id="s")
    assert read_turn_token("", token) is None
