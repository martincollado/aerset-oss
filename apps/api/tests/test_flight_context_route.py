# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flight context over the real routes, the real database and no network (#244).

`packages/shared-domain/tests/test_flight_context.py` proves the arithmetic and the
vocabulary. This file proves the four things only a database, two studios and a
substituted provider can show:

**1. Nothing crosses a studio.** The crossing walks `flights`,
`flight_telemetry`, `flight_events`, `flight_context` and `protected_areas` — the
shape `test_logbook_export.py` was written for, where the frontier goes down
**without raising anything**. Two studios are alive at once and the assertions are
on ABSENCE: the other studio's aircraft, its serial and its coordinate must not
appear in any byte of the answer, and its row must not be readable at all.

**2. A section that could not be consulted says so, and never «nothing found».**
Every provider is driven into failure on purpose, one at a time, and what is
asserted is the KEY of the reason and an EMPTY list beside it — because «no zone is
on record over this track» and «the query broke» are the two answers this feature
exists to keep apart.

**3. The reason is a SENTENCE on the wire and a KEY in the column.** Driven with
two locales over the SAME stored row, which is the only way to show that the row
did not freeze a language.

**4. The two billable calls are counted, and there are exactly two.** Read off
`usage_events` rather than off this file's beliefs, the discipline of
`test_meteo_usage.py`: if somebody adds a third call to Open-Meteo inside one
recompute, the count moves and this falls.

Plus ONE test against the real services, marked `network`, which is what stops all
of the above from being a story about payloads we invented. It skips without a
network and is never silently passed.

It skips —never silently passes— when the database or migration 0107 is not there.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx2
import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from structlog.testing import capture_logs
from test_replay_routes import MINE, THEIRS, make_a_flight

from aerset_api.ratelimit import RateExceeded
from aerset_api.routes import flight_context as route
from aerset_domain.enums import MemberRole
from aerset_domain.flight_context import CONTEXT_CONTRACT, CONTEXT_VERSION, ContextReason
from aerset_domain.messages import FLIGHT_CONTEXT

#: The three RECORDED answers of Open-Meteo's forecast endpoint, read from files rather than
#: written as dicts here (#262). See their own `README.md` for how each one was
#: taken, what was anonymised and why `wind_speed_80m` is not among them.
#:
#: **A dict written in this file agrees with whoever wrote it last**, which is the
#: whole lesson of the `/modelos` incident that `test_wire_field_names.py` exists
#: for: the shape of a provider's answer is a fact about the provider, so it is
#: recorded and not transcribed. It is also what lets an assertion here be about a
#: figure the provider's models produced — 1,87 m/s at 10 m and 2,72 at 100 m for
#: the same hour (22:00 UTC of 2026-08-01) is a wind profile, and no hand-written
#: fixture would have thought to make the second bigger.
ARCHIVE_FIXTURES = Path(__file__).parent / "fixtures" / "open_meteo_archive"


def archive_fixture(name: str) -> dict:
    return json.loads((ARCHIVE_FIXTURES / f"{name}.json").read_text())


#: Migration 0107. Its absence is a SKIP with the migration named, never a pass:
#: a suite that goes green because the schema is not there is the failure mode
#: `CLAUDE.md` records for every test that talks to PostgreSQL.
CONTEXT_TABLE = "flight_context"


@pytest_asyncio.fixture
async def context_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :t"
                ),
                {"t": CONTEXT_TABLE},
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0107 is not applied: run `alembic upgrade head`")
    return black_box_admin_engine


# ---------------------------------------------------------------------------
# The providers, substituted — and COUNTED
# ---------------------------------------------------------------------------

#: A polygon that contains the whole Santander track and nothing near Sevilla, so
#: «the track crossed it» is a real answer and not an artefact of a box round the
#: world. `[lon, lat]` per vertex, which is what ArcGIS emits.
A_ZONE_AROUND_MINE = [
    [[-3.82, 43.45], [-3.79, 43.45], [-3.79, 43.48], [-3.82, 43.48], [-3.82, 43.45]]
]

#: One zone with a ceiling BELOW the general limit, so the height section has to
#: prefer it and name it; the shapes are the ones ENAIRE really publishes.
ZONE_FEATURES = [
    {
        "attributes": {
            "identifier": "ES-Z-0001",
            "name": "CTR SANTANDER",
            "extendedProperties": "REQ_AUTHORIZATION",
            "reasons": "AIR_TRAFFIC",
            "message": "Coordinación con la torre.",
            "lower": 0.0,
            "lowerReference": "AGL",
            "upper": 60.0,
            "upperReference": "AGL",
            "uom": "m",
            "name_authority": "ENAIRE",
            "updateDateTime": "2026-06-08T10:30:47",
        },
        "geometry": {"rings": A_ZONE_AROUND_MINE},
    }
]

#: Verbatim shapes from `NOTAM_UAS_APP_V3`. The first one's period covers a flight
#: on 2026-05-14; the second lapsed in April, which `assess_notam` has to rule out
#: on the REAL window rather than on today's date.
NOTAM_FEATURES = [
    {
        "attributes": {
            "notamId": "V33082/26",
            "itemA": "LEXJ",
            "itemBstr": "01/05/2026 09:00:00",
            "itemCstr": "04/10/2026 23:59:00",
            "itemD": None,
            "itemE": "UNMANNED ACFT WILL TAKE PLACE WI COORD ... CANTABRIA/SANTANDER",
            "itemF": "GND",
            "itemG": "00120M AGL",
        }
    },
    {
        "attributes": {
            "notamId": "V11111/26",
            "itemA": "LEXJ",
            "itemBstr": "01/03/2026 09:00:00",
            "itemCstr": "30/04/2026 23:59:00",
            "itemD": None,
            "itemE": "ALREADY LAPSED BEFORE THE FLIGHT",
            "itemF": "GND",
        }
    },
]

OBSTACLE_FEATURES = [
    {
        "attributes": {
            "NOMBRE": "TORRE ROSALEDA",
            "TYPE": "Antenna",
            "ELEVATION": 96.0,
            "VERTICALEXTENT": 42.0,
            "LIGHTED": 1,
            "MARKED": 0,
        },
        "geometry": {"x": -3.8095, "y": 43.4630},
    }
]


