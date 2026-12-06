# SPDX-License-Identifier: AGPL-3.0-or-later
"""The community's level ladder is written twice, and now something crosses it.

Issue **#226**, phase 3. `apps/web/src/lib/niveles.ts` is a MIRROR of
`aerset_domain.spots::LEVELS`, and its own header says so — and then says the
part this file exists to delete:

> **It may only be edited together with the domain's tuple.** The two are not
> crossed by a test today, and that is written down rather than assumed: what an
> out-of-date copy here produces is a sentence promising a level that does not
> arrive, never an error.

A sentence is not a guard. That is the same admission `test_maplibre_twins.py`
was written to replace, and it is the same shape of failure: two copies of one
table, kept together by somebody remembering there are two.

## What the drift actually looks like, and why it is silent

The API serves `level_name` out of `LEVELS` (`spots.py::level_for`), so the big
figure on `/studio/spots` and the badge on `/u/<handle>` are always the server's
word. The web copy is read for exactly one thing: **what the NEXT rung is
called**. So a threshold moved on one side alone produces a screen that tells
somebody they are 40 points from «Cartógrafo» when they are 90 from it, or that
promises a rung the server will never hand them — a sentence that renders
perfectly, in a page that returns 200, with nothing red anywhere.

## Why the names are NOT translated, and why that is this file's business

They are data, not copy: two names for one level is the #65 failure with a
passport — the served name in the card and a translated one in the sentence just
below it. `test_i18n_skeleton.py` lists `lib/niveles.ts` among the files that
deliberately hold words and are not in the message catalogue. That decision is
only honest while the two tables agree, which is what is asserted here: the
reason the web may hold these words is that they are the server's, so they have
to BE the server's.

## How it reads the TypeScript, and why not with a `.ts` parser

The same way every other cross in this repository reads a `.ts` file — a regex
anchored on the shape the file is formatted in (biome, one entry per line). The
alternative is a Node process inside `pytest`. `test_plan_limits_web.py`,
`test_one_click_questions.py` and `test_account_language_web.py` all took this
decision already; what keeps it honest is that the reader asserts it found
something before it asserts anything about what it found (#196).
"""

from __future__ import annotations

import re

from test_comment_stripping import ROOT, strip_comments

from aerset_domain.spots import LEVELS

NIVELES = ROOT / "apps" / "web" / "src" / "lib" / "niveles.ts"

#: `{ at: 50, name: 'Explorador' },` — the shape biome leaves this table in.
_RUNG = re.compile(r"""\{\s*at:\s*(\d+)\s*,\s*name:\s*'([^']+)'\s*\}""")


def _web_ladder() -> list[tuple[int, str]]:
    source = strip_comments(NIVELES.read_text(encoding="utf-8"), lines="all")
    return [(int(at), name) for at, name in _RUNG.findall(source)]


def test_the_reader_found_the_table() -> None:
    """A regex that matches nothing agrees with everything (#196)."""
    assert NIVELES.exists(), f"{NIVELES.name} moved: point this cross at where it went"
    ladder = _web_ladder()
    assert len(ladder) >= 3, f"only {len(ladder)} rungs were read out of {NIVELES.name}"


def test_the_two_ladders_are_the_same_ladder() -> None:
    """Order included: `nextLevel` is a `find` over this array, so a rung out of
    order answers with a level somebody has already passed."""
    assert _web_ladder() == [(at, name) for at, name in LEVELS], (
        f"{NIVELES.name} and `aerset_domain.spots::LEVELS` disagree.\n"
        f"  web:    {_web_ladder()}\n"
        f"  domain: {list(LEVELS)}\n"
        "The API serves `level_name` out of the domain tuple, so the screen would "
        "promise a rung that never arrives — with no error anywhere. Edit the two "
        "together, which is what the header of that file has been asking for"
    )


def test_the_thresholds_only_go_up() -> None:
    """A property of the ladder itself, on the side that owns it. `level_for`
    keeps the LAST rung whose threshold is reached, so a table that is not
    ascending silently hands out the wrong level and `nextLevel` — a `find` —
    would answer with one already passed."""
    thresholds = [at for at, _ in LEVELS]
    assert thresholds == sorted(set(thresholds)), f"the ladder is not ascending: {thresholds}"
    assert thresholds[0] == 0, "the first rung has to start at zero: nobody begins levelless"


def test_the_cross_probe_bites() -> None:
    """Built out of text rather than by editing the tree, so it always runs."""
    moved = _RUNG.findall("{ at: 50, name: 'Explorador' }, { at: 150, name: 'Cartografo' }")
    assert moved == [("50", "Explorador"), ("150", "Cartografo")], (
        "the reader no longer sees the shape it crosses"
    )
    assert [(int(at), name) for at, name in moved] != [(at, name) for at, name in LEVELS[1:3]], (
        "an accent dropped from a rung name has to be a difference: it is the "
        "cheapest way for these two tables to part"
    )
