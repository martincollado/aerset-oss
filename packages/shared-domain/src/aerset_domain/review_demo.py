# SPDX-License-Identifier: AGPL-3.0-or-later
"""The App Review demo link: mint, list and revoke it (migration 0148).

The demo link is an `aex_` credential that App Review's reviewers redeem without
spending it: each redemption mints a family of its own for that phone
(`born_from` = the demo), and revoking the demo revokes every family born from it
(the trigger of 0148). See CLAUDE.md, «El enlace de App Review se canjea sin
gastarse».

## Two callers, one implementation

The operator's script (`aerset_api.scripts.review_demo`, which writes the link
to a 0600 file) and the back office (`/app-review`, which shows it ONCE on the
screen that minted it). Both run as the OWNER role — the only role that can write
`review_demo`, because 0148 took `INSERT`/`UPDATE` on that column away from
`aerset_app` — and both go through these functions, so the two cannot mint two
different shapes of link or revoke by two different rules.

## The plaintext exists once

`mint_review_demo` returns the link and stores only its hash
(`tokens.hash_token`). Nothing here logs it, and `list_review_demos` cannot return
it because nothing stores it: what a list shows is the row id, which opens
nothing. Whoever mints is responsible for the one place the link goes.

## `extension_tokens` is `ENABLE` and NOT `FORCE`

So the owner reads it directly, every studio's rows at once (CLAUDE.md, «`ENABLE`
and deliberately NOT `FORCE`»). That is what lets the panel list the demos of the
whole platform with a plain `SELECT` and no `app_platform_*` door.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.tokens import hash_token, new_review_link_token

#: The name the studio's list shows for the row. Written out so the demo is
#: recognisable next to the pilots' own credentials without reading a flag.
DEFAULT_NAME = "App Review (demo)"

#: The scheme the app declares first (`apps/mobile/app.json`) and the legacy shape
#: `apps/mobile/src/auth/deep-link.ts` still reads: `aerset://link?token=aex_…`.
LINK_SCHEME = "aerset://link"

#: The longest name the panel accepts for a demo row.
MAX_NAME = 120

#: The organisation `scripts/seed_review_studio.py` seeds as the demo studio
#: («Estudio Norte»), with a FIXED id so a second run changes nothing. Written here
#: so the panel can offer its members as the mint target; `test_review_demo_panel.py`
#: reads the seed script and fails if the two stop naming the same id.
REVIEW_STUDIO_ID = "review-estudio-norte"


class NotTheOwner(RuntimeError):
    """The session is not the table's owner, so it could not write `review_demo`."""


class NotAMember(ValueError):
    """The person is not a member of that studio, so the credential would never open."""


class NotADemo(ValueError):
    """The id names no demo row: this revokes demos and nothing else."""


@dataclass(frozen=True)
class Minted:
    token_id: uuid.UUID
    link: str


@dataclass(frozen=True)
class DemoRow:
    token_id: uuid.UUID
    name: str
    user_id: str
    revoked: bool
    live_families: int
    tenant_id: str = ""
    tenant_name: str | None = None
    user_email: str | None = None
    created_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    #: Every family ever born from the demo, revoked ones included.
    families: int = 0
    #: The most recent use of any family born from it: «a reviewer is on it».
    last_family_use: datetime | None = None


@dataclass(frozen=True)
class DemoTarget:
    """A member of a studio a demo could be minted for."""

    tenant_id: str
    tenant_name: str | None
    user_id: str
    user_email: str | None


async def review_demo_targets(session: AsyncSession) -> list[DemoTarget]:
    """Who the panel offers to mint for: the seeded review studio's members and
    the members already holding a demo — never the whole user list.

    `member` and `organization` carry no RLS (CLAUDE.md, #199), so the owner reads
    them directly.
    """
    rows = await session.execute(
        text(
            'SELECT DISTINCT m."organizationId" AS tenant_id, o.name AS tenant_name, '
            '       m."userId" AS user_id, u.email AS user_email '
            '  FROM "member" m '
            '  JOIN organization o ON o.id = m."organizationId" '
            '  LEFT JOIN "user" u ON u.id = m."userId" '
            ' WHERE m."organizationId" = :studio '
            "    OR EXISTS (SELECT 1 FROM extension_tokens d "
            '                WHERE d.review_demo AND d.tenant_id = m."organizationId" '
            '                  AND d.user_id = m."userId") '
            " ORDER BY tenant_id, user_id"
        ),
        {"studio": REVIEW_STUDIO_ID},
    )
    return [DemoTarget(**dict(r)) for r in rows.mappings()]


def review_link(token: str) -> str:
    """The legacy link shape, WITHOUT the row id.

    The phone only needs the id to unlink a LEGACY credential through
    `DELETE /v1/extension-tokens/{id}`, and for a demo that is the one path that
    must not work from a phone (`routes/extension.py::revoke_token`).
    """
    return f"{LINK_SCHEME}?{urlencode({'token': token})}"