class Providers:
    """Every outgoing GET, answered from a table and counted with its URL.

    It counts because the cost of this feature is a claim in a docstring until
    something measures it, and because the day somebody adds a seventh source the
    count moves and the assertion falls — which is the warning that is wanted.

    Each source can be driven into failure independently (`broken`): a 200 with an
    ArcGIS error body for the ENAIRE services, which is how a missing service really
    answers, and an exception for the rest.
    """

    def __init__(
        self,
        *,
        broken: tuple[str, ...] = (),
        archive_hours: int = 24,
        archive_status: int = 200,
        archive_hour_is_empty: bool = False,
        archive_rate_limited: bool = False,
    ) -> None:
        self.urls: list[str] = []
        self.broken = broken
        self.archive_hours = archive_hours
        #: What the past-day call answers with. 401/402/403 is the provider saying
        #: «not you» — the shape the customer host gives a missing or refused key —
        #: and it must read as a LICENCE and never as an outage. 400 is the provider
        #: naming its own window for the day asked for, which is neither.
        self.archive_status = archive_status
        #: A 200 whose columns are all null: the OTHER way the provider says «not
        #: for this day», and the one that cannot be told from a good answer by
        #: its status code.
        self.archive_hour_is_empty = archive_hour_is_empty
        #: OUR OWN brake, fired inside the single door. Not a provider state at
        #: all, which is exactly why the section must not report it as one.
        self.archive_rate_limited = archive_rate_limited
        #: `(start_date, end_date)` of every past-day call. Kept apart from `urls`
        #: because the day is the ONE parameter that varies per flight, and asking
        #: for the wrong one produces a complete, available answer about another
        #: day — a failure no status code and no field can show.
        self.archive_dates: list[tuple[str, str]] = []
        #: However many samples the elevation request asked for. Set by the client
        #: wrapper before the body is built, because a SHORT answer — N elevations
        #: for M samples — is a real failure mode the route refuses on purpose
        #: rather than pairing by position.
        self._elevations: list[float] = []
        #: The most calls to Open-Meteo that were in flight at the same time.
        #:
        #: **This is the counter that catches a race the assertions cannot.** The two
        #: metered calls share the request's `AsyncSession`, which is not safe for
        #: concurrent use: `record_usage` flushes it, and two flushes at once raise
        #: `Session is already flushing` — one section `unreachable` at random and one
        #: billable call not counted. That is a RACE, so a test that only looked at
        #: the answer could go green by luck; this looks at the shape of the calls.
        self.metered_in_flight = 0
        self.metered_overlap = 0

    def calls_to(self, fragment: str) -> list[str]:
        return [u for u in self.urls if fragment in u]

    def _body(self, url: str) -> dict:
        if "SRV_UAS_ZG_data_V2" in url:
            if "zones" in self.broken:
                return {"error": {"code": 400, "message": "Unable to complete operation"}}
            return {"features": ZONE_FEATURES}
        if "NOTAM_UAS_APP_V3" in url:
            if "notam" in self.broken:
                return {"error": {"code": 400}}
            return {"features": NOTAM_FEATURES}
        if "MapServer/43/query" in url:
            if "obstacles" in self.broken:
                return {"error": {"code": 400}}
            return {"features": OBSTACLE_FEATURES}
        if "/v1/elevation" in url:
            if "terrain" in self.broken:
                raise httpx2.ConnectError("provider down")
            if "terrain_body" in self.broken:
                return TERRAIN_ERROR_BODY
            return {"elevation": self._elevations}
        if "/v1/forecast" in url:
            if "weather" in self.broken:
                raise httpx2.ConnectError("provider down")
            # The RECORDED answer, cut to however many hours this test wants. The
            # figures are the provider's own (the forecast endpoint asked for
            # 2026-08-01, recorded 2026-09-09), so an assertion on a figure is an
            # assertion about a number their models produced for that hour.
            recorded = archive_fixture("available")
            hourly = {
                name: column[: self.archive_hours] for name, column in recorded["hourly"].items()
            }
            # The provider answers for the day it was ASKED for, so the fake stamps
            # the recorded figures with that day rather than with the one they were
            # recorded on. Without this the requested day and the returned stamps
            # never match, the hour lookup always falls back to `hours[0]`, and the
            # assertion that the scalar is the flight's own hour passes vacuously —
            # which is the one thing this section must not do.
            asked = self.archive_dates[-1][0] if self.archive_dates else "2026-08-01"
            hourly["time"] = [f"{asked}T{stamp[11:]}" for stamp in hourly["time"]]
            if self.archive_hour_is_empty:
                # The shape a day outside the window comes back in (and a day still
                # on its way, which is the same shape):
                # the slot exists and carries no figure. Only the columns are
                # blanked — `time` stays, which is what makes it different from a
                # day with no hours at all.
                for name in hourly:
                    if name != "time":
                        hourly[name] = [None] * len(hourly[name])
            return {**recorded, "hourly": hourly}
        if "kp.gfz.de" in url:
            if "kp" in self.broken:
                raise httpx2.ConnectError("provider down")
            return {
                "Kp": [2.667, 1.667, 1.333, 0.667, 0.667, 5.0, 0.667, 0.667],
                "datetime": [f"2026-05-14T{h:02d}:00:00Z" for h in range(0, 24, 3)],
                "status": ["def"] * 8,
                "meta": {"license": "CC BY 4.0", "source": "GFZ Potsdam"},
            }
        raise AssertionError(f"nobody should be calling {url}")

    def client(self):
        counter = self

        class _Response:
            def __init__(self, body: dict, status: int = 200) -> None:
                self._body = body
                self.status_code = status

            def json(self) -> dict:
                return self._body

            def raise_for_status(self) -> None:
                return None

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None, **kwargs):
                counter.urls.append(url)
                if "/v1/forecast" in url and params:
                    counter.archive_dates.append(
                        (str(params.get("start_date")), str(params.get("end_date")))
                    )
                if "/v1/elevation" in url and params:
                    wanted = len((params.get("latitude") or "").split(","))
                    counter._elevations = [12.0 + i for i in range(wanted)]
                metered = "open-meteo" in url
                if metered:
                    counter.metered_in_flight += 1
                    counter.metered_overlap = max(
                        counter.metered_overlap, counter.metered_in_flight
                    )
                try:
                    # A real suspension point, so a `gather` over these two really
                    # interleaves here. Without it the fake would answer without ever
                    # yielding and the overlap would be invisible — a probe that
                    # cannot see the bug it exists for.
                    await asyncio.sleep(0)
                    if "/v1/forecast" in url and counter.archive_rate_limited:
                        # Raised where the real one is raised: inside the single
                        # door, BEFORE the request goes out. A fake that answered
                        # 429 would be testing a shape `_open_meteo` never
                        # produces — it brakes by raising, not by replying.
                        raise RateExceeded("too fast", retry_after=30, limit=300)
                    if "/v1/forecast" in url and counter.archive_status != 200:
                        body = (
                            archive_fixture("no_data")
                            if counter.archive_status == 400
                            else archive_fixture("not_on_the_plan")
                        )
                        return _Response(body, counter.archive_status)
                    if "/v1/elevation" in url and "terrain_body" in counter.broken:
                        return _Response(counter._body(url), 429)
                    return _Response(counter._body(url))
                finally:
                    if metered:
                        counter.metered_in_flight -= 1

        return _Client


