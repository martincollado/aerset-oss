# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rodando in real time: the shoot's live socket — vocabulary, clocks and caps (2026-10-02).

The owner (2026-10-02): «todo tiene que ser muchísimo más realtime […] para saber que
el rodaje empezó en el móvil desde el ipad tuve que salir del rodaje y volver a
entrar para verlo». Until then the screens of «Rodando» polled `/live` and
`/traffic`, and read the session, the checklist and the pre-flight videos ONCE, on
entry: a session started on the phone stayed invisible on the tablet until somebody
left the screen and came back. The decision, its measurements and what it costs are
in `docs/decisiones/rodando-tiempo-real.md` and ADR-059; this module is the PURE half
both the API and the worker read.

## The shape, in one paragraph

Every write of «Rodando» (a session started or ended, a mark, a kit line, a crew
message, a pre-flight clip, a reading of it) rings `pg_notify(NOTIFY_CHANNEL,
"<shoot id>:<topic>")` IN THE SAME TRANSACTION as the row — delivered if and only if
it commits. Each API process holds ONE `LISTEN` (the hub, `channel_hub.py`) and
wakes the WebSockets watching that shoot (`routes/live_socket.py`); each socket
re-reads what changed THROUGH RLS, under its own tenant and in its reader's
language, and pushes it. The payload names a shoot and a topic and nothing else.

The external data (forecast, NOTAM, traffic) is refreshed by the SERVER and pushed
the same way: one process per shoot — the one holding a Postgres advisory lock — is
the shoot's FEEDER (`feed_lock_key`), computes `/live` every `LIVE_EVERY_S` and
`/traffic` every `TRAFFIC_EVERY_S` through the existing doors and caches, stores the
answer per language in `shoot_live_feed` and rings `live` / `traffic`. A shoot
watched from five devices costs ONE computation, not five pollers.

## The numbers are SIN MEDIR where they say so (2026-10-02)

The clocks below are chosen against the proxies on the way, and the gateways'
behaviour was MEASURED after the first deploy (the decision document has the
figures). The caps are first guesses, written as constants, read again with the log
lines `live_socket_opened` / `live_socket_closed` / `live_feed_computed`.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from enum import IntEnum

#: The doorbell's channel for a SHOOT (the tower's per-session one is
#: `session_channel.NOTIFY_CHANNEL`). Its payload is `"<shoot uuid>:<topic>"`: which
#: shoot and what changed, never who did it or what was written — a uuidv7 names no
#: studio and no person, and every listener re-reads the content through RLS.
NOTIFY_CHANNEL = "shoot_live"

#: What can change on a shoot, i.e. what a socket re-reads when its bell rings.
#: THE SAME WORDS as `packages/live-core/socket.ts`, crossed by
#: `test_live_socket_vocabulary.py`.
TOPICS: tuple[str, ...] = (
    "session",  # started, ended, or an event recorded (an alert said, a mark)
    "checklist",  # a line's state, a line added or removed (kit lines included)
    "tower",  # a crew message, a voice note, a transcript (#372)
    "video",  # a pre-flight clip uploaded, read, removed or carried (#370)
    "live",  # the feeder stored a new `/live` answer
    "traffic",  # the feeder stored a new `/traffic` answer
    "presence",  # somebody opened or closed the screen, or turned it away
)

#: What the SERVER sends, by `type`. THE SAME WORDS as `live-core/socket.ts`.
#:
#: `hello` opens every connection with the WHOLE state (the session, the checklist,
#: the tower's log, the videos, the last `/live` and `/traffic` and who is watching):
#: a reconnection is a resync by construction, and the client never has to guess
#: what it missed while the socket was down.
SERVER_MESSAGES: tuple[str, ...] = (
    "hello",
    "session",
    "checklist",
    "tower",
    "videos",
    "live",
    "traffic",
    "presence",
    "ping",
    "bye",
)

#: What a CLIENT sends. `auth` is the first frame and the only one that opens the
#: socket; `pong` answers a `ping`; `sync` asks for a fresh `hello` (back from the
#: background); `visible` says whether the screen is in front (a hidden tab keeps
#: its crew calls but stops costing the feeder a forecast and a traffic call).
CLIENT_MESSAGES: tuple[str, ...] = ("auth", "pong", "sync", "visible")

#: Who is watching, as the client declares it. Cosmetic — it is what the presence
#: line names («Martín · iPad») — and never a frontier.
DEVICES: tuple[str, ...] = ("web", "phone", "tablet")

#: The socket's path, under the API's own host (`api.<zone>`, ADR-055).
PATH = "/v1/live/socket"
#: The version of the messages, served in `hello` and in the ticket.
PROTOCOL = "aerset.live.v1"

# --- the ticket -------------------------------------------------------------------------

#: The ticket's purpose, inside its payload: a turn token of the assistant (same
#: arithmetic, `turn_token.py`) is never a socket ticket, and the other way round.
TICKET_PURPOSE = "live-socket"
#: How long a ticket opens a socket. It is spent by the `auth` frame a moment after
#: it was minted; a minute covers a slow phone and is not a session.
TICKET_TTL_S = 60
#: The label the socket's key is derived with (`ticket_key`).
_KEY_LABEL = b"aerset/live-socket/v1"


