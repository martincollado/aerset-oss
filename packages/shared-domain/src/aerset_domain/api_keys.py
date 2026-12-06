# SPDX-License-Identifier: AGPL-3.0-or-later
"""API keys a studio hands to a third party (issues #585, #294, #295).

The first reader is Lightwake (its ADR-047): its user pastes a key of their
Aerset studio and Lightwake's SERVER asks for the drone briefing of a point and
a date. Nothing else opens with one of these.

## Why a table of its own and not one more kind of `extension_tokens`

An `aex_`/`aea_` credential is the PERSON: `_resolve_extension_token` hands
whoever presents it their own role, so it opens every route the browser opens.
A key given to somebody else's server has to open ONE door and nothing else,
and the only way that holds without a list of routes to keep in sync is that
`current_principal` does not answer to it at all. So:

- **Its own prefix**, `aek_`, which is in none of `tokens.ALL_DEVICE_PREFIXES`
  and is refused BY SHAPE at the studio's door (`auth.current_principal`).
- **Its own door**, `auth.api_key_principal`, which only the routes that
  declare a scope use, and which checks that scope.
- **No cache.** The studio's door caches a session for 300 s; a revoked key
  that kept answering for five minutes is not revoked.

## What is stored

Only the SHA-256 (`tokens.hash_token`, the one definition every credential
writer shares) and the first characters as `key_prefix`, so the list in
Ajustes can say WHICH key is which without ever being able to show one again.
The plaintext exists in the one response that creates it.
"""

from __future__ import annotations

import secrets

from aerset_domain.extensions.protocols import API_REST, STUDIO_MCP

#: The prefix of every key. Four characters like the device credentials, and one
#: none of them uses: the shape is what lets both doors refuse a stranger
#: without spending a query.
API_KEY_PREFIX = "aek_"

#: `drones:read`: the briefing of #585, Lightwake's door. Written as a scope —and stored on the row
#: as a list— so that a second door is a second word and not a second kind of key.
SCOPE_DRONES_READ = "drones:read"

#: The studio's REST API (#294): four reads and the management of its webhooks, in
#: `routes/studio_api.py` and `routes/studio_webhooks.py`. **The only scope that WRITES is
#: `webhooks:manage`** (endpoints and their secret); the reads and `mcp:studio` change nothing in
#: the studio's data. A key never holds a studio role: every one of these routes runs as a MEMBER.
SCOPE_READ_SHOOTS = "read:shoots"
SCOPE_READ_FLIGHTS = "read:flights"
SCOPE_READ_FLEET = "read:fleet"
SCOPE_READ_EXPIRATIONS = "read:expirations"
SCOPE_WEBHOOKS_MANAGE = "webhooks:manage"

#: The authenticated studio MCP (#295, `apps/mcp`): reads the studio and proposes drafts that are
#: never written. The same key, one more word.
SCOPE_MCP_STUDIO = "mcp:studio"

STUDIO_API_SCOPES: frozenset[str] = frozenset(
    {
        SCOPE_READ_SHOOTS,
        SCOPE_READ_FLIGHTS,
        SCOPE_READ_FLEET,
        SCOPE_READ_EXPIRATIONS,
        SCOPE_WEBHOOKS_MANAGE,
    }
)
SCOPES: frozenset[str] = frozenset({SCOPE_DRONES_READ, SCOPE_MCP_STUDIO}) | STUDIO_API_SCOPES

#: Which `Entitlements.capability` a scope needs, asked on EVERY request the key makes. A scope
#: not in here (`drones:read`, #585) opens with no capability, as it always did.
CAPABILITY_OF_SCOPE: dict[str, str] = {
    **dict.fromkeys(STUDIO_API_SCOPES, API_REST),
    SCOPE_MCP_STUDIO: STUDIO_MCP,
}

#: How many characters of the plaintext the list shows. Prefix plus four: enough
#: to tell two keys apart at a glance, far too little to try the rest.
VISIBLE_CHARS = len(API_KEY_PREFIX) + 4

#: Live keys a studio may hold at once, on every plan. It bounds nothing that
#: costs money —the monthly briefing cap is per STUDIO, over all its keys— so it
#: is a hygiene ceiling: one per integration and a spare for rotating, not a
#: drawer of forgotten credentials.
MAX_ACTIVE_KEYS = 5

#: The longest name a key can carry; it is a label in a list.
MAX_NAME = 80

#: The version of the briefing's CONTRACT, which travels in every response
#: (`schema_version`) and in the path (`/v1/drones/briefing`). A field that is
#: added keeps the date; a field that changes meaning or leaves gets a new one.
BRIEFING_SCHEMA_VERSION = "2026-12-02"


def new_api_key() -> str:
    """A fresh key: the prefix plus 32 random bytes, URL-safe."""
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def visible_prefix(plaintext: str) -> str:
    """What the list may show of a key, forever."""
    return plaintext[:VISIBLE_CHARS]


def looks_like_api_key(token: str) -> bool:
    """The shape check both doors make before any query."""
    return token.startswith(API_KEY_PREFIX)
