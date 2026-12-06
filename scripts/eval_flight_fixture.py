# SPDX-License-Identifier: AGPL-3.0-or-later
"""The beach flight the `flight-record` bench cases ask about, seeded into the
bench's own throwaway tenant.

`apps/api/evals/bench.toml` carries five `flight-record` cases written against ONE
real record — `DJIFlightRecord_2022-11-01_[17-35-02].txt`, decrypted against DJI on
2026-09-09 — and every criterion in them is a number that record produced:
`SmartPowerGoHome` at t=1.325.000 ms with 18 % in the pack, 16:57:07 on the clock,
99 % → 16 % over the flight, 60 m and 345 m over the take-off point, one serious
`link_loss`, and a `notam` section that is `available: false` by construction.

Until 2026-09-18 those five could not run: the bench tenant is born EMPTY on purpose
(`eval_agent.py`, «Seed tenant data»), so the agent answered «no consta» to four of
them and the report carried a 1/5 that measured the harness and not the model —
hallazgo 6 of `docs/decisiones/asistente-calidad-dossier.md`.

## What this seeds, and why it is built and not copied

**There is no reusable fixture of a real record anywhere in the tree**, and the
real `.txt` is deleted at import by design (migration 0062, `dji_import.py`'s
`finally`). So the flight is BUILT to match the bench criteria exactly, with the
shape every reader of these tables expects:

- `flights` with `display_name` a person would call «el vuelo de la playa»
  (`flight_lookup` resolves by `display_name ILIKE` / `place ILIKE`), `log_source =
  'DJI'` (the columns `max_altitude_m`/`max_distance_m` only an import fills), and
  `start_time = 16:35:02` so that `_clock(start, 1_325_000)` prints `16:57:07`.
- `flight_telemetry` with a `replay.v1` blob from the SAME encoder the importer
  uses (`djilog.encode_replay`), whose battery column reads 99 at the first
  non-zero sample, 18 at the sample live at t=1.325.000 ms, and 16 at the last
  non-zero one — with a zero at each end, because the pack reports zero before it
  speaks and after it stops, which is the rule `flight._battery_span` skips.
- `flight_events` in the vocabulary of `ck_flight_events_kind` (the codes are what
  the aircraft wrote; the messages are what the parser writes beside them).
- `flight_context` with the nine sections `routes/flight_context._compute` stores,
  in the envelope `_section` builds (`available`, `reason_key`, `sources`, fields),
  `notam` and `weather` unavailable with the reason each one would carry for a
  flight from 2022.

**The attributions and the reason keys are IMPORTED, never transcribed**, so a
renamed constant fails here instead of producing a document the tool reads and the
route would never have written.

## What it does NOT do

It writes nothing outside the tenant it is given, and that tenant is the bench's
`t-eval-…`, deleted at the end of the pass by `DELETE FROM organization` — every
table touched here cascades from it (measured on `pg_constraint`, 2026-09-18). It
is not a test fixture: `apps/api/tests/test_agent_flight_context.py` has its own,
smaller one, and this one exists to answer the bench's questions, not the tool's
unit properties.
"""

from __future__ import annotations

import datetime
import json
import math

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from aerset_api.routes.flight_context import (
    ARCHIVE_ALOFT_M,
    ENAIRE_ATTRIBUTION,
    ENAIRE_VIEWER,
    MITECO_ATTRIBUTION,
    TERRAIN_ATTRIBUTION,
    WEATHER_ARCHIVE_ATTRIBUTION,
)
from aerset_domain import flight_context as ctx
from aerset_domain.djilog import encode_replay

#: What the bench's `source` says the record measured. One place, so a criterion
#: and the row it is checked against cannot drift apart.
DISPLAY_NAME = "El vuelo de la playa"
PLACE = "Somo"
FLOWN_ON = datetime.date(2022, 11, 1)
START_TIME = datetime.time(16, 35, 2)
DURATION_S = 1_350  #: 22,5 min — `duration_min` rounds down to 22
RTH_AT_MS = 1_325_000
RTH_FINISH_AT_MS = 1_333_000
BATTERY_START_PCT = 99
BATTERY_AT_RTH_PCT = 18
BATTERY_END_PCT = 16
MAX_ALTITUDE_M = 60
MAX_HEIGHT_MEASURED_M = 60.1
MAX_DISTANCE_M = 345
HOME_LAT, HOME_LON = 43.4560, -3.7420  #: the beach at Somo, Cantabria

