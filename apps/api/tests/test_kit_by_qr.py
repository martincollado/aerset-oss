# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kit, checked by QR (issue #371): short codes, label sizes and kit lines.

Through the real ASGI stack, the APP role and a real Postgres, because every
property here is one a pure test cannot see:

- **a code is drawn by the DATABASE** on every insert (0157's default), has the
  stored shape, and is unique across the platform;
- **`/equipment/by-code/{code}` is not an oracle**: an unknown code, a malformed one
  and ANOTHER studio's code answer the same 404 with the same body — under RLS, so
  the frontier is the database and not a `WHERE`;
- **a printed label is a promise**: the trigger refuses an `UPDATE` that moves a
  code, from the app role too;
- **the label size has its own door**, and the inventory's `PATCH` (which replaces
  the resource) does not reset it;
- **kit lines mirror the assignment**: one per assigned piece, idempotent, a line of
  a piece that left the shoot goes only while unticked, and each line carries the
  piece's code so a scan resolves on the device;
- **a scan is a normal checklist event** (with its `occurred_at`) and an ENGINE line
  is never reachable that way;
- **the grants are what 0157 says**: the app role draws codes, the agent's does not,
  and PUBLIC does not.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_domain import equipment_code, kit_checklist

pytestmark = pytest.mark.asyncio

CODE = re.compile(rf"^[{equipment_code.ALPHABET}]{{{equipment_code.CODE_LENGTH}}}$")


@pytest_asyncio.fixture
async def kit(black_box_admin_engine, black_box_studios):
    """A shoot with a drone and a battery assigned, a remote NOT assigned, an ENGINE
    line, and a piece in the OTHER studio."""
    tenant, other = black_box_studios["tenants"]
    user, _stranger, third = black_box_studios["users"]
    ids = {
        k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "drone", "battery", "remote")
    }
    ids["foreign"] = str(uuid.uuid4())
    ids["engine_line"] = str(uuid.uuid4())
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Kit', :slug, 'ACTIVE')"
            ),
            {"id": ids["project"], "t": tenant, "slug": f"kit-{uuid.uuid4().hex[:8]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'La Magdalena', 'RURAL', 43.4623, -3.8099)"
            ),
            {"id": ids["location"], "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status) VALUES (:id, :t, :p, :l, CURRENT_DATE, 'PLANNED')"
            ),
            {"id": ids["shoot"], "t": tenant, "p": ids["project"], "l": ids["location"]},
        )
        for key, category, model, serial, owner in (
            ("drone", "DRONE_STAB", "Mini 4 Pro", "1581F6Z", tenant),
            ("battery", "BATTERY", "Batería Mini 4 Pro", None, tenant),
            ("remote", "REMOTE", "RC 2", "RC2-1", tenant),
            ("foreign", "DRONE_STAB", "Air 3", "AIR3-9", other),
        ):
            await conn.execute(
                text(
                    "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, "
                    "status) VALUES (:id, :t, :c, 'DJI', :m, :s, 'OPERATIONAL')"
                ),
                {"id": ids[key], "t": owner, "c": category, "m": model, "s": serial},
            )
        for key in ("drone", "battery"):
            await conn.execute(
                text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
                {"s": ids["shoot"], "e": ids[key]},
            )
        await conn.execute(
            text(
                "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, state, "
                "sort, origin) VALUES (:id, :t, :s, 'Registro de operador', 'PAPERWORK', "
                "'TODO', 0, 'ENGINE')"
            ),
            {"id": ids["engine_line"], "t": tenant, "s": ids["shoot"]},
        )
        codes = dict(
            (
                await conn.execute(
                    text("SELECT id::text, code FROM equipment WHERE id = ANY(:ids)"),
                    {"ids": [uuid.UUID(ids[k]) for k in ("drone", "battery", "remote", "foreign")]},
                )
            ).all()
        )
        await conn.execute(
            text(
                "INSERT INTO user_features (user_id, feature, enabled_by) "
                "VALUES (:u, 'live_mode', 'tests@example.test')"
            ),
            {"u": user},
        )
    yield {
        "tenant": tenant,
        "other": other,
        "user": user,
        "third": third,
        "codes": codes,
        **ids,
    }
    # The studios fixture removes the organisations, which cascade to everything above.


# --- the short code -------------------------------------------------------------------------


async def test_every_piece_gets_a_code_of_the_stored_shape(kit):
    assert len(kit["codes"]) == 4
    assert all(CODE.match(code) for code in kit["codes"].values())
    assert len(set(kit["codes"].values())) == 4


