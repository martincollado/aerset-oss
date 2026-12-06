# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (pytest fixtures imported from test_equipment_create)
"""A shoot's connectivity: what it needs a network for, and what the pilot found (#305).

Phase 1 of the mobile-coverage study (#291). Same harness as
`test_equipment_create.py` — a real PostgreSQL under the APPLICATION role, the
whole ASGI stack, the BODY inspected — with its fixtures imported, not copied.
The project, the location and the shoot are written as the OWNER, directly: the
routes that create them are not the object here, and the location's own route
asks a third party for its conditions.

What is pinned:

- the three fields round-trip through `PUT /shoots/{id}/connectivity`, and the
  needs come back without repeats and in the vocabulary's order;
- the note is stripped, a blank one is `null`, and one past 500 characters is a
  422 that stores nothing;
- an unknown need or an unknown observation is a 422 — the route is the door and
  the CHECKs of 0145 the backstop, and both are exercised;
- the shoot's own PATCH (which replaces the whole resource) does NOT erase them,
  which is the whole reason they are not in `ShootIn`;
- the map travels centred on the shoot's point, with the source and its date,
  and opens the national view when the location has no coordinates;
- another studio's shoot is a 404, and the columns are invisible to it under RLS.

It needs a database: `scripts/ci_postgres.sh start && … migrate`, or the compose.
"""

import uuid
from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from test_equipment_create import APP_URL, admin, client, tenant  # noqa: F401

from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio

SANTANDER = (43.46230, -3.80440)


async def _a_shoot(admin, tenant, *, lat=SANTANDER[0], lon=SANTANDER[1]) -> str:
    async with admin.begin() as conn:
        project = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id,tenant_id,title,slug,status) "
                    "VALUES (uuidv7(),:t,'Cobertura',:slug,'IDEA') RETURNING id"
                ),
                {"t": tenant, "slug": f"cobertura-{uuid.uuid4().hex[:6]}"},
            )
        ).scalar_one()
        location = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id,tenant_id,name,lat,lon,environment) "
                    "VALUES (uuidv7(),:t,'Faro de Cabo Mayor',:lat,:lon,'RURAL') RETURNING id"
                ),
                {"t": tenant, "lat": lat, "lon": lon},
            )
        ).scalar_one()
        shoot = (
            await conn.execute(
                text(
                    "INSERT INTO shoots(id,tenant_id,project_id,location_id,scheduled_date,status) "
                    "VALUES (uuidv7(),:t,:p,:l,:d,'PLANNED') RETURNING id"
                ),
                {"t": tenant, "p": project, "l": location, "d": date(2026, 10, 2)},
            )
        ).scalar_one()
    return str(shoot)


@pytest_asyncio.fixture
async def shoot(admin, tenant):
    return await _a_shoot(admin, tenant)


def _listed(body: list[dict], shoot_id: str) -> dict:
    return next(s for s in body if s["id"] == shoot_id)


class TestANewShootSaysNothing:
    async def test_the_defaults_are_empty_and_the_map_is_centred(self, client, shoot):
        row = _listed((await client.get("/shoots")).json(), shoot)
        assert row["connectivity_needs"] == []
        assert row["mobile_coverage_observed"] is None
        assert row["mobile_coverage_note"] is None
        cmap = row["mobile_coverage_map"]
        assert cmap["centred"] is True
        assert [link["technology"] for link in cmap["links"]] == ["5G", "4G"]
        assert cmap["links"][0]["url"].endswith(
            "/page/5G#widget_683=center:-3.80440%2C43.46230%2C4326,scale:25000"
        )
        assert cmap["links"][1]["url"].endswith(
            "/page/4G#widget_756=center:-3.80440%2C43.46230%2C4326,scale:25000"
        )
        assert cmap["name"] == "Mapa de Servicios de Banda Ancha Móvil 2024"
        assert cmap["data_as_of"] == "2024-06-30"
        assert cmap["publisher"].startswith("Ministerio para la Transformación Digital")

    async def test_without_coordinates_the_links_open_the_national_view(
        self,
        client,
        admin,
        tenant,
    ):
        shoot_id = await _a_shoot(admin, tenant, lat=None, lon=None)
        cmap = _listed((await client.get("/shoots")).json(), shoot_id)["mobile_coverage_map"]
        assert cmap["centred"] is False
        assert all("#" not in link["url"] for link in cmap["links"])
        assert cmap["links"][0]["url"].endswith("/page/5G")


class TestThePutStoresTheThree:
    async def test_needs_are_folded_into_the_vocabularys_order(self, client, shoot):
        r = await client.put(
            f"/shoots/{shoot}/connectivity",
            json={"needs": ["telemetry", "network_rtk", "telemetry"]},
        )
        assert r.status_code == 200, r.text
        assert r.json()["connectivity_needs"] == ["network_rtk", "telemetry"]
        row = _listed((await client.get("/shoots")).json(), shoot)
        assert row["connectivity_needs"] == ["network_rtk", "telemetry"]

    async def test_the_note_is_stripped_and_the_observation_kept(self, client, shoot):
        body = (
            await client.put(
                f"/shoots/{shoot}/connectivity",
                json={
                    "needs": ["live_stream"],
                    "observed": "intermittent",
                    "note": "  4G de un operador a ratos junto al faro  ",
                },
            )
        ).json()
        assert body["mobile_coverage_observed"] == "intermittent"
        assert body["mobile_coverage_note"] == "4G de un operador a ratos junto al faro"

    async def test_a_blank_note_is_null_and_an_empty_put_clears_everything(
        self,
        client,
        shoot,
    ):
        await client.put(
            f"/shoots/{shoot}/connectivity",
            json={"needs": ["telemetry"], "observed": "absent", "note": "nada"},
        )
        body = (await client.put(f"/shoots/{shoot}/connectivity", json={"note": "   "})).json()
        assert body["connectivity_needs"] == []
        assert body["mobile_coverage_observed"] is None
        assert body["mobile_coverage_note"] is None