#: `(t_ms, kind, severity, code, message)` — the bench source names each one.
EVENTS: list[tuple[int, str, str, str, str]] = [
    (0, "flight_mode", "info", "EngineStart", "Modo de vuelo: EngineStart"),
    (0, "link_loss", "serious", "link_loss", "Se perdió el enlace"),
    (0, "imu", "serious", "MonitorError", "IMU: MonitorError"),
    (2_000, "link_restored", "info", "link_restored", "Enlace recuperado"),
    (4_000, "flight_mode", "info", "TakeOff", "Modo de vuelo: TakeOff"),
    (
        RTH_AT_MS,
        "flight_action",
        "warning",
        "SmartPowerGoHome",
        "Acción automática: SmartPowerGoHome",
    ),
    (
        RTH_FINISH_AT_MS,
        "flight_action",
        "warning",
        "PGoHomeFinish",
        "Acción automática: PGoHomeFinish",
    ),
    (DURATION_S * 1000 - 2_000, "flight_mode", "info", "Landing", "Modo de vuelo: Landing"),
]


def _battery(i: int, last: int) -> int:
    """The pack's percentage at second `i` of `last`, shaped to the bench numbers.

    Zero at the two ends (the sensor, not the battery); 99 at the first sample that
    speaks; a straight fall to 19 at second 1.299; then 18 across the RTH second,
    17, and 16 for the last live seconds. `_at` takes the last sample AT OR BEFORE
    the event, so the value at 1.325 s is what «the charge when the RTH fired» reads.
    """
    if i < 2 or i > last - 2:
        return 0
    if i >= 1_340:
        return BATTERY_END_PCT
    if i >= 1_330:
        return 17
    if i >= 1_300:
        return BATTERY_AT_RTH_PCT
    return round(BATTERY_START_PCT - (i - 2) * (80 / 1_297))


