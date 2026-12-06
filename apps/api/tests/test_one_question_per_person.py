# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two one-click questions: one per PERSON, and only one (issue #177).

Three things make this file measure something, and without any of the three it
would be measuring something else:

  1. **Two DIFFERENT people from the SAME studio.** The issue asked for this to
     be stored as tenant data and here it is stored by AUTHOR; the difference
     between the two decisions shows up in no cross-tenant test, only in this
     one: with the key on the tenant, Bruno would never see the question Ana
     answered, and Ana would read what Bruno thinks about the price.
  2. **Through the ASGI stack and with the `aerset_app` role.** Half the issue
     lives in 0084's policies and a fake session does not execute them. The
     owner role is no good either: in local it is a superuser and skips RLS
     entirely.
  3. **The activity is seeded with DATES**, which is what separates «uso real»
     from «alta»: a year-old imported flight written today does NOT count, and a
     veteran studio does not put the question to whoever joined two days ago.

With no database in front it is skipped. It never silently passes.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from aerset_domain.persistence.database import build_engine
from aerset_domain.preguntas import FUNDADORES, SEAN_ELLIS

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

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
async def app_engine(owner):
    """The application role: `NOSUPERUSER NOBYPASSRLS`, as in production."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"rol de la aplicación no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner):
    """ONE studio with TWO people inside, both fifteen days old.

    It is seeded with the owner because `organization`, `user`, `member` and
    `session` are written by Better Auth in production, and because what this
    file is going to check is what the application role can do: the setup cannot
    depend on it.

    **Membership is written with a date** and not with the default `now()`: the
    second floor of the Sean Ellis criterion is «catorce días DENTRO de este
    estudio», so with today's date no positive case would be reachable.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {
        "tenant": f"preg-{sfx}",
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
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
            {"t": d["tenant"]},
        )
        for who, role in ((d["ana"], "owner"), (d["bruno"], "member")):
            await c.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[0].capitalize(), "e": f"{who}@ejemplo.test"},
            )
            await c.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:id,:org,:u,:r, now() - interval '15 days')"
                ),
                {"id": f"m-{who}", "org": d["tenant"], "u": who, "r": role},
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

    yield d

    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        # The answers are left with the author at NULL (ON DELETE SET NULL), so
        # they are cleaned up by hand: they are the only rows of the test that
        # survive their user on purpose.
        await c.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["bruno"]]}
        )
        await c.execute(text("DELETE FROM user_survey WHERE user_id IS NULL"))


