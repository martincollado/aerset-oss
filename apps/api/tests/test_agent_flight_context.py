# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant knows about ONE flight, and about nothing it should not.

Issue **#249**, phase 7. `flight_lookup` composes five sources that only meet at
that level — the row, the events, the `replay.v1` blob, the inventory and the
stored `flight_context.payload` — so what this file pins is the four properties
that composition can lose, plus the one it must never gain.

**1. THE PILOT'S OWN POSITION NEVER TRAVELS, and it is checked as a PROPERTY and
not as an absence in one payload.** `pilot_blob` is a column of the very table
this tool reads, and #243 decided it is the owner's and the importer's and
nobody else's; an assistant answer is read by whoever asked and there is no
principal here to check it against. So the guard is textual over the module —
that column may not appear in any statement of it — because a payload that
happens not to carry it today is one field away from carrying it tomorrow.

**2. An event carries the figure that makes it answerable.** «Why did the RTH
fire» is the code plus the charge the aircraft had AT THAT SAMPLE, and the sample
taken is the last one at or before the event and never the nearest — an event and
the sample after it are separated by whatever the event caused.

**3. A description that matches more than one flight returns the CANDIDATES.**
Picking the first would answer about somebody else's afternoon with complete
confidence, which is the failure this tool cannot recover from.

