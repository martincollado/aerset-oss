# SPDX-License-Identifier: AGPL-3.0-or-later
"""A client's work, TYPED — `GET /v1/clients/{id}/projects`.

Wave **70**. That route answered `response_model=list[dict]`, so FastAPI published
no schema at all for it: `openapi-typescript` emitted `unknown` on the phone, and
`apps/web/src/lib/api.ts` carried a hand-written `ClientProject` interface. That is
the `/modelos` shape exactly (`test_wire_field_names.py`): a type that is a copy of
the wire cannot check the wire, it can only agree with whoever wrote it last.

**The claim this file defends is that the JSON did not move.** Six keys, the same
names, the same two strings — the `str(uuid)` and the `isoformat()` that the dict
literal wrote by hand are now written by Pydantic, and «Pydantic writes them the
same way» is the kind of sentence that is true until it is not. So the shapes are
asserted against the row that was seeded, not against a second copy of the model.

The other half is the trade the narrowing makes, and it is written down rather
than discovered: `status` is now `ProjectStatus` and the column has **no `CHECK`**
(0001 declares `String(20)`), so the vocabulary was only ever enforced in Python on
the way IN. A row that somehow held something else is now a 500 on the way out
instead of a value no screen can paint. That is the safer direction and it is a
decision, so it has a test.

Through the real ASGI stack with the `aerset_app` role: `clients` and `projects`
are both `FORCE`, and the composite FK of 0065 is what this route leans on.
"""

from __future__ import annotations

import pathlib
import uuid

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

pytestmark = pytest.mark.asyncio

ROOT = pathlib.Path(__file__).resolve().parents[3]

#: The six keys, in the order the dict literal wrote them. Written out rather than
#: derived from the model, because deriving it would compare the model with itself.
WIRE = ("id", "title", "slug", "status", "client_confidential", "created_at")


@pytest_asyncio.fixture
async def a_client_with_work(wave70_owner, wave70_studio):
    mark = uuid.uuid4().hex[:8]
    tenant = wave70_studio["tenant"]
    async with wave70_owner.begin() as conn:
        client_id = (
            await conn.execute(
                text("INSERT INTO clients(tenant_id, name) VALUES (:t, :n) RETURNING id"),
                {"t": tenant, "n": f"Ayuntamiento w70 {mark}"},
            )
        ).scalar_one()
        under_nda = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status, client_id, "
                    "client_confidential) "
                    "VALUES (uuidv7(), :t, :ti, :s, 'POST', :c, true) RETURNING id"
                ),
                {"t": tenant, "ti": "Bajo acuerdo", "s": f"w70-nda-{mark}", "c": client_id},
            )
        ).scalar_one()
        open_one = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status, client_id, "
                    "client_confidential) "
                    "VALUES (uuidv7(), :t, :ti, :s, 'IDEA', :c, false) RETURNING id"
                ),
                {"t": tenant, "ti": "Spot de verano", "s": f"w70-open-{mark}", "c": client_id},
            )
        ).scalar_one()
    yield {"client": client_id, "nda": under_nda, "open": open_one, "mark": mark}
    async with wave70_owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM projects WHERE id = ANY(:ids)"), {"ids": [under_nda, open_one]}
        )
        await conn.execute(text("DELETE FROM clients WHERE id = :c"), {"c": client_id})


