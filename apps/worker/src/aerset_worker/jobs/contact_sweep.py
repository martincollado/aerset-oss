# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete from the contact inbox whatever there is no longer a right to keep.

Issue #216. A retention period written down with nothing enforcing it is a
promise, not a policy — the rule #155 left written and the one that governs here
again. The three periods and their reasons live in `aerset_domain.contacto`;
here they are only executed.

**The periods travel as PARAMETERS**, exactly as in the waiting list's sweep:
baked into the database function, changing them in the domain would stop
changing anything and nobody would notice, because the migration is already
applied.

## There is NO suppression list here, the other way round from the waiting list

`waitlist_sweep` leaves the unsubscribes out on purpose: without that row, the
address could receive mail again. Here there is no unsubscribe to honour —the
summary mail is transactional and fires once, and the reply answers what that
person wrote— so **the three branches cover the three states and no row is left
immortal**. A state with no branch would be a message kept for ever, which is
the opposite of a retention policy.

## Why it goes through a function and not through a `DELETE`

`contact_message` is `FORCE` and this worker connects as the owner role, so a
direct `DELETE` would touch **zero rows and raise no error at all** — the sweep
would say every night that there was nothing to delete while the table grows
with the messages and the addresses of people who are not customers. It is the
trap `CLAUDE.md` has documented eight times over, and here the symptom would be
one of the quietest of all: a published privacy policy that is not honoured.

## A zero cannot mean two things

It is `rate_limit_sweep`'s lesson (issue #206) applied where it matters most:
«I deleted 0 because nothing was due» and «I deleted 0 because the `DELETE`
cannot see the rows» look too much alike in a log. So **three** numbers are
counted in the same transaction —how many there are, how many are out of their
period and how many it took— and «there were due ones and I took zero» goes out
at ERROR.

The due count is computed with **the same condition** that deletes, written just
once (`_VENCIDAS`). Two copies of a period drift apart, and then the number that
denounces stops describing what the `DELETE` does.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.contacto import (
    CONSERVACION_CONTESTADOS_DIAS,
    CONSERVACION_SIN_VALIDAR_DIAS,
    CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS,
)

log = structlog.get_logger()

#: The condition for «this row can no longer be kept», written ONCE and used to
#: count. The one that DELETES lives in `app_platform_contact_purge` (migration
#: 0085) and is the same one; having both is what makes it possible to say
#: «there were N due and I took M» — without the count, a `DELETE` that sees
#: nothing closes green. The three periods enter both as parameters.
_VENCIDAS = """
    (validated_at IS NULL
         AND created_at < now() - make_interval(days => :sin_validar))
 OR (validated_at IS NOT NULL AND replied_at IS NULL
         AND validated_at < now() - make_interval(days => :sin_contestar))
 OR (replied_at IS NOT NULL
         AND replied_at < now() - make_interval(days => :contestados))
"""


async def sweep_contact(factory: async_sessionmaker) -> dict[str, int]:
    """Apply the three periods. Returns the three figures that explain them."""
    plazos = {
        "sin_validar": CONSERVACION_SIN_VALIDAR_DIAS,
        "sin_contestar": CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS,
        "contestados": CONSERVACION_CONTESTADOS_DIAS,
    }
    async with factory() as session:
        # All in ONE transaction so the three numbers describe the same state of
        # the table: counting them apart lets a new message arrive in between and
        # produces a report that does not add up with itself.
        #
        # The count enters through the platform function, not through the table:
        # it is `FORCE` and this process is the owner, so a `FROM
        # contact_message` would return zero and the sweep would clear itself.
        before = (
            await session.execute(
                text(
                    "SELECT count(*) AS total, "
                    f"count(*) FILTER (WHERE {_VENCIDAS}) AS vencidas "
                    "FROM app_platform_contact_messages()"
                ),
                plazos,
            )
        ).one()

        deleted = (
            await session.execute(
                text(
                    "SELECT app_platform_contact_purge(:sin_validar, :sin_contestar, :contestados)"
                ),
                plazos,
            )
        ).scalar_one()
        await session.commit()

    result = {
        "total": int(before.total),
        "vencidas": int(before.vencidas),
        "borradas": int(deleted),
    }

    if result["vencidas"] and not result["borradas"]:
        log.error(
            "contact_sweep_sin_efecto",
            note="había mensajes fuera de plazo y la purga no se llevó ninguno",
            **result,
            **plazos,
        )
    else:
        # No address and no message in the line: they are personal data of
        # people who are not customers and the log store has retention. What
        # needs to be known is how many, and under which periods.
        log.info("contact_sweep_done", **result, **plazos)

    return result
