# SPDX-License-Identifier: AGPL-3.0-or-later
"""The six VOLMET stations: the figures, the notation, and «nearest».

A curated constant crossed against ITSELF proves nothing — it would assert that
the file contains what the file says it contains, which is true of any file. So
every property here is anchored on something the constant does not control:

  1. **The six frequencies are transcribed AGAIN, by hand, into this file**, from
     `docs/decisiones/metar-taf-dossier.md` §4 — the reading of AIP España GEN
     3.5 §7, AIRAC AMDT 07/26, WEF 06-AUG-26. That duplication is the point: the
     day somebody «corrects» a digit in `volmet.py`, this test names the station
     and both figures instead of going green. It is the discipline of migration
     0064 in a test — a frequency nobody verified is what that flag exists to
     prevent, and here what is on the other side is a radio somebody tunes.
  2. **The notation is crossed with `routes/geo.py::_frequency_notation`**, which
     is the rule this repository already had and already verified against the 20
     CTRs that publish a frequency. Two forms of one fact, crossed — the pattern
     of migrations 0055 and 0090. It is run BOTH ways: with the AIP's marking,
     which is what the product serves, and WITHOUT it, where only the decimals
     decide. The second is the dossier's own measurement reproduced: the document
     and `_CHANNEL_833_TAILS` agree without having consulted each other, and that
     agreement is the evidence that the six figures were read and not guessed.
  3. **The coordinates are crossed against the `aerodromes` table**, which is
     where they came from. They live in `volmet.py` as a copy because
     `shared-domain` cannot query, and a copy nobody crosses is a copy that
     drifts. Skipped —never silently passed— when the database is unreachable.
  4. **«Nearest» is pinned on two real points**, with the figure measured rather
     than asserted loosely. See the Cantabria case below: it is the one that
     shows why the caveat exists.

Needs the local stack for (3) and for the route: `docker compose up -d postgres`
and `alembic upgrade head`.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.geo import _CHANNEL_833_TAILS, _frequency_notation
from aerset_domain import volmet
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The table of the dossier, TRANSCRIBED AGAIN by hand: station, call sign,
#: frequency and the notation column exactly as the AIP prints it. If this ever
#: disagrees with `volmet.STATIONS`, one of the two has been edited without the
#: document in front of it, and the failure says which figure moved.
#:
#: Source: AIP España · GEN 3.5 · apartado 7 «SERVICIO VOLMET» · páginas GEN
#: 3.5-36 a GEN 3.5-38 · AIRAC AMDT 07/26 · WEF 06-AUG-26, read 2026-08-25.
AIP_TABLE = (
    ("MADRID", "Madrid VOLMET A3E", "126.205", "C"),
    ("BARCELONA", "Barcelona VOLMET A3E", "127.605", "C"),
    ("ALICANTE", "Alicante VOLMET A3E", "126.005", "C"),
    ("SANTIAGO", "Santiago VOLMET A3E", "126.605", "C"),
    ("SEVILLA", "Sevilla VOLMET A3E", "128.380", "C"),
    ("LAS PALMAS", "Las Palmas VOLMET A3E", "126.200", "MHz"),
)

#: The mapping name → location indicator, which is OURS and not the AIP's. Also
#: transcribed here, because it is the derivation the dossier requires to be
#: written down as such: the document prints names and nothing else.
OUR_ICAO = {
    "MADRID": "LEMD",
    "BARCELONA": "LEBL",
    "ALICANTE": "LEAL",
    "SANTIAGO": "LEST",
    "SEVILLA": "LEZL",
    "LAS PALMAS": "GCLP",
}


# ---------------------------------------------------------------------------
# 1 · The figures
# ---------------------------------------------------------------------------


def test_the_six_frequencies_are_the_ones_verified_against_the_aip():
    """Station by station, against the hand transcription above."""
    assert len(volmet.STATIONS) == 6, "the AIP publishes six VOLMET stations"
    actual = tuple((s.name, s.call_sign, s.frequency, s.aip_marking) for s in volmet.STATIONS)
    assert actual == AIP_TABLE, (
        "a VOLMET figure moved. If the AIP moved it, this transcription and the "
        "AIRAC amendment in `volmet.VINTAGE` move together, and `REVIEWED_AT` "
        "with them."
    )


def test_every_station_carries_its_provenance_and_its_derivation():
    """0064's discipline, applied to what is CITED and what is DERIVED."""
    assert volmet.SOURCE_URL.startswith("https://aip.enaire.es/")
    assert "AIRAC AMDT 07/26" in volmet.VINTAGE
    assert volmet.REVIEWED_AT.isoformat() == "2026-08-25"
    for s in volmet.STATIONS:
        # Transcribed: the AIP prints these three identically on all six rows.
        assert s.schedule == "H24"
        assert s.broadcast == "CNS"
        assert s.aerodromes_broadcast, f"{s.name} broadcasts somebody's report"
        # Derived: the indicator is ours, so it has to say why it is that one.
        assert s.icao == OUR_ICAO[s.name]
        assert s.icao_reasoning, (
            f"{s.name}: the AIP prints no location indicator, so this mapping is "
            "ours and has to carry the reasoning that produced it"
        )


