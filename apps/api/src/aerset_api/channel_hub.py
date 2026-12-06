# SPDX-License-Identifier: AGPL-3.0-or-later
"""The doorbell of «Rodando»: ONE `LISTEN` per API process, rung per SESSION and per SHOOT.

Two kinds of listener ride on it:

- **The tower's streams** (#372, `routes/live_channel.py`): one Server-Sent Events
  stream per participant of a SESSION, woken by `shoot_session_channel` (payload: the
  session's id). Kept for the phone builds already published, which still read it.
- **The live sockets** (2026-10-02, `routes/live_socket.py`, ADR-059): one WebSocket
  per device watching a SHOOT, woken by `shoot_live` (payload: `"<shoot>:<topic>"`,
  `aerset_domain.live_socket`). Every write of «Rodando» rings it.

The API runs on more than one replica, so the person who writes may be on replica A
and the device that must notice on replica B: the ring has to cross processes, and
the only thing every replica already shares is Postgres. So:

- a write rings `pg_notify(...)` IN THE SAME TRANSACTION as its row — delivered if
  and only if the row commits (the DJI import's argument, `routes/logbook.py`: a
  notification sent after the write is the classic dual write);
- each process holds ONE `asyncpg` connection that `LISTEN`s on both channels (this
  module), and wakes the streams and sockets subscribed to what the payload names;
- each woken listener reads what is new THROUGH RLS, under its own tenant, in a
  short transaction of its own. The payload says which door rang, never who rang or
  what was said.

No Redis, no message broker, no new service (CLAUDE.md: «no new services without an
ADR»): the same doorbell the worker's queues ride on, pointed the other way.

## The shoot's FEEDER, elected on this same connection

The external data of a shoot (forecast, NOTAM, traffic) is refreshed by the SERVER
and pushed (the owner, 2026-10-02: «que lo haga el servidor y lo empuje por el mismo
socket»). One process per shoot does it — the one that holds the shoot's advisory
lock (`live_socket.feed_lock_key`), taken with `pg_try_advisory_lock` on THIS
connection. A session-level lock dies with its connection, so a process that loses
its `LISTEN` (or dies) loses its feeds with it and another process with watchers of
that shoot takes them within `ELECT_EVERY_S`. Only a process with a socket of the
shoot competes, so the feeder is always one that somebody is connected to. What the
feeder DOES is not this module's business: it calls `feeder(shoot_id, watch,
kinds)`, wired by the socket module.

## What it costs, said out loud

- **One connection per API process**, outside the pool, as the app role (`LISTEN`
  and advisory locks need no grant). Opened by the first subscriber and closed after
  `IDLE_CLOSE_S` without any, so a replica nobody streams from holds nothing.
- **The doorbell is LOSSY by design**, like every `NOTIFY`: a ring while the
  connection is down is gone. That is why every listener also re-reads on its own
  heartbeat and why a lost connection rings EVERY subscriber on the way back in (a
  socket re-sends its whole state): the worst case is something late by one
  heartbeat, never lost — the tables are the truth, the bell only says «look now».
- **A half-open TCP connection is silent**, so the loop probes it (`SELECT 1`) every
  `PROBE_S` and reconnects when the probe fails.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import structlog
from sqlalchemy import text

from aerset_domain import live_socket
from aerset_domain.session_channel import NOTIFY_CHANNEL

log = structlog.get_logger()

#: How often the listening connection is probed.
PROBE_S = 20
#: With no subscriber for this long, the connection is closed (a replica nobody
#: streams from holds no connection). The next subscriber opens it again.
IDLE_CLOSE_S = 120
#: Pause before reconnecting after a loss.
RECONNECT_S = 2


async def ring_session(session, session_id) -> None:
    """The tower's doorbell, in the CALLER's transaction: delivered if and only if it commits.

    `pg_notify` and not `NOTIFY` because the payload is a parameter. A failure here
    must not cost the write it accompanies — the row is in the table and every stream
    re-reads on its heartbeat — so it is a log line, never a 500.
    """
    try:
        await session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {"channel": NOTIFY_CHANNEL, "payload": str(session_id)},
        )
    except Exception:
        log.exception("session_channel_bell_not_rung", session_id=str(session_id))


async def ring_shoot(session, shoot_id, topic: str) -> None:
    """The live sockets' doorbell (ADR-059), in the CALLER's transaction.

    Same contract as `ring_session`: delivered if and only if the caller commits, and
    a failure is a log line, never the write's 500 — a socket that misses a ring reads
    the truth on its next heartbeat or reconnection.
    """
    try:
        await session.execute(
            text("SELECT pg_notify(:channel, :payload)"),
            {
                "channel": live_socket.NOTIFY_CHANNEL,
                "payload": live_socket.payload(shoot_id, topic),
            },
        )
    except Exception:
        log.exception("live_socket_bell_not_rung", shoot_id=str(shoot_id), topic=topic)


def listen_dsn(url: str) -> str:
    """SQLAlchemy's `postgresql+asyncpg://` URL as `asyncpg.connect` reads it."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


