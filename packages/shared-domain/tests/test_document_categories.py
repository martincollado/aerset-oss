# SPDX-License-Identifier: AGPL-3.0-or-later
"""The document FOLDER vocabulary, crossed over the three places that spend it.

Sibling of `test_document_kinds.py`, one floor up: that file pins the KIND of a
paper, this one pins the FOLDER it is filed in. They are not the same question
and they did not fail the same way — the kinds had a mirror, a `CHECK` and a
test since #82; the folders had two hand-written lists that nobody crossed.

## What this is here to stop (review #167, wave 35)

`/studio/documentos` built its groups from its OWN copy of the vocabulary
(`DOCUMENT_CATEGORIES` in `forms.ts`) and matched every row with
`d.category === key`. Anything outside those two keys fell through the filter:
not drawn, not downloadable, not deletable, **and no error anywhere**. There is
no second screen that lists documents, and the download endpoint hangs off an id
you can only read off that list, so such a paper existed and could be reached
from nowhere.

Measured against the local database on 2026-08-14, with one row filed under
`OPERATOR` — a folder this product does not have: `GET /v1/documents` answered 8
documents and the screen painted 7. `documents.category` was a bare `varchar(30)`
(migration 0012) and 0066 constrained only `kind`, so the database took any
string; `_validate_slot` refuses an unknown folder on upload, which left direct
writes as the way in — and a direct write is exactly what got in
(`scripts/rls_query_audit.py`, fixed in `bd97c6a`).

**Migration 0089 closed the database half on 2026-08-16** (`ck_documents_category`,
`NOT VALID` and `VALIDATE`d in the same migration; counted first with 0052's
switch, because `documents` is `FORCE` and the owner sees zero without it).
`apps/api/tests/test_document_category_check.py` pins that against the live
database with the `aerset_app` role. **It does not replace this file and this
file does not replace it**: a `CHECK` refuses a folder nobody named, and what is
below refuses a folder the three copies name differently — the screen half of
this bug survives a perfectly constrained column.

## The three places, and what each one breaking costs

- `DocumentCategory` (`packages/shared-domain/enums.py`) — the vocabulary. The
  API validates uploads against it and `dossier.py` keys its slots off it.
- `DOCUMENT_CATEGORIES` (`apps/web/src/lib/forms.ts`) — the same vocabulary with
  its Spanish labels. A folder missing here is a folder with no name and no
  group, which is the failure above.
- `pages/studio/documentos/index.astro` — the screen. It has to DERIVE its
  groups from the list above rather than write its own, which is issue #65's
  rule applied to a vocabulary instead of to a plan; and it has to draw whatever
  is filed outside the vocabulary anyway, because a vocabulary only covers what
  the vocabulary knows.

## The blind spot, written rather than discovered

The screen half is TEXTUAL, so it is anchored on names (`grouped`,
`unfiledCategories`) and on the absence of a hand-written literal. A rewrite that
keeps the behaviour and renames both anchors fails here loudly, which is the
right direction; a rewrite that keeps the anchors and drops the behaviour would
pass, and only the browser catches that. Same shape as
`test_money_authority.py`: the signal is a string, so the prose files too.

Same method as its neighbours — read the tree from a floor above the
applications (`shared-domain` may not IMPORT from `apps/*`, but a test may READ
it) and strip comments first, or the file that explains the trap next to its fix
would accuse itself.
"""

from __future__ import annotations

import re
from pathlib import Path

from test_comment_stripping import strip_comments

from aerset_domain.enums import DOCUMENT_KINDS_BY_CATEGORY, DocumentCategory

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
FORMS_TS = ROOT / "apps" / "web" / "src" / "lib" / "forms.ts"
SCREEN = ROOT / "apps" / "web" / "src" / "pages" / "studio" / "documentos" / "index.astro"

#: `documents.category` is `varchar(30)` since migration 0012. A longer value
#: travels all the way to PostgreSQL and comes back as a 500
#: (`StringDataRightTruncationError`) — the trap of `test_portfolio_limits.py`.
COLUMN_WIDTH = 30

_CATEGORIES_BLOCK = re.compile(
    r"export const DOCUMENT_CATEGORIES = \[(.*?)\n\] as const;",
    re.DOTALL,
)
_PAIR = re.compile(r"\['(\w+)', '([^']*)'\]")

#: The screen's list of groups. Anchored on the assignment and not on the file,
#: so the probes below can feed it a synthetic screen.
_GROUPED = re.compile(r"const grouped = \[(.*?)\n\];", re.DOTALL)

#: The branch that draws what is filed outside the vocabulary.
_UNFILED = re.compile(r"unfiledCategories\.map\(")


def _web_categories(source: str) -> list[tuple[str, str]]:
    block = _CATEGORIES_BLOCK.search(source)
    assert block, "DOCUMENT_CATEGORIES changed shape in forms.ts"
    return _PAIR.findall(block.group(1))


