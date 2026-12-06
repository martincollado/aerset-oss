# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rating a spot moves its average, and the voter is not the one who writes it.

Issue **#227**. `rate_spot` used to run `UPDATE spots SET rating_avg,
rating_count` under the VOTER's session. `spots_edicion` (0029) is
`created_by = app_current_user()` and the voter is never the author — rating your
own spot is refused a few lines earlier — so the statement matched no row, raised
nothing, and the endpoint answered **204**. Tenth instance of the pattern this
repository documents: an operation the `GRANT` allows and RLS denies answers zero
instead of failing.

Four things make this file measure that, and without any of the four it would
measure something else:

  1. **The `aerset_app` role for the reproduction.** The owner is a superuser
     on a laptop and skips RLS entirely, so the `UPDATE 0` is simply not visible
     to it. What the product runs as is what has to run here.
  2. **A CLONE of the definer under a `NOSUPERUSER NOBYPASSRLS` owner.** A
     `SECURITY DEFINER` switches to its own owner whoever calls it, so calling
     the real one from a probe still measures the local superuser. The clone
     comes out of `pg_get_functiondef()` — never a body transcribed by hand.
  3. **A control clone with the switch REMOVED, which has to fail.** A probe that
     cannot go red proves nothing: if the control ever starts writing the row,
     this file has stopped reproducing the trap and says so.
  4. **Two people of the SAME studio through the ASGI stack.** Here `tenant_id`
     does not exist — the border is the author — so a cross-tenant test would
     pass without noticing anything.

With no database in front it skips. It never passes in silence.
"""

from __future__ import annotations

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
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

#: Lives as long as the test and only listens on the development database.
PROBE_PASSWORD = "probe"

FUNCTION = "app_refresh_spot_rating"

#: The line migration 0088 puts in and that the control clone removes. It is
#: looked up by its text because that is what needs watching: if somebody
#: rewrites the switch another way, the control stops being built and this file
#: says so instead of going quietly green.
SWITCH_LINE = "PERFORM set_config('app.platform', 'on', true);"

#: The statement the route used to run, verbatim in shape. It is kept here — and
#: only here — because what has to stay pinned is the MECHANISM: this is what any
#: future «just update the row» would do, and it has to keep taking zero rows.
VOTERS_UPDATE = """
UPDATE spots SET
    rating_avg = sub.avg,
    rating_count = sub.count
FROM (
    SELECT AVG(rating)::numeric(3,2) AS avg, COUNT(*) AS count
    FROM spot_ratings WHERE spot_id = :s
) sub
WHERE id = :s
"""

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
async def app_role(owner):
    """The role the API connects as: `NOSUPERUSER NOBYPASSRLS`, subject to every
    policy."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"rol de aplicación no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def clones(owner):
    """The faithful copy and the control, both owned by an ordinary role.

    Role attributes are not inherited through `GRANT`, but privileges and policy
    targeting are — which is exactly what it takes for `spots` to behave the way
    it does in stg and in pro.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"rls_rating_{mark}"
    faithful = f"clone_{mark}_{FUNCTION}"
    control = f"clone_{mark}_no_switch_{FUNCTION}"

    async with owner.begin() as conn:
        holder = (await conn.execute(text("SELECT current_user"))).scalar_one()
        # Inline and not as a parameter: `CREATE ROLE` is a utility statement and
        # PostgreSQL takes no `$1` there. This file generates the name.
        await conn.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{holder}" TO "{role}"'))

        definition, signature = (
            await conn.execute(
                text(
                    "SELECT pg_get_functiondef(p.oid), "
                    "pg_get_function_identity_arguments(p.oid) "
                    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.proname = :n"
                ),
                {"n": FUNCTION},
            )
        ).one()

        assert SWITCH_LINE in definition, (
            "the deployed function does not turn `app.platform` on: it runs as "
            "the owner under FORCE and its UPDATE takes zero rows with no error "
            "at all (issue #227, migration 0088)"
        )
        # The table has to be named TEXTUALLY, or `test_definer_under_force.py`'s
        # sweep cannot see this function at all — its own docstring says so.
        assert "public.spots" in definition

        types = ", ".join(a.split()[-1] for a in signature.split(", ")) if signature else ""
        for name, body in (
            (faithful, definition),
            (control, definition.replace(SWITCH_LINE, "")),
        ):
            # The header only: `count=1`, so nothing in the body is touched.
            await conn.execute(
                text(body.replace(f"FUNCTION public.{FUNCTION}(", f"FUNCTION public.{name}(", 1))
            )
            await conn.execute(text(f'ALTER FUNCTION public.{name}({types}) OWNER TO "{role}"'))

    yield {"faithful": faithful, "control": control, "role": role}

    async with owner.begin() as conn:
        for name in (faithful, control):
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{name}(uuid)"))
        await conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


@pytest_asyncio.fixture
async def studio(owner):
    """One studio, two people, and a spot of Ana's that Bruno is going to rate.

    Bruno being a `member` of Ana's tenant is the point: any border based on
    `tenant_id` would let his `UPDATE` through, and the one there is looks at the
    author.
    """
    mark = uuid.uuid4().hex[:10]
    made = {
        "tenant": f"rate-{mark}",
        "ana": f"rate-ana-{mark}",
        "bruno": f"rate-bruno-{mark}",
        "token_ana": f"tk-rate-ana-{mark}",
        "token_bruno": f"tk-rate-bruno-{mark}",
        "slug": f"mirador-rate-{mark}",
    }

    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": made["tenant"]},
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"),
            {"t": made["tenant"]},
        )
        for who, role, token in (
            (made["ana"], "owner", made["token_ana"]),
            (made["bruno"], "member", made["token_bruno"]),
        ):
            await conn.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
                {"u": who, "n": who.split("-")[1].capitalize(), "e": f"{who}@ejemplo.test"},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role) '
                    "VALUES (:id,:org,:u,:r)"
                ),
                {"id": f"m-{who}", "org": made["tenant"], "u": who, "r": role},
            )
            await conn.execute(
                text(
                    'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
                ),
                {"id": f"s-{who}", "tk": token, "u": who, "org": made["tenant"]},
            )
            await conn.execute(
                text("INSERT INTO community_profile (user_id) VALUES (:u)"), {"u": who}
            )

        # `desconocido` on purpose: a stored permissive verdict needs its three
        # proofs since 0086, and none of that is what this file is about.
        spot = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                    "VALUES (:slug, 'Mirador de Ana', 43.44, -3.97, :u, 'published') "
                    "RETURNING id"
                ),
                {"slug": made["slug"], "u": made["ana"]},
            )
        ).scalar_one()
        made["spot"] = str(spot)

    yield made

    async with owner.begin() as conn:
        await conn.execute(text("DELETE FROM spots WHERE id = :s"), {"s": made["spot"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": made["tenant"]})
        await conn.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'),
            {"ids": [made["ana"], made["bruno"]]},
        )


@pytest.fixture
def client():
    """The real ASGI stack, without the development shortcut.

    `DEV_AUTH_BYPASS` would mint a principal for ONE person, and two are needed
    here: the identity has to come out of the `session` table.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"
    try:
        with TestClient(app) as made:
            yield made
    finally:
        get_settings.cache_clear()


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _aggregate(owner, spot_id: str) -> tuple:
    async with owner.begin() as conn:
        average, votes = (
            await conn.execute(
                text("SELECT rating_avg, rating_count FROM spots WHERE id = :s"), {"s": spot_id}
            )
        ).one()
    return (None if average is None else float(average)), votes


async def _votes(owner, spot_id: str) -> int:
    async with owner.begin() as conn:
        return (
            await conn.execute(
                text("SELECT count(*) FROM spot_ratings WHERE spot_id = :s"), {"s": spot_id}
            )
        ).scalar_one()


# --- The premise -------------------------------------------------------------


async def test_the_local_owner_is_a_superuser_and_that_is_why_the_clone_exists(owner):
    """The day the local database stops creating the owner as a superuser, the
    clones become redundant — and this test is what says so out loud."""
    async with owner.begin() as conn:
        assert (
            await conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))
        ).scalar_one() is True


async def test_the_clone_owner_is_not_a_superuser_and_does_not_bypass_rls(owner, clones):
    """If this fails, every clone assertion below is measuring the laptop."""
    async with owner.begin() as conn:
        attributes = (
            await conn.execute(
                text("SELECT (rolsuper, rolbypassrls)::text FROM pg_roles WHERE rolname = :r"),
                {"r": clones["role"]},
            )
        ).scalar_one()
    assert attributes == "(f,f)"


# --- The bug, reproduced against the database --------------------------------


async def test_the_voters_own_update_matches_no_row(owner, app_role, studio):
    """The measurement of the issue: the statement runs, takes zero rows and
    raises nothing.

    The `GRANT` is there — that is asserted below — so what says no is the
    policy, and a policy says no by matching nothing. With a 204 on top, the
    average of every spot in the product stayed exactly where it was created.
    """
    async with app_role.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["bruno"]}
        )
        await conn.execute(
            text(
                "INSERT INTO spot_ratings (spot_id, user_id, rating) VALUES (:s, :u, 4) "
                "ON CONFLICT (spot_id, user_id) DO UPDATE SET rating = EXCLUDED.rating"
            ),
            {"s": studio["spot"], "u": studio["bruno"]},
        )
        touched = (await conn.execute(text(VOTERS_UPDATE), {"s": studio["spot"]})).rowcount

    assert touched == 0, "the voter's UPDATE started matching: check spots_edicion"
    assert await _votes(owner, studio["spot"]) == 1
    assert await _aggregate(owner, studio["spot"]) == (None, 0), (
        "there is a vote in front and the aggregate is still empty: that is #227"
    )


async def test_the_application_role_DOES_hold_the_update_grant(owner):
    """The other half of the trap, and the reason it is silent: the privilege is
    granted, so PostgreSQL has nothing to complain about."""
    async with owner.begin() as conn:
        assert (
            await conn.execute(text("SELECT has_table_privilege('aerset_app','spots','UPDATE')"))
        ).scalar_one() is True


async def test_the_author_would_have_matched_their_own_row(owner, app_role, studio):
    """The control that names the cause. Same role, same statement, the AUTHOR in
    the context: one row. So it is `spots_edicion` and not a missing grant, not a
    typo in the `WHERE` and not the spot being absent."""
    async with app_role.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["ana"]})
        assert (await conn.execute(text(VOTERS_UPDATE), {"s": studio["spot"]})).rowcount == 1


# --- The definer, under an owner shaped like production's --------------------


async def test_the_definer_recomputes_ANOTHER_persons_spot(owner, app_role, studio, clones):
    """What the route calls now, measured where it matters.

    The clone runs as an ordinary role, so `FORCE` binds it exactly as it binds
    the deployed function in stg and in pro.
    """
    async with app_role.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["bruno"]}
        )
        await conn.execute(
            text("INSERT INTO spot_ratings (spot_id, user_id, rating) VALUES (:s, :u, 4)"),
            {"s": studio["spot"], "u": studio["bruno"]},
        )

    async with owner.begin() as conn:
        touched = (
            await conn.execute(
                text(f"SELECT public.{clones['faithful']}(:s)"), {"s": studio["spot"]}
            )
        ).scalar_one()

    assert touched == 1
    assert await _aggregate(owner, studio["spot"]) == (4.0, 1)


async def test_without_the_switch_it_writes_NOTHING(owner, app_role, studio, clones):
    """The probe that has to go red, and the whole reason the switch is in there.

    Same body with the `set_config` line removed: zero rows, no error, and the
    caller would have every reason to believe it worked.
    """
    async with app_role.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": studio["bruno"]}
        )
        await conn.execute(
            text("INSERT INTO spot_ratings (spot_id, user_id, rating) VALUES (:s, :u, 4)"),
            {"s": studio["spot"], "u": studio["bruno"]},
        )

    async with owner.begin() as conn:
        touched = (
            await conn.execute(
                text(f"SELECT public.{clones['control']}(:s)"), {"s": studio["spot"]}
            )
        ).scalar_one()

    assert touched == 0, (
        "the clone WITHOUT the switch no longer fails: this file has stopped "
        "reproducing the FORCE trap and its other assertions are worthless"
    )
    assert await _aggregate(owner, studio["spot"]) == (None, 0)


async def test_the_last_vote_leaving_puts_the_average_back_to_NULL(owner, clones, studio):
    """One statement covers both branches, which is what let `app_delete_account`
    drop its second `UPDATE`.

    An aggregate with no `GROUP BY` always returns one row, so with zero ratings
    `AVG` is `NULL` and `COUNT` is `0`. Getting this wrong would leave a spot
    showing for ever the average of a vote that no longer exists — point 2 of
    0039's header.
    """
    async with owner.begin() as conn:
        await conn.execute(
            text("INSERT INTO spot_ratings (spot_id, user_id, rating) VALUES (:s, :u, 5)"),
            {"s": studio["spot"], "u": studio["bruno"]},
        )
        await conn.execute(text(f"SELECT public.{clones['faithful']}(:s)"), {"s": studio["spot"]})
    assert await _aggregate(owner, studio["spot"]) == (5.0, 1)

    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM spot_ratings WHERE spot_id = :s"), {"s": studio["spot"]}
        )
        touched = (
            await conn.execute(
                text(f"SELECT public.{clones['faithful']}(:s)"), {"s": studio["spot"]}
            )
        ).scalar_one()

    assert touched == 1
    assert await _aggregate(owner, studio["spot"]) == (None, 0)


async def test_the_switch_is_left_as_it_was(owner, studio):
    """Turning it on and not off would leave the door open for the rest of the
    transaction, which in a request is the whole request."""
    async with owner.begin() as conn:
        await conn.execute(text(f"SELECT public.{FUNCTION}(:s)"), {"s": studio["spot"]})
        assert (await conn.execute(text("SELECT app_platform_read()"))).scalar_one() is False


async def test_execute_is_not_granted_to_PUBLIC(owner):
    """ADR-006's rule, which 0063 found unenforced on `app_tenant_by_domain`:
    PostgreSQL's default is to grant `EXECUTE` to everybody."""
    async with owner.begin() as conn:
        acl = (
            await conn.execute(
                text("SELECT coalesce(proacl::text, '') FROM pg_proc WHERE proname = :n"),
                {"n": FUNCTION},
            )
        ).scalar_one()
    assert acl, "with no explicit ACL, `EXECUTE` is granted to PUBLIC"
    # PUBLIC is the entry with an EMPTY grantee — `=X/aerset` — so the check is
    # per item and not a substring: `aerset_app=X/…` contains `=X/` and is
    # exactly the grant that has to be there.
    granted = [item for item in acl.strip("{}").split(",") if item]
    assert not [item for item in granted if item.startswith("=")], (
        f"`EXECUTE` granted to PUBLIC: {acl}"
    )
    assert any(item.startswith("aerset_app=X/") for item in granted), acl


# --- And the same thing through the front door -------------------------------


async def test_rating_someone_elses_spot_MOVES_the_average(client, studio, owner):
    """The issue, end to end, with a real session and the `aerset_app` role.

    Before 0088 this answered 204 all the same and the two columns stayed
    exactly where they were.
    """
    answer = client.post(
        f"/v1/spots/{studio['spot']}/rating",
        json={"rating": 4},
        headers=_as(studio["token_bruno"]),
    )
    assert answer.status_code == 204, answer.text
    assert await _aggregate(owner, studio["spot"]) == (4.0, 1)


async def test_rating_TWICE_does_not_duplicate_it(client, studio, owner):
    """Sending it again edits your own rating: one vote per person per spot
    (`uq_spot_ratings_una_por_persona`), and the aggregate is RECOMPUTED rather
    than incremented — an average adjusted by hand would drift to 3,5 here."""
    for score in (5, 2):
        answer = client.post(
            f"/v1/spots/{studio['spot']}/rating",
            json={"rating": score},
            headers=_as(studio["token_bruno"]),
        )
        assert answer.status_code == 204, answer.text

    assert await _votes(owner, studio["spot"]) == 1
    assert await _aggregate(owner, studio["spot"]) == (2.0, 1)


async def test_the_average_is_the_average_of_EVERYBODY(client, studio, owner):
    """Two voters, so the number is not just «whoever pressed last»."""
    mark = uuid.uuid4().hex[:10]
    third, token = f"rate-carla-{mark}", f"tk-rate-carla-{mark}"
    async with owner.begin() as conn:
        await conn.execute(
            text("INSERT INTO \"user\"(id,name,email) VALUES (:u,'Carla',:e)"),
            {"u": third, "e": f"{third}@ejemplo.test"},
        )
        await conn.execute(
            text(
                'INSERT INTO "member"(id,"organizationId","userId",role) '
                "VALUES (:id,:org,:u,'member')"
            ),
            {"id": f"m-{third}", "org": studio["tenant"], "u": third},
        )
        await conn.execute(
            text(
                'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                "VALUES (:id, now() + interval '1 day', :tk, :u, :org)"
            ),
            {"id": f"s-{third}", "tk": token, "u": third, "org": studio["tenant"]},
        )

    try:
        for who, score in ((studio["token_bruno"], 5), (token, 2)):
            assert (
                client.post(
                    f"/v1/spots/{studio['spot']}/rating",
                    json={"rating": score},
                    headers=_as(who),
                ).status_code
                == 204
            )
        assert await _aggregate(owner, studio["spot"]) == (3.5, 2)
    finally:
        async with owner.begin() as conn:
            await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": third})


async def test_the_author_still_cannot_rate_their_own_spot(client, studio, owner):
    """The rule that makes the voter never be the author, i.e. the reason the old
    `UPDATE` could never match. It is refused BEFORE anything is written."""
    answer = client.post(
        f"/v1/spots/{studio['spot']}/rating",
        json={"rating": 5},
        headers=_as(studio["token_ana"]),
    )
    assert answer.status_code == 409, answer.text
    assert await _votes(owner, studio["spot"]) == 0
    assert await _aggregate(owner, studio["spot"]) == (None, 0)
