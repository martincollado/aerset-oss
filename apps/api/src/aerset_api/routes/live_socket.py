# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» in real time: ONE WebSocket per device watching a shoot (2026-10-02, ADR-059).

The owner (2026-10-02): «todo tiene que ser muchísimo más realtime, no sé si tenemos
websockets pero hay que usarlos. para saber que el rodaje empezó en el móvil desde el
ipad tuve que salir del rodaje y volver a entrar para verlo». Two routes:

- `POST /v1/shoots/{id}/live/socket` — a TICKET: a string signed by this API, worth
  one minute, naming the studio, the person, the shoot and the device. Through the
  ordinary `CurrentPrincipal` (the web's session through its BFF, the phone's device
  credential), so the socket inherits every check a request already has.
- `WS /v1/live/socket` — the socket. Its first frame is `{"type": "auth", "ticket":
  …}`; then the server sends a `hello` with the WHOLE state of the shoot (the open
  session, the checklist, the tower's log, the pre-flight videos, the last `/live`
  and `/traffic`, who is watching) and, from then on, every change as it happens.

## Who can (issue #186 audit)

**Any member of the studio whose ACCOUNT has «Rodando» switched on**, on every plan —
the frontier of `routes/live.py`: the same people who can read the live view and run
its session can watch it change. No money moves, no identity, no credential is
handed out beyond the one-minute ticket, which opens exactly one socket on exactly
the shoot it names. Revoking the switch, the membership or the device closes an open
socket within `live_socket.REVALIDATE_S`.

## How a change reaches a socket