def replay_blob() -> bytes:
    """One sample a second over the whole flight, out to 345 m and back."""
    last = DURATION_S
    t_ms = [i * 1000 for i in range(last + 1)]
    # Out along the beach for the first half, back for the second; the farthest
    # sample sits at MAX_DISTANCE_M so `max_distance_m` and the track agree.
    lat, lon, height, speed = [], [], [], []
    for i in range(last + 1):
        progress = i / last
        away = math.sin(progress * math.pi)  # 0 → 1 → 0
        metres = away * MAX_DISTANCE_M
        lat.append(round(HOME_LAT + metres / 111_320, 7))
        lon.append(
            round(HOME_LON + (metres * 0.35) / (111_320 * math.cos(math.radians(HOME_LAT))), 7)
        )
        # Climb to 60,1 m, hold, and come down for the RTH descent.
        if i < 60:
            height.append(round(i, 1))
        elif i > RTH_AT_MS // 1000:
            height.append(round(max(0.0, MAX_HEIGHT_MEASURED_M - (i - RTH_AT_MS // 1000) * 2.5), 1))
        else:
            height.append(round(MAX_HEIGHT_MEASURED_M - 12 * abs(math.sin(i / 90)), 1))
        speed.append(round(6.0 + 4.0 * abs(math.sin(i / 40)), 1) if 4 < i < last - 4 else 0.0)
    height[60] = MAX_HEIGHT_MEASURED_M
    return encode_replay(
        t_ms=t_ms,
        lat=lat,
        lon=lon,
        series={
            "battery": [float(_battery(i, last)) for i in range(last + 1)],
            "height": height,
            "speed": speed,
        },
        sample_hz=1.0,
    )


def _section(
    *,
    available: bool,
    reason: ctx.ContextReason | None = None,
    sources: list[ctx.Source] | None = None,
    **fields: object,
) -> dict:
    """The envelope `routes/flight_context._section` writes, with its guard."""
    if available and reason is not None and reason not in ctx.CAVEATS:
        raise ValueError(f"{reason} is not a caveat")
    return {
        "available": available,
        "reason_key": reason.value if reason is not None else None,
        "sources": [s.as_wire() for s in (sources or [])],
        **fields,
    }


def context_payload() -> dict:
    """The stored crossing for a flight from 2022, as `_compute` would leave it.

    Seven sections available and two not: `notam`, because servAIS publishes what
    is in force NOW and cannot say what expired that afternoon (the reason the bench
    case `seccion-que-no-se-pudo-consultar` exists to see repeated), and `weather`,
    because the forecast archive reaches about two months back (measured 2026-09-09,
    `beyond_the_window`).
    """
    start_utc = datetime.datetime.combine(
        FLOWN_ON, START_TIME, tzinfo=datetime.UTC
    ) - datetime.timedelta(hours=1)
    end_utc = start_utc + datetime.timedelta(seconds=DURATION_S)
    weather_source = ctx.Source(
        WEATHER_ARCHIVE_ATTRIBUTION, "https://open-meteo.com/", FLOWN_ON.isoformat()
    )
    weather_empty = {
        "wind_ms": None,
        "gusts_ms": None,
        "wind_direction_deg": None,
        "temperature_c": None,
        "precipitation_mm": None,
        "cloud_cover_pct": None,
        "pressure_hpa": None,
        "wind_ms_aloft": None,
        "wind_direction_deg_aloft": None,
        "aloft_m": ARCHIVE_ALOFT_M,
        "visibility_m": None,
        "precipitation_probability": None,
        "summary": None,
        "at": None,
        "hours": [],
    }
    sections = {
        "window": _section(
            available=True,
            date=FLOWN_ON.isoformat(),
            start=START_TIME.strftime("%H:%M"),
            end=(
                datetime.datetime.combine(FLOWN_ON, START_TIME)
                + datetime.timedelta(seconds=DURATION_S)
            ).strftime("%H:%M"),
            duration_min=DURATION_S // 60,
            start_utc=start_utc.isoformat(),
            end_utc=end_utc.isoformat(),
            max_height_m_agl=MAX_ALTITUDE_M,
        ),
        "track": _section(
            available=True,
            source="DJI",
            point_count=DURATION_S + 1,
            sampled=40,
            step_m=17.3,
            length_m=690,
        ),
        "zones": _section(
            available=True,
            reason=ctx.ContextReason.ZONES_PUBLISHED_TODAY,
            sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER, "2026-06-08")],
            zones=[
                {
                    "name": "TMA SANTANDER",
                    "identifier": "LETMA-SANTANDER",
                    "kind": "REQ_AUTHORIZATION",
                    "reasons": "AIR_TRAFFIC",
                    "message": "Zona con autorización previa requerida",
                    "lower_limit": {"value": 305.0, "reference": "AGL"},
                    "upper_limit": {"value": 3050.0, "reference": "AMSL"},
                    "authority": "ENAIRE",
                    "updated_at": "2026-06-08",
                    "samples_inside": 40,
                }
            ],
        ),
        "notam": _section(
            available=False,
            reason=ctx.ContextReason.NOTAM_ONLY_STILL_IN_FORCE,
            sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)],
            partial=True,
            notams=[],
        ),
        "protected_areas": _section(
            available=True,
            sources=[ctx.Source(MITECO_ATTRIBUTION, as_of="2024-12-31")],
            areas=[],
        ),
        "height": _section(
            available=True,
            reason=ctx.ContextReason.AIRCRAFT_LIMIT_NOT_RECORDED,
            sources=[],
            limit_m=120,
            limit_basis=ctx.LimitBasis.CATALOGUE.value,
            limit_zone=None,
            height_max_m=float(MAX_ALTITUDE_M),
            height_max_measured_m=MAX_HEIGHT_MEASURED_M,
            max_allowed_height_m=None,
            go_home_height_m=None,
            flags={"out_of_limit": 0, "near_height_limit": 0, "near_distance_limit": 0},
        ),
        "terrain": _section(
            available=True,
            sources=[ctx.Source(TERRAIN_ATTRIBUTION)],
            elevation_m=3.0,
            samples=[],
            obstacles=_section(
                available=True,
                sources=[ctx.Source(ENAIRE_ATTRIBUTION, ENAIRE_VIEWER)],
                buffer_m=ctx.OBSTACLE_BUFFER_M,
                total=0,
                obstacles=[],
            ),
        ),
        "weather": _section(
            available=False,
            reason=ctx.ContextReason.WEATHER_BEYOND_THE_WINDOW,
            sources=[weather_source],
            **weather_empty,
        ),
        "kp": _section(
            available=True,
            sources=[
                ctx.Source(
                    "GFZ Potsdam · Kp index archive", "https://kp.gfz.de/", FLOWN_ON.isoformat()
                ),
            ],
            kp=1.7,
            at="15:00",
            at_utc=f"{FLOWN_ON.isoformat()}T15:00:00Z",
            status="definitive",
            scale=None,
        ),
    }
    return {"contract": ctx.CONTEXT_CONTRACT, "sections": sections}


