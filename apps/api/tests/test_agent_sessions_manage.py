# SPDX-License-Identifier: AGPL-3.0-or-later
"""Renaming, deleting and rating a conversation (issues #139 and #103).

**The route** is exercised, not a query hand-written in the test, and **with the
application role** in front of two real tenants. Both things matter:

· A test that rewrites the `WHERE` it wants to check checks nothing. Here
  `rename_session`, `delete_session` and `message_feedback` are called exactly as
  FastAPI calls them, with a hand-built `Principal`.
· The owner role **skips RLS locally** (it is a superuser in the Postgres
  image), so testing isolation with it gives false greens. This file uses
  `aerset_app`, which is what runs in production.

With no database in front, it skips. It never passes silently.
"""

import os
import uuid
from dataclasses import dataclass

import pytest
import pytest_asyncio
from fastapi import BackgroundTasks
from sqlalchemy import text

from aerset_api.routes.agent import (
    FeedbackIn,
    SessionRename,
    delete_session,
    message_feedback,
    rename_session,
    transcript,
)
from aerset_api.routes.agent import (
    sessions as list_sessions,
)
from aerset_domain.enums import MemberRole
from aerset_domain.errors import NotFoundError
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


@dataclass(frozen=True)
class _Principal:
    """What the route reads from the credential. Same contract as `auth.Principal`."""

    user_id: str
    email: str
    tenant_id: str
    role: MemberRole = MemberRole.OWNER


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def app_sessions():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"rol de aplicación inalcanzable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def two_threads(owner_engine):
    """Two tenants, each with a two-turn conversation.

    Seeded by the owner on purpose: what this file is going to check is what the
    application role can do, so the setup cannot depend on it.
    """
    sfx = uuid.uuid4().hex[:8]
    a, b = f"conv-a-{sfx}", f"conv-b-{sfx}"
    threads: dict[str, str] = {}
    responses: dict[str, str] = {}
    # One author per tenant. They really exist in `user` because since 0076
    # `agent_sessions.created_by` is a foreign key against that table.
    authors = {"a": f"u-a-{sfx}", "b": f"u-b-{sfx}"}

    async with owner_engine.begin() as c:
        for key, t in (("a", a), ("b", b)):
            await c.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'
                ),
                {"t": t},
            )
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {
                    "u": authors[key],
                    "n": f"Persona {key.upper()}",
                    "e": f"{authors[key]}@ejemplo.test",
                },
            )
            thread = (
                await c.execute(
                    text(
                        "INSERT INTO agent_sessions(id,tenant_id,created_by,title) "
                        "VALUES (uuidv7(),:t,:u,:ti) RETURNING id"
                    ),
                    {"t": t, "u": authors[key], "ti": f"Título original {t}"},
                )
            ).scalar_one()
            await c.execute(
                text(
                    "INSERT INTO agent_messages(id,tenant_id,session_id,role,content) "
                    "VALUES (uuidv7(),:t,:s,'user',:c)"
                ),
                {"t": t, "s": thread, "c": f"¿Qué altura máxima tengo en {t}?"},
            )
            response = (
                await c.execute(
                    text(
                        "INSERT INTO agent_messages(id,tenant_id,session_id,role,content) "
                        "VALUES (uuidv7(),:t,:s,'model',:c) RETURNING id"
                    ),
                    {"t": t, "s": thread, "c": f"120 metros, en {t}."},
                )
            ).scalar_one()
            threads[key] = str(thread)
            responses[key] = str(response)

    yield {"a": a, "b": b, "hilos": threads, "respuestas": responses, "autores": authors}

    async with owner_engine.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": list(authors.values())}
        )


async def _atado(factory, tenant: str, author: str | None = None):
    """A session with the RLS context set, the way tenancy leaves it.

    **The context is LOCAL to the transaction**, so a `commit()` halfway through
    takes it away and everything that comes after it in that same session sees
    zero rows. It is not a nuisance of the test, it is the fail-closed property:
    that is why whatever has to be read after writing is read before closing, or
    with a fresh session.

    `author` is the half that 0076 brings: the routes set it themselves with
    `set_user_context`, but the queries this file writes by hand in order to
    CHECK need it too — without it a private conversation does not exist for
    anybody, not even for its owner.
    """
    session = factory()
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": author or ""})
    return session


