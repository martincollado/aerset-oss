# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quota reservations and the platform's daily budget (issue #543).

Until this module every monthly cap was read with a `SELECT count(*)` BEFORE the
paid call and written with an `INSERT` AFTER it: N requests in parallel all read
«9 of 10» and all went through. A reservation is a row in `quota_reservations`
taken under a per-(tenant, quota) advisory lock, in its OWN short transaction,
so it is visible to the next request the moment this one starts to spend — and
the lock is never held across the model call.

## Three rules that are not obvious

1. **It runs in its own session**, like `ratelimit.hit_limit`, and for the same
   two reasons: the request's transaction is rolled back on any exception (the
   reservation, and the 402 that refuses the next one, would go with it), and a
   `COMMIT` in the middle of the request would wipe the RLS context
   (`set_config(..., true)` is `SET LOCAL`). The tenant is bound again inside.
2. **`settle` runs on the REQUEST's session** and not on its own: the reservation
   flips to `settled` in the same transaction that writes the `usage_events` row
   that replaces it, so the quota is never counted twice nor zero times.
3. **A reservation is returned only when the call provably did not spend.** A
   turn that dies halfway (the client closing the stream, a crash) may already
   have cost money: `abandon` writes it down as an UNPRICED usage row and
   settles, so cutting the connection never gives the unit back. A pending
   reservation that nobody settles expires and stops counting (`expires_at`).

`payer` is `platform` or `byok`. A BYOK call (F2, #612) still takes a reservation
— that is what bounds the simultaneous turns — but it is not the platform's money,
so it never counts against the platform budget.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.errors import Coded, DomainError

log = structlog.get_logger()

PLATFORM = "platform"
BYOK = "byok"

#: How long a pending reservation counts when nobody settles or refunds it.
DEFAULT_TTL_S = 15 * 60


@dataclass(frozen=True)
class Reservation:
    id: uuid.UUID
    tenant_id: str
    quota: str
    units: int = 1


@dataclass(frozen=True)
class Outcome:
    """What `reserve` answered. `reservation` is `None` unless `status == "ok"`."""

    status: str  # "ok" | "cap" | "concurrency" (a spent/switched-off budget RAISES PlatformPaused)
    used: int
    reservation: Reservation | None = None


class PlatformPaused(Coded, DomainError):
    """503: the platform's AI spend is switched off or its daily budget is spent.

    A 503 and not a 402: there is nothing to buy, it is not the studio's plan.
    Carries the machine code the web renders its sentence from.
    """

    status_code = 503
    title = "AI temporarily unavailable"

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message, code=code)


_BUDGET_OUTCOMES = {
    "budget_off": "platform.ai_paused",
    "budget_spent": "platform.ai_budget_spent",
}


def _paused(code: str, locale: str) -> PlatformPaused:
    from aerset_domain.messages import refusal

    return PlatformPaused(
        refusal(code, locale),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
        code=code,
    )


def _factory(source: async_sessionmaker[AsyncSession] | AsyncSession):
    return (
        async_sessionmaker(source.bind, expire_on_commit=False)
        if isinstance(source, AsyncSession)
        else source
    )


async def _bind(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


def _month_start(when: datetime) -> datetime:
    return datetime(when.year, when.month, 1, tzinfo=UTC)


async def reserve(
    source: async_sessionmaker[AsyncSession] | AsyncSession,
    tenant_id: str,
    quota: str,
    *,
    weights: dict[str, int],
    cap: int | None,
    when: datetime,
    units: int = 1,
    ttl_s: int = DEFAULT_TTL_S,
    payer: str = PLATFORM,
    user_id: str | None = None,
    est_nanoeuros: int = 0,
    max_concurrent: int | None = None,
    locale: str = "es",
) -> Outcome:
    """Count and take the reservation atomically. See the module header.

    `weights` is what the cap COUNTS (`tenancy.QUOTA_WEIGHTS`): `usage_events` kind
    to weight. `cap=None` is unlimited and still reserves, so the budget and the
    concurrency cap see the call.
    """
    import json

    async with _factory(source)() as session:
        await _bind(session, tenant_id)
        row = (
            await session.execute(
                text(
                    "SELECT id, outcome, used FROM app_reserve_quota("
                    ":t, :q, CAST(:w AS jsonb), :u, :cap, :since, :ttl, :payer, :user, :est, :conc)"
                ),
                {
                    "t": tenant_id,
                    "q": quota,
                    "w": json.dumps(weights),
                    "u": units,
                    "cap": cap,
                    "since": _month_start(when),
                    "ttl": ttl_s,
                    "payer": payer,
                    "user": user_id,
                    "est": est_nanoeuros,
                    "conc": max_concurrent,
                },
            )
        ).one()
        await session.commit()
    if row.outcome in _BUDGET_OUTCOMES:
        # Decided INSIDE the reservation, under the global lock (migration 0170): the
        # cached `check_platform_budget` pre-check cannot stop a burst, this can.
        raise _paused(_BUDGET_OUTCOMES[row.outcome], locale)
    if row.outcome != "ok":
        return Outcome(row.outcome, int(row.used))
    return Outcome(
        "ok", int(row.used), Reservation(uuid.UUID(str(row.id)), tenant_id, quota, units)
    )


async def settle(session: AsyncSession, reservation: Reservation | None) -> None:
    """Flip it to `settled` on the REQUEST's session (module header, rule 2)."""
    if reservation is None:
        return
    await session.execute(text("SELECT app_settle_quota(:i)"), {"i": str(reservation.id)})


async def refund(
    source: async_sessionmaker[AsyncSession] | AsyncSession, reservation: Reservation | None
) -> None:
    """Give the unit back: the call provably did not spend. Idempotent."""
    if reservation is None:
        return
    try:
        async with _factory(source)() as session:
            await _bind(session, reservation.tenant_id)
            await session.execute(text("SELECT app_refund_quota(:i)"), {"i": str(reservation.id)})
            await session.commit()
    except Exception:  # pragma: no cover — the reservation expires by itself
        log.error("quota_refund_failed", quota=reservation.quota, exc_info=True)


async def abandon(
    source: async_sessionmaker[AsyncSession] | AsyncSession,
    reservation: Reservation | None,
    *,
    kind: str,
) -> None:
    """The call may have spent money and left no row: write one UNPRICED and settle.

    Shielded: it is called from `CancelledError` / `GeneratorExit` handlers, where a
    second cancellation would otherwise skip the very write that stops a client
    from getting free turns by closing the connection.
    """
    if reservation is None:
        return

    async def _do() -> None:
        try:
            async with _factory(source)() as session:
                await _bind(session, reservation.tenant_id)
                flipped = (
                    await session.execute(
                        text("SELECT app_settle_quota(:i)"), {"i": str(reservation.id)}
                    )
                ).scalar_one()
                if flipped:
                    for _ in range(reservation.units):
                        await session.execute(
                            text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, :k)"),
                            {"t": reservation.tenant_id, "k": kind},
                        )
                await session.commit()
        except Exception:  # pragma: no cover
            log.error("quota_abandon_failed", quota=reservation.quota, exc_info=True)

    await asyncio.shield(_do())