#: The topic a whole-state resync is delivered as (not a `live_socket.TOPICS` word:
#: it is the hub's own «you may have missed something», never rung by a write).
RESYNC = "resync"


@dataclass(eq=False)
class ShootWatch:
    """One socket watching one shoot: who it is, and what rang since it last looked."""

    shoot_id: str
    tenant_id: str
    user_id: str
    locale: str
    event: asyncio.Event = field(default_factory=asyncio.Event)
    topics: set[str] = field(default_factory=set)

    def ring(self, topic: str) -> None:
        self.topics.add(topic)
        self.event.set()

    def take(self) -> set[str]:
        """What rang since the last look, emptied."""
        taken, self.topics = self.topics, set()
        self.event.clear()
        return taken


#: What the socket module plugs in: compute the given kinds for a shoot and ring.
Feeder = Callable[[str, ShootWatch, tuple[str, ...]], Awaitable[None]]


class ChannelHub:
    """`subscribe(session)` → an `asyncio.Event`; `watch_shoot(...)` → a `ShootWatch`."""

    def __init__(self, dsn: str) -> None:
        self._dsn = listen_dsn(dsn)
        self._subs: dict[str, set[asyncio.Event]] = {}
        self._shoots: dict[str, set[ShootWatch]] = {}
        self._feeds: dict[str, asyncio.Task] = {}
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._idle_since: float | None = None
        self._elect = asyncio.Event()
        #: Plugged in by `routes/live_socket.py`; without it nobody feeds.
        self.feeder: Feeder | None = None
        #: Whether the `LISTEN` is up NOW — what a stream reports in its `hello`.
        self.listening = False
        self.rings = 0

    # --- the subscriber's side ---------------------------------------------------

    def subscribe(self, session_id: str) -> asyncio.Event:
        event = asyncio.Event()
        self._subs.setdefault(session_id, set()).add(event)
        self._idle_since = None
        self._ensure_running()
        return event

    def unsubscribe(self, session_id: str, event: asyncio.Event) -> None:
        held = self._subs.get(session_id)
        if held is not None:
            held.discard(event)
            if not held:
                self._subs.pop(session_id, None)
        self._maybe_idle()

    def watch_shoot(
        self, shoot_id: str, *, tenant_id: str, user_id: str, locale: str
    ) -> ShootWatch:
        watch = ShootWatch(shoot_id=shoot_id, tenant_id=tenant_id, user_id=user_id, locale=locale)
        self._shoots.setdefault(shoot_id, set()).add(watch)
        self._idle_since = None
        self._ensure_running()
        # A new shoot on this process competes for its feeder now, not in five seconds.
        self._elect.set()
        return watch

    def unwatch_shoot(self, watch: ShootWatch) -> None:
        held = self._shoots.get(watch.shoot_id)
        if held is not None:
            held.discard(watch)
            if not held:
                self._shoots.pop(watch.shoot_id, None)
                self._elect.set()
        self._maybe_idle()

    def watching(self) -> int:
        """How many sockets this process holds — the per-process cap reads it."""
        return sum(len(held) for held in self._shoots.values())

    def feeding(self, shoot_id: str) -> bool:
        task = self._feeds.get(shoot_id)
        return task is not None and not task.done()

    def _maybe_idle(self) -> None:
        if not self._subs and not self._shoots:
            self._idle_since = time.monotonic()

    def belongs_to_running_loop(self) -> bool:
        try:
            return self._loop is None or self._loop is asyncio.get_running_loop()
        except RuntimeError:
            return False

    # --- the bell ------------------------------------------------------------------

    def ring(self, session_id: str) -> None:
        self.rings += 1
        for event in self._subs.get(session_id, ()):
            event.set()

    def ring_shoot(self, raw: str) -> None:
        """A `shoot_live` payload, delivered to this process's sockets of that shoot."""
        parsed = live_socket.parse(raw)
        if parsed is None:
            log.warning("live_socket_unreadable_ring")
            return
        shoot_id, topic = parsed
        self.rings += 1
        for watch in tuple(self._shoots.get(shoot_id, ())):
            watch.ring(topic)

    def _ring_all(self) -> None:
        for held in self._subs.values():
            for event in held:
                event.set()
        for watches in self._shoots.values():
            for watch in watches:
                watch.ring(RESYNC)

    def _ensure_running(self) -> None:
        if self._task is None or self._task.done():
            self._loop = asyncio.get_running_loop()
            self._task = self._loop.create_task(self._run(), name="channel-hub")

    async def _run(self) -> None:
        import asyncpg

        # The task was started inside the first subscriber's request and copied its
        # log context: without this every line of the process-wide listener would
        # carry that one person's request id, tenant and user for its whole life.
        structlog.contextvars.clear_contextvars()
        while True:
            connection = None
            try:
                connection = await asyncpg.connect(self._dsn)
                await connection.add_listener(
                    NOTIFY_CHANNEL, lambda _conn, _pid, _channel, payload: self.ring(payload)
                )
                await connection.add_listener(
                    live_socket.NOTIFY_CHANNEL,
                    lambda _conn, _pid, _channel, payload: self.ring_shoot(payload),
                )
                self.listening = True
                log.info(
                    "channel_hub_listening", channels=[NOTIFY_CHANNEL, live_socket.NOTIFY_CHANNEL]
                )
                # Whatever rang while the connection was down was told to nobody.
                self._ring_all()
                probed = time.monotonic()
                while True:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            self._elect.wait(), timeout=live_socket.ELECT_EVERY_S
                        )
                    self._elect.clear()
                    if time.monotonic() - probed >= PROBE_S:
                        await asyncio.wait_for(connection.fetchval("SELECT 1"), timeout=PROBE_S)
                        probed = time.monotonic()
                    await self._elect_feeds(connection)
                    idle = self._idle_since
                    if (
                        not self._subs
                        and not self._shoots
                        and idle is not None
                        and time.monotonic() - idle > IDLE_CLOSE_S
                    ):
                        log.info("channel_hub_idle_closed")
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("channel_hub_lost", channel=NOTIFY_CHANNEL)
                self._ring_all()
                await asyncio.sleep(RECONNECT_S)
            finally:
                self.listening = False
                # The locks died with the connection: whoever feeds now is somebody else.
                await self._stop_feeds()
                if connection is not None:
                    with contextlib.suppress(Exception):
                        await connection.close()

    # --- the feeders --------------------------------------------------------------------

    async def _elect_feeds(self, connection) -> None:
        """Take the lock of every watched shoot nobody feeds here; let go of the rest."""
        for shoot_id in list(self._feeds):
            task = self._feeds[shoot_id]
            if shoot_id not in self._shoots:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
                self._feeds.pop(shoot_id, None)
                await connection.fetchval(
                    "SELECT pg_advisory_unlock($1)", live_socket.feed_lock_key(shoot_id)
                )
                log.info("live_feed_released", shoot_id=shoot_id)
            elif task.done():
                # A feeder that died keeps its lock: start it again on the same one.
                self._feeds[shoot_id] = self._start_feed(shoot_id)
        if self.feeder is None:
            return
        for shoot_id in list(self._shoots):
            if shoot_id in self._feeds:
                continue
            got = await connection.fetchval(
                "SELECT pg_try_advisory_lock($1)", live_socket.feed_lock_key(shoot_id)
            )
            if got:
                self._feeds[shoot_id] = self._start_feed(shoot_id)
                log.info("live_feed_taken", shoot_id=shoot_id)

    def _start_feed(self, shoot_id: str) -> asyncio.Task:
        loop = self._loop or asyncio.get_running_loop()
        return loop.create_task(self._feed(shoot_id), name=f"live-feed-{shoot_id}")

    async def _feed(self, shoot_id: str) -> None:
        """Compute `/traffic` every ten seconds and `/live` every 45, while watched here."""
        structlog.contextvars.clear_contextvars()
        due = {"traffic": 0.0, "live": 0.0}
        every = {"traffic": live_socket.TRAFFIC_EVERY_S, "live": live_socket.LIVE_EVERY_S}
        while True:
            held = self._shoots.get(shoot_id)
            if not held or self.feeder is None:
                return
            now = time.monotonic()
            kinds = tuple(k for k, at in due.items() if now >= at)
            for kind in kinds:
                due[kind] = now + every[kind]
            if kinds:
                # Any socket of this process speaks for the shoot: same tenant, and one
                # whose person has the switch on (the ticket said so a moment ago).
                watch = next(iter(held))
                try:
                    await self.feeder(shoot_id, watch, kinds)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("live_feed_failed", shoot_id=shoot_id, kinds=list(kinds))
            await asyncio.sleep(max(0.2, min(due.values()) - time.monotonic()))

    async def _stop_feeds(self) -> None:
        feeds, self._feeds = self._feeds, {}
        for task in feeds.values():
            task.cancel()
        for task in feeds.values():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await self._stop_feeds()
        self.listening = False
