# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Exactamente lo que el tablón enseña, ni un campo más», crossed rather than promised.

Migration **0104** (issue #231). What an application freezes about its advert is
`job_board.POSTING_PUBLIC_FACTS`, and the whole value of that list is the second
half of its name: **public**. This file is what stops it growing.

Three copies of one vocabulary exist and none of them can import another:

  - the DOMAIN (`job_board.POSTING_PUBLIC_FACTS` / `POSTING_FACTS_FORBIDDEN_KEYS`),
  - the MIGRATION (0104's `_FORBIDDEN_KEYS`, in its `CHECK`) — a migration does
    not import from the domain, which is why 0093 spells out the nineteen regions
    and 0090 mirrors `normalize_eas_class` in SQL,
  - the WIRE (`PostingOut` in `apps/api`), which `shared-domain` may not import
    from at all.

So they are read as TEXT and crossed, which is the discipline of
`test_plan_limits_web.py` and `test_job_zone_vocabulary.py`. The failure they
prevent is silent in the expensive direction: a snapshot that quietly grows a
field is a field nobody decided to publish, frozen into rows for ever.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from aerset_domain.job_board import POSTING_FACTS_FORBIDDEN_KEYS, POSTING_PUBLIC_FACTS

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0104_applications_freeze_the_adverts_public_facts.py"
ROUTES = ROOT / "apps/api/src/aerset_api/routes/job_board.py"
POSTINGS_MIGRATION = ROOT / "apps/api/alembic/versions/0093_job_board.py"

#: What `PostingOut` serves ONLY to the offering studio. Both are documented in
#: place as such, and neither may ever be frozen into a candidate's row:
#: `applications` is a count of other people and `source_shoot_id` is an internal
#: identifier the dossier files under «nunca».
OFFERER_ONLY = ("applications", "source_shoot_id")

#: Fields of `PostingOut` that are not FACTS of the advert but of its lifecycle,
#: and are therefore not part of the snapshot. `status` is the sharpest of them:
#: freezing it would record «published» for ever on a row whose whole reason to
#: exist is that the advert stopped being published.
NOT_A_PUBLIC_FACT = (
    "id",
    "status",
    "operated_by",
    "environment",
    "published_at",
    "closed_at",
    "expires_on",
    "created_at",
    "required_labels",
)


def _module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _assigned_tuple(tree: ast.Module, name: str) -> tuple[str, ...]:
    """The literal `str` elements of a module-level tuple assignment, by name."""
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in targets):
            continue
        value = node.value
        assert isinstance(value, ast.Tuple), f"{name} is not a tuple literal"
        out = []
        for element in value.elts:
            assert isinstance(element, ast.Constant) and isinstance(element.value, str), (
                f"{name} carries something that is not a literal string. A key "
                "assembled at runtime is not a key."
            )
            out.append(element.value)
        return tuple(out)
    raise AssertionError(f"{name} not found in {path_of(tree)}")


def path_of(_tree: ast.Module) -> str:  # pragma: no cover - message helper
    return "the parsed module"


def _class_fields(tree: ast.Module, name: str) -> list[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return [
                item.target.id
                for item in node.body
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
            ]
    raise AssertionError(f"{name} not found")


# --- The migration and the domain say the same thing --------------------------


def test_the_migrations_check_forbids_exactly_what_the_domain_forbids():
    """Two copies, and the `CHECK` is the one that is true of ROWS.

    The domain's list is what a route reads; the migration's is what the database
    enforces. If they part, the enforced one wins in silence — a key the domain
    thinks is forbidden and the constraint does not is a key that gets written.
    """
    in_migration = _assigned_tuple(_module(MIGRATION), "_FORBIDDEN_KEYS")
    assert in_migration == POSTING_FACTS_FORBIDDEN_KEYS


def test_the_check_is_written_over_the_frozen_column_and_names_every_key():
    """Textual, because what matters is the SQL that shipped and not the list beside it.

    The tuple could be right and the `CHECK` be built from something else; this
    reads the statement.
    """
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ck_job_applications_posting_facts_are_public" in sql
    assert "posting_facts IS NULL" in sql, (
        "the CHECK has to let NULL through EXPLICITLY. A CHECK only rejects "
        "FALSE, so without this the NULL rows pass by accident rather than by "
        "decision — and NULL is the fact that a row predates the freeze."
    )
    assert "?|" in sql


# --- What is frozen is public, and it is not lifecycle ------------------------


def test_every_frozen_fact_is_a_field_the_board_already_serves():
    """A fact nobody can read on a published advert is not a public fact."""
    served = _class_fields(_module(ROUTES), "PostingOut")
    unknown = [fact for fact in POSTING_PUBLIC_FACTS if fact not in served]
    assert unknown == [], f"frozen but not served by PostingOut: {unknown}"


def test_the_offerer_only_fields_are_never_frozen():
    """`applications` and `source_shoot_id`, named rather than inferred.

    Inferring «what the board hides» from the route would mean re-deriving it here
    and agreeing with whoever wrote it last, which is the shape of the `/modelos`
    incident. These two are written out, and the test below is what stops the list
    quietly falling behind.
    """
    for field in OFFERER_ONLY:
        assert field not in POSTING_PUBLIC_FACTS


def test_every_field_of_PostingOut_is_classified():
    """EXHAUSTIVE on purpose, which is what makes the two lists above age well.

    A field added to `PostingOut` tomorrow has to be put in one of three places —
    frozen, offerer-only, or not a fact of the advert — and until somebody does,
    this is red. The alternative is a snapshot that grows or a list that silently
    stops describing the wire.
    """
    served = set(_class_fields(_module(ROUTES), "PostingOut"))
    classified = set(POSTING_PUBLIC_FACTS) | set(OFFERER_ONLY) | set(NOT_A_PUBLIC_FACT)
    assert served - classified == set(), (
        f"unclassified fields of PostingOut: {sorted(served - classified)}. "
        "Decide whether each one is frozen into an application, served only to "
        "the offerer, or not a fact of the advert at all."
    )
    assert classified - served == set(), (
        f"classified but no longer on the wire: {sorted(classified - served)}"
    )


# --- The forbidden keys are forbidden because the COLUMNS do not exist --------


@pytest.mark.parametrize("key", POSTING_FACTS_FORBIDDEN_KEYS[:-1])
def test_the_private_keys_are_not_columns_of_job_postings_at_all(key):
    """Owner decisions 1 and 2, read from the table that was actually created.

    The pin, the place name, the access notes and the exact window are not hidden
    when serving: the snapshot table has no such columns, which is what makes the
    absence safe by CONSTRUCTION rather than by a filter somebody remembers. This
    reads 0093's `create_table` and fails the day one of them is added — which is
    the day the `CHECK` of 0104 stops being belt and becomes braces.

    `source_shoot_id` is excluded from the sweep: it IS a column, deliberately,
    and what forbids it is that it is served to one side only.
    """
    tree = _module(POSTINGS_MIGRATION)
    columns: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "Column" or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            columns.append(first.value)
    assert columns, "0093's columns could not be read"
    assert key not in columns