async def seed_the_beach_flight(conn: AsyncConnection, tenant_id: str) -> str:
    """Write the flight, its aircraft, its blob, its events and its context.

    Runs inside the caller's transaction and sets `app.tenant_id` for it: under an
    ordinary owner (the cluster's) these tables are `FORCE ROW LEVEL SECURITY` and
    an INSERT without the context is rejected out loud — the trap
    «Las sondas de una migración escriben como un TENANT» describes. Returns the
    flight id so a caller can log it.
    """
    await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
    drone = (
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, "
                "  eas_class, weight_g, status) "
                "VALUES (gen_random_uuid(), :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', "
                "  '1581F4XYZ0A0', 'C0', 249, 'OPERATIONAL') RETURNING id"
            ),
            {"t": tenant_id},
        )
    ).scalar_one()
    flight = (
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, place, "
                "  start_time, end_time, duration_min, pilot_name, display_name, "
                "  log_source, max_altitude_m, max_distance_m, aircraft_name, "
                "  aircraft_sn, firmware, battery_sn) "
                "VALUES (gen_random_uuid(), :t, :e, :d, :p, :st, :et, :min, 'Ana García', "
                "  :n, 'DJI', :alt, :dist, 'Mini 3 Pro', '1581F4XYZ0A0', "
                "  '01.00.0600', '0X8ZK6600FGHIJ') RETURNING id"
            ),
            {
                "t": tenant_id,
                "e": drone,
                "d": FLOWN_ON,
                "p": PLACE,
                "st": START_TIME,
                "et": (
                    datetime.datetime.combine(FLOWN_ON, START_TIME)
                    + datetime.timedelta(seconds=DURATION_S)
                ).time(),
                "min": DURATION_S // 60,
                "n": DISPLAY_NAME,
                "alt": MAX_ALTITUDE_M,
                "dist": MAX_DISTANCE_M,
            },
        )
    ).scalar_one()
    await conn.execute(
        text(
            "INSERT INTO flight_telemetry (flight_id, tenant_id, sample_hz, point_count, blob) "
            "VALUES (:f, :t, 1, :n, :b)"
        ),
        {"f": flight, "t": tenant_id, "n": DURATION_S + 1, "b": replay_blob()},
    )
    for t_ms, kind, severity, code, message in EVENTS:
        await conn.execute(
            text(
                "INSERT INTO flight_events (id, flight_id, tenant_id, t_ms, kind, "
                "  severity, code, message) "
                "VALUES (gen_random_uuid(), :f, :t, :ms, :k, :s, :c, :m)"
            ),
            {
                "f": flight,
                "t": tenant_id,
                "ms": t_ms,
                "k": kind,
                "s": severity,
                "c": code,
                "m": message,
            },
        )
    await conn.execute(
        text(
            "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
            "VALUES (:f, :t, :v, CAST(:p AS jsonb))"
        ),
        {
            "f": flight,
            "t": tenant_id,
            "v": ctx.CONTEXT_VERSION,
            "p": json.dumps(context_payload(), ensure_ascii=False),
        },
    )
    return str(flight)
