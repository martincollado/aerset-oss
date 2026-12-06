# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which model each plan is served with, against a real Postgres (issue #99).

## Why against the database and not with a fake session

Because what has to be asserted is decided by the engine, not by Python:

  - **Who wins when two rows tie.** `now()` is the TRANSACTION's time, so two
    changes written together carry the same stamp to the microsecond and the
    tiebreak is done by `id` (`uuidv7()`, generated per row). A fake session
    would return whatever it was told and this test would be worth zero.
    It is the bug of issue #76 —the model receiving the turn back to front— in
    another table.
  - **That the application role cannot write here.** That is a GRANT, and a GRANT
    only exists in the database. The model decides a spend, so the API that
    serves the tenants has to be able to read it and nothing more.

It skips, it never passes in silence: CI does not bring up Postgres, so a green
from this file there means «it did not run» and that is written in the workflow.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_api.model_for_request import served_model_for
from aerset_domain.costs import DEFAULT_IMAGE_MODEL, DEFAULT_MODEL, DEFAULT_OCR_MODEL
from aerset_domain.entitlements import model_for, reserve_for
from aerset_domain.enums import Plan
from aerset_domain.model_eligibility import RETIRED_MODELS
from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: Who signs the rows this file invents. It serves two purposes: that the cleanup
#: cannot take a real change of the local database down with it, and that a
#: stray row says where it came from.
WHO = "_test_modelo_por_plan@aerset"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def bases():
    """Two engines: the OWNER writes (like the panel) and the APPLICATION reads.

    Both of them, and not one: half of what is checked here is that they are
    different roles. With a single owner engine, the GRANT test would always pass.
    """
    owner_role = build_engine(ADMIN_URL)
    app = build_engine(APP_URL)
    try:
        async with owner_role.begin() as conn:
            await conn.execute(text("SELECT 1 FROM model_choices LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await owner_role.dispose()
        await app.dispose()
        pytest.skip(f"base no disponible o sin migrar hasta la 0075: {exc}")
    yield owner_role, app
    async with owner_role.begin() as conn:
        await conn.execute(text("DELETE FROM model_choices WHERE changed_by = :q"), {"q": WHO})
    await owner_role.dispose()
    await app.dispose()


async def _elegir(owner_role, surface: str, plan: Plan, model: str | None) -> None:
    async with owner_role.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO model_choices (surface, plan, model, previous_model, changed_by) "
                "VALUES (:s, :p, :m, NULL, :q)"
            ),
            {"s": surface, "p": plan.value, "m": model, "q": WHO},
        )


async def _read(app, surface: str, plan: Plan) -> str:
    """What this (surface, plan) is SERVED with.

    `served_model_for` answers with the pair — served plus the reserve it falls back
    to when the provider retires the served one mid-flight (issue #230) — and
    every assertion in this file is about the first half. The pair is checked in
    `test_model_retired_live.py`, which is where the second half means anything.
    """
    factory = async_sessionmaker(bind=app, expire_on_commit=False)
    async with factory() as session:
        return (await served_model_for(session, surface, plan)).served


async def test_with_no_row_at_all_the_code_decides(bases):
    _, app = bases
    assert await _read(app, "asistente", Plan.FREE) == DEFAULT_MODEL
    assert await _read(app, "ocr", Plan.BASIC) == DEFAULT_OCR_MODEL
    assert await _read(app, "storyboard", Plan.PRO) == DEFAULT_IMAGE_MODEL


async def test_what_was_chosen_wins_and_ONLY_for_its_plan(bases):
    """The whole lever in one test: a good model up top without touching the rest."""
    owner_role, app = bases
    await _elegir(owner_role, "asistente", Plan.EXPERT, "gemini-3.6-flash")

    assert await _read(app, "asistente", Plan.EXPERT) == "gemini-3.6-flash"
    assert await _read(app, "asistente", Plan.FREE) == DEFAULT_MODEL
    # Nor for the other surfaces of the SAME plan: choosing what answers with
    # cannot change what the certificates are read with.
    assert await _read(app, "ocr", Plan.EXPERT) == model_for(Plan.EXPERT, "ocr")


