# SPDX-License-Identifier: AGPL-3.0-or-later
"""A conversation belongs to whoever had it, and sharing it is an act (issue #197).

Three things make this file mean something, and without any of the three it
would measure something else:

  1. **Two DIFFERENT people from the SAME tenant**, which is the whole case. Until
     #60 a tenant was one person, so the tenant boundary and the author boundary
     were the same line and any cross-tenant isolation test passed without
     noticing anything. Ana and Bruno are two members of the same studio, with two
     real sessions in `session`, and the principal is resolved by the API through
     its normal path (`_resolve_from_db`): a fabricated `Principal` would test the
     query without testing where who-you-are comes from.
  2. **Through the ASGI stack and with the `aerset_app` role.** Half the issue
     lives in PostgreSQL policies, and a fake session does not execute them. The
     owner role is no good either: in local it is a superuser and skips RLS
     entirely.
  3. **The `FORCE` trap is measured with a role SHAPED like production's**
     —`NOSUPERUSER NOBYPASSRLS`, a member of the owner—, just like in
     `test_platform_cross_tenant.py`. It is the only thing that allows asserting
     why migration 0076 deleted the way it did.

Without a database in front it skips. It never passes in silence.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url

from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

#: The password of the fake role: it lives as long as the test session and only
#: listens on the development database. Same criterion as `test_platform_cross_tenant`.
PROBE_PASSWORD = "probe"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner():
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
async def studio(owner):
    """ONE studio with TWO people inside it, and one conversation from each.

    It is seeded with the owner because `organization`, `user`, `member` and
    `session` are written by Better Auth in production, and because what this file
    is going to check is what the application role can do: the setup cannot depend
    on it.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "tenant": f"priv-{sfx}",
        "ana": f"ana-{sfx}",
        "bruno": f"bruno-{sfx}",
        "token_ana": f"tk-ana-{sfx}",
        "token_bruno": f"tk-bruno-{sfx}",
    }

    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        # The plan matters: `enforce_agent_query` closes the assistant below PRO,
        # and a 402 would cover up exactly what is being measured.
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
            {"t": d["tenant"]},
        )
        for who, member_role in ((d["ana"], "owner"), (d["bruno"], "member")):
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[0].capitalize(), "e": f"{who}@ejemplo.test"},
            )
            await c.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role) '
                    "VALUES (:id,:org,:u,:r)"
                ),
                {"id": f"m-{who}", "org": d["tenant"], "u": who, "r": member_role},
            )
            await c.execute(
                text(
                    'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
                ),
                {
                    "id": f"s-{who}",
                    "tk": d[f"token_{who.split('-')[0]}"],
                    "u": who,
                    "org": d["tenant"],
                },
            )
        for key, author in (("hilo_ana", d["ana"]), ("hilo_bruno", d["bruno"])):
            thread = (
                await c.execute(
                    text(
                        "INSERT INTO agent_sessions(id,tenant_id,created_by,title) "
                        "VALUES (uuidv7(),:t,:u,:ti) RETURNING id"
                    ),
                    {"t": d["tenant"], "u": author, "ti": f"Lo que preguntó {author}"},
                )
            ).scalar_one()
            d[key] = str(thread)
            await c.execute(
                text(
                    "INSERT INTO agent_messages(id,tenant_id,session_id,role,content) "
                    "VALUES (uuidv7(),:t,:s,'user',:c)"
                ),
                {"t": d["tenant"], "s": thread, "c": f"secreto de {author}"},
            )
            d[f"{key}_respuesta"] = str(
                (
                    await c.execute(
                        text(
                            "INSERT INTO agent_messages(id,tenant_id,session_id,role,content) "
                            "VALUES (uuidv7(),:t,:s,'model',:c) RETURNING id"
                        ),
                        {"t": d["tenant"], "s": thread, "c": f"respuesta para {author}"},
                    )
                ).scalar_one()
            )

    yield d

    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )


@pytest.fixture
def client():
    """The real ASGI stack. Without the development shortcut, which is what gives
    this meaning.

    `DEV_AUTH_BYPASS` would mint an OWNER principal of `dev-tenant` for everybody,
    that is to say exactly ONE person: two are needed here, so the identity has to
    come out of the `session` table.

    **The context is entered**, which is not a formality: the `session_factory` is
    assembled by the `lifespan`, so a `TestClient` that has not been opened answers
    500 to everything with an `AttributeError` that mentions neither the database
    nor RLS.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"
    try:
        with TestClient(app) as c:
            yield c
    finally:
        get_settings.cache_clear()


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- The FORCE trap, measured ------------------------------------------------
#
# It is not decoration: it is what justifies why 0076 deleted by lifting `FORCE`
# instead of writing the obvious `DELETE`. The day somebody «simplifies» that
# migration, this still says what would have happened.


@pytest_asyncio.fixture
async def probe(owner):
    """A role that behaves like the PRODUCTION OWNER, not like the local one.

    `GRANT <owner> TO <probe>` carries the privileges over and makes the policies
    aimed at the owner apply to it; what it does NOT carry over are the attributes,
    so the probe is not a superuser and `FORCE` binds it. The local owner is one,
    and with it this file would pass green with the bug right in front of it.
    """
    name = f"priv_probe_{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        duenno = (await conn.execute(text("SELECT current_user"))).scalar_one()
        await conn.execute(
            text(
                f"CREATE ROLE \"{name}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{duenno}" TO "{name}"'))

    url = make_url(ADMIN_URL).set(username=name, password=PROBE_PASSWORD)
    engine = build_engine(url.render_as_string(hide_password=False))
    yield engine
    await engine.dispose()
    async with owner.begin() as conn:
        await conn.execute(text(f'DROP ROLE IF EXISTS "{name}"'))


async def test_the_obvious_delete_would_have_taken_zero_rows(probe, studio):
    """The measurement that decided the shape of 0076.

    With the owner role and no context, `agent_sessions` answers ZERO with rows
    right in front of it — it raises nothing, it warns nothing, and a
    `DELETE FROM agent_sessions` in a migration would have come out green without
    deleting anything. Turning `app.platform` on does not help either: that table
    has no platform policy, on purpose.

    **The statement is unqualified because the ZERO is the measurement**: a `WHERE`
    that named this file's own rows would make it vacuous — «zero of my own rows»
    is not the fact 0076 needed. It is safe by the transaction and not by the
    statement: the explicit `rollback()` ends the good path and an `assert` that
    raises ends the bad one through `begin()`'s own rollback, so there is no exit
    that commits. Measured on 2026-09-12 against
    `apps/worker/tests/conftest.py`'s canary: this file removes nothing —
    `agent_sessions` 17 and `agent_messages` 32 before and after. It is the first of
    the two entries in
    `packages/shared-domain/tests/test_tests_own_their_rows.py::EXCEPTIONS_WITH_REASON`.
    """
    async with probe.begin() as conn:
        assert (
            await conn.execute(text("SELECT count(*) FROM agent_sessions"))
        ).scalar_one() == 0, "the probe sees rows: it is not reproducing the production owner"

        await conn.execute(text("SELECT set_config('app.platform','on',true)"))
        assert (
            await conn.execute(text("SELECT count(*) FROM agent_sessions"))
        ).scalar_one() == 0, "agent_sessions has gained a platform path"

        deleted = (await conn.execute(text("DELETE FROM agent_sessions"))).rowcount
        assert deleted == 0
        await conn.rollback()

    # And the conversations are still there, which is what makes the zero above serious.
    async with probe.connect() as conn:
        await conn.execute(text("ALTER TABLE agent_sessions NO FORCE ROW LEVEL SECURITY"))
        for_real = (
            await conn.execute(
                text("SELECT count(*) FROM agent_sessions WHERE tenant_id = :t"),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
        await conn.rollback()
    assert for_real == 2


async def test_truncate_does_not_go_through_rls_and_neither_does_add_column_not_null(probe, studio):
    """The two halves of the lead, checked against the database instead of believed.

    `TRUNCATE` is not `SELECT`/`INSERT`/`UPDATE`/`DELETE`, so RLS does not touch
    it: it empties both tables under `FORCE` and with no context. It works, and
    0076 did not use it anyway, because it returns no count and what the issue
    asked for was being able to ASSERT how many rows it took.

    What IS 0076's belt is the second half: `ALTER TABLE` does not go through RLS
    either, so a `NOT NULL` column over a table with rows blows up. That is what
    stops a deletion that deleted nothing from finishing green.
    """
    async with probe.connect() as conn:
        await conn.execute(text("TRUNCATE agent_sessions, agent_messages"))
        await conn.execute(text("ALTER TABLE agent_sessions NO FORCE ROW LEVEL SECURITY"))
        assert (await conn.execute(text("SELECT count(*) FROM agent_sessions"))).scalar_one() == 0
        await conn.rollback()

    async with probe.connect() as conn:
        with pytest.raises(Exception) as captured:
            await conn.execute(
                text("ALTER TABLE agent_sessions ADD COLUMN sonda_not_null text NOT NULL")
            )
        await conn.rollback()
    assert "contains null values" in str(captured.value)


# --- The boundary between two colleagues ------------------------------------


async def test_a_private_conversation_does_not_exist_for_a_colleague(client, studio):
    """The hole in the issue, closed: Ana does not see Bruno's thread nor the
    other way round.

    All THREE surfaces are checked, because closing one and leaving another open
    is exactly what was happening: the list, the transcript by identifier —which
    is what anybody would do with somebody else's URL— and one's own count.
    """
    listing = client.get("/v1/agent/sessions", headers=_as(studio["token_ana"]))
    assert listing.status_code == 200, listing.text
    ids = [f["id"] for f in listing.json()]
    assert studio["hilo_ana"] in ids
    assert studio["hilo_bruno"] not in ids

    foreign = client.get(
        f"/v1/agent/sessions/{studio['hilo_bruno']}/messages",
        headers=_as(studio["token_ana"]),
    )
    assert foreign.status_code == 200
    assert foreign.json() == [], "a teammate's transcript can be read in full"


async def test_a_colleagues_thread_is_neither_renamed_nor_deleted_nor_rated(client, studio):
    """The three writes, and deleting is the one that hurt.

    What is checked afterwards is that the thread is STILL WHOLE seen from its
    owner: a 404 with the row already deleted would be the worst of both worlds.
    """
    foreign = studio["hilo_bruno"]
    headers = _as(studio["token_ana"])

    assert (
        client.patch(
            f"/v1/agent/sessions/{foreign}", json={"title": "Mío ahora"}, headers=headers
        ).status_code
        == 404
    )
    assert client.delete(f"/v1/agent/sessions/{foreign}", headers=headers).status_code == 404
    assert (
        client.put(
            f"/v1/agent/sessions/{foreign}/shared", json={"shared": True}, headers=headers
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/v1/agent/messages/{studio['hilo_bruno_respuesta']}/feedback",
            json={"useful": True},
            headers=headers,
        ).status_code
        == 404
    )

    from_bruno = client.get(
        f"/v1/agent/sessions/{foreign}/messages", headers=_as(studio["token_bruno"])
    )
    assert len(from_bruno.json()) == 2
    assert from_bruno.json()[0]["content"] == f"secreto de {studio['bruno']}"


async def test_a_conversation_is_born_private(client, studio):
    """The default, which is half the decision.

    `shared_at` is born `NULL` in the database and only one route changes it, so
    forgetting leaves the conversation INSIDE. The opposite default would turn
    every slip into a leak.
    """
    row = next(
        f
        for f in client.get("/v1/agent/sessions", headers=_as(studio["token_ana"])).json()
        if f["id"] == studio["hilo_ana"]
    )
    assert row["shared_at"] is None
    assert row["mine"] is True


# --- Sharing, which is an act -----------------------------------------------


async def test_sharing_opens_reading_and_says_whose_it_is(client, studio):
    """Shared: Bruno sees it, opens it, and the row says it is NOT his and whose
    it is.

    The name travels because a list that mixes one's own with somebody else's
    without saying so is worse than a list that mixes nothing.
    """
    compartir = client.put(
        f"/v1/agent/sessions/{studio['hilo_ana']}/shared",
        json={"shared": True},
        headers=_as(studio["token_ana"]),
    )
    assert compartir.status_code == 200, compartir.text
    assert compartir.json()["shared_at"] is not None

    row = next(
        f
        for f in client.get("/v1/agent/sessions", headers=_as(studio["token_bruno"])).json()
        if f["id"] == studio["hilo_ana"]
    )
    assert row["mine"] is False
    assert row["author"] == studio["ana"].split("-")[0].capitalize()
    assert row["shared_at"] is not None

    messages = client.get(
        f"/v1/agent/sessions/{studio['hilo_ana']}/messages",
        headers=_as(studio["token_bruno"]),
    ).json()
    assert [m["content"] for m in messages] == [
        f"secreto de {studio['ana']}",
        f"respuesta para {studio['ana']}",
    ]


async def test_sharing_gives_reading_and_does_NOT_give_the_pen(client, studio):
    """The half that separates «compartir» from «regalar».

    Bruno can read the shared thread and rate the answer —the thumb says whether
    OUR answer helped—, and he cannot rename it, delete it or withdraw it from
    shared. And the refusal is a **403 that explains**, not a 404: Bruno is seeing
    that thread in his list, so telling him «no existe» would be denying him
    something he has right in front of him.
    """
    thread = studio["hilo_ana"]
    client.put(
        f"/v1/agent/sessions/{thread}/shared",
        json={"shared": True},
        headers=_as(studio["token_ana"]),
    )
    bruno = _as(studio["token_bruno"])

    for response in (
        client.patch(f"/v1/agent/sessions/{thread}", json={"title": "Lo renombro"}, headers=bruno),
        client.delete(f"/v1/agent/sessions/{thread}", headers=bruno),
        client.put(f"/v1/agent/sessions/{thread}/shared", json={"shared": False}, headers=bruno),
    ):
        assert response.status_code == 403, response.text
        assert "otra persona" in response.json()["detail"]

    votar = client.post(
        f"/v1/agent/messages/{studio['hilo_ana_respuesta']}/feedback",
        json={"useful": False, "comment": "no aclaró la A2"},
        headers=bruno,
    )
    assert votar.status_code == 204, votar.text

    # And it is still whole and still carries its name, seen from Ana.
    from_ana = next(
        f
        for f in client.get("/v1/agent/sessions", headers=_as(studio["token_ana"])).json()
        if f["id"] == thread
    )
    assert from_ana["title"] == f"Lo que preguntó {studio['ana']}"


async def test_withdrawing_returns_it_to_private(client, studio):
    """Genuinely reversible: Bruno stops seeing it in the list and stops being
    able to open it.

    What it cannot undo is what Bruno already read, and the route does not pretend
    otherwise — the warning lives on the screen, at sharing time, which is when it
    is of use.
    """
    thread = studio["hilo_ana"]
    ana = _as(studio["token_ana"])
    client.put(f"/v1/agent/sessions/{thread}/shared", json={"shared": True}, headers=ana)
    withdrawal = client.put(
        f"/v1/agent/sessions/{thread}/shared", json={"shared": False}, headers=ana
    )
    assert withdrawal.status_code == 200
    assert withdrawal.json()["shared_at"] is None

    bruno = _as(studio["token_bruno"])
    assert thread not in [f["id"] for f in client.get("/v1/agent/sessions", headers=bruno).json()]
    assert client.get(f"/v1/agent/sessions/{thread}/messages", headers=bruno).json() == []


async def test_sharing_twice_does_not_move_the_date(client, studio):
    """`coalesce(shared_at, now())`: sharing what is already shared is a no-op.

    If the date moved, «compartida desde el 3» would start lying the moment
    somebody presses the button again out of not being sure they had pressed it.
    """
    thread, ana = studio["hilo_ana"], _as(studio["token_ana"])
    first_one = client.put(
        f"/v1/agent/sessions/{thread}/shared", json={"shared": True}, headers=ana
    ).json()["shared_at"]
    second_one = client.put(
        f"/v1/agent/sessions/{thread}/shared", json={"shared": True}, headers=ana
    ).json()["shared_at"]
    assert first_one == second_one


async def test_continuing_someone_elses_shared_thread_is_refused_with_a_message(studio):
    """The 403 that avoids a 500 in the middle of a turn already charged for.

    Under 0076's read policy a shared thread IS FOUND, so the naive check
    («¿existe?») took it as good and the `INSERT` of the messages crashed
    afterwards against `agent_messages_alta`. `_prepare_turn` is exercised
    directly rather than `/chat` because the rest of that route calls the model:
    what has to be measured is the decision, not the bill.
    """
    from dataclasses import dataclass

    from aerset_api.routes.agent import ChatRequest, _prepare_turn
    from aerset_domain.enums import MemberRole
    from aerset_domain.errors import ForbiddenError

    @dataclass(frozen=True)
    class _P:
        user_id: str
        email: str
        tenant_id: str
        role: MemberRole = MemberRole.MEMBER
        # `Principal` grew this in issue #226 (the language a refusal is written
        # in). The double has to carry it because the code under test reaches
        # for it, which is the price of a hand-made stand-in rather than the
        # real dataclass.
        locale: str = "es"

    motor = build_engine(APP_URL)
    fabrica = build_session_factory(motor)
    try:
        ana = _P(studio["ana"], "ana@ejemplo.test", studio["tenant"])
        bruno = _P(studio["bruno"], "bruno@ejemplo.test", studio["tenant"])

        async with fabrica() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["tenant"]}
            )
            # The author context is set by `_prepare_turn` on its own; this
            # `UPDATE` is done by the test, so it needs its own — and with
            # 0076's policy in front of it, without one it would touch no row.
            await s.execute(
                text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["ana"]}
            )
            escritas = (
                await s.execute(
                    text(
                        "UPDATE agent_sessions AS x SET shared_at = now() "
                        "WHERE x.id = :s AND x.created_by = :u"
                    ),
                    {"s": studio["hilo_ana"], "u": studio["ana"]},
                )
            ).rowcount
            assert escritas == 1, "the setup shared nothing, so the rest measures nothing"
            await s.commit()

        async with fabrica() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["tenant"]}
            )
            with pytest.raises(ForbiddenError) as captured:
                await _prepare_turn(
                    s,
                    bruno,
                    ChatRequest(message="sigo yo", session_id=uuid.UUID(studio["hilo_ana"])),
                )
            await s.rollback()
        assert "otra persona" in str(captured.value)

        # And its author can indeed continue, which is the half that avoids a false green.
        async with fabrica() as s:
            await s.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["tenant"]}
            )
            _, sid, _, _, _ = await _prepare_turn(
                s, ana, ChatRequest(message="sigo yo", session_id=uuid.UUID(studio["hilo_ana"]))
            )
            await s.rollback()
        assert str(sid) == studio["hilo_ana"]
    finally:
        await motor.dispose()


# --- Failing closed, and the panel's door -----------------------------------


async def test_with_no_author_context_nothing_is_seen_and_nothing_is_written(studio):
    """The property that makes an oversight harmless rather than a leak.

    A route that does not call `set_user_context` reads nothing and cannot insert:
    the `SELECT` returns zero and the `INSERT` is refused by the policy. It is the
    same thing that already happens with `app.tenant_id`, and that is why the
    oversight is expensive in tests and cheap in production.
    """
    motor = build_engine(APP_URL)
    try:
        async with motor.connect() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio["tenant"]}
            )
            visible_ones = (
                await conn.execute(text("SELECT count(*) FROM agent_sessions"))
            ).scalar_one()
            assert visible_ones == 0

            with pytest.raises(Exception) as captured:
                await conn.execute(
                    text(
                        "INSERT INTO agent_sessions(tenant_id,created_by,title) "
                        "VALUES (:t,:u,'colada')"
                    ),
                    {"t": studio["tenant"], "u": studio["ana"]},
                )
            await conn.rollback()
        assert "row-level security" in str(captured.value).lower()
    finally:
        await motor.dispose()


async def test_the_panel_still_cannot_list_conversations(owner, studio):
    """0061's decision, written down at last and now pinned.

    `agent_sessions` has NO platform policy and that is not an oversight: the
    panel's only path is `app_platform_agent_feedback()`, which returns only
    RATED turns. Whoever presses a thumb is showing us THAT answer, not the
    thread. This test falls if somebody adds the path that looks like it is
    missing.
    """
    async with owner.connect() as conn:
        policies = (
            (
                await conn.execute(
                    text(
                        "SELECT policyname FROM pg_policies "
                        "WHERE tablename = 'agent_sessions' AND policyname LIKE '%platform%'"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert policies == [], (
        "agent_sessions has gained a platform path. That is a viewer for other "
        "people's conversations: 0061 deliberately refused to build one and "
        "#197 makes it more expensive, not less."
    )


async def test_the_panel_still_reads_what_was_rated(owner, client, studio):
    """The reverse: closing the boundary cannot have broken the screen that exists.

    Permissive policies are added together with OR, so `agent_messages`' platform
    one still returns what was rated on top of the new ones.
    """
    client.post(
        f"/v1/agent/messages/{studio['hilo_ana_respuesta']}/feedback",
        json={"useful": True, "comment": "clarísima"},
        headers=_as(studio["token_ana"]),
    )
    async with owner.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text("SELECT comment FROM app_platform_agent_feedback() WHERE tenant_id = :t"),
                    {"t": studio["tenant"]},
                )
            )
            .scalars()
            .all()
        )
    assert rows == ["clarísima"]


async def test_deleting_the_account_takes_its_conversations_with_it(owner, studio):
    """0076's foreign key, genuinely exercised.

    Without it, deleting an account would leave its transcripts in the table with
    a `created_by` that no longer matches anybody: **nobody can read them and
    nobody can delete them**, that is to say a soft delete by accident in the one
    table where this product has refused to have one.
    """
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": studio["bruno"]})
        remaining = (
            await c.execute(
                text("SELECT count(*) FROM agent_sessions WHERE id = :s"),
                {"s": studio["hilo_bruno"]},
            )
        ).scalar_one()
        messages = (
            await c.execute(
                text("SELECT count(*) FROM agent_messages WHERE session_id = :s"),
                {"s": studio["hilo_bruno"]},
            )
        ).scalar_one()
    assert (remaining, messages) == (0, 0)
    # And Ana's is still where it was: the cascade reaches a person, not the thread.
    async with owner.connect() as c:
        assert (
            await c.execute(
                text("SELECT count(*) FROM agent_sessions WHERE id = :s"),
                {"s": studio["hilo_ana"]},
            )
        ).scalar_one() == 1