def test_the_aerodromes_broadcast_are_names_and_never_indicators():
    """The AIP's own spelling, kept. `Madrid-Barajas`, not `LEMD`.

    Mapping that column would be one derivation per name, none of them needed to
    answer «what will I hear on this frequency» — and it is the column where the
    dossier's warning bites hardest, because a list of four-letter codes reads as
    if the document had published them.
    """
    for s in volmet.STATIONS:
        for named in s.aerodromes_broadcast:
            assert not (len(named) == 4 and named.isupper() and named.isalpha()), (
                f"{s.name}: «{named}» looks like an ICAO indicator, and the AIP "
                "prints names in that column"
            )


# ---------------------------------------------------------------------------
# 2 · The notation, crossed with the rule this repository already had
# ---------------------------------------------------------------------------


def test_the_derived_notation_agrees_with_frequency_notation():
    """`volmet.notation_of` and `geo._frequency_notation`, over the same values.

    The product serves what `notation_of` says; what the two frequency tables of
    that same screen serve is what `_frequency_notation` says. Two spellings of
    one fact on one screen is how «126.205 MHz» ends up printed next to «126.205
    canal», so they are crossed rather than trusted.
    """
    for s in volmet.STATIONS:
        ours = volmet.notation_of(s.aip_marking)
        theirs = _frequency_notation(s.frequency, s.aip_marking)
        assert ours == theirs, f"{s.name}: {ours} here, {theirs} in routes/geo.py"


def test_the_decimals_alone_reach_the_same_verdict():
    """The dossier's measurement, reproduced: five CHANNEL and one MHZ.

    With the AIP's marking dropped, `_frequency_notation` falls back to the
    decimals — the 8.33 kHz designator tails this repository verified against the
    20 CTRs that publish a frequency. It answers the same for all six, which is
    what says the figures were READ and not supposed: the document and
    `_CHANNEL_833_TAILS` were written without consulting each other.
    """
    for s in volmet.STATIONS:
        by_decimals = _frequency_notation(s.frequency, None)
        assert by_decimals == volmet.notation_of(s.aip_marking), (
            f"{s.name} ({s.frequency}): the AIP marks it {s.aip_marking} and its "
            f"decimals say {by_decimals}"
        )

    channels = [s for s in volmet.STATIONS if volmet.notation_of(s.aip_marking) == "CHANNEL"]
    assert len(channels) == 5
    assert [s.frequency[-2:] for s in channels] == ["05", "05", "05", "05", "80"]
    assert all(f[-2:] in _CHANNEL_833_TAILS for f in (s.frequency for s in channels))
    # And the one the AIP marks in MHz: `00` is deliberately NOT a designator.
    marked_in_mhz = next(s for s in volmet.STATIONS if s.name == "LAS PALMAS")
    assert marked_in_mhz.frequency[-2:] not in _CHANNEL_833_TAILS


