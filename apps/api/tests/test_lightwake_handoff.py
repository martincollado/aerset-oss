# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Pensar ideas en Lightwake» (issue #615): the brief leaves by a code, not by the address.

What is asserted, each with TWO studios in front of it (with one alive every answer
looks correctly scoped):

1. The address carries ONLY the opaque code: no place, no date, no title.
2. The brief is an allow-list: free notes written into the shoot and the location
   first are absent from what Lightwake receives, so the assertion is about the
   absence from a body that COULD have carried them.
3. The row keeps the SHA-256 of the code, never the code.
4. Lightwake's server (no session of the studio) redeems it — through the definer, so
   from another studio's context too — and can read it again until it expires.
5. Expired and invented codes answer the SAME 404.
6. A project with no shoot sends its title and nothing else; both ids or none is a 422.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

SECRET = "NOTA-PRIVADA-DEL-ESTUDIO-615"


@pytest.fixture(autouse=True)
def lightwake_on(monkeypatch):
    """The button is off by default (LIGHTWAKE_URL empty); these tests turn it on."""
    from aerset_api.config import get_settings

    monkeypatch.setenv("LIGHTWAKE_URL", "https://studio.lightwake.test")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def handoff_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        table = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'lightwake_handoffs'"
                )
            )
        ).scalar_one()
    if not table:
        pytest.skip(
            "migration 0168 is not applied (lightwake_handoffs): run `alembic upgrade head`"
        )
    yield black_box_admin_engine


async def a_shoot(client, *, when: date) -> tuple[str, str]:
    project = (await client.post("/projects", json={"title": "Campaña de verano"})).json()
    location = (
        await client.post(
            "/locations",
            json={
                "name": "Faro de Cabo Mayor",
                "lat": 43.490123,
                "lon": -3.789456,
                "notes": SECRET,
            },
        )
    ).json()
    shoot = await client.post(
        "/shoots",
        json={
            "project_id": project["id"],
            "location_id": location["id"],
            "scheduled_date": when.isoformat(),
            "notes": SECRET,
            "start_time": "08:00:00",
            "end_time": "10:30:00",
        },
    )
    assert shoot.status_code == 201, shoot.text
    return project["id"], shoot.json()["id"]


async def redeem(client, url: str):
    code = url.split("c=")[1]
    return await client.get(f"/public/lightwake-brief/{code}")


async def test_the_address_carries_only_the_code_and_the_brief_only_what_is_allowed(
    handoff_schema, black_box_engine, black_box_studios
) -> None:
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    when = date.today() + timedelta(days=9)
    async with as_(black_box_engine, tenant, user) as client:
        _, shoot_id = await a_shoot(client, when=when)
        created = await client.post("/lightwake/handoffs", json={"shoot_id": shoot_id})
        assert created.status_code == 201, created.text
        url = created.json()["url"]
        for leak in ("Faro", "Campa", "43.49", "-3.78", when.isoformat()):
            assert leak not in url
        assert "?c=" in url and "/nuevo/brief" in url

        brief = (await redeem(client, url)).json()

    assert brief["source"] == "aerset"
    assert brief["title"] == "Campaña de verano"
    assert brief["date"] == when.isoformat()
    assert brief["place"] == {"name": "Faro de Cabo Mayor", "lat": 43.4901, "lon": -3.7895}
    assert brief["window"] == {"start": "08:00", "end": "10:30"}
    assert SECRET not in json.dumps(brief, ensure_ascii=False)
    assert brief["disclaimer"]


async def test_the_row_keeps_the_hash_and_another_studio_server_can_redeem_it_twice(
    handoff_schema, black_box_engine, black_box_studios
) -> None:
    t0, u0 = black_box_studios["tenants"][0], black_box_studios["users"][0]
    t1, u1 = black_box_studios["tenants"][1], black_box_studios["users"][1]
    async with as_(black_box_engine, t0, u0) as client:
        _, shoot_id = await a_shoot(client, when=date.today() + timedelta(days=3))
        url = (await client.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()["url"]
    code = url.split("c=")[1]

    async with handoff_schema.connect() as conn:
        stored = (
            (
                await conn.execute(
                    text("SELECT code_hash FROM lightwake_handoffs WHERE tenant_id = :t"), {"t": t0}
                )
            )
            .scalars()
            .all()
        )
    assert len(stored) == 1 and len(stored[0]) == 64 and code not in stored[0]

    async with as_(black_box_engine, t1, u1) as other:
        first = await redeem(other, url)
        again = await redeem(other, url)
    assert first.status_code == again.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    assert first.json() == again.json()


async def test_expired_and_invented_codes_answer_the_same_404(
    handoff_schema, black_box_engine, black_box_studios
) -> None:
    t0, u0 = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, t0, u0) as client:
        _, shoot_id = await a_shoot(client, when=date.today() + timedelta(days=3))
        url = (await client.post("/lightwake/handoffs", json={"shoot_id": shoot_id})).json()["url"]
        async with handoff_schema.begin() as conn:
            await conn.execute(
                text("UPDATE lightwake_handoffs SET expires_at = now() - interval '1 minute'")
            )
        expired = await redeem(client, url)
        invented = await client.get("/public/lightwake-brief/" + "x" * 43)
    assert expired.status_code == invented.status_code == 404
    assert set(expired.json()) == set(invented.json())


async def test_a_project_without_shoots_sends_its_title_only_and_the_ids_are_exclusive(
    handoff_schema, black_box_engine, black_box_studios
) -> None:
    t0, u0 = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, t0, u0) as client:
        project = (await client.post("/projects", json={"title": "Solo idea"})).json()
        created = await client.post("/lightwake/handoffs", json={"project_id": project["id"]})
        assert created.status_code == 201, created.text
        brief = (await redeem(client, created.json()["url"])).json()
        both = await client.post(
            "/lightwake/handoffs", json={"project_id": project["id"], "shoot_id": project["id"]}
        )
        none = await client.post("/lightwake/handoffs", json={})
    assert brief["title"] == "Solo idea"
    assert brief["place"] is None and brief["date"] is None and brief["drones"] == []
    assert both.status_code == none.status_code == 422


async def test_with_no_lightwake_address_there_is_no_button(
    handoff_schema, black_box_engine, black_box_studios, monkeypatch
) -> None:
    from aerset_api.config import get_settings

    monkeypatch.setenv("LIGHTWAKE_URL", "")
    get_settings.cache_clear()
    tenant, user = black_box_studios["tenants"][0], black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        assert (await client.get("/lightwake/status")).json() == {"enabled": False}
        _, shoot_id = await a_shoot(client, when=date.today() + timedelta(days=9))
        refused = await client.post("/lightwake/handoffs", json={"shoot_id": shoot_id})
        assert refused.status_code == 404
    monkeypatch.setenv("LIGHTWAKE_URL", "https://studio.lightwake.test")
    get_settings.cache_clear()
    async with as_(black_box_engine, tenant, user) as client:
        assert (await client.get("/lightwake/status")).json() == {"enabled": True}
