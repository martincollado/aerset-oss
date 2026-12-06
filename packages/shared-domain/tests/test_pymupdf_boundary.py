# SPDX-License-Identifier: AGPL-3.0-or-later
"""PyMuPDF (AGPL-3.0 or Artifex commercial) may only live in the worker process (#613, licence review).

Cloud (`aerset_cloud`, private) must never share a process with it: combining private code with an AGPL
library in one program is the situation a commercial Artifex licence exists for. The worker is the only
package that depends on PyMuPDF today and it does not depend on `aerset-cloud`; this pins both halves.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PYMUPDF_USERS = {"apps/worker"}


def _declares(pyproject: Path, name: str) -> bool:
    return (
        re.search(rf'"{re.escape(name)}[\[<>=~! ,"]', pyproject.read_text(encoding="utf-8"))
        is not None
    )


def test_only_the_worker_depends_on_pymupdf() -> None:
    users = {
        str(p.parent.relative_to(ROOT))
        for p in list(ROOT.glob("apps/*/pyproject.toml"))
        + list(ROOT.glob("packages/*/pyproject.toml"))
        if _declares(p, "pymupdf") or _declares(p, "pymupdf4llm")
    }
    assert users <= PYMUPDF_USERS, (
        f"PyMuPDF (AGPL) declared outside the worker: {sorted(users - PYMUPDF_USERS)}"
    )


def test_the_worker_does_not_load_cloud() -> None:
    worker = ROOT / "apps" / "worker"
    assert not _declares(worker / "pyproject.toml", "aerset-cloud")
    offenders = [
        str(p.relative_to(ROOT))
        for p in (worker / "src").rglob("*.py")
        if re.search(r"^\s*(from|import)\s+aerset_cloud\b", p.read_text(encoding="utf-8"), re.M)
    ]
    assert not offenders, (
        f"the worker imports aerset_cloud (shares a process with PyMuPDF): {offenders}"
    )
