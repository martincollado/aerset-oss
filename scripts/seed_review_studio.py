# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seed —or remove— the REVIEW STUDIO: the demo account App Review and the store
screenshots use.

    uv run python scripts/seed_review_studio.py stg                 # dry run: reads, prints the plan
    uv run python scripts/seed_review_studio.py stg --apply         # writes
    uv run python scripts/seed_review_studio.py stg --apply --language en --content en
    uv run python scripts/seed_review_studio.py stg --apply --phone-link /path/0600-file
    uv run python scripts/seed_review_studio.py stg --revoke-phone-links --apply
    uv run python scripts/seed_review_studio.py stg --undo --apply  # removes it, and nothing else
    uv run python scripts/seed_review_studio.py pro --apply --confirm pro

**Without `--apply` nothing is written** — not a row, not a credential. The dry
run reads the database and prints what the run would create and what it would
refresh.

## Why this is a script of the repository and not a hand-made studio

The owner's decision (2026-09-30): the studio Apple's reviewers log into is the
BASE for every review, now and later, and the SAME content has to be mountable in
stg (for the screenshots) and in pro (for the reviewers). Before this, the link in
the review notes pointed at the owner's own studio — his name, 34 real DJI logs
of his, and a real project — and a studio built by hand cannot be rebuilt the
morning of the next review. Everything here is invented: the studio, the two
people, the flights (SYNTHETIC tracks: none of the owner's telemetry, and
`replay-sample.json` is not read), the documents, the two spots.

## What it seeds, and through which doors

* **SQL, and only what has no API door**: the two accounts (`user`), their two
  organisations, their `member` rows and their `tenant_settings` — exactly what
  `createPersonalOrganization` in `apps/web/src/lib/auth.ts` writes at sign-up,
  which is the same shape `seed.py::seed_dev_tenant` uses — plus the short-lived
  credential THIS run uses to talk to the API, revoked when the run ends. Fixed ids,
  `ON CONFLICT DO NOTHING`: a second run changes nothing there.