@asynccontextmanager
async def holding(source, reservation: Reservation | None, *, kind: str):
    """Guard a NON-streamed paid call: an error gives the unit back, a cancel keeps it.

    Any `Exception` means nothing was delivered to the reader, so `refund`; a
    `CancelledError` (the client left while the model was working) may have spent
    money and left no row, so `abandon`. A success is settled by the caller, in the
    transaction of its usage row, and a refund after that is a no-op.
    """
    try:
        yield
    except Exception:
        await refund(source, reservation)
        raise
    except BaseException:
        await abandon(source, reservation, kind=kind)
        raise


# --- The platform's budget ----------------------------------------------------

#: What one reservation is assumed to cost while it is in flight, in nano-euros per
#: unit, so a burst of parallel turns cannot overshoot the day by the size of the
#: burst. A ceiling-ish figure (an assistant turn is 0.0004-0.09 EUR measured); the
#: real cost replaces it when the turn is settled.
ESTIMATE_NANOEUROS_PER_UNIT = 50_000_000

_BUDGET_CACHE_S = 10.0
_budget_cache: tuple[float, tuple[bool, int, int]] | None = None


def forget_budget_cache() -> None:
    """For tests: the next check reads the database."""
    global _budget_cache
    _budget_cache = None


async def check_platform_budget(
    source: async_sessionmaker[AsyncSession] | AsyncSession, *, locale: str = "es"
) -> None:
    """Raise `PlatformPaused` when the platform's AI spend must stop. A CHEAP PRE-CHECK.

    It cannot stop a burst on its own (cached, read before reserving): doors that
    reserve get the authoritative decision inside `reserve` (migration 0170, global
    lock); this one is for doors that never reserve and to refuse early.

    **Fails OPEN when the budget cannot be read** (logged at ERROR): the budget
    guards an invoice, not data, and a database that does not answer takes the
    reservation down anyway. It is cached ten seconds per process, so the guard
    costs one query per ten seconds and not one per request: the day's figure
    only needs to be right to the euro, and in-flight reservations are already in
    it (`app_budget_state`).
    """
    global _budget_cache
    now = time.monotonic()
    state: tuple[bool, int, int] | None = None
    if _budget_cache is not None and now - _budget_cache[0] < _BUDGET_CACHE_S:
        state = _budget_cache[1]
    else:
        try:
            async with _factory(source)() as session:
                row = (
                    await session.execute(
                        text(
                            "SELECT enabled, daily_budget_nanoeuros, spent_nanoeuros "
                            "FROM app_budget_state()"
                        )
                    )
                ).one_or_none()
                await session.commit()
            if row is not None:
                state = (
                    bool(row.enabled),
                    int(row.daily_budget_nanoeuros),
                    int(row.spent_nanoeuros),
                )
                _budget_cache = (now, state)
        except Exception:
            log.error("platform_budget_unreadable", exc_info=True)
            return
    if state is None:
        log.error("platform_budget_missing")
        return
    enabled, budget, spent = state
    from aerset_domain.messages import refusal

    if not enabled:
        raise PlatformPaused(
            refusal("platform.ai_paused", locale),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            code="platform.ai_paused",
        )
    if spent >= budget:
        log.error("platform_budget_spent", spent_nanoeuros=spent, budget_nanoeuros=budget)
        raise PlatformPaused(
            refusal("platform.ai_budget_spent", locale),  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]
            code="platform.ai_budget_spent",
        )
