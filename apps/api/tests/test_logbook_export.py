# SPDX-License-Identifier: AGPL-3.0-or-later
"""Getting the logbook out, through the REAL routes and the real database.

Issue #241, phases 1 and 2. `test_flight_sheet_pdf.py` composes the sheet from a
hand-made context, so it tests the layout and not the wiring; this file tests the
two things only a database in front can show.

**The first is the tenant frontier, and it is why this file exists at all.** An
export is the query shape the issue warns about: it walks many rows of several
tables at once — flights, aircraft, shoots, projects, locations — in ONE
statement, which is precisely where a badly placed definer or a forgotten join
predicate takes the boundary down **without raising anything**. A leak here does
not 500; it hands somebody else's logbook to whoever pressed the button, with
their pilots' names and the coordinates they flew at. So both routes are driven
with two tenants alive at the same time and the assertions are on what must NOT
be in the answer.

**The second is that there is no plan gate and there must not be one.** The
header of `entitlements.py` has said since the first commit that the logbook is
free on every plan, and #241 adds the corollary for the way out: rationing the
export of somebody's own data is the behaviour this product sells against. The
FREE tenant below has more flights than any list limit in the ladder and gets
every one of them.

It skips —never silently passes— when the application role is not up, like the
rest of the tests that talk to PostgreSQL.
"""

from __future__ import annotations

import csv
import inspect
import io
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from pypdf import PdfReader
from sqlalchemy import text

from aerset_api import deps
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.main import app
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

# No `pytestmark = pytest.mark.asyncio`: `asyncio_mode = "auto"` is set in
# `pyproject.toml`, and a module-level mark would also land on the synchronous
# guard at the bottom and warn about it on every run.

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: More than any list limit on the ladder, so «FREE gets everything» is a claim
#: the row count itself can prove.
MANY = 25


@pytest_asyncio.fixture
async def admin_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def tenants(admin_engine):
    """TWO studios, both on FREE, alive at the same time.

    Two and not one because a single-tenant test cannot fail the way this route
    fails: with only one studio in the database every query looks isolated.
    """
    ids = [f"export-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    async with admin_engine.begin() as conn:
        for i, tid in enumerate(ids):
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text(
                    "INSERT INTO tenant_settings(tenant_id,plan,op_legal_name) "
                    "VALUES (:t,'FREE',:name)"
                ),
                {"t": tid, "name": f"ESTUDIO {i} SL"},
            )
    yield ids
    async with admin_engine.begin() as conn:
        for tid in ids:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


@pytest_asyncio.fixture
async def engine():
    eng = build_engine(APP_URL)
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await eng.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield eng
    await eng.dispose()


@asynccontextmanager
async def _as(engine, tenant_id: str, *, locale: str = "es"):
    """An HTTP client bound to one tenant, with the RLS context really set."""
    factory = build_session_factory(engine)
    principal = Principal(f"u-{tenant_id}", "u@example.test", tenant_id, MemberRole.OWNER, locale)

    async def _session():
        async with factory() as session:
            await set_tenant_context(session, tenant_id)
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def _principal():
        return principal

    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    transport = httpx2.ASGITransport(app=app)
    try:
        async with httpx2.AsyncClient(transport=transport, base_url="http://test/v1") as http:
            yield http
    finally:
        app.dependency_overrides.clear()