class TestTheDoorRefusesWhatThePaintCannotShow:
    @pytest.mark.parametrize(
        "payload",
        [
            {"needs": ["satellite"]},
            {"observed": "maybe"},
            {"note": "x" * 501},
        ],
    )
    async def test_a_422_and_nothing_is_stored(self, client, shoot, payload):
        await client.put(f"/shoots/{shoot}/connectivity", json={"needs": ["telemetry"]})
        r = await client.put(f"/shoots/{shoot}/connectivity", json=payload)
        assert r.status_code == 422, r.text
        row = _listed((await client.get("/shoots")).json(), shoot)
        assert row["connectivity_needs"] == ["telemetry"]

    async def test_a_note_of_exactly_500_characters_is_fine(self, client, shoot):
        r = await client.put(f"/shoots/{shoot}/connectivity", json={"note": "x" * 500})
        assert r.status_code == 200, r.text


class TestTheShootsOwnPatchDoesNotEraseThem:
    async def test_a_patch_of_the_shoot_keeps_the_connectivity(self, client, shoot):
        """`ShootIn` is replaced whole by its PATCH and every caller resends the
        fields it knows. A connectivity field inside it would be erased by the
        first caller that predates it — so it lives outside, and this proves it."""
        await client.put(
            f"/shoots/{shoot}/connectivity",
            json={"needs": ["network_rtk"], "observed": "present", "note": "bien"},
        )
        current = _listed((await client.get("/shoots")).json(), shoot)
        patch = {
            k: current[k]
            for k in (
                "project_id",
                "location_id",
                "scheduled_date",
                "is_night",
                "status",
                "notes",
                "start_time",
                "end_time",
                "max_height_m",
                "operation_type",
            )
        }
        r = await client.patch(f"/shoots/{shoot}", json={**patch, "notes": "otra cosa"})
        assert r.status_code == 200, r.text
        assert r.json()["connectivity_needs"] == ["network_rtk"]
        assert r.json()["mobile_coverage_observed"] == "present"
        assert r.json()["mobile_coverage_note"] == "bien"


class TestTheDatabaseIsTheBackstop:
    """The CHECKs of 0145, hit as the APPLICATION role with no route in front."""

    @pytest.mark.parametrize(
        ("column", "value"),
        [
            ("connectivity_needs", "ARRAY['satellite']::text[]"),
            ("connectivity_needs", "ARRAY[NULL]::text[]"),
            ("mobile_coverage_observed", "'maybe'"),
            ("mobile_coverage_note", "''"),
            ("mobile_coverage_note", "repeat('x', 501)"),
        ],
    )
    async def test_the_check_refuses(self, shoot, tenant, column, value):
        engine = build_engine(APP_URL)
        try:
            with pytest.raises(IntegrityError) as caught:
                async with engine.begin() as conn:
                    await conn.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant}
                    )
                    await conn.execute(
                        text(f"UPDATE shoots SET {column} = {value} WHERE id = :s"), {"s": shoot}
                    )
            assert "ck_shoots_" in str(caught.value)
        finally:
            await engine.dispose()


class TestAnotherStudioSeesNothing:
    async def test_the_put_on_a_foreign_shoot_is_a_404(self, client, admin):
        other = f"other-{uuid.uuid4().hex[:8]}"
        async with admin.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                {"id": other},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
                {"t": other},
            )
        try:
            foreign = await _a_shoot(admin, other)
            r = await client.put(f"/shoots/{foreign}/connectivity", json={"needs": ["telemetry"]})
            assert r.status_code == 404, r.text
            async with admin.begin() as conn:
                needs = (
                    await conn.execute(
                        text("SELECT connectivity_needs FROM shoots WHERE id = :s"),
                        {"s": foreign},
                    )
                ).scalar_one()
            assert needs == []
        finally:
            async with admin.begin() as conn:
                await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": other})

    async def test_under_rls_the_columns_of_another_studio_are_not_readable(
        self,
        shoot,
        tenant,
    ):
        engine = build_engine(APP_URL)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', 'nobody-at-all', true)")
                )
                seen = (
                    await conn.execute(
                        text("SELECT mobile_coverage_note FROM shoots WHERE id = :s"), {"s": shoot}
                    )
                ).all()
            assert seen == []
        finally:
            await engine.dispose()


class TestThePrivilegesAreTheTablesAndNoMore:
    async def test_app_writes_the_columns_and_the_agent_only_reads_them(self, admin):
        async with admin.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT r, c, "
                        "has_column_privilege(r, 'shoots', c, 'SELECT'), "
                        "has_column_privilege(r, 'shoots', c, 'UPDATE') "
                        "FROM unnest(ARRAY['aerset_app','aerset_agent']) r, "
                        "unnest(ARRAY['connectivity_needs','mobile_coverage_observed','mobile_coverage_note']) c"
                    )
                )
            ).all()
        for role, column, can_read, can_write in rows:
            assert can_read, (role, column)
            assert can_write is (role == "aerset_app"), (role, column, can_write)
