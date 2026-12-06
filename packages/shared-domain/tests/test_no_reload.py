# SPDX-License-Identifier: AGPL-3.0-or-later
"""Nothing in the studio answers a save with `window.location.reload()`.

Issue **#257**, and the rule it pins is the owner's, written down in his own
memory: *tras crear/editar/borrar, refresco en vivo, nunca
`window.location.reload()`*.

## Why a reload is not «the simple option»

Because on this product it is the option that throws work away. The screen where
this was reported is `/studio/vuelos`, and at the moment a flight is created that
screen is holding: the record somebody just dropped in, the proposal read out of
it, the fields they corrected by hand, the panel they opened, the filter and the
order they set and the place they had scrolled to. A reload loses all of it and
gives back a page that looks finished. It is also the failure that HIDES itself —
the new row is there, so nothing looks broken; what was lost is only obvious to
the person who had typed something.

The shapes that replace it are already in the tree and each is a fact this file
does not have to assert: `pages/studio/vuelos/importar/vuelos.ts` re-reads the
list as JSON for the importer island, `pages/studio/vuelos/libro.astro` re-reads
the whole logbook as a fragment of HTML for the screen, and the label editor of a
row repaints the chips the server answered with.

## What is checked

Every file served from `apps/web/src` — pages, layouts, components and the
libraries under them, islands included — with its comments taken out first, which
is not a detail: **the two places the phrase appears today are both prose**
explaining why the reload is not there (`components/agent/AgentPanel.tsx` and
`pages/studio/vuelos/importar/vuelos.ts`). A sweep that accused them would be a
sweep somebody switches off. Taking them out is `strip_comments` and nothing else
since #259 — the second reader that lived here for a day is retired in
`_findings`, with the reason.

`location.reload(` is matched with or without its `window.`, because both are the
same call, and `document.location.reload()` with it. What it cannot see is a
reload reached indirectly —`const r = location.reload; r.call(location)`, or a
`location.href = location.href`— and that is written down rather than pretended
away: this catches the one somebody types when they are in a hurry, which is the
one that gets typed.

## The other half: what replaced the reload has to stay ONE thing

The fix for #257 re-renders the logbook twice — the page paints it and the
partial re-paints it — so the guard that matters after «no reload» is that both
mount the same component. Two tables that drift apart would be a worse bug than
the one this issue closed, and it would drift in silence: both would render.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_comment_stripping import ROOT, strip_comments

#: Everything the browser is served. Not just `pages/`: the reload that started
#: this issue would most naturally have been typed inside the importer island,
#: which lives in `components/`.
WEB = ROOT / "apps/web/src"

#: The extensions that end up in the browser. `.astro` is in because a `<script>`
#: in a page is browser code that happens to live in a template.
SERVED = ("*.astro", "*.ts", "*.tsx", "*.js", "*.jsx", "*.svelte", "*.vue")

#: `location.reload(`, however it is reached: bare, through `window.` or through
#: `document.`. The opening bracket is required so that the word in an identifier
#: (`reloadable`) is not a finding.
_RELOAD = re.compile(r"\b(?:window\.|document\.|self\.)?location\s*\.\s*reload\s*\(")

#: The two files of the fix, and the component they both have to mount. Named
#: rather than discovered: this is the invariant, and a sweep that looked for
#: «whoever mounts Logbook» would go green the day one of the two stopped.
LOGBOOK = "apps/web/src/components/flights/Logbook.astro"
LOGBOOK_USERS = (
    "apps/web/src/pages/studio/vuelos/index.astro",
    "apps/web/src/pages/studio/vuelos/libro.astro",
)

#: The floor of the sweep. A glob that stops matching is a file that is green for
#: ever (#196), and this one walks a tree that only grows.
MINIMUM_SERVED_FILES = 200


def _served() -> list[Path]:
    found: list[Path] = []
    for pattern in SERVED:
        found += WEB.rglob(pattern)
    return sorted(found)


def _relative(path: Path) -> str:
    return str(path.relative_to(ROOT))


def _findings(path: Path) -> list[re.Match[str]]:
    """Every reload in this file that is really CODE.

    ONE reader, and it is the repository's shared lexer (#214). `lines="all"` is
    asked for because in THIS sweep a `//` is always a comment: an `.astro`
    numeral is `// 04` and no numeral contains a call.

    **There used to be a second, coarser reader here and #259 retired it**, which
    is worth reading rather than just noticing in a diff. It was added on
    2026-09-09 because the lexer lost sync on
    `apps/web/src/components/agent/AgentPanel.tsx` — the JSDoc that says «A
    `window.location.reload()` here would lose the open conversation» came out of
    it intact — and that file is one of the two in the tree that explain this rule
    in prose, so the guard's first finding was the note stating its own rule. The
    workaround was right for that afternoon and it was a workaround: it acquitted
    by the FIRST CHARACTER of a line, which cannot tell a comment from a string
    continuation and would have kept acquitting after the lexer was fixed.

    The lexer is fixed (`test_comment_stripping.py`, section 3: a regex literal is
    copied out whole and a template's `${…}` is walked as code), and the case that
    forced the workaround is pinned there in the three modes with its own probe.
    So this reads the tree the way the other eight sweeps do, and there is one
    answer in the repository to «is this line a comment».
    """
    text = strip_comments(path.read_text(encoding="utf-8"), lines="all")
    return list(_RELOAD.finditer(text))


def _code(path: Path) -> str:
    """The file without its comments, for the reads that are not the sweep."""
    return strip_comments(path.read_text(encoding="utf-8"), lines="none")


# ---------------------------------------------------------------------------
# 1 · The reader bites, and it does not bite the prose
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "window.location.reload();",
        "location.reload()",
        "document.location.reload( )",
        "if (ok) { window.location.reload(true); }",
        "self.location.reload();",
    ],
)
def test_the_reader_recognises_a_reload(source: str, tmp_path: Path) -> None:
    sample = tmp_path / "sample.ts"
    sample.write_text(source, encoding="utf-8")
    assert _findings(sample), source


@pytest.mark.parametrize(
    "source",
    [
        "/* A `window.location.reload()` here would lose the open conversation. */",
        "// nunca window.location.reload()",
        "<!-- window.location.reload() -->",
        "const reloadable = true;",
        "await reload(list);",
    ],
)
def test_the_reader_does_not_accuse_the_prose_that_explains_the_rule(
    source: str, tmp_path: Path
) -> None:
    """The rule is written down in the files that follow it, in three comment
    syntaxes. A detector that accused them would be switched off within a week —
    and that is not hypothetical here: both mentions in the tree today are prose.
    """
    sample = tmp_path / "prose.ts"
    sample.write_text(source, encoding="utf-8")
    assert not _findings(sample), source


# ---------------------------------------------------------------------------
# 2 · The sweep
# ---------------------------------------------------------------------------


def test_the_sweep_is_not_looking_at_nothing() -> None:
    """Anti-vacuity over the real tree: zero findings is not zero problems."""
    served = _served()
    assert len(served) >= MINIMUM_SERVED_FILES, (
        f"only {len(served)} served files found under {WEB}. Either the web app "
        "moved, or the extensions in SERVED stopped describing it — and then this "
        "file is measuring thin air."
    )


def test_the_prose_that_forbids_the_reload_is_really_in_the_tree() -> None:
    """The second half of the anti-vacuity, and the sharper one.

    The sweep above proves the glob finds files. This proves the STRIPPER is what
    keeps them green: there are files in this tree whose raw text contains the
    forbidden call, and they pass only because it is inside a comment. If
    `strip_comments` ever stopped understanding a comment syntax, this test would
    go red pointing at the cause instead of the sweep going red pointing at
    innocent files.
    """
    raw = [p for p in _served() if _RELOAD.search(p.read_text(encoding="utf-8"))]
    assert raw, (
        "no file in `apps/web/src` so much as mentions `location.reload(` any "
        "more, not even in prose. If the notes that explain the rule were "
        "deleted, put one back: the rule survives in the reasons, not in the "
        "absence."
    )
    for path in raw:
        assert not _findings(path), (
            f"{_relative(path)} mentions the reload outside a comment — see the sweep below."
        )


@pytest.mark.parametrize("served", _served(), ids=_relative)
def test_no_served_file_reloads_the_page(served: Path) -> None:
    found = _findings(served)
    assert not found, (
        f"`{_relative(served)}` answers with `{found[0].group(0)}`. The "
        "house rule is that a create, an edit or a delete refreshes IN PLACE: a "
        "reload throws away the panel somebody had open, what they had typed in "
        "it, the filter, the order and the scroll — and it does it silently, "
        "because the new row is there and nothing looks broken. Re-read what "
        "changed and put it back where it was; the shapes are already in the "
        "tree (`pages/studio/vuelos/libro.astro` re-reads the logbook as a "
        "fragment of HTML, `importar/vuelos.ts` re-reads it as JSON)."
    )


# ---------------------------------------------------------------------------
# 3 · And what replaced the reload stays one table
# ---------------------------------------------------------------------------


def test_the_logbook_is_rendered_by_one_component() -> None:
    """The page and the partial mount the same `Logbook.astro`.

    This is the invariant the fix of #257 rests on and it cannot be seen by
    reading either file alone: both would render perfectly with a table of their
    own, and the two would drift the first time somebody adds a column to the one
    they happened to open. What the reader would see is a book that changes shape
    when a flight is saved.
    """
    component = ROOT / LOGBOOK
    assert component.is_file(), (
        f"{LOGBOOK} is gone. If the logbook's table moved, move this guard with "
        "it — but it has to keep having exactly one author."
    )
    for user in LOGBOOK_USERS:
        path = ROOT / user
        assert path.is_file(), f"{user} is gone; #257's two renders were the page and the partial"
        source = _code(path)
        assert "<Logbook" in source, (
            f"{user} no longer mounts `Logbook.astro`. One of the two renders of "
            "the logbook has grown a table of its own, and the two will drift in "
            "silence: both still paint."
        )
        assert "<tbody" not in source, (
            f"{user} writes a `<tbody>` of its own. The rows of the logbook are "
            f"`{LOGBOOK}`'s and only its."
        )
