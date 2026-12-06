# SPDX-License-Identifier: AGPL-3.0-or-later
"""The document is called MANUAL DE VUELO in front of a person. Issue #235.

#235's rename has a cheap half —changing the labels— and one that rots on its own:
the copy grows, somebody writes a new screen and says «dossier» again because that
is what the module is called. This file is what stops that coming back, with the
textual discipline of `test_no_promises.py`: the SERVED copy is swept, not the
whole tree.

## What is swept and what is NOT, which is the whole decision

The loose word is swept. **An identifier does not count**, and that is #222
applied: `dossier.py`, `DOCUMENTS_BY_RULE`, the route `/v1/shoots/{id}/dossier`
and the store's `dossier.pdf` file stay because they are internal, and renaming
them is a name migration with a blast radius and zero user value. Mechanically:
every `dossier` stuck to `/`, `_`, `.` or `-` is ignored, which is the shape of a
path, of a log key or of a module, and the one surrounded by spaces and prose
punctuation is chased.

## The blind spot, written because it is real

Comments are stripped before looking (`strip_comments`, #214) and in Python only
the literals are read with `ast`, so a file can explain the rename by naming the
old word — which is exactly what the header of
`apps/api/src/aerset_api/dossier.py` does. The price is that this signal does
not see the prose: a comment that calls the document a «dossier» ages without
anybody noticing. It is accepted for the same reason as in #223: without that
exemption, the file that documents the change would accuse itself.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from test_comment_stripping import ROOT, strip_comments

#: The product's served copy. The platform back office is out, just as in
#: `test_no_promises.py`: it is read by whoever operates LOWLEVEL, not by a pilot.
#: Its docs WERE renamed by hand in #235, but watching them from here would
#: produce false accusations about a vocabulary that belongs to the back room.
WEB_TREES = ("apps/web/src",)
PYTHON_TREES = (
    "apps/api/src/aerset_api",
    "apps/worker/src/aerset_worker",
    "packages/shared-domain/src/aerset_domain",
)

#: The LOOSE word. Stuck to `/`, `_`, `.` or `-` it is an identifier and not a way
#: of calling the document in front of anybody.
WORD = re.compile(r"(?<![\w/._-])dossiers?(?![\w/._-])", re.IGNORECASE)

#: What it is called today, so the failure message carries the replacement in it.
DESTINATION = "manual de vuelo"

#: What may STILL say the loose word, with its reason and its owner.
#: **It may only shrink**, like `NO_RLS_WITH_REASON` and `EXCEPTIONS_WITH_REASON`:
#: whoever fixes one deletes the line, and whoever wants to add one writes here why.
EXCEPTIONS_WITH_REASON: dict[str, str] = {
    "packages/shared-domain/src/aerset_domain/persistence/storage.py": (
        "`KIND_DOSSIER` vale la cadena «dossier» y es un SEGMENTO DE CLAVE del almacén: "
        "`{tenant}/dossier/{uuid}.pdf`. No lo lee ninguna persona —el nombre que se ve es el "
        "del fichero descargado, que la #235 sí renombró— y cambiarlo dejaría huérfanos los "
        "objetos efímeros que ya están en el bucket y el barrido que los purga (#130). Es "
        "identificador, o sea la otra fase de la #222"
    ),
}


def _web_copy(path: Path) -> str:
    return strip_comments(path.read_text(encoding="utf-8"), lines="all")


def _python_copy(path: Path) -> str:
    """String literals only, with `ast`: neither comments nor docstrings.

    Identical to `test_no_promises.py`'s and for the same reason — a module has to
    be able to explain in its header what it used to be called.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:  # pragma: no cover - that is ruff's business
        return ""
    docstrings = {
        id(body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        for body in [node.body]
        if body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    }
    return "\n".join(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    )


def _files() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for tree in WEB_TREES:
        for path in sorted((ROOT / tree).rglob("*")):
            if path.suffix in {".astro", ".tsx", ".ts"}:
                out.append((path.relative_to(ROOT).as_posix(), _web_copy(path)))
    for tree in PYTHON_TREES:
        for path in sorted((ROOT / tree).rglob("*.py")):
            if "__pycache__" not in path.parts:
                out.append((path.relative_to(ROOT).as_posix(), _python_copy(path)))
    return out


def _findings() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for rel, copy in _files():
        if rel in EXCEPTIONS_WITH_REASON:
            continue
        for m in WORD.finditer(copy):
            start = max(0, m.start() - 45)
            found.append((rel, copy[start : m.end() + 45].replace("\n", " ")))
    return found


def test_no_served_copy_still_calls_it_a_dossier() -> None:
    findings = _findings()
    if findings:
        lines = [f"  {rel}\n    …{phrase}…" for rel, phrase in findings]
        raise AssertionError(
            f"The document is called «{DESTINATION}» since issue #235. These served phrases "
            "still call it a «dossier»:\n" + "\n".join(lines)
        )


def test_an_exception_that_protects_nothing_must_be_deleted() -> None:
    """It is checked from the side that rots, just as in `test_no_promises.py`."""
    copies = dict(_files())
    slack = []
    for rel, reason in EXCEPTIONS_WITH_REASON.items():
        assert copies.get(rel) is not None, f"{rel} no longer exists: drop its exception"
        assert len(reason) > 40, f"{rel}: the reason has to explain something"
        if not WORD.search(copies[rel]):
            slack.append(f"  {rel} ({reason})")
    assert not slack, (
        "These exceptions no longer protect anything — delete them from "
        "EXCEPTIONS_WITH_REASON:\n" + "\n".join(slack)
    )


def test_the_probe_bites() -> None:
    """A sweep whose query finds nothing is green for ever.

    The lesson of `test_release_paths.py` (#196): the offence is synthesised and
    the pattern is required to see it, and the legitimate case is synthesised and
    the pattern is required NOT to see it. Without both halves, a badly written
    regex would report zero findings and the copy would look renamed.
    """
    assert WORD.search("<p>Descargar dossier antes de salir</p>")
    assert WORD.search("El Dossier de campo lleva los papeles")
    assert WORD.search("un dossier, dos dossiers")
    # And the identifiers, which stay on purpose (#222).
    for identifier in (
        "/studio/rodajes/${id}/dossier",
        "/v1/shoots/{shoot_id}/dossier",
        "dossier_generado",
        "dossier.pdf",
        "aerset_domain/dossier.py",
        "KIND_DOSSIER",
        "dossier-preview",
    ):
        assert not WORD.search(identifier), identifier


def test_a_comment_that_explains_the_rename_is_not_accused() -> None:
    """The other half, and the one that makes the signal usable.

    The file that renames has to be able to say what it used to be called, and the
    header of `apps/api/src/aerset_api/dossier.py` does it in two paragraphs.
    """
    source = (
        "---\n"
        "// Antes esto se llamaba «el dossier de campo»: ver la issue #235.\n"
        "/* Y el pie decía «DOSSIER DE VUELO». */\n"
        "---\n"
        "<p>Descargar manual de vuelo</p>\n"
    )
    clean = strip_comments(source, lines="all")
    assert not WORD.search(clean)
    assert DESTINATION in clean
