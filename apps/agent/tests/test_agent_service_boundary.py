# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frontier between the API and the agent, read out of the imports.

ADR-057 splits one process into two, and the whole value of the split is a
sentence somebody can hold: **the API owns identity, the quota, the transcript and
the price; the agent owns the reasoning.** A sentence like that survives exactly as
long as the import graph agrees with it.

## What this walks, and why an import is the right thing to walk

Not «does the agent open `agent_sessions`» (a query is written in a hundred
shapes), but **does this tree name the other package at all**. An import is the
narrowest fact that is also decisive: with `aerset_api` importable from
`apps/agent/src`, the ORM, the entitlements, `record_usage` and `auth.py` are all
one line away, and the split becomes a directory layout rather than a boundary.

It is walked in BOTH directions, and the second one is the one that rots first:

* `apps/agent/src` may not import `aerset_api` — the whole frontier.
* `apps/api/src` may not import `aerset_agent` — because the tempting shortcut
  during wave 90 is for the API to «just call `stream_turn` directly» when the
  service is down, and a fallback like that would put a provider key and a second
  database role back in the internet-facing pod, silently and only on the error
  path, which is the worst place for a fact like that to live.

## What they share, and it is NOT a hole

Both sides import `aerset_domain` and they must: `agent_events` is the SSE
vocabulary written ONCE precisely so the two cannot drift, and `costs`,
`language`, `model_eligibility`, `observability` and (since lane 89c)
`retrieval`/`crosslingual` are the domain both read. The rule is about the two
APPLICATIONS naming each other, never about the domain.

## The reader refuses to guess

Parsed with `ast`, never with a regular expression over the text: a `#` in a
string, a name inside a docstring and a line wrapped in a parenthesis are three
ways a grep says «clean» about a file that is not. And **a file that cannot be
parsed is an error, not a zero** — the one file this reader could not read would
be the one to hide in. Same discipline as `test_release_paths.py`.

The probes below manufacture both failures and check they come out red. Until that
is asserted, this file is green by coincidence: «no findings» and «not looking»
produce the same green.

## It is RED on its first run, and the finding is real

`apps/agent/src/aerset_agent/prompt.py` does
`from aerset_api.evals.bench import PERMISSION_SHAPES`, and `briefing.py` reaches
the same module by name through `importlib` (a string, which the `ast` reader below
does not see — written down here because a reader that cannot see something must
say so rather than imply it caught everything).

**No exception list is offered for it, on purpose.** Every other guard in this
repository carries one because the debt it names is tolerable while it shrinks;
this one is not: it is the single import that would let the whole of `aerset_api`
into this process, and the catalogue it reaches for is not even API-specific — it
is the `#223` legal frontier, which the mcp server already reads through a third
copy. It belongs in `packages/shared-domain`, next to `agent_events`, which is lane
89c's errand and one import line on each side. Until then this check stays red and
names the file.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

#: `apps/agent/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]

AGENT_SRC = ROOT / "apps" / "agent" / "src"
API_SRC = ROOT / "apps" / "api" / "src"


def modules_imported(source: str, *, procedencia: str) -> set[str]:
    """Every TOP-LEVEL package name this file imports, however it imports it.

    `import a.b`, `from a.b import c` and a function-local `import a` all count:
    a lazy import inside an `except` is still this package depending on that one,
    and «only on the error path» is precisely where a boundary gets crossed
    without anybody noticing.

    A relative import (`from . import x`) has `node.module is None` or
    `node.level > 0` and names no top-level package, so it contributes nothing —
    correctly: it cannot reach outside its own distribution.
    """
    try:
        tree = ast.parse(source, filename=procedencia)
    except SyntaxError as exc:  # pragma: no cover - a file that cannot be read
        raise AssertionError(
            f"{procedencia}: cannot be parsed ({exc}). This check falls instead of "
            "skipping it: the one file the reader cannot read is the one worth hiding in."
        ) from exc

    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def modules_named_in_strings(source: str, *, procedencia: str) -> set[str]:
    """Top-level package names that appear as a MODULE PATH inside a string.

    `import_module("aerset_api.evals.bench")` is an import with the name held one
    step away, and the `ast` reader above cannot see it: to that reader the file
    imports `importlib` and nothing else. It is not a hypothetical shape — it is
    what `briefing.py::SHAPE_SOURCES` did until wave 89 lane C, and what this
    file's header used to say out loud it could not catch.

    **DOCSTRINGS ARE EXCLUDED BY POSITION**, which is the same discipline
    `test_no_promises.py` pays for and is the only thing that makes this readable
    at all: every module under `apps/agent/src` carries a provenance note saying
    which file of `apps/api/src/aerset_api/` it was moved or copied from, and
    accusing those would produce a list nobody reads. A `#` comment is invisible
    to `ast` and so is excluded for free.

    What is judged is a string whose VALUE is a dotted module path — `a.b.c`, all
    identifiers — which is what `import_module`, `__import__` and a
    `SHAPE_SOURCES`-shaped table take. A path with a slash or a `.py` on the end
    is prose about a file and is not one.
    """
    try:
        tree = ast.parse(source, filename=procedencia)
    except SyntaxError as exc:  # pragma: no cover - a file that cannot be read
        raise AssertionError(f"{procedencia}: cannot be parsed ({exc})") from exc

    docstrings: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            docstrings.add(id(body[0].value))

    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        parts = node.value.split(".")
        if len(parts) > 1 and all(part.isidentifier() for part in parts):
            found.add(parts[0])
    return found