* **The API, for everything else**, as the owner of each row, so every
  validation, every plan limit, every storage write (the spot photos and the two
  PDFs land in the environment's GCS bucket through the routes that own them) and
  every derived column is the product's own: the aircraft from the catalogue, the
  crew card, the location (measured by the API from the point, #309), the project,
  the shoot TODAY with its operational checklist half done, a policy that expires
  in 18 days, five flights imported from synthetic Airdata CSVs through
  `POST /v1/flights/import` exactly like a pilot's, and a published spot with a
  photo, a route and a review. The review is written by the SECOND person, Pablo,
  who also has a published spot of his own so a reviewer can REPORT and BLOCK
  someone (guideline 1.2 / the 2.1 video). Pablo's spot carries a photo, a route
  and LAURA's review too: it is the spot the store screenshots open from Laura's
  phone, because a spot seen by somebody who did not publish it shows no owner
  controls («Borrar», «Elegir de la galería», «Grabar la ruta a pie»).

## Dates are relative to TODAY (Europe/Madrid)

The shoot is today, the flights are 2 to 23 days ago, the policy expires in 18.
Running this again the morning of a review moves them all, and puts the checklist
back to its half-done state — which is the point of being idempotent rather than
append-only: a second run creates nothing and refreshes what time wore out.

## The two people are separate studios, on purpose

Laura owns «Estudio Norte»; Pablo is a member of a personal organisation of his
own. That is what lets the reviewer delete Laura's account (Estudio → Cuenta →
Borrar mi cuenta) without taking Pablo — and his spot, the one the report/block
walk-through needs — with it: `app_delete_account()` takes the organisations
where the person is the only member, and Pablo is in none of Laura's.

## Mail, and why the addresses are `@example.test`

`.test` is reserved (RFC 2606/6761): no such mailbox can exist. `notices_by_email`
and `notices_by_push` are switched OFF, and the SES backend refuses to send to a
reserved domain at all (`mail.py`), so the expiring policy does not turn into a
hard bounce against our sending domain every time the expiry job runs in pro.

## The account language

`--language unset` (the default) leaves the owner's language UNCHOSEN, so the app
follows the device — which is what a reviewer on an en-US iPhone should see. It is
the one write of `"preferredLanguage"` from Python outside a test bench, and it is
here on purpose: the product has no door that UNSETS a language (the API's
`PATCH /v1/me/preferences` only sets one), and the review account must start from
«never asked». `--language es|en` goes through that API door instead. The
`test_account_language_web.py` sweep walks `apps/` and `packages/`; this file is
a harness run out of band, as the owner, like `seed.py`.

## `--undo`

Deletes this cast and nothing else: every statement is keyed on the fixed ids in
`CAST`. It first goes through the PRODUCT's doors —each spot deleted by its
author, each document by its studio, then `DELETE /v1/account` for both people,
which is the account deletion a user gets— so storage objects go with their rows;
then a SQL sweep over the same ids catches whatever an interrupted run left.

## What never happens

No credential on argv or in the output: the database is reached through
`scripts/db_psql.sh` (kubectl exec, peer auth, SQL on stdin) and the API with a
credential minted here, held in memory and revoked at the end. `--phone-link`
writes the link to a file created 0600 and prints only its path.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import itertools
import math
import os
import secrets
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

import httpx2

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "scripts" / "review_studio"
MADRID = ZoneInfo("Europe/Madrid")

#: The API of each environment. Written here and never read from a variable: a
#: mis-set variable is how a script writes to production believing it is in
#: staging (`sync_catalog_images.py` made the same call).
API_URLS = {"stg": "https://api.aerset.app", "pro": "https://api.aerset.com"}

#: `aerset_domain.tokens.LEGACY_TOKEN_PREFIX` / `auth.new_extension_token`, and
#: `auth.hash_token`. Copied rather than imported so this script runs with nothing
#: but `httpx2` from the root environment; `test_review_studio.py` pins the copies.
LEGACY_PREFIX = "aex_"
#: `aerset_domain.tokens.LEGACY_TOKEN_PREFIX`: the PHONE link is spelled like every
#: other legacy device credential.
PHONE_LINK_PREFIX = LEGACY_PREFIX
LINK_SCHEME = "aerset://link"
SEEDER_TOKEN_NAME = "review-studio seeder"
PHONE_TOKEN_NAME = "review-studio phone link"


def new_legacy_token() -> str:
    return LEGACY_PREFIX + secrets.token_urlsafe(32)


def new_phone_link_token() -> str:
    return PHONE_LINK_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------------------
# The cast
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    user_id: str
    name: str
    email: str
    org_id: str
    org_slug: str
    org_name: str
    member_id: str
    #: The community profile. `None` handle and a private profile = the person's
    #: reviews and spots come out with no name, which is the product's default.
    display_name: str
    handle: str | None
    public_profile: bool


@dataclass(frozen=True)
class Cast:
    owner: Person
    other: Person

    @property
    def people(self) -> tuple[Person, Person]:
        return (self.owner, self.other)

    @property
    def user_ids(self) -> tuple[str, str]:
        return (self.owner.user_id, self.other.user_id)

    @property
    def org_ids(self) -> tuple[str, str]:
        return (self.owner.org_id, self.other.org_id)


CAST = Cast(
    owner=Person(
        user_id="review-laura-gomez",
        name="Laura Gómez",
        email="laura.gomez@example.test",
        org_id="review-estudio-norte",
        org_slug="estudio-norte-demo",
        org_name="Estudio Norte",
        member_id="review-member-laura",
        display_name="Laura G.",
        handle=None,
        public_profile=False,
    ),
    other=Person(
        user_id="review-pablo-ruiz",
        name="Pablo Ruiz",
        email="pablo.ruiz@example.test",
        org_id="review-pablo-ruiz",
        org_slug="pablo-ruiz-demo",
        org_name="Pablo Ruiz",
        member_id="review-member-pablo",
        display_name="Pablo R.",
        handle="pablo-ruiz-demo",
        public_profile=True,
    ),
)

#: FREE, which is what a new account gets: no invented subscription, no OCR call
#: on the two PDFs, and the one project the plan allows is the one we need.
PLAN = "FREE"


# ---------------------------------------------------------------------------
# The content, in the two languages of the listing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpotText:
    name: str
    description: str
    access_notes: str
    takeoff_notes: str


@dataclass(frozen=True)
class Content:
    project_title: str
    project_logline: str
    shoot_notes: str
    insurance_title: str
    registration_title: str
    issuer: str
    flight_names: tuple[str, str, str, str, str]
    flight_activity: str
    spot_owner: SpotText
    spot_other: SpotText
    #: Pablo on Laura's spot.
    review_comment: str
    #: Laura on Pablo's spot: the review the store screenshot shows, because the
    #: spot it shows is somebody else's (no owner controls on screen).
    review_of_other: str


CONTENT: dict[str, Content] = {
    "es": Content(
        project_title="Campaña de verano · Costa de Santander",
        project_logline="Planos aéreos de la península de la Magdalena para una pieza de turismo.",
        shoot_notes="Despegue desde la explanada junto al palacio. Techo planificado: 40 m.",
        insurance_title="Póliza de responsabilidad civil del dron",
        registration_title="Registro de operador UAS",
        issuer="Aseguradora de ejemplo",
        flight_names=(
            "Palacio al atardecer",
            "Barrido de la playa del Camello",
            "Órbita sobre la península",
            "Casa de Campo · prueba de cámara",
            "Casa de Campo · lago",
        ),
        flight_activity="Grabación",
        spot_owner=SpotText(
            name="Acantilados de Cabo Mayor",
            description="Acantilado junto al faro, con el Cantábrico abierto al norte.",
            access_notes="Aparcamiento junto al faro y unos diez minutos a pie por la senda.",
            takeoff_notes="Explanada de hierba plana a unos 30 m del borde.",
        ),
        spot_other=SpotText(
            name="Costa Quebrada · Urró del Manzano",
            description="Islotes y arcos de roca frente a la costa de Liencres.",
            access_notes="Senda litoral desde el aparcamiento de la playa.",
            takeoff_notes="Zona de roca plana, sin arbolado alrededor.",
        ),
        review_comment=(
            "Buen sitio al atardecer. El viento del norte se nota mucho en el borde: "
            "despega desde la explanada y no desde el acantilado."
        ),
        review_of_other=(
            "Muy buen sitio con marea baja: los arcos se ven enteros. Despega desde la "
            "roca plana y vigila el viento del noroeste sobre el agua."
        ),
    ),
    "en": Content(
        project_title="Summer campaign · Santander coast",
        project_logline="Aerial shots of the Magdalena peninsula for a tourism piece.",
        shoot_notes="Take off from the esplanade next to the palace. Planned ceiling: 40 m.",
        insurance_title="Drone liability insurance policy",
        registration_title="UAS operator registration",
        issuer="Example insurer",
        flight_names=(
            "Palace at sunset",
            "Sweep over Camello beach",
            "Orbit over the peninsula",
            "Casa de Campo · camera test",
            "Casa de Campo · lake",
        ),
        flight_activity="Filming",
        spot_owner=SpotText(
            name="Cabo Mayor cliffs",
            description="Cliff next to the lighthouse, with the open Bay of Biscay to the north.",
            access_notes="Car park by the lighthouse, then about ten minutes on foot along the path.",
            takeoff_notes="Flat grass esplanade about 30 m from the edge.",
        ),
        spot_other=SpotText(
            name="Costa Quebrada · Urró del Manzano",
            description="Rock stacks and arches off the Liencres coast.",
            access_notes="Coastal path from the beach car park.",
            takeoff_notes="Flat rock area, no trees around.",
        ),
        review_comment=(
            "Great at sunset. The north wind is strong at the edge: take off from the "
            "esplanade, not from the cliff."
        ),
        review_of_other=(
            "Great at low tide: the arches show in full. Take off from the flat rock and "
            "watch the north-west wind over the water."
        ),
    ),
}

# ---------------------------------------------------------------------------
# Places. Public places, so nothing here locates anybody.
# ---------------------------------------------------------------------------

MAGDALENA = (43.4690, -3.7665)
CASA_DE_CAMPO = (40.4193, -3.7492)
CABO_MAYOR = (43.4905, -3.7889)
CABO_MAYOR_TAKEOFF = (43.4899, -3.7884)
CABO_MAYOR_PARKING = (43.4879, -3.7862)
URRO_DEL_MANZANO = (43.4573, -3.9617)
URRO_TAKEOFF = (43.4567, -3.9606)
URRO_PARKING = (43.4549, -3.9571)

LOCATION_NAME = "Península de la Magdalena"
AIRCRAFT = ("DJI", "Mini 4 Pro")
SHOOT_START = time(17, 30)
SHOOT_END = time(19, 30)
SHOOT_CEILING_M = 40
POLICY_EXPIRES_IN_DAYS = 18
#: The whole PRESHOOT list (8) and the first six PREFLIGHT items: «half done».
CHECKLIST_DONE = 14

#: The house sections, in English. See `Seeder.checklist`.
SECTIONS_EN = {
    "Preparación de la jornada": "Getting the day ready",
    "Entorno": "Surroundings",
    "Meteorología": "Weather",
    "Preparativos": "Setting up",
    "Revisiones de filmación": "Filming checks",
    "Revisiones de seguridad": "Safety checks",
}


@dataclass(frozen=True)
class FlightPlan:
    #: What identifies the flight across runs: the CSV's file name, which the
    #: importer stores as `flights.log_filename` and which no run changes.
    filename: str
    days_ago: int
    start: time
    minutes: int
    site: tuple[float, float]
    at_location: bool
    place: str
    radius_m: float
    altitude_m: float
    heading_deg: float


FLIGHTS: tuple[FlightPlan, ...] = (
    FlightPlan("review-studio-flight-1.csv", 2, time(19, 42), 11, MAGDALENA, True,
               "Santander (Cantabria)", 160, 38, 20),
    FlightPlan("review-studio-flight-2.csv", 5, time(10, 15), 9, MAGDALENA, True,
               "Santander (Cantabria)", 220, 30, 110),
    FlightPlan("review-studio-flight-3.csv", 9, time(18, 5), 14, MAGDALENA, True,
               "Santander (Cantabria)", 260, 40, 250),
    FlightPlan("review-studio-flight-4.csv", 16, time(9, 30), 7, CASA_DE_CAMPO, False,
               "Madrid (Madrid)", 120, 25, 60),
    FlightPlan("review-studio-flight-5.csv", 23, time(11, 50), 12, CASA_DE_CAMPO, False,
               "Madrid (Madrid)", 200, 45, 300),
)  # fmt: skip


def today_in_madrid() -> date:
    """The phone's calendar is Spanish: «today» is Madrid's, not the server's UTC."""
    return datetime.now(MADRID).date()


# ---------------------------------------------------------------------------
# Synthetic files: a flight log, a walking route, a PDF
# ---------------------------------------------------------------------------

_M_PER_DEG_LAT = 111_320.0


def _offset(origin: tuple[float, float], east_m: float, north_m: float) -> tuple[float, float]:
    lat, lon = origin
    return (
        lat + north_m / _M_PER_DEG_LAT,
        lon + east_m / (_M_PER_DEG_LAT * math.cos(math.radians(lat))),
    )


def synthetic_track(plan: FlightPlan, flown_on: date) -> list[tuple[datetime, float, float, float]]:
    """(utc instant, lat, lon, height over take-off in metres), one per second.

    A climb, an elongated orbit rotated by `heading_deg`, and the way back — a
    shape that reads as somebody filming, computed from nothing but the plan.
    """
    start_local = datetime.combine(flown_on, plan.start, tzinfo=MADRID)
    total = plan.minutes * 60
    climb = 35
    samples = []
    heading = math.radians(plan.heading_deg)
    for second in range(total + 1):
        if second < climb:
            east, north, height = 0.0, 0.0, plan.altitude_m * second / climb
        elif second > total - climb:
            east, north, height = 0.0, 0.0, plan.altitude_m * (total - second) / climb
        else:
            phase = 2 * math.pi * (second - climb) / (total - 2 * climb)
            # Out to the orbit and back: the radius grows and shrinks with the
            # phase, so the take-off point is the start and the end of the loop.
            reach = plan.radius_m * math.sin(phase / 2)
            x = reach * math.cos(phase)
            y = 0.55 * reach * math.sin(phase)
            east = x * math.cos(heading) - y * math.sin(heading)
            north = x * math.sin(heading) + y * math.cos(heading)
            height = plan.altitude_m * (0.85 + 0.15 * math.sin(3 * phase))
        lat, lon = _offset(plan.site, east, north)
        instant = (start_local + timedelta(seconds=second)).astimezone(UTC)
        samples.append((instant, lat, lon, height))
    return samples


def airdata_csv(plan: FlightPlan, flown_on: date) -> bytes:
    """An Airdata export, the format `aerset_domain/flightlog.py` reads.

    Airdata's units (feet, mph) on purpose: it is the exporter's real header, and
    a file written in the units a pilot's file comes in exercises the same path.
    """
    samples = synthetic_track(plan, flown_on)
    lines = [
        "time(millisecond),datetime(utc),latitude,longitude,height_above_takeoff(feet),"
        "speed(mph),distance(feet),satellites,battery_percent,isVideo,flycState"
    ]
    origin = samples[0]
    previous = origin
    for index, (instant, lat, lon, height) in enumerate(samples):
        east = (lon - origin[2]) * _M_PER_DEG_LAT * math.cos(math.radians(lat))
        north = (lat - origin[1]) * _M_PER_DEG_LAT
        step_e = (lon - previous[2]) * _M_PER_DEG_LAT * math.cos(math.radians(lat))
        step_n = (lat - previous[1]) * _M_PER_DEG_LAT
        speed_ms = math.hypot(step_e, step_n)
        battery = 100 - int(55 * index / len(samples))
        lines.append(
            f"{index * 1000},{instant:%Y-%m-%d %H:%M:%S},{lat:.6f},{lon:.6f},"
            f"{height / 0.3048:.1f},{speed_ms / 0.44704:.1f},"
            f"{math.hypot(east, north) / 0.3048:.1f},18,{battery},1,P-GPS"
        )
        previous = (instant, lat, lon, height)
    return ("\n".join(lines) + "\n").encode()


@dataclass(frozen=True)
class WalkingRoute:
    """A walk from a car park to the take-off point of a spot."""

    name: str
    filename: str
    legs: tuple[tuple[float, float], ...]
    start: time
    base_elevation_m: float


OWNER_ROUTE = WalkingRoute(
    name="Cabo Mayor",
    filename="cabo-mayor.gpx",
    legs=(CABO_MAYOR_PARKING, (43.4886, -3.7871), (43.4893, -3.7879), CABO_MAYOR_TAKEOFF),
    start=time(18, 40),
    base_elevation_m=38,
)
OTHER_ROUTE = WalkingRoute(
    name="Urró del Manzano",
    filename="urro-del-manzano.gpx",
    legs=(URRO_PARKING, (43.4555, -3.9583), (43.4562, -3.9596), URRO_TAKEOFF),
    start=time(19, 5),
    base_elevation_m=12,
)


def walking_gpx(day: date, route: WalkingRoute = OWNER_ROUTE) -> bytes:
    """The walk from the car park to the take-off point of a spot."""
    start = datetime.combine(day, route.start, tzinfo=MADRID).astimezone(UTC)
    points: list[tuple[float, float, float]] = []
    for (lat1, lon1), (lat2, lon2) in itertools.pairwise(route.legs):
        for step in range(12):
            f = step / 12
            points.append((lat1 + (lat2 - lat1) * f, lon1 + (lon2 - lon1) * f, 0.0))
    points.append((*route.legs[-1], 0.0))
    body = []
    for index, (lat, lon, _) in enumerate(points):
        instant = start + timedelta(seconds=15 * index)
        elevation = route.base_elevation_m + 22 * index / len(points)
        body.append(
            f'      <trkpt lat="{lat:.6f}" lon="{lon:.6f}"><ele>{elevation:.1f}</ele>'
            f"<time>{instant:%Y-%m-%dT%H:%M:%SZ}</time></trkpt>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="Aerset review studio" '
        'xmlns="http://www.topografix.com/GPX/1/1">\n'
        f"  <trk><name>{route.name}</name><trkseg>\n" + "\n".join(body) + "\n  </trkseg></trk>\n"
        "</gpx>\n"
    ).encode()


def demo_pdf(title: str, lines: list[str]) -> bytes:
    """A one-page PDF that says what it is: a demonstration document."""

    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_ops = ["BT", "/F1 18 Tf", "72 760 Td", f"({escape(title)}) Tj", "/F1 11 Tf"]
    for line in lines:
        text_ops += ["0 -22 Td", f"({escape(line)}) Tj"]
    text_ops.append("ET")
    stream = "\n".join(text_ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


# ---------------------------------------------------------------------------
# The database: two doors with one shape
# ---------------------------------------------------------------------------


class Database(Protocol):
    async def execute(self, sql: str) -> None: ...

    async def rows(self, sql: str) -> list[tuple[str | None, ...]]: ...


def literal(value: object) -> str:
    """A SQL literal. Every value here is ours, and it is quoted anyway."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def in_list(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(literal(v) for v in values) + ")"


_SEPARATOR = "\x1f"


class PsqlDatabase:
    """`scripts/db_psql.sh <env>`: superuser on the PRIMARY, SQL on stdin.

    No connection string anywhere in this process: the script resolves the pod
    behind `aerset-db-rw` and peer-authenticates inside it.
    """

    def __init__(self, env: str) -> None:
        self.env = env

    async def _psql(self, sql: str) -> str:
        process = await asyncio.create_subprocess_exec(
            str(ROOT / "scripts" / "db_psql.sh"),
            self.env,
            "-X",
            "-q",
            "-v",
            "ON_ERROR_STOP=1",
            "-A",
            "-t",
            "-F",
            _SEPARATOR,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(sql.encode())
        if process.returncode != 0:
            raise SeedError(f"psql failed ({process.returncode}): {err.decode()[-800:]}")
        return out.decode()

    async def execute(self, sql: str) -> None:
        await self._psql(sql)

    async def rows(self, sql: str) -> list[tuple[str | None, ...]]:
        text = await self._psql(sql)
        return [
            tuple(None if cell == "" else cell for cell in line.split(_SEPARATOR))
            for line in text.splitlines()
            if line
        ]


class DsnDatabase:
    """A direct connection, for the test bench (`scripts/ci_postgres.sh`)."""

    def __init__(self, url: str) -> None:
        self.url = url.replace("postgresql+asyncpg://", "postgresql://", 1)

    async def execute(self, sql: str) -> None:
        import asyncpg

        conn = await asyncpg.connect(self.url)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    async def rows(self, sql: str) -> list[tuple[str | None, ...]]:
        import asyncpg

        conn = await asyncpg.connect(self.url)
        try:
            records = await conn.fetch(sql)
        finally:
            await conn.close()
        return [tuple(None if v is None else str(v) for v in record) for record in records]


class SeedError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# SQL: identity, credentials, the sweep. Keyed on the cast's ids, always.
# ---------------------------------------------------------------------------


def identity_sql(cast: Cast) -> str:
    """What sign-up writes, for the two people. A second run changes nothing,
    except switching the mail and push notices off again."""
    statements = ["BEGIN;"]
    for person in cast.people:
        statements += [
            'INSERT INTO "user" (id, name, email, "emailVerified", notices_by_email, '
            "notices_by_push) VALUES "
            f"({literal(person.user_id)}, {literal(person.name)}, {literal(person.email)}, "
            "true, false, false) ON CONFLICT (id) DO NOTHING;",
            f'UPDATE "user" SET notices_by_email = false, notices_by_push = false '
            f"WHERE id = {literal(person.user_id)};",
            f"INSERT INTO organization (id, name, slug) VALUES ({literal(person.org_id)}, "
            f"{literal(person.org_name)}, {literal(person.org_slug)}) ON CONFLICT (id) DO NOTHING;",
            'INSERT INTO member (id, "organizationId", "userId", role) VALUES '
            f"({literal(person.member_id)}, {literal(person.org_id)}, "
            f"{literal(person.user_id)}, 'owner') ON CONFLICT (id) DO NOTHING;",
            f'UPDATE "user" SET "lastActiveOrganizationId" = {literal(person.org_id)} '
            f'WHERE id = {literal(person.user_id)} AND "lastActiveOrganizationId" IS NULL;',
            # `tenant_settings` is FORCE'd: the context is set the way sign-up sets it.
            f"SELECT set_config('app.tenant_id', {literal(person.org_id)}, true);",
            f"INSERT INTO tenant_settings (tenant_id, plan) VALUES ({literal(person.org_id)}, "
            f"{literal(PLAN)}) ON CONFLICT DO NOTHING;",
        ]
    statements.append("COMMIT;")
    return "\n".join(statements)


def mint_sql(person: Person, token: str, name: str) -> str:
    return (
        "INSERT INTO extension_tokens (tenant_id, user_id, token_hash, name) VALUES "
        f"({literal(person.org_id)}, {literal(person.user_id)}, {literal(hash_token(token))}, "
        f"{literal(name)});"
    )


def revoke_sql(cast: Cast, name: str) -> str:
    return (
        "UPDATE extension_tokens SET revoked_at = now() "
        f"WHERE user_id IN {in_list(cast.user_ids)} AND name = {literal(name)} "
        "AND revoked_at IS NULL;"
    )


def unset_language_sql(person: Person) -> str:
    # See the module docstring, «The account language».
    return f'UPDATE "user" SET "preferredLanguage" = NULL WHERE id = {literal(person.user_id)};'


def sweep_sql(cast: Cast) -> str:
    """The SQL half of `--undo`. Every statement names the cast's ids.

    Spots are community data: `spots.created_by` is `SET NULL`, so an account
    deletion alone would leave them published with no author. They go first.
    """
    return "\n".join(
        [
            "BEGIN;",
            "SELECT set_config('app.platform', 'on', true);",
            f"DELETE FROM spots WHERE created_by IN {in_list(cast.user_ids)};",
            f"DELETE FROM organization WHERE id IN {in_list(cast.org_ids)};",
            f'DELETE FROM "user" WHERE id IN {in_list(cast.user_ids)};',
            "COMMIT;",
        ]
    )


async def existing_people(db: Database, cast: Cast) -> set[str]:
    rows = await db.rows(f'SELECT id FROM "user" WHERE id IN {in_list(cast.user_ids)};')
    return {row[0] for row in rows if row[0]}


async def existing_orgs(db: Database, cast: Cast) -> set[str]:
    rows = await db.rows(f"SELECT id FROM organization WHERE id IN {in_list(cast.org_ids)};")
    return {row[0] for row in rows if row[0]}


async def check_no_collision(db: Database, cast: Cast) -> None:
    """A slug, an email or a handle already held by somebody ELSE stops the run.

    The ids are ours; the slug, the address and the handle are unique across the
    platform, and inserting ours over somebody's would fail half-way — or, for the
    handle, be refused by the API after the accounts exist. Better said first.
    """
    problems = []
    for person in cast.people:
        rows = await db.rows(
            f"SELECT id FROM organization WHERE slug = {literal(person.org_slug)} "
            f"AND id <> {literal(person.org_id)};"
        )
        if rows:
            problems.append(f"slug «{person.org_slug}» is another organisation's")
        rows = await db.rows(
            f'SELECT id FROM "user" WHERE lower(email) = lower({literal(person.email)}) '
            f"AND id <> {literal(person.user_id)};"
        )
        if rows:
            problems.append(f"address {person.email} belongs to another account")
        if person.handle:
            rows = await db.rows(
                "SELECT user_id FROM community_profile "
                f"WHERE lower(handle) = lower({literal(person.handle)}) "
                f"AND user_id <> {literal(person.user_id)};"
            )
            if rows:
                problems.append(f"handle «{person.handle}» is somebody else's")
    if problems:
        raise SeedError("the cast collides with existing data: " + "; ".join(problems))


async def spots_of(db: Database, person: Person) -> list[tuple[str, str]]:
    rows = await db.rows(
        "SELECT id::text, slug FROM spots "
        f"WHERE created_by = {literal(person.user_id)} ORDER BY created_at, id;"
    )
    return [(row[0] or "", row[1] or "") for row in rows]


async def count_for(db: Database, table: str, org_id: str) -> int:
    rows = await db.rows(f"SELECT count(*)::text FROM {table} WHERE tenant_id = {literal(org_id)};")
    return int(rows[0][0] or 0) if rows else 0


# ---------------------------------------------------------------------------
# The API
# ---------------------------------------------------------------------------

ClientFactory = Callable[[str], httpx2.AsyncClient]


def http_client_factory(env: str) -> ClientFactory:
    def build(token: str) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=API_URLS[env],
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx2.Timeout(90.0),
        )

    return build


def _ok(response: httpx2.Response) -> object:
    if response.status_code >= 400:
        raise SeedError(
            f"{response.request.method} {response.request.url.path} -> "
            f"{response.status_code}: {response.text[:600]}"
        )
    if not response.content:
        return None
    return response.json()


@dataclass
class Report:
    lines: list[str]

    def say(self, line: str) -> None:
        self.lines.append(line)
        print(f"   {line}")


class Seeder:
    """The API half of a run, as one person or the other."""

    def __init__(self, owner: httpx2.AsyncClient, other: httpx2.AsyncClient, report: Report):
        self.owner = owner
        self.other = other
        self.report = report

    # -- the owner's studio ------------------------------------------------

    async def profile(self, api: httpx2.AsyncClient, person: Person) -> None:
        _ok(
            await api.patch(
                "/v1/spots/me/profile",
                json={
                    "display_name": person.display_name,
                    "handle": person.handle,
                    "public_profile": person.public_profile,
                },
            )
        )

    async def aircraft(self) -> str:
        fleet = _ok(await self.owner.get("/v1/equipment"))
        mine = [e for e in fleet if (e.get("brand"), e.get("model")) == AIRCRAFT]  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
        if mine:
            return mine[0]["id"]
        models = _ok(await self.owner.get("/v1/equipment-models"))
        entry = next(m for m in models if (m.get("brand"), m.get("model")) == AIRCRAFT)  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
        created = _ok(
            await self.owner.post(
                "/v1/equipment",
                json={
                    "brand": AIRCRAFT[0],
                    "model": AIRCRAFT[1],
                    "catalog_model_id": entry["id"],
                    "category": "DRONE_STAB",
                    "status": "OPERATIONAL",
                    "weight_g": entry.get("weight_g"),
                    "eas_class": entry.get("eas_class"),
                    "class_label_confirmed": True,
                },
            )
        )
        self.report.say(f"aircraft {AIRCRAFT[0]} {AIRCRAFT[1]} created")
        return created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]

    async def crew_card(self, person: Person) -> str:
        crew = _ok(await self.owner.get("/v1/crew"))
        first, _, surname = person.name.partition(" ")
        for card in crew:  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
            if card.get("email") == person.email:
                return card["id"]
        created = _ok(
            await self.owner.post(
                "/v1/crew",
                json={"first_name": first, "first_surname": surname or None, "email": person.email},
            )
        )
        self.report.say(f"crew card {person.name} created")
        return created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]

    async def location(self) -> str:
        places = _ok(await self.owner.get("/v1/locations"))
        for place in places:  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
            if place.get("name") == LOCATION_NAME:
                return place["id"]
        created = _ok(
            await self.owner.post(
                "/v1/locations",
                json={
                    "name": LOCATION_NAME,
                    "lat": MAGDALENA[0],
                    "lon": MAGDALENA[1],
                    "region": "Cantabria",
                    "environment": "URBAN",
                    # Measured by the API from the point (#309); these are the
                    # client's guess and the measurement replaces them.
                    "in_ctr": False,
                    "near_aerodrome": False,
                    "in_protected_area": False,
                },
            )
        )
        self.report.say(f"location {LOCATION_NAME} created")
        return created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]

    async def project(self, content: Content) -> str:
        body = {
            "title": content.project_title,
            "logline": content.project_logline,
            "status": "SHOOT",
            "client_confidential": False,
        }
        projects = _ok(await self.owner.get("/v1/projects"))
        if projects:
            project_id = projects[0]["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]
            _ok(await self.owner.patch(f"/v1/projects/{project_id}", json=body))
            return project_id
        created = _ok(await self.owner.post("/v1/projects", json=body))
        self.report.say("project created")
        return created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]

    async def shoot(self, project_id: str, location_id: str, today: date, content: Content) -> str:
        body = {
            "project_id": project_id,
            "location_id": location_id,
            "scheduled_date": today.isoformat(),
            "start_time": SHOOT_START.isoformat(timespec="minutes"),
            "end_time": SHOOT_END.isoformat(timespec="minutes"),
            "is_night": False,
            "max_height_m": SHOOT_CEILING_M,
            "operation_type": "VLOS",
            "status": "PLANNED",
            "notes": content.shoot_notes,
        }
        shoots = [
            s for s in _ok(await self.owner.get("/v1/shoots")) if s["project_id"] == project_id
        ]
        if shoots:
            shoot_id = shoots[0]["id"]
            _ok(await self.owner.patch(f"/v1/shoots/{shoot_id}", json=body))
            self.report.say(f"shoot moved to {today.isoformat()}")
            return shoot_id
        created = _ok(await self.owner.post("/v1/shoots", json=body))
        self.report.say(f"shoot created for {today.isoformat()}")
        return created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]

    async def shoot_team(self, shoot_id: str, crew_id: str, aircraft_id: str) -> None:
        _ok(await self.owner.put(f"/v1/shoots/{shoot_id}/equipment", json=[aircraft_id]))
        detail = _ok(await self.owner.get(f"/v1/shoots/{shoot_id}"))
        assigned = {c.get("crew_member_id") for c in detail.get("crew") or []}  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
        if crew_id not in assigned:
            _ok(
                await self.owner.post(
                    f"/v1/shoots/{shoot_id}/crew",
                    json={"crew_member_id": crew_id, "role": "PILOT", "signs": True},
                )
            )

    async def checklist(self, shoot_id: str, content_language: str) -> tuple[int, int]:
        """The shoot's operational checklist, half done, in the content's language.

        In Spanish it is the two house templates, instantiated. In English it is
        the same lines typed as the studio's OWN points, because the house points
        translate their LABEL by key (#248) and not their SECTION, which stays in
        Spanish on the row — an English screen would carry Spanish headings.
        The labels are read back from the API, so they are the house's English.
        """
        path = f"/v1/shoots/{shoot_id}/operational-checklist"
        house_keys = ("preshoot.", "preflight.")
        items = _ok(await self.owner.get(path))
        house = [i for i in items if (i.get("item_key") or "").startswith(house_keys)]  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
        own = [i for i in items if i not in house]  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
        if content_language == "es":
            for item in own:
                _ok(await self.owner.delete(f"{path}/items/{item['id']}"))
            if not house:
                await self._instantiate(path)
        elif house or not own:
            if not house:
                await self._instantiate(path)
                house = _ok(await self.owner.get(path))
            lines = [
                (SECTIONS_EN.get(item["section"], item["section"]), item["label"]) for item in house
            ]
            for item in [*house, *own]:
                _ok(await self.owner.delete(f"{path}/items/{item['id']}"))
            for section, label in lines:
                _ok(
                    await self.owner.post(
                        f"{path}/items", json={"label": label, "section": section}
                    )
                )
        items = _ok(await self.owner.get(path))
        done = 0
        for index, item in enumerate(items):  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            wanted = "DONE" if index < CHECKLIST_DONE else "TODO"
            done += wanted == "DONE"
            if item.get("state") != wanted:
                _ok(await self.owner.patch(f"{path}/items/{item['id']}", params={"state": wanted}))
        return done, len(items)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]

    async def _instantiate(self, path: str) -> None:
        templates = _ok(await self.owner.get("/v1/checklist-templates"))
        for kind in ("PRESHOOT", "PREFLIGHT"):
            template = next(t for t in templates if t["kind"] == kind)  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
            _ok(await self.owner.post(path, json={"template_id": template["id"]}))

    async def documents(self, today: date, content: Content, aircraft_id: str) -> None:
        papers = _ok(await self.owner.get("/v1/documents"))
        wanted = (
            (
                "INSURANCE",
                content.insurance_title,
                today + timedelta(days=POLICY_EXPIRES_IN_DAYS),
                today - timedelta(days=365 - POLICY_EXPIRES_IN_DAYS),
                "DEMO-RC-0001",
            ),
            (
                "OPERATOR_REGISTRATION",
                content.registration_title,
                None,
                today - timedelta(days=420),
                "DEMO-UAS-0001",
            ),
        )
        for kind, title, expires, issued, number in wanted:
            existing = [p for p in papers if p.get("kind") == kind]  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
            if existing:
                document_id = existing[0]["id"]
            else:
                pdf = demo_pdf(
                    "Documento de demostracion / Demonstration document",
                    [
                        "Estudio Norte - cuenta de demostracion de Aerset.",
                        "Sin validez: no es un documento real.",
                        "Aerset demo account. Not a real document.",
                    ],
                )
                created = _ok(
                    await self.owner.post(
                        "/v1/documents",
                        data={"category": "PILOT", "kind": kind, "title": title},
                        files={"file": (f"{kind.lower()}-demo.pdf", pdf, "application/pdf")},
                    )
                )
                document_id = created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]
                self.report.say(f"document {kind} uploaded")
            _ok(
                await self.owner.patch(
                    f"/v1/documents/{document_id}",
                    json={
                        "title": title,
                        "kind": kind,
                        "expires_on": expires.isoformat() if expires else None,
                        "issued_on": issued.isoformat(),
                        "issuer": content.issuer if kind == "INSURANCE" else "AESA",
                        "holder": CAST.owner.org_name,
                        "doc_number": number,
                        "confirmed": True,
                    },
                )
            )
            if kind == "INSURANCE":
                _ok(
                    await self.owner.put(
                        f"/v1/documents/{document_id}/equipment",
                        json={"equipment_ids": [aircraft_id]},
                    )
                )

    async def operator(self, today: date, content: Content) -> None:
        """The MIR block of the studio: what «Papeles» reads first. Only the
        studio's own facts — no document number, no phone, no address of a
        person: the demo carries no personal data, fictitious or not."""
        _ok(
            await self.owner.put(
                "/v1/tenant/operator",
                json={
                    "op_legal_name": CAST.owner.org_name,
                    "op_registration_number": "DEMO-UAS-0001",
                    "op_city": "Santander",
                    "op_province": "Cantabria",
                    "pil_first_name": CAST.owner.name.partition(" ")[0],
                    "pil_first_surname": CAST.owner.name.partition(" ")[2] or None,
                    "pil_insurance_policy": "DEMO-RC-0001",
                    "pil_insurer": content.issuer,
                    "pil_insurance_valid_until": (
                        today + timedelta(days=POLICY_EXPIRES_IN_DAYS)
                    ).isoformat(),
                },
            )
        )

    async def flights(
        self, today: date, content: Content, aircraft_id: str, location_id: str, pilot: str
    ) -> None:
        logbook = _ok(await self.owner.get("/v1/flights"))
        by_file = {f.get("log_filename"): f for f in logbook}  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
        for plan, name in zip(FLIGHTS, content.flight_names, strict=True):
            flown_on = today - timedelta(days=plan.days_ago)
            human = {
                "equipment_id": aircraft_id,
                "location_id": location_id if plan.at_location else None,
                "place": plan.place,
                "display_name": name,
                "activity": content.flight_activity,
                "pilot_name": pilot,
                "flown_on": flown_on.isoformat(),
                "start_time": plan.start.isoformat(timespec="minutes"),
                "end_time": (
                    datetime.combine(flown_on, plan.start) + timedelta(minutes=plan.minutes)
                )
                .time()
                .isoformat(timespec="minutes"),
                "duration_min": plan.minutes,
            }
            existing = by_file.get(plan.filename)
            if existing:
                _ok(await self.owner.patch(f"/v1/flights/{existing['id']}", json=human))
                continue
            proposal = _ok(
                await self.owner.post(
                    "/v1/flights/import",
                    files={"file": (plan.filename, airdata_csv(plan, flown_on), "text/csv")},
                )
            )
            log = {
                "source": proposal["source"],  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]
                "filename": plan.filename,
                "polyline": proposal.get("polyline"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
                "points": proposal.get("track_points"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
                "max_altitude_m": proposal.get("max_altitude_m"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
                "max_distance_m": proposal.get("max_distance_m"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
                "max_speed_kmh": proposal.get("max_speed_kmh"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
                "travelled_m": proposal.get("travelled_m"),  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
            }
            _ok(await self.owner.post("/v1/flights", json={**human, "log": log}))
            self.report.say(f"flight {plan.filename} imported ({flown_on.isoformat()})")

    # -- the community -----------------------------------------------------

    async def spot(
        self,
        api: httpx2.AsyncClient,
        existing: list[tuple[str, str]],
        text: SpotText,
        body: dict,
        photo: Path,
        label: str,
    ) -> str:
        payload = {
            **body,
            "name": text.name,
            "description": text.description,
            "access_notes": text.access_notes,
            "takeoff_notes": text.takeoff_notes,
        }
        if existing:
            spot_id = existing[0][0]
            _ok(await api.put(f"/v1/spots/{spot_id}", json=payload))
        else:
            created = _ok(await api.post("/v1/spots", json=payload))
            spot_id = created["id"]  # pyright: ignore[reportIndexIssue]  # ty: ignore[not-subscriptable]
            self.report.say(f"spot «{text.name}» published ({label})")
        return spot_id

    async def photo_once(self, api: httpx2.AsyncClient, db: Database, spot_id: str, photo: Path):
        rows = await db.rows(
            f"SELECT count(*)::text FROM spot_photos WHERE spot_id = {literal(spot_id)};"
        )
        if rows and int(rows[0][0] or 0) > 0:
            return
        _ok(
            await api.post(
                f"/v1/spots/{spot_id}/photos",
                files={
                    "file": (photo.name, await asyncio.to_thread(photo.read_bytes), "image/jpeg")
                },
            )
        )
        self.report.say(f"photo {photo.name} uploaded")

    async def route_once(
        self, api: httpx2.AsyncClient, spot_id: str, today: date, route: WalkingRoute
    ) -> None:
        """Only the spot's author can upload its route, so `api` is the author."""
        tracks = _ok(await api.get(f"/v1/spots/{spot_id}/tracks"))
        if tracks:
            return
        _ok(
            await api.post(
                f"/v1/spots/{spot_id}/tracks",
                files={
                    "file": (
                        route.filename,
                        walking_gpx(today - timedelta(days=12), route),
                        "application/gpx+xml",
                    )
                },
            )
        )
        self.report.say(f"walking route {route.filename} uploaded")

    async def review(
        self, api: httpx2.AsyncClient, spot_id: str, today: date, comment: str
    ) -> None:
        """`api` is whoever rates: a review is never the author's own."""
        _ok(
            await api.post(
                f"/v1/spots/{spot_id}/rating",
                json={
                    "rating": 5,
                    "comment": comment,
                    "flew_on": (today - timedelta(days=12)).isoformat(),
                },
            )
        )

    async def language(self, language: str) -> None:
        _ok(await self.owner.patch("/v1/me/preferences", json={"preferred_language": language}))


OWNER_SPOT = {
    "lat": CABO_MAYOR[0],
    "lon": CABO_MAYOR[1],
    "takeoff_lat": CABO_MAYOR_TAKEOFF[0],
    "takeoff_lon": CABO_MAYOR_TAKEOFF[1],
    "access_modes": ["coche_y_caminata"],
    "access_minutes": 10,
    "access_difficulty": 1,
    "environment": ["costa", "acantilado", "mirador"],
    "drone_types": ["estabilizado", "micro_fpv"],
    "best_time": ["puesta_sol", "amanecer"],
    "obstacles": ["ninguno"],
    "cautions": ["entrada_personas", "muy_ventosa"],
    "takeoff_flags": ["landing_pad"],
    "notes": None,
    "video": None,
}

OTHER_SPOT = {
    "lat": URRO_DEL_MANZANO[0],
    "lon": URRO_DEL_MANZANO[1],
    "takeoff_lat": URRO_TAKEOFF[0],
    "takeoff_lon": URRO_TAKEOFF[1],
    "access_modes": ["coche_y_caminata"],
    "access_minutes": 15,
    "access_difficulty": 2,
    "environment": ["costa", "acantilado", "paisaje"],
    "drone_types": ["estabilizado"],
    "best_time": ["puesta_sol"],
    "obstacles": ["ninguno"],
    "cautions": ["muy_ventosa", "sobre_agua"],
    "takeoff_flags": [],
    "notes": None,
    "video": None,
}


# ---------------------------------------------------------------------------
# The runs
# ---------------------------------------------------------------------------


@dataclass
class Options:
    env: str
    apply: bool
    language: str = "unset"
    content: str = "es"
    phone_link: Path | None = None
    today: date | None = None


async def _with_credentials(
    db: Database,
    cast: Cast,
    clients: ClientFactory,
    work: Callable[[httpx2.AsyncClient, httpx2.AsyncClient], Awaitable[None]],
) -> None:
    """Mint one short-lived credential per person, do the work, revoke them.

    Revoked in a `finally`: a run that dies half-way does not leave a live bearer
    behind. The plaintext never leaves this frame.
    """
    tokens = {person.user_id: new_legacy_token() for person in cast.people}
    await db.execute(
        "\n".join(mint_sql(p, tokens[p.user_id], SEEDER_TOKEN_NAME) for p in cast.people)
    )
    try:
        async with (
            clients(tokens[cast.owner.user_id]) as owner,
            clients(tokens[cast.other.user_id]) as other,
        ):
            await work(owner, other)
    finally:
        await db.execute(revoke_sql(cast, SEEDER_TOKEN_NAME))


async def plan(db: Database, cast: Cast) -> list[str]:
    """What exists now. The dry run prints this and writes nothing."""
    people = await existing_people(db, cast)
    orgs = await existing_orgs(db, cast)
    lines = []
    for person in cast.people:
        lines.append(
            f"{person.name:12} account {'present' if person.user_id in people else 'TO CREATE'} · "
            f"studio «{person.org_name}» {'present' if person.org_id in orgs else 'TO CREATE'}"
        )
    if cast.owner.org_id in orgs:
        for table in ("flights", "documents", "shoots", "equipment"):
            lines.append(f"{table:12} {await count_for(db, table, cast.owner.org_id)} row(s)")
    for person in cast.people:
        if person.user_id in people:
            lines.append(f"spots of {person.name}: {len(await spots_of(db, person))}")
    return lines


async def seed(db: Database, cast: Cast, clients: ClientFactory, options: Options) -> Report:
    report = Report([])
    content = CONTENT[options.content]
    today = options.today or today_in_madrid()
    await check_no_collision(db, cast)
    await db.execute(identity_sql(cast))
    report.say(f"accounts and studios in place ({', '.join(cast.org_ids)})")

    async def work(owner: httpx2.AsyncClient, other: httpx2.AsyncClient) -> None:
        seeder = Seeder(owner, other, report)
        if options.language in ("es", "en"):
            await seeder.language(options.language)
        await seeder.profile(owner, cast.owner)
        await seeder.profile(other, cast.other)
        aircraft_id = await seeder.aircraft()
        crew_id = await seeder.crew_card(cast.owner)
        location_id = await seeder.location()
        project_id = await seeder.project(content)
        shoot_id = await seeder.shoot(project_id, location_id, today, content)
        await seeder.shoot_team(shoot_id, crew_id, aircraft_id)
        done, total = await seeder.checklist(shoot_id, options.content)
        report.say(f"checklist {done}/{total} done")
        await seeder.documents(today, content, aircraft_id)
        await seeder.operator(today, content)
        report.say(f"policy expires {today + timedelta(days=POLICY_EXPIRES_IN_DAYS)}")
        await seeder.flights(today, content, aircraft_id, location_id, cast.owner.name)
        owner_spot = await seeder.spot(
            owner,
            await spots_of(db, cast.owner),
            content.spot_owner,
            OWNER_SPOT,
            ASSETS / "spot-owner.jpg",
            cast.owner.name,
        )
        await seeder.photo_once(owner, db, owner_spot, ASSETS / "spot-owner.jpg")
        await seeder.route_once(owner, owner_spot, today, OWNER_ROUTE)
        other_spot = await seeder.spot(
            other,
            await spots_of(db, cast.other),
            content.spot_other,
            OTHER_SPOT,
            ASSETS / "spot-other.jpg",
            cast.other.name,
        )
        await seeder.photo_once(other, db, other_spot, ASSETS / "spot-other.jpg")
        await seeder.route_once(other, other_spot, today, OTHER_ROUTE)
        # Each rates the other's spot. Pablo's, seen from Laura's phone, is the one
        # the store screenshots show: somebody else's spot carries no owner controls.
        await seeder.review(other, owner_spot, today, content.review_comment)
        await seeder.review(owner, other_spot, today, content.review_of_other)

    await _with_credentials(db, cast, clients, work)
    if options.language == "unset":
        await db.execute(unset_language_sql(cast.owner))
    report.say(f"account language: {options.language} · content: {options.content}")
    if options.phone_link is not None:
        await write_phone_link(db, cast, options.phone_link)
        report.say(f"phone link written to {options.phone_link} (0600)")
    return report


async def write_phone_link(db: Database, cast: Cast, path: Path) -> None:
    """A one-shot legacy `aex_` for the phone of whoever takes the screenshots.

    Linking it trades it for a rotating pair (`POST /v1/auth/upgrade`), which is
    why it is a credential of its OWN: that trade spends this one and nothing else.

    **The reviewers' link is NOT this one.** It is the reusable «review demo»
    credential of migration 0148 (#331), minted for this studio by the owner's
    script, which writes it to a 0600 file and never to stdout:

        uv run python -m aerset_api.scripts.review_demo mint \\
            --tenant review-estudio-norte --user review-laura-gomez --out <new file>

    That one survives every redemption; this one is spent by the first phone.
    """
    token = new_phone_link_token()
    await db.execute(mint_sql(cast.owner, token, PHONE_TOKEN_NAME))
    rows = await db.rows(
        f"SELECT id::text FROM extension_tokens WHERE token_hash = {literal(hash_token(token))};"
    )
    link = f"{LINK_SCHEME}?token={token}&id={rows[0][0]}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(link)


async def revoke_phone_links(db: Database, cast: Cast) -> None:
    await db.execute(revoke_sql(cast, PHONE_TOKEN_NAME))


async def undo(db: Database, cast: Cast, clients: ClientFactory) -> Report:
    report = Report([])
    people = await existing_people(db, cast)
    orgs = await existing_orgs(db, cast)
    by_door = cast.owner.user_id in people and cast.owner.org_id in orgs
    by_door = by_door and cast.other.user_id in people and cast.other.org_id in orgs
    if by_door:

        async def work(owner: httpx2.AsyncClient, other: httpx2.AsyncClient) -> None:
            for api, person in ((owner, cast.owner), (other, cast.other)):
                for spot_id, slug in await spots_of(db, person):
                    _ok(await api.delete(f"/v1/spots/{spot_id}"))
                    report.say(f"spot {slug} deleted by its author")
            for paper in _ok(await owner.get("/v1/documents")):  # pyright: ignore[reportGeneralTypeIssues]  # ty: ignore[not-iterable]
                _ok(await owner.delete(f"/v1/documents/{paper['id']}"))
                report.say(f"document {paper.get('kind')} deleted")
            for api, person in ((owner, cast.owner), (other, cast.other)):
                _ok(await api.delete("/v1/account"))
                report.say(f"account of {person.name} deleted through DELETE /v1/account")

        try:
            await _with_credentials(db, cast, clients, work)
        except SeedError as exc:
            # The account is gone by then and the revocation had nothing to hit;
            # anything else is reported, and the sweep below still runs.
            report.say(f"API half stopped: {exc}")
    await db.execute(sweep_sql(cast))
    left = await existing_people(db, cast) | await existing_orgs(db, cast)
    if left:
        raise SeedError(f"still present after the sweep: {sorted(left)}")
    report.say("nothing of the cast is left")
    return report


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("env", choices=sorted(API_URLS))
    parser.add_argument("--apply", action="store_true", help="write (default: dry run)")
    parser.add_argument("--undo", action="store_true", help="remove the review studio")
    parser.add_argument("--language", choices=("unset", "es", "en"), default="unset")
    parser.add_argument("--content", choices=sorted(CONTENT), default="es")
    parser.add_argument("--phone-link", type=Path, help="write a one-shot phone link here (0600)")
    parser.add_argument("--revoke-phone-links", action="store_true")
    parser.add_argument("--confirm", help="must repeat the environment for pro")
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    db = PsqlDatabase(args.env)
    print(f"== review studio · {args.env} · {API_URLS[args.env]}")
    for line in await plan(db, CAST):
        print(f"   {line}")
    if not args.apply:
        action = "undo" if args.undo else "seed"
        print(f"\n   DRY RUN: nothing written. Pass --apply to {action}.")
        return 0
    if args.env == "pro" and args.confirm != "pro":
        print("\n!! pro: pass --confirm pro to write to PRODUCTION.", file=sys.stderr)
        return 2
    clients = http_client_factory(args.env)
    try:
        if args.undo:
            await undo(db, CAST, clients)
        elif args.revoke_phone_links:
            await revoke_phone_links(db, CAST)
            print("   phone links revoked")
        else:
            await seed(
                db,
                CAST,
                clients,
                Options(
                    env=args.env,
                    apply=True,
                    language=args.language,
                    content=args.content,
                    phone_link=args.phone_link,
                ),
            )
    except SeedError as exc:
        print(f"\n!! {exc}", file=sys.stderr)
        return 1
    print(f"\n   done. Studio id: {CAST.owner.org_id} («{CAST.owner.org_name}»)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
