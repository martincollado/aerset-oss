# SPDX-License-Identifier: AGPL-3.0-or-later
"""The document-kind vocabulary, written in three places (issue #82).

Same method as `test_plan_limits_web.py` and `test_brand.py`, and for the same
reason: a test is the only place in the repository with the Python enum, the
web's select and the migration's `CHECK` in front of it. What gets out of sync
here is neither a colour nor a piece of text:

- If the web offers a kind the enum does not have, the upload answers 422 and
  whoever is filing their paper cannot file it.
- If the enum has a kind the web does not offer, that paper cannot be classified
  and ends up in a drawer — which is exactly the failure #82 came to fix.
- If the `CHECK` of 0066 falls short, the database rejects a row the product
  considers valid, in production and only there.

The migration's copy cannot be avoided by reading the enum from it: a migration
is a snapshot of the schema on a date. That is why it is checked, not shared.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.dossier import DOCUMENTS_BY_RULE, SLOT_LABEL
from aerset_domain.enums import (
    DOCUMENT_KINDS_BY_CATEGORY,
    UNSPECIFIC_DOCUMENT_KINDS,
    DocumentCategory,
    DocumentKind,
)

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
FORMS_TS = ROOT / "apps" / "web" / "src" / "lib" / "forms.ts"
#: **The migration that owns the `CHECK` TODAY, which is 0109 and no longer
#: 0066.** The constraint is rewritten whole each time the vocabulary grows —
#: PostgreSQL has no «add a value to a CHECK» — so what has to be crossed
#: against the enum is the LAST migration that wrote it. Pointing at 0066 for
#: ever would have made this test agree with a constraint the database no
#: longer has, which is the one way a cross-check can go green while lying.
#:
#: Moving this line is therefore part of adding a document kind, and the
#: assertion below is what makes forgetting it loud.
MIGRATION = (
    ROOT
    / "apps"
    / "api"
    / "alembic"
    / "versions"
    / "0109_an_occurrence_report_is_not_the_studios.py"
)

_KINDS_BLOCK = re.compile(
    r"export const DOCUMENT_KINDS = \{(.*?)\n\} as const;",
    re.DOTALL,
)
_FOLDER = re.compile(r"\n  (PILOT|FLIGHT_PERMIT): \[(.*?)\n  \],", re.DOTALL)
_PAR = re.compile(r"\['(\w+)', '([^']*)'\]")


def _kinds_from_the_web() -> dict[str, list[str]]:
    source = FORMS_TS.read_text(encoding="utf-8")
    block = _KINDS_BLOCK.search(source)
    assert block, "DOCUMENT_KINDS has changed shape in forms.ts"
    return {
        folder: [value for value, _ in _PAR.findall(body)]
        for folder, body in _FOLDER.findall(block.group(1))
    }


def test_the_web_offers_exactly_the_domains_kinds():
    web = _kinds_from_the_web()
    for folder, kinds in DOCUMENT_KINDS_BY_CATEGORY.items():
        assert web[folder.value] == [t.value for t in kinds], (
            f"forms.ts and enums.py do not match on {folder.value}"
        )


def test_the_check_of_the_latest_migration_covers_the_whole_vocabulary():
    """Neither too much nor too little. Too little rejects valid rows; too much
    lets through a value the product no longer knows how to read."""
    source = MIGRATION.read_text(encoding="utf-8")
    block = re.search(r"KINDS = \((.*?)\n\)", source, re.DOTALL)
    assert block
    in_migration = set(re.findall(r'"(\w+)"', block.group(1)))
    assert in_migration == {k.value for k in DocumentKind}


def test_no_kind_exceeds_the_columns_width():
    """`documents.kind` is `varchar(40)`, and a longer string travels all the way
    to PostgreSQL to come back as a 500 (`StringDataRightTruncationError`). Same
    trap as the titles of `test_portfolio_limits.py`."""
    assert max(len(k.value) for k in DocumentKind) <= 40


def test_every_folder_has_its_list_and_no_kind_is_left_loose():
    assert set(DOCUMENT_KINDS_BY_CATEGORY) == set(DocumentCategory)
    placed = {t for kinds in DOCUMENT_KINDS_BY_CATEGORY.values() for t in kinds}
    assert placed == set(DocumentKind), "there is a kind that cannot be chosen in any folder"


def test_the_unclassified_backs_no_rule():
    """The property that separates `UNCLASSIFIED` from `OTHER`, pinned on the map
    and not only on the behaviour: see `test_dossier.py` for the other side."""
    in_rules = {
        ranura for evidence in DOCUMENTS_BY_RULE.values() for p in evidence for ranura in p.slots
    }
    assert all(kind != DocumentKind.UNCLASSIFIED.value for _, kind in in_rules)


def test_every_kind_has_a_label_in_the_two_folders_where_it_exists():
    """A slot with no label is printed as `PILOT/INSURANCE` in a PDF somebody
    shows to an officer."""
    for folder, kinds in DOCUMENT_KINDS_BY_CATEGORY.items():
        for doc_kind in kinds:
            assert (folder.value, doc_kind.value) in SLOT_LABEL


def test_the_three_unspecific_values_are_still_three():
    """`UNSPECIFIC_DOCUMENT_KINDS` is the list of what does NOT state which paper
    it is.

    It can only shrink if one day more can be stated, and it cannot grow without
    a decision: every value in here is a paper the engine cannot use to
    distinguish anything.
    """
    imprecisos = {
        DocumentKind.QUALIFICATION,
        DocumentKind.STS_DECLARATION,
        DocumentKind.UNCLASSIFIED,
    }
    assert set(UNSPECIFIC_DOCUMENT_KINDS) == imprecisos