def _grouping(source: str) -> str | None:
    block = _GROUPED.search(source)
    return block.group(1) if block else None


def _derives_from_the_vocabulary(source: str) -> bool:
    block = _grouping(source)
    return block is not None and "DOCUMENT_CATEGORIES" in block


def _draws_what_is_outside(source: str) -> bool:
    block = _grouping(source)
    return block is not None and bool(_UNFILED.search(block))


def test_the_web_labels_exactly_the_domains_folders():
    """Value for value and in the same order, because the order is the order of
    the groups on screen and of the upload dropdown."""
    assert [value for value, _ in _web_categories(FORMS_TS.read_text(encoding="utf-8"))] == [
        category.value for category in DocumentCategory
    ], "forms.ts and enums.py disagree on DocumentCategory"


def test_every_folder_carries_a_label_and_a_list_of_kinds():
    """A folder with no label prints its raw enum value in the studio; a folder
    with no kinds renders a `<select>` with nothing in it."""
    labels = dict(_web_categories(FORMS_TS.read_text(encoding="utf-8")))
    for category in DocumentCategory:
        assert labels.get(category.value), f"{category.value} has no Spanish label"
        assert DOCUMENT_KINDS_BY_CATEGORY.get(category), f"{category.value} has no kinds"


def test_no_folder_exceeds_the_columns_width():
    assert max(len(category.value) for category in DocumentCategory) <= COLUMN_WIDTH


def test_the_screen_groups_by_the_vocabulary_and_not_by_a_list_of_its_own():
    """Issue #65's rule, on a vocabulary: the chain is one.

    Deriving is what makes a folder added to the enum tomorrow impossible to
    forget — it has to be named in `forms.ts` to have a label, and the cross
    above fails until it is.
    """
    source = strip_comments(SCREEN.read_text(encoding="utf-8"))
    assert _derives_from_the_vocabulary(source), (
        "the documents screen no longer derives its groups from DOCUMENT_CATEGORIES"
    )
    written_by_hand = [
        category.value for category in DocumentCategory if f"'{category.value}'" in source
    ]
    assert not written_by_hand, (
        f"the screen writes folder values of its own: {written_by_hand}. "
        "It has to read them from DOCUMENT_CATEGORIES, which mirrors DocumentCategory."
    )


def test_the_screen_draws_what_is_filed_outside_the_vocabulary():
    """The half that deriving does NOT buy.

    A vocabulary covers what the vocabulary knows, and this branch is what draws
    a row whose folder is in neither list. Since migration 0089 the database
    refuses to WRITE one — but the rows already there are what they are, and
    `forms.ts` can go short of the enum on its own, which is the case the cross
    above catches and this branch is what survives. Without it such a paper
    cannot be seen, downloaded or deleted from anywhere in the product.
    """
    source = strip_comments(SCREEN.read_text(encoding="utf-8"))
    assert _draws_what_is_outside(source), (
        "the documents screen dropped the group for rows filed outside the vocabulary; "
        "those papers become invisible with no error anywhere"
    )


def test_the_cross_is_not_green_by_vacuity():
    """The probes, and they are half the value of the file.

    A textual sweep whose expression finds nothing is green for ever and measures
    nothing — the failure this repository has already paid for with the empty
    `on.push.paths` of #196 and the blind comment stripper of #214. So each check
    is fed a source it HAS to reject, next to one it has to accept.
    """
    # 1 · A folder taken out of the web's list. This is the probe the review
    #     asked for: remove a category from what the screen groups by and the
    #     cross has to fall.
    maimed = "export const DOCUMENT_CATEGORIES = [\n  ['PILOT', 'x'],\n] as const;"
    assert [value for value, _ in _web_categories(maimed)] == ["PILOT"]
    assert [value for value, _ in _web_categories(maimed)] != [c.value for c in DocumentCategory]

    # 2 · A screen that writes its own list instead of deriving it.
    by_hand = "const grouped = [\n  { key: 'PILOT' },\n  { key: 'FLIGHT_PERMIT' },\n];"
    assert not _derives_from_the_vocabulary(by_hand)
    assert not _draws_what_is_outside(by_hand)

    # 3 · A screen that derives correctly and drops the residual group, which is
    #     exactly the state the tree was in before this wave.
    before = (
        "const grouped = [\n  ...DOCUMENT_CATEGORIES.map(([key, label]) => ({ key, label })),\n];"
    )
    assert _derives_from_the_vocabulary(before)
    assert not _draws_what_is_outside(before)

    # 4 · And the shape that has to pass, so a broken parser cannot report the
    #     whole tree as broken and be mistaken for a finding.
    fixed = (
        "const grouped = [\n"
        "  ...DOCUMENT_CATEGORIES.map(([key, label]) => ({ key, label })),\n"
        "  ...unfiledCategories.map((key) => ({ key })),\n"
        "];"
    )
    assert _derives_from_the_vocabulary(fixed)
    assert _draws_what_is_outside(fixed)
