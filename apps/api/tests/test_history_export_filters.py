# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asking for the logbook in a SHAPE and narrowed down (#241 phase 3).

`test_flight_export_routes.py` proves the door as #248 opened it — 202, one job
at a time per studio, nothing crossing a studio. This file proves what migration
0112 added, and every assertion here needs the same thing in front of it: a real
database with two studios, because three of the four narrowings are checked
against rows and the fourth is checked against the row it just wrote.

## What is asserted, and why each one is not obvious

**1. The stored span is the RESOLVED one and not the one that was asked.** The
route already counts the matching flights to decide whether there is anything to
export at all, and that count is a `min`/`max` away from the real span. Storing
that is what lets the PDF's cover print a range that is true and the download's
file name be composed from two columns instead of from a second query that could
answer differently a minute later. It is measured by asking for «everything» and
reading back the book's own first and last day.

**2. A filter that matches nothing is a REFUSAL, and not the empty-book one.**
Two sentences, because they send somebody to two different places: an empty book
is «write a flight down» and a filter that caught nothing is «widen it». One
wording for both would tell an operator with forty flights that their logbook is
empty, which reads as data loss.

**3. «Not yours» and «does not exist» are the same answer.** The aircraft filter
is checked with `tenant_id` beside the id, so another studio's aircraft comes
back as one that is not in the inventory — never as a 403, which would confirm it
exists.

**4. The extension belongs to the JOB.** `archive.pdf` on a ZIP job is an address
that never existed. Serving the ZIP under it would hand somebody a file their
operating system opens with the wrong program, so it is a 404.

It skips —never silently passes— when the database or migration 0112 is missing.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_domain.messages import refusal

#: What the route calls the two shapes on the wire.
ZIP, PDF = "zip", "pdf"


@pytest_asyncio.fixture
async def filters_schema(black_box_admin_engine):
    """Migration 0112, or a SKIP that names it.

    The columns and not the table: 0110 shipped the queue and 0112 is what gave
    it a format and its filters, so a tree with the first and not the second has
    the routes and none of this.
    """
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'history_export_jobs' "
                    "AND column_name IN ('format', 'covers_from', 'covers_to', "
                    "                    'pilot_name', 'equipment_id')"
                )
            )
        ).scalar_one()
    if present != 5:
        pytest.skip("migration 0112 is not applied: `history_export_jobs` has no format or filters")
    yield black_box_admin_engine


async def an_aircraft(engine, tenant: str, *, tag: str) -> str:
    aircraft_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', :model, :serial, 249, 'OPERATIONAL')"
            ),
            {"id": aircraft_id, "t": tenant, "model": f"Mini 3 Pro {tag}", "serial": f"SN-{tag}"},
        )
    return str(aircraft_id)


async def a_flight(engine, tenant: str, aircraft: str, *, on: date, pilot: str) -> str:
    """A flight somebody TYPED: no telemetry, because none of these filters
    touches it. Written as the owner rather than through the routes, so a failure
    over there is not reported here as well."""
    flight_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "                     pilot_name, place) "
                "VALUES (:id, :t, :e, :on, 20, :pilot, 'Somo')"
            ),
            {"id": flight_id, "t": tenant, "e": aircraft, "on": on, "pilot": pilot},
        )
    return str(flight_id)


@pytest_asyncio.fixture
async def a_book(filters_schema, black_box_studios):
    """Three flights of one studio, two pilots and two aircraft.

    Two of each, because a filter over a book where everything matches proves
    nothing: what has to be observable is the difference between what came back
    and what was left out.
    """
    tenant, other = black_box_studios["tenants"]
    mine = await an_aircraft(filters_schema, tenant, tag="a")
    spare = await an_aircraft(filters_schema, tenant, tag="b")
    theirs = await an_aircraft(filters_schema, other, tag="c")
    await a_flight(filters_schema, tenant, mine, on=date(2026, 3, 4), pilot="Ana Pérez")
    await a_flight(filters_schema, tenant, mine, on=date(2026, 5, 20), pilot="Ana Pérez")
    await a_flight(filters_schema, tenant, spare, on=date(2026, 7, 9), pilot="Luis Ruiz")
    yield {
        "engine": filters_schema,
        "tenant": tenant,
        "other": other,
        "aircraft": mine,
        "spare": spare,
        "theirs": theirs,
        "users": black_box_studios["users"],
    }