async def _drone(client, tag: str) -> str:
    r = await client.post(
        "/equipment",
        json={
            "category": "DRONE_STAB",
            "brand": "DJI",
            "model": f"Mini 4 Pro {tag}",
            "serial": f"SN-{tag}",
            "weight_g": 249,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _flight(client, equipment_id: str, *, day: int = 15, **extra) -> dict:
    body = {
        "equipment_id": equipment_id,
        "flown_on": f"2026-09-{day:02d}",
        "start_time": "18:05",
        "end_time": "18:32",
        "place": "La Magdalena",
        "activity": "Plano de apertura",
        "pilot_name": "Lucía Ortega",
        "notes": "Sin novedad",
        **extra,
    }
    r = await client.post("/flights", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _rows(body: str) -> list[dict]:
    # `utf-8-sig` on the way in, because the route writes the BOM Excel needs.
    return list(csv.DictReader(io.StringIO(body.lstrip("﻿"))))


# --- F1 · the sheet of one flight ---------------------------------------------


async def test_the_sheet_route_answers_a_pdf_named_after_the_flight(tenants, engine) -> None:
    async with _as(engine, tenants[0]) as client:
        flight = await _flight(client, await _drone(client, "a1"))
        r = await client.get(f"/flights/{flight['id']}/sheet")

    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "hoja-de-vuelo-2026-09-15" in r.headers["content-disposition"]
    # Never cached: the sheet is a projection of a row somebody can correct a
    # minute later, and serving yesterday's is the failure it exists to avoid.
    assert r.headers["cache-control"] == "no-store"
    assert "no es un registro oficial" in PdfReader(io.BytesIO(r.content)).metadata.subject


async def test_the_sheet_carries_the_aircraft_the_row_points_at(tenants, engine) -> None:
    """The join, exercised: the model and the serial number are not on `flights`,
    they come from `equipment`, and a sheet that printed them empty would look
    exactly like a flight whose aircraft nobody filled in."""
    async with _as(engine, tenants[0]) as client:
        flight = await _flight(client, await _drone(client, "a2"))
        r = await client.get(f"/flights/{flight['id']}/sheet")

    text_of = re.sub(
        r"\s+", " ", "".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
    )
    assert "Mini 4 Pro a2" in text_of
    assert "SN-a2" in text_of
    assert "Lucía Ortega" in text_of


async def test_the_sheet_of_a_flight_of_ANOTHER_studio_is_a_404(tenants, engine) -> None:
    """Not a 403 and not an empty PDF: the row does not exist for whoever asks.

    This is the assertion the whole file is for. The flight is real, its id is
    valid and the only thing between the two studios is the frontier.
    """
    async with _as(engine, tenants[1]) as other:
        theirs = await _flight(other, await _drone(other, "b1"))

    async with _as(engine, tenants[0]) as mine:
        # Mine first, in the same client: without this the test passes for the
        # wrong reason the day the route stops existing, and a 404 everywhere
        # looks exactly like isolation working.
        mine_flight = await _flight(mine, await _drone(mine, "b2"))
        assert (await mine.get(f"/flights/{mine_flight['id']}/sheet")).status_code == 200
        r = await mine.get(f"/flights/{theirs['id']}/sheet")
    assert r.status_code == 404, r.text


# --- F2 · the CSV of the whole logbook ----------------------------------------


async def test_the_csv_carries_every_column_of_the_row_and_of_what_it_points_at(
    tenants, engine
) -> None:
    """«Todas las columnas» is the requirement, so the assertion is the list.

    Written out one by one on purpose: the point of this export is that nothing
    the customer typed stays behind, and a test that only counted columns would
    pass while one of them quietly stopped being written.
    """
    async with _as(engine, tenants[0]) as client:
        equipment_id = await _drone(client, "c1")
        await _flight(client, equipment_id)
        r = await client.get("/flights/export.csv")

    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "libro-de-vuelo-" in r.headers["content-disposition"]

    rows = _rows(r.text)
    assert len(rows) == 1
    row = rows[0]
    for column in (
        "flight_id",
        "flown_on",
        "start_time",
        "end_time",
        "duration_min",
        "place",
        "activity",
        "pilot_name",
        "notes",
        "equipment_id",
        "aircraft_brand",
        "aircraft_model",
        "aircraft_serial",
        "aircraft_registration",
        "shoot_id",
        "shoot_date",
        "project_title",
        "location_id",
        "location_name",
        "location_lat",
        "location_lon",
        "log_source",
        "log_filename",
        "track_points",
        "max_altitude_m",
        "max_distance_m",
        "track_polyline",
        "created_at",
        "updated_at",
    ):
        assert column in row, f"the column `{column}` is not in the export"

    assert row["flown_on"] == "2026-09-15"
    assert row["duration_min"] == "27"
    assert row["pilot_name"] == "Lucía Ortega"
    assert row["aircraft_model"] == "Mini 4 Pro c1"
    assert row["aircraft_serial"] == "SN-c1"
    # A flight belonging to no shoot is the ordinary case; it comes out empty,
    # not absent and not invented.
    assert row["shoot_id"] == ""


async def test_the_header_does_not_change_with_the_readers_language(tenants, engine) -> None:
    """The header row is a column NAME, not copy.

    Somebody writes a formula against `duration_min` and re-reads the file six
    months later; a header that changes with the account's language is a contract
    that breaks on a setting nobody connected to it. The button that opens this
    file IS copy and is translated; the file's first line is not.
    """
    async with _as(engine, tenants[0]) as client:
        await _flight(client, await _drone(client, "c2"))
        spanish = await client.get("/flights/export.csv")

    # The same studio, read by somebody whose account is in English.
    async with _as(engine, tenants[0], locale="en") as client:
        english = await client.get("/flights/export.csv")

    # Both really answered, so this cannot pass by two identical failures.
    assert spanish.status_code == 200 and english.status_code == 200
    assert spanish.text.splitlines()[0] == english.text.splitlines()[0]
    assert "flight_id" in spanish.text.splitlines()[0]


async def test_a_FREE_studio_gets_every_row_it_typed(tenants, engine) -> None:
    """No plan gate, and it is the decision and not an omission.

    `entitlements.py` says the logbook is free on every plan; #241 adds that its
    way OUT is free too. Rationing somebody's own data is precisely the behaviour
    this product differentiates itself from, and a quota here would be a quota
    that protects us from no spending — `csv` is in the standard library, there
    is no model, no third party and no bucket.
    """
    async with _as(engine, tenants[0]) as client:
        equipment_id = await _drone(client, "c3")
        for i in range(MANY):
            await _flight(client, equipment_id, day=(i % 28) + 1)
        r = await client.get("/flights/export.csv")

    assert len(_rows(r.text)) == MANY


async def test_the_export_never_crosses_the_tenant_frontier(tenants, engine) -> None:
    """Two studios, one statement over five tables. The shape the issue warns of.

    What is asserted is what must NOT be there: not a row count, which would pass
    the day the other studio happens to have the same number of flights, but the
    other studio's own aircraft, serial number and pilot — data that identifies
    a person and where they were.
    """
    async with _as(engine, tenants[1]) as other:
        equipment_id = await _drone(other, "zz")
        await _flight(other, equipment_id, pilot_name="Piloto Ajeno", place="Cabo Mayor")

    async with _as(engine, tenants[0]) as mine:
        await _flight(mine, await _drone(mine, "mm"))
        r = await mine.get("/flights/export.csv")

    body = r.text
    assert "Mini 4 Pro mm" in body, "the export did not even return its own rows"
    for leaked in ("Mini 4 Pro zz", "SN-zz", "Piloto Ajeno", "Cabo Mayor"):
        assert leaked not in body, f"«{leaked}» belongs to the other studio and it is in the export"
    assert len(_rows(body)) == 1


async def test_the_book_goes_out_as_a_stream_and_not_as_one_buffer(tenants, engine) -> None:
    """More than one chunk's worth of CSV, and it comes out whole and streamed.

    «Streaming» is not decoration here: a studio with ten years of flights must
    never have its whole book in this process's memory. What can be ASSERTED
    about that through an in-process transport is narrow — it coalesces the
    chunks, so counting them proves nothing — but one thing survives it: a
    streamed response carries **no `Content-Length`**, because the length is not
    known when the headers go out. The day somebody replaces this with a plain
    `Response(body)` the header appears and this fails, which is exactly the
    regression worth catching.

    The rows are made fat on purpose so the write crosses `EXPORT_CHUNK` several
    times: that is the branch that drains the buffer mid-loop, and with small
    rows it never runs.
    """
    fat = "x" * 5000
    async with _as(engine, tenants[0]) as client:
        equipment_id = await _drone(client, "c4")
        for i in range(20):
            await _flight(client, equipment_id, day=(i % 28) + 1, notes=fat)
        async with client.stream("GET", "/flights/export.csv") as r:
            assert r.status_code == 200
            assert "content-length" not in r.headers, "the export was buffered before being sent"
            body = b"".join([chunk async for chunk in r.aiter_bytes()]).decode("utf-8")

    rows = _rows(body)
    assert len(rows) == 20
    assert all(row["notes"] == fat for row in rows), "a row was cut where the buffer was drained"


async def test_an_empty_logbook_is_a_header_and_not_a_404(tenants, engine) -> None:
    """A studio that has typed nothing gets the file with its columns.

    A 404 there would read as «this is broken» in front of somebody who is
    checking, before trusting us with years of hours, that they can get them out.
    """
    async with _as(engine, tenants[0]) as client:
        r = await client.get("/flights/export.csv")
    assert r.status_code == 200
    assert _rows(r.text) == []
    assert "flight_id" in r.text.splitlines()[0]


# --- what must not happen to the file ------------------------------------------


def test_the_header_and_the_statement_cannot_drift_apart() -> None:
    """One list names the columns, another selects them, and they are written
    forty lines apart.

    Add a column to the `SELECT` and forget the header and every value from that
    point on shifts one place to the left: `notes` under `pilot_name`, dates
    under names, **with no error anywhere** — a CSV does not check itself. The
    row assertions above catch it for the six fields they name; this catches it
    for all of them, and it needs no database.
    """
    from aerset_api.routes.logbook import EXPORT_COLUMNS, _export_statement

    selected = _export_statement("whoever").selected_columns
    assert len(EXPORT_COLUMNS) == len(selected), (
        f"the header names {len(EXPORT_COLUMNS)} columns and the query selects {len(selected)}"
    )


def test_nothing_that_is_exported_is_left_in_a_bucket() -> None:
    """The export names people and says where they were, so it does not linger.

    The flight manual DOES leave an ephemeral copy in the store (see
    `routes/shoots.py`), and that is the right call for a compilation of
    documents the tenant already uploaded. This is not that: a whole logbook is a
    record of who was at which coordinate at what time, and the rule it follows
    is `flightlog.py`'s — the source CSV is stored nowhere, and neither is what
    comes out. It is generated per request and it goes to the wire.

    A textual guard, with the same blind spot every textual guard in this
    repository has written down: it sees a name, not a path. What it stops is the
    ordinary way this would come back — somebody reaching for `get_storage` in
    these two places because the manual next door does.

    **It is scoped to the FUNCTIONS since 2026-09-08, and the narrowing is the
    finding.** It used to read the whole of `routes/logbook.py`, which was the
    same thing while the only file that module ever saw was a CSV it refused to
    keep. The DJI half (#242) put a legitimate `put` in that module — the record
    is parked in the bucket because the reading happens minutes later in another
    process — so a file-wide grep would have had to be deleted or excused, and
    both of those lose the guarantee. Reading the source of the two functions
    that BUILD the export, and the sheet module whole, keeps exactly the rule
    that was written: what comes out of these two doors is generated per request
    and goes to the wire.
    """
    from aerset_api.routes import logbook

    bodies = {
        f"logbook.{fn.__name__}": inspect.getsource(fn)
        for fn in (logbook.export_logbook, logbook._export_statement, logbook._cell)
    }
    bodies["flight_sheet.py"] = (
        Path(__file__).resolve().parents[1] / "src/aerset_api/flight_sheet.py"
    ).read_text(encoding="utf-8")
    # `flight_sheet` the ROUTE as well: it is in `logbook.py` and it is the other
    # door this rule is about.
    bodies["logbook.flight_sheet"] = inspect.getsource(logbook.flight_sheet)

    for where, body in bodies.items():
        # Only outside comments and docstrings: this rule has to be explainable
        # in prose in the very place it constrains.
        code = re.sub(r"#.*", "", body)
        code = re.sub(r'"""(?:.|\n)*?"""', "", code)
        for forbidden in ("get_storage", "build_key", "storage.put", "_storage("):
            assert forbidden not in code, f"{where} reaches for the store: `{forbidden}`"