def named_by_string(root: Path, forbidden: str) -> list[str]:
    """The files under `root` that name `forbidden` as a module inside a string."""
    return [
        _named(path)
        for path in _python_files(root)
        if forbidden in modules_named_in_strings(path.read_text(), procedencia=str(path))
    ]


def _python_files(root: Path) -> list[Path]:
    files = [p for p in sorted(root.rglob("*.py")) if "__pycache__" not in p.parts]
    assert files, (
        f"There is not one `.py` file under {root}. This check cannot assert "
        "anything without them, so it falls instead of passing vacuously — which is "
        "exactly what it would do the day somebody moved the tree."
    )
    return files


def _named(path: Path) -> str:
    """Relative to the repo root when it is inside it, absolute otherwise.

    The `otherwise` is the probe below, which walks a copy in `tmp_path`:
    `relative_to` RAISES on a path outside the root, so spelling this out is what
    keeps the probe exercising the real walk instead of a second one written for
    it.
    """
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def offenders(root: Path, forbidden: str) -> list[str]:
    """The files under `root` that import `forbidden`."""
    return [
        _named(path)
        for path in _python_files(root)
        if forbidden in modules_imported(path.read_text(), procedencia=str(path))
    ]


def test_the_agent_does_not_import_the_api() -> None:
    """The whole frontier, in one direction.

    `aerset_api` reachable from here means the ORM, the entitlements,
    `record_usage` and `auth.py` are one line away — and then the split is a
    directory layout and not a boundary.
    """
    culprits = offenders(AGENT_SRC, "aerset_api")
    assert not culprits, (
        f"apps/agent imports `aerset_api` in {culprits}. That is the frontier of "
        "ADR-057: the API owns identity, the quota, the transcript and the price, and "
        "this service owns the reasoning. Whatever is needed on both sides belongs in "
        "`packages/shared-domain` — which is where `agent_events`, `costs`, "
        "`model_eligibility` and (since wave 89) `no_promises` already are — or it "
        "travels in the request the API signs."
    )


def test_the_agent_does_not_reach_the_api_BY_NAME_either() -> None:
    """The half the `ast` reader cannot see, and the one that was really there.

    `briefing.py` loaded the #223 catalogue with `import_module` over a table of
    `(module, attribute)` pairs whose second entry was `aerset_api.evals.bench`.
    Nothing in this file saw it — the header said so — and nothing else did
    either: `uv sync --package aerset-agent` does not put `apps/api` in the
    image, so the reach was an `ImportError` swallowed by a `continue`, i.e. a
    guard silently reading a DIFFERENT rule depending on what happened to be
    importable. Wave 89 lane C moved the catalogue to
    `aerset_domain.no_promises` and cut the fallback.

    Docstrings are excluded by position on purpose: every module in this tree
    says which file of the API it came from, and that prose is the provenance
    this repository asks for.
    """
    culprits = named_by_string(AGENT_SRC, "aerset_api")
    assert not culprits, (
        f"apps/agent names a `aerset_api` module inside a string in {culprits}. "
        "A name handed to `import_module` is an import with one step of indirection, "
        "and the frontier of ADR-057 is about what this process can reach, not about "
        "which syntax it reaches with."
    )


def test_the_string_reader_SEES_the_reach_the_ast_reader_cannot() -> None:
    """The probe, and without it the test above is green by coincidence.

    Both halves: the shape that was really in the tree goes red, and the
    provenance docstring every module here carries does NOT.
    """
    reach = (
        '"""Moved from `apps/api/src/aerset_api/agent/generation.py`."""\n'
        "from importlib import import_module\n"
        'SHAPE_SOURCES = (("aerset_api.evals.bench", "PERMISSION_SHAPES"),)\n'
    )
    assert "aerset_api" in modules_named_in_strings(reach, procedencia="sonda")

    prose_only = (
        '"""Moved from `apps/api/src/aerset_api/agent/generation.py`.\n\n'
        "Same shape `aerset_api.evals.bench` had.\n"
        '"""\n'
        "VALUE = 1\n"
    )
    assert "aerset_api" not in modules_named_in_strings(prose_only, procedencia="sonda"), (
        "the reader accuses a provenance docstring, which would make this a list nobody reads"
    )

    # A path with a slash, or one that ends in `.py`, is prose about a FILE.
    assert "apps" not in modules_named_in_strings(
        'PATH = "apps/api/src/aerset_api/evals/bench.py"\n', procedencia="sonda"
    )


