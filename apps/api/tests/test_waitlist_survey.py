# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Van Westendorp survey's properties, against the real database.

Issue #176. Everything that decides here is SQL — `app_waitlist_survey_submit`
and `app_platform_waitlist_survey` from migration 0073 — so a Python double
would prove the string exists, not that PostgreSQL reads it the same way. The
application role is used where the product uses it, the owner where the panel
does. Same harness as `test_waitlist.py`.

Requires the local stack. Skips (never silently passes) when unreachable.
"""

import hashlib
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _engine(url: str):
    engine = build_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("No se llega a la base")
    return engine


@pytest_asyncio.fixture
async def app_engine():
    engine = await _engine(APP_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def owner_engine():
    engine = await _engine(ADMIN_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
def address():
    return f"encuesta-{uuid.uuid4().hex[:10]}@ejemplo.test"


async def _join(conn, email: str, *, conf: str, unsubscribe_token: str) -> str:
    return (
        await conn.execute(
            text("SELECT app_waitlist_join(:e, :c, :b, 72, 15, 'test', 'texto consentido')"),
            {"e": email, "c": _h(conf), "b": _h(unsubscribe_token)},
        )
    ).scalar_one()


async def _confirm(conn, token: str) -> str:
    return (
        await conn.execute(text("SELECT app_waitlist_confirm(:t)"), {"t": _h(token)})
    ).scalar_one()


async def _submit(
    conn,
    token: str,
    *,
    too_expensive: float = 30,
    expensive: float = 20,
    bargain: float = 10,
    too_cheap: float = 5,
    bills: str = "habitual",
    crew: str = "solo",
    jobs: str = "1_2",
) -> str:
    return (
        await conn.execute(
            text("SELECT app_waitlist_survey_submit(:t, :te, :e, :g, :tc, :bills, :crew, :jobs)"),
            {
                "t": _h(token),
                "te": too_expensive,
                "e": expensive,
                "g": bargain,
                "tc": too_cheap,
                "bills": bills,
                "crew": crew,
                "jobs": jobs,
            },
        )
    ).scalar_one()


async def _survey_row(owner_engine, email: str):
    """The stored answer, read the only way the panel reads: the platform door."""
    async with owner_engine.connect() as conn:
        return (
            (
                await conn.execute(
                    text("""
                    SELECT s.price_bargain::float8 AS bargain,
                           s.price_too_expensive::float8 AS too_expensive,
                           s.bills_with_drone, s.inconsistent
                      FROM app_platform_waitlist_survey() s
                      JOIN app_platform_waitlist() w ON w.id = s.signup_id
                     WHERE w.email = :e
                """),
                    {"e": email},
                )
            )
            .mappings()
            .first()
        )


async def _clean(owner_engine, email: str) -> None:
    async with owner_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform','on',true)"))
        # The survey row goes with the signup: the CASCADE under test below.
        await conn.execute(text("DELETE FROM waitlist_signup WHERE email = :e"), {"e": email})


# --- The boundary --------------------------------------------------------------


async def test_the_application_role_cannot_touch_the_table(app_engine):
    """Not one privilege, SELECT included — the 0067 pattern, measured again.

    0026's default privileges grant all four commands to every new table, so
    this is only true because migration 0073 revokes them explicitly.
    """
    async with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            await conn.execute(text("SELECT count(*) FROM waitlist_survey"))
    assert "permission denied" in str(exc.value).lower()


async def test_nor_write_it_directly(app_engine):
    async with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            await conn.execute(
                text(
                    "INSERT INTO waitlist_survey "
                    "(signup_id, price_too_expensive, price_expensive, price_bargain, "
                    " price_too_cheap, bills_with_drone, crew_mode, jobs_per_month, inconsistent) "
                    "VALUES (uuidv7(), 1, 1, 1, 1, 'no', 'solo', '0', false)"
                )
            )
    assert "permission denied" in str(exc.value).lower()


async def test_the_panel_function_is_not_executable_by_the_application_role(app_engine):
    """A definer open to the app role here would serve every answer to anyone."""
    async with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            await conn.execute(text("SELECT count(*) FROM app_platform_waitlist_survey()"))
    assert "permission denied" in str(exc.value).lower()


# --- Who can answer -------------------------------------------------------------


async def test_only_whoever_confirmed_answers(app_engine, owner_engine, address):
    """The whole anti-abuse: the credential is the confirmation token, and
    holding it is not enough — the row must be CONFIRMED. A verdict per state,
    and nothing written for any of the refusals.
    """
    try:
        async with app_engine.begin() as conn:
            assert await _submit(conn, "no-existe") == "invalido"
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            assert await _submit(conn, "c1") == "sin_confirmar"
            assert await _confirm(conn, "c1") == "ok"
            assert await _submit(conn, "c1") == "ok"
        row = await _survey_row(owner_engine, address)
        assert row is not None and row["bargain"] == 10
    finally:
        await _clean(owner_engine, address)


async def test_an_unsubscribed_person_does_not_answer(app_engine, owner_engine, address):
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _confirm(conn, "c1")
            assert (
                await conn.execute(text("SELECT app_waitlist_unsubscribe(:t)"), {"t": _h("b1")})
            ).scalar_one() == "ok"
            assert await _submit(conn, "c1") == "de_baja"
        assert await _survey_row(owner_engine, address) is None
    finally:
        await _clean(owner_engine, address)


# --- One answer, the first one ---------------------------------------------------


async def test_resending_neither_duplicates_nor_overwrites_the_first(
    app_engine, owner_engine, address
):
    """`ON CONFLICT DO NOTHING`: the second submit says so and writes nothing.

    The first answer is the spontaneous one; the retake does not replace it.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _confirm(conn, "c1")
            assert await _submit(conn, "c1", bargain=10, bills="habitual") == "ok"
            assert await _submit(conn, "c1", bargain=99, bills="no") == "ya_contestada"
        row = await _survey_row(owner_engine, address)
        assert row["bargain"] == 10
        assert row["bills_with_drone"] == "habitual"
    finally:
        await _clean(owner_engine, address)


