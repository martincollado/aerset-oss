# SPDX-License-Identifier: AGPL-3.0-or-later
"""The contact inbox sweep, against a real database (issue #216).

A retention deadline reads well and deletes badly: the error is not in the
syntax but in which side of the inequality it is on, in which date is compared
and in which state is left out. So these tests look at both directions —taking
away what has expired and NOT taking away what is still within its term— and at
the property that makes this a policy and not a promise: that **no state is
immortal**.

Against a real Postgres and not with a fake session, for the usual reason in
this repository: the `assert` is about what is left in the table, and a double
cannot answer that — and least of all here, where the table is `FORCE` and the
sweep runs as the owner. It skips, never silently passes, when there is no
Postgres.
"""

from __future__ import annotations

import hashlib
import os
import uuid

import pytest
from aerset_worker.jobs.contact_sweep import sweep_contact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.contacto import (
    CONSERVACION_CONTESTADOS_DIAS,
    CONSERVACION_SIN_VALIDAR_DIAS,
    CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS,
)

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


async def _seed(factory, *, status: str, days: int) -> str:
    """A message in `status`, with its deciding date moved `days` backwards.

    The date that moves is the one each branch LOOKS AT, not always `created_at`:
    the term for what is validated counts from the validation and the one for
    what is answered from the reply, and seeding everything by `created_at` would
    let the test pass with the three branches looking at the wrong column.
    """
    email = f"barrido-{uuid.uuid4().hex[:10]}@ejemplo.test"
    token = hashlib.sha256(email.encode()).hexdigest()
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text("""
                INSERT INTO contact_message
                    (name, email, message, consent_text, token_hash, token_expires_at,
                     validation_sent_at, validations_sent, created_at, validated_at,
                     replied_at, reply_body)
                VALUES
                    ('Ana', :e, 'hola', 'consentido', :t, now() + interval '3 days',
                     now(), 1,
                     CASE WHEN :estado = 'sin_validar'
                          THEN now() - make_interval(days => :d) ELSE now() END,
                     CASE WHEN :estado = 'sin_validar' THEN NULL
                          WHEN :estado = 'sin_contestar' THEN now() - make_interval(days => :d)
                          ELSE now() END,
                     CASE WHEN :estado = 'contestado'
                          THEN now() - make_interval(days => :d) ELSE NULL END,
                     CASE WHEN :estado = 'contestado' THEN 'ya está' ELSE NULL END)
            """),
            {"e": email, "t": token, "estado": status, "d": days},
        )
        await session.commit()
    return email


async def _alive(factory, email: str) -> bool:
    async with factory() as session:
        n = (
            await session.execute(
                text("SELECT count(*) FROM app_platform_contact_messages() WHERE email = :e"),
                {"e": email},
            )
        ).scalar_one()
    return n > 0


async def _clean(factory, *emails: str) -> None:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text("DELETE FROM contact_message WHERE email = ANY(:e)"), {"e": list(emails)}
        )
        await session.commit()


@pytest.mark.parametrize(
    ("status", "deadline"),
    [
        ("sin_validar", CONSERVACION_SIN_VALIDAR_DIAS),
        ("sin_contestar", CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS),
        ("contestado", CONSERVACION_CONTESTADOS_DIAS),
    ],
)
async def test_each_state_expires_with_ITS_OWN_deadline(factory, status: str, deadline: int):
    """The three states, in both directions.

    **No state is immortal**, and that is the deliberate difference with the
    waiting-list sweep: there an unsubscribe is never deleted because the row IS
    the suppression list. Here there is no unsubscribe to honour, so what has
    been answered expires too — a state with no branch would be a message kept
    for ever, which is the opposite of a retention policy.
    """
    inside = await _seed(factory, status=status, days=deadline - 1)
    outside = await _seed(factory, status=status, days=deadline + 1)
    try:
        await sweep_contact(factory)
        assert await _alive(factory, inside), (
            f"{status}: it took one that was still within its window"
        )
        assert not await _alive(factory, outside), f"{status}: ha dejado uno vencido"
    finally:
        await _clean(factory, inside, outside)