**4. A context section that could not be consulted repeats its REASON.** «Not on
record» and «there is none» are two different facts and the second is a
completeness claim about a set we do not own (#223).

**And the frontier**: a flight of another studio is not reachable, which is
`tools.py`'s whole design — there is no argument to put another tenant in — but
the composition walks four tables hanging off each other, and that is the shape
where the frontier goes down without raising anything (`routes/replay.py`).

It skips —never silently passes— when Postgres is not reachable.

**And it OWNS the studios it makes (wave 79).** Until 2026-09-12 it cleaned by prefix
—`DELETE FROM flights WHERE tenant_id LIKE 'look-%'` and the same over `equipment`—
and removed no studio at all, which cost two things that were measured. The first:
`look-…` is a convention and not an owner, so a canary studio of that prefix which
this file never created lost its drone and its flight to one run of one test. The
second: **1.639 `look-…` studios** had piled up in the local database, and these are
rows every platform job walks. Now the studio is REMEMBERED when it is written and
removed by id on the way out, and the cascade takes the flights, the equipment, the
telemetry, the events and the stored context with it — see
`apps/worker/tests/conftest.py`.
"""

from __future__ import annotations

import ast
import datetime
import json
import uuid
from pathlib import Path

import pytest
from owning import owning_factory
from sqlalchemy import text

from aerset_api.agent import flight as flight_module
from aerset_api.agent.flight import MAX_EVENTS, flight_summary
from aerset_api.agent.tools import ToolContext, call_tool
from aerset_domain.djilog import encode_replay

MODULE = Path(flight_module.__file__)


# ---------------------------------------------------------------------------
# 1 · The property that needs no database
# ---------------------------------------------------------------------------


def test_the_pilots_own_series_is_never_selected():
    """`pilot_blob` may not appear in ANY string of this module.

    Read through `ast` so a docstring can explain the rule beside it — the
    discipline `test_no_promises.py` uses on the same tree — and asserted over the
    string literals, which is where a `SELECT` lives. The neighbouring column IS
    selected, so this cannot pass by the module having stopped reading that table.
    """
    tree = ast.parse(MODULE.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]
    assert not [s for s in literals if "pilot_blob" in s], (
        "flight_lookup reads flight_telemetry, and #243 says that column is the "
        "owner's and the importer's — what is never assembled cannot be published"
    )
    assert any("blob" in s and "flight_telemetry" in s for s in literals), (
        "this guard passes vacuously if the module stopped reading flight_telemetry"
    )


# ---------------------------------------------------------------------------
# The database
# ---------------------------------------------------------------------------


@pytest.fixture
async def factory():
    """The session factory, and the register that makes these rows this file's own.

    It is CALLED exactly like the `async_sessionmaker` it replaces, so nothing below
    can tell the difference; what it adds is the list of studios `forget` removes by
    id when the test ends. The probe is the one that separates «no database» from a
    traceback about a missing table.
    """
    async with owning_factory(
        probes=("SELECT 1 FROM flight_context LIMIT 0",),
        reason="Postgres o la migración 0107 no están disponibles",
    ) as owned:
        yield owned


async def _a_studio(factory) -> str:
    """A studio of this file's own, REGISTERED before it is written.

    Registered first and not after the `INSERT`, because a studio that is written and
    not remembered is exactly the debris this stopped: an exception between the two
    statements would leave the row with nobody to remove it.
    """
    tenant = factory.studio(f"look-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.commit()
    return tenant


def _a_replay(points: int = 400) -> bytes:
    """A blob with the three columns this tool quotes, and a battery that falls.

    Ten samples a second over forty seconds, the battery from 100 to 61 — so «the
    charge at t» is a different number at every second and the sample the tool
    picks can be told apart from its neighbours.
    """
    t_ms = [i * 100 for i in range(points)]
    return encode_replay(
        t_ms=t_ms,
        lat=[43.46 + i * 1e-6 for i in range(points)],
        lon=[-3.80 + i * 1e-6 for i in range(points)],
        series={
            "battery": [100 - (i // 10) for i in range(points)],
            "height": [float(i % 50) for i in range(points)],
            "speed": [1.0 for _ in range(points)],
        },
        sample_hz=10.0,
    )


async def _db_today(factory) -> datetime.date:
    """The database's `current_date`, NOT Python's `date.today()`.

    `days_ago` is computed by PostgreSQL (`current_date - flown_on`, UTC on the
    compose image), and this laptop is on Europe/Madrid: between 00:00 and
    02:00 local time the two calendars disagree by one day and a flight seeded
    «yesterday» by Python's clock is «two days ago» by the database's. Seeding
    from the same clock the query reads is what makes the assertion mean
    something at any hour (measured red at 00:41 on 2026-09-14)."""
    async with factory() as session:
        return (await session.execute(text("SELECT current_date"))).scalar_one()


async def _a_flight(
    factory,
    tenant: str,
    *,
    display_name: str,
    place: str,
    flown_on: datetime.date | None = None,
    start_time: datetime.time | None = datetime.time(14, 36),
    events: list[tuple[int, str, str, str, str]] | None = None,
    telemetry: bool = True,
    context: dict | None = None,
) -> str:
    flown_on = flown_on or (await _db_today(factory)) - datetime.timedelta(days=1)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        drone = (
            await session.execute(
                text(
                    "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, "
                    "  status) VALUES (gen_random_uuid(), :t, 'DRONE_STAB', 'DJI', "
                    "'Mini 3 Pro', 'SN-1', 'OPERATIONAL') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        flight = (
            await session.execute(
                text(
                    "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, place, "
                    "  start_time, duration_min, pilot_name, display_name, log_source, "
                    "  max_altitude_m, max_distance_m) "
                    "VALUES (gen_random_uuid(), :t, :e, :d, :p, :st, 22, 'Ana García', "
                    "  :n, 'DJI', 60, 345) RETURNING id"
                ),
                {
                    "t": tenant,
                    "e": drone,
                    "d": flown_on,
                    "p": place,
                    "st": start_time,
                    "n": display_name,
                },
            )
        ).scalar_one()
        if telemetry:
            await session.execute(
                text(
                    "INSERT INTO flight_telemetry (flight_id, tenant_id, sample_hz, "
                    "  point_count, blob) VALUES (:f, :t, 10, 400, :b)"
                ),
                {"f": flight, "t": tenant, "b": _a_replay()},
            )
        for t_ms, kind, severity, code, message in events or []:
            await session.execute(
                text(
                    "INSERT INTO flight_events (id, flight_id, tenant_id, t_ms, kind, "
                    "  severity, code, message) "
                    "VALUES (gen_random_uuid(), :f, :t, :ms, :k, :s, :c, :m)"
                ),
                {
                    "f": flight,
                    "t": tenant,
                    "ms": t_ms,
                    "k": kind,
                    "s": severity,
                    "c": code,
                    "m": message,
                },
            )
        if context is not None:
            await session.execute(
                text(
                    "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
                    "VALUES (:f, :t, 1, CAST(:p AS jsonb))"
                ),
                {"f": flight, "t": tenant, "p": json.dumps(context, ensure_ascii=False)},
            )
        await session.commit()
    return str(flight)


def _ctx(session, tenant: str) -> ToolContext:
    return ToolContext(
        session=session, tenant_id=tenant, embeddings_backend="dev", embeddings_url=""
    )


#: The record's own shape, cut down: an RTH by battery with its `PGoHomeFinish`,
#: a serious link loss, and a mode change. The codes are the ones `djilog` writes.
_RTH_EVENTS = [
    (0, "flight_mode", "info", "EngineStart", "Modo de vuelo: EngineStart"),
    (5_000, "link_loss", "serious", "link_loss", "Se perdió el enlace"),
    (6_000, "link_restored", "info", "link_restored", "Enlace recuperado"),
    (22_000, "flight_action", "warning", "SmartPowerGoHome", "Acción automática: SmartPowerGoHome"),
    (30_000, "flight_action", "warning", "PGoHomeFinish", "Acción automática: PGoHomeFinish"),
]


# ---------------------------------------------------------------------------
# 2 · Resolving the flight somebody named
# ---------------------------------------------------------------------------


async def test_it_finds_the_flight_by_how_a_person_calls_it(factory):
    tenant = await _a_studio(factory)
    await _a_flight(
        factory, tenant, display_name="El de la playa", place="Somo", events=_RTH_EVENTS
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "playa"})
    assert out["found"] is True
    assert out["flight"]["name"] == "El de la playa"
    assert out["flight"]["source"] == "DJI"


async def test_with_no_arguments_it_offers_the_recent_flights_with_their_age(factory):
    """`days_ago` comes out of PostgreSQL, which is what makes «el vuelo de ayer»
    answerable without the model doing arithmetic on a date nobody gave it."""
    tenant = await _a_studio(factory)
    await _a_flight(factory, tenant, display_name="Ayer", place="Somo")
    await _a_flight(
        factory,
        tenant,
        display_name="La semana pasada",
        place="Loredo",
        flown_on=(await _db_today(factory)) - datetime.timedelta(days=7),
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {})
    assert out["found"] is False
    ages = {m["name"]: m["days_ago"] for m in out["matches"]}
    assert ages == {"Ayer": 1, "La semana pasada": 7}


async def test_a_description_that_matches_two_flights_returns_the_candidates(factory):
    """It may NOT pick one: answering about somebody else's afternoon with complete
    confidence is the failure this tool cannot recover from."""
    tenant = await _a_studio(factory)
    await _a_flight(factory, tenant, display_name="Playa por la mañana", place="Somo")
    await _a_flight(factory, tenant, display_name="Playa por la tarde", place="Somo")
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "playa"})
    assert out["found"] is False
    assert len(out["matches"]) == 2
    assert "flight" not in out
    assert "Pregunta" in out["note"]


async def test_an_invented_identifier_is_data_and_not_a_crash(factory):
    """A model invents an id now and then; a 500 inside the loop costs the whole
    answer where a sentence costs a round."""
    tenant = await _a_studio(factory)
    await _a_flight(factory, tenant, display_name="Uno", place="Somo")
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        for bogus in ("no-soy-un-uuid", str(uuid.uuid4())):
            out = await call_tool("flight_lookup", _ctx(session, tenant), {"flight_id": bogus})
            assert out["found"] is False
            assert "error" not in out


# ---------------------------------------------------------------------------
# 3 · The figures that make an event answerable
# ---------------------------------------------------------------------------


async def test_an_event_carries_the_charge_at_ITS_sample(factory):
    """The RTH question, reduced to its arithmetic.

    The blob's battery falls one point a second, so 22 s in it reads 78 — and the
    sample taken has to be the last one AT OR BEFORE the event, never the nearest,
    because an event and the sample after it are separated by whatever the event
    caused.
    """
    tenant = await _a_studio(factory)
    await _a_flight(
        factory, tenant, display_name="El de la playa", place="Somo", events=_RTH_EVENTS
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "playa"})

    rth = next(e for e in out["events"] if e["code"] == "SmartPowerGoHome")
    assert rth["battery_pct"] == 78
    # The clock is the annotated start plus the offset, and both travel.
    assert rth["at"] == "00:22"
    assert rth["clock"] == "14:36:22"
    assert out["battery"]["start_pct"] == 100
    assert out["battery"]["lowest_pct"] == 61


async def test_with_no_start_time_the_events_carry_no_clock_and_it_says_so(factory):
    tenant = await _a_studio(factory)
    await _a_flight(
        factory,
        tenant,
        display_name="Sin hora",
        place="Somo",
        start_time=None,
        events=_RTH_EVENTS,
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "hora"})
    assert all(e["clock"] is None for e in out["events"])
    assert any("no tiene hora de inicio anotada" in n for n in out["notes"])


async def test_a_flight_with_no_telemetry_says_there_is_no_charge_to_quote(factory):
    tenant = await _a_studio(factory)
    await _a_flight(
        factory,
        tenant,
        display_name="Sin telemetría",
        place="Somo",
        telemetry=False,
        events=_RTH_EVENTS,
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "telemetr"})
    assert all("battery_pct" not in e for e in out["events"])
    assert any("no la telemetría" in n for n in out["notes"])


async def test_over_the_cap_the_warnings_survive_and_the_cut_is_declared(factory):
    """The trim is by IMPORTANCE and the result is re-sorted by time.

    The first `MAX_EVENTS` by `t_ms` would cut the flight in half and hide the
    landing, which is where a `SmartPowerGoHome` ends.
    """
    tenant = await _a_studio(factory)
    noise = [(1_000 + i * 10, "photo", "info", "photo", "Foto") for i in range(MAX_EVENTS + 40)]
    late_warning = [(900_000, "flight_action", "warning", "SmartPowerGoHome", "Acción automática")]
    await _a_flight(
        factory, tenant, display_name="Ruidoso", place="Somo", events=noise + late_warning
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "ruidoso"})

    assert len(out["events"]) == MAX_EVENTS
    assert out["event_count"] == len(noise) + 1
    assert any(e["code"] == "SmartPowerGoHome" for e in out["events"]), (
        "the one event worth an answer was trimmed and the photos were kept"
    )
    assert [e["t_ms"] for e in out["events"]] == sorted(e["t_ms"] for e in out["events"])
    assert any("aquí van" in n for n in out["notes"])


# ---------------------------------------------------------------------------
# 4 · The stored context: the reason is REPEATED, never filled in
# ---------------------------------------------------------------------------


async def test_a_section_that_could_not_be_consulted_carries_its_reason(factory):
    tenant = await _a_studio(factory)
    await _a_flight(
        factory,
        tenant,
        display_name="Con contexto",
        place="Somo",
        events=_RTH_EVENTS,
        context={
            "contract": "flight_context.v1",
            "sections": {
                "zones": {
                    "available": True,
                    "reason_key": "flight_context.zones.published_today",
                    "sources": [],
                    "zones": [
                        {"name": f"Zona {i}", "upper": 120, "geometry": {"rings": [[0, 0]] * 500}}
                        for i in range(20)
                    ],
                },
                "notam": {
                    "available": False,
                    "reason_key": "flight_context.notam.not_retrievable_for_past_flights",
                    "sources": [],
                },
            },
        },
    )
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "contexto"})

    notam = out["context"]["sections"]["notam"]
    assert notam["available"] is False
    # The KEY travels beside the SENTENCE: the key is what a log line and a test can
    # be written against, the sentence is what the assistant repeats.
    assert notam["reason_key"] == "flight_context.notam.not_retrievable_for_past_flights"
    assert notam["reason"] and notam["reason"] != notam["reason_key"]

    zones = out["context"]["sections"]["zones"]
    assert zones["available"] is True
    # The polygon is dropped by name and the list says how many it did not carry:
    # a truncation that does not declare itself is a count the model would trust.
    assert "geometry" not in zones["zones"][0]
    assert any(isinstance(z, str) and "más" in z for z in zones["zones"])
    assert any("no consta lo mismo que no hay" in n for n in out["notes"])


async def test_a_flight_with_no_context_says_it_is_not_computed(factory):
    """«Pending» and «unavailable» send the reader to two different places, and only
    one of them is a button — `routes/flight_context.py`'s own distinction."""
    tenant = await _a_studio(factory)
    await _a_flight(factory, tenant, display_name="Sin contexto", place="Somo")
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "sin contexto"})
    assert out["context"] == {"computed": False}
    assert any("no está calculado" in n for n in out["notes"])


