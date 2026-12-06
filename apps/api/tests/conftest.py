# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the API suite leaves in the local database, picked up on the way out.

It exists because of a consequence of issue #88 that is not visible until the
whole suite is run: **since there is a rate limit, any test that goes through
`current_principal` or through `_open_meteo` writes a row into `rate_limit`**,
and nobody sweeps that table — 0036 deliberately left it with no history and no
purge, and `aerset_app` does not even have `DELETE` on it (which is also
deliberate: a traffic light that whoever counts it can reset to zero is not a
traffic light).

Since the test identifiers are random, every `pytest` used to leave a hundred
dead buckets in the local database. It breaks nothing —they do not collide with
real traffic— but it dirties the traffic light of whoever looks at the table
afterwards, which is exactly the first thing one does when investigating a 429.

**It deletes by DIFFERENCE, not by pattern.** Which buckets existed before the
session is noted down and only the ones that appeared are removed: that way a
development database with real traffic (`api:user:dev-user`, the
`geocode:global` of an afternoon of hand testing) comes out intact, and there is
no need to maintain a list of prefixes that would age with the first new limit.

If there is no database, it does nothing: this family of tests already skips by
itself.

## And the harness of wave 70

`harness.py` publishes the same three shapes for the routes wave 70 added, and it
is a second file rather than three more fixtures in `black_box.py` for one
mechanical reason written in its header: those skip the module when migration 0105
is absent, and these routes do not touch a single black-box table. What the two do
share is `as_`, imported and never copied.

## And the GLOBAL link buckets, which are shared between test FILES (wave 78)

`LINK_EXCHANGE_GLOBAL` and `LINK_CHALLENGE_GLOBAL` are 60 a minute **for the whole
platform**, and four files now link phones: `test_device_credential_rotation.py`,
`test_device_attestation.py`, `test_device_assertion.py` and
`test_attested_key_is_unique.py`. Together they run in about twenty seconds, so in a
full suite they share one window and spend it — and then a file that has not reached
its own cap gets a **429 on an exchange it was not measuring**, which reads as «the
rotation is broken» and moves with the clock instead of with the code. Measured on
2026-09-12: 13 red in `test_device_credential_rotation.py` when the fourth file
landed, and the same four files green a minute later.

`link_buckets_start_empty` is what makes those files deterministic, and they ask for
it by name (`pytest.mark.usefixtures`) rather than it being autouse: a `DELETE` before
each of six thousand tests is a cost nobody asked for.

**It deletes by PREFIX, which the session fixture below deliberately does not**, and
that is safe for exactly these four and for nothing else: their four windows are ONE
MINUTE, so a row a developer's own linking left behind is worthless sixty seconds
later — the opposite of the daily buckets the difference is protecting. The prefixes
come from the `Limit` objects, never transcribed.

## And the black-box fixtures (#242/#243)

