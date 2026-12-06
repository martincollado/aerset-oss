# SPDX-License-Identifier: AGPL-3.0-or-later
"""The role vocabulary, written in three places (issue #114).

Same method as `test_document_kinds.py` and for the same reason: a test is the
only place in the repository that has Python's enum, the web's dropdown and the
migration's `CHECK` in front of it. And what drifts here is not a label:

- If the web offers a role the enum does not have, assigning somebody answers
  422 and the observer cannot be recorded.
- If 0068's `CHECK` falls short, the database rejects an assignment the product
  considers valid — in production and only there.
- And the role decides what paperwork is demanded of whom: `PILOT` is the only
  one whose qualification enters the dossier's verdict (`PERSONAL_SLOTS`).

The migration's copy cannot be avoided by reading the enum from it: a migration
is a snapshot of the schema on a date. That is why it is checked, not shared.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.enums import CrewRole

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
FORMS_TS = ROOT / "apps" / "web" / "src" / "lib" / "forms.ts"
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0068_crew_and_operators.py"

_ROLES_BLOCK = re.compile(r"export const CREW_ROLES = \[(.*?)\n\] as const;", re.DOTALL)
_PAR = re.compile(r"\['(\w+)', '([^']*)'\]")


def _roles_de_la_web() -> list[tuple[str, str]]:
    block = _ROLES_BLOCK.search(FORMS_TS.read_text(encoding="utf-8"))
    assert block, "CREW_ROLES has changed shape in forms.ts"
    return _PAR.findall(block.group(1))


def test_the_web_offers_exactly_the_domain_roles():
    assert [value for value, _ in _roles_de_la_web()] == [r.value for r in CrewRole]


def test_the_labels_are_in_spanish_and_not_in_caps():
    """The caps are put there by the CSS, never by the source text.

    `DESIGN.md` writes it down as accessibility and not as style: a screen
    reader decides whether to spell out or pronounce a word according to how it
    is written. And it also breaks copy-and-paste for whoever is filling in the
    Ministry's form with what they see.
    """
    for _, label in _roles_de_la_web():
        assert label != label.upper(), label


def test_the_0068_check_covers_the_whole_vocabulary():
    """Neither too much nor too little. Too little rejects a valid assignment;
    too much lets in a value the product no longer knows how to read."""
    source = MIGRATION.read_text(encoding="utf-8")
    block = re.search(r"ROLES = \((.*?)\)", source, re.DOTALL)
    assert block
    assert set(re.findall(r'"(\w+)"', block.group(1))) == {r.value for r in CrewRole}


def test_the_migration_does_not_import_the_enum():
    """The copy is deliberate and has to stay that way.

    If 0068 read `aerset_domain.enums`, retiring a role tomorrow would rewrite
    what that migration said yesterday — and an applied migration is history,
    not live code. Same rule as 0066.

    The signal is the import STATEMENT and not the bare name: the migration's
    header explains precisely this decision and has to be able to name it. It is
    the opposite of `test_money_authority.py`, where the signal IS textual
    because what is chased there is that the tariff stops being inside the
    module, comments included.
    """
    source = MIGRATION.read_text(encoding="utf-8")
    importaciones = [
        line for line in source.splitlines() if re.match(r"\s*(from|import)\s+aerset_domain", line)
    ]
    assert importaciones == []
