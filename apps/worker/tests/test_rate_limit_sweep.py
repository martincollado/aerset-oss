# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rate-limit sweep, against a real database (issue #206).

A `DELETE` by date reads fine and deletes badly: the error is not in the syntax,
it is in which side of the inequality it is on and in where the number comes
from. So these tests look at both directions —taking a live window, and not
taking a dead one— plus the two properties the issue asked for that are not the
`DELETE`'s: that the cutoff is DERIVED from the limits register, and that a zero
can be told apart from a sweep that sees nothing.

Against a real Postgres and not with a fake session, for the usual reason in this
repository: the `assert` is about what is left in the table, and a double cannot
answer that. It skips, it never passes in silence, when there is no Postgres —
same criterion as `test_token_sweep.py`.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aerset_worker.jobs.rate_limit_sweep import (
    CUTOFF_S,
    LONGEST_WINDOW_S,
    MARGIN_S,
    sweep_rate_limit,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.rate_limits import LIMITS

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


@pytest.fixture
async def factory():
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres no está disponible")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seed(factory, *, age: timedelta) -> str:
    """A bucket with a window opened `age` ago. Returns its unique name."""
    bucket = f"prueba:{uuid.uuid4().hex[:12]}"
    async with factory() as session:
        await session.execute(
            text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, 1, :w)"),
            {"b": bucket, "w": datetime.now(tz=UTC) - age},
        )
        await session.commit()
    return bucket


async def _exists(factory, bucket: str) -> bool:
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT count(*) FROM rate_limit WHERE bucket = :b"), {"b": bucket}
            )
        ).scalar() > 0


async def _clean(factory, bucket: str) -> None:
    async with factory() as session:
        await session.execute(text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket})
        await session.commit()


async def test_it_takes_a_window_past_the_cutoff(factory) -> None:
    bucket = await _seed(factory, age=timedelta(seconds=CUTOFF_S) + timedelta(days=1))
    try:
        result = await sweep_rate_limit(factory)
        assert not await _exists(factory, bucket)
        assert result["borradas"] >= 1
    finally:
        await _clean(factory, bucket)


async def test_it_does_not_touch_a_live_window(factory) -> None:
    """The worst one to delete: a counter that is still deciding."""
    bucket = await _seed(factory, age=timedelta(seconds=30))
    try:
        await sweep_rate_limit(factory)
        assert await _exists(factory, bucket)
    finally:
        await _clean(factory, bucket)


async def test_it_does_not_touch_a_window_inside_the_margin(factory) -> None:
    """Expired but recent: the margin exists so as NOT to delete it yet.

    It is the half a `DELETE` written with the bare window would take, and the one
    that covers clock skew and a window that was lengthened in the code.
    """
    bucket = await _seed(factory, age=timedelta(seconds=LONGEST_WINDOW_S) + timedelta(hours=1))
    try:
        await sweep_rate_limit(factory)
        assert await _exists(factory, bucket)
    finally:
        await _clean(factory, bucket)


async def test_the_three_figures_describe_the_same_table(factory) -> None:
    """`borradas` cannot exceed `caducadas`, and `caducadas` cannot exceed `total`.

    It is what makes a zero readable: with `total > 0` and `caducadas = 0`, the
    zero is the truth; with `caducadas > 0` and `borradas = 0`, it is a bug.
    """
    old = await _seed(factory, age=timedelta(seconds=CUTOFF_S) + timedelta(days=1))
    new = await _seed(factory, age=timedelta(seconds=30))
    try:
        r = await sweep_rate_limit(factory)
        assert r["caducadas"] <= r["total"]
        assert r["borradas"] == r["caducadas"]
        assert r["total"] >= 2  # the two seeded ones were there before counting
    finally:
        await _clean(factory, old)
        await _clean(factory, new)


def test_the_cutoff_comes_from_the_register_and_not_from_a_hand_written_number() -> None:
    """The property that stops this sweep and `rate_limits.py` drifting apart.

    With the cutoff written raw, somebody lengthens a window there and here it
    keeps deleting at seven days: the cap stops biting and nothing fails. This
    falls the moment the two stop being tied together.
    """
    assert max(limit.window_s for limit in LIMITS.values()) == LONGEST_WINDOW_S
    assert CUTOFF_S == LONGEST_WINDOW_S + MARGIN_S
    # And the cutoff has to be ABOVE every live window, which is the only
    # condition that makes it safe. It is checked one by one and not against the
    # maximum, so that a new limit with an odd window falls here.
    for name, limit in LIMITS.items():
        assert limit.window_s < CUTOFF_S, name