# ---------------------------------------------------------------------------
# 1 · The shape, and the span the row ends up carrying
# ---------------------------------------------------------------------------


async def test_no_body_still_means_the_whole_book_zipped(a_book, black_box_engine) -> None:
    """The request every client written against #248 sends. A required body would
    have turned all of them into a 422 the day this shipped."""
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post("/flights/history-export")
    assert answered.status_code == 202, answered.text
    body = answered.json()
    assert body["format"] == ZIP
    assert body["pilot"] is None and body["aircraft"] is None


async def test_the_row_stores_the_RESOLVED_span_and_not_the_open_request(
    a_book, black_box_engine
) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        body = (await client.post("/flights/history-export", json={"format": PDF})).json()
    assert body["format"] == PDF
    # Nothing was asked for on either side, and what came back is the book's own
    # first and last day: that is what the cover prints and what names the file.
    assert body["covers_from"] == "2026-03-04"
    assert body["covers_to"] == "2026-07-09"


async def test_a_narrowed_request_stores_the_span_of_what_MATCHED(a_book, black_box_engine) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        body = (
            await client.post(
                "/flights/history-export",
                json={"format": PDF, "from_date": "2026-01-01", "pilot": "Ana Pérez"},
            )
        ).json()
    # Asked from January; the first flight that matched is in March, and it is
    # March that gets written down — «(sin límite)» is not a range anybody can
    # print, and the file is named after what it contains.
    assert body["covers_from"] == "2026-03-04"
    assert body["covers_to"] == "2026-05-20"
    assert body["pilot"] == "Ana Pérez"


async def test_the_aircraft_filter_is_echoed_back(a_book, black_box_engine) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        body = (
            await client.post("/flights/history-export", json={"aircraft": a_book["spare"]})
        ).json()
    assert body["aircraft"] == a_book["spare"]
    assert body["covers_from"] == body["covers_to"] == "2026-07-09"


# ---------------------------------------------------------------------------
# 2 · The four refusals
# ---------------------------------------------------------------------------


async def test_a_range_that_runs_backwards_is_refused_with_its_own_sentence(
    a_book, black_box_engine
) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post(
            "/flights/history-export",
            json={"from_date": "2026-05-01", "to_date": "2026-04-01"},
        )
    assert answered.status_code == 422
    assert answered.json()["detail"] == refusal("flight_export.backwards_range", "es")


async def test_a_pilot_the_book_does_not_name_is_refused_and_the_name_is_in_the_sentence(
    a_book, black_box_engine
) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post("/flights/history-export", json={"pilot": "Quien Sea"})
    assert answered.status_code == 422
    assert answered.json()["detail"] == refusal(
        "flight_export.unknown_pilot", "es", pilot="Quien Sea"
    )


async def test_another_studios_aircraft_is_one_that_is_not_in_the_inventory(
    a_book, black_box_engine
) -> None:
    """Not a 403: telling somebody «that is not yours» confirms it exists."""
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post("/flights/history-export", json={"aircraft": a_book["theirs"]})
    assert answered.status_code == 422
    assert answered.json()["detail"] == refusal("flight_export.unknown_aircraft", "es")


async def test_a_filter_that_matches_nothing_does_NOT_say_the_logbook_is_empty(
    a_book, black_box_engine
) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post(
            "/flights/history-export",
            json={"from_date": "2020-01-01", "to_date": "2020-12-31"},
        )
    assert answered.status_code == 422
    detail = answered.json()["detail"]
    assert detail == refusal("flight_export.nothing_matches", "es")
    assert detail != refusal("flight_export.nothing_to_export", "es")


