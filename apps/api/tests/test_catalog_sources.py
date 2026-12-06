# SPDX-License-Identifier: AGPL-3.0-or-later
"""A manufacturer's home page is NOT a source, and the list of the remaining ones may only shrink.

`equipment_models` has ONE source column per row, so the whole row leans on that
single page. A home page answers 200 with plenty of text —which is why any
automation that looks at «did it answer?» trusts it—, and it says nothing about
the weight of anything. It is the same failure as an `og:image` that turns out
to be the logo.

What is pinned here is the LIST in `seed.py`, which is data and is read without
bringing Postgres up. What each environment holds is put there by migration 0064
and checked by the suites that do need a database.

**`PENDING_A_SOURCE` may only shrink**, and there is a test that enforces
it. It is known debt, not a permitted exception: each entry is a row asserting a
weight that its source does not publish.

## And since migration 0091, the same rule applied to the CLASS

A row may only carry what its own page says, and `eas_class` is the column where
that costs the most: the permit engine keys on it, and since 0090 it also decides
whether registering from the catalogue ASKS the owner about the physical label.
Four rows carried a class their source does not publish anywhere — the two Mavic
3s citing a support page with no class on it at all, and the two Autels citing a
bare home page — and 0091 cleared them. `CLEARED_FOR_LACK_OF_A_SOURCE` keeps
them cleared; `CLASS_LEANING_ON_A_HOME_PAGE` was the ten that still had the same
hole and were deliberately left alone, recorded so that nobody read that
migration as a clean bill of health.

## And migration 0092 paid that debt, in both of its directions

Those ten were read one page at a time on 2026-08-19. The decision was to
RE-SOURCE rather than to clear: **nine of them have a real page and it publishes
their class**, so those nine stand and now cite it
(`RE_SOURCED_KEEPING_THEIR_CLASS`); the tenth, `Mini 4K`, has no page anywhere and
lost its class like the four before it. `CLASS_LEANING_ON_A_HOME_PAGE` is
therefore EMPTY, and it is kept here empty on purpose — an empty set asserts
«none», a deleted one asserts nothing.

Reading those nine pages also found a smaller hole that no NULL count reaches and
that has no legal fix: two rows carry a weight their own page does not print.
That is `WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH`, and its comment says why it is
recorded rather than corrected.
"""

from urllib.parse import urlparse

import pytest

from aerset_api.scripts.seed import EQUIPMENT_MODELS

#: Rows that still cite a home page. Measured on 2026-08-12: 39 before 0064, 18
#: after. Production reached ZERO because there the 21 that were missing had
#: already been put in by hand; local carried all 39 because `seed.py` never
#: updates what already exists.
#:
#: They were NOT filled in wholesale with #153's list right there: writing a
#: source without opening it is exactly what this file exists to prevent.
#:
#: **18 → 9 on 2026-08-19 (migration 0092).** The nine that left are nine of the
#: ten `CLASS_LEANING_ON_A_HOME_PAGE` rows: they were re-read one at a time, every
#: one of them HAS a real page, and they now cite it. `Mini 4K` is the tenth and
#: it stays here — not because nobody looked, but because DJI publishes no page
#: for it at all; see `CLEARED_FOR_LACK_OF_A_SOURCE`.
PENDING_A_SOURCE = {
    ("DJI", "Mini 4K"),
    ("DJI", "Mavic 2 Pro"),
    ("DJI", "Mavic 2 Zoom"),
    ("Autel", "EVO Nano+"),
    ("Autel", "EVO Lite+"),
    ("Autel", "EVO II Pro V3"),
    ("Parrot", "Anafi"),
    ("HoverAir", "X1"),
    ("HoverAir", "X1 Pro"),
}

#: KNOWN DEBT of a different shape, measured 2026-08-19 (migration 0092), and it
#: may only shrink: rows whose `source_url` page does NOT publish their
#: `weight_g`. Both are DJI sub-250 g airframes whose sheet prints the regulatory
#: framing «< 249 g» and no figure at all — the Flip's page has ZERO occurrences
#: of «195».
#:
#: They are recorded rather than fixed, and rather than cleared, because neither
#: exit exists here. `weight_g` is `NOT NULL`, so there is no NULL to fall back to
#: the way `eas_class` has; and an inequality is not a number, so «write 248
#: because it is under 249» would be inventing a measurement. This is the #134
#: rule («a row may only carry what its page says») with no legal move on the
#: board, so it is written down where it can be seen instead of being quietly
#: left alone.
WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH = {
    ("DJI", "Flip"),
    ("DJI", "Mini 4 Pro"),
}