def test_the_api_does_not_import_the_agent() -> None:
    """The other direction, which is the one that rots first.

    The shortcut this exists to refuse: the API calling `stream_turn` in-process
    «just as a fallback» when the service is unreachable. That would put a
    provider key and a second database role back in the internet-facing pod, on
    the error path, where nobody looks.
    """
    culprits = offenders(API_SRC, "aerset_agent")
    assert not culprits, (
        f"apps/api imports `aerset_agent` in {culprits}. The API reaches the agent "
        "over HTTP (`AGENT_URL`) and never in-process — an in-process fallback would "
        "put GEMINI_API_KEY and the `aerset_agent` role back in the pod that faces "
        "the internet, and only on the path nobody exercises."
    )


def test_both_sides_still_share_the_domain() -> None:
    """The check above must not be passing because the tree moved.

    If neither side imported `aerset_domain` any more, the two tests above would
    be green over a repository that had been rearranged under them. `agent_events`
    is the SSE vocabulary written once, on purpose, so BOTH naming it is the
    positive fact that says this file is still looking at the right trees.
    """
    for root in (AGENT_SRC, API_SRC):
        names: set[str] = set()
        for path in _python_files(root):
            names |= modules_imported(path.read_text(), procedencia=str(path))
        assert "aerset_domain" in names, (
            f"{root.relative_to(ROOT)} does not import `aerset_domain` anywhere. "
            "Either the tree moved or the domain stopped being shared; either way the "
            "two frontier checks in this file are measuring thin air."
        )


# ───────────────────────────────────────────────────── the probes, in RED ──


@pytest.mark.parametrize(
    "source",
    [
        "import aerset_api",
        "import aerset_api.agent.chat",
        "from aerset_api.agent.tools import ToolContext",
        "from aerset_api import auth as _a",
        # The shape a grep for `^import` or `^from` at column zero misses.
        "def f():\n    import aerset_api\n    return aerset_api",
        "try:\n    from aerset_api.tenancy import record_usage\nexcept ImportError:\n    pass",
    ],
)
def test_the_probe_sees_an_import_of_the_api(source: str) -> None:
    """Six spellings of the same crossing, and the reader has to see all six."""
    assert "aerset_api" in modules_imported(source, procedencia="sonda")


def test_the_probe_sees_a_file_that_crosses_the_frontier(tmp_path: Path) -> None:
    """The real walk, over a tree with one offender planted in it.

    It runs against a COPY in `tmp_path` and never against `apps/agent/src`:
    another lane is writing in that tree right now, and a probe that edits a file
    under a sibling agent is a probe that costs somebody their work.
    """
    fake = tmp_path / "src" / "aerset_agent"
    fake.mkdir(parents=True)
    (fake / "__init__.py").write_text('"""clean."""\n')
    (fake / "clean.py").write_text("from aerset_domain.agent_events import sse\n")
    assert offenders(tmp_path / "src", "aerset_api") == []

    (fake / "shortcut.py").write_text(
        "def build():\n    from aerset_api.agent.chat import ChatEngine\n    return ChatEngine\n"
    )
    found = offenders(tmp_path / "src", "aerset_api")
    assert [Path(p).name for p in found] == ["shortcut.py"], (
        f"The walk does not see a file that imports `aerset_api` (it saw {found}). "
        "As long as that holds, the two checks above are green by coincidence."
    )


def test_the_probe_sees_that_the_reader_can_return_NOTHING() -> None:
    """A file with only relative imports contributes no top-level name.

    That is the exact shape of vacuity — zero findings read as zero problems — so
    the zero is shown to be reachable, which is what makes the checks above assert
    something rather than merely not fail.
    """
    assert (
        modules_imported(
            "from . import deps\nfrom .engine import stream_turn\n", procedencia="sonda"
        )
        == set()
    )


def test_the_reader_refuses_to_guess() -> None:
    """What cannot be parsed is an error, never a zero."""
    with pytest.raises(AssertionError, match="cannot be parsed"):
        modules_imported("def (:\n", procedencia="sonda")


def test_the_probe_sees_an_empty_tree() -> None:
    """A tree with no Python in it falls, instead of reporting no offenders."""
    with pytest.raises(AssertionError, match=re.escape("not one `.py` file")):
        _python_files(ROOT / "apps" / "agent" / "does-not-exist")
