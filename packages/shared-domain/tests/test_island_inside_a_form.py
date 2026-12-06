# SPDX-License-Identifier: AGPL-3.0-or-later
"""An island mounted INSIDE a `<form>` cannot open another one (issue #211).

`/studio/spots/nuevo` had carried a `<form>` inside another one since day one: the
place search of `SpotPicker` was a form, and that island is mounted in the middle
of the creation form. Invalid HTML, and **it gave no error at all**: the browser
swallows the nesting while parsing the served HTML and React hydrates the node as
it is, so the screen works and the reviews pass.

What is on the other side is not a standards detail. A `<button>` with no `type`
inside a form IS its submit button, and an Enter in an `<input>` fires the IMPLICIT
submission of the form containing it: as soon as the browser —or a version of
React, or a layout change— associates the search button with the outer form,
searching for a village publishes the half-filled spot. «Publishing by accident»
one click away.

## Why this is derived and not written in a list

The signal is not «no island carries a `<form>`» —there are four that carry one
with every right, because nobody puts them inside a form—: it is the CROSS. The
`<form>…</form>` blocks of each `.astro` are searched for, the components appearing
inside them are noted, and those —and only those— are required not to open another
one. That way a new island placed inside a form tomorrow is checked without anybody
remembering to write it down anywhere.

**Comments are stripped before looking**, and it is not cosmetic: `CamposVolar`
—which IS mounted inside a form— explains in its header that «no rellena un
`<form>`», and a textual signal that could not tell prose from code would accuse it
for saying exactly the right thing. The first version of this test did. The one who
strips them is `test_comment_stripping.py`, the only one in the repository since
issue #214.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import strip_comments

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
APLICACIONES = (ROOT / "apps" / "web" / "src",)

#: A `<form …>` with its closing tag. Forms do not nest in valid HTML —which is
#: exactly what is being checked— so there is no need to count levels.
FORM = re.compile(r"<form\b.*?</form>", re.S)

#: A component in an Astro template: initial capital.
COMPONENTE = re.compile(r"<([A-Z][A-Za-z0-9_]*)")

#: Islands that open a `<form>` while being inside another. **Empty, and it may
#: only shrink**: every entry would be invalid HTML in production waiting for
#: somebody to turn it into an accidental submission.
NESTED_WITH_REASON: dict[str, str] = {}


def _islands(root: Path) -> dict[str, Path]:
    return {p.stem: p for p in (root / "components").rglob("*.tsx")}


def _cruce() -> list[tuple[str, str]]:
    """(page, island) for every component mounted inside a `<form>`."""
    found_ones: list[tuple[str, str]] = []
    for root in APLICACIONES:
        if not root.exists():  # pragma: no cover - environment guard
            continue
        islands = _islands(root)
        for astro in sorted(root.rglob("*.astro")):
            for block in FORM.finditer(astro.read_text(encoding="utf-8")):
                for label in sorted(set(COMPONENTE.findall(block.group(0)))):
                    if label in islands:
                        found_ones.append((str(astro.relative_to(ROOT)), label))
    return found_ones


def test_the_query_finds_something():
    """A cross that crosses nothing is green for ever and measures nothing.

    The same discipline as the probe of `test_validated_constraints.py`: before
    asserting that no island is wrong, one has to prove that real islands are being
    looked at. Today there are at least three (`Combobox`, `SpotPicker` and
    `CamposVolar`).
    """
    assert len({island for _, island in _cruce()}) >= 3


@pytest.mark.parametrize("page,island", _cruce(), ids=lambda v: v.replace("/", "·"))
def test_an_island_inside_a_form_does_not_open_another(page: str, island: str):
    path = next(
        _islands(root)[island]
        for root in APLICACIONES
        if root.exists() and island in _islands(root)
    )
    source = strip_comments(path.read_text(encoding="utf-8"))
    if "<form" not in source:
        return
    reason = NESTED_WITH_REASON.get(island)
    assert reason, (
        f"{island} opens a <form> and mounts inside the one in {page}: it is invalid HTML "
        'and raises no error at all. A div with a `type="button"` button does the same '
        "without being able to submit the outer form."
    )
