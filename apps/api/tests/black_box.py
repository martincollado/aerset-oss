# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the two black-box test modules share (issues #242 and #243).

`test_dji_import_route.py` drives the way IN and `test_replay_routes.py` the way
OUT, and both need the same three things in front of them: two studios alive at
once, two people inside one of them, and a real `replay.v1` blob. They are here
and not copied into each file for the reason the repository already writes down
about the flight-log samples — «only one set, so there are not two truths about
what a Litchi CSV looks like». Two studios built two ways would be two different
claims about what isolation means.

**It is not named `test_…` on purpose**, so pytest never collects it as a module
of tests; the three fixtures reach the suite through `conftest.py`, which imports
them. The helpers are ordinary functions and are imported by name.

## It owns its ROWS and, since wave 80, its FILES

`black_box_studios` removed its two studios and its three accounts from the start,
which is right and was not enough: the routes these files drive UPLOAD, and with
`STORAGE_BACKEND=local` — what a laptop runs — an upload writes under
`storage_local_dir` in a directory named after the tenant. `DELETE FROM organization`
cascades to `flight_import_jobs` and to `documents` and **touches nothing on disk**.

Measured on 2026-09-12, with the database already purged by wave 79: **7.664
`blackbox-…` directories holding 12.118 files and 47,3 MB** on this laptop, a
directory per test per run accumulated over four waves. They are gone and the fixture
now removes its own, through `owning.forget_the_store` — which takes one tenant id at
a time and never a prefix, the same rule `test_tests_own_their_rows.py` enforces for
SQL.
"""

from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager

import httpx2
import pytest
import pytest_asyncio
from owning import forget_the_store
from sqlalchemy import text

from aerset_api import deps
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.main import app
from aerset_domain.djilog import encode_replay
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: The four tables migration 0105 creates. Their absence is a SKIP with the
#: migration named, never a pass: a suite that goes green because the schema is
#: not there is the failure mode `CLAUDE.md` records for every test that talks to
#: PostgreSQL.
BLACK_BOX_TABLES = ("flight_import_jobs", "flight_telemetry", "flight_events", "flight_photos")


@pytest_asyncio.fixture
async def black_box_admin_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            present = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_name = ANY(:names)"
                    ),
                    {"names": list(BLACK_BOX_TABLES)},
                )
            ).scalar_one()
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    if present != len(BLACK_BOX_TABLES):
        await engine.dispose()
        pytest.skip("migration 0105 is not applied: run `alembic upgrade head`")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def black_box_engine():
    eng = build_engine(APP_URL)
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await eng.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def black_box_studios(black_box_admin_engine):
    """TWO studios, and TWO people inside the first one.

    Two studios because a test with one cannot fail the way these routes fail:
    with a single studio in the database every statement looks isolated. Two
    people in one studio because the pilot's series is the one thing that is not
    visible to a whole studio, and one account cannot show that either.
    """
    ids = [f"blackbox-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    users = [f"u-{uuid.uuid4().hex[:8]}" for _ in range(3)]
    async with black_box_admin_engine.begin() as conn:
        for tid in ids:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
        for u in users:
            await conn.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
                {"u": u, "e": f"{u}@example.test"},
            )
    yield {"tenants": ids, "users": users}
    async with black_box_admin_engine.begin() as conn:
        for tid in ids:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        for u in users:
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": u})
    # The other half, and the one the cascade cannot reach: an uploaded record lives
    # on disk under the tenant's own directory. See this module's header for what four
    # waves of not doing this cost.
    forget_the_store(*ids)


@asynccontextmanager
async def as_(engine, tenant_id: str, user_id: str, *, role=MemberRole.OWNER, locale: str = "es"):
    """An HTTP client bound to one PERSON of one studio, RLS context really set.

    The person and not just the studio: `Principal` carries a `user_id` and a
    `role`, and both of them decide something on these routes — an import belongs
    to the account that made it, and the pilot's series is the owner's.
    """
    factory = build_session_factory(engine)
    principal = Principal(user_id, f"{user_id}@example.test", tenant_id, role, locale)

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
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test/v1"
        ) as http:
            yield http
    finally:
        app.dependency_overrides.clear()


def a_dji_header(*, version: int = 14, detail_offset: int = 809, size: int = 4096) -> bytes:
    """A prefix with the shape all thirty-five of the owner's records have.

    Measured, not invented: `detail_offset` is 809 in every one of them,
    `detail_length` 436, the version byte 14, and the byte after it 0, 1 or 2
    (four, five and twenty-six files). Everything past the prefix is AES, so
    filler that looks random is the honest stand-in — and it is deliberately
    DETERMINISTIC, because a probe that fails once a fortnight is a probe
    somebody deletes.
    """
    prefix = detail_offset.to_bytes(8, "little") + (436).to_bytes(2, "little")
    prefix += bytes([version, 2])
    return prefix + bytes(((i * 37) % 251) + 1 for i in range(size - len(prefix)))


def a_replay(lat: float = 43.4623, lon: float = -3.8099, points: int = 8) -> bytes:
    """A real `replay.v1` blob, through the encoder the worker uses.

    Not a handful of made-up bytes: this is copied into a column the replay route
    later decodes, and a stand-in would let a change of format pass both halves
    of these tests while breaking the screen.
    """
    return encode_replay(
        t_ms=[i * 100 for i in range(points)],
        lat=[lat + i * 1e-5 for i in range(points)],
        lon=[lon - i * 1e-5 for i in range(points)],
        series={
            "height": [float(i) for i in range(points)],
            "speed": [float(i) / 2 for i in range(points)],
            "battery": [float(100 - i) for i in range(points)],
        },
        sample_hz=10.0,
    )


def a_pilot_track(lat: float, lon: float, points: int = 8) -> bytes:
    """The pilot's own positions, in the same container and a separate blob."""
    return encode_replay(
        t_ms=[i * 100 for i in range(points)],
        lat=[lat for _ in range(points)],
        lon=[lon for _ in range(points)],
        series={},
        sample_hz=10.0,
    )