# --- Incoherence marks, never blocks ---------------------------------------------


async def test_incoherent_numbers_are_stored_with_their_flag(app_engine, owner_engine, address):
    """The issue's example: a bargain dearer than the 'too expensive' is stored
    anyway, flagged. Opinion validation never blocks in this repo.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _confirm(conn, "c1")
            assert await _submit(conn, "c1", bargain=50, too_expensive=30) == "ok"
        row = await _survey_row(owner_engine, address)
        assert row["bargain"] == 50
        assert row["inconsistent"] is True
    finally:
        await _clean(owner_engine, address)


async def test_coherent_ones_carry_no_flag(app_engine, owner_engine, address):
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _confirm(conn, "c1")
            assert await _submit(conn, "c1") == "ok"
        row = await _survey_row(owner_engine, address)
        assert row["inconsistent"] is False
    finally:
        await _clean(owner_engine, address)


# --- The answer dies with its signup ---------------------------------------------


async def test_deleting_everything_takes_the_answer_too(app_engine, owner_engine, address):
    """`ON DELETE CASCADE`: 'borrar del todo' must not leave an orphaned
    opinion keyed to somebody who asked that nothing remain.
    """
    try:
        async with app_engine.begin() as conn:
            await _join(conn, address, conf="c1", unsubscribe_token="b1")
            await _confirm(conn, "c1")
            await _submit(conn, "c1")
        async with owner_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            row = (
                await conn.execute(
                    text("SELECT id FROM app_platform_waitlist() WHERE email = :e"),
                    {"e": address},
                )
            ).scalar_one()
            deleted = (
                await conn.execute(text("SELECT app_platform_waitlist_forget(:i)"), {"i": row})
            ).scalar_one()
        assert deleted == 1
        assert await _survey_row(owner_engine, address) is None
        # And not only unreadable through the join: the row itself is gone.
        async with owner_engine.connect() as conn:
            await conn.execute(text("SELECT set_config('app.platform','on',true)"))
            orphans = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM app_platform_waitlist_survey() s "
                        "WHERE NOT EXISTS (SELECT 1 FROM app_platform_waitlist() w "
                        "WHERE w.id = s.signup_id)"
                    )
                )
            ).scalar_one()
        assert orphans == 0
    finally:
        await _clean(owner_engine, address)
