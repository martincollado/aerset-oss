# SPDX-License-Identifier: AGPL-3.0-or-later
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.errors import NotFoundError


def wind_as_number(v: Decimal | None) -> float | None:
    """`Decimal` → JSON number. **Review #166, finding B2.**

    Pydantic serializes a `Decimal` as a STRING (`"8.0"`), and `api.ts` has
    declared `max_wind_ms: number | null` since day one in the TWO interfaces that
    carry it (the catalog and the inventory): the contract lied and nobody could
    see it, because `astro check` believes the type. On the other side
    `formatDecimals` requires `Number.isFinite`, which is **false for a string**,
    so the 29 catalog records that do publish a wind resistance painted it as
    «—», with no error in the console and none in the network tab — and the wind
    an aircraft withstands is exactly what one looks at to pick it.

    **It is fixed in the API and not in the screen** because this was the side
    that was wrong: `routes/geo.py` already returns `float(wind)` down this same
    path, and coercing in the browser would leave the TypeScript contract saying
    one thing and the JSON another — i.e. with no way to see it next time.

    It lives here because the two routers that publish that column both use it,
    and two copies of a serialization drift apart. It is applied with
    `when_used="json"`, so only what TRAVELS changes: inside it is still a
    `Decimal` and input validation is untouched — `EquipmentIn` and
    `EquipmentOut` both descend from `EquipmentBase` (issue #232, migration
    0090; until then `EquipmentOut` descended from `EquipmentIn`), so the
    annotation is SHARED and moving it would have moved what is accepted when
    writing, which is the trap this repository already has written down for
    `PieceOut(PieceIn)`. At `numeric(4, 1)` a `float` loses nothing.
    """
    return float(v) if v is not None else None


def operator_display_name(settings) -> str | None:
    """WHOSE studio this is, as one name, from `tenant_settings`.

    It lives here since issue #241 because two documents print it — the flight
    manual's cover and the one-flight sheet — and a name assembled twice is a
    name that comes out differently on two papers the same person hands over on
    the same day. `None` when nothing has been filled in: the gap stays visible,
    because inventing a name on a document shown to a third party is the worst
    thing either of them could do.
    """
    if settings is None:
        return None
    parts = [settings.op_legal_name, settings.op_first_surname, settings.op_second_surname]
    return " ".join(p for p in parts if p) or None


async def get_tenant_owned_or_404[T](
    session: AsyncSession, model: type[T], tenant_id: str, item_id: uuid.UUID
) -> T:
    """Fetch a row scoped to the tenant.

    RLS already blocks cross-tenant reads; the explicit filter keeps the intent
    visible in the code and makes the 404 unambiguous.
    """
    obj = (
        await session.execute(
            select(model).where(model.id == item_id, model.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if obj is None:
        raise NotFoundError(model.__name__, item_id)
    return obj
