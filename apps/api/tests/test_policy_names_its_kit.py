# SPDX-License-Identifier: AGPL-3.0-or-later
"""A policy NAMES the kit it covers: isolation, the five states, and the frontiers (#281).

Migration 0142 adds `document_equipment`, and this file is what makes its header
true rather than argued:

- **Isolation between two studios**, under the APPLICATION role, which is the one
  RLS binds: one studio sees only its own links, no context sees nothing, a row
  cannot be written for another studio, and a link of A cannot hang off B's
  policy or B's drone — not even as the OWNER, because the composite keys refuse
  it before any policy is asked.
- **The five coverage states** on the inventory, through the whole ASGI stack,
  with the BODY inspected: valid, expiring soon, undated, expired and «nothing on
  file names it».
- **The frontiers of the PUT**: only an insurance names kit, a unit of another
  studio is a 404, and a paper that stops being a policy stops naming anything.
- **The cascades** 0142 argues for: deleting the unit, the paper or the whole
  studio takes the links and nothing else.

Harness: `test_equipment_create.py`'s, imported rather than copied.
"""

import uuid
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from test_equipment_create import APP_URL, admin, client, tenant  # noqa: F401

from aerset_api.routes.equipment import MADRID
from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.asyncio


def _today():
    return datetime.now(MADRID).date()


async def _document(
    engine, tenant_id: str, *, kind: str = "INSURANCE", expires_in: int | None = 200
) -> str:
    doc_id = str(uuid.uuid4())
    expires = None if expires_in is None else _today() + timedelta(days=expires_in)
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        await conn.execute(
            text(
                "INSERT INTO documents(id, tenant_id, category, kind, title, storage_key, "
                "filename, issuer, doc_number, expires_on, confirmed) VALUES "
                "(:id, :t, 'PILOT', :kind, :title, :key, 'poliza.pdf', 'Aseguradora Norte', "
                "'POL-281', :exp, true)"
            ),
            {
                "id": doc_id,
                "t": tenant_id,
                "kind": kind,
                "title": f"Póliza {doc_id[:6]}",
                "key": f"{tenant_id}/documents/{doc_id}.pdf",
                "exp": expires,
            },
        )
    return doc_id


async def _drone(engine, tenant_id: str, model: str = "Mini 281") -> str:
    eq_id = str(uuid.uuid4())
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        await conn.execute(
            text(
                "INSERT INTO equipment(id, tenant_id, category, brand, model, serial, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', :m, :s, 'OPERATIONAL')"
            ),
            {"id": eq_id, "t": tenant_id, "m": model, "s": f"SN-{eq_id[:6]}"},
        )
    return eq_id


async def _link(engine, tenant_id: str, doc_id: str, eq_id: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        await conn.execute(
            text(
                "INSERT INTO document_equipment(tenant_id, document_id, equipment_id) "
                "VALUES (:t, :d, :e)"
            ),
            {"t": tenant_id, "d": doc_id, "e": eq_id},
        )


@pytest_asyncio.fixture
async def other(admin):  # noqa: F811
    """A second studio, the one tenant A must never reach."""
    tid = f"equip-b-{uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
        )
    yield tid
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


@pytest_asyncio.fixture
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def two_studios(admin, tenant, other):  # noqa: F811
    """Each studio with one policy naming one drone."""
    a_doc, b_doc = await _document(admin, tenant), await _document(admin, other)
    a_eq, b_eq = await _drone(admin, tenant), await _drone(admin, other)
    await _link(admin, tenant, a_doc, a_eq)
    await _link(admin, other, b_doc, b_eq)
    return {"a": (tenant, a_doc, a_eq), "b": (other, b_doc, b_eq)}


async def _links_seen(app_engine, context: str | None) -> set[tuple[str, str]]:
    async with app_engine.begin() as conn:
        if context is not None:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": context})
        rows = await conn.execute(
            text("SELECT document_id::text, equipment_id::text FROM document_equipment")
        )
        return {tuple(r) for r in rows}