# --- Renaming ---------------------------------------------------------------


async def test_renaming_changes_the_name_and_survives_a_reload(app_sessions, two_threads):
    """And «surviving the reload» is checked by ASKING FOR the list AGAIN.

    Trusting what the `PATCH` returns would prove that the function builds its
    response correctly, not that the write reached the table.
    """
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        output = await rename_session(
            uuid.UUID(thread), SessionRename(title="Vuelo en Santander"), s, who
        )
        assert output.title == "Vuelo en Santander"
        await s.commit()

    async with await _atado(app_sessions, a, who.user_id) as s:
        rows = await list_sessions(s, who)
    assert [f.title for f in rows if str(f.id) == thread] == ["Vuelo en Santander"]


async def test_an_empty_name_gives_back_the_default_one(app_sessions, two_threads):
    """The first question IS the title, and stays so when the name is deleted.

    It is what prevents a nameless conversation in the list, which is worse than
    the one that was there.
    """
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await rename_session(uuid.UUID(thread), SessionRename(title="Otra cosa"), s, who)
        vuelta = await rename_session(uuid.UUID(thread), SessionRename(title="   "), s, who)
        await s.commit()
    assert vuelta.title == f"¿Qué altura máxima tengo en {a}?"


async def test_renaming_truncates_to_two_hundred_on_the_server(app_sessions, two_threads):
    """The cap is the column's width, so it cannot live in the browser.

    Without this truncation the string travels all the way to PostgreSQL and
    comes back as `StringDataRightTruncationError`, i.e. a 500 — the same failure
    that already cost an afternoon in the portfolio.
    """
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        output = await rename_session(uuid.UUID(thread), SessionRename(title="x" * 500), s, who)
        await s.commit()
    assert len(output.title) == 200


async def test_renaming_does_not_move_the_history_order(app_sessions, two_threads):
    """`updated_at` orders by «lo último que usé», and naming is not using."""
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        before = (
            await s.execute(
                text("SELECT updated_at FROM agent_sessions WHERE id = :s"), {"s": thread}
            )
        ).scalar_one()
        await rename_session(uuid.UUID(thread), SessionRename(title="Un nombre"), s, who)
        after = (
            await s.execute(
                text("SELECT updated_at FROM agent_sessions WHERE id = :s"), {"s": thread}
            )
        ).scalar_one()
        await s.commit()
    assert before == after


