# SPDX-License-Identifier: AGPL-3.0-or-later
"""The map's own route — `GET /v1/public/spots/map` (issue #299).

The clustered maps stopped needing the 500-pin ceiling of `/public/spots`, which
was a DOM budget. This route answers every spot in the box up to `MAP_CEILING`,
in a COMPACT shape: the column names once, then rows of values.

What is pinned, in the order it would break:

  1. **The shape.** `columns` is `MAP_COLUMNS` in that order, every row has that
     many values, and coordinates come rounded to `MAP_DECIMALS`. The web reads by
     column name (`readMapAnswer`), and this is the other end of that cable.
  2. **`capped` is true ONLY past the ceiling**, and then the rows are the MOST
     RATED of the box — the order `/public/spots` truncates by. The ceiling is
     monkeypatched down to one: seeding 20,001 rows to prove a comparison would be
     a slow test of nothing more.
  3. **The refusals keep their keys** (`spot.bad_bbox`, `spot.zoom_in`).
  4. **The freshness is declared** (`Cache-Control: public, max-age=30`), the
     same the web proxy promises.

Through the ASGI stack with the `aerset_app` role, because this route sets the
RLS context to nobody on purpose, like `/public/spots`.
"""

from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_api.routes import spots as spots_route

pytestmark = pytest.mark.asyncio

BOX = {"north": 43.6, "south": 43.3, "east": -3.6, "west": -3.9}

#: Permissive AND proven: an unproven permissive row is degraded on the way out
#: (#221), and the 0086 `CHECK` refuses to store one anyway.
PROVEN = '{"covered": true, "zones_available": true, "protected_available": true}'


@pytest_asyncio.fixture
async def three_spots(wave70_owner, wave70_studio):
    """Three published spots in Santander's box with known ratings, torn down by id."""
    mark = uuid.uuid4().hex[:8]
    ids = []
    rows = [
        ("low", 43.4623456789, -3.8099123456, "libre", 1),
        ("top", 43.4723, -3.8099, "restringido", 9_999_999),
        ("mid", 43.4823, -3.8099, "urbano", 5),
    ]
    async with wave70_owner.begin() as conn:
        for name, lat, lon, verdict, rated in rows:
            ids.append(
                (
                    await conn.execute(
                        text(
                            "INSERT INTO spots(slug, name, lat, lon, difficulty, status, "
                            "created_by, classification, rating_count) "
                            "VALUES (:s, :n, :lat, :lon, :d, 'published', :u, "
                            "CAST(:c AS jsonb), :r) RETURNING id"
                        ),
                        {
                            "s": f"map-{name}-{mark}",
                            "n": f"Mapa {name}",
                            "lat": lat,
                            "lon": lon,
                            "d": verdict,
                            "u": wave70_studio["ana"],
                            "c": PROVEN,
                            "r": rated,
                        },
                    )
                ).scalar_one()
            )
    yield mark
    async with wave70_owner.begin() as conn:
        await conn.execute(text("DELETE FROM spots WHERE id = ANY(:ids)"), {"ids": ids})


def _ours(body: dict, mark: str) -> list[list]:
    """Only this run's rows: the map is public and the database is shared."""
    slug = body["columns"].index("slug")
    return [row for row in body["rows"] if row[slug].endswith(mark)]


