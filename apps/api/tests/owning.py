# SPDX-License-Identifier: AGPL-3.0-or-later
"""`owning_factory` reaches the API suite WITHOUT a second copy of it, and the
STORE gets an owner too.

The two shapes that make a test own its rows live in `apps/worker/tests/conftest.py`
and the reason they live in ONE file is written there: two copies of «remember the
studio, remove it by id, let the cascade do the rest» are two definitions that drift,
and the drift shows up as a suite that cleans a table the product no longer has.

The API tree cannot simply import it, because `apps/api/tests` is not a package and
`apps/worker/tests` is — `apps/worker/tests/__init__.py` is what makes the canonical
file import as `tests.conftest`, and that path is only on `sys.path` when the worker
tree is being collected too. So `pytest apps/api/tests/test_billing.py` on its own
would not find it. This module puts `apps/worker` on the path and re-exports the three
names, which is four lines against a copy of a hundred.

**The dotted name is the SAME one pytest gives that file** when it loads it as the
worker tree's `conftest`, and the file is the same file, so there is one module object
either way round: whoever imports it second finds it in `sys.modules` and reuses it.
Two different files under one name is the failure this would have — and it is the
failure pytest itself reports, loudly, as an import mismatch.

There is no `tests` package anywhere else in this repository (`apps/api/tests`,
`apps/backoffice-api/tests` and `packages/shared-domain/tests` have no `__init__.py`),
so the name resolves to exactly one place.

## And the second axis, which `Owned` deliberately does not know about

`forget` removes ROWS. A studio's uploaded files are not rows: with
`STORAGE_BACKEND=local` — which is what a laptop runs — every upload writes under
`storage_local_dir` (`/tmp/aerset-documents`) in a directory named after the tenant,
and `DELETE FROM organization` cascades to `documents` and touches nothing on disk.

**Measured on 2026-09-12**, after wave 79 had already purged the database: **8.204
directories with 12.838 files and 55,8 MB** left under two prefixes — 7.664
`blackbox-…` from the black-box fixture of `test_dji_import_route.py` /
`test_replay_routes.py`, and 540 `manual-…` from `test_flight_manual_route.py`. Both
suites removed their studio and neither removed its files, so the pile grew by a
directory per test per run for four waves.

`forget_the_store` is that other half, and it lives HERE rather than in the worker's
`conftest.py` because the path is an API setting (`aerset_api.config`) and the worker
has no opinion about it. It is deliberately narrow: it removes the tree of ONE tenant
id, never a prefix and never the root, which is the same rule
`test_tests_own_their_rows.py` enforces for SQL.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

#: `apps/worker` — the directory the canonical `tests.conftest` hangs off.
_WORKER = str(Path(__file__).resolve().parents[2] / "worker")
if _WORKER not in sys.path:
    sys.path.insert(0, _WORKER)

import tests.conftest as _canonical  # noqa: E402
from tests.conftest import Owned, forget, owning_factory  # noqa: E402

#: And it is the file we meant. A `tests` package appearing in another app would make
#: this import silently pick up somebody else's fixtures, which is the one way a bridge
#: like this can go wrong without saying anything.
assert Path(_canonical.__file__ or "").resolve() == Path(_WORKER, "tests", "conftest.py"), (
    f"`tests.conftest` resolved to {_canonical.__file__}, not to the canonical "
    "apps/worker/tests/conftest.py — a second `tests` package is on sys.path"
)

__all__ = ["Owned", "forget", "forget_the_store", "owning_factory", "store_root"]


def store_root() -> Path:
    """Where an upload lands on this machine, read from the API's own settings.

    Read and not written down, because a test that hard-codes `/tmp/aerset-documents`
    goes on deleting that directory the day the default moves — and the default moving
    is exactly when nobody is looking.
    """
    from aerset_api.config import get_settings

    return Path(get_settings().storage_local_dir)


def forget_the_store(*tenant_ids: str) -> int:
    """Remove the local store directory of each of these studios. Returns the count.

    **One tenant id per call argument, never a prefix and never the root.** The
    argument has to be a single path segment, which is asserted rather than assumed:
    a `..` or a `/` here would be a `rmtree` somewhere nobody asked for, and this
    function runs in a fixture's teardown where nobody is reading the output.

    Missing is FINE and is not an error: with `STORAGE_BACKEND=gcs`, or in a test that
    uploaded nothing, there is no directory to remove. Silence there is the honest
    answer — what this function must never do is fail a green test on the way out.
    """
    root = store_root()
    removed = 0
    for tenant_id in tenant_ids:
        if not tenant_id or "/" in tenant_id or tenant_id in (".", ".."):
            raise ValueError(f"{tenant_id!r} is not a single path segment")
        tree = root / tenant_id
        # `resolve()` on both sides and a containment check: the guard above already
        # refuses the shapes that could escape, and this is the belt that survives
        # somebody relaxing it. A symlinked root is a laptop's business, not ours.
        if not tree.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"{tenant_id!r} escapes {root}")
        if tree.is_dir():
            shutil.rmtree(tree, ignore_errors=True)
            removed += 1
    return removed