async def test_creating_a_piece_through_the_api_draws_a_code(black_box_engine, kit):
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        made = await http.post(
            "/equipment",
            json={"category": "BATTERY", "brand": "DJI", "model": "Batería extra"},
        )
        assert made.status_code == 201, made.text
        body = made.json()
        assert CODE.match(body["code"])
        assert body["label_size_mm"] is None
        listed = (await http.get("/equipment")).json()
    assert {e["id"]: e["code"] for e in listed}[body["id"]] == body["code"]


async def test_a_code_opens_its_piece_folded_as_a_person_types_it(black_box_engine, kit):
    code = kit["codes"][kit["drone"]]
    typed = "-".join([code[:3].lower(), code[3:].lower()]).replace("1", "l").replace("0", "o")
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        exact = await http.get(f"/equipment/by-code/{code}")
        folded = await http.get(f"/equipment/by-code/{typed}")
    assert exact.status_code == 200, exact.text
    assert exact.json() == folded.json()
    assert exact.json()["id"] == kit["drone"]
    assert exact.json()["model"] == "Mini 4 Pro"


async def test_unknown_malformed_and_foreign_codes_are_the_same_404(black_box_engine, kit):
    foreign = kit["codes"][kit["foreign"]]
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        answers = {
            name: await http.get(f"/equipment/by-code/{code}")
            for name, code in (
                ("foreign", foreign),
                ("unknown", "ZZZZZZZ" if foreign != "ZZZZZZZ" else "YYYYYYY"),
                ("malformed", "not-a-code!"),
            )
        }
    assert {name: r.status_code for name, r in answers.items()} == {
        "foreign": 404,
        "unknown": 404,
        "malformed": 404,
    }
    # The same SHAPE of body: nothing in it tells «somebody else's» from «nobody's».
    shapes = {name: sorted(r.json()) for name, r in answers.items()}
    assert len({tuple(s) for s in shapes.values()}) == 1
    assert "foreign" not in answers["foreign"].text.lower()


async def test_the_other_studio_sees_its_own_code_and_not_ours(black_box_engine, kit):
    async with as_(black_box_engine, kit["other"], kit["third"]) as http:
        mine = await http.get(f"/equipment/by-code/{kit['codes'][kit['foreign']]}")
        theirs = await http.get(f"/equipment/by-code/{kit['codes'][kit['drone']]}")
    assert mine.status_code == 200 and theirs.status_code == 404


async def test_rls_alone_hides_another_studios_code(black_box_engine, kit):
    """No route: the app role, the context of one studio, the code of the other."""
    async with black_box_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": kit["tenant"]}
        )
        seen = (
            await conn.execute(
                text("SELECT count(*) FROM equipment WHERE code = :c"),
                {"c": kit["codes"][kit["foreign"]]},
            )
        ).scalar_one()
    assert seen == 0


async def test_a_code_never_changes_not_even_for_the_app_role(black_box_engine, kit):
    with pytest.raises(DBAPIError, match="never changes"):
        async with black_box_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": kit["tenant"]}
            )
            await conn.execute(
                text("UPDATE equipment SET code = 'ABCDEFG' WHERE id = :id"),
                {"id": kit["drone"]},
            )


async def test_the_app_role_draws_codes_and_nobody_else_does(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        rows = dict(
            (
                await conn.execute(
                    text(
                        "SELECT r, has_function_privilege(r, "
                        "'public.app_new_equipment_code()', 'EXECUTE') "
                        "FROM unnest(ARRAY['aerset_app', 'aerset_agent']) r "
                        "WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)"
                    )
                )
            ).all()
        )
        public = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_proc p "
                    "WHERE p.proname IN ('app_new_equipment_code', "
                    "'app_equipment_code_is_stamped') AND (p.proacl IS NULL OR EXISTS "
                    "(SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee = 0))"
                )
            )
        ).scalar_one()
    assert rows.get("aerset_app") is True
    assert rows.get("aerset_agent", False) is False
    assert public == 0


# --- the label size -----------------------------------------------------------------------


