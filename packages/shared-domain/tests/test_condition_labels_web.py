# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every condition the engine knows has a NAME on the screen that shows it.

Same method as `test_document_kinds.py` and `test_plan_limits_web.py`: a test is
the only place in the repository with the Python set and the TypeScript table in
front of it at once.

## What went wrong, measured (wave 66)

`permits/engine.py::KNOWN_CONDITION_KEYS` has seven entries and
`/studio/normativa`'s `CONDITION_LABELS` had six. Its `describe()` falls back to
the raw key, so the global class-marking rule printed

    Entorno: URBAN · unmarked_drone_over_250g

on the ONE screen whose job is telling a customer which paperwork applies to
them: an English identifier next to a bare enum value, in a compliance product.
Nothing failed — the rule worked perfectly and the sentence explaining it did
not exist.

## Why the fallback stays anyway

`describe()` still answers the raw key for something it does not know, and that
is deliberate: it is louder than a blank, and it is the string somebody
transcribes when they come to ask about it (the argument `labelIn` already
carries). What this file removes is the possibility of that fallback being
reached by a key the engine ships with — an eighth condition arrives with its
sentence or the tree goes red.

## The blind spot, written because it is real

The signal is TEXTUAL over one table in one file, so a second screen that
described conditions its own way would not be seen from here. There is exactly
one today, and `test_the_labels_live_in_ONE_screen` is what keeps that true.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.permits.engine import KNOWN_CONDITION_KEYS

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
SCREEN = ROOT / "apps" / "web" / "src" / "pages" / "studio" / "normativa" / "index.astro"

_TABLE = re.compile(
    r"const CONDITION_LABELS: Record<string, string> = \{(.*?)\n\};",
    re.DOTALL,
)
#: `min_weight_g: copy.conditions.minWeight,` — the key is what is crossed; the
#: catalogue entry beside it is checked only for not being a literal.
_ENTRY = re.compile(r"\n\s{2}(\w+):\s*([^,\n]+),")


def _labelled_keys() -> dict[str, str]:
    block = _TABLE.search(SCREEN.read_text(encoding="utf-8"))
    assert block, "CONDITION_LABELS is no longer in /studio/normativa, or changed shape"
    return {k: v.strip() for k, v in _ENTRY.findall(block.group(1))}


def test_every_condition_the_engine_knows_has_a_sentence() -> None:
    labelled = _labelled_keys()
    missing = KNOWN_CONDITION_KEYS - labelled.keys()
    assert not missing, (
        f"{sorted(missing)} would be printed as raw keys on /studio/normativa. "
        "Add the sentence to `studioRules.conditions` in es.ts and en.ts and map "
        "it in CONDITION_LABELS."
    )


def test_the_screen_does_not_name_a_condition_the_engine_dropped() -> None:
    """The other direction, which is cheap and catches a rename.

    A label left behind after a key is renamed is dead copy that reads as
    supported, and the screen would quietly go back to printing the raw new key.
    """
    extra = _labelled_keys().keys() - KNOWN_CONDITION_KEYS
    assert not extra, f"{sorted(extra)} is not a condition the engine evaluates any more"


def test_the_sentences_come_from_the_CATALOGUE_and_are_not_written_here() -> None:
    """Issue #226's frontier, applied to this table.

    A literal here is a sentence that only exists in one language, on a screen
    the studio serves in two.
    """
    written_in_place = {
        key: value for key, value in _labelled_keys().items() if not value.startswith("copy.")
    }
    assert not written_in_place, (
        f"{sorted(written_in_place)} is written into the screen instead of coming "
        "from `copy.conditions`, so it exists in one language only"
    )


def test_the_labels_live_in_ONE_screen() -> None:
    """The blind spot above, pinned.

    This file crosses ONE table. A second screen describing conditions its own
    way would drift without anything going red, so a second `CONDITION_LABELS`
    is the signal to widen this check rather than to copy the table.
    """
    tree = ROOT / "apps" / "web" / "src"
    holders = sorted(
        path.relative_to(ROOT).as_posix()
        for path in tree.rglob("*")
        if path.is_file()
        and path.suffix in {".astro", ".ts", ".tsx"}
        and "CONDITION_LABELS" in path.read_text(encoding="utf-8")
    )
    assert holders == [SCREEN.relative_to(ROOT).as_posix()], (
        f"conditions are now named in {holders}; this cross-check reads only the first"
    )
