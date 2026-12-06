# SPDX-License-Identifier: AGPL-3.0-or-later
"""No screen asks with the browser's `confirm()`: a delete asks IN THE ROW.

`DESIGN.md` forbids `confirm()` — in a list where every row has the same button
in the same place, Enter walks through it unread — and on 2026-09-28 the owner,
using the studio in production, called the five that were left «una ui horrible
de la default del SO». They are `components/RowDelete.astro` now, a GET that
asks and a POST that deletes, and this keeps a sixth from appearing.

Comments are stripped first (the shared lexer of #214), so a file may still
explain what it replaced.
"""

from __future__ import annotations

import re

from test_comment_stripping import ROOT, strip_comments

WEB = ROOT / "apps/web/src"
#: `confirm(` called as the browser's global, in a handler or in code. A method
#: of our own (`copy.confirm`, `rowDeleteFor(l).confirm`) is preceded by a dot.
NATIVE = re.compile(r"(?<![\w.$])(?:window\.)?confirm\s*\(")


def _offenders(text: str) -> list[str]:
    return [m.group(0) for m in NATIVE.finditer(strip_comments(text, lines="all"))]


def test_no_screen_of_the_web_calls_the_browsers_confirm() -> None:
    found = {}
    for path in sorted(WEB.rglob("*")):
        if path.suffix not in {".astro", ".ts", ".tsx"} or ".test." in path.name:
            continue
        hits = _offenders(path.read_text(encoding="utf-8"))
        if hits:
            found[str(path.relative_to(ROOT))] = hits
    assert not found, (
        "A browser confirm() is back. Use components/RowDelete.astro (a link that "
        f"asks in the row, then a POST): {found}"
    )


def test_the_probe_sees_a_handler_and_ignores_a_method_and_a_comment() -> None:
    assert _offenders('<button onclick="return confirm(this.dataset.confirm)">')
    assert _offenders("if (window.confirm('¿Seguro?')) go();")
    assert not _offenders("const t = copy.confirm;\nrowDeleteFor(l).confirm")
    assert not _offenders("/* it was a browser `confirm()` */\nconst a = 1;")
