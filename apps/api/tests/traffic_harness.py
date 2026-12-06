# SPDX-License-Identifier: AGPL-3.0-or-later
"""The visible-traffic layer's test harness: a studio with a shoot, and both networks faked.

Shared by `test_air_traffic_route.py` (adsb.lol, #296) and
`test_glider_traffic_route.py` (the Open Glider Network, #304), because the route
they drive is ONE: two copies of «a studio, a session, a shoot at this point» and
of «adsb.lol and OGN substituted at one name each» would be two claims about what
the route receives. **It is not named `test_…` on purpose**, so nothing collects it.

What is substituted and nothing else: `aerset_api.air_traffic._client` (adsb.lol)
and `aerset_api.glider_traffic._client` (the OGN gateway AND the DDB, told apart
by host). What runs for real: the route, the principal resolved from a session
row, the RLS context, the buckets in `rate_limit`, the usage rows and both caches.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import httpx2
from sqlalchemy import text

from aerset_api import air_traffic as adsb_door
from aerset_api import glider_traffic as ogn_door
from aerset_domain.rate_limits import (
    ADSB_LOL_PER_HOUR,
    ADSB_LOL_PER_MINUTE,
    OGN_PER_HOUR,
    OGN_PER_MINUTE,
    OGN_TRAFFIC_PER_TENANT,
    TRAFFIC_PER_TENANT,
)

FIXTURES = Path(__file__).parent / "fixtures"
ADSB_FIXTURE = FIXTURES / "adsblol" / "madrid_cell.json"
OGN_FIXTURES = FIXTURES / "ogn"
EMPTY_OGN = '<?xml version="1.0" encoding="UTF-8"?>\n<markers>\n</markers>\n'

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


class FakeAdsbLol:
    """Serves one body (or one status) and counts what LEAVES."""

    def __init__(self, *, body: bytes | None = None, status: int = 200, fail: bool = False):
        self.body = body if body is not None else ADSB_FIXTURE.read_bytes()
        self.status = status
        self.fail = fail
        self.urls: list[str] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.urls.append(str(request.url))
        if self.fail:
            raise httpx2.ConnectError("adsb.lol down")
        if self.status != 200:
            return httpx2.Response(self.status, content=b"Too Many Requests")
        return httpx2.Response(200, content=self.body, headers={"content-type": "application/json"})

    def client(self):
        transport = httpx2.MockTransport(self.handler)
        return lambda: httpx2.AsyncClient(transport=transport)


class FakeOgn:
    """The OGN gateway and the DDB behind one substituted client, told apart by host.

    `gateway` is the body of `lxml.php` (default: an empty `<markers>`), `ddb` the
    JSON of the DDB (default: the recorded `ddb.json`). Each side can fail on its
    own. What LEAVES is counted per side.
    """

    def __init__(
        self,
        *,
        gateway: str = EMPTY_OGN,
        gateway_status: int = 200,
        gateway_fail: bool = False,
        ddb: bytes | None = None,
        ddb_status: int = 200,
        ddb_fail: bool = False,
    ):
        self.gateway = gateway
        self.gateway_status = gateway_status
        self.gateway_fail = gateway_fail
        self.ddb = ddb if ddb is not None else (OGN_FIXTURES / "ddb.json").read_bytes()
        self.ddb_status = ddb_status
        self.ddb_fail = ddb_fail
        self.gateway_urls: list[str] = []
        self.ddb_urls: list[str] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "ddb.glidernet.org":
            self.ddb_urls.append(str(request.url))
            if self.ddb_fail:
                raise httpx2.ConnectError("ddb down")
            if self.ddb_status != 200:
                return httpx2.Response(self.ddb_status, content=b"error")
            return httpx2.Response(
                200, content=self.ddb, headers={"content-type": "application/json"}
            )
        self.gateway_urls.append(str(request.url))
        if self.gateway_fail:
            raise httpx2.ConnectError("gateway down")
        if self.gateway_status != 200:
            return httpx2.Response(self.gateway_status, content=b"error")
        return httpx2.Response(
            200, content=self.gateway.encode(), headers={"content-type": "text/xml"}
        )

    def client(self):
        transport = httpx2.MockTransport(self.handler)
        return lambda: httpx2.AsyncClient(transport=transport)


def ogn_fixture(name: str) -> str:
    return (OGN_FIXTURES / f"{name}.xml").read_text(encoding="utf-8")


def own_everything(monkeypatch) -> str:
    """Clean caches, and six buckets nobody else reads. Returns the tag to forget."""
    adsb_door.CACHE.clear()
    ogn_door.CACHE.clear()
    ogn_door.PRIVACY.clear()
    tag = uuid.uuid4().hex[:8]
    for module, name, limit, suffix in (
        (adsb_door, "TRAFFIC_PER_TENANT", TRAFFIC_PER_TENANT, "tenant:"),
        (adsb_door, "ADSB_LOL_PER_MINUTE", ADSB_LOL_PER_MINUTE, "min"),
        (adsb_door, "ADSB_LOL_PER_HOUR", ADSB_LOL_PER_HOUR, "hour"),
        (ogn_door, "OGN_TRAFFIC_PER_TENANT", OGN_TRAFFIC_PER_TENANT, "ogn-tenant:"),
        (ogn_door, "OGN_PER_MINUTE", OGN_PER_MINUTE, "ogn-min"),
        (ogn_door, "OGN_PER_HOUR", OGN_PER_HOUR, "ogn-hour"),
    ):
        monkeypatch.setattr(module, name, replace(limit, prefix=f"t{tag}:{suffix}"))
    return tag


def forget_caches() -> None:
    adsb_door.CACHE.clear()
    ogn_door.CACHE.clear()
    ogn_door.PRIVACY.clear()


async def studio(owner, *, lat: float | None, lon: float | None) -> dict[str, str]:
    """A studio with a member, a live session and a shoot at `(lat, lon)`."""
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-trf-{s}", "user": f"u-trf-{s}", "token": f"tok-trf-{s}"}
    d |= {k: str(uuid.uuid4()) for k in ("project", "location", "shoot")}
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        await conn.execute(
            text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
            {"id": d["user"], "email": f"{d['user']}@ejemplo.test"},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role) '
                "VALUES (:id, :org, :user, 'member')"
            ),
            {"id": f"m-{s}", "org": d["org"], "user": d["user"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "session" (id, "expiresAt", token, "userId", "activeOrganizationId") '
                "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
            ),
            {"id": f"s-{s}", "token": d["token"], "user": d["user"], "org": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO projects (id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Rodaje', :slug, 'ACTIVE')"
            ),
            {"id": d["project"], "t": d["org"], "slug": f"p-{s}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (:id, :t, 'Aeródromo', :lat, :lon, 'RURAL')"
            ),
            {"id": d["location"], "t": d["org"], "lat": lat, "lon": lon},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots (id, tenant_id, project_id, location_id, scheduled_date, status) "
                "VALUES (:id, :t, :p, :l, :when, 'PLANNED')"
            ),
            {
                "id": d["shoot"],
                "t": d["org"],
                "p": d["project"],
                "l": d["location"],
                "when": date.today() + timedelta(days=3),
            },
        )
    return d


async def forget(owner, d: dict[str, str], tag: str) -> None:
    """Retire what `studio` wrote, BY ID, and the buckets of this test's tag."""
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE 't' || :tag || ':%'"), {"tag": tag}
        )


def get(token: str, shoot: str):
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    with TestClient(app) as c:
        return c.get(f"/v1/shoots/{shoot}/traffic", headers={"Authorization": f"Bearer {token}"})


async def usage(owner, org: str, kind: str) -> list:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": org})
        return (
            await conn.execute(
                text(
                    "SELECT ref_id, cost_nanoeuros FROM usage_events "
                    "WHERE tenant_id = :t AND kind = :k"
                ),
                {"t": org, "k": kind},
            )
        ).all()


def age_cache(cache, seconds: float) -> None:
    """Move every entry of one door's cache `seconds` into the past, as a clock would."""
    for key, entry in list(cache._entries.items()):
        cache._entries[key] = replace(
            entry,
            fetched_at=entry.fetched_at - timedelta(seconds=seconds),
            stored_at=entry.stored_at - seconds,
        )


def source(body: dict, name: str) -> dict:
    """One network's status out of the answer's `sources`."""
    return next(s for s in body["sources"] if s["source"] == name)