class TestThePayloadDidNotMove:
    async def test_the_six_keys_and_nothing_else(
        self, wave70_app_engine, wave70_studio, a_client_with_work
    ):
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            answer = await client.get(f"/clients/{a_client_with_work['client']}/projects")
        assert answer.status_code == 200
        rows = answer.json()
        assert len(rows) == 2
        for row in rows:
            assert set(row) == set(WIRE), (
                "the client-projects payload changed shape. `apps/web/src/lib/api.ts` "
                "reads all six of these by name and the sidebar under a client is "
                "what paints them."
            )

    async def test_the_two_strings_are_still_STRINGS(
        self, wave70_app_engine, wave70_studio, a_client_with_work
    ):
        """`str(f.id)` and `f.created_at.isoformat()` are gone from the route.

        A dict handed to FastAPI is serialised as it is, so those two had to be
        turned into text by hand; Pydantic writes them now, and this is what says
        it writes the same two things rather than an object and a number.
        """
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            rows = (await client.get(f"/clients/{a_client_with_work['client']}/projects")).json()
        for row in rows:
            assert isinstance(row["id"], str)
            assert uuid.UUID(row["id"])
            assert isinstance(row["created_at"], str)
            # An ISO instant, which is what the sidebar's date formatter is fed.
            assert row["created_at"][4] == "-" and "T" in row["created_at"]

    async def test_the_values_are_the_seeded_rows_and_the_NDA_flag_survives(
        self, wave70_app_engine, wave70_studio, a_client_with_work
    ):
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            rows = {
                row["id"]: row
                for row in (
                    await client.get(f"/clients/{a_client_with_work['client']}/projects")
                ).json()
            }
        nda = rows[str(a_client_with_work["nda"])]
        assert nda["title"] == "Bajo acuerdo"
        assert nda["slug"] == f"w70-nda-{a_client_with_work['mark']}"
        assert nda["status"] == "POST"
        # Half the permission to name them on `/p/<slug>`; the other half is the
        # client's own `show_in_portfolio`.
        assert nda["client_confidential"] is True
        assert rows[str(a_client_with_work["open"])]["client_confidential"] is False

    async def test_they_come_back_newest_first(
        self, wave70_app_engine, wave70_studio, a_client_with_work
    ):
        """`ORDER BY created_at DESC`, unchanged. The two rows were written in one
        transaction, so `now()` ties them to the microsecond — which is why this
        asserts the SET and the order only through the tiebreak the route has.
        """
        async with as_(wave70_app_engine, wave70_studio["tenant"], wave70_studio["ana"]) as client:
            rows = (await client.get(f"/clients/{a_client_with_work['client']}/projects")).json()
        assert {row["id"] for row in rows} == {
            str(a_client_with_work["nda"]),
            str(a_client_with_work["open"]),
        }
        assert [row["created_at"] for row in rows] == sorted(
            (row["created_at"] for row in rows), reverse=True
        )


class TestTheNarrowingIsADecision:
    async def test_status_is_published_as_the_CLOSED_vocabulary(self):
        """The schema promises `ProjectStatus` and not a free string.

        That is the whole point of typing it — the generated client stops being
        `unknown` and starts being a union of literals — and it is the half that
        costs something, so it is asserted rather than assumed.
        """
        import importlib.util
        import sys

        spec = importlib.util.spec_from_file_location(
            "gen_openapi", ROOT / "scripts/gen_openapi.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        document = module.build_schema()

        schema = document["components"]["schemas"]["ClientProjectOut"]
        assert set(schema["properties"]) == set(WIRE)
        # Every one of the six is guaranteed: nothing here is optional, so a
        # client may read them without a null check.
        assert set(schema["required"]) == set(WIRE)
        status = schema["properties"]["status"]
        assert "$ref" in str(status), (
            "`status` is a plain string again, so the generated client is back to "
            "`string` and the six values it can be are nowhere on the wire"
        )

    async def test_the_route_no_longer_answers_an_untyped_object(self):
        """Read with `ast` and never as TEXT, which is not a detail.

        The route's own header EXPLAINS the change and therefore writes
        `response_model=list[dict]` in prose — so a substring sweep accuses the
        paragraph that documents the fix. It is the trap `test_money_authority.py`
        turned into a discipline from the other side: there the prose counts on
        purpose, here it must not, so the question is asked of the DECORATOR.
        """
        import ast

        tree = ast.parse(
            (ROOT / "apps/api/src/aerset_api/routes/clients.py").read_text(encoding="utf-8")
        )
        untyped = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                for keyword in decorator.keywords:
                    if keyword.arg == "response_model" and "dict" in ast.unparse(keyword.value):
                        untyped.append(node.name)
        assert not untyped, (
            f"{untyped} answer an untyped object again. FastAPI publishes no schema "
            "for that, so the phone's generated client gets `unknown` and the web's "
            "interface becomes a hand copy of the wire — the /modelos shape."
        )
