# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the shoot's location IS — `ShootDetailOut.location_lat` / `.location_lon`.

Wave **70**. The shoot payload carried `location_id` and `location_name` and no
coordinates, so the phone's «hoy» could not put the day's shoots on a map without
one request per row to find out where each one was.

## The three things that make this different from `zone_of_operation`

  1. **It travels on the LISTING too.** `SHOOT_LOAD` already eager-loads
     `Shoot.location` for the name, so this costs no query on either route —
     unlike the zone assessment, which calls ENAIRE and is detail-only because
     twenty shoots would be twenty round trips for a block no list paints.
  2. **`None` is ORDINARY and is not a broken row.** The FK is NOT NULL so a shoot
     always has a location; its `lat`/`lon` are nullable, and a location recorded
     by name and never pinned is a legitimate state of this product. A client
     skips the pin — it never draws it at zero, which is a real place in the Gulf
     of Guinea.
  3. **Two scalars and not a pair object**, named exactly as `LocationOut.lat`/
     `lon` have been named since 0001: a second spelling of a coordinate is how
     two screens come to disagree about which is which.

Through the real ASGI stack with the `aerset_app` role.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

pytestmark = pytest.mark.asyncio

PINNED = (43.4623, -3.8099)


@pytest_asyncio.fixture
async def two_shoots(wave70_owner, wave70_studio):
    """One shoot at a pinned location and one at a location recorded by name."""
    mark = uuid.uuid4().hex[:8]
    tenant = wave70_studio["tenant"]
    async with wave70_owner.begin() as conn:
        project = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status) "
                    "VALUES (uuidv7(), :t, 'Proyecto w70', :s, 'PREPRO') RETURNING id"
                ),
                {"t": tenant, "s": f"w70-proj-{mark}"},
            )
        ).scalar_one()
        pinned = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, lat, lon, environment) "
                    "VALUES (uuidv7(), :t, 'Cabo Mayor', :lat, :lon, 'RURAL') RETURNING id"
                ),
                {"t": tenant, "lat": PINNED[0], "lon": PINNED[1]},
            )
        ).scalar_one()
        unpinned = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, environment) "
                    "VALUES (uuidv7(), :t, 'El almacén de siempre', 'URBAN') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        shoots = {}
        for name, location in (("pinned", pinned), ("unpinned", unpinned)):
            shoots[name] = (
                await conn.execute(
                    text(
                        "INSERT INTO shoots(id, tenant_id, project_id, location_id, "
                        "scheduled_date, status) "
                        "VALUES (uuidv7(), :t, :p, :l, :d, 'PLANNED') RETURNING id"
                    ),
                    {
                        "t": tenant,
                        "p": project,
                        "l": location,
                        "d": date.today() + timedelta(days=3),
                    },
                )
            ).scalar_one()
    yield {"shoots": shoots, "project": project, "locations": [pinned, unpinned]}
    async with wave70_owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM shoots WHERE id = ANY(:ids)"), {"ids": list(shoots.values())}
        )
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project})
        await conn.execute(
            text("DELETE FROM locations WHERE id = ANY(:ids)"), {"ids": [pinned, unpinned]}
        )


async def _shoots(app_engine, studio) -> dict[str, dict]:
    async with as_(app_engine, studio["tenant"], studio["ana"]) as client:
        answer = await client.get("/shoots")
    assert answer.status_code == 200
    return {row["id"]: row for row in answer.json()}


class TestTheCoordinatesTravel:
    async def test_the_LISTING_carries_them(self, wave70_app_engine, wave70_studio, two_shoots):
        """The listing and not only the detail, which is the whole point: the
        phone's «hoy» is a list."""
        rows = await _shoots(wave70_app_engine, wave70_studio)
        pinned = rows[str(two_shoots["shoots"]["pinned"])]
        assert pinned["location_lat"] == pytest.approx(PINNED[0])
        assert pinned["location_lon"] == pytest.approx(PINNED[1])

    async def test_the_DETAIL_carries_the_same_two(
        self, wave70_app_engine, wave70_studio, two_shoots
    ):
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            body = (await client.get(f"/shoots/{two_shoots['shoots']['pinned']}")).json()
        assert body["location_lat"] == pytest.approx(PINNED[0])
        assert body["location_lon"] == pytest.approx(PINNED[1])
        # And the name is still there beside them: this adds, it does not replace.
        assert body["location_name"] == "Cabo Mayor"

    async def test_a_location_nobody_pinned_answers_null_and_not_zero(
        self, wave70_app_engine, wave70_studio, two_shoots
    ):
        """The ordinary case, and the one a client must not draw.

        Zero is a real place — the Gulf of Guinea — so a payload that folded an
        unpinned location to `0.0` would put a pin in the Atlantic on the map of
        somebody's week, with nothing on screen to say it was made up.
        """
        rows = await _shoots(wave70_app_engine, wave70_studio)
        unpinned = rows[str(two_shoots["shoots"]["unpinned"])]
        assert unpinned["location_lat"] is None
        assert unpinned["location_lon"] is None
        # The shoot still HAS a location: the FK is NOT NULL. What is missing is
        # its coordinates, and the name is what the screen falls back to.
        assert unpinned["location_name"] == "El almacén de siempre"

    async def test_they_cost_no_extra_query(self, wave70_app_engine, wave70_studio, two_shoots):
        """`SHOOT_LOAD` already eager-loads the location, so `_detail` reads it out
        of memory. Measured by asking the listing for TWO shoots and counting the
        statements the engine issued: an N+1 would grow with the rows.
        """
        seen: list[str] = []

        from sqlalchemy import event

        sync_engine = wave70_app_engine.sync_engine

        def record(conn, cursor, statement, parameters, context, executemany):
            seen.append(statement)

        event.listen(sync_engine, "before_cursor_execute", record)
        try:
            rows = await _shoots(wave70_app_engine, wave70_studio)
        finally:
            event.remove(sync_engine, "before_cursor_execute", record)

        assert len(rows) >= 2
        selects_on_locations = [s for s in seen if "FROM locations" in s]
        # ONE `selectinload` for the whole page, never one per shoot.
        assert len(selects_on_locations) <= 1, (
            f"the listing issued {len(selects_on_locations)} queries against "
            "`locations`. `SHOOT_LOAD` used to load it once for the whole page; if "
            "that eager load moved, these two fields stopped being free."
        )