class TestTheLinkIsIsolatedBetweenStudios:
    async def test_each_studio_sees_only_its_own(self, app_engine, two_studios):
        a_tenant, a_doc, a_eq = two_studios["a"]
        _, b_doc, b_eq = two_studios["b"]
        seen = await _links_seen(app_engine, a_tenant)
        assert (a_doc, a_eq) in seen
        assert (b_doc, b_eq) not in seen

    async def test_no_context_sees_nothing(self, app_engine, two_studios):
        """FORCE + the policy: an unset context is zero rows, never all of them."""
        assert await _links_seen(app_engine, None) == set()

    async def test_a_row_for_another_studio_cannot_be_written(self, app_engine, two_studios):
        a_tenant, _, _ = two_studios["a"]
        b_tenant, b_doc, b_eq = two_studios["b"]
        with pytest.raises((ProgrammingError, DBAPIError)):
            async with app_engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a_tenant}
                )
                await conn.execute(
                    text(
                        "INSERT INTO document_equipment(tenant_id, document_id, equipment_id) "
                        "VALUES (:t, :d, :e)"
                    ),
                    {"t": b_tenant, "d": b_doc, "e": b_eq},
                )

    async def test_the_composite_keys_refuse_a_cross_studio_link_even_for_the_owner(
        self,
        admin,  # noqa: F811
        two_studios,
    ):
        """Referential actions skip RLS (0039), so the KEY is the frontier here —
        and it holds for the role that RLS does not bind at all on a laptop."""
        a_tenant, a_doc, _ = two_studios["a"]
        _, b_doc, b_eq = two_studios["b"]
        with pytest.raises(IntegrityError):
            await _link(admin, a_tenant, a_doc, b_eq)  # A's policy, B's drone
        with pytest.raises(IntegrityError):
            await _link(admin, a_tenant, b_doc, two_studios["a"][2])  # B's policy, A's drone

    async def test_the_app_role_cannot_update_a_link(self, app_engine, two_studios):
        """UPDATE was revoked and read back by 0142: a link is replaced, not edited."""
        a_tenant, _, _ = two_studios["a"]
        with pytest.raises((ProgrammingError, DBAPIError), match="permission denied"):
            async with app_engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a_tenant}
                )
                await conn.execute(text("UPDATE document_equipment SET created_at = now()"))

    async def test_deleting_one_studio_takes_its_links_and_not_the_others(
        self,
        admin,  # noqa: F811
        app_engine,
        two_studios,
    ):
        """The account cascade (`app_delete_account()` drops the organization)."""
        a_tenant, _, _ = two_studios["a"]
        b_tenant, b_doc, b_eq = two_studios["b"]
        async with admin.begin() as conn:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": a_tenant})
        async with admin.begin() as conn:
            left = await conn.execute(
                text("SELECT tenant_id FROM document_equipment WHERE tenant_id = ANY(:ts)"),
                {"ts": [a_tenant, b_tenant]},
            )
            assert [r[0] for r in left] == [b_tenant]
        assert (b_doc, b_eq) in await _links_seen(app_engine, b_tenant)