@pytest_asyncio.fixture
def providers(monkeypatch):
    def _make(**kwargs):
        outgoing = Providers(**kwargs)
        # `route._client` and NOT `route.httpx2.AsyncClient`: the second replaces the
        # attribute on the shared `httpx2` module, so this file's own ASGI client
        # would be replaced too and the first failure is an `AttributeError` on
        # `post`. See the docstring of `_client`.
        monkeypatch.setattr(route, "_client", outgoing.client())
        return outgoing

    return _make


@contextlib.contextmanager
def _with_the_commercial_key():
    """The ONE condition the weather half needs: a key, so the call leaves on the
    customer host under the commercial licence.

    Until 2026-09-09 there were two, and the second was a switch waiting for a
    plan: the section read the Historical Weather API, which the Standard plan does
    not carry. What was then measured — see `route.OPEN_METEO_PAST_URL` — is that
    the forecast endpoint the plan DOES carry answers past dates itself, about two
    months back, so the switch went and this helper stopped pretending anything:
    it patches the key and nothing else, which is exactly what production has.
    """
    with patch.object(route.get_settings(), "open_meteo_api_key", "test-key"):
        yield


async def _recompute(client, flight_id: str) -> dict:
    response = await client.post(f"/flights/{flight_id}/context/recompute")
    assert response.status_code == 200, response.text
    return response.json()


def _section(body: dict, name: str) -> dict:
    return body["sections"][name]


# ---------------------------------------------------------------------------
# 1 · The round trip
# ---------------------------------------------------------------------------


async def test_a_flight_is_crossed_stored_and_read_back(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c1", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            written = await _recompute(client, made["flight_id"])
        read = await client.get(f"/flights/{made['flight_id']}/context")

    assert read.status_code == 200, read.text
    stored = read.json()
    assert stored["version"] == CONTEXT_CONTRACT
    assert stored["calculation"] == CONTEXT_VERSION
    assert stored["computed_at"] == written["computed_at"], (
        "the response has to carry the instant the DATABASE stamped, or two clocks "
        "describe one fact and part company"
    )
    # The nine sections the migration documents, and nothing missing.
    assert set(stored["sections"]) == {
        "window",
        "track",
        "zones",
        "notam",
        "protected_areas",
        "height",
        "terrain",
        "weather",
        "kp",
    }
    # Six outgoing calls and no more. Counted, not believed.
    assert len(outgoing.urls) == 6, outgoing.urls


async def test_reading_before_anybody_computed_it_is_a_404(
    context_schema, black_box_studios, black_box_engine
) -> None:
    """«Nobody has crossed this flight» and «we crossed it and half of it could not
    be established» are different facts, and only the status code tells them apart
    before the body is read. The screen paints a button for one and a reason for the
    other."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c2", coords=MINE, pilot=False)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await client.get(f"/flights/{made['flight_id']}/context")
    assert response.status_code == 404


async def test_the_stretch_of_the_flight_inside_a_zone_is_reported(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c3", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    zones = _section(body, "zones")
    assert zones["available"] is True
    assert len(zones["zones"]) == 1
    zone = zones["zones"][0]
    assert zone["name"] == "CTR SANTANDER"
    # Assembled and legible, never three loose fields for a screen to recompose.
    assert zone["lower_limit"] == "0 m AGL"
    assert zone["upper_limit"] == "60 m AGL"
    assert zone["samples_inside"] >= 1
    assert zone["segments"], "the track is inside the polygon and no stretch was reported"
    assert zone["segments"][0]["from_index"] == 0
    # ENAIRE's own date for the zone, not ours.
    assert zones["sources"][0]["as_of"] == "2026-06-08T10:30:47"


async def test_the_zones_say_out_loud_that_they_are_TODAYS(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Measured over all 1.678 rows of the layer: ENAIRE publishes no validity
    period per zone. So the section is available AND carries a reason, because
    «the zones published today» and «the zones in force at the hour of the flight»
    are not the same answer."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c4", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    zones = _section(body, "zones")
    assert zones["available"] is True
    assert zones["reason_key"] == ContextReason.ZONES_PUBLISHED_TODAY.value
    assert zones["reason"], "an available section carrying a caveat still needs its words"


# ---------------------------------------------------------------------------
# 2 · The NOTAM, and the honesty of what cannot be recovered
# ---------------------------------------------------------------------------


async def test_the_notam_are_assessed_on_the_FLIGHTS_window_and_the_list_says_it_is_partial(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The heart of #244's NOTAM half.

    One of the two published NOTAMs lapsed on 30/04 and the flight is on 14/05, so
    `assess_notam` has to rule it out on the flight's OWN window — not on today's
    date, which is what the airspace lookup would have used.

    And the section is `available: false` whatever survives, because the feed
    publishes only what is still in force: measured 2026-09-08, 823 NOTAMs and zero
    lapsed. What is here was in force; what expired in between is unrecoverable, and
    saying «here is the list» would close a set we do not own.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c5", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    notam = _section(body, "notam")
    assert notam["available"] is False
    assert notam["reason_key"] == ContextReason.NOTAM_ONLY_STILL_IN_FORCE.value
    assert notam["partial"] is True
    kept = [n["notam_id"] for n in notam["notams"]]
    assert kept == ["V33082/26"], (
        "the one that lapsed before the flight had to be ruled out on the flight's "
        "own window, and the one covering it had to survive"
    )
    assert notam["notams"][0]["lower_text"] == "GND"


async def test_an_unreachable_notam_feed_is_a_DIFFERENT_reason_from_a_partial_list(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c6", coords=MINE, pilot=False)
    providers(broken=("notam",))

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    notam = _section(body, "notam")
    assert notam["available"] is False
    assert notam["reason_key"] == ContextReason.NOTAM_UNREACHABLE.value
    assert notam["notams"] == []


# ---------------------------------------------------------------------------
# 3 · A broken query is never «nothing found»
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("broken", "section", "reason", "empty"),
    [
        ("zones", "zones", ContextReason.ZONES_UNREACHABLE, "zones"),
        ("terrain", "terrain", ContextReason.TERRAIN_UNREACHABLE, "samples"),
        ("weather", "weather", ContextReason.WEATHER_UNREACHABLE, "hours"),
        ("kp", "kp", ContextReason.KP_UNREACHABLE, None),
    ],
)
async def test_a_provider_that_fails_reports_UNAVAILABLE_and_never_an_empty_answer(
    context_schema,
    black_box_studios,
    black_box_engine,
    providers,
    broken,
    section,
    reason,
    empty,
) -> None:
    """The one answer this feature must never give. `geo.py` writes the sentence for
    a point; here it is enumerated over four sources, because with eight sections
    «it fails closed» stops being checkable by reading."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag=f"c7{broken}", coords=MINE, pilot=False)
    providers(broken=(broken,))

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    found = _section(body, section)
    assert found["available"] is False
    assert found["reason_key"] == reason.value
    assert found["reason"], "an unavailable section with no words says nothing on screen"
    if empty is not None:
        assert found[empty] == []


#: The shape Open-Meteo answers a limit with: a 429 and a JSON body that says WHY.
TERRAIN_ERROR_BODY = {"error": True, "reason": "Minutely API request limit exceeded"}


async def test_an_error_body_from_the_terrain_provider_leaves_its_REASON_in_the_log(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """On 2026-10-20 the scheduled network run went red with «open-meteo error body»
    and nothing else, so nobody could tell a rate limit from an outage. The section
    still degrades the same way; what changes is that the line says why."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c7body", coords=MINE, pilot=False)
    providers(broken=("terrain_body",))

    with capture_logs() as logs:
        async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
            with _with_the_commercial_key():
                body = await _recompute(client, made["flight_id"])

    terrain = _section(body, "terrain")
    assert terrain["available"] is False
    assert terrain["reason_key"] == ContextReason.TERRAIN_UNREACHABLE.value
    (line,) = [e for e in logs if e["event"] == "flight_context_terrain_unreachable"]
    assert "Minutely API request limit exceeded" in line["error"], line
    assert "HTTP 429" in line["error"], line


async def test_a_broken_obstacle_layer_does_not_take_the_terrain_with_it(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """They are two services and two answers. An empty obstacle list would not be a
    clear sky either — ENAIRE surveys aerodrome surroundings and one obstacle inside
    5 km of rural León is an unsurveyed sky, not a safe one."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c8", coords=MINE, pilot=False)
    providers(broken=("obstacles",))

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    terrain = _section(body, "terrain")
    assert terrain["available"] is True
    assert terrain["obstacles"]["available"] is False
    assert terrain["obstacles"]["reason_key"] == ContextReason.OBSTACLES_UNREACHABLE.value
    assert terrain["obstacles"]["obstacles"] == []


async def test_a_flight_with_no_position_still_answers_its_window(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """A hand-typed row: no telemetry, no polyline. Seven sections cannot be
    computed and say which fact that is, and the window still answers off the row —
    a screen that showed nothing would look like a failure of ours."""
    tenant = black_box_studios["tenants"][0]
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    async with context_schema.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, "
                "weight_g, status) VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini', :s, 249, "
                "'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant, "s": f"SN-{uuid.uuid4().hex[:6]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6)"
            ),
            {"id": flight_id, "t": tenant, "e": equipment_id},
        )
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        body = await _recompute(client, str(flight_id))

    assert _section(body, "window")["available"] is True
    assert _section(body, "window")["date"] == "2026-05-14"
    for name in ("zones", "notam", "protected_areas", "height", "terrain", "weather", "kp"):
        found = _section(body, name)
        assert found["available"] is False, name
        assert found["reason_key"] == ContextReason.NO_TRACK.value, name
    assert outgoing.urls == [], "with no track there is nothing to ask anybody"


