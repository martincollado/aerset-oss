# SPDX-License-Identifier: AGPL-3.0-or-later
"""A single alembic head, and contiguous numbering (issue #202).

It really happened in wave 19: two agents hung migrations off the same parent
and `alembic upgrade head` started answering **Multiple head revisions**. It was
caught by running it on a laptop, not in the pipeline — and the failure is one of
the expensive ones: the migration Job is an ArgoCD PreSync hook, so with two
heads **the whole deployment gets stuck**, not only the migration. And there is
no signal beforehand: the repo compiles, the tests pass, the overlays render.
The two migrations are valid on their own.

It lives in shared-domain on purpose: the CI's `python` job carries no path
filter (its header says why), so this runs on EVERY push — which is what a
deployment guard needs. It touches no database: alembic reads the file tree.

Contiguity is the cheap second half: the numbers are handed out to agents in
advance and twice in two days a gap was left (0075/0076 of the first batch). A
gap breaks nothing —alembic goes by the chain, not by the name— but it invites
the question of whether a migration is missing, and the question is answered here
instead of in a deployment.
"""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]
VERSIONS = ROOT / "apps" / "api" / "alembic" / "versions"


def _script_dir(path: Path) -> ScriptDirectory:
    cfg = Config()
    cfg.set_main_option("script_location", str(path.parent))
    cfg.set_main_option("version_locations", str(path))
    return ScriptDirectory.from_config(cfg)


def _cabezas(path: Path) -> list[str]:
    return list(_script_dir(path).get_heads())


def test_there_are_migrations_to_check():
    """Anti-vacuity (the issue's «hecho cuando»): if the path changes and this
    stops finding files, it has to fall instead of staying green for ever —
    #196's guardrail lesson."""
    files = sorted(VERSIONS.glob("[0-9]*.py"))
    assert len(files) >= 50, (
        f"Only {len(files)} migrations in {VERSIONS}. Either the path changed or "
        "somebody deleted history; both have to be seen in a diff."
    )


def test_a_single_head():
    cabezas = _cabezas(VERSIONS)
    assert len(cabezas) == 1, (
        f"alembic has {len(cabezas)} heads: {cabezas}. Two migrations "
        "hang off the same parent — `alembic upgrade head` will refuse and the ArgoCD "
        "PreSync hook will jam the ENTIRE deployment. Chain them "
        "(one's down_revision points at the other) before pushing."
    )


def test_contiguous_numbering():
    numbers = sorted(
        int(m.group(1)) for f in VERSIONS.glob("[0-9]*.py") if (m := re.match(r"^(\d{4})_", f.name))
    )
    gaps = [f"{a:04d}→{b:04d}" for a, b in pairwise(numbers) if b != a + 1]
    assert not gaps, (
        f"The numbering has gaps: {gaps}. It breaks nothing (alembic follows "
        "the chain), but a gap invites the question of whether a migration is missing "
        "— renumber the new one to the first free number, as was done with "
        "0074/0075 in the first batch."
    )


def test_the_probe_sees_two_heads(tmp_path):
    """The probe that goes red on purpose: a detector that has never seen the
    failure it hunts measures nothing (test_validated_constraints's discipline).
    """
    plantilla = (
        "revision = {rev!r}\n"
        "down_revision = {down!r}\n"
        "branch_labels = None\n"
        "depends_on = None\n\n"
        "def upgrade():\n    pass\n\n"
        "def downgrade():\n    pass\n"
    )
    (tmp_path / "0001_raiz.py").write_text(plantilla.format(rev="0001", down=None))
    (tmp_path / "0002_a.py").write_text(plantilla.format(rev="0002a", down="0001"))
    (tmp_path / "0003_b.py").write_text(plantilla.format(rev="0003b", down="0001"))
    assert len(_cabezas(tmp_path)) == 2, "the probe was meant to see TWO heads and did not"