#: `store.dji.com` is the right answer to ANOTHER question. Its `og:image` is the
#: 1280x1280 render and that is why #153 uses it for the PHOTOS; for the DATA it
#: is a storefront painted in the browser — measured: 289.993 bytes of HTML that
#: reduce to 711 characters of text, zero occurrences of «Peso». Citing it here
#: would swap a dead page for a mute one.
HOSTS_WITH_NO_SPECS = ("store.dji.com", "shop.autelrobotics.com")

#: The four rows migration **0091** cleared, and they may NOT get a class back
#: without somebody opening their page again. `eas_class` is one of the two
#: columns the permit engine keys on, and since 0090 it also decides whether
#: registering from the catalogue ASKS about the physical label — so a class with
#: no source is a question asked about a certification that may not exist.
#:
#: Measured one by one on 2026-08-17, and the probe was CONTROLLED rather than
#: trusted: the same code, the same day, against the same host reads «Class C1
#: (EU)» off `mavic-3-classic` and «Class C0 (EU)» off `mini-3-pro`, so it finds
#: a class when the page publishes one.
#:
#:   · DJI Mavic 3 / Mavic 3 Cine — ONE shared support page, 200, 31.945
#:     characters of text, ZERO occurrences of `Class`, `Clase`, C0, C1 or C2.
#:     Both weights ARE there («Mavic 3: 895 g / Mavic 3 Cine: 899 g»), so only
#:     the class goes. Their C1 is a label kit the owner requests per unit.
#:   · Autel EVO Nano+ / EVO Lite+ — a bare home page, 403 with 919 bytes. It
#:     publishes no specification of anything and cannot even be read.
#:
#: A fifth joined on 2026-08-19 (migration **0092**), and its reason is a third
#: one — the page does not exist rather than saying nothing:
#:
#:   · DJI Mini 4K — `dji.com/global/mini-4k/specs` answers **404** (with a
#:     311.201-byte body, which is why the status code is what gets checked and
#:     never the size), and the support route has no entry for it either. That
#:     route is a CATCH-ALL: `mini-4k`, `zzzzz` and `esto-no-existe-jamas-12345`
#:     all answer **200 with the same 1.014.993 bytes**, and that megabyte is the
#:     support shell with zero occurrences of `Takeoff Weight` and zero of
#:     `Class`. So it keeps the home page — there is nowhere to move it to — and
#:     stays in `PENDING_A_SOURCE`. NOT moved to `store.dji.com`, which
#:     `HOSTS_WITH_NO_SPECS` forbids and #134 measured as mute.
CLEARED_FOR_LACK_OF_A_SOURCE = {
    ("DJI", "Mavic 3"),
    ("DJI", "Mavic 3 Cine"),
    ("DJI", "Mini 4K"),
    ("Autel", "EVO Nano+"),
    ("Autel", "EVO Lite+"),
}

#: KNOWN DEBT, measured 2026-08-17, and it may only shrink: rows that carry a
#: class while citing a bare home page, which is the same hole the two Autel rows
#: above had. They are NOT cleared here because that is a decision about the
#: product and not a data fix — these are the drones people actually fly, and a
#: catalogue row with no class sends registration straight to LEGACY with no
#: question, which above 250 g changes what an operation is allowed to do.
#:
#: Written down instead of left in prose so that reading 0091 as «the rest are
#: fine» costs a failing test. Whoever re-reads one of these pages deletes its
#: entry: either the page publishes the class (the row stands) or it does not
#: (the row joins the set above).
#:
#: **EMPTY since 2026-08-19 (migration 0092)**, and it stays here empty because an
#: empty set asserts «none», which is not the same statement as a deleted set. The
#: ten were read one at a time and the debt was paid the way the note above
#: describes, in both of its directions: nine pages publish the class, so those
#: nine rows stand and now cite the page that backs them; the tenth, `Mini 4K`,
#: has no page at all and joined `CLEARED_FOR_LACK_OF_A_SOURCE`.
CLASS_LEANING_ON_A_HOME_PAGE: set[tuple[str, str]] = set()

_ROWS = [(mark, model, source) for mark, model, *_resto, source, _sort in EQUIPMENT_MODELS]

_CLASSES = {
    (mark, model): eas_class
    for mark, model, _category, _weight, eas_class, *_resto in EQUIPMENT_MODELS
}