def test_an_unknown_marking_is_refused_and_never_guessed():
    """A wrong label on a frequency is worse than a bare number, which is the
    sentence `_frequency_notation` already carries. Here there is no third
    answer to fall back to, so it raises instead of picking one."""
    with pytest.raises(ValueError):
        volmet.notation_of("kHz")


# ---------------------------------------------------------------------------
# 3 · «Nearest», on real points
# ---------------------------------------------------------------------------

#: Santander, the seeded development location. Measured 2026-08-25 with
#: `stations_by_distance`.
SANTANDER = (43.4623, -3.8100)
#: A Coruña.
A_CORUNA = (43.3623, -8.4115)


def test_a_shoot_in_cantabria_gets_madrid_and_santiago_is_close_behind():
    """The case the encargo asks for, and the one that shows why the caveat exists.

    Madrid at **330,7 km** and Santiago at **378,6 km**: forty-eight kilometres
    apart at three hundred, which is well inside what terrain and antenna height
    decide. So the figure is pinned —a silent flip between the two would be a
    change nobody asked for— and the screen says beside it that this is where to
    start listening rather than what will be heard.
    """
    ordered = volmet.stations_by_distance(*SANTANDER)
    assert [m.station.name for m in ordered[:2]] == ["MADRID", "SANTIAGO"]
    assert ordered[0].km == pytest.approx(330.7, abs=0.2)
    assert ordered[1].km == pytest.approx(378.6, abs=0.2)
    assert volmet.nearest_station(*SANTANDER).station.icao == "LEMD"


def test_a_shoot_in_galicia_gets_santiago():
    """The second real point, and the one where distance and coverage plainly
    agree: 51,8 km against Madrid's 511,7."""
    ordered = volmet.stations_by_distance(*A_CORUNA)
    assert ordered[0].station.name == "SANTIAGO"
    assert ordered[0].km == pytest.approx(51.8, abs=0.2)
    assert ordered[1].km > 400, "the next one is half the country away"


def test_all_six_come_back_sorted_and_none_is_dropped():
    """Coverage is line of sight, so a station that is not the nearest is not a
    wrong answer. Returning one would present a distance as if it were
    reception."""
    ordered = volmet.stations_by_distance(*SANTANDER)
    assert len(ordered) == 6
    assert {m.station.name for m in ordered} == {s.name for s in volmet.STATIONS}
    assert [m.km for m in ordered] == sorted(m.km for m in ordered)


# ---------------------------------------------------------------------------
# 4 · The coordinates, crossed against the table they were copied from
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest.mark.asyncio
async def test_the_derived_coordinates_still_match_the_aerodromes_table(owner):
    """`volmet.py` carries a COPY of six rows of `aerodromes`, and this is what
    stops it drifting.

    The copy exists because `shared-domain` may not query — the rule at the top
    of CLAUDE.md — and because a pure module is what makes «nearest» testable
    without a database. What it costs is a second place where a coordinate can be
    wrong, and the answer to that in this repository is not «be careful», it is a
    cross: `test_plan_limits_web.py` for the plan table, `test_brand.py` for the
    tokens, this for the six airports.
    """
    async with owner.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT icao, lat, lon, dataset_vintage FROM aerodromes "
                    "WHERE icao = ANY(:codes)"
                ),
                {"codes": [s.icao for s in volmet.STATIONS]},
            )
        ).all()

    if not rows:  # pragma: no cover - environment guard
        # NOT seeded from a fixture, and on purpose (#285): this cross compares the
        # copy in `volmet.py` with the table the OurAirports IMPORT wrote at
        # `AERODROME_VINTAGE`. Seeding six rows here would mean writing a third copy
        # of those same coordinates and asserting the copy against itself.
        pytest.skip(
            "`aerodromes` is empty (the ephemeral CI database is never imported into): "
            "this compares volmet.py against the OurAirports import of "
            f"{volmet.AERODROME_VINTAGE}, which a seeded copy cannot stand in for — run "
            "`python -m aerset_api.scripts.import_aerodromes`"
        )

    by_icao = {r[0]: r for r in rows}
    for s in volmet.STATIONS:
        assert s.icao in by_icao, (
            f"{s.name} maps to {s.icao}, which is not in our `aerodromes` table — "
            "the derivation the dossier requires cannot be checked against "
            "anything, and «nearest» is measured against a coordinate nobody owns"
        )
        _, lat, lon, vintage = by_icao[s.icao]
        assert float(lat) == pytest.approx(s.lat, abs=1e-6), f"{s.name}: latitude drifted"
        assert float(lon) == pytest.approx(s.lon, abs=1e-6), f"{s.name}: longitude drifted"
        assert str(vintage) == volmet.AERODROME_VINTAGE, (
            f"{s.name}: the table is at {vintage} and the copy says "
            f"{volmet.AERODROME_VINTAGE}. Re-read the six rows before moving the "
            "constant — a vintage that moves on its own is a copy nobody checked."
        )