async def test_the_label_size_has_its_own_door_and_the_patch_keeps_it(black_box_engine, kit):
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        put = await http.put(f"/equipment/{kit['battery']}/label-size", json={"size_mm": 25})
        assert put.status_code == 204, put.text
        out_of_range = await http.put(
            f"/equipment/{kit['battery']}/label-size", json={"size_mm": 7}
        )
        assert out_of_range.status_code == 422
        # The inventory's PATCH replaces the resource and does not know the field.
        patched = await http.patch(
            f"/equipment/{kit['battery']}",
            json={"category": "BATTERY", "brand": "DJI", "model": "Batería renombrada"},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["label_size_mm"] == 25
        cleared = await http.put(f"/equipment/{kit['battery']}/label-size", json={"size_mm": None})
        assert cleared.status_code == 204
        again = (await http.get(f"/equipment/{kit['battery']}")).json()
        foreign = await http.put(f"/equipment/{kit['foreign']}/label-size", json={"size_mm": 30})
    assert again["label_size_mm"] is None
    assert foreign.status_code == 404


# --- the kit lines --------------------------------------------------------------------------


def _kit_lines(body: dict) -> list[dict]:
    return [
        item
        for phase in body["phases"]
        for item in phase["items"]
        if kit_checklist.is_kit_line(item["item_key"])
    ]


async def test_kit_lines_mirror_the_assignment_and_carry_the_code(
    black_box_admin_engine, black_box_engine, kit
):
    shoot = kit["shoot"]
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        first = await http.post(f"/shoots/{shoot}/live/checklist/kit")
        assert first.status_code == 200, first.text
        twice = (await http.post(f"/shoots/{shoot}/live/checklist/kit")).json()
    lines = _kit_lines(first.json())
    # The drone first, then the battery; the remote is not assigned.
    assert [line["equipment_id"] for line in lines] == [kit["drone"], kit["battery"]]
    assert [line["equipment_code"] for line in lines] == [
        kit["codes"][kit["drone"]],
        kit["codes"][kit["battery"]],
    ]
    assert lines[0]["label"] == "DJI Mini 4 Pro · 1581F6Z"
    assert {line["phase"] for line in lines} == {"before_takeoff"}
    assert {line["section"] for line in lines} == {"Equipo"}
    assert {line["origin"] for line in lines} == {"OPERATIONAL"}
    assert {line["moment"] for line in lines} == {None}
    assert len(_kit_lines(twice)) == 2

    # The battery leaves the shoot while unticked: its line goes. The drone's line
    # is ticked, then the drone leaves too: its line STAYS — it is the record.
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE checklist_items SET state = 'DONE' WHERE id = :id"),
            {"id": lines[0]["id"]},
        )
        await conn.execute(text("DELETE FROM shoot_equipment WHERE shoot_id = :s"), {"s": shoot})
        await conn.execute(
            text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
            {"s": shoot, "e": kit["remote"]},
        )
    async with as_(black_box_engine, kit["tenant"], kit["user"], locale="en") as http:
        after = (await http.post(f"/shoots/{shoot}/live/checklist/kit")).json()
    left = {line["equipment_id"]: line for line in _kit_lines(after)}
    assert set(left) == {kit["drone"], kit["remote"]}
    assert left[kit["drone"]]["state"] == "DONE"
    assert {line["section"] for line in left.values()} == {"Kit"}


async def test_a_scan_is_a_normal_checklist_event_and_never_an_engine_tick(black_box_engine, kit):
    shoot = kit["shoot"]
    async with as_(black_box_engine, kit["tenant"], kit["user"]) as http:
        lines = _kit_lines((await http.post(f"/shoots/{shoot}/live/checklist/kit")).json())
        sid = (await http.post(f"/shoots/{shoot}/sessions")).json()["id"]
        occurred = datetime.now(UTC).isoformat()
        mark = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={
                "kind": "checklist",
                "occurred_at": occurred,
                "checklist_item_id": lines[1]["id"],
                "state": "DONE",
            },
        )
        engine = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={
                "kind": "checklist",
                "occurred_at": occurred,
                "checklist_item_id": kit["engine_line"],
                "state": "DONE",
            },
        )
        after = _kit_lines((await http.get(f"/shoots/{shoot}/live/checklist")).json())
    assert mark.status_code == 201, mark.text
    assert mark.json()["phase"] == "before_takeoff"
    assert engine.status_code == 404
    assert {line["equipment_id"]: line["state"] for line in after}[kit["battery"]] == "DONE"


async def test_the_kit_route_is_behind_the_switch_and_the_studio(black_box_engine, kit):
    async with as_(black_box_engine, kit["other"], kit["third"]) as http:
        foreign = await http.post(f"/shoots/{kit['shoot']}/live/checklist/kit")
    # The third person has no switch: 403 comes first, before the shoot is even read.
    assert foreign.status_code in (403, 404)