def _es_portada(url: str) -> bool:
    """A URL with no path points at nothing in particular. Same as `usable_source`."""
    return urlparse(url).path.strip("/") == ""


def test_the_remaining_home_pages_are_exactly_the_declared_ones() -> None:
    """Not one new home page, and the declared ones have to still be home pages.

    Both directions matter: the first stops a new row from coming in leaning on
    nothing; the second forces the entry to be deleted from the list when
    somebody finally reads that page, which is what makes the list actually
    shrink instead of sitting there as decoration.
    """
    portadas = {(mark, model) for mark, model, source in _ROWS if _es_portada(source)}
    assert portadas == PENDING_A_SOURCE, (
        "Extra ones: "
        f"{sorted(portadas - PENDING_A_SOURCE)} · "
        f"No longer home pages, drop them from PENDING_A_SOURCE: "
        f"{sorted(PENDING_A_SOURCE - portadas)}"
    )


def test_the_pending_list_has_not_grown() -> None:
    """18 on 2026-08-12, 9 on 2026-08-19. This number goes down or the test falls."""
    assert len(PENDING_A_SOURCE) <= 9


@pytest.mark.parametrize("row", _ROWS, ids=lambda f: f"{f[0]} {f[1]}")
def test_no_row_cites_a_store(row: tuple[str, str, str]) -> None:
    """The route to the photo and the route to the data are different pages."""
    _brand, _model, source = row
    host = urlparse(source).netloc
    assert host not in HOSTS_WITH_NO_SPECS, (
        f"{host} publishes the render, not the specifications. "
        "For a discontinued DJI model, the full sheet lives at "
        "dji.com/es/support/product/<slug>, which is where the listing itself redirects."
    )


def test_the_two_pocket_cameras_no_longer_share_a_weight() -> None:
    """The error no NULL count could ever have found.

    The Osmo Pocket 4 carried 116 g, which is the weight of the original Osmo
    Pocket four rows above. The field was not empty: it was wrong, and only
    opening its own sheet («Peso 190,5 g») says so.
    """
    weights = {
        model: weight
        for mark, model, _cat, weight, *_resto in EQUIPMENT_MODELS
        if mark == "DJI" and model in {"Osmo Pocket", "Osmo Pocket 4"}
    }
    assert weights["Osmo Pocket"] == 116
    assert weights["Osmo Pocket 4"] == 191


# --- The class half, migration 0091 -------------------------------------------


@pytest.mark.parametrize(
    "row", sorted(CLEARED_FOR_LACK_OF_A_SOURCE), ids=lambda r: f"{r[0]} {r[1]}"
)
def test_a_row_whose_source_publishes_no_class_carries_none(row: tuple[str, str]) -> None:
    """Measured 2026-08-17, one page at a time. It does not come back by hand.

    Putting a class back here means somebody opened that page again and read it —
    and then this entry comes out of the set in the same edit, which is the whole
    point of the set existing.
    """
    assert row in _CLASSES, f"{row} is no longer in the catalogue; drop it from the set too"
    assert _CLASSES[row] is None, (
        f"{row[0]} {row[1]} carries {_CLASSES[row]!r} again. Its own source publishes no "
        "class: the two Mavic 3s share a support page with zero occurrences of «Class» "
        "on it, the two Autels cite a bare home page that answers 403, and the Mini 4K "
        "has no page at all — its product URL 404s and the support route answers 200 "
        "with the same megabyte of navigation for any slug. See 0091 and 0092."
    )


#: `(brand, model)` → `(the class its page publishes, the page)`. The nine rows
#: migration **0092** re-sourced, read one at a time on 2026-08-19 with the same
#: vocabulary 0091 used as a control («Class C1 (EU)» off `mavic-3-classic»).
#:
#: Eight cite `/global/<slug>/specs`, which is where a LIVE product publishes its
#: sheet. `Air 3` is the one that is retired, and that was measured rather than
#: assumed: `/global/air-3/specs` answers 200 with **245 bytes and a `meta
#: refresh`** — the withdrawn-sheet signature `seed.dji_support` documents — while
#: the other eight answer 200 with 96-108 KB.
RE_SOURCED_KEEPING_THEIR_CLASS = {
    ("DJI", "Neo"): ("C0", "https://www.dji.com/global/neo/specs"),
    ("DJI", "Flip"): ("C0", "https://www.dji.com/global/flip/specs"),
    ("DJI", "Mini 2 SE"): ("C0", "https://www.dji.com/global/mini-2-se/specs"),
    ("DJI", "Mini 3"): ("C0", "https://www.dji.com/global/mini-3/specs"),
    ("DJI", "Mini 4 Pro"): ("C0", "https://www.dji.com/global/mini-4-pro/specs"),
    ("DJI", "Air 3"): ("C1", "https://www.dji.com/es/support/product/air-3"),
    ("DJI", "Air 3S"): ("C1", "https://www.dji.com/global/air-3s/specs"),
    ("DJI", "Mavic 3 Pro"): ("C2", "https://www.dji.com/global/mavic-3-pro/specs"),
    ("DJI", "Avata 2"): ("C1", "https://www.dji.com/global/avata-2/specs"),
}