@pytest.fixture
def client():
    """The real ASGI stack. No development shortcut, which is what gives this meaning.

    `DEV_AUTH_BYPASS` would mint an OWNER principal of `dev-tenant` for
    everybody, that is, exactly ONE person: here two are needed, so the identity
    has to come out of the `session` table.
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


async def _assistant_query(engine, tenant: str, days_ago: int) -> None:
    """Real activity: one row of assistant consumption, with its date."""
    async with engine.begin() as c:
        await c.execute(
            text(
                "INSERT INTO usage_events(id,tenant_id,kind,created_at) "
                "VALUES (uuidv7(), :t, 'agent_query', now() - make_interval(days => :d))"
            ),
            {"t": tenant, "d": days_ago},
        )


# --- «¿Qué te frenó?»: one per person, and closing counts too ------------------


async def test_a_new_account_has_the_founders_one_pending(client, studio):
    r = client.get("/v1/preguntas", headers=_as(studio["token_ana"]))
    assert r.status_code == 200
    assert r.json()["fundadores"] is True


async def test_answering_records_it_and_it_stops_being_asked(client, studio):
    r = client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro", "comment": "por ahora no me sale"},
    )
    assert r.status_code == 200
    assert r.json()["registrada"] is True

    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["fundadores"] is False
    )


async def test_closing_without_answering_is_ALSO_recorded(client, studio, owner):
    """The half that makes the «una sola vez» true.

    With no row, the question would come back tomorrow. And the row with
    `answer IS NULL` is a datum in itself: how many people prefer not to say.
    """
    r = client.post(
        f"/v1/preguntas/{FUNDADORES}", headers=_as(studio["token_ana"]), json={"answer": None}
    )
    assert r.json()["registrada"] is True
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["fundadores"] is False
    )

    async with owner.begin() as c:
        row = (
            await c.execute(
                text("SELECT answer, comment FROM user_survey WHERE user_id = :u"),
                {"u": studio["ana"]},
            )
        ).one()
    assert row == (None, None)


async def test_the_first_answer_counts_and_the_second_does_not_rewrite_it(client, studio, owner):
    """Resubmitting is not an error, but neither does it change the measurement
    through repetition."""
    client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro", "comment": "la primera"},
    )
    second_one = client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "pensandolo", "comment": "la segunda"},
    )
    assert second_one.status_code == 200
    assert second_one.json()["registrada"] is False

    async with owner.begin() as c:
        rows = (
            await c.execute(
                text("SELECT answer, comment FROM user_survey WHERE user_id = :u"),
                {"u": studio["ana"]},
            )
        ).all()
    assert rows == [("caro", "la primera")]


async def test_it_is_ONE_PER_PERSON_and_not_one_per_studio(client, studio):
    """The decision that separates this table from what the issue asked for.

    With the key on the tenant, Bruno would never see the question because Ana
    already answered it — and what is to be known is what held each of them back.
    """
    client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro"},
    )
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_bruno"])).json()["fundadores"] is True
    )


async def test_an_option_from_the_other_question_is_a_422_and_never_reaches_the_database(
    client, studio
):
    """0084's per-PAIR `CHECK`, checked from the front.

    Without `revisar`'s door this would be a PostgreSQL constraint error, that
    is, a 500 on an optional form.
    """
    r = client.post(
        f"/v1/preguntas/{FUNDADORES}", headers=_as(studio["token_ana"]), json={"answer": "muy"}
    )
    assert r.status_code == 422
    # And the other way round, which is the other half of the per-pair `CHECK`.
    alreves = client.post(
        f"/v1/preguntas/{SEAN_ELLIS}", headers=_as(studio["token_ana"]), json={"answer": "caro"}
    )
    assert alreves.status_code == 422
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["fundadores"] is True
    )


# --- Sean Ellis: fourteen days of USE, not of signing up -----------------------


async def test_with_no_activity_it_is_not_asked_however_old_the_account_is(client, studio):
    """A studio that has not flown nor asked anything has nothing to miss."""
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["sean_ellis"] is False
    )


async def test_with_activity_from_twenty_days_ago_it_IS_asked(client, studio, owner):
    await _assistant_query(owner, studio["tenant"], days_ago=20)
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["sean_ellis"] is True
    )


async def test_with_activity_from_three_days_ago_not_yet(client, studio, owner):
    await _assistant_query(owner, studio["tenant"], days_ago=3)
    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["sean_ellis"] is False
    )


async def test_an_IMPORTED_flight_from_a_year_ago_does_not_count_as_use(client, studio, owner):
    """The logbook trap (#133), measured.

    `created_at` is read —when the row was written— and never `flown_on`. With
    the flight's date, a yesterday sign-up that imports its history would meet
    the criterion on day one and the question would land on them without their
    having used anything.
    """
    async with owner.begin() as c:
        aparato = (
            await c.execute(
                text(
                    "INSERT INTO equipment(id,tenant_id,category,model,status) "
                    "VALUES (uuidv7(), :t, 'AIRCRAFT', 'Mini 4 Pro', 'ACTIVE') RETURNING id"
                ),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
        await c.execute(
            text(
                "INSERT INTO flights(id,tenant_id,equipment_id,flown_on,created_at) "
                "VALUES (uuidv7(), :t, :e, current_date - 365, now())"
            ),
            {"t": studio["tenant"], "e": aparato},
        )

    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["sean_ellis"] is False
    )


async def test_a_flight_logged_twenty_days_ago_DOES_count(client, studio, owner):
    """The other branch of the union: the issue names the flights first."""
    async with owner.begin() as c:
        aparato = (
            await c.execute(
                text(
                    "INSERT INTO equipment(id,tenant_id,category,model,status) "
                    "VALUES (uuidv7(), :t, 'AIRCRAFT', 'Mini 4 Pro', 'ACTIVE') RETURNING id"
                ),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
        await c.execute(
            text(
                "INSERT INTO flights(id,tenant_id,equipment_id,flown_on,created_at) "
                "VALUES (uuidv7(), :t, :e, current_date, now() - interval '20 days')"
            ),
            {"t": studio["tenant"], "e": aparato},
        )

    assert (
        client.get("/v1/preguntas", headers=_as(studio["token_ana"])).json()["sean_ellis"] is True
    )


async def test_whoever_joined_two_days_ago_is_not_asked_about_a_veteran_studio(
    client, studio, owner
):
    """The criterion's second floor, and why it is not «desde el alta».

    The studio has twenty days of real use, but Bruno has just joined: he has
    nothing to miss yet. Bruno's account may be a year old — what is measured is
    since when he is part of this.
    """
    await _assistant_query(owner, studio["tenant"], days_ago=20)
    async with owner.begin() as c:
        await c.execute(
            text(
                'UPDATE "member" SET "createdAt" = now() - interval \'2 days\' WHERE "userId" = :u'
            ),
            {"u": studio["bruno"]},
        )

    responses = client.get("/v1/preguntas", headers=_as(studio["token_bruno"])).json()
    assert responses["sean_ellis"] is False
    # And the other one still stands: they are two independent questions.
    assert responses["fundadores"] is True


# --- The frontier is in the DATABASE, not in the `WHERE` -----------------------


async def test_with_no_author_context_nothing_is_seen_and_nothing_is_written(
    app_engine, studio, client
):
    """What demonstrates that the frontier is set by RLS and not by the query.

    With the application role and without `app.user_id`, `app_current_user()` is
    NULL, `NULL = NULL` is NULL and no row matches: zero on reading and refusal
    on writing. It fails closed, which is what is wanted in a table where people
    say what they think about the price.
    """
    client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro"},
    )

    async with app_engine.connect() as conn:
        visible_ones = (await conn.execute(text("SELECT count(*) FROM user_survey"))).scalar_one()
        assert visible_ones == 0, "rows show up with no author context: the policy is not binding"

        with pytest.raises(ProgrammingError, match="row-level security"):
            await conn.execute(
                text("INSERT INTO user_survey(user_id,question,answer) VALUES (:u, :q, 'caro')"),
                {"u": studio["ana"], "q": FUNDADORES},
            )
        await conn.rollback()


async def test_a_colleague_from_the_same_studio_does_not_read_what_you_answered(
    app_engine, studio, client
):
    """The whole reason why this is not tenant data.

    With the key on the tenant, this query —the same one the API makes— would
    return to Bruno what Ana thinks about the price.
    """
    client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro", "comment": "lo que Ana no le diría a su jefe"},
    )

    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["bruno"]}
        )
        rows = (await conn.execute(text("SELECT count(*) FROM user_survey"))).scalar_one()
        assert rows == 0

        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["ana"]})
        propias = (await conn.execute(text("SELECT answer FROM user_survey"))).scalars().all()
        assert propias == ["caro"]
        await conn.rollback()


async def test_the_application_role_cannot_rewrite_an_answer(app_engine, studio, client):
    """«La primera vale» does not depend on the `ON CONFLICT`: the database will
    not allow it either.

    With no `UPDATE` and no `DELETE` (0084's explicit REVOKE, because 0026 hands
    them out to every new table), an opinion cannot be edited afterwards, not
    even through a new write path.
    """
    client.post(
        f"/v1/preguntas/{FUNDADORES}",
        headers=_as(studio["token_ana"]),
        json={"answer": "caro"},
    )

    async with app_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["ana"]})
        with pytest.raises(ProgrammingError, match="permission denied"):
            await conn.execute(text("UPDATE user_survey SET answer = 'pensandolo'"))
        await conn.rollback()

        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["ana"]})
        with pytest.raises(ProgrammingError, match="permission denied"):
            await conn.execute(text("DELETE FROM user_survey"))
        await conn.rollback()
