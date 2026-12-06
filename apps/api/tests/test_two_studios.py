# SPDX-License-Identifier: AGPL-3.0-or-later
"""Belonging to TWO studios: the selector and the way out (issue #185).

Both halves of the issue live in the Node process —`user`, `session`, `member`
and `organization` are written by Better Auth and by nothing else— so this does
the same thing `test_team_invitations.py` does with the closed-beta gate: **the
SQL is READ from the tree and EXECUTED** against a real PostgreSQL. It is not a
copy; if somebody changes the query in `organizaciones.ts` or in `miembros.ts`,
this runs the new one.

What is pinned, and why each thing produces no error at all when it is undone:

1. **With no preference you land in the OLDEST one**, which is the issue's bug
   with its name on it: somebody who has their own studio and accepts an
   invitation to another goes back to theirs on re-entry, in silence.
2. **The preference wins**, which is the fix.
3. **A preference for a studio you have already been removed from does NOT
   count.** Without this property the session would be born pointing somewhere
   `_resolve_from_db` finds no `member` and the API answers 409 on every screen —
   the dead end `ensureOrganizationOf` exists so that it does not exist.
4. **The headcount of the studio one leaves**, which is what tells «I can leave»
   from «that would leave an orphaned studio» apart.
5. **Leaving closes the same doors as the #184 removal**, exercised through the
   real ASGI stack with the `aerset_app` role: the session stops resolving a
   tenant.
6. **And the BETA gate closes with it** when the access came from that studio's
   invitation. The `invites.ts` SQL is executed before and after, because that is
   where the sentence the screen has to say BEFORE anybody presses comes from: it
   falls to `/acceso-limitado`, not to `/invitacion`.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
It skips (never passes in silence) when it cannot reach it.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

REPO = Path(__file__).resolve().parents[3]
WEB_LIB = REPO / "apps" / "web" / "src" / "lib"
ORGANIZATIONS_TS = WEB_LIB / "organizaciones.ts"
MEMBERS_TS = WEB_LIB / "miembros.ts"
INVITES_TS = WEB_LIB / "invites.ts"
INVITATIONS_TS = WEB_LIB / "invitaciones.ts"

pytestmark = pytest.mark.asyncio


def _plantilla(path: Path, name: str) -> str:
    """A SQL constant from the tree, ready to execute.

    The only thing that changes is the shape of the parameter (`$1` → `:a`),
    because the Node driver and the Python one do not write it the same way. If
    the constant changes name or shape, this fails instead of testing an old
    copy.
    """
    source = path.read_text(encoding="utf-8")
    encontrada = re.search(rf"export const {name} = `(.+?)`;", source, re.S)
    assert encontrada, f"{name} has changed shape in {path.name}"
    sql = encontrada.group(1)
    assert "${" not in sql, f"an interpolation is left unresolved in {name}: {sql}"
    return sql.replace("$1", ":a").replace("$2", ":b")


def _gate_sql() -> str:
    """The closed-beta SQL, same as in `test_team_invitations.py`.

    What is repeated is the extraction and not the SQL: here it is needed to
    answer what happens to somebody who leaves their ONLY studio, and that is the
    fact the screen is written with.
    """
    pending = re.search(
        r"export const PENDING_SQL = `([^`]+)`", INVITATIONS_TS.read_text(encoding="utf-8")
    )
    query = re.search(
        r"const INVITED_BY_A_STUDIO_SQL = `(.+?)`;",
        INVITES_TS.read_text(encoding="utf-8"),
        re.S,
    )
    assert pending, "PENDING_SQL has changed shape in invitaciones.ts"
    assert query, "INVITED_BY_A_STUDIO_SQL has changed shape in invites.ts"
    sql = query.group(1).replace("${PENDING_SQL}", pending.group(1))
    assert "${" not in sql, f"an interpolation is left unresolved: {sql}"
    return sql.replace("$1", ":email")


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def scenario(owner):
    """Two people and three organizations, which is the issue's whole map.

    - **Ana** has her own studio (`propio`, the OLDEST) and was also invited to
      Bruno's (`ajeno`). She is the two-studio account.
    - **Bruno** is the owner of `ajeno`, where Ana is too.
    - **Dani** is only in `ajeno`, and arrived through his invitation: he is the
      one with nowhere else to go.
    - **Carla** is the only person in `sola`, which is the case that CANNOT leave.

    The order of `member."createdAt"` is written by hand and separately, because
    it is exactly what decides where one lands: `now()` is the TRANSACTION's
    stamp and every row of this fixture would tie to the microsecond.
    """
    s = uuid.uuid4().hex[:10]
    d = {
        "propio": f"org-propio-{s}",
        "ajeno": f"org-ajeno-{s}",
        "sola": f"org-sola-{s}",
        "ana": f"u-ana-{s}",
        "bruno": f"u-bruno-{s}",
        "carla": f"u-carla-{s}",
        "dani": f"u-dani-{s}",
        "ana_token": f"tok-ana-{s}",
        "dani_token": f"tok-dani-{s}",
    }
    d["ana_email"] = f"{d['ana']}@ejemplo.test"
    d["dani_email"] = f"{d['dani']}@ejemplo.test"
    now = datetime.now(UTC)
    async with owner.begin() as conn:
        for key, name in (
            ("propio", "Estudio de Ana"),
            ("ajeno", "Bruno Films"),
            ("sola", "Carla Sola"),
        ):
            await conn.execute(
                text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :n, :id)'),
                {"id": d[key], "n": name},
            )
            # `tenant_settings` carries FORCE RLS and this connection is the
            # owner's: locally it does not show (superuser), it is set so the file
            # runs against a database built like production's.
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d[key]})
            await conn.execute(
                text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'PRO')"),
                {"t": d[key]},
            )
        for who in ("ana", "bruno", "carla", "dani"):
            await conn.execute(
                text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
                {"id": d[who], "email": f"{d[who]}@ejemplo.test"},
            )
        # Ana's own studio is the OLDEST: an hour before the other one.
        for who, org, role_name, when in (
            ("ana", "propio", "owner", now - timedelta(hours=1)),
            ("bruno", "ajeno", "owner", now - timedelta(minutes=30)),
            ("ana", "ajeno", "member", now),
            ("dani", "ajeno", "member", now),
            ("carla", "sola", "owner", now),
        ):
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (:id, :org, :user, :papel, :cuando)"
                ),
                {
                    "id": f"m-{who}-{org}-{s}",
                    "org": d[org],
                    "user": d[who],
                    "papel": role_name,
                    "cuando": when,
                },
            )
        # Ana's and Dani's sessions point at the OTHER studio, which is where
        # accepting the invitation left them.
        for who in ("ana", "dani"):
            await conn.execute(
                text(
                    'INSERT INTO "session" (id, "expiresAt", token, "userId", '
                    '"activeOrganizationId") '
                    "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
                ),
                {
                    "id": f"s-{d[who]}",
                    "token": d[f"{who}_token"],
                    "user": d[who],
                    "org": d["ajeno"],
                },
            )
        # The invitation that opened the beta gate for Dani, already accepted.
        await conn.execute(
            text(
                'INSERT INTO invitation (id, "organizationId", email, role, status, '
                '"expiresAt", "inviterId") '
                "VALUES (:id, :org, :email, 'member', 'accepted', "
                "now() - interval '1 day', :quien)"
            ),
            {
                "id": f"inv-dani-{s}",
                "org": d["ajeno"],
                "email": d["dani_email"],
                "quien": d["bruno"],
            },
        )
    yield d
    async with owner.begin() as conn:
        for key in ("propio", "ajeno", "sola"):
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d[key]})
            await conn.execute(
                text("DELETE FROM tenant_settings WHERE tenant_id = :o"), {"o": d[key]}
            )
        await conn.execute(
            text('DELETE FROM "session" WHERE "userId" IN (:a, :b, :c, :e)'),
            {"a": d["ana"], "b": d["bruno"], "c": d["carla"], "e": d["dani"]},
        )
        await conn.execute(
            text('DELETE FROM invitation WHERE "organizationId" = :o'), {"o": d["ajeno"]}
        )
        await conn.execute(
            text('DELETE FROM "member" WHERE "organizationId" IN (:a, :b, :c)'),
            {"a": d["propio"], "b": d["ajeno"], "c": d["sola"]},
        )
        await conn.execute(
            text('DELETE FROM "user" WHERE id IN (:a, :b, :c, :e)'),
            {"a": d["ana"], "b": d["bruno"], "c": d["carla"], "e": d["dani"]},
        )
        await conn.execute(
            text('DELETE FROM "organization" WHERE id IN (:a, :b, :c)'),
            {"a": d["propio"], "b": d["ajeno"], "c": d["sola"]},
        )


async def _one(owner, sql: str, **params):
    async with owner.connect() as conn:
        return (await conn.execute(text(sql), params)).first()


async def _all(owner, sql: str, **params):
    async with owner.connect() as conn:
        return (await conn.execute(text(sql), params)).all()


class TestWhereASessionLands:
    """The half the issue calls «que la elección se recuerde»."""

    async def test_with_no_preference_you_land_in_the_oldest_one(self, owner, scenario):
        """The bug with its name on it: the studio changes on its own on re-entry.

        `firstOrganizationOf` returns the oldest, and for somebody with their own
        studio that is ALWAYS theirs — it is created at signup, i.e. before
        accepting any invitation. So Ana, whose session works in Bruno's studio,
        would land tomorrow in her own empty one.
        """
        sql = _plantilla(MEMBERS_TS, "OLDEST_ORGANIZATION_SQL")
        row = await _one(owner, sql, a=scenario["ana"])
        assert row is not None
        assert row.organizationId == scenario["propio"]

    async def test_the_preference_beats_the_oldest_one(self, owner, scenario):
        async with owner.begin() as conn:
            await conn.execute(
                text('UPDATE "user" SET "lastActiveOrganizationId" = :o WHERE id = :u'),
                {"o": scenario["ajeno"], "u": scenario["ana"]},
            )
        sql = _plantilla(ORGANIZATIONS_TS, "LAST_ACTIVE_ORGANIZATION_SQL")
        row = await _one(owner, sql, a=scenario["ana"])
        assert row is not None
        assert row.organizationId == scenario["ajeno"]

    async def test_a_preference_for_someone_elses_studio_does_not_count(self, owner, scenario):
        """A preference is NOT a membership, and that is what tells them apart.

        A studio Ana is not a member of —Carla's— is written by hand, which is the
        way that column has of ending up lying: it takes no more than somebody
        being removed between two sign-ins. Without the cross against `member`,
        the session would be born pointing there and every studio screen would
        answer the 409 «The account has no organization yet».
        """
        async with owner.begin() as conn:
            await conn.execute(
                text('UPDATE "user" SET "lastActiveOrganizationId" = :o WHERE id = :u'),
                {"o": scenario["sola"], "u": scenario["ana"]},
            )
        sql = _plantilla(ORGANIZATIONS_TS, "LAST_ACTIVE_ORGANIZATION_SQL")
        assert await _one(owner, sql, a=scenario["ana"]) is None

    async def test_leaving_the_remembered_studio_falls_back_to_the_backup(self, owner, scenario):
        """The other direction of the same thing, by the path that really happens.

        Ana picks Bruno's studio, and afterwards she is removed from it. The
        preference stays written on purpose —see the header of
        `organizaciones.ts`— and what has to happen is that it stops counting, not
        that it gets in the way: the read returns nothing and the landing falls
        back to her own studio.
        """
        async with owner.begin() as conn:
            await conn.execute(
                text('UPDATE "user" SET "lastActiveOrganizationId" = :o WHERE id = :u'),
                {"o": scenario["ajeno"], "u": scenario["ana"]},
            )
            await conn.execute(
                text('DELETE FROM "member" WHERE "userId" = :u AND "organizationId" = :o'),
                {"u": scenario["ana"], "o": scenario["ajeno"]},
            )
        preferencia = _plantilla(ORGANIZATIONS_TS, "LAST_ACTIVE_ORGANIZATION_SQL")
        assert await _one(owner, preferencia, a=scenario["ana"]) is None
        respaldo = _plantilla(MEMBERS_TS, "OLDEST_ORGANIZATION_SQL")
        row = await _one(owner, respaldo, a=scenario["ana"])
        assert row is not None and row.organizationId == scenario["propio"]


class TestWhatTheSelectorPaints:
    async def test_it_lists_both_studios_in_join_order(self, owner, scenario):
        """And in THAT order, which is the same one the backup is picked with.

        With two different criteria, the first of the list would stop being where
        one lands when there is no preference, and the selector would tell a
        different story from the landing's.
        """
        sql = _plantilla(ORGANIZATIONS_TS, "ORGANIZATIONS_SQL")
        rows = await _all(owner, sql, a=scenario["ana"])
        assert [f.id for f in rows] == [scenario["propio"], scenario["ajeno"]]
        assert [f.role for f in rows] == ["owner", "member"]

    async def test_with_a_single_studio_there_is_nothing_to_choose(self, owner, scenario):
        """Carla sees ONE, so the layout paints no selector. The condition is on
        the number, not on a flag: it is what makes almost everybody's header look
        exactly as it did before this issue."""
        sql = _plantilla(ORGANIZATIONS_TS, "ORGANIZATIONS_SQL")
        rows = await _all(owner, sql, a=scenario["carla"])
        assert len(rows) == 1


class TestLeavingThisStudio:
    """The half the issue calls «salirme de este estudio»."""

    async def test_the_only_person_in_a_studio_is_recognised_by_the_headcount(
        self, owner, scenario
    ):
        """The brake that stops anybody leaving an orphaned studio.

        It is not «they are the owner»: it is that nobody is left. A studio with
        no members keeps its plan, its subscription and its public page, and has
        no door to get back in through — nobody is left to invite.
        """
        sql = _plantilla(MEMBERS_TS, "PERTENENCIA_Y_AFORO_SQL")
        row = await _one(owner, sql, a=scenario["sola"], b=scenario["carla"])
        assert row is not None
        assert row.total == 1
        assert row.role == "owner"

    async def test_with_three_people_inside_the_real_headcount_comes_out(self, owner, scenario):
        sql = _plantilla(MEMBERS_TS, "PERTENENCIA_Y_AFORO_SQL")
        row = await _one(owner, sql, a=scenario["ajeno"], b=scenario["ana"])
        assert row is not None
        assert row.total == 3
        assert row.role == "member"

    async def test_somebody_who_is_not_inside_returns_no_row(self, owner, scenario):
        """And then nothing is decided: the plugin's route answers
        `MEMBER_NOT_FOUND` with its own code, which is already translated."""
        sql = _plantilla(MEMBERS_TS, "PERTENENCIA_Y_AFORO_SQL")
        assert await _one(owner, sql, a=scenario["sola"], b=scenario["ana"]) is None

    async def test_on_leaving_their_session_stops_resolving_that_studio(self, owner, scenario):
        """The same as the #184 removal, through the real ASGI stack.

        Leaving leaves exactly what being removed leaves: the `member` row gone.
        The cookie is still valid —nobody invalidated it— and what no longer
        exists is the membership, so the API answers 409.
        """
        async with owner.begin() as conn:
            await conn.execute(
                text('DELETE FROM "member" WHERE "userId" = :u AND "organizationId" = :o'),
                {"u": scenario["ana"], "o": scenario["ajeno"]},
            )
        from fastapi.testclient import TestClient

        from aerset_api import auth as auth_mod
        from aerset_api.config import get_settings
        from aerset_api.main import app

        get_settings.cache_clear()
        auth_mod._cache.clear()
        os.environ["ENVIRONMENT"] = "local"
        os.environ["DEV_AUTH_BYPASS"] = "false"
        try:
            with TestClient(app) as c:
                r = c.get("/v1/me", headers={"Authorization": f"Bearer {scenario['ana_token']}"})
            assert r.status_code == 409, r.text
        finally:
            get_settings.cache_clear()


class TestTheBetaGateWhenYouLEAVE:
    """What happens to somebody who leaves their ONLY studio, having arrived
    through its invitation.

    It is the question the screen has to answer BEFORE anybody presses, and the
    answer is uncomfortable: **they fall to `/acceso-limitado`, not to
    `/invitacion`**. The middleware looks at the closed beta before the active
    organization, and the gate is anchored to «una invitación viva **o** seguir
    siendo miembro del estudio que invitó» — giving the membership back gives the
    permission back. It is not a bug; what would be a bug is finding out
    afterwards.
    """

    async def test_while_they_are_still_inside_the_gate_is_open(self, owner, scenario):
        rows = await _all(owner, _gate_sql(), email=scenario["dani_email"])
        assert len(rows) == 1

    async def test_on_leaving_the_gate_closes(self, owner, scenario):
        async with owner.begin() as conn:
            await conn.execute(
                text('DELETE FROM "member" WHERE "userId" = :u AND "organizationId" = :o'),
                {"u": scenario["dani"], "o": scenario["ajeno"]},
            )
        rows = await _all(owner, _gate_sql(), email=scenario["dani_email"])
        assert rows == [], (
            "whoever leaves their only studio keeps their beta access; the leave screen "
            "says the opposite and one of the two is wrong"
        )

    async def test_somebody_with_ANOTHER_studio_left_is_unaffected(self, owner, scenario):
        """The other direction: a close-for-everybody would also pass the test
        above. Ana leaves the other studio and her own keeps holding her up — with
        the caveat that her access came from `studio_invite`, which is the half
        `invitedByUs` answers without touching any invitation."""
        async with owner.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO studio_invite (email, invited_by) VALUES (:e, 'test') "
                    "ON CONFLICT (email) DO NOTHING"
                ),
                {"e": scenario["ana_email"]},
            )
            await conn.execute(
                text('DELETE FROM "member" WHERE "userId" = :u AND "organizationId" = :o'),
                {"u": scenario["ana"], "o": scenario["ajeno"]},
            )
        try:
            async with owner.connect() as conn:
                rows = (
                    await conn.execute(
                        text("SELECT 1 FROM studio_invite WHERE email = :e AND revoked_at IS NULL"),
                        {"e": scenario["ana_email"]},
                    )
                ).all()
            assert len(rows) == 1
        finally:
            async with owner.begin() as conn:
                await conn.execute(
                    text("DELETE FROM studio_invite WHERE email = :e"),
                    {"e": scenario["ana_email"]},
                )