class TestTheShape:
    async def test_columns_once_then_rows_of_values(self, wave70_app_engine, three_spots):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots/map", params=BOX)
        assert answer.status_code == 200
        body = answer.json()
        assert body["columns"] == list(spots_route.MAP_COLUMNS)
        assert body["columns"] == ["slug", "name", "lon", "lat", "verdict"]
        assert all(len(row) == len(body["columns"]) for row in body["rows"])
        ours = {row[0]: row for row in _ours(body, three_spots)}
        assert set(ours) == {f"map-{n}-{three_spots}" for n in ("low", "top", "mid")}
        low = ours[f"map-low-{three_spots}"]
        assert low[1] == "Mapa low"
        # Rounded to MAP_DECIMALS (~1 m), lon before lat as the column says.
        assert low[2] == pytest.approx(-3.80991, abs=1e-9)
        assert low[3] == pytest.approx(43.46235, abs=1e-9)
        assert low[4] == "libre"
        assert body["count"] == len(body["rows"])
        assert body["ceiling"] == spots_route.MAP_CEILING
        assert body["capped"] is False

    async def test_no_field_the_card_owns_travels(self, wave70_app_engine, three_spots):
        """Verification, rating and the rest come with the card fetch. A map
        answer that grew them back would be the 10.7 MB shape again."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (await client.get("/public/spots/map", params=BOX)).json()
        assert set(body) == {"columns", "rows", "count", "ceiling", "capped"}
        for leaked in ("id", "verification", "rating_avg", "rating_count", "distance_km"):
            assert leaked not in body["columns"]

    async def test_the_freshness_is_declared(self, wave70_app_engine, three_spots):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots/map", params=BOX)
        assert answer.headers["cache-control"] == "public, max-age=30"

    async def test_the_filter_still_applies(self, wave70_app_engine, three_spots):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (
                await client.get("/public/spots/map", params=BOX | {"difficulty": "urbano"})
            ).json()
        assert [row[0] for row in _ours(body, three_spots)] == [f"map-mid-{three_spots}"]


class TestTheCeiling:
    async def test_under_the_ceiling_it_is_not_capped(self, wave70_app_engine, three_spots):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (await client.get("/public/spots/map", params=BOX)).json()
        assert body["capped"] is False
        assert len(_ours(body, three_spots)) == 3

    async def test_past_the_ceiling_it_says_so_and_keeps_the_most_rated(
        self, wave70_app_engine, three_spots, monkeypatch
    ):
        monkeypatch.setattr(spots_route, "MAP_CEILING", 1)
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (await client.get("/public/spots/map", params=BOX)).json()
        assert body["capped"] is True
        assert body["ceiling"] == 1
        assert body["count"] == 1
        # 9,999,999 ratings: the most rated row of any box on this database.
        assert body["rows"][0][0] == f"map-top-{three_spots}"

    async def test_exactly_at_the_ceiling_is_NOT_capped(
        self, wave70_app_engine, three_spots, monkeypatch
    ):
        """The old `>= 500` read «exactly 500» as «more than 500». Here capped
        means the box held MORE than the ceiling, asked with `LIMIT ceiling + 1`."""
        async with as_(wave70_app_engine, "unused", "unused") as client:
            full = (await client.get("/public/spots/map", params=BOX)).json()
        monkeypatch.setattr(spots_route, "MAP_CEILING", full["count"])
        async with as_(wave70_app_engine, "unused", "unused") as client:
            body = (await client.get("/public/spots/map", params=BOX)).json()
        assert body["count"] == full["count"]
        assert body["capped"] is False


class TestTheRefusals:
    async def test_an_upside_down_box(self, wave70_app_engine):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots/map", params=BOX | {"north": 43.2})
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.bad_bbox"

    async def test_a_box_wider_than_the_country_view(self, wave70_app_engine):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get(
                "/public/spots/map", params={"north": 44, "south": 10, "east": 4, "west": -9}
            )
        assert answer.status_code == 422
        assert answer.json()["code"] == "spot.zoom_in"

    async def test_no_box_is_a_422(self, wave70_app_engine):
        async with as_(wave70_app_engine, "unused", "unused") as client:
            answer = await client.get("/public/spots/map")
        assert answer.status_code == 422


async def test_the_old_route_keeps_its_500_for_its_other_readers() -> None:
    """The phone and its OpenAPI client read `/public/spots` as objects capped at
    500. This change did not touch that contract; it added a door beside it."""
    assert spots_route.MAX_PINS == 500
    assert spots_route.MAP_CEILING > spots_route.MAX_PINS
