# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's rate traffic light (issue #88).

The NUMBERS are not here: they are in `aerset_domain.rate_limits`, with what
was measured to choose them and its date. Here is the MECHANICS, which has three
decisions that are not obvious and one of them is a bug that was nearly written.

## 1. The counter has to survive a `rollback`, and by default it does not

`deps.get_session` puts the whole request inside a transaction and does a
`rollback` on any exception. An `app_rate_hit` over THAT session is undone with
it, and that breaks the limiter in two ways at once:

- **What one most wants to count is exactly what would not be counted.** A loop
  hammering a route that answers 404 or 500 spends the day leaving no trace in
  the counter, because every error response takes its own increment with it.
- **And the 429 itself self-destructs**: on raising the exception, the
  transaction that contained the increment that caused it is undone, the counter
  goes back down and the next attempt starts from zero. The limit would never
  come into existence.

That is why every hit opens **its own session** from the same factory and commits
it on the spot. The price is measured and accepted: one more connection from the
pool for an instant per authenticated request, over a table of one row per bucket.

The alternative —committing the request's session before going on— was discarded
for something worse than the cost: `set_tenant_context` uses
`set_config(..., true)`, which is `SET LOCAL`, so **a `COMMIT` in the middle
wipes the RLS context**. The limiter would be tied to nobody reordering two lines
of `current_principal`, and the symptom of breaking it would be zero rows in
silence, which is the trap this repository has written down seven times.

## 2. If the counter cannot be read, IT IS LET THROUGH

Just like `/api/geocode` and like `routes/waitlist.py`, and for the same reason:
this traffic light protects an invoice and a licence, not data. Bringing down the
studio —or the forecast, which is the product's safety function— because the
database does not answer would be trading a money problem for a product one. It
is logged at ERROR (`rate_limit_inalcanzable`) so the blindness is not silent.

## 3. The 429 says what it is, and cannot be mistaken for a failure or a quota

A cap communicated as a fault reads as a broken product — the fourth time this
comes up in this repository, and the last one was the assistant's 402. So:

- **`Retry-After` with the REAL seconds** left of the window, not the whole
  window (that is why migration 0080 exists).
- **`X-RateLimit-Limit` and `X-RateLimit-Remaining` on EVERY response** of the
  authenticated surface, not only on the refusal: issue #88 asks to see the limit
  before exhausting it. Today the only client of this API is our own rendering,
  which does not forward them to the browser — so whoever really reads them is
  the log; they are written all the same because the day the API is published
  (see the webhook's `/services/api/core/` prefix) they are half of the contract.
- **A 429 is NOT a 402.** It carries no `upgradable`, it names no plan and it does
  not send anybody to `/precios`: there is nothing to buy, one has to wait. Mixing
  them would turn a thirty-second wait into a pricing page.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.errors import DomainError
from aerset_domain.rate_limits import Limit

log = structlog.get_logger()


class RateExceeded(DomainError):
    """429. One has to wait, there is nothing to buy.

    `title` and the message are worded by whoever raises it, because what is on
    the other side changes the treatment: interrupting somebody looking at a
    shoot's forecast is not the same as interrupting a script.
    """

    status_code = 429
    title = "Too many requests"

    def __init__(self, message: str, *, retry_after: int, limit: int) -> None:
        self.retry_after = retry_after
        self.limit = limit
        super().__init__(message)

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Retry-After": str(self.retry_after),
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(self.retry_after),
        }


class Mark:
    """What a hit on the traffic light returns. `None` in `hits` = unreadable."""

    __slots__ = ("hits", "limit", "reset_seconds")

    def __init__(self, hits: int | None, reset_seconds: int, limit: Limit) -> None:
        self.hits = hits
        self.reset_seconds = reset_seconds
        self.limit = limit

    @property
    def exceeded(self) -> bool:
        # `None` (unreadable database) is NOT excess: it is let through. See header.
        return self.hits is not None and self.hits > self.limit.limit

    @property
    def remaining(self) -> int:
        if self.hits is None:
            return self.limit.limit
        return max(0, self.limit.limit - self.hits)


async def hit_limit(
    source: async_sessionmaker[AsyncSession] | AsyncSession,
    limit: Limit,
    suffix: str = "",
) -> Mark:
    """Counts a request against `limit` and says whether it has gone over.

    In its OWN session: see point 1 of the header. `rate_limit` carries no RLS
    —it is platform data, that is how 0036 left it— so this session needs no
    tenant context, and not having one is part of why it can live apart.

    `source` is the factory when the caller has one (`current_principal` takes it
    out of `app.state`) and **the request's session when it does not** — which is
    the case of `geo.py::_open_meteo`, and has to remain so: its third caller is a
    spot's classification, which arrives by another path, so changing its
    signature to sneak in a `Request` would mean touching all three, and a door
    that is walked around by changing caller is not a door. What is used from the
    session is the ENGINE, not its transaction — precisely because the counter has
    to survive that transaction being undone.

    **Resolving the factory goes INSIDE the `try`**, and it is not a matter of
    style: a test's session double has no `bind`, and with the resolution outside
    that `AttributeError` travelled up to the weather route's `except Exception`
    and was served as «no hay previsión». A traffic light has to fail towards
    letting through in ALL of its ways of failing, not only in the one thought of
    first.
    """
    bucket = f"{limit.prefix}{suffix}"
    try:
        factory = (
            async_sessionmaker(source.bind, expire_on_commit=False)
            if isinstance(source, AsyncSession)
            else source
        )
        async with factory() as session:
            row = (
                await session.execute(
                    text("SELECT hits, reset_seconds FROM app_rate_hit_window(:b, :v)"),
                    {"b": bucket, "v": limit.window_s},
                )
            ).one()
            await session.commit()
    except Exception as exc:  # pragma: no cover — a downed database is tested by hand
        # Blind, but not silent. It is let through on purpose.
        log.error(
            "rate_limit_inalcanzable",
            limit=limit.prefix,
            error=str(exc)[:200],
        )
        return Mark(None, limit.window_s, limit)
    return Mark(int(row.hits), int(row.reset_seconds), limit)


def note_excess(mark: Mark) -> None:
    """The log line of the refusal.

    **The bucket is NOT logged whole, only its prefix.** The identifier already
    travels on every line (`bind_principal` binds it in the same place that sets
    the RLS), and the day somebody reuses this from a per-IP bucket, logging the
    bucket would be logging the IP — which is one of the things `observability.py`
    says is never written.
    """
    log.warning(
        "rate_limit_excedido",
        limit=mark.limit.prefix,
        tope=mark.limit.limit,
        window_s=mark.limit.window_s,
        contador=mark.hits,
        reset_s=mark.reset_seconds,
    )
