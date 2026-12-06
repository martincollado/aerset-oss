# SPDX-License-Identifier: AGPL-3.0-or-later
"""The route that receives the CSV of a flight log (issue #133).

Two halves, and both matter for different reasons:

- **The gate.** Everything that arrives wrong comes out as a 422 with a message
  in Spanish. A 500 in front of a file a user wrote says the broken thing is
  ours when the broken thing is the file, and it does not say what to do either.
- **What gets written down.** That the endpoint answers 200 proves nothing about
  what ends up in the flight log, so the second half runs against Postgres: it
  creates the flight with what the file measured and then EDITS it, which is
  where the real danger was — a form with no track field cannot delete the only
  copy of the track.

Needs the local stack: `docker compose up -d`. It skips (it never passes in
silence) when the database is not there.
"""

import io
import os
import pathlib
import uuid
from datetime import date, time

import pytest
import pytest_asyncio
from fastapi import UploadFile
from sqlalchemy import text

from aerset_api.routes.logbook import (
    FlightIn,
    FlightLogRef,
    create_flight,
    import_flight_log,
    update_flight,
)
from aerset_domain.enums import EquipmentCategory
from aerset_domain.errors import ValidationFailed
from aerset_domain.flightlog import MAX_BYTES
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import Equipment

#: The same files that test the parser. Only one set, so there are not two
#: truths about what a Litchi CSV looks like.
MUESTRAS = (
    pathlib.Path(__file__).resolve().parents[3]
    / "packages"
    / "shared-domain"
    / "tests"
    / "muestras_vuelo"
)

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)


class _Principal:
    """One of the sixty-odd hand-made principals `language.resolve`'s default
    exists for. It carries a `locale` since 2026-08-24 (issue #226) because the
    route now composes its refusals in the reader's language, and a double that
    could not answer that question would be a double proving the sentence and
    not the CABLE."""

    def __init__(self, tenant_id: str, locale: str = "es") -> None:
        self.tenant_id = tenant_id
        self.locale = locale


class _Request:
    """The only thing the route asks the request for: the declared length."""

    def __init__(self, content_length: int | None = None) -> None:
        self.headers = {} if content_length is None else {"content-length": str(content_length)}


def _file(name: str, data: bytes | None = None) -> UploadFile:
    raw = data if data is not None else (MUESTRAS / name).read_bytes()
    return UploadFile(file=io.BytesIO(raw), filename=name, size=len(raw))


async def _importa(
    name: str,
    data: bytes | None = None,
    declarado: int | None = None,
    locale: str = "es",
):
    # `None` for the session, and it is an assertion rather than a shortcut: the
    # route gained one with the DJI half (#242), and the CSV half must not touch
    # the database at all — a `csv` read that opened a transaction would be a
    # cost nobody asked for. If this path ever reaches for it, this `None` is
    # what turns that into an `AttributeError` here instead of a query in
    # production. The DJI half is driven over HTTP in `test_dji_import_route.py`.
    return await import_flight_log(
        _Request(declarado), None, _Principal("t-cualquiera", locale), _file(name, data)
    )


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_litchi_comes_out_ready_for_the_form() -> None:
    r = await _importa("litchi_vuelo.csv")
    assert r.source == "LITCHI" and r.source_name == "Litchi"
    assert r.flown_on == date(2026, 5, 14)
    # Seconds out: `input type="time"` rejects them without `step`, and the field
    # is left EMPTY without giving any error (the trap already written down on
    # the flights screen).
    assert r.start_time == time(18, 42) and r.end_time == time(18, 47)
    assert r.duration_min == 6
    assert r.times_are_utc is False
    assert r.max_altitude_m == 118
    assert r.polyline and r.track_points == 22
    assert r.no_leido == []


@pytest.mark.asyncio
async def test_an_airdata_warns_that_the_times_are_utc() -> None:
    r = await _importa("airdata_vuelo.csv")
    assert r.source == "AIRDATA" and r.times_are_utc is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("litchi_mision.csv", None, "misión de waypoints"),
        ("vacio.csv", b"", "vacío"),
        ("foto.csv", b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 300, "binarios"),
        ("agenda.csv", b"nombre,telefono\nAna,600\n", "No reconocemos"),
    ],
)
async def test_anything_crooked_is_a_422_with_a_message_and_never_a_500(
    name: str, data: bytes | None, expected: str
) -> None:
    with pytest.raises(ValidationFailed) as failure:
        await _importa(name, data)
    assert failure.value.status_code == 422
    assert expected in str(failure.value)


@pytest.mark.asyncio
async def test_a_huge_file_is_rejected_by_what_the_request_declares() -> None:
    """The first of the three floors: Starlette has already dumped the multipart
    to disk by the time this function exists, so waiting to read it is writing
    the whole thing."""
    with pytest.raises(ValidationFailed, match="supera 20 MB"):
        await _importa("enorme.csv", b"latitude,longitude\n", declarado=200 * 1024 * 1024)


@pytest.mark.asyncio
async def test_a_huge_file_that_LIES_about_its_size_too() -> None:
    """The second floor, which is the one that really protects: the header can
    lie, the bounded read cannot."""
    oversized = b"latitude,longitude,altitude(m),time(millisecond)\n" + b"x" * (MAX_BYTES + 1)
    assert len(oversized) > MAX_BYTES
    with pytest.raises(ValidationFailed, match="supera 20 MB"):
        await _importa("mentiroso.csv", oversized, declarado=1_000)