Every write of «Rodando» rings `pg_notify("shoot_live", "<shoot>:<topic>")` in its
own transaction (`channel_hub.ring_shoot`, and the worker's reading of a clip). Each
API process holds one `LISTEN` (`ChannelHub`) and sets the event of every socket of
that shoot; the socket RE-READS what changed — through RLS, under its own tenant, in
its reader's language, with its reader's `by_me` — and pushes it. The payload names a
shoot and a topic; a socket of another studio is never subscribed to that shoot (its
ticket could not name it: minting one reads the shoot through RLS), so it receives
nothing, and even a forged ring would only make a socket re-read ITS OWN tenant.

## The external data: pushed by ONE feeder per shoot

The forecast, the NOTAM and the traffic are refreshed by the server (the owner, the
same day: «que lo haga el SERVIDOR y lo empuje por el mismo socket a todos los
suscritos del rodaje»). The process holding the shoot's advisory lock (`ChannelHub`)
calls `feed_shoot` every `TRAFFIC_EVERY_S` / `LIVE_EVERY_S`: it computes `/traffic`
and `/live` through THE SAME route functions a poller calls — so every cache, bucket
and counted call is the one that already existed — stores each answer per language in
`shoot_live_feed` and rings `traffic` / `live`. Nobody looking (no VISIBLE watcher)
and it computes nothing. The cost is written in the decision document: one
computation per shoot, whatever the number of devices.

## The clocks, and what a dropped socket costs

A `ping` every `HEARTBEAT_S` (a JSON frame, so it crosses every proxy as traffic) and
the presence row refreshed with it; a client silent for `CLIENT_SILENT_S` is closed;
a socket older than `MAX_LIFETIME_S` is closed with `RENEW` and reopened with a fresh
ticket. A client whose socket drops falls back to polling with backoff until the
socket is back (the owner's rule: WebSocket first, polling only while it is down) and
the next `hello` resyncs everything — nothing it missed is lost, because every
message here is a re-read of the tables.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from collections import deque
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_api.auth import CurrentPrincipal, Principal, set_tenant_context
from aerset_api.channel_hub import RESYNC, ChannelHub, ShootWatch, ring_session, ring_shoot
from aerset_api.community.context import set_user_context
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.live_mode import has_live_mode, require_live_mode
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.refusals import LiveSocketUnavailable, RateCapped
from aerset_api.routes import live as live_routes
from aerset_api.routes import live_channel as channel_routes
from aerset_api.routes import preflight_video as video_routes
from aerset_api.routes import traffic as traffic_routes
from aerset_domain import live_socket as ls
from aerset_domain import session_channel as channel
from aerset_domain import turn_token
from aerset_domain.enums import MemberRole
from aerset_domain.errors import NotFoundError
from aerset_domain.language import resolve
from aerset_domain.messages import refusal
from aerset_domain.observability import bind_principal
from aerset_domain.rate_limits import LIVE_SOCKET_TICKETS_PER_USER

router = APIRouter(prefix="/shoots", tags=["live"])
socket_router = APIRouter(prefix="/live", tags=["live"])
log = structlog.get_logger()


# --- the ticket -------------------------------------------------------------------------


class SocketTicketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Who is watching, as the client declares it (`live_socket.DEVICES`): what the
    #: presence line names. Cosmetic, never a frontier.
    device: Literal["web", "phone", "tablet"]


class SocketTicketOut(BaseModel):
    """What opens the socket: the ticket, where to present it and how long it lasts."""

    ticket: str
    #: The socket's path on THIS API's host (`/v1/live/socket`); the client knows
    #: the host (the phone its API base, the web its `PUBLIC_API_URL`).
    path: str = ls.PATH
    protocol: str = ls.PROTOCOL
    expires_in_s: int = ls.TICKET_TTL_S
    heartbeat_s: int = ls.HEARTBEAT_S


@router.post("/{shoot_id}/live/socket", response_model=SocketTicketOut)
async def socket_ticket(
    shoot_id: uuid.UUID,
    body: SocketTicketIn,
    response: Response,
    session: DbSession,
    principal: CurrentPrincipal,
) -> SocketTicketOut:
    """One minute to open ONE socket on THIS shoot, for this person and device."""
    await require_live_mode(session, principal)
    await live_routes._live_shoot(session, principal.tenant_id, shoot_id)
    response.headers["Cache-Control"] = "private, no-store"
    key = ls.ticket_key(get_settings().agent_turn_secret)
    if not key:
        raise LiveSocketUnavailable(
            refusal("live_socket.not_configured", principal.locale),
            code="live_socket.not_configured",
        )
    mark = await hit_limit(session, LIVE_SOCKET_TICKETS_PER_USER, principal.user_id)
    if mark.exceeded:
        note_excess(mark)
        raise RateCapped(
            refusal("rate.live_socket_tickets", principal.locale),
            code="rate.live_socket_tickets",
            retry_after=mark.reset_seconds,
            limit=LIVE_SOCKET_TICKETS_PER_USER.limit,
        )
    ticket = turn_token.mint(
        key,
        {
            "p": ls.TICKET_PURPOSE,
            "t": principal.tenant_id,
            "u": principal.user_id,
            "r": principal.role.value,
            "l": principal.locale,
            "s": str(shoot_id),
            "d": body.device,
            # The device credential the ticket was minted with, if any: revoking it
            # closes the socket at the next revalidation.
            "k": principal.extension_token_id or "",
        },
        ttl_s=ls.TICKET_TTL_S,
    )
    log.info("live_socket_ticket", shoot_id=str(shoot_id), device=body.device)
    return SocketTicketOut(ticket=ticket)


# --- what travels on the socket -----------------------------------------------------------


class WatcherOut(BaseModel):
    """Somebody with «Rodando» open on this shoot: who, from what, and whether it is me."""

    user_name: str | None
    #: `web` | `phone` | `tablet`, as the client declared it.
    device: str
    #: `pilot` | `observer` | `crew` — the person's role on this shoot.
    crew_role: str
    #: The same PERSON as the reader (on this device or another).
    me: bool
    #: This very socket.
    this_device: bool
    #: The screen is in front (a hidden tab still counts as watching).
    visible: bool
    since: datetime


class SessionPushOut(BaseModel):
    type: Literal["session"] = "session"
    #: The open session NOW, or `None`.
    session: live_routes.ShootSessionOut | None
    #: The session that was open a moment ago and has just ended (with its logbook
    #: proposal), or `None` — so a device that did not press «Terminar» still shows
    #: what the one that did shows.
    ended: live_routes.ShootSessionOut | None = None


class ChecklistPushOut(BaseModel):
    type: Literal["checklist"] = "checklist"
    checklist: live_routes.LiveChecklistOut


class TowerPushOut(BaseModel):
    """The tower's news since the last push (#372), in the shape of its own log."""

    type: Literal["tower"] = "tower"
    #: The OPEN session the tower follows; `None` = no session, the tower is closed.
    session_id: uuid.UUID | None
    open: bool
    #: `True`: these messages arrived while connected (play the notes, buzz the
    #: calls); `False`: history — shown, never played.
    live: bool
    messages: list[channel_routes.SessionMessageOut] = []
    transcripts: list[channel_routes.TranscriptOut] = []
    presence: list[channel_routes.PresenceOut] = []
    #: Whether a voice note sent NOW would be transcribed, and why not. Only on a
    #: page (a `hello` or a new session); `None` on a push of news.
    transcribes: bool | None = None
    transcription_reason: str | None = None


class VideosPushOut(BaseModel):
    type: Literal["videos"] = "videos"
    #: The session the clips belong to: the open one, or the one that just ended.
    session_id: uuid.UUID | None
    videos: list[video_routes.PreflightVideoOut]


class FeedPushOut(BaseModel):
    """A `/live` or `/traffic` answer the shoot's feeder stored, as the routes serve it."""

    type: Literal["live", "traffic"]
    #: `ShootLiveOut` / `ShootTrafficOut`, serialised by the feeder.
    body: dict[str, Any]
    generated_at: datetime


class PresencePushOut(BaseModel):
    type: Literal["presence"] = "presence"
    watchers: list[WatcherOut]


class HelloOut(BaseModel):
    """The first message of every connection: the WHOLE state of the shoot."""

    type: Literal["hello"] = "hello"
    protocol: str = ls.PROTOCOL
    connection_id: uuid.UUID
    shoot_id: uuid.UUID
    server_time: datetime
    heartbeat_s: int = ls.HEARTBEAT_S
    session: live_routes.ShootSessionOut | None
    ended: live_routes.ShootSessionOut | None = None
    checklist: live_routes.LiveChecklistOut
    tower: TowerPushOut
    videos: VideosPushOut
    #: The last stored `/live` and `/traffic`, when fresh; `None` = the feeder is
    #: about to push one.
    live: FeedPushOut | None = None
    traffic: FeedPushOut | None = None
    watchers: list[WatcherOut]


class PingOut(BaseModel):
    type: Literal["ping"] = "ping"
    server_time: datetime


class ByeOut(BaseModel):
    """Said before the server closes on purpose, with why."""

    type: Literal["bye"] = "bye"
    #: `renew` | `revoked` | `gone` | `shutdown` | `silent`.
    reason: str


# --- the seams (overridden by the tests) ---------------------------------------------------


def socket_factory(websocket: WebSocket) -> async_sessionmaker[AsyncSession]:
    """The factory a socket opens its SHORT sessions from (as the app role)."""
    return websocket.app.state.session_factory


def socket_hub(websocket: WebSocket) -> ChannelHub:
    """The process's one `LISTEN`, shared with the tower's streams, with its feeder."""
    hub: ChannelHub | None = getattr(websocket.app.state, "channel_hub", None)
    if hub is None or not hub.belongs_to_running_loop():
        hub = ChannelHub(get_settings().database_url)
        websocket.app.state.channel_hub = hub
    if hub.feeder is None:
        hub.feeder = feeder_for(websocket.app.state.session_factory)
    return hub


SocketFactory = Annotated[async_sessionmaker[AsyncSession], Depends(socket_factory)]
SocketHub = Annotated[ChannelHub, Depends(socket_hub)]


# --- the feeder ------------------------------------------------------------------------------


def feeder_for(factory: async_sessionmaker[AsyncSession]):
    """The hub's `Feeder`, bound to the app role's session factory."""

    async def feed(shoot_id: str, watch: ShootWatch, kinds: tuple[str, ...]) -> None:
        await feed_shoot(factory, shoot_id, watch, kinds)

    return feed


_FEED_UPSERT = (
    "INSERT INTO shoot_live_feed (tenant_id, shoot_id, kind, locale, body, generated_at) "
    "VALUES (:t, :s, :k, :l, CAST(:body AS jsonb), :at) "
    "ON CONFLICT (shoot_id, kind, locale) DO UPDATE "
    "SET body = EXCLUDED.body, generated_at = EXCLUDED.generated_at"
)


async def feed_shoot(
    factory: async_sessionmaker[AsyncSession], shoot_id: str, watch: ShootWatch, kinds
) -> dict[str, int]:
    """Compute `kinds` for a shoot in every language somebody watches it in, store, ring.

    The answers come from THE SAME functions the polling routes run, so each door's
    cache, bucket and counted call is the one that already existed: a feeder tick is
    one poller, not a new client of anybody. Nobody with the screen in front, and it
    computes nothing (a hidden tab must not cost the studio a traffic call).
    """
    started = time.monotonic()
    shoot = uuid.UUID(shoot_id)
    async with factory() as s:
        await set_tenant_context(s, watch.tenant_id)
        rows = (
            await s.execute(
                text(
                    "SELECT locale, bool_or(visible) AS visible FROM shoot_live_watchers "
                    "WHERE shoot_id = :s AND tenant_id = :t "
                    "AND seen_at > now() - make_interval(secs => :ttl) GROUP BY locale"
                ),
                {"s": shoot_id, "t": watch.tenant_id, "ttl": ls.WATCHER_TTL_S},
            )
        ).all()
        locales = sorted({r.locale for r in rows if r.visible})
        if not locales:
            return {"computed": 0}
        base = Principal(
            user_id=watch.user_id,
            email="",
            tenant_id=watch.tenant_id,
            role=MemberRole.MEMBER,
            locale=resolve(locales[0], where="live_socket.feed"),
        )
        computed = 0
        for locale in locales:
            principal = replace(base, locale=resolve(locale, where="live_socket.feed"))
            for kind in kinds:
                if kind == "live":
                    answer = await live_routes.shoot_live(shoot, Response(), s, principal)
                else:
                    answer = await traffic_routes.shoot_traffic(shoot, Response(), s, principal)
                await s.execute(
                    text(_FEED_UPSERT),
                    {
                        "t": watch.tenant_id,
                        "s": shoot_id,
                        "k": kind,
                        "l": locale,
                        "body": answer.model_dump_json(),
                        "at": datetime.now(UTC),
                    },
                )
                computed += 1
        for kind in kinds:
            await ring_shoot(s, shoot, kind)
        await s.commit()
    log.info(
        "live_feed_computed",
        shoot_id=shoot_id,
        kinds=list(kinds),
        locales=locales,
        ms=int((time.monotonic() - started) * 1000),
    )
    return {"computed": computed}


# --- one connection ------------------------------------------------------------------------


_WATCHERS_SQL = (
    "SELECT w.id, w.user_id, w.device, w.visible, w.connected_at, u.name, "
    "  (SELECT sc.role FROM crew_members cm JOIN shoot_crew sc "
    "     ON sc.crew_member_id = cm.id AND sc.tenant_id = cm.tenant_id "
    "   WHERE cm.tenant_id = w.tenant_id AND cm.user_id = w.user_id "
    "     AND sc.shoot_id = w.shoot_id LIMIT 1) AS role "
    'FROM shoot_live_watchers w LEFT JOIN "user" u ON u.id = w.user_id '
    "WHERE w.shoot_id = :s AND w.tenant_id = :t "
    "AND w.seen_at > now() - make_interval(secs => :ttl) "
    "ORDER BY w.connected_at, w.id"
)

_OPEN_SESSION_SQL = (
    "SELECT id, shoot_id, started_at, started_by, ended_at, ended_by FROM shoot_sessions "
    "WHERE shoot_id = :s AND tenant_id = :t AND ended_at IS NULL"
)


class Refused(Exception):
    """The socket must close with this code, before or after `hello`."""

    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


#: The sockets this process holds, so a shutdown can close them with `RESTART` and the
#: clients reconnect at once to another pod instead of waiting out a dead TCP.
OPEN: set[LiveConnection] = set()


async def close_all(*, wait_s: float = 2.0) -> int:
    """Lifespan shutdown: tell every socket to say `bye` and close with `RESTART`."""
    held = list(OPEN)
    for connection in held:
        connection.shutting_down = True
        if connection.watch is not None:
            connection.watch.event.set()
    waits = [asyncio.create_task(c.finished.wait()) for c in held]
    if waits:
        _done, pending = await asyncio.wait(waits, timeout=wait_s)
        for task in pending:
            task.cancel()
    return len(held)


class LiveConnection:
    """The state of ONE socket: who it is, what it has sent, and what it watches."""

    def __init__(
        self,
        websocket: WebSocket,
        factory: async_sessionmaker[AsyncSession],
        hub: ChannelHub,
        claims: dict[str, Any],
        auth: dict[str, Any],
    ) -> None:
        self.ws = websocket
        self.factory = factory
        self.hub = hub
        self.id = uuid.uuid4()
        self.shoot_id = uuid.UUID(str(claims["s"]))
        self.device = str(claims["d"])
        self.token_id = str(claims.get("k") or "") or None
        self.principal = Principal(
            user_id=str(claims["u"]),
            email="",
            tenant_id=str(claims["t"]),
            role=MemberRole(str(claims["r"])),
            locale=resolve(claims.get("l"), where="live_socket"),
        )
        self.watch: ShootWatch | None = None
        self.opened = time.monotonic()
        self.last_client = time.monotonic()
        self.revalidated = time.monotonic()
        self.pushes = 0
        self.gone = False
        self.shutting_down = False
        #: Set once the socket is closed and its presence row gone.
        self.finished = asyncio.Event()
        # Whether the screen is in front, as the client says in its `auth` (a tab
        # reopened in the background starts hidden and costs the feeder nothing).
        self.visible = auth.get("visible") is not False
        # What this socket has told its client, so a push says only what changed.
        self.session_id: uuid.UUID | None = _uuid_or_none(auth.get("session_id"))
        self.video_session_id: uuid.UUID | None = None
        self.tower_session: uuid.UUID | None = None
        self.tower_after: uuid.UUID | None = _uuid_or_none(auth.get("tower_after"))
        self.tower_since: datetime | None = None
        self.transcripts_since: datetime | None = None
        self.tower_sent: deque[str] = deque(maxlen=400)
        self.tower_sent_set: set[str] = set()
        self.transcripts: dict[str, str] = {}
        self.last_watchers: list[dict] | None = None
        self.last_tower_presence: list[dict] | None = None

    # --- the context every short session needs ---------------------------------------

    async def _context(self, s: AsyncSession) -> None:
        await set_tenant_context(s, self.principal.tenant_id)
        await set_user_context(s, self.principal.user_id)

    def _params(self, **extra: Any) -> dict[str, Any]:
        return {"s": str(self.shoot_id), "t": self.principal.tenant_id, **extra}

    # --- open / close ------------------------------------------------------------------

    async def still_allowed(self, s: AsyncSession) -> None:
        """The switch, the membership, the shoot and the device: or `Refused`."""
        if not await has_live_mode(s, self.principal.user_id):
            raise Refused(ls.Close.FORBIDDEN, "not_enabled")
        member = (
            await s.execute(
                text('SELECT 1 FROM "member" WHERE "userId" = :u AND "organizationId" = :t'),
                {"u": self.principal.user_id, "t": self.principal.tenant_id},
            )
        ).first()
        if member is None:
            raise Refused(ls.Close.FORBIDDEN, "not_a_member")
        shoot = (
            await s.execute(
                text("SELECT 1 FROM shoots WHERE id = :s AND tenant_id = :t"), self._params()
            )
        ).first()
        if shoot is None:
            raise Refused(ls.Close.NOT_FOUND, "shoot_gone")
        if self.token_id:
            alive = (
                await s.execute(
                    text(
                        "SELECT 1 FROM extension_tokens WHERE id = CAST(:k AS uuid) "
                        "AND tenant_id = :t AND revoked_at IS NULL"
                    ),
                    {"k": self.token_id, "t": self.principal.tenant_id},
                )
            ).first()
            if alive is None:
                raise Refused(ls.Close.FORBIDDEN, "device_revoked")

    async def open(self) -> None:
        if self.hub.watching() >= ls.MAX_SOCKETS_PER_PROCESS:
            raise Refused(ls.Close.TRY_LATER, "process_full")
        async with self.factory() as s:
            await self._context(s)
            await self.still_allowed(s)
            mine = (
                await s.execute(
                    text(
                        "SELECT count(*) FROM shoot_live_watchers WHERE user_id = :u "
                        "AND tenant_id = :t AND seen_at > now() - make_interval(secs => :ttl)"
                    ),
                    {
                        "u": self.principal.user_id,
                        "t": self.principal.tenant_id,
                        "ttl": ls.WATCHER_TTL_S,
                    },
                )
            ).scalar_one()
            if mine >= ls.MAX_SOCKETS_PER_USER:
                raise Refused(ls.Close.TOO_MANY, "too_many")
            # A row whose process died: gone now, so the presence line stops naming it.
            await s.execute(
                text(
                    "DELETE FROM shoot_live_watchers WHERE shoot_id = :s AND tenant_id = :t "
                    "AND seen_at <= now() - make_interval(secs => :ttl)"
                ),
                self._params(ttl=ls.WATCHER_TTL_S),
            )
            await self._insert_watcher(s)
            await ring_shoot(s, self.shoot_id, "presence")
            await s.commit()
        # Subscribed BEFORE the `hello` is read: whatever changes from here on rings
        # this socket, and whatever changed before is in the `hello`.
        self.watch = self.hub.watch_shoot(
            str(self.shoot_id),
            tenant_id=self.principal.tenant_id,
            user_id=self.principal.user_id,
            locale=self.principal.locale,
        )

    async def _insert_watcher(self, s: AsyncSession) -> None:
        await s.execute(
            text(
                "INSERT INTO shoot_live_watchers (id, tenant_id, shoot_id, user_id, device, "
                "locale, visible) VALUES (:id, :t, :s, :u, :d, :l, :v) "
                "ON CONFLICT (id) DO UPDATE SET seen_at = now()"
            ),
            self._params(
                id=str(self.id),
                u=self.principal.user_id,
                d=self.device,
                l=self.principal.locale,
                v=self.visible,
            ),
        )

    async def close(self) -> None:
        if self.watch is not None:
            self.hub.unwatch_shoot(self.watch)
            self.watch = None
        with contextlib.suppress(Exception):
            async with self.factory() as s:
                await self._context(s)
                await s.execute(
                    text("DELETE FROM shoot_live_watchers WHERE id = :id AND tenant_id = :t"),
                    {"id": str(self.id), "t": self.principal.tenant_id},
                )
                await ring_shoot(s, self.shoot_id, "presence")
                await s.commit()

    # --- the reads ---------------------------------------------------------------------

    async def _session_state(self, s: AsyncSession, shoot) -> SessionPushOut:
        row = (await s.execute(text(_OPEN_SESSION_SQL), self._params())).mappings().first()
        ended = None
        new_id = row["id"] if row else None
        if self.session_id is not None and self.session_id != new_id:
            with contextlib.suppress(NotFoundError):
                old = await live_routes._session_row(
                    s, self.principal.tenant_id, self.shoot_id, self.session_id
                )
                if old["ended_at"] is not None:
                    ended = await live_routes._session_out(s, self.principal, shoot, old)
        current = await live_routes._session_out(s, self.principal, shoot, row) if row else None
        self.session_id = new_id
        if new_id is not None:
            self.video_session_id = new_id
        elif ended is not None:
            self.video_session_id = ended.id
        return SessionPushOut(session=current, ended=ended)

    async def _tower_page(self, s: AsyncSession) -> TowerPushOut:
        """The tower of the open session as a PAGE: after the cursor (live) or the newest."""
        sid = self.session_id
        self.tower_session = sid
        self.tower_sent.clear()
        self.tower_sent_set.clear()
        self.transcripts.clear()
        now_db = (await s.execute(text("SELECT now()"))).scalar_one()
        self.tower_since = now_db
        self.transcripts_since = now_db
        if sid is None:
            return TowerPushOut(session_id=None, open=False, live=False)
        tenant, user = self.principal.tenant_id, self.principal.user_id
        params = {"s": str(sid), "t": tenant}
        rows: list = []
        live = False
        if self.tower_after is not None:
            rows = list(
                (
                    await s.execute(
                        text(
                            f"SELECT {channel_routes._MESSAGE_COLUMNS} {channel_routes._MESSAGE_FROM} "
                            "AND (m.created_at, m.id) > (SELECT created_at, id FROM "
                            "shoot_session_messages WHERE id = :after AND session_id = :s "
                            "AND tenant_id = :t) ORDER BY m.created_at, m.id LIMIT :n"
                        ),
                        {**params, "after": str(self.tower_after), "n": ls.TOWER_PAGE},
                    )
                )
                .mappings()
                .all()
            )
            known = (
                await s.execute(
                    text(
                        "SELECT 1 FROM shoot_session_messages WHERE id = :after "
                        "AND session_id = :s AND tenant_id = :t"
                    ),
                    {**params, "after": str(self.tower_after)},
                )
            ).first()
            live = known is not None
        if not live:
            rows = list(
                reversed(
                    (
                        await s.execute(
                            text(
                                f"SELECT {channel_routes._MESSAGE_COLUMNS} {channel_routes._MESSAGE_FROM} "
                                "ORDER BY m.created_at DESC, m.id DESC LIMIT :n"
                            ),
                            {**params, "n": ls.TOWER_PAGE},
                        )
                    )
                    .mappings()
                    .all()
                )
            )
        # The cursor is spent: a later page of THIS connection resumes from what it sent.
        self.tower_after = None
        now = datetime.now(UTC)
        for r in rows:
            self._mark_sent(str(r["id"]))
            if self.tower_since is None or r["created_at"] > self.tower_since:
                self.tower_since = r["created_at"]
        transcribes, reason = await channel_routes._transcription(s, tenant)
        presence = await channel_routes.presence_of(s, tenant, self.shoot_id, sid, user)
        self.last_tower_presence = [p.model_dump() for p in presence]
        open_row = await live_routes._session_row(s, tenant, self.shoot_id, sid)
        return TowerPushOut(
            session_id=sid,
            open=open_row["ended_at"] is None,
            live=live,
            messages=[
                channel_routes.message_out(r, user_id=user, locale=self.principal.locale, now=now)
                for r in rows
            ],
            presence=presence,
            transcribes=transcribes,
            transcription_reason=reason,
        )

    def _mark_sent(self, rid: str) -> None:
        if rid in self.tower_sent_set:
            return
        if len(self.tower_sent) == self.tower_sent.maxlen:
            self.tower_sent_set.discard(self.tower_sent[0])
        self.tower_sent.append(rid)
        self.tower_sent_set.add(rid)

    async def _tower_news(
        self, s: AsyncSession, *, presence_only: bool = False
    ) -> TowerPushOut | None:
        """What is new on the tower since the last push, or `None` when nothing is."""
        sid = self.session_id
        if sid != self.tower_session:
            return await self._tower_page(s)
        if sid is None:
            return None
        tenant, user = self.principal.tenant_id, self.principal.user_id
        messages: list = []
        transcripts: list = []
        if not presence_only:
            rows = (
                (
                    await s.execute(
                        text(
                            f"SELECT {channel_routes._MESSAGE_COLUMNS} {channel_routes._MESSAGE_FROM} "
                            "AND m.created_at > CAST(:since AS timestamptz) - make_interval(secs => :overlap) "
                            "ORDER BY m.created_at, m.id LIMIT 200"
                        ),
                        {
                            "s": str(sid),
                            "t": tenant,
                            "since": self.tower_since,
                            "overlap": channel.OVERLAP_S,
                        },
                    )
                )
                .mappings()
                .all()
            )
            done = (
                (
                    await s.execute(
                        text(
                            "SELECT id, transcript, transcript_status FROM shoot_session_messages "
                            "WHERE session_id = :s AND tenant_id = :t AND kind = 'voice' "
                            "AND transcribed_at > CAST(:since AS timestamptz) - make_interval(secs => :overlap)"
                        ),
                        {
                            "s": str(sid),
                            "t": tenant,
                            "since": self.transcripts_since,
                            "overlap": channel.OVERLAP_S,
                        },
                    )
                )
                .mappings()
                .all()
            )
            now_db = (await s.execute(text("SELECT now()"))).scalar_one()
            now = datetime.now(UTC)
            for r in rows:
                rid = str(r["id"])
                if rid in self.tower_sent_set:
                    continue
                self._mark_sent(rid)
                if self.tower_since is None or r["created_at"] > self.tower_since:
                    self.tower_since = r["created_at"]
                messages.append(
                    channel_routes.message_out(
                        r, user_id=user, locale=self.principal.locale, now=now
                    )
                )
            for d in done:
                did = str(d["id"])
                if self.transcripts.get(did) == d["transcript_status"]:
                    continue
                self.transcripts[did] = d["transcript_status"]
                transcripts.append(channel_routes.transcript_out(d))
            self.transcripts_since = max(
                self.transcripts_since or now_db, now_db - timedelta(seconds=1)
            )
        presence = await channel_routes.presence_of(s, tenant, self.shoot_id, sid, user)
        dumped = [p.model_dump() for p in presence]
        presence_changed = dumped != self.last_tower_presence
        self.last_tower_presence = dumped
        if not messages and not transcripts and not presence_changed:
            return None
        return TowerPushOut(
            session_id=sid,
            open=True,
            live=True,
            messages=messages,
            transcripts=transcripts,
            presence=presence,
        )

    async def _videos(self, s: AsyncSession) -> VideosPushOut:
        sid = self.video_session_id
        videos = (
            await video_routes.videos_out(s, self.principal, "v.session_id = :s", {"s": str(sid)})
            if sid is not None
            else []
        )
        return VideosPushOut(session_id=sid, videos=videos)

    async def _feed(self, s: AsyncSession, kind: str, *, fresh_s: int | None) -> FeedPushOut | None:
        row = (
            await s.execute(
                text(
                    "SELECT body, generated_at FROM shoot_live_feed WHERE shoot_id = :s "
                    "AND tenant_id = :t AND kind = :k AND locale = :l"
                ),
                self._params(k=kind, l=self.principal.locale),
            )
        ).first()
        if row is None:
            return None
        if fresh_s is not None and datetime.now(UTC) - row.generated_at > timedelta(
            seconds=fresh_s
        ):
            return None
        return FeedPushOut(type=kind, body=row.body, generated_at=row.generated_at)

    async def _checklist(self, s: AsyncSession) -> ChecklistPushOut:
        return ChecklistPushOut(
            checklist=await live_routes._checklist_out(s, self.principal, self.shoot_id)
        )

    async def _presence(self, s: AsyncSession) -> PresencePushOut:
        watchers = await self._watchers(s)
        self.last_watchers = [w.model_dump() for w in watchers]
        return PresencePushOut(watchers=watchers)

    async def _watchers(self, s: AsyncSession) -> list[WatcherOut]:
        rows = (
            (await s.execute(text(_WATCHERS_SQL), self._params(ttl=ls.WATCHER_TTL_S)))
            .mappings()
            .all()
        )
        return [
            WatcherOut(
                user_name=r["name"],
                device=r["device"],
                crew_role=channel.role_of(r["role"]),
                me=r["user_id"] == self.principal.user_id,
                this_device=str(r["id"]) == str(self.id),
                visible=r["visible"],
                since=r["connected_at"],
            )
            for r in rows
        ]

    # --- the messages --------------------------------------------------------------------

    async def hello(self) -> HelloOut:
        async with self.factory() as s:
            await self._context(s)
            shoot = await live_routes._live_shoot(s, self.principal.tenant_id, self.shoot_id)
            session = await self._session_state(s, shoot)
            checklist = await live_routes._checklist_out(s, self.principal, self.shoot_id)
            tower = await self._tower_page(s)
            videos = await self._videos(s)
            live = await self._feed(s, "live", fresh_s=ls.LIVE_FRESH_S)
            traffic = await self._feed(s, "traffic", fresh_s=ls.TRAFFIC_FRESH_S)
            watchers = await self._watchers(s)
            self.last_watchers = [w.model_dump() for w in watchers]
            await s.commit()
        return HelloOut(
            connection_id=self.id,
            shoot_id=self.shoot_id,
            server_time=datetime.now(UTC),
            session=session.session,
            ended=session.ended,
            checklist=checklist,
            tower=tower,
            videos=videos,
            live=live,
            traffic=traffic,
            watchers=watchers,
        )

    async def changes(self, topics: set[str]) -> list[BaseModel]:
        """The pushes for what rang, read in ONE short transaction."""
        out: list[BaseModel] = []
        async with self.factory() as s:
            await self._context(s)
            shoot = await live_routes._live_shoot(s, self.principal.tenant_id, self.shoot_id)
            before = self.session_id
            if "session" in topics:
                out.append(await self._session_state(s, shoot))
            moved = self.session_id != before
            if "checklist" in topics:
                out.append(await self._checklist(s))
            if "tower" in topics or moved:
                tower = await self._tower_news(s)
                if tower is not None:
                    out.append(tower)
            if "video" in topics or moved:
                out.append(await self._videos(s))
            for kind in ("live", "traffic"):
                if kind in topics:
                    feed = await self._feed(s, kind, fresh_s=None)
                    if feed is not None:
                        out.append(feed)
            if "presence" in topics:
                out.append(await self._presence(s))
            await s.commit()
        return out

    async def beat(self) -> list[BaseModel]:
        """The heartbeat's side effects: presence refreshed, rights re-read, drift caught."""
        out: list[BaseModel] = []
        async with self.factory() as s:
            await self._context(s)
            if time.monotonic() - self.revalidated >= ls.REVALIDATE_S:
                await self.still_allowed(s)
                self.revalidated = time.monotonic()
            beaten = (
                await s.execute(
                    text(
                        "UPDATE shoot_live_watchers SET seen_at = now() "
                        "WHERE id = :id AND tenant_id = :t RETURNING 1"
                    ),
                    {"id": str(self.id), "t": self.principal.tenant_id},
                )
            ).first()
            if beaten is None:
                # Somebody took this row for a dead one (a long stall): it is back.
                await self._insert_watcher(s)
                await ring_shoot(s, self.shoot_id, "presence")
            if self.session_id is not None:
                # The tower's presence too, so the phones still on the SSE stream of
                # #372 see this device in the channel (build 6 reads that table).
                joined = await channel_routes._mark_here(
                    s, self.principal.tenant_id, self.session_id, self.principal.user_id
                )
                if joined:
                    await ring_session(s, self.session_id)
            watchers = await self._watchers(s)
            dumped = [w.model_dump() for w in watchers]
            if dumped != self.last_watchers:
                self.last_watchers = dumped
                out.append(PresencePushOut(watchers=watchers))
            if self.session_id is not None and self.session_id == self.tower_session:
                tower = await self._tower_news(s, presence_only=True)
                if tower is not None:
                    out.append(tower)
            await s.commit()
        return out

    async def set_visible(self, visible: bool) -> None:
        if visible == self.visible:
            return
        self.visible = visible
        async with self.factory() as s:
            await self._context(s)
            await s.execute(
                text(
                    "UPDATE shoot_live_watchers SET visible = :v, seen_at = now() "
                    "WHERE id = :id AND tenant_id = :t"
                ),
                {"v": visible, "id": str(self.id), "t": self.principal.tenant_id},
            )
            await ring_shoot(s, self.shoot_id, "presence")
            await s.commit()
        if visible and self.watch is not None:
            # Back in front: the feeder may have been idle; whatever it stores now
            # rings, and a resync sends what is stored already.
            self.watch.ring(RESYNC)


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def open_ticket(raw: Any) -> dict[str, Any] | None:
    """The ticket's claims, or `None` — a malformed, expired or foreign string."""
    if not isinstance(raw, str):
        return None
    claims = turn_token.read(ls.ticket_key(get_settings().agent_turn_secret), raw)
    if claims is None or claims.get("p") != ls.TICKET_PURPOSE:
        return None
    if not all(claims.get(k) for k in ("t", "u", "r", "s", "d")):
        return None
    if claims["d"] not in ls.DEVICES or claims["r"] not in {m.value for m in MemberRole}:
        return None
    try:
        uuid.UUID(str(claims["s"]))
    except ValueError:
        return None
    return claims


async def _send_frame(ws: WebSocket, message: BaseModel) -> None:
    await ws.send_text(message.model_dump_json())


@socket_router.websocket("/socket")
async def live_socket(websocket: WebSocket, factory: SocketFactory, hub: SocketHub) -> None:
    """The socket of ONE device on ONE shoot. See the module's header."""
    # A socket is its own unit of work: nothing bound by whoever started this task
    # may follow it (the request log middleware does not touch a websocket scope).
    structlog.contextvars.clear_contextvars()
    await websocket.accept()
    connection: LiveConnection | None = None
    code, reason = ls.Close.NORMAL, "client"
    try:
        try:
            first = await asyncio.wait_for(websocket.receive_text(), timeout=ls.AUTH_TIMEOUT_S)
            auth = json.loads(first)
        except TimeoutError, ValueError:
            raise Refused(ls.Close.UNAUTHORIZED, "no_auth") from None
        if not isinstance(auth, dict) or auth.get("type") != "auth":
            raise Refused(ls.Close.UNAUTHORIZED, "no_auth")
        claims = open_ticket(auth.get("ticket"))
        if claims is None:
            raise Refused(ls.Close.UNAUTHORIZED, "bad_ticket")
        connection = LiveConnection(websocket, factory, hub, claims, auth)
        structlog.contextvars.bind_contextvars(connection_id=str(connection.id))
        bind_principal(
            tenant_id=connection.principal.tenant_id,
            user_id=connection.principal.user_id,
            role=connection.principal.role.value,
        )
        await connection.open()
        OPEN.add(connection)
        await _send_frame(websocket, await connection.hello())
        log.info(
            "live_socket_opened",
            shoot_id=str(connection.shoot_id),
            device=connection.device,
            sockets=hub.watching(),
            feeding=hub.feeding(str(connection.shoot_id)),
        )
        code, reason = await _serve(connection)
    except Refused as refused:
        code, reason = refused.code, refused.reason
    except NotFoundError:
        code, reason = ls.Close.NOT_FOUND, "shoot_gone"
    except WebSocketDisconnect:
        code, reason = ls.Close.GOING_AWAY, "client"
    except Exception:
        log.exception("live_socket_failed")
        code, reason = 1011, "error"
    finally:
        if connection is not None:
            OPEN.discard(connection)
            await connection.close()
            connection.finished.set()
            log.info(
                "live_socket_closed",
                shoot_id=str(connection.shoot_id),
                device=connection.device,
                code=int(code),
                reason=reason,
                seconds=int(time.monotonic() - connection.opened),
                pushes=connection.pushes,
            )
        elif code != ls.Close.NORMAL:
            log.info("live_socket_refused", code=int(code), reason=reason)
        if reason not in ("client",):
            with contextlib.suppress(Exception):
                if reason in ("renew", "revoked", "shutdown", "silent", "gone"):
                    await _send_frame(websocket, ByeOut(reason=reason))
                await websocket.close(code=int(code), reason=reason[:120])


async def _serve(c: LiveConnection) -> tuple[int, str]:
    """The socket's life after `hello`: rings, heartbeats and the client's frames."""
    assert c.watch is not None
    watch = c.watch
    receiver = asyncio.create_task(_receive(c))
    failures = 0
    next_beat = time.monotonic() + ls.HEARTBEAT_S
    try:
        while True:
            timeout = max(0.0, next_beat - time.monotonic())
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(watch.event.wait(), timeout=timeout)
            if c.gone:
                return ls.Close.GOING_AWAY, "client"
            if c.shutting_down:
                return ls.Close.RESTART, "shutdown"
            topics = watch.take()
            try:
                if RESYNC in topics:
                    await _send_frame(c.ws, await c.hello())
                    c.pushes += 1
                elif topics:
                    for message in await c.changes(topics):
                        await _send_frame(c.ws, message)
                        c.pushes += 1
                failures = 0
            except Refused:
                raise
            except NotFoundError:
                return ls.Close.NOT_FOUND, "shoot_gone"
            except WebSocketDisconnect:
                return ls.Close.GOING_AWAY, "client"
            except Exception:
                failures += 1
                log.exception("live_socket_push_failed", topics=sorted(topics), failures=failures)
                if failures >= 3:
                    return 1011, "error"
            now = time.monotonic()
            if now >= next_beat:
                next_beat = now + ls.HEARTBEAT_S
                if now - c.last_client > ls.CLIENT_SILENT_S:
                    return ls.Close.SILENT, "silent"
                if now - c.opened > ls.MAX_LIFETIME_S:
                    return ls.Close.RENEW, "renew"
                await _send_frame(c.ws, PingOut(server_time=datetime.now(UTC)))
                try:
                    for message in await c.beat():
                        await _send_frame(c.ws, message)
                        c.pushes += 1
                except Refused as refused:
                    log.info("live_socket_revoked", reason=refused.reason)
                    return refused.code, "revoked"
    finally:
        receiver.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await receiver


async def _receive(c: LiveConnection) -> None:
    """The client's frames. Never sends: the one task that sends is `_serve`."""
    try:
        while True:
            raw = await c.ws.receive_text()
            c.last_client = time.monotonic()
            try:
                frame = json.loads(raw)
            except ValueError:
                continue
            kind = frame.get("type") if isinstance(frame, dict) else None
            if kind == "sync" and c.watch is not None:
                c.watch.ring(RESYNC)
            elif kind == "visible":
                await c.set_visible(bool(frame.get("value", True)))
            # `pong` (and anything unknown) only proves the client is alive.
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("live_socket_receive_failed")
    finally:
        c.gone = True
        if c.watch is not None:
            c.watch.event.set()
