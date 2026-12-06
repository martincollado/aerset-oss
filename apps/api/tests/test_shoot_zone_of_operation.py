# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shoot inherits the AREAS of its location (wave 65c).

Until 0115 a location was a point and a shoot's page said three yes/no things
about it. Since #260 a location can be a zone of operation, and this is the half
that carries it to the shoot: `ShootDetailOut.zone_of_operation` and the block
the manual of flight prints under the location.

**The assessment is READ and never re-derived**, and that is what most of this
file measures: `routes/shoots.py` calls the same `_assess` that
`GET /v1/locations/{id}/assessment` serves, so the screen of the location and
the page of the shoot cannot answer differently about the same polygons. A
second query here would be a second answer, drifting apart with nothing to say
so.

Three properties:

- **the shoot's page names what its areas cross, with the coverage of each** —
  measured against a zone that covers a KNOWN half of the area, because a box
  around the world would answer `1.0` and look just as convincing;
- **the listing does NOT carry it**, because the crossing asks ENAIRE and twenty
  shoots would be twenty round trips for a block no list paints;
- **a provider that went dark leaves the shoot's own page working**, with the
  zone `null` — a 502 on the detail route would take away the crew, the
  paperwork and the checklist over a third party's bad minute, and «could not
  ask» must never be served as «nothing is published».

It skips —never silently passes— without the database or migration 0115.
"""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_api.routes import locations as route

pytestmark = pytest.mark.asyncio

#: Santander, the project's own development location.
HERE = (43.4623, -3.8099)

#: A square covering the WEST half of a circle centred on `HERE`. Transcribed
#: from `test_location_areas_route.py` on purpose: the two files have to be
#: measuring the same crossing, and a different polygon would make «half» a
#: coincidence of this file rather than a property of the geometry.
WEST_HALF = [[[-3.90, 43.40], [-3.8099, 43.40], [-3.8099, 43.52], [-3.90, 43.52], [-3.90, 43.40]]]

A_CTR = {
    "attributes": {
        "identifier": "ES-Z-0001",
        "name": "CTR SANTANDER",
        "extendedProperties": "REQ_AUTHORIZATION",
        "reasons": "AIR_TRAFFIC",
        "message": "Coordinación con la torre.",
        "lower": 0.0,
        "lowerReference": "AGL",
        "upper": 60.0,
        "upperReference": "AGL",
        "uom": "m",
        "name_authority": "ENAIRE",
        "updateDateTime": "2026-06-08T10:30:47",
    },
    "geometry": {"rings": WEST_HALF},
}


def _answers(features: list[dict] | None):
    """The ONE ArcGIS query the assessment makes. `None` is a service gone dark."""

    async def _query(client, url, params):
        return None if features is None else {"features": features}

    return _query


@pytest_asyncio.fixture
async def a_shoot(black_box_engine, black_box_admin_engine, black_box_studios):
    """A project, a location with a circle drawn on it, and a shoot on both."""
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'location_areas'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0115 is not applied: run `alembic upgrade head`")

    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    async with black_box_admin_engine.begin() as conn:
        project = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status) "
                    "VALUES (gen_random_uuid(), :t, 'Un rodaje de prueba', :s, 'ACTIVE') "
                    "RETURNING id"
                ),
                {"t": tenant, "s": f"rodaje-{uuid.uuid4().hex[:8]}"},
            )
        ).scalar_one()
        location = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                    "VALUES (gen_random_uuid(), :t, 'La Magdalena', 'RURAL', :lat, :lon) "
                    "RETURNING id"
                ),
                {"t": tenant, "lat": HERE[0], "lon": HERE[1]},
            )
        ).scalar_one()
        shoot = (
            await conn.execute(
                text(
                    "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                    "status) VALUES (gen_random_uuid(), :t, :p, :l, current_date + 7, 'PLANNED') "
                    "RETURNING id"
                ),
                {"t": tenant, "p": project, "l": location},
            )
        ).scalar_one()

    # The area is drawn through the route that owns that write, so the geometry
    # under test is the one the product stores and not one built by hand here.
    with patch.object(route, "arcgis_query", _answers([])):
        async with as_(black_box_engine, tenant, user) as http:
            drawn = await http.post(
                f"/locations/{location}/areas",
                json={
                    "name": "La campa",
                    "kind": "circle",
                    "centre_lat": HERE[0],
                    "centre_lon": HERE[1],
                    "radius_m": 500,
                },
            )
    assert drawn.status_code == 201, drawn.text

    yield {"tenant": tenant, "user": user, "location": str(location), "shoot": str(shoot)}

    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": shoot})
        await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": location})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project})


async def test_the_shoot_names_the_zones_its_AREA_crosses_with_their_coverage(
    black_box_engine, a_shoot
):
    """Half the circle is inside the zone, so the fraction has to say a half.

    And it is the shoot's own payload saying it: nothing on that page has to ask
    the location a second time, which is what keeps the two from disagreeing.
    """
    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            seen = await http.get(f"/shoots/{a_shoot['shoot']}")
    assert seen.status_code == 200, seen.text
    zone = seen.json()["zone_of_operation"]
    assert zone is not None
    assert zone["available"] is True
    assert [z["name"] for z in zone["zones"]] == ["CTR SANTANDER"]
    assert 0.45 <= zone["zones"][0]["coverage"] <= 0.55
    assert zone["zones"][0]["band"] == "partial"


async def test_the_shoot_reads_the_SAME_assessment_the_location_serves(black_box_engine, a_shoot):
    """The one property that makes this safe: ONE crossing, two readers.

    Compared field by field over the zones rather than by a count: a count would
    pass over two different answers that happened to have the same length, which
    is exactly the drift this exists to prevent.
    """
    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            of_the_shoot = (await http.get(f"/shoots/{a_shoot['shoot']}")).json()
            of_the_place = (await http.get(f"/locations/{a_shoot['location']}/assessment")).json()
    assert of_the_shoot["zone_of_operation"]["zones"] == of_the_place["zones"]
    assert of_the_shoot["zone_of_operation"]["worst_case"] == of_the_place["worst_case"]


async def test_the_LISTING_does_not_carry_it(black_box_engine, a_shoot):
    """Twenty shoots would be twenty round trips for a block no list paints.

    `null` on a listing means «not asked», and the screen must not read it as
    «nothing is published» — which is why the detail's own `available` exists.
    """
    with patch.object(route, "arcgis_query", _answers([A_CTR])):
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            listed = await http.get("/shoots")
    assert listed.status_code == 200, listed.text
    rows = [row for row in listed.json() if row["id"] == a_shoot["shoot"]]
    assert rows and rows[0]["zone_of_operation"] is None


async def test_a_provider_that_went_dark_leaves_the_page_WORKING(black_box_engine, a_shoot):
    """ENAIRE being down is not a reason to refuse a shoot's own page.

    The crew, the paperwork and the checklist are still served; what is missing
    is the zone, and the assessment says so with `available: false` instead of
    with an empty list that reads as «nothing is published».
    """
    with patch.object(route, "arcgis_query", _answers(None)):
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            seen = await http.get(f"/shoots/{a_shoot['shoot']}")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["location_name"] == "La Magdalena"
    zone = body["zone_of_operation"]
    assert zone is not None and zone["available"] is False
    assert zone["zones"] == []
