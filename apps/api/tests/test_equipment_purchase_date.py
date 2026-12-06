# SPDX-License-Identifier: AGPL-3.0-or-later
"""The purchase date of a piece of kit: written, read, cleared and never tomorrow (#276).

Same harness as `test_equipment_create.py` and for the same three reasons written
at the top of that file: a real PostgreSQL under the APPLICATION role, the whole
ASGI stack, and the BODY inspected rather than the status code. Its fixtures are
imported rather than copied, so a change to how a tenant is born there is a
change here too.

What is pinned:

- a date sent on creation comes back, and comes back the same from the GET;
- the edit path writes it too — `update_equipment` walks `model_dump()`, so this
  is really asserting that the field is on `EquipmentBase` and not only on the
  way out;
- `null` is a value: it clears a date that was there (the PATCH is a full
  replacement, like every other field of this form);
- a date after today is a 422 with its key, on BOTH write paths, and nothing is
  stored.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

from datetime import date, datetime, timedelta

import pytest
from test_equipment_create import NEW_EQUIPMENT, admin, client, tenant  # noqa: F401

from aerset_api.routes.equipment import MADRID

pytestmark = pytest.mark.asyncio

BOUGHT = date(2024, 3, 12)


def _tomorrow() -> date:
    """Tomorrow in the zone the route reads «today» in, so the test cannot pass
    or fail by an hour around midnight."""
    return datetime.now(MADRID).date() + timedelta(days=1)


class TestThePurchaseDateIsStored:
    async def test_creating_with_a_date_answers_it_and_the_read_agrees(self, client):  # noqa: F811
        r = await client.post(
            "/equipment", json={**NEW_EQUIPMENT, "purchased_on": BOUGHT.isoformat()}
        )
        assert r.status_code == 201, r.text
        created = r.json()
        assert created["purchased_on"] == "2024-03-12"
        read = (await client.get(f"/equipment/{created['id']}")).json()
        assert read["purchased_on"] == "2024-03-12"
        listed = (await client.get("/equipment")).json()
        assert [e["purchased_on"] for e in listed if e["id"] == created["id"]] == ["2024-03-12"]

    async def test_creating_without_one_stores_null_and_not_today(self, client):  # noqa: F811
        """`None` is «not recorded». A default of today would be a date its owner
        never gave — the reason the migration does not backfill either."""
        created = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        assert created["purchased_on"] is None

    async def test_today_is_accepted(self, client):  # noqa: F811
        """The edge of the rule belongs to the person: bought this morning is fine."""
        today = datetime.now(MADRID).date()
        r = await client.post(
            "/equipment", json={**NEW_EQUIPMENT, "purchased_on": today.isoformat()}
        )
        assert r.status_code == 201, r.text
        assert r.json()["purchased_on"] == today.isoformat()


class TestTheEditPathWritesItToo:
    async def test_a_patch_sets_it(self, client):  # noqa: F811
        created = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        r = await client.patch(
            f"/equipment/{created['id']}",
            json={**NEW_EQUIPMENT, "purchased_on": BOUGHT.isoformat()},
        )
        assert r.status_code == 200, r.text
        assert r.json()["purchased_on"] == "2024-03-12"
        read = (await client.get(f"/equipment/{created['id']}")).json()
        assert read["purchased_on"] == "2024-03-12"

    async def test_a_patch_changes_it(self, client):  # noqa: F811
        created = (
            await client.post("/equipment", json={**NEW_EQUIPMENT, "purchased_on": "2023-01-05"})
        ).json()
        body = (
            await client.patch(
                f"/equipment/{created['id']}",
                json={**NEW_EQUIPMENT, "purchased_on": BOUGHT.isoformat()},
            )
        ).json()
        assert body["purchased_on"] == "2024-03-12"

    async def test_null_clears_it(self, client):  # noqa: F811
        created = (
            await client.post("/equipment", json={**NEW_EQUIPMENT, "purchased_on": "2023-01-05"})
        ).json()
        r = await client.patch(
            f"/equipment/{created['id']}", json={**NEW_EQUIPMENT, "purchased_on": None}
        )
        assert r.status_code == 200, r.text
        assert r.json()["purchased_on"] is None
        read = (await client.get(f"/equipment/{created['id']}")).json()
        assert read["purchased_on"] is None


class TestADayThatHasNotHappenedIsRefused:
    async def test_creating_with_tomorrow_is_a_coded_422_and_stores_nothing(self, client):  # noqa: F811
        before = len((await client.get("/equipment")).json())
        r = await client.post(
            "/equipment", json={**NEW_EQUIPMENT, "purchased_on": _tomorrow().isoformat()}
        )
        assert r.status_code == 422, r.text
        assert r.json()["code"] == "equipment.purchased_in_the_future"
        assert "fecha de compra" in r.json()["detail"]
        assert len((await client.get("/equipment")).json()) == before

    async def test_editing_to_tomorrow_is_refused_and_keeps_the_old_date(self, client):  # noqa: F811
        created = (
            await client.post("/equipment", json={**NEW_EQUIPMENT, "purchased_on": "2023-01-05"})
        ).json()
        r = await client.patch(
            f"/equipment/{created['id']}",
            json={**NEW_EQUIPMENT, "purchased_on": _tomorrow().isoformat()},
        )
        assert r.status_code == 422, r.text
        assert r.json()["code"] == "equipment.purchased_in_the_future"
        read = (await client.get(f"/equipment/{created['id']}")).json()
        assert read["purchased_on"] == "2023-01-05"
