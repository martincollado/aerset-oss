# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job board's zone vocabulary, crossed over the three places that spend it.

Sibling of `test_document_categories.py` and of `test_document_kinds.py`, and it
exists for the same reason and by the same method: a vocabulary written in three
languages cannot be imported into itself, so what stops the three copies parting
is a test that reads all three from a floor above the applications.

## Why there are three copies at all, which is the question worth answering

The owner's decision of 2026-08-17 is that the zone of a posting is the
AUTONOMOUS COMMUNITY, from the nineteen that already exist for the MIR form.
Those nineteen live in `apps/web/src/lib/forms.ts`, which is TypeScript. Three
constraints then close every door to a single source:

- `packages/shared-domain` **may not import from `apps/*`** (a hard rule of
  `CLAUDE.md`), and it could not import TypeScript in any case.
- **A migration does not import from the domain.** The domain moves; a migration
  has to go on applying identically to a database that already ran it. That is
  written in 0084 and in 0093 and it is why the `CHECK` carries its own copy.
- And a **`CHECK` is what makes the frontier real**: with the vocabulary only in
  Python, a direct write — the way `scripts/rls_query_audit.py` got a document
  filed under a folder that does not exist — puts a region nobody can filter by
  into a community table.

So: three copies, and the cross is the price. What this file buys is that the
copies cannot part without the suite going red.

## What each one breaking costs

- **`forms.ts` short of the others**: a community exists in the database and the
  publishing dropdown never offers it. Silent — nobody publishes from there and
  nobody knows why.
- **The domain short of the `CHECK`**: `check_region` accepts what the database
  refuses, i.e. a 500 with constraint vocabulary in it on the publishing form.
- **The `CHECK` short of the domain**: the opposite and worse — a value the API
  validates and the database accepts, on a column the board filters by, so a
  posting is published into a region that no filter reaches.

## The blind spot, written rather than discovered

The migration half is read with `ast`, so it is anchored on the NAME `_REGIONS`.
Renaming that constant fails here loudly, which is the right direction; a rewrite
that keeps the name and stops using it in the `CHECK` would pass, and only the
database catches that — which is why `test_job_board_rls.py` publishes with a
real value and the width check below exists.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from aerset_domain.job_board import (
    OFFERABLE_OPERATED_BY,
    REGION_COLUMN_WIDTH,
    REGIONS,
    REQUESTABLE_SLOTS,
    OperatedBy,
    slot_key,
)

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
FORMS_TS = ROOT / "apps" / "web" / "src" / "lib" / "forms.ts"
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0093_job_board.py"

_SPAIN_REGIONS = re.compile(r"export const SPAIN_REGIONS = \[(.*?)\n\] as const;", re.DOTALL)
_ENTRY = re.compile(r"'([^']+)'")


def _web_regions() -> list[str]:
    block = _SPAIN_REGIONS.search(FORMS_TS.read_text(encoding="utf-8"))
    assert block, "SPAIN_REGIONS changed shape in forms.ts"
    return _ENTRY.findall(block.group(1))


def _migration_constant(name: str) -> list[str]:
    """A tuple of string literals out of the migration, read with `ast`.

    Read and never imported: importing a migration would run its module-level
    code and tie this test to Alembic's environment for a list of strings.
    """
    module = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in module.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return [ast.literal_eval(e) for e in node.value.elts]  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
    raise AssertionError(f"{name} is no longer a tuple literal in 0093")


def test_the_three_copies_of_the_communities_say_the_same_thing():
    """Value for value AND in the same order.

    The order is the order of the publishing dropdown and of the board's filter,
    so a list that agrees as a set and not as a sequence is a screen whose
    options move around between deploys.
    """
    assert list(REGIONS) == _web_regions(), "forms.ts and job_board.py disagree on the communities"
    assert list(REGIONS) == _migration_constant("_REGIONS"), (
        "the `CHECK` of 0093 and job_board.py disagree on the communities"
    )


def test_there_are_nineteen_and_they_are_the_ones_the_MIR_form_uses():
    """Nineteen is not a round number: it is what the government dropdown has.

    Pinned so that «adding a region» has to be a deliberate act in three files
    rather than a typo that silently widens a public vocabulary.
    """
    assert len(REGIONS) == 19
    assert len(set(REGIONS)) == 19


def test_no_community_exceeds_the_columns_width():
    """`region` is `varchar(100)`; a longer value comes back as a 500."""
    assert max(len(region) for region in REGIONS) <= REGION_COLUMN_WIDTH


def test_the_slots_a_posting_can_ask_for_are_the_same_in_both_copies():
    """The requestable slots, which are DERIVED here and transcribed there."""
    assert sorted(slot_key(s) for s in REQUESTABLE_SLOTS) == sorted(
        _migration_constant("_REQUESTABLE_SLOTS")
    )


def test_the_platform_is_in_the_vocabulary_and_is_not_offerable():
    """Issue #157's lesson the other way round, pinned in BOTH directions.

    The value is in the database `CHECK` — so switching it on some day is a
    decision and not a migration over a `CHECK`ed column of a `FORCE`d table —
    and it is NOT in what a form may offer. Switching it on means deleting this
    test by hand, and that deletion is the conversation.
    """
    assert sorted(o.value for o in OperatedBy) == sorted(_migration_constant("_OPERATED_BY"))
    assert OperatedBy.PLATFORM not in OFFERABLE_OPERATED_BY
    assert set(OFFERABLE_OPERATED_BY) == {OperatedBy.PRODUCTION_COMPANY, OperatedBy.PILOT}


def test_the_cross_is_not_green_by_vacuity():
    """The probes, and they are half the value of the file.

    A textual sweep whose expression finds nothing is green for ever and measures
    nothing — the failure this repository has paid for with the empty
    `on.push.paths` of #196 and the blind comment stripper of #214. So each
    reader is fed a source it HAS to reject next to one it has to accept.
    """
    maimed = "export const SPAIN_REGIONS = [\n  'Cantabria',\n] as const;"
    block = _SPAIN_REGIONS.search(maimed)
    assert block and _ENTRY.findall(block.group(1)) == ["Cantabria"]
    assert _ENTRY.findall(block.group(1)) != list(REGIONS)

    # And the migration reader has to find something in the real file, or every
    # cross above would be comparing a list with itself.
    assert _migration_constant("_REGIONS")
    assert _migration_constant("_REQUESTABLE_SLOTS")
    assert _migration_constant("_OPERATED_BY")