async def test_hours_that_nobody_typed_widen_the_window_and_the_section_says_so(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """`make_a_flight` records no `start_time`, so the window is the whole local day.
    That keeps essentially every NOTAM, which is the honest input for «we do not
    know when» — and it is a widening the operator can undo by typing two times, so
    it is said out loud instead of applied in silence."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="c9", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    window = _section(body, "window")
    assert window["available"] is True
    assert window["reason_key"] == ContextReason.WINDOW_HOURS_NOT_RECORDED.value
    assert window["start"] is None
    # 00:00 local Madrid on 14/05 is 22:00 UTC the day before. The comparison the
    # NOTAM half made really used these instants.
    assert window["start_utc"].startswith("2026-05-13T22:00")


# ---------------------------------------------------------------------------
# 4 · The height, and the half of it that is missing
# ---------------------------------------------------------------------------


async def test_the_limit_is_the_zones_when_the_zone_publishes_a_lower_one(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="ca", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    height = _section(body, "height")
    assert height["limit_m"] == 60.0
    assert height["limit_basis"] == "ZONE"
    assert height["limit_zone"] == "CTR SANTANDER"
    # And the source is ENAIRE's, because the number is theirs. When the basis is
    # our own catalogue there is no provenance row to show, and inventing one would
    # dress our figure as somebody else's.
    assert height["sources"], "a zone's ceiling has to cite the zone's publisher"


async def test_what_the_aircraft_thought_its_limit_was_is_NULL_and_the_reason_says_why(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """`maxAllowedHeight` and `goHomeHeight` are in the DJI record and are not among
    the columns `djilog._SERIES` keeps, so no row of ours holds them. Printing our
    own 120 under a label that says «what the aircraft thought» would be inventing a
    measurement, which is the failure this whole feature is written against."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cb", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    height = _section(body, "height")
    assert height["available"] is True
    assert height["max_allowed_height_m"] is None
    assert height["go_home_height_m"] is None
    assert height["reason_key"] == ContextReason.AIRCRAFT_LIMIT_NOT_RECORDED.value
    # The flags that DO exist come off `flight_events`, and `make_a_flight` writes an
    # `rth` and no `limit_reached`, so all three are false and the count is zero.
    assert height["flags"] == {
        "out_of_limit": False,
        "near_height_limit": False,
        "near_distance_limit": False,
        "limit_reached_events": 0,
    }


async def test_the_flags_of_the_log_are_read_from_the_events(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cc", coords=MINE, pilot=False)
    async with context_schema.begin() as conn:
        for code in ("out_of_limit", "near_height_limit", "near_height_limit"):
            await conn.execute(
                text(
                    "INSERT INTO flight_events (flight_id, tenant_id, t_ms, kind, severity, "
                    "code, message) VALUES (:f, :t, 500, 'limit_reached', 'warning', :c, 'x')"
                ),
                {"f": made["flight_id"], "t": tenant, "c": code},
            )
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    flags = _section(body, "height")["flags"]
    assert flags["out_of_limit"] is True
    assert flags["near_height_limit"] is True
    assert flags["near_distance_limit"] is False
    assert flags["limit_reached_events"] == 3


# ---------------------------------------------------------------------------
# 5 · The weather: the licence first, and two variables the archive does not have
# ---------------------------------------------------------------------------


async def test_with_no_commercial_key_the_weather_refuses_on_the_LICENCE(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """#182: the free tier does not permit what is done with the datum, and what
    this section writes is STORED and served to a paying studio for as long as the
    flight exists. So the refusal is on the licence and the network is never
    touched — asserted by counting, because «we decided not to call» and «we called
    and it failed» look identical in a payload."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cd", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with patch.object(route.get_settings(), "open_meteo_api_key", ""):
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["reason_key"] == ContextReason.WEATHER_NOT_CONTRACTED.value
    assert outgoing.calls_to("/v1/forecast") == [], "the past day was asked for on the free tier"


async def test_the_past_day_is_the_FORECAST_endpoint_and_no_plan_switch_stands_in_the_way(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """THE REAL STATE OF THE WORLD, with the key present and nothing else patched.

    The first version of this section read the Historical Weather API and shipped
    off, behind `OPEN_METEO_ARCHIVE_ENABLED`, waiting for a plan that costs 99
    EUR/month (Professional; the Standard plan #182 pays is 29). Measured on
    2026-09-09 — see `route.OPEN_METEO_PAST_URL` — the forecast endpoint the
    Standard plan carries answers `start_date` in the past itself: 24 of 24 hours
    with all nine variables at 2, 39, 60 and 64 days back. So the switch is gone,
    `Settings` no longer knows it, and with the key alone the section ANSWERS.

    The URL is asserted whole: the free forecast host, which `_open_meteo` rewrites
    to `customer-api.open-meteo.com` and keys — the same door and the same host as
    the live forecast — and nothing named `archive` anywhere in what left.
    """
    from aerset_api.config import Settings

    assert "open_meteo_archive_enabled" not in Settings.model_fields
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cd2", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with patch.object(route.get_settings(), "open_meteo_api_key", "test-key"):
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is True, weather
    assert weather["wind_ms"] is not None
    (url,) = outgoing.calls_to("/v1/forecast")
    assert url == "https://customer-api.open-meteo.com/v1/forecast", url
    assert not outgoing.calls_to("archive"), outgoing.urls


async def test_a_day_the_window_has_let_go_of_is_BEYOND_it_and_recomputing_will_not_help(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The two shapes the provider answers a day too old with, and both mean the
    same thing for a PAST day. Measured 2026-09-09: 131 days back is **HTTP 400**
    «Parameter 'start_date' is out of allowed range from 2026-06-08 to 2026-09-24»
    (`fixtures/open_meteo_archive/no_data.json`), and 66 days back is **HTTP 200
    with the slot present and every column null**.

    This bank's flight is 2026-05-14, months old, so both shapes are the window
    and neither is «not published yet»: a reader told to recompute later would
    recompute forever. The sentence says how far back the window reaches.
    """
    tenant = black_box_studios["tenants"][0]
    for tag, shape in (("cw4", {"archive_status": 400}), ("cw0", {"archive_hour_is_empty": True})):
        made = await make_a_flight(context_schema, tenant, tag=tag, coords=MINE, pilot=False)
        providers(**shape)
        async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
            with _with_the_commercial_key():
                body = await _recompute(client, made["flight_id"])
        weather = _section(body, "weather")
        assert weather["available"] is False, shape
        assert weather["reason_key"] == ContextReason.WEATHER_BEYOND_THE_WINDOW.value, shape
        assert weather["hours"] == []
        assert "dos meses" in weather["reason"], weather["reason"]


async def test_an_EMPTY_slot_for_a_recent_day_is_not_published_yet_and_not_the_window(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The same all-null shape, for a flight flown TODAY: the model runs may not be
    in yet, so the sentence is «recompute later» and never «this day is gone».
    `PAST_EMPTY_IS_THE_WINDOW_AFTER_DAYS` is the line, and the flight is moved to
    today in the row itself because `make_a_flight` writes a fixed May day."""
    from datetime import date

    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cw1", coords=MINE, pilot=False)
    async with context_schema.begin() as conn:
        await conn.execute(
            text("UPDATE flights SET flown_on = :d WHERE id = :id"),
            {"d": date.today(), "id": made["flight_id"]},
        )
    providers(archive_hour_is_empty=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["reason_key"] == ContextReason.WEATHER_DAY_NOT_PUBLISHED.value


@pytest.mark.parametrize("status", [401, 402, 403])
async def test_a_provider_that_says_NOT_YOU_is_a_plan_and_never_an_outage(
    context_schema, black_box_studios, black_box_engine, providers, status
) -> None:
    """The belt for a key the provider refuses (rotated, revoked, or a plan that
    lapsed). Measured 2026-09-09 on the customer host with no key: HTTP 401 with
    `{"error": true, "reason": "API key required…"}`. Reading that as `unreachable`
    would send whoever debugs it to check a service that is perfectly up — the
    misdiagnosis this section is shaped to avoid. The reason has to name the
    licence.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag=f"cd{status}", coords=MINE, pilot=False)
    providers(archive_status=status)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["reason_key"] == ContextReason.WEATHER_NOT_CONTRACTED.value


async def test_the_past_day_leaves_through_the_single_door_on_the_CUSTOMER_host(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """`_open_meteo` is the only door (#191) and its rewrite is what moves the call
    from the free host to `customer-api.open-meteo.com` with the key attached.
    The past-day URL is the FREE forecast host on purpose so that rewrite applies —
    the first version of this section had to name a per-product customer host by
    hand, and a URL that bypasses the rewrite is a call that can leave without the
    licence."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="ce", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])

    past = outgoing.calls_to("/v1/forecast")
    assert len(past) == 1
    assert past[0].startswith("https://customer-api.open-meteo.com/"), past
    assert route.OPEN_METEO_PAST_URL.startswith("https://api.open-meteo.com/"), (
        "the free host, so `_open_meteo`'s rewrite is what puts the key on it"
    )


async def test_the_two_variables_the_archive_does_not_publish_are_null_and_not_asked_for(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Measured: `visibility` and `precipitation_probability` come back with unit
    `undefined` and 24 of 24 hours null. They are forecast-only. Asking for them
    anyway would make a section that answered correctly look half broken, and
    visibility is the one weather threshold in this product with a regulatory
    anchor, so its absence is stated rather than rendered as a blank."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cf", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is True, weather["reason_key"]
    # The figures of the hour the flight STARTED — 22:00 UTC on 13/05, which is
    # 00:00 local on the 14th. See the UTC-day test below for why those two dates
    # are the same instant and why the request carries the first.
    assert weather["at"] == "2026-05-13T22:00"
    assert weather["wind_ms"] == 1.87
    assert weather["gusts_ms"] == 3.6
    assert weather["temperature_c"] == 21.2
    assert weather["visibility_m"] is None
    assert weather["precipitation_probability"] is None
    assert weather["summary"] is None, (
        "a sentence composed here would carry numbers formatted on the server, and "
        "the one place that knows a Spanish decimal takes a comma is `@numbers`"
    )
    assert "visibility" not in outgoing.calls_to("/v1/forecast")[0]


async def test_the_wind_carries_its_DIRECTION_and_the_height_a_drone_flies_at(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The four figures #262 added, and the one that is not 80 m.

    Wind without a direction is half a wind: 1,87 m/s says nothing about whether the
    return leg was into it. And a 120 m ceiling is not a 10 m ceiling, so the figure
    that describes what the aircraft was actually in is the one aloft — **100 m and
    never 80**. The height was chosen while the section read ERA5, which has no 80 m
    level (measured 2026-09-09: unit `undefined`, 0 of 24 hours); the forecast
    endpoint does publish 80 m, and 100 stays anyway because it is the level a drone
    at the top of the open category is in and the one every stored payload carries.

    The two winds of the recorded hour are 1,87 at 10 m and 2,72 at 100 m, which is
    a wind profile and not two numbers: friction slows the surface layer. That is
    the assertion a hand-written fixture would not have thought to make true.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cw", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is True, weather["reason_key"]
    assert weather["wind_direction_deg"] == 106
    assert weather["pressure_hpa"] == 1015.1
    assert weather["wind_ms_aloft"] == 2.72
    assert weather["wind_direction_deg_aloft"] == 73
    assert weather["aloft_m"] == route.ARCHIVE_ALOFT_M == 100
    assert weather["wind_ms_aloft"] > weather["wind_ms"], (
        "the surface layer is slowed by friction, so the recorded profile has more "
        "wind at 100 m than at 10 — if this ever flips, the fixture is not a "
        "reanalysis any more"
    )
    # Every hour of the day carries the same nine columns, so the panel can walk
    # them without asking whether the archive answered this one differently.
    assert len(weather["hours"]) == 24
    assert set(weather["hours"][0]) == {
        "at",
        "wind_ms",
        "gusts_ms",
        "wind_direction_deg",
        "temperature_c",
        "precipitation_mm",
        "cloud_cover_pct",
        "pressure_hpa",
        "wind_ms_aloft",
        "wind_direction_deg_aloft",
    }

    asked = outgoing.calls_to("/v1/forecast")[0]
    assert "wind_speed_80m" not in asked, (
        "the stored payloads carry 100 m and the sheet prints that height; a second "
        "level asked for and never shown would be a figure nobody can compare"
    )
    assert "pressure_msl" not in asked, (
        "two pressures under one panel is how a figure gets compared with the wrong "
        "thing; the sea-level reduction is one derivation away for whoever wants QNH"
    )


async def test_an_hour_the_provider_left_EMPTY_is_unavailable_and_not_eight_dashes(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The way the provider says «not for this day» that a status code cannot tell
    apart from a good answer: **200 with the slot present and every column null**.
    Served as `available` that paints the flight's own hour with eight dashes under
    it, which reads as a lookup that half failed — and the reader cannot tell the
    two apart, which is the one thing this whole feature exists to prevent. Which
    reason it is (the window, or not yet) is the two tests above; this one is that
    it is never `available`.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cz", coords=MINE, pilot=False)
    providers(archive_hour_is_empty=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["wind_ms"] is None
    assert weather["hours"] == []


async def test_our_OWN_brake_is_not_reported_as_a_provider_outage(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """`_open_meteo` brakes by RAISING, before the request leaves (#88), and until
    this that exception fell into the `except Exception` and came out as
    `unreachable` — i.e. the section blamed Open-Meteo for a limit of ours.

    It is the same misdiagnosis this file already refuses to make about the plan,
    pointing the other way, and `_terrain` had already been written apart for it one
    section up. It DEGRADES: the rest of the context is untouched, because a limit
    on one figure may not throw away the zones, the NOTAM and the protected spaces.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cq", coords=MINE, pilot=False)
    providers(archive_rate_limited=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["reason_key"] == ContextReason.WEATHER_RATE_LIMITED.value
    # The whole point of degrading rather than refusing.
    assert _section(body, "zones")["available"] is True
    assert _section(body, "terrain")["available"] is True
    assert _section(body, "kp")["available"] is True


async def test_the_attribution_names_the_LICENCE_and_the_day_it_describes(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Open-Meteo publishes under **CC BY 4.0**, the same condition GFZ's Kp carries,
    and attribution is what the licence asks for — so it travels inside the section
    rather than as a footer somebody may forget to paint, exactly as the Kp's does.

    The DATE is per section and it is the flight's own day, not the day we asked:
    the answer to «when was this true» is the hour the models reconstruct. And the
    source says what KIND of figure this is — the archive of the forecast models'
    own runs, never a station reading (it was «ERA5» while the section read the
    Historical Weather API; the kind of figure is the same, the product is not).
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cy", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    (source,) = _section(body, "weather")["sources"]
    assert "Open-Meteo" in source["name"]
    assert "CC BY 4.0" in source["name"], "the licence is the condition, so it is printed"
    assert "previsión" in source["name"], "it says what kind of figure this is"
    assert "ERA5" not in source["name"], "that is the product the section no longer reads"
    assert source["url"] == "https://open-meteo.com/"
    assert source["as_of"] is not None


async def test_the_archive_is_asked_for_the_UTC_day_of_the_TAKE_OFF(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """`flown_on` is the LOCAL date and the archive is asked in UTC, and for a flight
    near midnight those are two different days.

    This bank's flight is exactly that case, and it was already being relied on one
    section down: it has no hours recorded, so the window opens at **00:00 local on
    14/05, which is 22:00 UTC on 13/05** — the same instant the Kp test picks its
    last three-hour bin with. Asking for the 14th in UTC would return a day that
    does not contain the flight's own hour: 200, twenty-four figures, and a scalar
    from the wrong day printed under the flight's own date. Available, complete and
    about another day, which is the worst answer this section can give.

    One call either way — the date is derived from an instant the window already
    computed — and the section's `as_of` says which day it really describes rather
    than repeating the one on the flight.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cu", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    assert _section(body, "window")["date"] == "2026-05-14", "the LOCAL day of the flight"
    (source,) = _section(body, "weather")["sources"]
    assert source["as_of"] == "2026-05-13", (
        "00:00 local on 14/05 in Spain is 22:00 UTC on 13/05, and the archive is "
        "asked with timezone=UTC — so the UTC day of the take-off is the 13th"
    )
    # And the REQUEST really carried it, which is the half `as_of` alone cannot show:
    # the section could label itself correctly and still have asked for the 14th.
    assert outgoing.archive_dates == [("2026-05-13", "2026-05-13")], outgoing.archive_dates


async def test_the_kp_comes_from_the_archive_and_carries_its_licence_and_citation(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """NOAA's product is a WINDOW — measured at 62 three-hour records, about 7,75
    days — so a flight older than a week has nothing there. GFZ's archive is CC BY
    4.0, and attribution plus the citation are the condition, so both travel inside
    the section instead of being a footer somebody may forget to paint."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cg", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    kp = _section(body, "kp")
    assert kp["available"] is True
    # 00:00 local on 14/05 is 22:00 UTC on 13/05, so the interval that contains the
    # start of the window is the 21:00 one — the LAST of the eight, and the fact that
    # this is not the first is the whole point of picking by hour.
    assert kp["kp"] == 0.667
    assert kp["status"] == "def"
    # A lookup of NOAA's published G scale and never a judgement. 0,667 is below
    # where that scale begins, so `None` is a statement about the scale.
    assert kp["scale"] is None
    names = " ".join(s["name"] for s in kp["sources"])
    assert "GFZ" in names
    assert "10.1029/2020SW002641" in names, "CC BY 4.0 asks for the citation"


async def test_a_missing_kp_value_is_unavailable_and_never_a_quiet_field(
    context_schema, black_box_studios, black_box_engine, providers, monkeypatch
) -> None:
    """GFZ writes `-1.000` for a missing value. Zero is the quietest reading the
    scale has, and `latest_kp` states the rule in one line: never invent a Kp and
    never fall back to zero."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="ch", coords=MINE, pilot=False)
    outgoing = providers()
    original = outgoing._body

    def missing(url: str) -> dict:
        body = original(url)
        if "kp.gfz.de" in url:
            return {**body, "Kp": [-1.0] * 8}
        return body

    monkeypatch.setattr(outgoing, "_body", missing)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    kp = _section(body, "kp")
    assert kp["available"] is False
    assert kp["kp"] is None
    assert kp["reason_key"] == ContextReason.KP_DAY_NOT_PUBLISHED.value


# ---------------------------------------------------------------------------
# 6 · The two billable calls, counted where the provider counts them
# ---------------------------------------------------------------------------


async def test_exactly_two_usage_rows_per_recompute_and_they_name_two_products(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Read off `usage_events` and not off this file's beliefs — the discipline of
    `test_meteo_usage.py`. Two `kind`s and not one: the past day is a different
    question of the same provider (`tenancy.WEATHER_ARCHIVE`, the name from when it
    was a different product too), and folding them would force the history to be
    reinterpreted the day one of them is priced differently."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="ci", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])

    async with context_schema.connect() as conn:
        rows = dict(
            (
                await conn.execute(
                    text(
                        "SELECT kind, count(*) FROM usage_events WHERE tenant_id = :t GROUP BY kind"
                    ),
                    {"t": tenant},
                )
            ).all()
        )
    assert rows == {"terrain_elevation": 1, "weather_archive": 1}, rows


async def test_the_two_metered_calls_never_overlap_on_one_session(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The regression test for a bug this file shipped for about an hour.

    `_open_meteo` counts every outbound call with `session.add()` + `session.flush()`
    in a `finally`, and an `AsyncSession` is not safe for concurrent use. With the
    elevation and the archive in the same `gather`, the second flush lands while the
    first is running and SQLAlchemy raises `Session is already flushing` — so one of
    the two sections comes back `unreachable` at random AND its `usage_events` row is
    lost. A billable call that goes out and is not counted is the one direction
    `_open_meteo`'s own docstring forbids: «under-counting shows up nowhere».

    **It is asserted on the SHAPE of the calls and not on the answer**, because the
    answer was green the first time it ran: a race that only sometimes fires is a
    test that only sometimes fails, and the four provider round trips beside these
    two decide the interleaving.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cr", coords=MINE, pilot=False)
    outgoing = providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, made["flight_id"])

    assert len(outgoing.calls_to("open-meteo")) == 2
    assert outgoing.metered_overlap == 1, (
        "the two Open-Meteo calls overlapped, and they share the request's session: "
        "one of them will lose its flush, its section and its usage row"
    )
    # And the consequence, so the property and its symptom are pinned together.
    assert _section(body, "terrain")["available"] is True
    assert _section(body, "weather")["available"] is True


# ---------------------------------------------------------------------------
# 7 · The row stores a KEY, the wire carries a SENTENCE
# ---------------------------------------------------------------------------


async def test_the_same_stored_row_answers_in_two_languages(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The frontier of #226 for this feature, and the reason the column holds a key.

    Computed ONCE and read twice, which is the only shape that can show the row did
    not freeze a language: a flight sheet printed next year must not be stuck with
    the language of whoever pressed the button.
    """
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    made = await make_a_flight(context_schema, tenant, tag="cj", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, user, locale="es") as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])
        spanish = (await client.get(f"/flights/{made['flight_id']}/context")).json()
    async with as_(black_box_engine, tenant, user, locale="en") as client:
        english = (await client.get(f"/flights/{made['flight_id']}/context")).json()

    key = ContextReason.NOTAM_ONLY_STILL_IN_FORCE.value
    assert _section(spanish, "notam")["reason_key"] == key
    assert _section(english, "notam")["reason_key"] == key
    assert _section(spanish, "notam")["reason"] == FLIGHT_CONTEXT["es"].reasons[key]
    assert _section(english, "notam")["reason"] == FLIGHT_CONTEXT["en"].reasons[key]
    assert _section(spanish, "notam")["reason"] != _section(english, "notam")["reason"]


async def test_the_column_holds_the_key_and_not_a_sentence(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Asserted against the ROW, because that is the thing that outlives the reader.
    A sentence in there would be the cheaper thing to write and the one that cannot
    be undone."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="ck", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])

    async with context_schema.connect() as conn:
        payload = (
            await conn.execute(
                text("SELECT payload FROM flight_context WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
    document = payload if isinstance(payload, dict) else json.loads(payload)
    assert document["contract"] == CONTEXT_CONTRACT
    for name, section in document["sections"].items():
        assert "reason" not in section, f"{name}: a composed sentence was frozen into the row"
        if section["reason_key"] is not None:
            assert section["reason_key"].startswith("flight_context."), name


# ---------------------------------------------------------------------------
# 8 · Nothing crosses a studio
# ---------------------------------------------------------------------------


async def test_another_studio_can_neither_read_nor_recompute_this_context(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """404 and never 403: a refusal confirms there is something there. The frontier
    is written in the `WHERE` as well as enforced by RLS, which is the house rule and
    matters most on a path that walks tables hanging off each other."""
    mine, theirs = black_box_studios["tenants"]
    made = await make_a_flight(context_schema, mine, tag="cl", coords=MINE, pilot=False)
    providers()

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])

    async with as_(black_box_engine, theirs, black_box_studios["users"][2]) as client:
        assert (await client.get(f"/flights/{made['flight_id']}/context")).status_code == 404
        assert (
            await client.post(f"/flights/{made['flight_id']}/context/recompute")
        ).status_code == 404


async def test_no_byte_of_another_studio_appears_in_a_context(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """Two studios alive at once, with their flights on opposite sides of Spain. The
    assertion is on ABSENCE, because this is the shape where the frontier goes down
    without raising anything."""
    mine, theirs = black_box_studios["tenants"]
    ours = await make_a_flight(context_schema, mine, tag="cm", coords=MINE, pilot=False)
    await make_a_flight(context_schema, theirs, tag="cn", coords=THEIRS, pilot=True)
    providers()

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            body = await _recompute(client, ours["flight_id"])

    raw = json.dumps(body)
    assert "cn" not in raw
    assert "SN-cn" not in raw
    assert str(THEIRS[0]) not in raw
    assert str(THEIRS[1]) not in raw


async def test_the_row_of_another_studio_is_not_readable_by_the_app_role(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The database property behind the route property. `FORCE` plus a tenant policy
    over `FOR ALL`, driven through the app role with the RLS context of the other
    studio really set — the only way this can fail is the way it failed once, with
    the API connecting as a role that skips every policy."""
    mine, theirs = black_box_studios["tenants"]
    made = await make_a_flight(context_schema, mine, tag="co", coords=MINE, pilot=False)
    providers()
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])

    from aerset_api.auth import set_tenant_context
    from aerset_domain.persistence.database import build_session_factory

    factory = build_session_factory(black_box_engine)
    async with factory() as session:
        await set_tenant_context(session, theirs)
        visible = (
            await session.execute(
                text("SELECT count(*) FROM flight_context WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
        assert visible == 0
        # And it cannot be WRITTEN into the other studio either: `WITH CHECK` is what
        # stops an `UPDATE` moving a row across, which a `USING`-only policy would
        # allow with no error at all.
        # `DBAPIError` and not a bare `Exception`: a policy violation on an INSERT
        # comes back as a driver error, and `raises(Exception)` would also pass on a
        # typo in the SQL — i.e. it would go green while proving nothing.
        with pytest.raises(DBAPIError):
            await session.execute(
                text(
                    "INSERT INTO flight_context(flight_id, tenant_id, version, payload) "
                    'VALUES (:f, :t, 1, \'{"contract": "flight_context.v1", '
                    '"sections": {}}\'::jsonb)'
                ),
                {"f": made["flight_id"], "t": mine},
            )
        await session.rollback()


async def test_throwing_away_the_black_box_throws_away_the_context(
    context_schema, black_box_studios, black_box_engine, providers
) -> None:
    """The context's terrain section carries up to a hundred positions of the track.
    «Throw away four thousand positions of mine» keeping a hundred of them would be
    this product's own promise broken in the quietest way there is."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cp", coords=MINE, pilot=False)
    providers()

    async with as_(
        black_box_engine, tenant, black_box_studios["users"][0], role=MemberRole.OWNER
    ) as client:
        with _with_the_commercial_key():
            await _recompute(client, made["flight_id"])
        assert (await client.delete(f"/flights/{made['flight_id']}/telemetry")).status_code == 204
        assert (await client.get(f"/flights/{made['flight_id']}/context")).status_code == 404

    async with context_schema.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM flight_context WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
    assert left == 0


# ---------------------------------------------------------------------------
# 9 · The one that talks to the real services
# ---------------------------------------------------------------------------


def _no_network() -> bool:
    try:
        socket.create_connection(("servais.enaire.es", 443), timeout=4).close()
    except OSError:
        return True
    return False


@pytest.mark.network
@pytest.mark.skipif(os.getenv("AERSET_SKIP_NETWORK") == "1", reason="network tests disabled by env")
async def test_the_real_ENAIRE_and_the_real_MITECO_answer_a_small_track(
    context_schema, black_box_studios, black_box_engine
) -> None:
    """The test that stops every payload above from being a story we invented.

    A short real track over Santander, the real services, and NO commercial key —
    so the weather section refuses on the licence, which is also the correct answer
    from a laptop. What is asserted is the SHAPE and not the content: a zone count,
    a NOTAM text or a protected space's name is ENAIRE's and MITECO's to change
    tomorrow, and a test that pinned one would go red on somebody else's edit.
    """
    if _no_network():
        pytest.skip("no network: ENAIRE is not reachable")

    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(context_schema, tenant, tag="cq", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        body = await _recompute(client, made["flight_id"])

    zones = _section(body, "zones")
    assert zones["available"] is True, zones["reason"]
    assert zones["reason_key"] == ContextReason.ZONES_PUBLISHED_TODAY.value
    for zone in zones["zones"]:
        # The provenance the licence asks for, per zone and with ITS date.
        assert zone["name"] or zone["identifier"]
    assert zones["sources"][0]["url"] == "https://drones.enaire.es/"

    notam = _section(body, "notam")
    assert notam["available"] is False
    assert notam["reason_key"] == ContextReason.NOTAM_ONLY_STILL_IN_FORCE.value

    areas = _section(body, "protected_areas")
    assert areas["available"] is True, areas["reason"]
    assert isinstance(areas["areas"], list)

    terrain = _section(body, "terrain")
    assert terrain["available"] is True, terrain["reason"]
    assert terrain["elevation_m"] is not None
    assert len(terrain["samples"]) == _section(body, "track")["sampled"]

    kp = _section(body, "kp")
    assert kp["available"] is True, kp["reason"]
    assert 0.0 <= kp["kp"] <= 9.0

    weather = _section(body, "weather")
    assert weather["available"] is False
    assert weather["reason_key"] == ContextReason.WEATHER_NOT_CONTRACTED.value
