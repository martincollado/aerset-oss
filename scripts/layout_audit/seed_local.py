# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fill the LOCAL dev tenant with something to look at, and open a panel session.

    uv run python scripts/layout_audit/seed_local.py

Run by `scripts/layout_audit/stack.sh up` and nothing else. It exists so the
layout sweep (ADR-058) measures pages with DATA on them: an empty studio is
all empty states, and an empty state never shows a column that is too narrow,
a table that pushes the page or a name cut with «…».

## What it writes, and through which doors

* **The studio, through the API**, as the dev tenant (`dev-bypass-token`, which
  only opens with `ENVIRONMENT=local`): the aircraft, the crew card, the
  location, the project, the shoot TODAY with its checklist half done, two
  documents, the operator block, five flights and a published spot. It reuses
  the review studio's `Seeder` (`scripts/seed_review_studio.py`) instead of
  copying it: the same invented content, the same product doors, so the sweep
  looks at the screens a reviewer would see. A client with a LONG name is added
  on purpose — long names are what overflow.
* **One flight WITH a black box, through the API and then SQL** (2026-10-01):
  the five above are CSV imports and carry no telemetry, so the analysis and
  the replay of every one of them is the «no telemetry» empty state — the one
  page of the studio whose layout the sweep could not measure. This one is the
  web's reference fixture (`apps/web/src/fixtures/replay-sample.json`) encoded
  with the real `encode_replay`, plus twelve photos and three recordings as
  `flight_events`, flown TODAY so it is the logbook's first row and the
  `{flight}` the sweep opens. The events are invented and say so in the flight's
  name; the track is the fixture's, already in the repository.
* **A panel session, through SQL**: one `session` row for the seeded owner and
  the cookie the panel's Better Auth would set, signed with the panel's LOCAL
  secret (the compose default). Written to `.layout-audit/panel-cookie` (0600)
  and never printed. The panel has no bypass on purpose, so this is how a
  laptop drives it without Google.

## What it refuses

Any API or database that is not on this machine: the host of both URLs must be
`127.0.0.1` or `localhost`, checked before the first request.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import importlib.util
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

import asyncpg
import httpx2

from aerset_domain.djilog import encode_replay

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / ".layout-audit"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

#: The compose default of `BACKOFFICE_AUTH_SECRET` (docker-compose.yml). The
#: stack script starts the panel with this same value.
PANEL_SECRET = "local-backoffice-secret-not-for-production-use"
PANEL_COOKIE = "aerset-admin.session_token"
DEV_TOKEN = "dev-bypass-token"
DEV_USER = "dev-user"

LONG_CLIENT = "Producciones Audiovisuales del Cantábrico y Montaña Palentina, Sociedad Limitada"


def _load_review_seeder():
    path = ROOT / "scripts" / "seed_review_studio.py"
    spec = importlib.util.spec_from_file_location("seed_review_studio", path)
    module = importlib.util.module_from_spec(spec)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
    sys.modules["seed_review_studio"] = module
    spec.loader.exec_module(module)  # pyright: ignore[reportOptionalMemberAccess]  # ty: ignore[unresolved-attribute]
    return module


def _refuse_remote(url: str, what: str) -> None:
    host = urlsplit(url.replace("+asyncpg", "")).hostname or ""
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"{what} no es local ({host}): este sembrado solo corre en un portátil")


def sign_cookie(value: str, secret: str) -> str:
    """Better Auth's signed cookie: `<value>.<base64 HMAC-SHA256>`, URL-encoded."""
    mac = hmac.new(secret.encode(), value.encode(), hashlib.sha256).digest()
    return quote(f"{value}.{base64.b64encode(mac).decode()}", safe="")


async def panel_session(admin_url: str) -> str:
    token = secrets.token_urlsafe(32)
    conn = await asyncpg.connect(admin_url.replace("+asyncpg", ""))
    try:
        await conn.execute(
            'INSERT INTO "session" (id, token, "userId", "expiresAt") '
            "VALUES ($1, $2, $3, now() + interval '1 day')",
            f"layout-audit-{secrets.token_hex(6)}",
            token,
            DEV_USER,
        )
    finally:
        await conn.close()
    return f"{PANEL_COOKIE}={sign_cookie(token, PANEL_SECRET)}"


async def has_spot(admin_url: str) -> bool:
    conn = await asyncpg.connect(admin_url.replace("+asyncpg", ""))
    try:
        return bool(
            await conn.fetchval("SELECT count(*) FROM spots WHERE created_by = $1", DEV_USER)
        )
    finally:
        await conn.close()