# ---------------------------------------------------------------------------
# What gets written down
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def tenant():
    tid = f"t-log-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest.mark.asyncio
async def test_what_the_file_measured_is_stored_and_an_edit_does_not_take_it_away(
    tenant, session_factory
) -> None:
    proposal = await _importa("litchi_vuelo.csv")

    async with session_factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        principal = _Principal(tenant)
        drone = Equipment(
            tenant_id=tenant,
            category=EquipmentCategory.DRONE_STAB,
            model="Mini 4 Pro",
            weight_g=249,
        )
        session.add(drone)
        await session.flush()

        created_doc = await create_flight(
            FlightIn(
                equipment_id=drone.id,
                flown_on=proposal.flown_on,
                start_time=proposal.start_time,
                end_time=proposal.end_time,
                duration_min=proposal.duration_min,
                place="Cabo Mayor",
                log=FlightLogRef(
                    source=proposal.source,
                    filename=proposal.filename,
                    polyline=proposal.polyline,
                    points=proposal.track_points,
                    max_altitude_m=proposal.max_altitude_m,
                    max_distance_m=proposal.max_distance_m,
                ),
            ),
            session,
            principal,
        )
        assert created_doc.log_source == "LITCHI"
        assert created_doc.log_filename == "litchi_vuelo.csv"
        assert created_doc.track_polyline == proposal.polyline
        assert created_doc.track_points == 22
        assert created_doc.max_altitude_m == 118
        assert created_doc.duration_min == 6

        # And now the usual correction: the pilot fixes the place. The form has
        # NO track field, so if the file's block travelled in this body, the
        # track would go with the correction — and there is no copy anywhere,
        # because the CSV is not stored.
        editado = await update_flight(
            created_doc.id,
            FlightIn(
                equipment_id=drone.id,
                flown_on=proposal.flown_on,
                start_time=proposal.start_time,
                end_time=proposal.end_time,
                duration_min=proposal.duration_min,
                place="Faro de Cabo Mayor",
            ),
            session,
            principal,
        )
        assert editado.place == "Faro de Cabo Mayor"
        assert editado.track_polyline == proposal.polyline
        assert editado.log_source == "LITCHI"
        assert editado.max_altitude_m == 118

        await session.rollback()


@pytest.mark.asyncio
async def test_a_typed_flight_does_not_pretend_to_come_from_any_file(
    tenant, session_factory
) -> None:
    """`NULL` in the block means «a person wrote this», which is the state of
    every row before 0062 and is still legitimate."""
    async with session_factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        principal = _Principal(tenant)
        drone = Equipment(
            tenant_id=tenant, category=EquipmentCategory.DRONE_FPV, model="Avata 2", weight_g=377
        )
        session.add(drone)
        await session.flush()

        created_doc = await create_flight(
            FlightIn(equipment_id=drone.id, flown_on=date(2026, 5, 1), duration_min=12),
            session,
            principal,
        )
        assert created_doc.log_source is None
        assert created_doc.track_polyline is None
        await session.rollback()


# ---------------------------------------------------------------------------
# The language of the refusal (issue #226)
# ---------------------------------------------------------------------------
#
# What is asserted here is the CABLE and not the sentence. The twelve templates
# are pinned against a hand-transcribed Spanish baseline in
# `packages/shared-domain/tests/test_refusal_catalogue.py`, and pinning them
# again would prove the catalogue twice and the plumbing not at all. What only
# this file can show is that the route hands `principal.locale` down — through
# the pre-check that never reaches the parser, and through the parser itself.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "payload", "spanish", "english"),
    [
        ("vacio.csv", b"", "vacío", "empty"),
        ("agenda.csv", b"nombre,telefono\nAna,600\n", "No reconocemos", "do not recognise"),
        (
            "foto.csv",
            b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 64,
            "binarios",
            "binary",
        ),
    ],
)
async def test_the_refusal_comes_out_in_the_readers_language(
    name: str, payload: bytes, spanish: str, english: str
) -> None:
    """The three that go through the PARSER, so the locale has to survive
    `parse_flight_log` and the two helpers it calls."""
    with pytest.raises(ValidationFailed) as es:
        await _importa(name, payload, locale="es")
    assert spanish in str(es.value)

    with pytest.raises(ValidationFailed) as en:
        await _importa(name, payload, locale="en")
    assert english in str(en.value)
    assert spanish not in str(en.value)


@pytest.mark.asyncio
async def test_the_size_refusal_travels_too_and_it_never_reaches_the_parser() -> None:
    """The one raised from `Content-Length`, before there is anything to parse.

    It is the reason the route composes that sentence out of the same catalogue
    entry instead of writing its own: two sentences for one fact part company,
    and this one would have parted in a single language.
    """
    with pytest.raises(ValidationFailed) as es:
        await _importa("litchi_vuelo.csv", b"x", declarado=MAX_BYTES * 3, locale="es")
    assert str(es.value) == "El fichero supera 20 MB"

    with pytest.raises(ValidationFailed) as en:
        await _importa("litchi_vuelo.csv", b"x", declarado=MAX_BYTES * 3, locale="en")
    assert str(en.value) == "That file is over 20 MB"


@pytest.mark.asyncio
async def test_a_locale_we_do_not_serve_is_answered_in_the_default() -> None:
    """`language.resolve` folds it and shouts; nothing here may raise over a
    preference that has a perfectly good default."""
    with pytest.raises(ValidationFailed) as fallen:
        await _importa("vacio.csv", b"", locale="de")
    assert "vacío" in str(fallen.value)
