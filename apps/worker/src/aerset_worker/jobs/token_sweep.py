# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mark as revoked the extension credentials nobody uses.

The rule lives in `aerset_domain.tokens` and the API applies it TOO when it
validates, so a token past its window no longer gets in even if this sweep has
not run yet. This exists for the other half: leaving it **marked**, so the
studio's list shows it as revoked instead of showing it alive and confusing
whoever is looking («¿por qué no funciona si aquí sale bien?»).

And it deletes the ones revoked more than `EXTENSION_TOKEN_PURGE_DAYS` ago. That
is a reversal of what used to be written here —«it does not delete the row, the
history is exactly what you want to look at»—: with the screen in front of you,
what piled up was a list of dead credentials that can neither be used nor
reactivated, and that only got in the way of seeing the live one. The reason
they are kept for a few days is in the domain constant.

**`extension_tokens` DOES have RLS since migration 0060, and this sweep still
works because the table was left at `ENABLE` without `FORCE` on purpose.** The
worker connects as the owner, and without `FORCE` the owner does not go through
the policy — which is exactly what is needed here: revoking for disuse is
crossing tenants by definition, and with `FORCE` these two statements would
touch zero rows without a single error, for ever. It is not fixed by setting a
context: there is no tenant to look at. `test_platform_cross_tenant.py` pins it,
with a NOSUPERUSER role like production's and not with the local owner, which is
a superuser and would pass just the same with `FORCE` on.

Even so what is revoked is counted and logged per tenant, because a silent sweep
that revokes nothing and one that never gets to look are too much alike in the
logs.
"""

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.tokens import (
    EXTENSION_TOKEN_IDLE_DAYS,
    EXTENSION_TOKEN_PURGE_DAYS,
    idle_cutoff_sql,
)

log = structlog.get_logger()


async def sweep_extension_tokens(factory: async_sessionmaker) -> dict[str, int]:
    """Revoke the ones nobody uses and delete the ones revoked a week ago.

    In this order and in separate transactions on purpose: what has just been
    revoked for disuse is NOT deleted in the same pass. It has to be visible as
    revoked on screen for at least the grace window, or the effect would be a
    credential disappearing without anybody getting to know why.
    """
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "UPDATE extension_tokens SET revoked_at = now(), updated_at = now() "
                    f"WHERE revoked_at IS NULL AND NOT ({idle_cutoff_sql()}) "
                    "RETURNING tenant_id, name, last_used_at"
                )
            )
        ).all()
        await session.commit()

    for tenant_id, name, last_used in rows:
        log.info(
            "extension_token_revoked_idle",
            tenant_id=str(tenant_id),
            name=name,
            last_used_at=last_used.isoformat() if last_used else None,
            idle_days=EXTENSION_TOKEN_IDLE_DAYS,
        )
    # Second pass: delete what was revoked a while ago. `revoked_at` is compared
    # against the database's clock and not against a Python one — the worker can
    # run in another zone and an hour of difference here would delete too much.
    async with factory() as session:
        deleted = (
            await session.execute(
                text(
                    "DELETE FROM extension_tokens "
                    "WHERE revoked_at IS NOT NULL "
                    f"AND revoked_at < now() - INTERVAL '{EXTENSION_TOKEN_PURGE_DAYS} days' "
                    "RETURNING tenant_id, name, revoked_at"
                )
            )
        ).all()
        await session.commit()

    for tenant_id, name, revocada in deleted:
        # At INFO and with the name: it is the only trace that will be left of
        # that credential having existed, so it has to be enough to answer «what
        # happened to the one called that?» once the row is gone.
        log.info(
            "extension_token_purged",
            tenant_id=str(tenant_id),
            name=name,
            revoked_at=revocada.isoformat() if revocada else None,
        )

    log.info(
        "extension_token_sweep_done",
        revoked=len(rows),
        purged=len(deleted),
        idle_days=EXTENSION_TOKEN_IDLE_DAYS,
        purge_days=EXTENSION_TOKEN_PURGE_DAYS,
    )
    return {"revoked": len(rows), "purged": len(deleted)}
