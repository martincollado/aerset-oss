# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete from the waiting list whatever there is no longer a right to keep.

Issue #155. A retention period written down with nothing enforcing it is a
promise, not a policy — and that is exactly the class of sentence this
repository does not allow itself. The three periods and their reasons live in
`aerset_domain.waitlist`; here they are only executed.

**The periods travel as PARAMETERS**, exactly like the extension tokens' window:
baked into the database function, changing them in the domain would stop
changing anything and nobody would notice, because the migration is already
applied.

## The unsubscribes do NOT enter

An address that asked not to receive mail is kept for ever, and that is what
makes the unsubscribe enforceable: without the row, anybody could write it into
the public form again and it would receive mail once more. The suppression list
is the table itself. Whoever asks for NOTHING to be left is dealt with from the
dashboard, by hand, with `app_platform_waitlist_forget()`.

## Why it goes through a function and not through a `DELETE`

`waitlist_signup` is `FORCE` and this worker connects as the owner role, so a
direct `DELETE` would touch **zero rows and raise no error at all** — the sweep
would say every night that there was nothing to delete while the table grows. It
is the same trap that has already bitten five times in this repository
(CLAUDE.md), and here the symptom would be the quietest of them all: a retention
policy that keeps none of what it promised and that nobody is going to go and
check.
"""

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.waitlist import (
    CONSERVACION_CONFIRMADOS_DIAS,
    CONSERVACION_SIN_CONFIRMAR_DIAS,
    CONSERVACION_TRAS_INVITAR_DIAS,
)

log = structlog.get_logger()


async def sweep_waitlist(factory: async_sessionmaker) -> dict[str, int]:
    """Apply the three periods. Returns how many rows went."""
    async with factory() as session:
        deleted = (
            await session.execute(
                text("SELECT app_platform_waitlist_purge(:sin, :conf, :inv)"),
                {
                    "sin": CONSERVACION_SIN_CONFIRMAR_DIAS,
                    "conf": CONSERVACION_CONFIRMADOS_DIAS,
                    "inv": CONSERVACION_TRAS_INVITAR_DIAS,
                },
            )
        ).scalar_one()
        await session.commit()

    # No address in the line: they are personal data of people who are not
    # customers, and the log store has retention. What needs to be known is how
    # many and under which periods, which is what answers «is this running?».
    log.info(
        "waitlist_sweep_done",
        purged=deleted,
        sin_confirmar_dias=CONSERVACION_SIN_CONFIRMAR_DIAS,
        confirmados_dias=CONSERVACION_CONFIRMADOS_DIAS,
        tras_invitar_dias=CONSERVACION_TRAS_INVITAR_DIAS,
    )
    return {"purged": deleted}
