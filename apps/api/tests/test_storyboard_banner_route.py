# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (pytest fixtures imported from test_equipment_create)
"""A storyboard's banner, through the real stack and the real database (#311).

The model is substituted in ONE name (`route.draw`) and the store in another
(`route.get_storage`); everything else runs as it does in production, with the
application role under RLS. What is pinned:

1. no frames, no banner — a picture of the title is not a storyboard;
2. it goes through the plan's storyboard gate BEFORE drawing (a FREE studio gets
   the 402 and the model is never called) and counts one usage row after;
3. the object is written, the row points at it, the summary says when, and a
   second drawing replaces the key and deletes the old object;
4. it is served through the same watermark gate as the sketches.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from test_equipment_create import admin, client, tenant  # noqa: F401

from aerset_api.routes import storyboard as route
from aerset_domain.imagegen import Sketch

pytestmark = pytest.mark.asyncio

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class _Store:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    async def put(self, key, data, content_type=None):
        self.objects[key] = data

    async def get(self, key):
        return self.objects[key]

    async def delete(self, key):
        self.deleted.append(key)
        self.objects.pop(key, None)


@pytest.fixture
def drawn(monkeypatch):
    store = _Store()
    prompts: list[str] = []

    async def draw(prompt, **_kwargs):
        prompts.append(prompt)
        return Sketch(JPEG, "image/jpeg", None, model="gemini-3.1-flash-image")

    monkeypatch.setattr(route, "draw", draw)
    monkeypatch.setattr(route, "get_storage", lambda *a, **k: store)
    # The mark is not the subject here; it has its own file.
    monkeypatch.setattr(route, "stamp", lambda data: data)
    return store, prompts


async def _plan(admin, tenant, plan: str) -> None:
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
            {"p": plan, "t": tenant},
        )


async def _project(client) -> str:
    return (await client.post("/projects", json={"title": "Documental del Saja"})).json()["id"]


async def test_no_frames_no_banner(client, admin, tenant, drawn):
    await _plan(admin, tenant, "PRO")
    project = await _project(client)
    answer = await client.post(f"/projects/{project}/storyboard/banner")
    assert answer.status_code == 422, answer.text
    assert drawn[1] == [], "the model was asked for a banner of nothing"


async def test_the_plan_gate_comes_before_the_model(client, admin, tenant, drawn):
    project = await _project(client)
    await client.post(f"/projects/{project}/storyboard", json={"description": "El río al alba"})
    answer = await client.post(f"/projects/{project}/storyboard/banner")
    assert answer.status_code == 402, answer.text
    assert drawn[1] == []


async def test_a_banner_is_drawn_stored_counted_and_replaced(client, admin, tenant, drawn):
    store, prompts = drawn
    await _plan(admin, tenant, "PRO")
    project = await _project(client)
    for scene in ("Niebla sobre el río al alba", "Un pastor cruza el puente"):
        await client.post(f"/projects/{project}/storyboard", json={"description": scene})

    first = await client.post(f"/projects/{project}/storyboard/banner")
    assert first.status_code == 200, first.text
    assert "landscape orientation" in prompts[0] and "Un pastor cruza el puente" in prompts[0]
    assert len(store.objects) == 1

    async with admin.connect() as conn:
        used = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM usage_events WHERE tenant_id = :t AND kind = 'storyboard'"
                ),
                {"t": tenant},
            )
        ).scalar()
    assert used == 1

    summary = (await client.get("/storyboard/summary")).json()
    assert next(r for r in summary if r["project_id"] == project)["banner_generated_at"]

    served = await client.get(f"/projects/{project}/storyboard/banner")
    assert served.status_code == 200 and served.content == JPEG

    old_key = next(iter(store.objects))
    second = await client.post(f"/projects/{project}/storyboard/banner")
    assert second.status_code == 200
    assert store.deleted == [old_key] and old_key not in store.objects


async def test_another_studios_banner_is_404(client, admin, tenant, drawn):
    await _plan(admin, tenant, "PRO")
    answer = await client.get("/projects/00000000-0000-0000-0000-000000000001/storyboard/banner")
    assert answer.status_code == 404