@pytest.mark.parametrize(
    "row", sorted(RE_SOURCED_KEEPING_THEIR_CLASS), ids=lambda r: f"{r[0]} {r[1]}"
)
def test_a_re_sourced_row_keeps_its_class_and_cites_the_page_that_backs_it(
    row: tuple[str, str],
) -> None:
    """The other direction of 0091's debt, and the one a revert would undo quietly.

    `CLASS_LEANING_ON_A_HOME_PAGE` being empty says «no row carries a class over
    nothing»; it does not say these nine kept the class their page publishes, nor
    that they point at that page. Putting a source back to the bare home page
    would satisfy neither this nor `PENDING_A_SOURCE`, which is the point.
    """
    expected_class, expected_source = RE_SOURCED_KEEPING_THEIR_CLASS[row]
    assert _CLASSES[row] == expected_class, (
        f"{row[0]} {row[1]} carries {_CLASSES[row]!r}; its page publishes "
        f"«Class {expected_class} (EU)», read 2026-08-19. See 0092."
    )
    source = dict(((mark, model), src) for mark, model, src in _ROWS)[row]
    assert source == expected_source, (
        f"{row[0]} {row[1]} cites {source}; the page that backs its class is "
        f"{expected_source}. See 0092."
    )


@pytest.mark.parametrize(
    "row", sorted(WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH), ids=lambda r: f"{r[0]} {r[1]}"
)
def test_a_weight_its_page_does_not_publish_is_still_declared(row: tuple[str, str]) -> None:
    """The entry leaves when the page starts publishing a figure, never before.

    Deleting it because the number «looks right» is the one move this set exists
    to make expensive: nobody can check that from here, only from the page.
    """
    assert row in _CLASSES, f"{row} is no longer in the catalogue; drop it from the set too"
    assert row not in PENDING_A_SOURCE, (
        f"{row[0]} {row[1]} is back on a home page. This set is about a row that HAS a "
        "page which happens not to publish its weight — a different, smaller problem."
    )


def test_the_unbacked_weight_list_has_not_grown() -> None:
    """Two on 2026-08-19. This number goes down or the test falls."""
    assert len(WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH) <= 2


def test_the_declared_home_page_classes_are_exactly_the_ones_left() -> None:
    """Both directions, so the list shrinks instead of decorating.

    A NEW row carrying a class while citing a home page is the bug 0091 removed,
    coming back; and an entry that is no longer in that state has to leave, which
    is what forces somebody to say which of the two things they found when they
    finally opened the page.
    """
    leaning = {
        (mark, model)
        for mark, model, source in _ROWS
        if _es_portada(source) and _CLASSES[(mark, model)] is not None
    }
    assert leaning == CLASS_LEANING_ON_A_HOME_PAGE, (
        "New rows carrying a class with nothing behind it: "
        f"{sorted(leaning - CLASS_LEANING_ON_A_HOME_PAGE)} · "
        "No longer in that state, take them out of CLASS_LEANING_ON_A_HOME_PAGE: "
        f"{sorted(CLASS_LEANING_ON_A_HOME_PAGE - leaning)}"
    )


def test_the_home_page_class_debt_has_not_grown() -> None:
    """Ten on 2026-08-17, ZERO on 2026-08-19. It can only stay there now."""
    assert len(CLASS_LEANING_ON_A_HOME_PAGE) == 0


def test_the_two_sets_do_not_overlap() -> None:
    """A row cannot be both cleared and pending: the second set is about rows that
    STILL carry a class, and the first is about rows that no longer do."""
    assert not (CLEARED_FOR_LACK_OF_A_SOURCE & CLASS_LEANING_ON_A_HOME_PAGE)