def ticket_key(secret: str) -> str:
    """The key a ticket is signed with: DERIVED from the API's turn secret.

    No new Secret: `AGENT_TURN_SECRET` is mandatory in both clusters and only the API
    pod holds it (the agent carries signed strings, never the key). An HMAC of it
    under a label of its own is a key nobody can compute without the secret and that
    signs nothing a turn token would accept — the two never verify each other's
    strings. Empty secret → empty key → no ticket is minted (the route says so).
    """
    if not secret:
        return ""
    return hmac.new(secret.encode(), _KEY_LABEL, hashlib.sha256).hexdigest()


# --- the clocks ------------------------------------------------------------------------

#: The first frame must arrive within this. A socket that opens and says nothing is
#: closed before it holds anything.
AUTH_TIMEOUT_S = 10
#: A `ping` every this many seconds, both ways a keep-alive: under Cloudflare's 100 s
#: idle cut (stg) and any proxy's 60 s, and the moment the presence row is refreshed.
HEARTBEAT_S = 25
#: No `pong` (nor any frame) from the client in this long and the socket is dead —
#: a phone that changed network leaves a half-open TCP that never errors.
CLIENT_SILENT_S = 70
#: Whether the person may still be here (switch, membership, device credential) is
#: asked again this often: revoking closes the socket within a minute.
REVALIDATE_S = 60
#: A socket lives at most this long and is then closed with `RENEW`: the client
#: reconnects at once with a fresh ticket, which is a fresh credential check — a
#: device token rotated in the meantime is the one that opens the next socket.
MAX_LIFETIME_S = 3600
#: A presence row not refreshed for this long is somebody whose process died.
WATCHER_TTL_S = 75

#: The feeder's pace: `/traffic` every ten seconds (= `air_traffic.REFRESH_SECONDS`,
#: the cell cache's TTL) and `/live` every 45 (= `routes/live.py::REFRESH_S`). The
#: doors behind them cache on their own (`live_cache`: forecast 15 min, airspace
#: 10 min; the traffic cells 10 s), so a feeder tick is a memory read most of the time.
TRAFFIC_EVERY_S = 10
LIVE_EVERY_S = 45
#: How often a process with watchers asks for a shoot's feeder lock it does not hold.
ELECT_EVERY_S = 5
#: A stored `/live` older than this is not pushed in a `hello` (the feeder is about
#: to replace it); `/traffic` ages faster — ten-second positions are worthless at 30.
LIVE_FRESH_S = 120
TRAFFIC_FRESH_S = 30

# --- the caps (SIN MEDIR, 2026-10-02) ---------------------------------------------------

#: Sockets per PERSON per studio at once: a phone, a tablet, a laptop and a few tabs.
#: More is a loop opening sockets. Counted over the fresh presence rows.
MAX_SOCKETS_PER_USER = 8
#: Sockets per API PROCESS. A socket costs a coroutine and a few short transactions a
#: minute; the cap keeps a flood from starving the pool the rest of the API reads with.
MAX_SOCKETS_PER_PROCESS = 500
#: How many crew messages a `hello` carries when there is no cursor to resume from.
TOWER_PAGE = 100


class Close(IntEnum):
    """The close codes, both ways. 4xxx are ours (RFC 6455 §7.4.2: private use)."""

    NORMAL = 1000
    GOING_AWAY = 1001
    #: The server is restarting (a deploy): reconnect now, another pod answers.
    RESTART = 1012
    #: Too many sockets on this process: reconnect later, maybe elsewhere.
    TRY_LATER = 1013
    #: The socket reached `MAX_LIFETIME_S`: reconnect now with a fresh ticket.
    RENEW = 4000
    #: A malformed or unexpected frame.
    PROTOCOL = 4400
    #: No ticket, a bad one, or an expired one: ask for another and retry.
    UNAUTHORIZED = 4401
    #: The switch is off, the person left the studio, the device was unlinked: stop.
    FORBIDDEN = 4403
    #: The shoot is not this studio's or no longer exists: stop.
    NOT_FOUND = 4404
    #: The client went silent past `CLIENT_SILENT_S`.
    SILENT = 4408
    #: Too many sockets for this person: stop trying for a while.
    TOO_MANY = 4429


#: Codes after which a client must NOT reconnect by itself: nothing a retry can fix.
FINAL_CLOSES: frozenset[int] = frozenset({Close.FORBIDDEN, Close.NOT_FOUND})


def payload(shoot_id: uuid.UUID | str, topic: str) -> str:
    """The doorbell's payload: `"<shoot uuid>:<topic>"`."""
    if topic not in TOPICS:
        raise ValueError(f"unknown live topic {topic!r}")
    return f"{uuid.UUID(str(shoot_id))}:{topic}"


def parse(raw: str) -> tuple[str, str] | None:
    """`payload`'s inverse, or `None` for anything else — a ring nobody can read."""
    shoot, sep, topic = raw.partition(":")
    if not sep or topic not in TOPICS:
        return None
    try:
        return str(uuid.UUID(shoot)), topic
    except ValueError:
        return None


def feed_lock_key(shoot_id: uuid.UUID | str) -> int:
    """The shoot's feeder lock, as `pg_try_advisory_lock(bigint)` takes it.

    63 bits of a BLAKE2b of the uuid — not the uuid's first eight bytes, which in a
    uuidv7 are the creation millisecond, so two shoots created together would share
    one lock and the second would never be fed. Signed, because the function takes a
    `bigint`. A collision now needs two shoots out of ~10^18; the cost of one is a
    shoot fed by nobody until the other's watchers leave, and a log line.
    """
    digest = hashlib.blake2b(str(uuid.UUID(str(shoot_id))).encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True) >> 1