# ---------------------------------------------------------------------------
# 5 · The route, through the real ASGI stack
# ---------------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch, requires_database):
    """The real stack with the development shortcut on — and a database behind it.

    The route rate-limits per caller (`zones:enaire:*`), and that traffic light is a
    table: with no database the request is a 500 before it reads a single station.
    Sections 1-3 stay pure and keep running anywhere; this fixture is where the
    database becomes a requirement, so the skip lives here and not on the module.

    Both variables, and through `monkeypatch`: `dev_auth_bypass_active` ANDs the
    flag with `environment == "local"`, and pytest walks the files in
    alphabetical order, so a `DEV_AUTH_BYPASS` left set turns red the file that
    checks the default is off. See `test_crew_edit.py`.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


#: The published constant of the development shortcut. The route carries a
#: principal like every other one of this router —see `test_gates_by_role.py`—
#: even though it reads nothing, so the call has to be authenticated.
DEV_AUTH = {"Authorization": "Bearer dev-bypass-token"}


def test_the_route_serves_the_nearest_and_the_other_five_with_their_provenance(client):
    lat, lon = SANTANDER
    r = client.get(f"/v1/geo/volmet?lat={lat}&lon={lon}", headers=DEV_AUTH)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["nearest"]["name"] == "MADRID"
    assert body["nearest"]["value"] == "126.205"
    assert body["nearest"]["notation"] == "CHANNEL"
    assert body["nearest"]["icao"] == "LEMD"
    assert body["nearest"]["call_sign"] == "Madrid VOLMET A3E"
    assert body["nearest"]["content"] == "Informe MET, QNH y TREND"
    assert "Madrid-Barajas" in body["nearest"]["aerodromes_broadcast"]
    assert len(body["others"]) == 5

    # The provenance travels WITH the data, the way a permit rule's does.
    assert body["source_url"] == volmet.SOURCE_URL
    assert body["vintage"] == volmet.VINTAGE
    assert body["reviewed_at"] == "2026-08-25"
    # And the coordinates' source is named apart from the frequencies': one
    # attribution covering two datasets would cover neither honestly.
    assert body["aerodrome_attribution"] == volmet.AERODROME_SOURCE
    assert body["aerodrome_vintage"] == volmet.AERODROME_VINTAGE


def test_the_route_cannot_answer_none(client):
    """A constant of six rows, so there is no empty case for a caller to handle —
    unlike the ENAIRE lookups, where empty has to be told from broken."""
    for lat, lon in ((28.1, -15.45), (39.5, -0.4), (43.4, -8.4)):
        body = client.get(f"/v1/geo/volmet?lat={lat}&lon={lon}", headers=DEV_AUTH).json()
        assert body["nearest"]["value"]
        assert len(body["others"]) == 5


def test_a_coordinate_out_of_range_is_refused(client):
    r = client.get("/v1/geo/volmet?lat=91&lon=0", headers=DEV_AUTH)
    assert r.status_code == 422
