# SPDX-License-Identifier: AGPL-3.0-or-later
"""The alert criteria vocabulary, crossed over migration 0101 and the domain.

Sibling of `test_job_zone_vocabulary.py`, and it exists for the same reason: an
alert filters by the same two vocabularies the board publishes —the autonomous
community and the operation type— and migration 0101 `CHECK`s its own copy of
both, because a migration does not import from the domain (0084, 0093). This
crosses them so the copies cannot part.

## What breaking costs

- **The `CHECK` short of the domain**: `check_alert_regions` /
  `check_alert_operation_types` accept a value the database refuses, i.e. a 500
  with constraint vocabulary in it on the alert form.
- **The domain short of the `CHECK`**: the opposite — a value the API validates
  and the database accepts, so a person stores a criterion nothing on the board
  can ever match, and their alert silently never fires.

The migration half is read with `ast` and anchored on the constant NAMES
(`_REGIONS`, `_OPERATION_TYPES`); the same blind spot `test_job_zone_vocabulary`
writes down applies, and `test_job_alerts_rls.py` writes a real value against the
`CHECK` to cover it.
"""

from __future__ import annotations

import ast
from pathlib import Path

from aerset_domain.job_board import PUBLISHABLE_OPERATION_TYPES, REGIONS

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps" / "api" / "alembic" / "versions" / "0101_job_alerts.py"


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
    raise AssertionError(f"{name} is no longer a tuple literal in 0101")


def test_the_alert_regions_match_the_domain_value_for_value():
    """Value for value AND in the same order: it is the same vocabulary the board
    publishes, so a divergence is an alert that filters by a region no posting can
    carry (or the reverse)."""
    assert list(REGIONS) == _migration_constant("_REGIONS"), (
        "the `CHECK` of 0101 and job_board.REGIONS disagree on the communities"
    )


def test_the_alert_operation_types_match_the_domain():
    assert list(PUBLISHABLE_OPERATION_TYPES) == _migration_constant("_OPERATION_TYPES"), (
        "the `CHECK` of 0101 and job_board.PUBLISHABLE_OPERATION_TYPES disagree"
    )


def test_there_are_nineteen_communities_and_three_operation_types():
    """The counts are pinned so widening either vocabulary is a deliberate act in
    two files, not a typo that silently opens a public criterion."""
    assert len(_migration_constant("_REGIONS")) == 19
    assert len(_migration_constant("_OPERATION_TYPES")) == 3
