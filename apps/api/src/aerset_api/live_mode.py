# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is «Rodando» switched on for THIS account? (issue #341, migration 0149)

One question, three readers: `/v1/me` (so the web knows whether to offer the live
view), the live routes (403 `live.not_enabled` without it) and the traffic layer
(which carries its alerts only for an account that has it).

The switch is a row of `user_features`, written by the panel as the owner. The app
role reads it under the person's OWN `app.user_id` — the RLS policy of 0149 answers
one row, theirs — so this binds that context first. A missing row, and a forgotten
context, both read as OFF: an experimental view fails closed.

**Not cached**: it is one primary-key read, and a switch the panel turns OFF has to
close the door on the next request, not five minutes later (the principal cache's
window, which #184 already names for a membership).
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.auth import Principal
from aerset_api.community.context import set_user_context
from aerset_api.refusals import LiveModeNotEnabled
from aerset_domain.messages import refusal
from aerset_domain.user_features import LIVE_MODE


async def has_live_mode(session: AsyncSession, user_id: str) -> bool:
    await set_user_context(session, user_id)
    found = (
        await session.execute(
            text("SELECT 1 FROM user_features WHERE user_id = :user AND feature = :feature"),
            {"user": user_id, "feature": LIVE_MODE},
        )
    ).first()
    return found is not None


async def require_live_mode(session: AsyncSession, principal: Principal) -> None:
    """403 `live.not_enabled` unless the panel switched «Rodando» on for this person."""
    if not await has_live_mode(session, principal.user_id):
        raise LiveModeNotEnabled(
            refusal("live.not_enabled", principal.locale), code="live.not_enabled"
        )
