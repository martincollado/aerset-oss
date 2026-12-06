# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retire the platform assistant's transcript on its deadlines.

A deadline nothing executes is a promise and not a policy — this repository has
written that twice (#155, #216) and it is why this file exists rather than a
comment in the migration. The two numbers live in
`aerset_domain.agent_admin` with their argument and travel HERE as parameters:
baked into a statement, changing them there would stop changing anything.

## The two are not the same number, and the asymmetry is the decision

* A **conversation** goes at 90 days from its last message. It contains
  cross-tenant text — a question about the platform, answered with the panel's
  cross-tenant reads — so what a leaked backup holds should be a quarter and not
  a company's history.
* An **executed proposal** survives it, at 365 days from the execution. That row
  is the trace of WHO approved what, which is the half somebody comes back to
  when a tenant asks why they received an email. It outlives the chat that
  produced it on purpose.

Which means the order matters: **proposals first, sessions second**. The other way
round the CASCADE on `agent_admin_sessions` would take proposals that had not
reached their own deadline, and the count of what the narrow rule removed would be
a number about something else.

## Why a proposal that was never pressed goes with its conversation

It is not a receipt: nothing happened. Keeping it would be keeping a draft the
model wrote about a tenant, with nobody having agreed to anything — the worst of
the two halves. So `executed_at IS NULL` falls with the session, through the
cascade, and only the pressed ones are kept on their own clock.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.agent_admin import PROPOSAL_KEPT_DAYS, SESSION_KEPT_DAYS

log = structlog.get_logger()


async def sweep_agent_admin(factory: async_sessionmaker) -> dict[str, int]:
    """Apply both deadlines and return the figures that explain them.

    One transaction, so the counts describe the same state of the tables: split in
    two, a turn written in between produces a report that does not add up with
    itself.
    """
    async with factory() as session:
        before = await session.execute(
            text(
                "SELECT (SELECT count(*) FROM agent_admin_sessions) AS sessions, "
                "       (SELECT count(*) FROM agent_admin_proposals) AS proposals, "
                "       (SELECT count(*) FROM agent_admin_proposals "
                "          WHERE executed_at IS NOT NULL) AS executed"
            )
        )
        sessions_before, proposals_before, executed_before = before.one()

        # Executed proposals on their OWN clock, and only those: an unexecuted one
        # is not a receipt and goes with its conversation.
        purged_proposals = (
            await session.execute(
                text(
                    "DELETE FROM agent_admin_proposals "
                    "WHERE executed_at IS NOT NULL "
                    "  AND executed_at < now() - make_interval(days => :days)"
                ),
                {"days": PROPOSAL_KEPT_DAYS},
            )
        ).rowcount

        # Then the conversations, which cascade to their messages and to whatever
        # proposals nobody pressed.
        purged_sessions = (
            await session.execute(
                text(
                    "DELETE FROM agent_admin_sessions "
                    "WHERE updated_at < now() - make_interval(days => :days)"
                ),
                {"days": SESSION_KEPT_DAYS},
            )
        ).rowcount
        await session.commit()

    figures = {
        "sessions": sessions_before,
        "proposals": proposals_before,
        "executed": executed_before,
        "purged_sessions": purged_sessions,
        "purged_proposals": purged_proposals,
    }
    # A zero must not be able to mean two things, which is the discipline
    # `rate_limit_sweep` and `user_notice_sweep` already carry: «there was nothing
    # due» and «there was something due and I removed none of it» look identical
    # from outside, and the second is the failure mode of a REVOKE that removed
    # nothing or of a deadline that stopped matching.
    overdue = await _overdue(factory)
    if overdue and not (purged_sessions or purged_proposals):
        log.error("agent_admin_sweep_sin_efecto", overdue=overdue, **figures)
    else:
        log.info("agent_admin_sweep", **figures)
    return figures


async def _overdue(factory: async_sessionmaker) -> int:
    """How many rows are past their deadline RIGHT NOW. Zero is the ordinary case."""
    async with factory() as session:
        row = await session.execute(
            text(
                "SELECT (SELECT count(*) FROM agent_admin_sessions "
                "          WHERE updated_at < now() - make_interval(days => :s)) "
                "     + (SELECT count(*) FROM agent_admin_proposals "
                "          WHERE executed_at IS NOT NULL "
                "            AND executed_at < now() - make_interval(days => :p))"
            ),
            {"s": SESSION_KEPT_DAYS, "p": PROPOSAL_KEPT_DAYS},
        )
        return int(row.scalar() or 0)