async def test_a_format_nobody_writes_is_refused_naming_the_two_that_exist(
    a_book, black_box_engine
) -> None:
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        answered = await client.post("/flights/history-export", json={"format": "csv"})
    assert answered.status_code == 422
    detail = answered.json()["detail"]
    assert "ZIP" in detail and "PDF" in detail
    # The four per-flight formats are the OTHER door's, and offering them here
    # would send somebody to ask for a shape this route cannot answer.
    assert "GPX" not in detail


# ---------------------------------------------------------------------------
# 3 · The download, once the worker has closed the row
# ---------------------------------------------------------------------------


async def finished(engine, job_id: str, *, key: str) -> None:
    """Close the row the way the worker closes it — through the definer, which is
    the only path that can: the application role has no `UPDATE` on this table at
    all (migration 0110)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT app_platform_finish_history_export("
                "CAST(:id AS uuid), 'done', NULL, :key, 4096, 3, 0, now() + interval '7 days')"
            ),
            {"id": job_id, "key": key},
        )


async def test_the_pdf_is_served_as_a_pdf_and_named_for_what_it_covers(
    a_book, black_box_engine, monkeypatch, tmp_path
) -> None:
    # Patched on the ROUTE's namespace and not on `config`: that module binds the
    # name at import (`from aerset_api.config import get_settings`), so
    # replacing the attribute on `config` changes nothing the route can see — the
    # kind of substitution that leaves a test green while proving nothing.
    from aerset_api.routes import flight_export as route

    monkeypatch.setattr(
        route,
        "get_settings",
        lambda: type(
            "S",
            (),
            {
                "storage_backend": "local",
                "storage_local_dir": str(tmp_path),
                "gcs_bucket": "",
            },
        )(),
    )
    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        body = (await client.post("/flights/history-export", json={"format": PDF})).json()

    key = f"{a_book['tenant']}/history-export/libro-de-vuelo.pdf"
    (tmp_path / key).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / key).write_bytes(b"%PDF-1.4 fake")
    await finished(a_book["engine"], body["id"], key=key)

    async with as_(black_box_engine, a_book["tenant"], a_book["users"][0]) as client:
        status = (await client.get(f"/flights/history-export/{body['id']}")).json()
        assert status["download_url"].endswith("/archive.pdf"), (
            "the address carries the format, so no screen has to compose it"
        )
        # The client is bound to `http://test/v1`, and `download_url` is the
        # address as the BROWSER receives it — absolute from the root.
        got = await client.get(status["download_url"].removeprefix("/v1"))
        assert got.status_code == 200, got.text
        assert got.headers["content-type"] == "application/pdf"
        assert (
            got.headers["content-disposition"]
            == 'attachment; filename="libro-de-vuelo-2026-03-04-2026-07-09.pdf"'
        )

        # And the ZIP's address on a PDF job is an address that never existed.
        assert (
            await client.get(f"/flights/history-export/{body['id']}/archive.zip")
        ).status_code == 404


# ---------------------------------------------------------------------------
# 4 · The floor under the sentences: migration 0112's two CHECKs
# ---------------------------------------------------------------------------


async def test_the_database_refuses_a_format_nobody_writes(a_book) -> None:
    """The route answers with a sentence; this is what a job written by anything
    else meets. The tenant context is set first because the table is `FORCE ROW
    LEVEL SECURITY` and the policy would refuse the row BEFORE any `CHECK` looked
    at it — the trap 0110's own probe records having been bitten by twice."""
    engine = a_book["engine"]
    tenant = a_book["tenant"]
    with pytest.raises(Exception) as caught:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text("INSERT INTO history_export_jobs(tenant_id, format) VALUES (:t, 'xml')"),
                {"t": tenant},
            )
    assert "ck_history_export_jobs_format" in str(caught.value)


async def test_the_database_refuses_a_range_that_runs_backwards(a_book) -> None:
    engine = a_book["engine"]
    tenant = a_book["tenant"]
    with pytest.raises(Exception) as caught:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text(
                    "INSERT INTO history_export_jobs(tenant_id, covers_from, covers_to) "
                    "VALUES (:t, DATE '2026-05-01', DATE '2026-04-01')"
                ),
                {"t": tenant},
            )
    assert "ck_history_export_jobs_range" in str(caught.value)