async def assert_owner(session: AsyncSession) -> None:
    owns = (
        await session.execute(
            text(
                "SELECT r.rolsuper OR pg_get_userbyid(c.relowner) = current_user "
                "  FROM pg_class c JOIN pg_roles r ON r.rolname = current_user "
                " WHERE c.oid = 'public.extension_tokens'::regclass"
            )
        )
    ).scalar_one()
    if not owns:
        raise NotTheOwner(
            "This session is not the owner of extension_tokens: use ADMIN_DATABASE_URL "
            "(the owner role), never the application's DATABASE_URL."
        )


async def mint_review_demo(
    session: AsyncSession, *, tenant_id: str, user_id: str, name: str = DEFAULT_NAME
) -> Minted:
    """Insert a demo row for `user_id` in `tenant_id` and return its id and link.

    The caller commits. The person has to be a member of the studio: the bearer
    door (`auth.py::_resolve_extension_token`) joins `member`, so a credential
    minted for anybody else would be refused on its first use — better to say so
    here than in App Review's rejection.
    """
    await assert_owner(session)
    is_member = (
        await session.execute(
            text('SELECT 1 FROM "member" WHERE "organizationId" = :t AND "userId" = :u'),
            {"t": tenant_id, "u": user_id},
        )
    ).first()
    if is_member is None:
        raise NotAMember(f"{user_id!r} is not a member of the studio {tenant_id!r}.")

    # An `aex_` credential: the device-bearer door routes it by that prefix.
    token = new_review_link_token()
    token_id = (
        await session.execute(
            text(
                "INSERT INTO extension_tokens "
                "(tenant_id, user_id, token_hash, name, review_demo) "
                "VALUES (:t, :u, :h, :n, true) RETURNING id"
            ),
            {"t": tenant_id, "u": user_id, "h": hash_token(token), "n": name},
        )
    ).scalar_one()
    return Minted(token_id=token_id, link=review_link(token))


async def list_review_demos(
    session: AsyncSession, *, tenant_id: str | None = None
) -> list[DemoRow]:
    """The demo rows of one studio, or of the whole platform with `tenant_id=None`.

    Newest first, `id` as the tie-break (`created_at` is the transaction's
    `now()`). Never the token: nothing stores it.
    """
    await assert_owner(session)
    rows = await session.execute(
        text(
            "SELECT d.id, d.name, d.user_id, d.revoked_at IS NOT NULL AS revoked, "
            "       d.tenant_id, o.name AS tenant_name, u.email AS user_email, "
            "       d.created_at, d.last_used_at, d.revoked_at, "
            "       count(f.id) FILTER (WHERE f.revoked_at IS NULL) AS live, "
            "       count(f.id) AS families, max(f.last_used_at) AS last_family_use "
            "  FROM extension_tokens d "
            "  LEFT JOIN extension_tokens f ON f.born_from = d.id "
            "  LEFT JOIN organization o ON o.id = d.tenant_id "
            '  LEFT JOIN "user" u ON u.id = d.user_id '
            " WHERE d.review_demo AND (CAST(:t AS text) IS NULL OR d.tenant_id = :t) "
            " GROUP BY d.id, o.name, u.email "
            " ORDER BY d.created_at DESC, d.id DESC"
        ),
        {"t": tenant_id},
    )
    return [
        DemoRow(
            token_id=r.id,
            name=r.name,
            user_id=r.user_id,
            revoked=r.revoked,
            live_families=int(r.live),
            tenant_id=r.tenant_id,
            tenant_name=r.tenant_name,
            user_email=r.user_email,
            created_at=r.created_at,
            last_used_at=r.last_used_at,
            revoked_at=r.revoked_at,
            families=int(r.families),
            last_family_use=r.last_family_use,
        )
        for r in rows
    ]


async def revoke_review_demo(session: AsyncSession, *, token_id: uuid.UUID) -> tuple[bool, int]:
    """Revoke the demo; the trigger of 0148 takes its families along. The caller commits.

    Returns (whether the demo was live and is now revoked, how many families died
    with it). Refuses a row that is not a demo (`NotADemo`, a `ValueError`): this
    revokes demos and nothing else, and a typo in an id must not revoke a pilot's
    phone.
    """
    await assert_owner(session)
    is_demo = (
        await session.execute(
            text("SELECT review_demo FROM extension_tokens WHERE id = :i"), {"i": token_id}
        )
    ).scalar_one_or_none()
    if not is_demo:
        raise NotADemo(f"{token_id} is not a review demo credential.")
    live_before = (
        await session.execute(
            text(
                "SELECT count(*) FROM extension_tokens WHERE born_from = :i AND revoked_at IS NULL"
            ),
            {"i": token_id},
        )
    ).scalar_one()
    revoked = (
        await session.execute(
            text(
                "UPDATE extension_tokens SET revoked_at = now(), updated_at = now() "
                "WHERE id = :i AND revoked_at IS NULL RETURNING id"
            ),
            {"i": token_id},
        )
    ).first()
    return revoked is not None, live_before if revoked is not None else 0