async def test_withdrawing_the_choice_hands_control_back_to_the_code(bases):
    """A row with `model IS NULL` is how it is undone, and undoing is written down
    too: the alternative —deleting the row— would delete the history, which is
    exactly what makes up for having taken this out of GitOps."""
    owner_role, app = bases
    await _elegir(owner_role, "asistente", Plan.PRO, "gemini-3.5-flash")
    assert await _read(app, "asistente", Plan.PRO) == "gemini-3.5-flash"

    await _elegir(owner_role, "asistente", Plan.PRO, None)
    assert await _read(app, "asistente", Plan.PRO) == DEFAULT_MODEL


async def test_two_changes_in_the_SAME_transaction_are_broken_by_the_id(bases):
    """The `now()` tie, provoked on purpose.

    Both rows carry an identical `created_at` to the microsecond, so without
    `ORDER BY … id DESC` the winner would be picked by the query plan. With it,
    the one inserted later wins, always.
    """
    owner_role, app = bases
    async with owner_role.begin() as conn:
        for model in ("gemini-3.5-flash", "gemini-3.6-flash"):
            await conn.execute(
                text(
                    "INSERT INTO model_choices (surface, plan, model, changed_by) "
                    "VALUES ('asistente', 'BASIC', :m, :q)"
                ),
                {"m": model, "q": WHO},
            )
        instantes = (
            await conn.execute(
                text(
                    "SELECT count(DISTINCT created_at) FROM model_choices "
                    "WHERE changed_by = :q AND plan = 'BASIC'"
                ),
                {"q": WHO},
            )
        ).scalar_one()
    # The test's premise: if this stopped being 1, the tie would no longer be
    # being provoked and the test would pass without checking anything.
    assert instantes == 1
    assert await _read(app, "asistente", Plan.BASIC) == "gemini-3.6-flash"


async def test_an_alias_stored_by_hand_is_NOT_used(bases):
    """The mine half the issue is about, through the only door it has left.

    The panel does not offer aliases, so getting here means writing the row by
    hand. Even so it is discarded: the code's model answers and an ERROR line is
    left behind, instead of rolling from 2.5 to 3.6 Flash with nobody noticing.
    """
    owner_role, app = bases
    await _elegir(owner_role, "asistente", Plan.PRO, "gemini-flash-latest")
    assert await _read(app, "asistente", Plan.PRO) == DEFAULT_MODEL


async def test_nor_is_a_model_with_no_known_price(bases):
    """If it were used, `/analitica` would price at the fallback and give a false
    figure."""
    owner_role, app = bases
    await _elegir(owner_role, "ocr", Plan.EXPERT, "gemini-9-inventado")
    assert await _read(app, "ocr", Plan.EXPERT) == DEFAULT_OCR_MODEL


@pytest.mark.parametrize("retired", sorted(RETIRED_MODELS))
async def test_nor_is_a_model_the_provider_has_RETIRED(bases, retired):
    """The reading half of the 2026-08-17 measurement, through the real query.

    A row choosing `gemini-2.5-flash-lite` is not hypothetical: this database has
    one in its history, and it got in because the save-time check asks
    `models.get`, which answers 200 for all three of the 2.5 family while
    `generateContent` answers 404. So the door that closes it is this read, and it
    closes it the same way as an alias — the code's model answers and an ERROR
    line says which choice was dropped, instead of a 404 reaching whoever asked.
    """
    owner_role, app = bases
    await _elegir(owner_role, "asistente", Plan.BASIC, retired)
    assert await _read(app, "asistente", Plan.BASIC) == DEFAULT_MODEL


async def test_the_read_does_not_leave_the_transaction_unusable(bases):
    """The SAVEPOINT, checked by its effect and not by its name.

    Without `begin_nested`, a failure in this query would abort the whole
    transaction and everything coming after it in the request would die with
    `InFailedSQLTransactionError` — that is, the fallback would be decoration. The
    failure is provoked with an `INSERT` this role cannot make (two properties of
    0075 for the price of one) and afterwards the same session keeps being used.
    """
    _, app = bases
    factory = async_sessionmaker(bind=app, expire_on_commit=False)
    async with factory() as session:
        # The failure has to come out OUTSIDE the `begin_nested` so that the
        # context manager is what goes back to the savepoint. Catching it inside
        # leaves the `RELEASE SAVEPOINT` against an already aborted transaction —
        # checked by writing it wrong first, and it is the same shape `modelos.py`
        # has.
        with pytest.raises(ProgrammingError):
            async with session.begin_nested():
                await session.execute(
                    text(
                        "INSERT INTO model_choices (surface, plan, model, changed_by) "
                        "VALUES ('inventada', 'PRO', 'x', 'y')"
                    )
                )
        # The session is still alive and answers.
        assert (await served_model_for(session, "asistente", Plan.PRO)).served == DEFAULT_MODEL


