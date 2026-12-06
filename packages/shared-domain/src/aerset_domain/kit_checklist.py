# SPDX-License-Identifier: AGPL-3.0-or-later
"""«¿Está aquí?»: one checklist line per piece of kit assigned to a shoot (issue #371).

PURE. The rows live in `checklist_items` (an OPERATIONAL line like any other); the
route that writes them is `routes/live.py::ensure_kit_lines`.

## What a kit line is, and what it is NOT

A line per aircraft, battery, remote, camera… that the shoot has ASSIGNED, in the
phase «antes de despegar». Scanning the piece's QR ticks it; a tap ticks it too.
**It says the piece is HERE, on site, and nothing else** (#223): not that it works,
not that a battery is charged, not that anything is ready to fly. The label is the
piece's name and the section is «Equipo», so the line reads «DJI Mini 4 Pro · SN …»
under «Equipo» — a presence list, the way a crew counts cases out of a van.

## How it fits the checklist model (0094) without bending it

- **`origin = OPERATIONAL`, `backing = OPERATIONAL`**: it is our operating
  criterion, never a sourced one, and never an ENGINE line — the engine owns its rows
  and rebuilds them, and a scan must never touch one (`checklists._operational_item_or_404`
  filters `origin = OPERATIONAL`, so a scan of an engine line is a 404 by construction).
- **The key is `equipment.<uuid>`** — namespaced like the house keys, so a tenant
  cannot mint it (its own keys are `own.*`) and the template switch (`toggle`) cannot
  reach it (it is not in any template). `phase_of` maps the prefix to
  `before_takeoff`; `moment_of` leaves it `None`, because it was copied from no house
  template and the summary's `moments` must not claim a PREFLIGHT list was run.
- **The line mirrors the ASSIGNMENT, and only while it is untouched**: a piece
  assigned and without a line gets one; a line whose piece is no longer assigned is
  removed ONLY while it is still `TODO`. A `DONE` or `N_A` line stays — it is the
  record of what was there (or declared not to apply) on a day somebody worked.
- **The label is frozen on the row, like any copied line**: renaming the piece later
  does not rewrite a list somebody already ticked. The SECTION is served in the
  reader's language (`section_in`), because «Equipo» is ours and not the tenant's.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from aerset_domain.language import DEFAULT_LOCALE, Locale

#: The key namespace of a kit line. `equipment.<uuid>` = 46 characters, under the 80
#: of `checklist_items.item_key`.
KEY_PREFIX = "equipment."

#: The section a kit line is stored under (Spanish, the fallback) and served as.
SECTION_BY_LOCALE: dict[str, str] = {"es": "Equipo", "en": "Kit"}

#: The order the lines are created in: what flies first, then what controls it,
#: then what powers it, then the rest. Unknown categories go last.
CATEGORY_ORDER: tuple[str, ...] = (
    "DRONE_STAB",
    "DRONE_FPV",
    "REMOTE",
    "BATTERY",
    "CAMERA",
    "GIMBAL",
    "LENS",
    "FILTER",
    "ACCESSORY",
)

#: The label column is 300 characters wide.
LABEL_MAX = 300


@dataclass(frozen=True)
class Piece:
    """A piece of kit assigned to the shoot, as the plan needs it."""

    id: str
    category: str
    brand: str | None
    model: str
    serial: str | None


@dataclass(frozen=True)
class Line:
    """An existing kit line of the shoot."""

    item_id: str
    equipment_id: str
    state: str


@dataclass(frozen=True)
class KitPlan:
    """What to write: the pieces that need a line, and the lines to remove."""

    add: tuple[Piece, ...]
    remove: tuple[str, ...]


def key_for(equipment_id: str) -> str:
    return f"{KEY_PREFIX}{str(equipment_id).lower()}"


def equipment_id_of(item_key: str | None) -> str | None:
    """The piece a kit line names, or `None` for any other line."""
    if not item_key or not item_key.startswith(KEY_PREFIX):
        return None
    rest = item_key[len(KEY_PREFIX) :]
    return rest or None


def is_kit_line(item_key: str | None) -> bool:
    return equipment_id_of(item_key) is not None


def section_in(locale: Locale = DEFAULT_LOCALE) -> str:
    return SECTION_BY_LOCALE.get(locale) or SECTION_BY_LOCALE[DEFAULT_LOCALE]


def label_of(piece: Piece) -> str:
    """«DJI Mini 4 Pro · 1581F…» — the name the owner gave it, and its serial."""
    name = f"{piece.brand or ''} {piece.model}".strip()
    serial = (piece.serial or "").strip()
    label = f"{name} · {serial}" if serial else name
    return label[:LABEL_MAX]


def _rank(piece: Piece) -> tuple[int, str]:
    try:
        order = CATEGORY_ORDER.index(piece.category)
    except ValueError:
        order = len(CATEGORY_ORDER)
    return order, label_of(piece).lower()


def plan(assigned: Iterable[Piece], existing: Iterable[Line]) -> KitPlan:
    """The lines to add and remove so the kit lines mirror the assignment."""
    pieces = list(assigned)
    lines = list(existing)
    have = {line.equipment_id.lower() for line in lines}
    wanted = {piece.id.lower() for piece in pieces}
    add = tuple(sorted((p for p in pieces if p.id.lower() not in have), key=_rank))
    remove = tuple(
        line.item_id
        for line in lines
        if line.equipment_id.lower() not in wanted and line.state == "TODO"
    )
    return KitPlan(add=add, remove=remove)
