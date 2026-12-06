# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wind resistance travels as a NUMBER, not as a string (review #166, B2).

`max_wind_ms` is a `Decimal` (numeric(4,1)) and Pydantic serializes a `Decimal`
as a **string** unless somebody says otherwise. `apps/web/src/lib/api.ts` has
declared `max_wind_ms: number | null` since day one, in the two interfaces that
carry it, so the contract lied and nothing could see it: `astro check` believes
the type. On the other side `formatDecimals` requires `Number.isFinite`, which is
**false for a string**, so the 29 catalog records that do publish a wind figure
painted it as «—» — with no error in the console and none in the network tab, and
the row still rendered, because a non-empty string is truthy.

**It is fixed in the API and not in the screen** because this was the side that
was wrong: `routes/geo.py` already returns `float(wind)` down this same path.
Coercing in the browser would leave the TypeScript contract saying one thing and
the JSON another — i.e. with no way to see it next time.

And it is a `field_serializer` on the OUTPUT model, never a changed annotation:
moving the type would move what is ACCEPTED when writing too — the
`PieceOut(PieceIn)` trap this repository already has written down.

**That inheritance is gone since issue #232**, and the reason is worth keeping
because it is the same trap seen from the other side: `EquipmentOut` used to
descend from `EquipmentIn`, and the moment the input grew a field that is an
ANSWER rather than a column (`class_label_confirmed`), every read would have
published it eternally blank beside the field that does answer
(`class_label_confirmed_at`). Both now descend from `EquipmentBase`, and this
serializer stays exactly where it was: on the output side.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from aerset_api.routes.catalog import EquipmentModelOut
from aerset_api.routes.equipment import EquipmentOut


def _from_the_catalog(wind: Decimal | None) -> dict:
    out = EquipmentModelOut(
        id=uuid.uuid4(),
        brand="DJI",
        model="Neo",
        category="DRONE_STAB",
        weight_g=135,
        eas_class="C0",
        has_camera=True,
        source_url=None,
        reviewed_at=None,
        max_wind_ms=wind,
    )
    return json.loads(out.model_dump_json())


def _from_the_inventory(wind: Decimal | None) -> dict:
    now = datetime.now(tz=UTC)
    out = EquipmentOut(
        id=uuid.uuid4(),
        category="DRONE_STAB",
        model="Neo",
        created_at=now,
        updated_at=now,
        specs_source="CATALOG",
        # No default value on the model, so it has to be given: same discipline
        # as `open_repairs`, and for the same reason — a confirmation date made
        # up out of convenience would say somebody looked at the label.
        class_label_confirmed_at=None,
        open_repairs=0,
        code="7K2P9QX",
        max_wind_ms=wind,
    )
    return json.loads(out.model_dump_json())


def test_the_catalog_publishes_a_number():
    """The one that painted «—» on the 29 records that have the figure."""
    assert _from_the_catalog(Decimal("8.0"))["max_wind_ms"] == 8.0
    assert isinstance(_from_the_catalog(Decimal("10.5"))["max_wind_ms"], float)


def test_the_inventory_publishes_a_number_too():
    """Same column, same contract, and the same interface in `api.ts` promising a
    number. Today the studio's own record survives it because `formatNumber`
    tolerates a string; that tolerance is a belt, not the fix."""
    assert _from_the_inventory(Decimal("10.5"))["max_wind_ms"] == 10.5


def test_a_decimal_keeps_its_decimals():
    """`10,5` is what a maker publishes, and rounding it here would silently
    change a limit the weather verdict reads."""
    assert _from_the_catalog(Decimal("10.5"))["max_wind_ms"] == 10.5
    assert _from_the_inventory(Decimal("7.9"))["max_wind_ms"] == 7.9


def test_not_recorded_is_still_null_and_never_zero():
    """`null` means «the maker publishes none», NEVER «no limit» — and a zero
    there would be a limit of zero, which is the opposite statement."""
    assert _from_the_catalog(None)["max_wind_ms"] is None
    assert _from_the_inventory(None)["max_wind_ms"] is None


def test_writing_still_accepts_a_decimal():
    """The half that must NOT move. The serializer is `when_used="json"` and lives
    on the output model, so the input model is untouched: a body carrying
    `"10.5"` is still validated into a `Decimal` with its exact scale."""
    from aerset_api.routes.equipment import EquipmentIn

    incoming = EquipmentIn(category="DRONE_STAB", model="Neo", max_wind_ms="10.5")
    assert incoming.max_wind_ms == Decimal("10.5")
    assert isinstance(incoming.max_wind_ms, Decimal)