async def test_the_voice_note_travels_with_every_answer(factory):
    """It is DATA the model reads, not a rule it only sees in a system prompt that
    competes with the numbers in front of it."""
    tenant = await _a_studio(factory)
    await _a_flight(factory, tenant, display_name="Uno", place="Somo", events=_RTH_EVENTS)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        out = await call_tool("flight_lookup", _ctx(session, tenant), {"query": "uno"})
    assert "No juzgues el vuelo" in out["notes"][0]


# ---------------------------------------------------------------------------
# 5 · The frontier
# ---------------------------------------------------------------------------


async def test_another_studios_flight_is_not_reachable_by_id(factory):
    """There is no argument to put another tenant in — that is `tools.py`'s design —
    but this composition walks four tables hanging off each other, which is the
    shape where a frontier goes down without raising anything."""
    mine = await _a_studio(factory)
    theirs = await _a_studio(factory)
    await _a_flight(factory, mine, display_name="Mío", place="Somo")
    hidden = await _a_flight(factory, theirs, display_name="Suyo", place="Loredo")

    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": mine})
        assert await flight_summary(session, mine, uuid.UUID(hidden)) is None
        out = await call_tool("flight_lookup", _ctx(session, mine), {"flight_id": hidden})
        assert out["found"] is False
        assert all(m["name"] != "Suyo" for m in out["matches"])
        # And the description of THEIR flight finds nothing of ours either.
        by_place = await call_tool("flight_lookup", _ctx(session, mine), {"query": "Loredo"})
        assert by_place["found"] is False
