# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who made a repair, written in three places (issue #113).

Same method as `test_crew_roles.py` and `test_document_kinds.py`: a test is the
only place in the repository that has the Python enum, the web's dropdown and the
migration's `CHECK` in front of it at once. And here what drifts apart is not a
label:

- If the web offers a value the enum does not have, recording a breakdown answers
  422 exactly when somebody is recording something that broke.
- If 0072's `CHECK` falls short, the database rejects a row the product considers
  valid — in production and only there.
- And `CREW` is not just another label: it is the only value that ties the row to
  a PERSON's record, with the foreign key and the deletion brake that come behind
  it. A fourth value slipping in without that half thought through would leave a
  third party's data hanging with no route to erase it.

This file also checks both halves of the coherence `CHECK`, which are what stops
the invisible state: a repair marked as the operator's with a person linked that
no screen would show.
"""

from __future__ import annotations

import re
from pathlib import Path

from aerset_domain.enums import RepairedBy

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
FORMS_TS = ROOT / "apps" / "web" / "src" / "lib" / "forms.ts"
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0072_repairs.py"

_BLOCK = re.compile(r"export const REPAIRED_BY = \[(.*?)\n\] as const;", re.DOTALL)
_PAR = re.compile(r"\['(\w+)', '([^']*)'\]")


def _values_from_the_web() -> list[tuple[str, str]]:
    block = _BLOCK.search(FORMS_TS.read_text(encoding="utf-8"))
    assert block, "REPAIRED_BY has changed shape in forms.ts"
    return _PAR.findall(block.group(1))


def test_the_web_offers_exactly_the_domains_values():
    assert [value for value, _ in _values_from_the_web()] == [v.value for v in RepairedBy]


def test_the_labels_are_in_spanish_and_not_in_caps():
    """The caps are set by the CSS, never by the source text (`DESIGN.md`)."""
    for _, label in _values_from_the_web():
        assert label != label.upper(), label


def test_the_0072_check_covers_the_whole_vocabulary():
    """Neither too much nor too little."""
    source = MIGRATION.read_text(encoding="utf-8")
    block = re.search(r"QUIEN = \((.*?)\)", source, re.DOTALL)
    assert block
    assert set(re.findall(r'"(\w+)"', block.group(1))) == {v.value for v in RepairedBy}


def test_the_coherence_is_enforced_in_BOTH_directions():
    """`(repaired_by = X) = (column IS NOT NULL)`, not a plain «if X then».

    The obvious half is that a `CREW` with no person is invalid. The one that gets
    forgotten is the opposite: a repair marked as the OPERATOR's with a person
    linked would store a third party's data where no screen shows it and no route
    deletes it. The equality closes both at once, and that is why the test looks
    for the `=` and not for the `OR`.
    """
    source = MIGRATION.read_text(encoding="utf-8")
    assert "(repaired_by = 'CREW') = (crew_member_id IS NOT NULL)" in source
    assert "(repaired_by = 'WORKSHOP') = (workshop IS NOT NULL" in source


def test_the_migration_does_not_import_the_enum():
    """The copy is deliberate and has to stay that way: a migration is a snapshot
    of the schema on a date, not living code. Same rule as 0066 and 0068."""
    source = MIGRATION.read_text(encoding="utf-8")
    importaciones = [
        line for line in source.splitlines() if re.match(r"\s*(from|import)\s+aerset_domain", line)
    ]
    assert importaciones == []


def test_a_repair_does_not_write_the_weight_nor_the_class_marking():
    """The signal is TEXTUAL and chases the same thing `test_money_authority.py`
    does.

    `weight_g` and `eas_class` are read by the permission engine and have a single
    writer —`routes/equipment.py`, which also DERIVES `specs_source`—. A repair
    that touched them would be a second path to a legal verdict with the
    provenance computed by whoever does not compute it, and it would produce no
    error: the row would be stored and the dossier would keep saying `CATALOG`.

    `affects_specs` is the checkbox that leaves the statement written down and
    puts the correction one click away where it is corrected. That it exists is
    exactly what makes writing the numbers here unnecessary, so its presence is
    demanded in the same test.

    **The signal is the ASSIGNMENT and not the bare name**, the other way round
    from `test_money_authority.py` and for a concrete reason: that route's header
    explains precisely this decision and has to be able to name both columns to
    explain it. What it cannot do is write them.
    """
    path = ROOT / "apps" / "api" / "src" / "aerset_api" / "routes" / "repairs.py"
    source = path.read_text(encoding="utf-8")
    escrituras = re.findall(r"^[^#]*\b(weight_g|eas_class|specs_source)\s*=[^=]", source, re.M)
    assert escrituras == [], escrituras
    assert "affects_specs" in source