async def studio(api_url: str, admin_url: str) -> None:
    review = _load_review_seeder()
    content = review.CONTENT["es"]
    today = review.today_in_madrid()
    report = review.Report([])
    async with httpx2.AsyncClient(
        base_url=api_url,
        headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        timeout=httpx2.Timeout(90.0),
    ) as owner:
        seeder = review.Seeder(owner, owner, report)
        aircraft_id = await seeder.aircraft()
        crew_id = await seeder.crew_card(review.CAST.owner)
        location_id = await seeder.location()
        project_id = await seeder.project(content)
        shoot_id = await seeder.shoot(project_id, location_id, today, content)
        await seeder.shoot_team(shoot_id, crew_id, aircraft_id)
        await seeder.checklist(shoot_id, "es")
        await seeder.documents(today, content, aircraft_id)
        await seeder.operator(today, content)
        await seeder.flights(today, content, aircraft_id, location_id, review.CAST.owner.name)
        await black_box_flight(owner, admin_url, aircraft_id)
        if not await has_spot(admin_url):
            spot_id = await seeder.spot(
                owner,
                [],
                content.spot_owner,
                review.OWNER_SPOT,
                review.ASSETS / "spot-owner.jpg",
                "dev",
            )
            photo = review.ASSETS / "spot-owner.jpg"
            review._ok(
                await owner.post(
                    f"/v1/spots/{spot_id}/photos",
                    files={"file": (photo.name, photo.read_bytes(), "image/jpeg")},
                )
            )
            await seeder.route_once(owner, spot_id, today, review.OWNER_ROUTE)
        clients = review._ok(await owner.get("/v1/clients")) or []
        if not any(c.get("name") == LONG_CLIENT for c in clients):
            review._ok(
                await owner.post(
                    "/v1/clients",
                    json={
                        "name": LONG_CLIENT,
                        "contact_name": "María de las Nieves Fernández-Villaverde",
                        "contact_email": "produccion.cantabrico@example.test",
                    },
                )
            )
    print(f"estudio sembrado ({len(report.lines)} cambios)")


#: The flight with a black box. Its name says the media marks are invented.
BLACK_BOX_NAME = "Vuelo de ejemplo con fotos y vídeos (marcas inventadas)"

#: Twelve photos and three recordings (80 + 90 + 90 s = 4 min 20 s) over the
#: fixture's 7 min 12 s: «12 fotos · 3 vídeos (4 min 20 s)».
BLACK_BOX_PHOTOS_S = (15, 22, 118, 125, 131, 240, 252, 260, 275, 400, 410, 420)
BLACK_BOX_CLIPS_S = ((30, 110), (140, 230), (300, 390))


async def black_box_flight(api: httpx2.AsyncClient, admin_url: str, aircraft_id: str) -> None:
    import json
    from datetime import date

    conn = await asyncpg.connect(admin_url.replace("+asyncpg", ""))
    try:
        found = await conn.fetchrow(
            "SELECT f.id, t.flight_id IS NOT NULL AS boxed FROM flights f "
            "LEFT JOIN flight_telemetry t ON t.flight_id = f.id "
            "WHERE f.tenant_id = 'dev-tenant' AND f.display_name = $1",
            BLACK_BOX_NAME,
        )
        if found and found["boxed"]:
            return
        fixture = json.loads(
            (ROOT / "apps" / "web" / "src" / "fixtures" / "replay-sample.json").read_text()
        )
        series = {
            name: [0.0 if v is None else float(v) for v in column]
            for name, column in fixture["series"].items()
            if name not in ("isPhoto", "isVideo")
        }
        blob = encode_replay(
            t_ms=fixture["t_ms"],
            lat=fixture["lat"],
            lon=fixture["lon"],
            series=series,
            sample_hz=fixture["sample_hz"],
        )
        video_s = sum(b - a for a, b in BLACK_BOX_CLIPS_S)
        if found:
            flight_id = str(found["id"])
        else:
            flight_id = (
                await api.post(
                    "/v1/flights",
                    json={
                        "equipment_id": aircraft_id,
                        "flown_on": date.today().isoformat(),
                        "start_time": "18:33",
                        "duration_min": 7,
                        "place": "Castro Urdiales",
                        "display_name": BLACK_BOX_NAME,
                    },
                )
            ).json()["id"]
        async with conn.transaction():
            await conn.execute(
                "UPDATE flights SET aircraft_name = 'DJI Mini 3 Pro', log_source = 'DJI', "
                "photo_count = $2, video_seconds = $3 WHERE id = $1",
                flight_id,
                len(BLACK_BOX_PHOTOS_S),
                video_s,
            )
            await conn.execute(
                "INSERT INTO flight_telemetry (flight_id, tenant_id, sample_hz, point_count, blob) "
                "VALUES ($1, 'dev-tenant', $2, $3, $4)",
                flight_id,
                fixture["sample_hz"],
                len(fixture["t_ms"]),
                blob,
            )
            events = [
                (e["t_ms"], e["kind"], e["severity"], e["code"] or e["kind"], e["message"])
                for e in fixture["events"]
                if e["kind"] not in ("photo", "video_start", "video_stop")
            ]
            events += [(s * 1000, "photo", "info", "photo", "Foto") for s in BLACK_BOX_PHOTOS_S]
            for a, b in BLACK_BOX_CLIPS_S:
                events.append((a * 1000, "video_start", "info", "video_start", "Vídeo: inicio"))
                events.append((b * 1000, "video_stop", "info", "video_stop", "Vídeo: fin"))
            await conn.executemany(
                "INSERT INTO flight_events (flight_id, tenant_id, t_ms, kind, severity, code, "
                "message) VALUES ($1, 'dev-tenant', $2, $3, $4, $5, $6)",
                [(flight_id, *e) for e in events],
            )
    finally:
        await conn.close()
    print(f"vuelo con caja negra sembrado ({flight_id})")


async def main() -> None:
    api_url = os.environ.get("LAYOUT_API_URL", "http://127.0.0.1:18000")
    admin_url = os.environ["ADMIN_DATABASE_URL"]
    _refuse_remote(api_url, "LAYOUT_API_URL")
    _refuse_remote(admin_url, "ADMIN_DATABASE_URL")
    await studio(api_url, admin_url)
    STATE.mkdir(exist_ok=True)
    cookie = await panel_session(admin_url)
    target = STATE / "panel-cookie"
    target.unlink(missing_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(cookie)
    print(f"sesión del panel en {target.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