async def test_you_cannot_rename_someone_elses_conversation(app_sessions, two_threads):
    """The other one's conversation **does not exist**, which is what it has to
    look like.

    A 403 would confirm that that identifier belongs to somebody. The 404 says
    nothing.
    """
    a, b = two_threads["a"], two_threads["b"]
    foreign = two_threads["hilos"]["b"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        with pytest.raises(NotFoundError):
            await rename_session(uuid.UUID(foreign), SessionRename(title="Mío ahora"), s, who)
        await s.rollback()

    # And the other one's title is still as it was, seen from its own side.
    other = _Principal(user_id=two_threads["autores"]["b"], email="b@example.com", tenant_id=b)
    async with await _atado(app_sessions, b, other.user_id) as s:
        title = (
            await s.execute(text("SELECT title FROM agent_sessions WHERE id = :s"), {"s": foreign})
        ).scalar_one()
    assert title == f"Título original {b}"


# --- Deleting ---------------------------------------------------------------


async def test_deleting_takes_the_conversation_and_its_messages(app_sessions, two_threads):
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await delete_session(uuid.UUID(thread), s, who)
        await s.commit()

    async with await _atado(app_sessions, a, who.user_id) as s:
        assert await list_sessions(s, who) == []
        assert await transcript(uuid.UUID(thread), s, who) == []
        remaining = (
            await s.execute(
                text("SELECT count(*) FROM agent_messages WHERE session_id = :s"), {"s": thread}
            )
        ).scalar_one()
    assert remaining == 0


async def test_deleting_someone_elses_touches_nothing(app_sessions, two_threads):
    """The proof the issue asks for: the cascade cannot cross the frontier.

    Deleting B's session is attempted from A and it is checked **from B** that it
    is still whole. Without this, a `DELETE` filtering only by `id` would pass the
    RLS of the session's row and still drag the messages along the foreign key.
    """
    a, b = two_threads["a"], two_threads["b"]
    foreign = two_threads["hilos"]["b"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        with pytest.raises(NotFoundError):
            await delete_session(uuid.UUID(foreign), s, who)
        await s.rollback()

    other = _Principal(user_id=two_threads["autores"]["b"], email="b@example.com", tenant_id=b)
    async with await _atado(app_sessions, b, other.user_id) as s:
        assert len(await list_sessions(s, other)) == 1
        assert len(await transcript(uuid.UUID(foreign), s, other)) == 2


async def test_a_message_cannot_hang_off_someone_elses_session(app_sessions, two_threads):
    """The state that made the cascade dangerous, now impossible in the DATABASE.

    Before 0061 the foreign key was plain `session_id`, so a message with A's
    `tenant_id` hanging off B's session was writable — and deleting B's would
    have taken it along without passing through any policy. With the composite
    key the `INSERT` no longer gets in.

    It is attempted with the OWNER role, which locally is a superuser and skips
    RLS: what has to stop it is referential integrity, not a policy.
    """
    a = two_threads["a"]
    engine = build_engine(ADMIN_URL)
    try:
        with pytest.raises(Exception) as captured:
            async with engine.begin() as c:
                await c.execute(
                    text(
                        "INSERT INTO agent_messages(id,tenant_id,session_id,role,content) "
                        "VALUES (uuidv7(),:t,:s,'user','colado')"
                    ),
                    {"t": a, "s": two_threads["hilos"]["b"]},
                )
        assert "foreign key" in str(captured.value).lower()
    finally:
        await engine.dispose()


# --- The thumb --------------------------------------------------------------


async def test_rating_an_answer_is_stored_and_retrieved(app_sessions, two_threads):
    """And retrieved on REOPENING: a vote that does not survive is a lost vote."""
    a = two_threads["a"]
    response, thread = two_threads["respuestas"]["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await message_feedback(
            uuid.UUID(response),
            FeedbackIn(useful=False, comment="No entendió la subcategoría A2"),
            s,
            who,
            BackgroundTasks(),
        )
        await s.commit()

    async with await _atado(app_sessions, a, who.user_id) as s:
        messages = await transcript(uuid.UUID(thread), s, who)
        row = (
            (
                await s.execute(
                    text(
                        "SELECT feedback_comment, feedback_user_id FROM agent_messages WHERE id = :m"
                    ),
                    {"m": response},
                )
            )
            .mappings()
            .one()
        )

    votada = [m for m in messages if str(m.id) == response]
    assert [m.feedback for m in votada] == [False]
    assert row["feedback_comment"] == "No entendió la subcategoría A2"
    # Who voted is written down: a conversation belongs to the tenant and its
    # whole team sees it, so a change of vote has to be attributable.
    assert row["feedback_user_id"] == who.user_id


async def test_changing_your_mind_overwrites(app_sessions, two_threads):
    a = two_threads["a"]
    response = two_threads["respuestas"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await message_feedback(
            uuid.UUID(response), FeedbackIn(useful=False), s, who, BackgroundTasks()
        )
        await message_feedback(
            uuid.UUID(response), FeedbackIn(useful=True), s, who, BackgroundTasks()
        )
        voto = (
            await s.execute(
                text("SELECT feedback_useful FROM agent_messages WHERE id = :m"), {"m": response}
            )
        ).scalar_one()
        await s.commit()
    assert voto is True


async def test_you_cannot_rate_someone_elses_answer(app_sessions, two_threads):
    a, b = two_threads["a"], two_threads["b"]
    foreign = two_threads["respuestas"]["b"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        with pytest.raises(NotFoundError):
            await message_feedback(
                uuid.UUID(foreign), FeedbackIn(useful=True), s, who, BackgroundTasks()
            )
        await s.rollback()

    other = _Principal(user_id=two_threads["autores"]["b"], email="b@example.com", tenant_id=b)
    async with await _atado(app_sessions, b, other.user_id) as s:
        voto = (
            await s.execute(
                text("SELECT feedback_useful FROM agent_messages WHERE id = :m"), {"m": foreign}
            )
        ).scalar_one()
    assert voto is None


async def test_an_operators_question_is_not_rated(app_sessions, two_threads):
    """`role = 'model'` is in the WHERE, and 0061's `CHECK` repeats it.

    Both layers are checked: the route answers 404 and the database rejects the
    hand-written `UPDATE`.
    """
    a, thread = two_threads["a"], two_threads["hilos"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        question = (
            await s.execute(
                text(
                    "SELECT id FROM agent_messages WHERE session_id = :s AND role = 'user' LIMIT 1"
                ),
                {"s": thread},
            )
        ).scalar_one()
        with pytest.raises(NotFoundError):
            await message_feedback(question, FeedbackIn(useful=True), s, who, BackgroundTasks())
        await s.rollback()

    async with await _atado(app_sessions, a, who.user_id) as s:
        with pytest.raises(Exception) as captured:
            await s.execute(
                text("UPDATE agent_messages SET feedback_useful = true WHERE id = :m"),
                {"m": str(question)},
            )
        await s.rollback()
    assert "agent_messages_feedback_solo_del_modelo" in str(captured.value)


async def test_the_comment_is_truncated_on_the_server(app_sessions, two_threads):
    a = two_threads["a"]
    response = two_threads["respuestas"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await message_feedback(
            uuid.UUID(response),
            FeedbackIn(useful=False, comment="y" * 5000),
            s,
            who,
            BackgroundTasks(),
        )
        largo = (
            await s.execute(
                text("SELECT length(feedback_comment) FROM agent_messages WHERE id = :m"),
                {"m": response},
            )
        ).scalar_one()
        await s.commit()
    assert largo == 1000


# --- The panel door ---------------------------------------------------------


async def test_the_application_role_cannot_read_everyones_feedback(app_sessions, two_threads):
    """The same guarantee as the rest of `app_platform_*`.

    PostgreSQL grants EXECUTE to PUBLIC by default, so without the migration's
    `REVOKE` this function would be a cross-customer leak shaped like a
    convenience.
    """
    async with await _atado(app_sessions, two_threads["a"], two_threads["autores"]["a"]) as s:
        with pytest.raises(Exception) as captured:
            await s.execute(text("SELECT count(*) FROM app_platform_agent_feedback()"))
        await s.rollback()
    assert "permission denied" in str(captured.value).lower()


async def test_the_panel_function_only_returns_what_was_voted_on(
    owner_engine, app_sessions, two_threads
):
    """The width of the door, measured.

    There are two conversations with two messages each and only ONE answer voted
    on: the function has to return exactly that row. If it ever returned all
    four, this screen would have stopped being «lo que alguien nos enseñó» and
    become a viewer of other people's conversations.

    It is read with the owner, which is the role the panel connects with — and
    with the platform switch OFF, to check in passing that the function turns it
    on by itself and puts it back the way it was.
    """
    a = two_threads["a"]
    response = two_threads["respuestas"]["a"]
    who = _Principal(user_id=two_threads["autores"]["a"], email="a@example.com", tenant_id=a)

    async with await _atado(app_sessions, a, who.user_id) as s:
        await message_feedback(
            uuid.UUID(response),
            FeedbackIn(useful=False, comment="flojita"),
            s,
            who,
            BackgroundTasks(),
        )
        await s.commit()

    async with owner_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text(
                        "SELECT message_id::text, tenant_id, useful, comment, question, answer "
                        "FROM app_platform_agent_feedback() "
                        "WHERE tenant_id = ANY(:ids)"
                    ),
                    {"ids": [two_threads["a"], two_threads["b"]]},
                )
            )
            .mappings()
            .all()
        )

    assert len(rows) == 1
    row = rows[0]
    assert row["message_id"] == response
    assert row["useful"] is False
    assert row["comment"] == "flojita"
    # The whole turn: the question that prompted it and the answer that was voted.
    assert row["question"] == f"¿Qué altura máxima tengo en {a}?"
    assert row["answer"] == f"120 metros, en {a}."
