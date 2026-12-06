# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue's shelf order is written twice, and the two copies agree (#298).

The API sorts a page by `aerset_domain.catalogue_shelves.SHELF_ORDER`; the web
draws its chips in the order of `SHELVES` in `apps/web/src/lib/catalogue.ts`. A
TypeScript module cannot import Python, so this reads the file: if the two ever
differ, the grid sorts one way and its chips another, with nothing else red.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.catalogue_shelves import SHELF_ORDER
from aerset_domain.enums import EquipmentCategory

ROOT = Path(__file__).resolve().parents[3]
WEB_SHELVES = ROOT / "apps/web/src/lib/catalogue.ts"


def _web_order() -> list[str]:
    source = WEB_SHELVES.read_text(encoding="utf-8")
    start = source.index("export const SHELVES")
    body = source[start : source.index("];", start)]
    return re.findall(r"category:\s*'([A-Z_]+)'", body)


def test_the_reader_finds_the_shelves():
    """A regex that stopped matching would compare two empty lists and pass."""
    assert len(_web_order()) == len(EquipmentCategory)


def test_the_web_and_the_api_order_the_shelves_alike():
    assert _web_order() == [c.value for c in SHELF_ORDER]


def test_every_category_has_exactly_one_shelf():
    assert sorted(SHELF_ORDER) == sorted(EquipmentCategory)
    assert len(set(SHELF_ORDER)) == len(SHELF_ORDER)
