# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's key to its Lightwake space, end to end (issue #616, F5b).

Through the real ASGI stack as `aerset_app` against PostgreSQL; Lightwake itself is a
`MockTransport` that records what it was sent. Pinned:

1. Only administration connects, tests and removes (a member gets 403), and a member
   does not even learn that a connection exists.
2. The key is sealed: the database holds no plaintext, no response, list or log carries
   it, and a blob moved to another studio does not open.
3. Lightwake decides: a rejected key is a 422 and nothing is stored; a silent Lightwake
   stores nothing either.
4. With a connection the button's POST makes the project through the API (the key travels
   as a bearer header, the brief carries `external_ref` and `locale`, the address comes from
   the instance's configuration) and answers the project's address; with none it is the F5a
   form, unchanged.
5. Every way the API can fail falls back to the form — 401/403 marks the key invalid and it is
   not tried again, 410/429/5xx/timeouts are not verdicts on the key.
6. Another studio sees nothing of this one (RLS), and a Lightwake answer that tries to send the
   browser to another host is refused.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from datetime import date, timedelta

import httpx2
import pytest
import structlog.testing
from black_box import as_
from sqlalchemy import text

from aerset_domain.enums import MemberRole

KEY = "lws_a1b2c3d4_CANARY0123456789abcdefXYZ7"
WEB = "https://studio.lightwake.test"


@pytest.fixture(autouse=True)
def lightwake_on(monkeypatch):
    from aerset_api.config import get_settings

    monkeypatch.setenv("LIGHTWAKE_URL", WEB)
    monkeypatch.setenv("BYOK_KEK", base64.b64encode(os.urandom(32)).decode())
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


class Lightwake:
    """A fake Lightwake: answers by a script and remembers every request."""

    def __init__(self) -> None:
        self.calls: list[httpx2.Request] = []
        self.whoami = httpx2.Response(
            200,
            json={
                "workspace": "Estudio de Martín",
                "scopes": ["projects:create"],
                "prefix": "lws_a1b2c3d4",
                "quota": {"monthly": 30, "used": 6, "remaining": 24, "resets_at": "x"},
            },
        )
        self.create: httpx2.Response | Exception = httpx2.Response(
            201, json={"created": True, "project": {"id": "p", "slug": "faro"}, "path": "/p/faro"}
        )

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.calls.append(request)
        if request.url.path.endswith("/whoami"):
            return self.whoami
        if isinstance(self.create, Exception):
            raise self.create
        return self.create

    def posts(self) -> list[httpx2.Request]:
        return [c for c in self.calls if c.method == "POST"]


@pytest.fixture
def lightwake(monkeypatch):
    from aerset_api import lightwake_link

    fake = Lightwake()
    monkeypatch.setattr(
        lightwake_link,
        "_client",
        lambda: httpx2.AsyncClient(transport=httpx2.MockTransport(fake.handler)),
    )
    return fake


async def a_shoot(client) -> str:
    project = (await client.post("/projects", json={"title": "Campaña de verano"})).json()
    location = (
        await client.post(
            "/locations", json={"name": "Faro de Cabo Mayor", "lat": 43.49, "lon": -3.789}
        )
    ).json()
    shoot = await client.post(
        "/shoots",
        json={
            "project_id": project["id"],
            "location_id": location["id"],
            "scheduled_date": (date.today() + timedelta(days=9)).isoformat(),
        },
    )
    assert shoot.status_code == 201, shoot.text
    return shoot.json()["id"]


async def connect(client, key: str = KEY):
    return await client.put("/lightwake/connection", json={"key": key})


async def test_only_administration_manages_the_connection(
    black_box_engine, black_box_studios, lightwake
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user, role=MemberRole.MEMBER) as member:
        assert (await member.get("/lightwake/connection")).status_code == 403
        assert (await connect(member)).status_code == 403
        assert (await member.post("/lightwake/connection/test")).status_code == 403
        assert (await member.delete("/lightwake/connection")).status_code == 403
    assert lightwake.calls == []

    async with as_(black_box_engine, tenant, user, role=MemberRole.ADMIN) as admin:
        saved = await connect(admin)
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["connected"] and body["masked"] == "…XYZ7" and body["status"] == "valid"
        assert body["workspace"] == "Estudio de Martín"
        assert (body["quota_used"], body["quota_monthly"]) == (6, 30)
        assert KEY not in saved.text
        assert (await admin.get("/lightwake/connection")).json()["connected"] is True
        assert (await admin.delete("/lightwake/connection")).status_code == 204
        assert (await admin.delete("/lightwake/connection")).status_code == 204
        assert (await admin.get("/lightwake/connection")).json()["connected"] is False