The three fixtures `test_dji_import_route.py` and `test_replay_routes.py` share
are imported below rather than defined in either of them. A fixture only reaches
another module through a `conftest`, and the two ways round that —importing the
names, or re-declaring them— either trip `F811` or produce two studios built two
ways, which would be two different claims about what isolation means. They live
in `black_box.py`, which is deliberately not named `test_…` so nothing collects
it.
"""

from __future__ import annotations

import asyncio
import functools
import os

import pytest
from black_box import (  # noqa: F401 — imported so `conftest` publishes them as fixtures
    black_box_admin_engine,
    black_box_engine,
    black_box_studios,
)
from harness import (  # noqa: F401 — same mechanism, for the routes of wave 70
    wave70_app_engine,
    wave70_owner,
    wave70_studio,
)
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine
from aerset_domain.rate_limits import (
    LINK_CHALLENGE_GLOBAL,
    LINK_CHALLENGE_PER_CODE,
    LINK_EXCHANGE_GLOBAL,
    LINK_EXCHANGE_PER_CODE,
)

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


@functools.cache
def _database_reachable() -> str | None:
    """One probe per session: the reason the owner database is NOT reachable, or `None`.

    Cached because the probe costs a connection attempt, and a file with forty
    route tests would otherwise pay it forty times on a machine with no database.
    """

    async def probe() -> str | None:
        engine = build_engine(ADMIN_URL)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:  # pragma: no cover - environment guard
            return f"{type(exc).__name__}: {exc}"
        finally:
            await engine.dispose()
        return None

    return asyncio.run(probe())


@pytest.fixture
def requires_database() -> None:
    """Skip —never silently pass, never fail— a test whose ROUTE needs the database.

    The engine fixtures of this suite (`black_box_admin_engine`, `wave70_owner`,
    each module's `_admin_engine`) already skip when the database is unreachable,
    but only the tests that ASK for an engine get that guard. A test that goes
    through `TestClient` alone reaches a route that opens its own session, and with
    no database that route answers 500 — which reads as a broken route, not as a
    missing service. Measured on CI, which has no Postgres on purpose (issue #190):
    fifteen tests red across `test_public_rules.py`, `test_volmet.py` and
    `test_public_surface.py` from 2026-08-25 to 2026-09-16, every one of them a
    `ConnectionRefusedError` on 127.0.0.1:5433 dressed as an assertion.

    Ask for it by name (`pytest.mark.usefixtures("requires_database")`) on the test
    or on the module: it is not autouse because most of the suite is pure and must
    keep running where there is no database.
    """
    reason = _database_reachable()
    if reason is not None:
        pytest.skip(f"database not available: {reason}")


async def _buckets() -> set[str] | None:
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT bucket FROM rate_limit"))
            return {row[0] for row in rows}
    except Exception:
        return None
    finally:
        await engine.dispose()


async def _delete(new_ones: set[str]) -> None:
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM rate_limit WHERE bucket = ANY(:cubos)"),
                {"cubos": list(new_ones)},
            )
    except Exception:
        pass
    finally:
        await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def clean_semaphore():
    before = asyncio.run(_buckets())
    yield
    if before is None:
        return
    after = asyncio.run(_buckets())
    if after is None:
        return
    new_ones = after - before
    if new_ones:
        asyncio.run(_delete(new_ones))


@pytest.fixture
def link_buckets_start_empty():
    """The four `link:` buckets, emptied before this test runs. See the header.

    Before and not after, deliberately: what has to be true is that THIS test starts
    with the window it thinks it has, and a fixture that only cleaned up would leave
    the first test of the next file holding somebody else's minute.
    """
    prefixes = (
        LINK_EXCHANGE_GLOBAL.prefix,
        LINK_EXCHANGE_PER_CODE.prefix,
        LINK_CHALLENGE_GLOBAL.prefix,
        LINK_CHALLENGE_PER_CODE.prefix,
    )
    asyncio.run(_delete_by_prefix(prefixes))
    yield


async def _delete_by_prefix(prefixes: tuple[str, ...]) -> None:
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            for prefix in prefixes:
                await conn.execute(
                    text("DELETE FROM rate_limit WHERE bucket LIKE :like"),
                    {"like": f"{prefix}%"},
                )
    except Exception:
        # No database is not a failure here: this family of tests skips by itself.
        pass
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
def a_location_point_is_not_measured_over_the_network(monkeypatch):
    """Saving a location measures its point against ENAIRE and CartoCiudad (#309).

    A test that creates a location through the API is not asking about ENAIRE,
    and a suite that reached it would go red when somebody else's service does.
    Here the zones are DARK (`None`, never `[]`), which is the branch that writes
    nothing — so every such test keeps the boxes it sent. The tests of the
    measurement itself substitute these two names again, with answers.
    """
    from aerset_api.routes import locations

    async def dark(*_args, **_kwargs):
        return None

    # `arcgis_query` and not `_zones_over`: the area tests substitute the former
    # with answers, and theirs has to win over this one.
    monkeypatch.setattr(locations, "arcgis_query", dark)
    monkeypatch.setattr(locations, "_reverse", dark)
