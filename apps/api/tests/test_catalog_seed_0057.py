# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rows migration 0057 seeds, checked with no database.

A badly written catalog row does not crash: it gets inserted. A category with one
letter too many goes into the table, no screen paints it —because it is neither in
`EquipmentCategory` nor in `forms.ts`— and the category stays empty, which is
exactly the bug 0057 comes to fix. The same happens with a repeated
`(brand, model)`: `ON CONFLICT DO NOTHING` swallows the second row in silence and
the count comes out short with not a single error.

So what is pinned here is the LIST, which is data and is read without standing
anything up. That the migration applies is another matter and is already checked
by the suites that need Postgres.
"""

import importlib.util
from pathlib import Path

import pytest

from aerset_domain.catalog import MAX_WEIGHT_G, MIN_WEIGHT_G, clean_proposal
from aerset_domain.enums import DRONE_CATEGORIES, EquipmentCategory

_PATH = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0057_catalog_gear_categories.py"
)
_spec = importlib.util.spec_from_file_location("migracion_0057", _PATH)
assert _spec and _spec.loader
_migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_migration)

ROWS = _migration.FILAS

#: The ones that were at zero when the migration was written. If somebody removes
#: a row and leaves one of these with none, issue #79's problem is back.
VACIAS = {"REMOTE", "LENS", "GIMBAL", "BATTERY", "FILTER", "ACCESSORY"}


def test_no_empty_category_is_left_with_no_entries() -> None:
    cubiertas = {category for _, _, category, *_ in ROWS}
    assert cubiertas >= VACIAS


def test_the_categories_really_exist() -> None:
    """A string that is not in the enum is a row nobody paints."""
    validas = {c.value for c in EquipmentCategory}
    assert {category for _, _, category, *_ in ROWS} <= validas


def test_none_of_them_is_an_aircraft() -> None:
    """A drone here would need a decision about its class marking.

    These 30 rows carry `eas_class = NULL` in the INSERT, and in the catalog that
    means «no lleva marcado». Said of a drone it is an assertion about the machine
    that the permit engine reads; said of a backpack it says nothing.
    """
    drones = {c.value for c in DRONE_CATEGORIES}
    assert not [model for _, model, category, *_ in ROWS if category in drones]


def test_there_are_no_repeated_brand_and_model_pairs() -> None:
    """The duplicate would raise no error: `ON CONFLICT DO NOTHING` would swallow it."""
    keys = [(mark, model) for mark, model, *_ in ROWS]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("row", ROWS, ids=lambda f: f"{f[0]} {f[1]}")
def test_every_row_carries_its_source_and_a_credible_weight(row: tuple) -> None:
    _brand, _model, _category, weight, _notes, source, _sort = row
    assert source.startswith("https://"), "every figure has to say where it came from"
    assert MIN_WEIGHT_G <= weight <= MAX_WEIGHT_G


@pytest.mark.parametrize("row", ROWS, ids=lambda f: f"{f[0]} {f[1]}")
def test_the_catalog_itself_would_accept_the_row(row: tuple) -> None:
    """The same thing demanded of whoever proposes a model from the studio.

    It goes through `clean_proposal` on purpose instead of repeating its rules
    here: if one day what is asked of the community is tightened, what we seed
    ourselves has to keep meeting it. The opposite —the official catalog below the
    bar it sets for its users— is hard to defend.
    """
    mark, model, category, weight, notes, source, _sort = row
    proposal = clean_proposal(
        {
            "brand": mark,
            "model": model,
            "category": category,
            "weight_g": weight,
            "eas_class": None,
            "has_camera": False,
            "source_url": source,
            "notes": notes,
        }
    )
    assert proposal.eas_class is None
    assert proposal.weight_g == weight
