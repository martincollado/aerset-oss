# SPDX-License-Identifier: AGPL-3.0-or-later
"""A review is only paid for if whoever writes it WAS THERE (issue #77).

Putting a star was the best paid contribution per minute in the whole product
—five points and one credit for a click— and the only one that moves a number
other people use to decide where to drive. Rating four hundred spots was four
hundred assistant queries given away without having set foot in a single one.

Now the proof of the trip is required: **a photo of theirs of that spot and a
comment**. The two halves are completed in either order, and that is why payment
is attempted from both paths.

It is tested against the real database and **with the `aerset_app` role**, not
with a fake session: what decides here is a query under RLS and a
`SECURITY DEFINER` function, and neither behaves the same with the local owner
—which is a superuser— in front.

Requires the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_api.community.context import set_user_context
from aerset_api.routes.spots import _pay_review_if_due
from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def scene():
    """A spot of Ana's and a second person who can rate it.

    Nobody can rate their own (`ConflictError` in the route), so the subject of
    these tests is always Luis over Ana's spot.
    """
    suffix = uuid.uuid4().hex[:8]
    ana, luis = f"u-ana-{suffix}", f"u-luis-{suffix}"
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        for uid in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email) '
                    "VALUES (:id, :id, :id || '@example.test')"
                ),
                {"id": uid},
            )
            await conn.execute(
                text("INSERT INTO community_profile (user_id) VALUES (:id)"), {"id": uid}
            )
        spot_id = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                    "VALUES (:slug, 'Playa de pruebas', 43.44, -3.97, :id, 'published') "
                    "RETURNING id"
                ),
                {"slug": f"resena-{suffix}", "id": ana},
            )
        ).scalar_one()
    yield ana, luis, spot_id
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM spots WHERE created_by = ANY(:ids)"), {"ids": [ana, luis]}
        )
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})
    await engine.dispose()


@pytest_asyncio.fixture
async def app_session():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _valorar(session, user_id, spot_id, *, comment):
    await session.execute(
        text(
            "INSERT INTO spot_ratings (spot_id, user_id, rating, comment) "
            "VALUES (:s, :u, 4, :c) "
            "ON CONFLICT (spot_id, user_id) DO UPDATE SET comment = EXCLUDED.comment"
        ),
        {"s": spot_id, "u": user_id, "c": comment},
    )


async def _upload_photo(session, user_id, spot_id):
    await session.execute(
        text(
            "INSERT INTO spot_photos (spot_id, storage_key, content_type, size_bytes, created_by) "
            "VALUES (:s, :k, 'image/jpeg', 1234, :u)"
        ),
        {"s": spot_id, "k": f"photos/{spot_id}/{uuid.uuid4().hex}.jpg", "u": user_id},
    )


async def _points(session, user_id) -> int:
    return (
        await session.execute(
            text(
                "SELECT coalesce(sum(points), 0) FROM point_events "
                "WHERE user_id = :u AND kind = 'rating_given'"
            ),
            {"u": user_id},
        )
    ).scalar_one()


async def test_a_star_and_nothing_else_does_not_pay(app_session, scene):
    """The case the issue wanted to cut off: rating without having been there."""
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment=None)
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 0
    await app_session.rollback()


async def test_a_comment_with_no_photo_does_not_pay(app_session, scene):
    """Half a proof is not a proof: writing is done from the sofa."""
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment="Muy buen sitio")
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 0
    await app_session.rollback()


async def test_a_photo_with_no_comment_does_not_pay(app_session, scene):
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment="   ")
    await _upload_photo(app_session, luis, spot_id)
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 0
    await app_session.rollback()


async def test_a_photo_and_a_comment_pay_once(app_session, scene):
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment="Fui el sábado, se despega de la arena")
    await _upload_photo(app_session, luis, spot_id)
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 5
    # Editing the review comes through here again and cannot pay a second time:
    # `app_award_points`'s idempotency is by (user, milestone, spot).
    await _valorar(app_session, luis, spot_id, comment="Corrijo: mejor al amanecer")
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 5
    await app_session.rollback()


async def test_the_order_does_not_matter(app_session, scene):
    """The photo first and the comment afterwards pays the same.

    If payment were only attempted when rating, whoever uploads the photo last
    would never get paid; if it were only attempted when uploading the photo, it
    would be the other way round. The order in which somebody does two things
    cannot decide whether they get paid.
    """
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _upload_photo(app_session, luis, spot_id)
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 0, "a photo on its own is not a review"
    await _valorar(app_session, luis, spot_id, comment="Fui, y merece la pena")
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 5
    await app_session.rollback()


async def test_somebody_elses_photo_does_not_pay_for_my_review(app_session, scene):
    """Authorship is filtered by the query, not by RLS.

    `spot_photos` has a read policy of `USING (true)` because the map is public,
    so without the explicit `created_by = :u` the photo Ana uploaded would pay for
    Luis's review — and then the first spot with a photo would turn rating back
    into something free for everybody.
    """
    ana, luis, spot_id = scene
    await set_user_context(app_session, ana)
    await _upload_photo(app_session, ana, spot_id)
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment="Precioso, según la foto de Ana")
    await _pay_review_if_due(app_session, luis, spot_id)
    assert await _points(app_session, luis) == 0
    await app_session.rollback()


async def test_paying_for_a_review_hands_out_no_credits(app_session, scene):
    """And the entry that gets written carries ONE currency (migration 0079)."""
    _ana, luis, spot_id = scene
    await set_user_context(app_session, luis)
    await _valorar(app_session, luis, spot_id, comment="Estuve allí")
    await _upload_photo(app_session, luis, spot_id)
    await _pay_review_if_due(app_session, luis, spot_id)
    creditos = (
        await app_session.execute(
            text(
                "SELECT coalesce(sum(credits), 0) FROM point_events "
                "WHERE user_id = :u AND kind = 'rating_given'"
            ),
            {"u": luis},
        )
    ).scalar_one()
    balance = (
        await app_session.execute(
            text("SELECT credits_balance FROM community_profile WHERE user_id = :u"),
            {"u": luis},
        )
    ).scalar_one()
    assert creditos == 0
    assert balance == 0
    await app_session.rollback()
