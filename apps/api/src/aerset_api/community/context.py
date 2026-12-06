# SPDX-License-Identifier: AGPL-3.0-or-later
"""Binding a transaction to a community member.

The tenant sibling is `auth.set_tenant_context`. This one exists because the
community tables key their RLS off `app.user_id`, not `app.tenant_id`: a spot
belongs to the person who walked to it, not to the organisation they happen to
be billing under.

**Clearing it matters as much as setting it.** Connections are pooled, so a
transaction that inherits `app.user_id` from whoever used the connection last
would show one person's drafts to another. `set_config(..., is_local => true)`
is the parameterizable form of SET LOCAL and resets when the transaction ends,
which is exactly the lifetime we want — but the public path has to set it
explicitly to empty rather than leave it alone, because "no session" is a real
state here and it must not mean "whatever was there before".
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def set_user_context(session: AsyncSession, user_id: str | None) -> None:
    """Bind this transaction to a member, or to nobody.

    `None` is the public map: the RLS policies are written so that an empty
    `app.user_id` sees published spots and nothing else.
    """
    await session.execute(
        text("SELECT set_config('app.user_id', :user_id, true)"),
        {"user_id": user_id or ""},
    )
