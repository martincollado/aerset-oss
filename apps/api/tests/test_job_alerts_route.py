# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `/bolsa/alertas` endpoints: read defaults, upsert, and refuse loudly.

The DB frontier and the sweep are covered by `test_job_alerts_rls.py` and the
worker's test; this is the thin route between them — that «no row» reads as «all
off», that a write round-trips, and that a criterion outside the board's
vocabulary is a 422 that names the value and not a 500 with `CHECK` vocabulary in
it. Calls the route functions directly with an app-role session, the style of
`test_person_bell.py`. Skips when the stack is unreachable.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.job_board import AlertPrefs, read_alerts, write_alerts
from aerset_domain.errors import ValidationFailed
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


class _Principal:
    """A hand-made principal, and it carries `locale` for the same reason the other
    sixty-odd do: the route refuses in the READER's language since #226, so a double
    without it fails with `AttributeError` instead of the 422 the test is asserting.
    See `language.resolve`'s default."""

    def __init__(self, user_id: str, tenant_id: str = "t-x", locale: str = "es") -> None:
        self.user_id = user_id
        self.tenant_id = tenant_id
        self.locale = locale


@pytest_asyncio.fixture
async def person():
    """A user to own the alert (cleaned up, its alert cascades away)."""
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    uid = f"ar-{uuid.uuid4().hex[:8]}"
    async with engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
            {"u": uid, "e": f"{uid}@example.test"},
        )
    yield uid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})
    await engine.dispose()


@pytest_asyncio.fixture
async def app_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def test_no_row_reads_as_everything_off(person, app_factory):
    async with app_factory() as session:
        prefs = await read_alerts(session, _Principal(person))
    assert prefs == AlertPrefs()
    assert prefs.active is False
    assert prefs.regions == []
    assert prefs.include_night is True


async def test_write_then_read_round_trips(person, app_factory):
    body = AlertPrefs(
        active=True,
        email_channel=True,
        regions=["Cantabria"],
        operation_types=["VLOS"],
        include_night=False,
        min_notice_days=5,
    )
    async with app_factory() as session:
        written = await write_alerts(body, session, _Principal(person))
    assert written == body

    async with app_factory() as session:
        read = await read_alerts(session, _Principal(person))
    assert read == body


async def test_a_negative_notice_is_refused_by_the_DOMAIN_in_the_readers_language(
    person, app_factory
):
    """It used to be a `ge=0` on the model, and that is the point of this test.

    A bound on the Pydantic model is checked by FastAPI before the route runs,
    so it answered Pydantic's own English —«Input should be greater than or equal
    to 0»— on a screen served in the reader's language, and it made
    `check_min_notice_days` unreachable: the keyed refusal existed in both
    languages and nothing could ever raise it. Measured in the browser on
    2026-09-09.
    """
    for locale, fragment in (("es", "negativo"), ("en", "negative")):
        async with app_factory() as session:
            with pytest.raises(ValidationFailed) as raised:
                await write_alerts(
                    AlertPrefs(active=True, min_notice_days=-5),
                    session,
                    _Principal(person, locale=locale),
                )
        assert raised.value.code == "job_board.negative_min_notice"
        assert fragment in str(raised.value).lower()


async def test_updating_replaces_the_criteria(person, app_factory):
    async with app_factory() as session:
        await write_alerts(
            AlertPrefs(active=True, regions=["Cantabria"]), session, _Principal(person)
        )
    async with app_factory() as session:
        await write_alerts(
            AlertPrefs(active=False, regions=["Galicia", "Cantabria"]),
            session,
            _Principal(person),
        )
    async with app_factory() as session:
        read = await read_alerts(session, _Principal(person))
    assert read.active is False
    assert read.regions == ["Galicia", "Cantabria"]


async def test_a_region_outside_the_vocabulary_is_a_422(person, app_factory):
    async with app_factory() as session:
        with pytest.raises(ValidationFailed):
            await write_alerts(AlertPrefs(regions=["Baviera"]), session, _Principal(person))


async def test_an_operation_type_outside_the_vocabulary_is_a_422(person, app_factory):
    async with app_factory() as session:
        with pytest.raises(ValidationFailed):
            await write_alerts(AlertPrefs(operation_types=["NLOS"]), session, _Principal(person))