async def upload(client, data: bytes, *, name: str = "DJIFlightRecord.txt"):
    """One file and NOTHING else in the body.

    That emptiness is the point since ADR-026's amendment 3: the route used to
    take a `consent` form field and this helper used to send it. Adding a field
    back here would let a test pass over a route that still read one.
    """
    return await client.post(
        "/flights/import",
        files={"file": (name, data, "text/plain")},
    )


async def upload_a_batch(client, files: list[tuple[str, bytes]]):
    """The batch address, with one part per file under the SAME field name.

    That repetition is the whole shape of the route — `list[UploadFile]` is how
    FastAPI reads a repeated multipart field — so a helper that sent one part with
    a list inside would be testing something else.
    """
    return await client.post(
        "/flights/import/batch",
        files=[("files", (name, data, "text/plain")) for name, data in files],
    )


async def a_drone(client, tag: str) -> str:
    r = await client.post(
        "/equipment",
        json={
            "category": "DRONE_STAB",
            "brand": "DJI",
            "model": f"Mini 3 Pro {tag}",
            "serial": f"SN-{tag}",
            "weight_g": 249,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def finish_the_job(
    admin_engine, job_id, *, proposal, telemetry, events, photos, pilot=None
) -> None:
    """What the worker does when it has read a record — through its OWN definer.

    Through `app_platform_finish_flight_import` and not a plain `UPDATE`, because
    that function is the only door the worker has: the four tables are `FORCE`
    and the worker connects as the OWNER, so an ordinary statement there returns
    zero rows and NO error — the trap migration 0105's header names. Writing the
    fixture the same way is what keeps these tests honest about how the row
    really gets there.
    """
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT app_platform_finish_flight_import("
                "  :job, 'done', NULL, CAST(:proposal AS jsonb), CAST(:events AS jsonb), "
                "  CAST(:photos AS jsonb), :telemetry, :pilot)"
            ),
            {
                "job": job_id,
                "proposal": json.dumps(proposal),
                "events": json.dumps(events),
                "photos": json.dumps(photos),
                "telemetry": telemetry,
                "pilot": pilot,
            },
        )


async def fail_the_job(admin_engine, job_id, code: str) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT app_platform_finish_flight_import("
                "  :job, 'failed', :code, NULL, NULL, NULL, NULL, NULL)"
            ),
            {"job": job_id, "code": code},
        )


#: A proposal with the shape `djilog.DjiFlightSummary` serialises to. The names
#: are the ones `confirm_flight_import` reads, and they are the COLUMN names too
#: — see `_DJI_FLIGHT_COLUMNS`, which is why there is no mapping in between.
PROPOSAL = {
    "source": "DJI",
    "flown_on": "2026-05-14",
    "duration_min": 6,
    "point_count": 8,
    "sample_hz": 10.0,
    "polyline": "_p~iF~ps|U",
    "track_points": 8,
    "max_altitude_m": 41,
    "max_distance_m": 297,
    "aircraft_name": "Mini 3 Pro",
    "aircraft_sn": "SN-REAL-1",
    "battery_sn": "BAT-1",
    "camera_sn": "CAM-1",
    "rc_sn": "RC-1",
    "app_version": "1.14.4",
    "firmware": "01.00.0500",
    "photo_count": 1,
    "video_seconds": 92,
}