async def test_the_key_is_sealed_and_never_travels_back_or_into_a_log(
    black_box_engine, black_box_admin_engine, black_box_studios, lightwake, caplog
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as logs:
        async with as_(black_box_engine, tenant, user) as admin:
            saved = await connect(admin)
            listed = await admin.get("/lightwake/connection")
            tested = await admin.post("/lightwake/connection/test")
    for response in (saved, listed, tested):
        assert KEY not in response.text and "CANARY" not in response.text
    assert "CANARY" not in json.dumps(logs, default=str) + caplog.text

    async with black_box_admin_engine.connect() as conn:
        blob = (
            await conn.execute(
                text("SELECT sealed FROM lightwake_connections WHERE tenant_id=:t"), {"t": tenant}
            )
        ).scalar_one()
    assert b"CANARY" not in bytes(blob)

    from aerset_api import ai_keys, lightwake_link
    from aerset_api.config import get_settings
    from aerset_domain import byok

    wrapper = ai_keys.wrapper_for(get_settings())
    assert (
        byok.open_sealed(
            bytes(blob), tenant_id=tenant, provider=lightwake_link.SEAL_NAME, wrapper=wrapper
        ).reveal()
        == KEY
    )
    with pytest.raises(byok.SealError):
        byok.open_sealed(
            bytes(blob),
            tenant_id="another-studio",
            provider=lightwake_link.SEAL_NAME,
            wrapper=wrapper,
        )
    with pytest.raises(byok.SealError):  # nor as an AI provider key
        byok.open_sealed(bytes(blob), tenant_id=tenant, provider="gemini", wrapper=wrapper)


async def test_lightwake_decides_and_a_bad_key_stores_nothing(
    black_box_engine, black_box_studios, lightwake
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        for junk in ("", "gemini-key", "lws_ short", "lws_" + "x" * 300):
            assert (await connect(admin, junk)).status_code == 422
        assert lightwake.calls == []
        lightwake.whoami = httpx2.Response(401, json={"detail": "invalid or revoked key"})
        refused = await connect(admin)
        assert refused.status_code == 422 and KEY not in refused.text
        lightwake.whoami = httpx2.Response(503)
        assert (await connect(admin)).status_code == 409
        assert (await admin.get("/lightwake/connection")).json()["connected"] is False


async def test_with_a_connection_the_button_makes_the_project_through_the_api(
    black_box_engine, black_box_studios, lightwake
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        shoot_id = await a_shoot(admin)
        await connect(admin)
    async with as_(black_box_engine, tenant, user, role=MemberRole.MEMBER) as member:
        out = (await member.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
        assert out["via"] == "api" and out["url"] == f"{WEB}/p/faro" and out["fallback"] is None
        (post,) = lightwake.posts()
        assert str(post.url) == f"{WEB}/api/v1/external/projects"
        assert post.headers["authorization"] == f"Bearer {KEY}"
        sent = json.loads(post.content)
        assert sent["source"] == "aerset" and sent["title"] == "Campaña de verano"
        assert sent["external_ref"] == shoot_id and sent["locale"] == "es"
        assert sent["place"]["name"] == "Faro de Cabo Mayor"

        # the same shoot twice sends the same reference: Lightwake answers the same project
        again = (await member.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
        assert again["via"] == "api"
        assert json.loads(lightwake.posts()[1].content)["external_ref"] == shoot_id


async def test_without_a_connection_it_is_the_f5a_form(
    black_box_engine, black_box_studios, lightwake
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        shoot_id = await a_shoot(admin)
        out = (await admin.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
    assert out["via"] == "form" and "/nuevo/brief?c=" in out["url"] and out["fallback"] is None
    assert lightwake.calls == []


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx2.Response(401), "rejected"),
        (httpx2.Response(403), "rejected"),
        (httpx2.Response(410), "gone"),
        (httpx2.Response(429), "busy"),
        (httpx2.Response(500), "unavailable"),
        (httpx2.Response(201, json={"path": "https://evil.test/x"}), "unavailable"),
        (httpx2.Response(201, json={"path": "//evil.test/x"}), "unavailable"),
        (httpx2.Response(201, json={"nope": 1}), "unavailable"),
        (httpx2.ConnectError("down"), "unavailable"),
        (httpx2.ReadTimeout("slow"), "unavailable"),
    ],
)
async def test_every_failure_of_the_api_falls_back_to_the_form(
    black_box_engine, black_box_studios, lightwake, answer, reason
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        shoot_id = await a_shoot(admin)
        await connect(admin)
        lightwake.create = answer
        out = (await admin.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
        assert out["via"] == "form" and out["fallback"] == reason
        assert "/nuevo/brief?c=" in out["url"]
        status = (await admin.get("/lightwake/connection")).json()["status"]
        assert status == ("invalid" if reason == "rejected" else "valid")
        if reason == "rejected":
            lightwake.create = httpx2.Response(201, json={"path": "/p/x"})
            before = len(lightwake.posts())
            second = (await admin.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
            assert second["via"] == "form" and len(lightwake.posts()) == before  # not tried again


async def test_testing_the_connection_marks_a_dead_key_and_keeps_one_that_is_only_silent(
    black_box_engine, black_box_studios, lightwake
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        assert (await admin.post("/lightwake/connection/test")).status_code == 404
        await connect(admin)
        lightwake.whoami = httpx2.Response(503)
        assert (await admin.post("/lightwake/connection/test")).json()["status"] == "valid"
        lightwake.whoami = httpx2.Response(403)
        assert (await admin.post("/lightwake/connection/test")).json()["status"] == "invalid"


async def test_another_studio_sees_nothing_of_this_connection(
    black_box_engine, black_box_studios, lightwake
) -> None:
    t0, u0 = black_box_studios["tenants"][0], black_box_studios["users"][0]
    t1, u1 = black_box_studios["tenants"][1], black_box_studios["users"][1]
    async with as_(black_box_engine, t0, u0) as mine:
        await connect(mine)
    async with as_(black_box_engine, t1, u1) as other:
        assert (await other.get("/lightwake/connection")).json()["connected"] is False
        shoot_id = await a_shoot(other)
        out = (await other.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()
        assert out["via"] == "form"
        assert (await other.delete("/lightwake/connection")).status_code == 204
    async with as_(black_box_engine, t0, u0) as mine:
        assert (await mine.get("/lightwake/connection")).json()["connected"] is True


async def test_no_lightwake_here_means_no_connection_routes(
    black_box_engine, black_box_studios, lightwake, monkeypatch
) -> None:
    from aerset_api.config import get_settings

    monkeypatch.setenv("LIGHTWAKE_URL", "")
    get_settings.cache_clear()
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as admin:
        assert (await admin.get("/lightwake/connection")).json()["enabled"] is False
        assert (await connect(admin)).status_code == 404
