# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio catalogue's SHELVES and its search, answered once for the API (#298).

Until issue #298 the web read the whole catalogue (`GET /v1/equipment-models`)
and did three things in the browser's server: put each row on its shelf, sort
the shelves in the order a pilot looks for things, and match a free search with
accents folded away (`apps/web/src/lib/catalogue.ts`). Pagination moves the
first page of that work to the API — a page is a slice of an ORDER, and whoever
slices has to be whoever orders — so the two rules the web owned live here now,
and the web keeps them only as the chip labels and the slugs of its addresses.

## The shelf order is written twice, and a test crosses the two

`SHELF_ORDER` is the order of `SHELVES` in `lib/catalogue.ts`: the API sorts by
it and the web draws its chips in it. A TypeScript module cannot import Python,
so `packages/shared-domain/tests/test_catalogue_shelves.py` reads that file and
fails when the two orders differ — otherwise the grid would sort one way and its
chips another, with nothing red.

## The fold is written ONCE for both sides of the comparison

A search compares what somebody typed with «brand model». The typed words are
folded here, in Python; the catalogue's names are folded inside PostgreSQL
(`fold_sql` in the route), because filtering in SQL is what lets `LIMIT`/`OFFSET`
and the count run on the same set. Both strip exactly `COMBINING_MARKS` after an
NFD decomposition, so «batería» and «bateria» meet in the middle whichever side
carries the accent. A broader strip on one side only (Python's
`unicodedata.combining` knows marks PostgreSQL's range does not) would make a
typed word and a stored name disagree on a character nobody can see.
"""

from __future__ import annotations

import re
import unicodedata

from aerset_domain.enums import EquipmentCategory

#: The shelves, in the order the grid shows them: aircraft first. Mirrors
#: `SHELVES` in `apps/web/src/lib/catalogue.ts` (crossed by a test).
SHELF_ORDER: tuple[EquipmentCategory, ...] = (
    EquipmentCategory.DRONE_STAB,
    EquipmentCategory.DRONE_FPV,
    EquipmentCategory.CAMERA,
    EquipmentCategory.BATTERY,
    EquipmentCategory.REMOTE,
    EquipmentCategory.GIMBAL,
    EquipmentCategory.LENS,
    EquipmentCategory.FILTER,
    EquipmentCategory.ACCESSORY,
)

#: The combining diacritics an NFD decomposition splits off Latin letters:
#: the acute of «í», the tilde of «ñ», the diaeresis of «ü». The SAME class is
#: handed to PostgreSQL's `regexp_replace`, so both sides fold alike.
COMBINING_MARKS = "[̀-ͯ]"

_MARKS = re.compile(COMBINING_MARKS)
_SPACES = re.compile(r"\s+")


def fold(text: str) -> str:
    """Lower case, no accents, single spaces: what a search compares."""
    return _SPACES.sub(" ", _MARKS.sub("", unicodedata.normalize("NFD", text)).lower()).strip()


def search_words(query: str | None) -> list[str]:
    """The words of a search, folded. Every one has to appear in «brand model»."""
    return [w for w in fold(query or "").split(" ") if w]