class TestNamingKitThroughTheRoute:
    async def test_a_policy_names_two_drones_and_every_read_agrees(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
    ):
        doc = await _document(admin, tenant)
        one, two = await _drone(admin, tenant, "Air 281"), await _drone(admin, tenant, "Mavic 281")
        r = await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [one, two, one]})
        assert r.status_code == 200, r.text
        assert sorted(r.json()["equipment_ids"]) == sorted([one, two])  # the duplicate collapsed
        got = (await client.get(f"/documents/{doc}/equipment")).json()
        assert sorted(got["equipment_ids"]) == sorted([one, two])
        listed = {d["id"]: d for d in (await client.get("/documents")).json()}
        assert sorted(listed[doc]["covered_equipment_ids"]) == sorted([one, two])

    async def test_the_put_replaces_the_whole_set(self, client, admin, tenant):  # noqa: F811
        doc = await _document(admin, tenant)
        one, two = await _drone(admin, tenant), await _drone(admin, tenant)
        await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [one, two]})
        r = await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [two]})
        assert r.json()["equipment_ids"] == [two]
        r = await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": []})
        assert r.json()["equipment_ids"] == []

    async def test_only_an_insurance_names_kit(self, client, admin, tenant):  # noqa: F811
        manual = await _document(admin, tenant, kind="OPERATIONS_MANUAL")
        drone = await _drone(admin, tenant)
        r = await client.put(f"/documents/{manual}/equipment", json={"equipment_ids": [drone]})
        assert r.status_code == 422, r.text
        assert r.json()["code"] == "document.coverage_needs_an_insurance"
        # Clearing is always safe, on any paper.
        r = await client.put(f"/documents/{manual}/equipment", json={"equipment_ids": []})
        assert r.status_code == 200, r.text

    async def test_a_unit_of_another_studio_is_a_404_and_changes_nothing(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
        other,
    ):
        doc = await _document(admin, tenant)
        mine, theirs = await _drone(admin, tenant), await _drone(admin, other)
        await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [mine]})
        r = await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [mine, theirs]})
        assert r.status_code == 404, r.text
        assert (await client.get(f"/documents/{doc}/equipment")).json()["equipment_ids"] == [mine]

    async def test_a_paper_that_stops_being_a_policy_stops_naming_kit(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
    ):
        doc = await _document(admin, tenant)
        drone = await _drone(admin, tenant)
        await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [drone]})
        r = await client.patch(f"/documents/{doc}", json={"kind": "OPERATIONS_MANUAL"})
        assert r.status_code == 200, r.text
        assert r.json()["covered_equipment_ids"] == []
        # And setting the kind back does NOT revive what nobody re-ticked.
        r = await client.patch(f"/documents/{doc}", json={"kind": "INSURANCE"})
        assert r.json()["covered_equipment_ids"] == []
        detail = (await client.get(f"/equipment/{drone}")).json()
        assert detail["coverage"]["state"] == "NONE"

    async def test_deleting_the_drone_or_the_paper_takes_the_link(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
    ):
        doc, other_doc = await _document(admin, tenant), await _document(admin, tenant)
        sold, kept = await _drone(admin, tenant), await _drone(admin, tenant)
        await client.put(f"/documents/{doc}/equipment", json={"equipment_ids": [sold, kept]})
        await client.put(f"/documents/{other_doc}/equipment", json={"equipment_ids": [kept]})
        assert (await client.delete(f"/equipment/{sold}")).status_code == 204
        assert (await client.get(f"/documents/{doc}/equipment")).json()["equipment_ids"] == [kept]
        assert (await client.delete(f"/documents/{doc}")).status_code == 204
        cov = (await client.get(f"/equipment/{kept}")).json()["coverage"]
        assert [p["document_id"] for p in cov["policies"]] == [other_doc]


class TestTheFiveStatesOnTheInventory:
    async def test_every_state_as_the_list_and_the_detail_see_it(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
    ):
        cases = {
            "VALID": [200],
            "EXPIRING_SOON": [10],
            "UNDATED": [None],
            "EXPIRED": [-1],
            "NONE": [],
            # The best on record wins and the expired one is still listed.
            "MIXED": [-3, 200],
        }
        drones = {}
        for name, expiries in cases.items():
            drone = await _drone(admin, tenant, f"State {name}")
            drones[name] = drone
            for days in expiries:
                doc = await _document(admin, tenant, expires_in=days)
                await _link(admin, tenant, doc, drone)

        listed = {e["id"]: e for e in (await client.get("/equipment")).json()}
        expected = {
            "VALID": "VALID",
            "EXPIRING_SOON": "EXPIRING_SOON",
            "UNDATED": "UNDATED",
            "EXPIRED": "EXPIRED",
            "NONE": "NONE",
            "MIXED": "VALID",
        }
        for name, state in expected.items():
            coverage = listed[drones[name]]["coverage"]
            assert coverage["state"] == state, (name, coverage)
            assert coverage["as_of"] == _today().isoformat()
            detail = (await client.get(f"/equipment/{drones[name]}")).json()
            assert detail["coverage"] == coverage, name

        mixed = listed[drones["MIXED"]]["coverage"]["policies"]
        assert [p["state"] for p in mixed] == ["VALID", "EXPIRED"]
        first = mixed[0]
        assert first["issuer"] == "Aseguradora Norte"
        assert first["doc_number"] == "POL-281"
        assert first["confirmed"] is True
        assert listed[drones["NONE"]]["coverage"]["policies"] == []

    async def test_a_link_on_a_non_policy_never_reaches_a_chip(
        self,
        client,  # noqa: F811
        admin,  # noqa: F811
        tenant,  # noqa: F811
    ):
        """The belt: a row written by any other path (a restore, a direct write)
        onto a manual must not make the manual read as a policy."""
        manual = await _document(admin, tenant, kind="OPERATIONS_MANUAL")
        drone = await _drone(admin, tenant)
        await _link(admin, tenant, manual, drone)
        detail = (await client.get(f"/equipment/{drone}")).json()
        assert detail["coverage"] == {
            "state": "NONE",
            "as_of": _today().isoformat(),
            "policies": [],
        }
