# SPDX-License-Identifier: AGPL-3.0-or-later
"""`scripts/seed_review_studio.py`: the review studio, and above all its `--undo`.

What is pinned, against a real PostgreSQL (`scripts/ci_postgres.sh`):

1. **The SQL half is idempotent.** A second run of the identity statements writes
   nothing new — the studio is rebuilt the morning of every review.
2. **`--undo` reaches only its own rows.** A bystander account, studio and
   published spot survive it; the cast, its spots and everything cascading from
   its two organisations do not. Measured with the bystander written the same way
   the cast is, so a sweep keyed on anything wider than the cast's ids goes red.
3. **An `--undo` whose API half fails still sweeps.** The API door is the
   preferred way out (it deletes storage with the rows); when it cannot be used,
   the SQL sweep over the same ids is what guarantees nothing is left.
4. **The copies the script carries agree with the product**: the legacy prefix,
   the hash, and the synthetic flight logs read by the real flight-log parser.

It skips —never passes— when the database is not there.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import uuid
from datetime import date
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import text

from aerset_api.auth import hash_token as product_hash
from aerset_api.auth import new_extension_token
from aerset_api.community.tracks import parse_gpx
from aerset_domain.flightlog import parse_flight_log
from aerset_domain.persistence.database import build_engine
from aerset_domain.tokens import LEGACY_TOKEN_PREFIX

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "seed_review_studio.py"
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)


def _load():
    """`scripts/` is not a package and is not on the path — load it by file."""
    spec = importlib.util.spec_from_file_location("seed_review_studio", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["seed_review_studio"] = module
    spec.loader.exec_module(module)
    return module


srs = _load()


def _cast(tag: str):
    """The real cast's shape with ids of this test's own, so a run never touches
    a review studio that may exist in the local database."""
    people = []
    for base in (srs.CAST.owner, srs.CAST.other):
        people.append(
            srs.Person(
                user_id=f"{base.user_id}-{tag}",
                name=base.name,
                email=f"{tag}-{base.email}",
                org_id=f"{base.org_id}-{tag}",
                org_slug=f"{base.org_slug}-{tag}",
                org_name=base.org_name,
                member_id=f"{base.member_id}-{tag}",
                display_name=base.display_name,
                handle=f"{base.handle}-{tag}" if base.handle else None,
                public_profile=base.public_profile,
            )
        )
    return srs.Cast(owner=people[0], other=people[1])


@pytest.fixture
def database():
    engine = build_engine(ADMIN_URL)

    async def reachable():
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False
        finally:
            await engine.dispose()

    if not asyncio.run(reachable()):
        pytest.skip("No se llega a la base")
    return srs.DsnDatabase(ADMIN_URL)


def _count(db, sql: str) -> int:
    return int(asyncio.run(db.rows(sql))[0][0])


def _spot_sql(user_id: str, slug: str) -> str:
    return (
        "INSERT INTO spots (name, slug, lat, lon, created_by, status) VALUES "
        f"('{slug}', '{slug}', 43.49, -3.78, '{user_id}', 'published');"
    )


def test_the_identity_is_idempotent(database):
    cast = _cast(uuid.uuid4().hex[:8])
    try:
        asyncio.run(database.execute(srs.identity_sql(cast)))
        asyncio.run(database.execute(srs.identity_sql(cast)))
        ids = srs.in_list(cast.user_ids)
        orgs = srs.in_list(cast.org_ids)
        assert _count(database, f'SELECT count(*) FROM "user" WHERE id IN {ids}') == 2
        assert _count(database, f"SELECT count(*) FROM organization WHERE id IN {orgs}") == 2
        assert _count(database, f'SELECT count(*) FROM member WHERE "userId" IN {ids}') == 2
        assert (
            _count(
                database,
                "SELECT count(*) FROM tenant_settings "
                f"WHERE tenant_id IN {orgs} AND plan = '{srs.PLAN}'",
            )
            == 2
        )
        # The mail and push notices go off, so an expiring demo policy never mails.
        assert (
            _count(
                database,
                f'SELECT count(*) FROM "user" WHERE id IN {ids} '
                "AND NOT notices_by_email AND NOT notices_by_push",
            )
            == 2
        )
    finally:
        asyncio.run(database.execute(srs.sweep_sql(cast)))


def test_undo_reaches_only_its_own_rows(database):
    tag = uuid.uuid4().hex[:8]
    cast = _cast(tag)
    bystander = _cast(f"by{tag}")
    try:
        for who in (cast, bystander):
            asyncio.run(database.execute(srs.identity_sql(who)))
            asyncio.run(
                database.execute(
                    "BEGIN; SELECT set_config('app.platform', 'on', true);"
                    + _spot_sql(who.owner.user_id, f"spot-{who.owner.user_id}")
                    + _spot_sql(who.other.user_id, f"spot-{who.other.user_id}")
                    + "COMMIT;"
                )
            )
        # Something that cascades from the cast's studio: a credential.
        asyncio.run(database.execute(srs.mint_sql(cast.owner, new_extension_token(), "probe")))

        asyncio.run(database.execute(srs.sweep_sql(cast)))

        mine = srs.in_list(cast.user_ids)
        theirs = srs.in_list(bystander.user_ids)
        for table_sql in (
            f'SELECT count(*) FROM "user" WHERE id IN {mine}',
            f"SELECT count(*) FROM organization WHERE id IN {srs.in_list(cast.org_ids)}",
            f"SELECT count(*) FROM extension_tokens WHERE user_id IN {mine}",
            "SELECT count(*) FROM spots WHERE created_by IN " + mine,
        ):
            assert _count(database, table_sql) == 0, table_sql
        assert _count(database, f'SELECT count(*) FROM "user" WHERE id IN {theirs}') == 2
        assert (
            _count(
                database,
                f"SELECT count(*) FROM organization WHERE id IN {srs.in_list(bystander.org_ids)}",
            )
            == 2
        )
        assert (
            _count(
                database,
                "SELECT count(*) FROM spots WHERE created_by IN " + theirs,
            )
            == 2
        ), "the sweep took somebody else's spots"
    finally:
        asyncio.run(database.execute(srs.sweep_sql(cast)))
        asyncio.run(database.execute(srs.sweep_sql(bystander)))


def test_an_undo_whose_api_fails_still_sweeps(database):
    cast = _cast(uuid.uuid4().hex[:8])
    asyncio.run(database.execute(srs.identity_sql(cast)))

    def refusing(token: str) -> httpx2.AsyncClient:
        transport = httpx2.MockTransport(lambda request: httpx2.Response(503))
        return httpx2.AsyncClient(transport=transport, base_url="http://api.test")

    report = asyncio.run(srs.undo(database, cast, refusing))

    assert any("API half stopped" in line for line in report.lines)
    left = asyncio.run(srs.existing_people(database, cast))
    left |= asyncio.run(srs.existing_orgs(database, cast))
    assert not left
    # The credential the API half minted went with the account, revoked or not.
    assert (
        _count(
            database,
            f"SELECT count(*) FROM extension_tokens WHERE user_id IN {srs.in_list(cast.user_ids)}",
        )
        == 0
    )


def test_a_collision_with_somebody_else_stops_the_run(database):
    tag = uuid.uuid4().hex[:8]
    cast = _cast(tag)
    squatter = f"squatter-{tag}"
    asyncio.run(
        database.execute(
            f"INSERT INTO organization (id, name, slug) VALUES ('{squatter}', 'x', "
            f"'{cast.owner.org_slug}');"
        )
    )
    try:
        with pytest.raises(srs.SeedError, match="another organisation"):
            asyncio.run(srs.check_no_collision(database, cast))
    finally:
        asyncio.run(database.execute(f"DELETE FROM organization WHERE id = '{squatter}';"))


def test_the_copies_agree_with_the_product():
    token = srs.new_legacy_token()
    assert token.startswith(LEGACY_TOKEN_PREFIX)
    assert srs.hash_token(token) == product_hash(token)
    assert new_extension_token().startswith(srs.LEGACY_PREFIX)
    # The phone link is spelled like every legacy device credential.
    assert srs.new_phone_link_token().startswith(LEGACY_TOKEN_PREFIX)
    assert srs.PHONE_LINK_PREFIX == LEGACY_TOKEN_PREFIX


@pytest.mark.parametrize("plan", srs.FLIGHTS, ids=lambda p: p.filename)
def test_every_synthetic_log_reads_as_a_flight(plan):
    summary = parse_flight_log(srs.airdata_csv(plan, date(2026, 9, 28)))
    assert summary.source == "AIRDATA"
    assert summary.duration_min == plan.minutes
    assert summary.polyline
    assert round(summary.max_altitude_m) == round(plan.altitude_m)
    assert not summary.unread


def test_the_photos_it_uploads_are_in_the_repository():
    for name in ("spot-owner.jpg", "spot-other.jpg"):
        data = (srs.ASSETS / name).read_bytes()
        assert data[:3] == b"\xff\xd8\xff", f"{name} is not a JPEG"
        assert len(data) < 10 * 1024 * 1024


@pytest.mark.parametrize(
    ("route", "takeoff"),
    [(srs.OWNER_ROUTE, srs.CABO_MAYOR_TAKEOFF), (srs.OTHER_ROUTE, srs.URRO_TAKEOFF)],
    ids=lambda v: getattr(v, "filename", ""),
)
def test_every_walking_route_reads_as_a_route_and_ends_at_its_takeoff(route, takeoff):
    """Both spots carry a route: the one the screenshots open is Pablo's, seen by
    Laura, and a route that the product refuses would leave that screen without it."""
    data = srs.walking_gpx(date(2026, 9, 18), route)
    track = parse_gpx(data)
    assert track.name == route.name
    assert track.point_count > 30
    assert track.distance_m > 100
    assert track.polyline
    assert route.legs[-1] == takeoff


def test_each_person_rates_the_others_spot_in_both_contents():
    """Laura's review of Pablo's spot is the one on screen; it must exist in both
    languages and not be Pablo's text copied over."""
    for content in srs.CONTENT.values():
        assert content.review_of_other.strip()
        assert content.review_of_other != content.review_comment
    assert srs.OTHER_SPOT["takeoff_lat"] == srs.URRO_TAKEOFF[0]
