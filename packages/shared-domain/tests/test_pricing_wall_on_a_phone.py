# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wall of plan tickets has to FIT a phone, and the price is what falls off.

Measured on 2026-09-09 during the oleada 66 review, with Chrome at a 375 px
viewport against `apps/web` in dev, on `/precios` **and on `/`** (both mount the
same `ledger.tsx`):

    document.documentElement.clientWidth   375
    document.documentElement.scrollWidth   451     ← 76 px of sideways scroll
    the ticket's own width                 411     inside a 327 px grid track

A grid item's `min-width` is `auto`, so the track grew to the ticket's
min-content instead of the ticket shrinking to the track. What was off the right
edge was not decoration: it was the `№`, the `incl.` column, «ninguna» and — the
one that matters — **the price and the TOTAL**. On a phone the pricing page did
not show the price until you dragged the whole page sideways.

## Why this is watched textually and not with a browser

There is no browser in CI, and the shape of the bug is a missing class rather
than a wrong number: `min-w-0` is exactly the kind of line that gets dropped by a
refactor that «tidies up the class strings», and nothing goes red when it does —
the page still renders, still passes `astro check`, and only a phone notices.

The blind spot is the honest one: this reads the source, so it says the class is
written, not that the page fits. The measurement above is what says it fits, and
it is written down here so the next person does not have to take it on faith.
"""

from __future__ import annotations

import pytest
from test_comment_stripping import ROOT, strip_comments

LEDGER = ROOT / "apps" / "web" / "src" / "components" / "sections" / "pricing" / "ledger.tsx"

#: The grid that holds the four tickets. Its items are what blew the track open.
GRID = "xl:grid-cols-4"


@pytest.fixture(scope="module")
def ledger() -> str:
    return strip_comments(LEDGER.read_text(encoding="utf-8"))


def test_the_ticket_may_shrink_to_its_track(ledger: str) -> None:
    """`min-w-0` on the grid item, which is what stops the page scrolling."""
    assert "'relative min-w-0'" in ledger, (
        "the ticket wrapper lost `min-w-0`: a grid item's `min-width` is `auto`, so the "
        "track grows to the ticket's min-content and the WHOLE page scrolls sideways at "
        "375 px, with the price off the right edge. See this file's header for the measurement"
    )


def test_the_call_to_action_may_shrink_too(ledger: str) -> None:
    """The button's base classes carry `shrink-0` and `whitespace-nowrap`.

    Without this the page no longer scrolls but the button still hangs over the
    edge of the paper it is printed on, which reads as a broken ticket rather
    than as a broken page.
    """
    assert 'frameClassName="w-full"' in ledger, (
        "the plan's button lost `frameClassName=\"w-full\"`: the ring's frame is `w-fit`, "
        "so a `w-full` on the pill alone is lost inside it and the frame hangs over the "
        "paper (3 to 35 px in the width sweep of 2026-10-01)"
    )
    assert "w-full" in ledger.split('frameClassName="w-full"', 1)[1].split(">", 1)[0], (
        "the plan's pill lost its own `w-full`: it has to fill the frame it sits in"
    )
    assert "whitespace-normal" in ledger, (
        "the plan's label may no longer wrap: `whitespace-nowrap` in the button's base "
        "classes makes a long label push the pill wider than the ticket"
    )


def test_the_probe_still_finds_the_grid_it_is_talking_about(ledger: str) -> None:
    """The anti-vacuity check: the two assertions above are about THIS wall.

    If the four tickets stop being a grid —or the grid stops being this one— the
    classes above may still be written and mean nothing, and the measurement in
    the header would need doing again rather than trusting a green test.
    """
    assert GRID in ledger, (
        f"`{GRID}` is gone from `ledger.tsx`: the wall of tickets is no longer the grid "
        "these guards were measured against, so measure it again at 375 px before trusting them"
    )