async def test_the_three_figures_describe_the_same_state_of_the_table(factory):
    """`total`, `vencidas` and `borradas`, counted in the same transaction.

    It is the lesson of `rate_limit_sweep` (issue #206): «I deleted 0 because
    none was due» and «I deleted 0 because the `DELETE` cannot see the rows» look
    far too alike in a log, and the second is exactly how a sweep spends months
    doing nothing with the job closing green. Here the `DELETE` runs as the owner
    over a `FORCE` table, so that failure really is reachable.

    What is checked is that the three square up: what it took away is what it
    said was expired, and what was expired fitted inside the total.
    """
    expired = await _seed(factory, status="sin_validar", days=CONSERVACION_SIN_VALIDAR_DIAS + 5)
    live = await _seed(factory, status="sin_validar", days=1)
    try:
        r = await sweep_contact(factory)
        assert r["borradas"] == r["vencidas"]
        assert r["vencidas"] <= r["total"]
        assert r["total"] >= 2
        assert r["borradas"] >= 1
        assert await _alive(factory, live)
        assert not await _alive(factory, expired)
    finally:
        await _clean(factory, expired, live)


def test_the_sweep_goes_through_the_FUNCTION_and_not_through_the_table():
    """The property the rest of the tests cannot see, because the local owner is
    a superuser.

    **It is the only SYNCHRONOUS test of the file, and on purpose**: it does not
    touch the database —it reads the tree— so asking for the engine would make it
    skip where there is no Postgres on precisely the day this check is the only
    thing that could be asserted. And `ruff` forbids reading a file with
    `pathlib` inside a coroutine (ASYNC240), which is the sign that this test was
    not asynchronous for any reason.

    `contact_message` is `FORCE`, so in stg and in pro —where the owner is an
    ordinary role— a `DELETE FROM contact_message` from this process would touch
    zero rows WITHOUT raising any error: the sweep would say every night that
    there was nothing to delete while the table grows with personal data of
    people who are not customers. It is the silent half of the `FORCE` trap.

    The silence cannot be reproduced here (the local superuser covers it up), so
    what is checked is the MECHANISM: that the module's SQL goes in through the
    two platform functions and does not name the table.

    **The strings that go into `text()` are what get looked at, not the whole
    file**, and that is not a nicety: the first version of this check read the
    module with `inspect.getsource` and accused itself, because the comment that
    explains the trap says `FROM contact_message` in order to explain it. It is
    literally the trap `test_money_authority.py` carries written down — the
    textual signal books the prose just like the code — and here the prose HAS to
    be able to name what is not done.
    """
    import ast
    from pathlib import Path

    from aerset_worker.jobs import contact_sweep

    tree = ast.parse(Path(contact_sweep.__file__).read_text(encoding="utf-8"))
    # `ast.unparse` and not `.value`: one of the two queries is an f-string that
    # interpolates `_VENCIDAS`, so its node is not a constant. Taking it apart
    # would return the literal part and would lose precisely the interpolated
    # piece, which is where the `FROM` is.
    queries = [
        ast.unparse(node.args[0])
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "text"
        and node.args
    ]
    assert queries, "the module runs no SQL any more: this check measures nothing"
    sql = " ".join(queries)
    assert "app_platform_contact_purge" in sql
    assert "app_platform_contact_messages()" in sql
    # Plain `contact_message` may not appear in any query. The bare name is what
    # is searched for and not `FROM …`, because a `DELETE FROM` or a `JOIN` would
    # be the same bug through another door.
    without_functions = sql.replace("app_platform_contact_purge", "").replace(
        "app_platform_contact_messages", ""
    )
    assert "contact_message" not in without_functions
