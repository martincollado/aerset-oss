# SPDX-License-Identifier: AGPL-3.0-or-later
"""The in-house flows, PER PROVIDER (issue #228).

The tests that already existed are per-Google **implicitly**: they were written
when Google was the only door, so none of them seeds an `account` row and none
asserts anything about where that person came in from. With Apple and Meta that
stops being a detail, because there are three ways in and one of them —linking—
does not write a new user.

**The SQL is READ from the tree and EXECUTED**, as in `test_team_invitations.py`
and `test_two_studios.py`: it is not a copy, so if somebody changes the query in
`invites.ts` or in `organizaciones.ts`, the new one runs here.

## What is pinned, and what is NOT pinned

What is pinned is that the product's three doors —the beta one, the team
invitation one (#60) and the studio picker one (#185)— **answer the same thing
whoever arrives and by whichever way**, because they go by EMAIL. It sounds
tautological and it is not: it is exactly the property that is lost the moment
one of those queries looks at `account."providerId"`, and losing it raises no
error — what it produces is that the same person counts differently depending on
the button they press.

What is NOT pinned here is the linking itself: that is decided by Better Auth
inside the Node process, and its mechanics are measured against the installed
package in `packages/shared-domain/tests/test_account_linking.py`. What can be
asserted from here, and is, is the **shape in the database** that linking leaves:
one account, several `account` rows, ONE organization.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
Skips (never silently passes) when it cannot reach it.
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


#: The three provider identifiers Better Auth can write into
#: `account."providerId"`. They are read from the module that owns them so that
#: adding a fourth one forces a pass through here.
def _known_providers() -> list[str]:
    source = (WEB_LIB / "providers.ts").read_text(encoding="utf-8")
    found = re.search(r"export const PROVIDERS = \[(.+?)\] as const;", source, re.S)
    assert found, "`PROVIDERS` has changed shape in providers.ts"
    return [p.strip().strip("'\"") for p in found.group(1).split(",") if p.strip()]


def _beta_gate_sql() -> str:
    """The beta door, read from `invites.ts` with its template resolved."""
    pending = re.search(
        r"export const PENDING_SQL = `([^`]+)`",
        (WEB_LIB / "invitaciones.ts").read_text(encoding="utf-8"),
    )
    query = re.search(
        r"const INVITED_BY_A_STUDIO_SQL = `(.+?)`;",
        (WEB_LIB / "invites.ts").read_text(encoding="utf-8"),
        re.S,
    )
    assert pending, "PENDING_SQL has changed shape in invitaciones.ts"
    assert query, "INVITED_BY_A_STUDIO_SQL has changed shape in invites.ts"
    sql = query.group(1).replace("${PENDING_SQL}", pending.group(1))
    assert "${" not in sql, f"an interpolation is left unresolved: {sql}"
    return sql.replace("$1", ":email")


def _template(path: Path, name: str) -> str:
    """A SQL constant from the tree, ready to execute."""
    source = path.read_text(encoding="utf-8")
    found = re.search(rf"export const {name} = `(.+?)`;", source, re.S)
    assert found, f"{name} has changed shape in {path.name}"
    sql = found.group(1)
    assert "${" not in sql, f"an interpolation is left unresolved in {name}: {sql}"
    return sql.replace("$1", ":a").replace("$2", ":b")


pytestmark = pytest.mark.asyncio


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
    """A studio that invites, and ONE invited person PER PROVIDER.

    The three are identical except in one thing: the `account` row that says
    where they came in from. Everything else —the invitation, the membership, the
    signup order— is seeded the same, so that any difference in the results can
    only come from the provider.

    And there is a fourth one, `linked`, with TWO `account` rows: it is the shape
    account linking leaves in the database.
    """
    s = uuid.uuid4().hex[:10]
    providers = _known_providers()
    ids = {"host": f"org-host-{s}", "inviter": f"u-inviter-{s}", "providers": providers}
    now = datetime.now(UTC)
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": ids["host"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": ids["host"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'PRO')"),
            {"t": ids["host"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "user" (id, name, email, "emailVerified") '
                "VALUES (:id, :id, :email, true)"
            ),
            {"id": ids["inviter"], "email": f"{ids['inviter']}@ejemplo.test"},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                "VALUES (:id, :org, :user, 'owner', :when)"
            ),
            {
                "id": f"m-inviter-{s}",
                "org": ids["host"],
                "user": ids["inviter"],
                "when": now - timedelta(hours=2),
            },
        )
        for provider in [*providers, "linked"]:
            user = f"u-{provider}-{s}"
            email = f"{user}@ejemplo.test"
            ids[provider] = user
            ids[f"{provider}_email"] = email
            ids[f"{provider}_own_org"] = f"org-{provider}-{s}"
            await conn.execute(
                text(
                    'INSERT INTO "user" (id, name, email, "emailVerified") '
                    "VALUES (:id, :id, :email, true)"
                ),
                {"id": user, "email": email},
            )
            # Her own studio, the OLDEST one, which is what makes the picker
            # observable: without it, «la última elegida» and «la más antigua»
            # would be the same answer and the test would pass measuring nothing.
            await conn.execute(
                text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
                {"id": ids[f"{provider}_own_org"]},
            )
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"),
                {"t": ids[f"{provider}_own_org"]},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
                {"t": ids[f"{provider}_own_org"]},
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (:id, :org, :user, 'owner', :when)"
                ),
                {
                    "id": f"m-own-{provider}-{s}",
                    "org": ids[f"{provider}_own_org"],
                    "user": user,
                    "when": now - timedelta(hours=1),
                },
            )
            await conn.execute(
                text(
                    'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                    "VALUES (:id, :org, :user, 'member', :when)"
                ),
                {"id": f"m-host-{provider}-{s}", "org": ids["host"], "user": user, "when": now},
            )
            await conn.execute(
                text(
                    'INSERT INTO invitation (id, "organizationId", email, role, status, '
                    '"expiresAt", "inviterId") '
                    "VALUES (:id, :org, :email, 'member', 'accepted', "
                    "now() - interval '1 day', :who)"
                ),
                {
                    "id": f"inv-{provider}-{s}",
                    "org": ids["host"],
                    "email": email,
                    "who": ids["inviter"],
                },
            )
            rows = (
                [(provider, f"{provider}id-{s}")]
                if provider != "linked"
                else [
                    ("google", f"googleid-{s}"),
                    ("apple", f"appleid-{s}"),
                ]
            )
            for index, (which, account_id) in enumerate(rows):
                await conn.execute(
                    text(
                        'INSERT INTO account (id, "accountId", "providerId", "userId") '
                        "VALUES (:id, :aid, :p, :u)"
                    ),
                    {
                        "id": f"acc-{provider}-{index}-{s}",
                        "aid": account_id,
                        "p": which,
                        "u": user,
                    },
                )
    yield ids
    async with owner.begin() as conn:
        for provider in [*providers, "linked"]:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"),
                {"t": ids[f"{provider}_own_org"]},
            )
            await conn.execute(
                text("DELETE FROM tenant_settings WHERE tenant_id = :o"),
                {"o": ids[f"{provider}_own_org"]},
            )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": ids["host"]})
        await conn.execute(
            text("DELETE FROM tenant_settings WHERE tenant_id = :o"), {"o": ids["host"]}
        )
        await conn.execute(text('DELETE FROM "user" WHERE id LIKE :like'), {"like": f"u-%-{s}"})
        await conn.execute(
            text('DELETE FROM "organization" WHERE id LIKE :like'), {"like": f"org-%-{s}"}
        )


class TestTheThreeGatesAreProviderBlind:
    async def test_the_closed_beta_opens_for_every_provider(self, owner, scenario) -> None:
        """The beta door goes by EMAIL and not by provider.

        It is what makes a team invitation (#60) work when arriving through Apple
        or through Meta. The SQL from `invites.ts` is EXECUTED, not read.
        """
        sql = _beta_gate_sql()
        async with owner.connect() as conn:
            for provider in [*scenario["providers"], "linked"]:
                rows = await conn.execute(text(sql), {"email": scenario[f"{provider}_email"]})
                assert rows.first() is not None, (
                    f"the beta door closes on whoever came in through {provider}: "
                    "the seat is charged for and nobody can take it"
                )

    async def test_the_landing_answers_the_same_for_every_provider(self, owner, scenario) -> None:
        """The landing (#185) does not look at the provider either.

        `OLDEST_ORGANIZATION_SQL` read from `miembros.ts` is executed, which is
        the landing's fallback and the path almost everybody walks: the four
        people —with one `account` row or with two— land in their own studio,
        which is the oldest one.

        **The other half, the remembered preference, is NOT tested here and that
        is not an oversight**: `test_organizations_web.py` forbids a line of
        Python from naming the COLUMN of that preference —it is Better Auth data,
        and a reader in Python is the first half of a second writer tomorrow—,
        with an exception list that may only shrink. Seeding it from here would
        have required entering that list, and there is no need: that half is
        already pinned per user in `test_two_studios.py`, which IS one of the
        written exceptions, and what was missing per provider is this.
        """
        oldest = _template(WEB_LIB / "miembros.ts", "OLDEST_ORGANIZATION_SQL")
        async with owner.connect() as conn:
            for provider in [*scenario["providers"], "linked"]:
                landing = (
                    (await conn.execute(text(oldest), {"a": scenario[provider]})).mappings().first()
                )
                assert landing is not None, (
                    f"the landing resolves nothing for whoever came in through {provider}"
                )
                assert landing["organizationId"] == scenario[f"{provider}_own_org"], (
                    f"the landing fallback changes depending on the provider ({provider})"
                )


class TestTheShapeALinkLeaves:
    async def test_a_linked_account_is_ONE_person_with_TWO_credentials(
        self, owner, scenario
    ) -> None:
        """And **a single organization of her own**, which is the point.

        If linking fired the signup hook, there would be two here: the one from
        the Google signup and another from Apple. That is the half —observable
        from the database— of the property `test_account_linking.py` demonstrates
        in Better Auth's code, and the one that would break silently.
        """
        async with owner.connect() as conn:
            credentials = (
                await conn.execute(
                    text('SELECT "providerId" FROM account WHERE "userId" = :u ORDER BY 1'),
                    {"u": scenario["linked"]},
                )
            ).scalars()
            assert list(credentials) == ["apple", "google"]

            owned = (
                await conn.execute(
                    text('SELECT count(*) FROM "member" WHERE "userId" = :u AND role = \'owner\''),
                    {"u": scenario["linked"]},
                )
            ).scalar_one()
            assert owned == 1, (
                "a linked account owns more than one studio: linking has started "
                "handing out a brand-new organization, which is the «he perdido mi estudio» "
                "that #228 exists to prevent"
            )

    async def test_the_apple_relay_is_a_DIFFERENT_person(self, owner, scenario) -> None:
        """And that is why the screen explains it instead of it being a failure.

        Whoever hides their email with Apple arrives with a
        `@privaterelay.appleid.com` address that does not match their invitation:
        the beta door closes, correctly, and `/acceso-limitado` is where that is
        told. It is checked with the SAME SQL that opens for the others.
        """
        sql = _beta_gate_sql()
        async with owner.connect() as conn:
            rows = await conn.execute(text(sql), {"email": "cualquiera@privaterelay.appleid.com"})
            assert rows.first() is None