async def test_the_API_cannot_write_this_table(bases):
    """The GRANT, which is the real barrier — not the code's good intentions.

    Without the 0075 `REVOKE` the table is born with full DML for `aerset_app`
    (through the `ALTER DEFAULT PRIVILEGES` of 0026), and then a write primitive
    in the tenant API would be enough to change which model ALL the plans are
    served with.
    """
    _, app = bases
    for sentencia in (
        "INSERT INTO model_choices (surface, plan, model, changed_by) "
        "VALUES ('asistente','PRO','gemini-3.5-flash','x')",
        "UPDATE model_choices SET model = 'gemini-3.5-flash'",
        "DELETE FROM model_choices",
    ):
        async with app.begin() as conn:
            with pytest.raises(ProgrammingError):
                await conn.execute(text(sentencia))


async def test_an_invented_surface_or_plan_is_rejected_by_the_DATABASE(bases):
    """A `CHECK` and not a check in Python.

    A row with a surface nobody reads would produce no symptom: the model would
    still be the code's and whoever wrote it would believe they had changed it.
    That is exactly the silent failure mode this table cannot have.
    """
    owner_role, _ = bases
    for surface, plan in (("resumenes", "PRO"), ("asistente", "PREMIUM")):
        async with owner_role.begin() as conn:
            with pytest.raises(IntegrityError):
                await conn.execute(
                    text(
                        "INSERT INTO model_choices (surface, plan, model, changed_by) "
                        "VALUES (:s, :p, 'gemini-3.5-flash', :q)"
                    ),
                    {"s": surface, "p": plan, "q": WHO},
                )


async def test_the_row_uuid_is_uuidv7_and_therefore_orders(bases):
    """What makes the tiebreak work, checked in the database itself.

    `uuidv7()` is native in PG18 and is monotonic: the seventh nibble of the third
    group is 7. With `gen_random_uuid()` (v4) the `ORDER BY` tiebreak would be
    random and the test above would pass or not depending on the day.
    """
    owner_role, _ = bases
    async with owner_role.begin() as conn:
        ids = []
        for _ in range(3):
            ids.append(
                str(
                    (
                        await conn.execute(
                            text(
                                "INSERT INTO model_choices (surface, plan, model, changed_by) "
                                "VALUES ('ocr','FREE',NULL,:q) RETURNING id"
                            ),
                            {"q": WHO},
                        )
                    ).scalar_one()
                )
            )
    assert all(uuid.UUID(i).version == 7 for i in ids)
    assert ids == sorted(ids)


async def test_the_rung_behind_the_served_model_is_the_cross_provider_reserve(bases):
    """Form 4 (#272, 2026-09-20). With no choice, Gemini serves and terra is the
    rung; with terra CHOSEN from the panel, terra serves and the rung is the
    code's Gemini default — the reserve is always the other provider. The OCR,
    with no seam for the other provider, keeps the code's default as its rung."""
    owner_role, app = bases
    factory = async_sessionmaker(bind=app, expire_on_commit=False)
    async with factory() as session:
        pair = await served_model_for(session, "asistente", Plan.PRO)
        assert (pair.served, pair.fallback) == (DEFAULT_MODEL, reserve_for("asistente"))
        ocr = await served_model_for(session, "ocr", Plan.PRO)
        assert (ocr.served, ocr.fallback) == (DEFAULT_OCR_MODEL, DEFAULT_OCR_MODEL)

    await _elegir(owner_role, "asistente", Plan.PRO, "gpt-5.6-terra")
    async with factory() as session:
        pair = await served_model_for(session, "asistente", Plan.PRO)
        assert (pair.served, pair.fallback) == ("gpt-5.6-terra", DEFAULT_MODEL)
