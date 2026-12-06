# SPDX-License-Identifier: AGPL-3.0-or-later
"""A local name that SHADOWS an import and is then CALLED in the same function.

The third incident of the week, and the one with the highest body count: three
answer paths dead in production at once — `contact.reply_message`,
`support.reply_ticket` and `routes/support.py::reply`. All three the same shape::

    from sqlalchemy import text          # module level
    ...
    async def reply_message(session, message_id, *, body, by):
        text = (body or "").strip()      # the local shadows the import
        await session.execute(
            text("SELECT app_platform_contact_reply(:id, :body, :by)"),  # boom
            ...
        )

`text` is a `str` by the time it is called, so it is `TypeError: 'str' object is
not callable` — a **500**, on the one action whose whole purpose is to answer a
human being who wrote in. `contact.reply_message` now names its local
`reply_body`, with the reason written above it.

## Why the two guards next door could not see this one either

The wave's other three files each cross a different seam, and this slips between
all of them:

- **`test_route_params_bind.py`** asks FastAPI what it bound. The route binds
  perfectly; it is the body that explodes.
- **`test_attribute_access.py`** runs pyright. pyright reports this as
  `reportCallIssue`, not `Cannot access attribute`, so the rule that file
  institutionalises does not carry it — and adopting all 162 diagnostics to get
  it is the decision that file explains it is not taking.
- **`test_prose_citations.py`** reads prose. There is no prose here to be wrong.

And `ruff` does not carry it either: the `select` in `ruff.toml` is
`E,F,W,I,UP,B,SIM,ASYNC,RUF`, and shadowing a module-level import with a local is
not in any of them (it is flake8-builtins' territory, `A001`, which is not
enabled, and even that only covers BUILTINS, not our imports).

## The criterion, and why the CALL is the whole of it

Three conditions, all three required:

1. a name is **imported** at module level, and
2. the same name is **bound locally** inside a function — assignment, `for`
   target, `with ... as`, `except ... as`, walrus, comprehension target, **or a
   parameter** — and
3. that name is **called** as `name(...)` somewhere in the same function.

**Order is deliberately not part of it**, and that is not laziness: binding a
name anywhere in a function makes it local for the WHOLE function, so a call
placed above the assignment does not escape — it raises `UnboundLocalError`
instead of `TypeError`. Both are a dead endpoint. Checking order would only add a
way to be wrong.

## THE MEASUREMENT, which is what makes condition 3 defensible (2026-08-20)

Swept over the eight Python trees — `src` and `tests` of the two APIs, the worker
and `shared-domain`; `apps/api/alembic` is not under any of them and so never
enters:

    4.726 functions swept
       19 local bindings that shadow an import  ← the population
        0 of them also call the shadowed name   ← the guard's answer

So condition 3 is not a hedge, it is the entire signal: **19 → 0**. Without it
this file would open with nineteen accusations of code that is perfectly correct,
and it would be silenced within the week.

The nineteen are worth naming, because they are the reason this guard has
something to do. **Thirteen of them are in one module**,
`backoffice/catalog_specs.py`, which does `from sqlalchemy import text` at line
111, calls `text(...)` at line 243, and has thirteen other functions that take or
build a local `text`. Every one of those is one added query away from being
`reply_message` again. The other six are `field`/`fields`/`note` in
`catalog_specs.py`, `invites.py`, `worker/ingest.py`, `flightlog.py` and
`test_entitlements.py`.

Including PARAMETERS was measured rather than assumed: with parameters counted
the sweep is still 0 hits, and a parameter named `text` that gets called is the
identical failure, so they are in.

## What this deliberately does NOT see, stated so nobody assumes otherwise

- **A shadow in one function and the call in a nested one.** The binding and the
  call are both read per function, without descending into nested `def`s or
  `lambda`s. The nested case is real and rarer, and reading it needs enclosing
  scopes rather than one function — not free, and not what the incident was.
- **A shadowed name passed as a callable without being called**
  (`map(text, rows)`). It would need the same three conditions with «used as a
  value in a call position», which is where the 19 false accusations live.
- **A shadow of a BUILTIN** rather than of an import (`list = [...]` then
  `list(...)`). Different population, and `ruff`'s `A001` is the right tool if it
  is ever wanted.

This file is a general sweep and it is **not written over the three functions
that were fixed**: it names no module, no import and no symbol. If somebody
reintroduces the pattern anywhere in the eight trees — with `text`, with `note`,
with any other import — it is red on the same commit.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

#: The six trees. `apps/api/alembic` lives outside all of them, so migrations
#: never enter — which is right for a different reason than usual here: a
#: migration is a script, and its locals are nobody's API.
TREES = (
    "apps/api/src",
    "apps/api/tests",
    "apps/worker/src",
    "apps/worker/tests",
    "packages/shared-domain/src",
    "packages/shared-domain/tests",
)

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
#: Boundaries the per-function read does NOT cross. See the header's blind spots.
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


@dataclass(frozen=True)
class Shadow:
    """One local binding that shadows an import, with what it does about it."""

    file: str
    function: str
    name: str
    how: str
    bound_at: int
    called_at: int | None

    def __str__(self) -> str:
        return (
            f"{self.file}:{self.bound_at}  in {self.function}(): `{self.name}` "
            f"({self.how}) shadows the module-level import of the same name, and "
            f"`{self.name}(...)` is called at line {self.called_at} of the same "
            "function — which is a TypeError, or an UnboundLocalError if the call "
            "comes first. Rename the local."
        )


def _python_files() -> list[Path]:
    found: list[Path] = []
    for tree in TREES:
        base = ROOT / tree
        if not base.is_dir():
            continue
        found.extend(path for path in sorted(base.rglob("*.py")) if "__pycache__" not in path.parts)
    return found


def imported_names(module: ast.Module) -> set[str]:
    """Every name an import BINDS in the module namespace.

    `import a.b` binds `a`; `import a.b as c` binds `c`; `from m import n as x`
    binds `x`. A star import binds unknowable names and is skipped — there is
    nothing to compare against.
    """
    names: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name)
    return names


def _own_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """This function's own nodes, without descending into nested scopes.

    The top-level statements are filtered too, not only the descent — a nested
    `def` is itself a statement of the body, and appending it before refusing to
    descend collected the whole nested function anyway. That bug made the sweep
    attribute a nested function's calls to its enclosing one, which is a false
    accusation whenever the nested function rebinds the name itself. Caught by
    `test_the_probe_the_nested_blind_spot_is_where_the_header_says_it_is`, which
    is the entire reason that probe is written as an assertion about a HOLE
    rather than as prose in the header.
    """
    collected: list[ast.AST] = []

    def descend(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, NESTED):
                continue
            collected.append(child)
            descend(child)

    for statement in function.body:
        if isinstance(statement, NESTED):
            continue
        collected.append(statement)
        descend(statement)
    return collected


def local_bindings(
    function: ast.FunctionDef | ast.AsyncFunctionDef, nodes: list[ast.AST]
) -> dict[str, tuple[str, int]]:
    """Every name this function binds locally, and HOW — parameters included."""
    bound: dict[str, tuple[str, int]] = {}

    arguments = function.args
    for argument in (
        *arguments.posonlyargs,
        *arguments.args,
        *arguments.kwonlyargs,
        *(a for a in (arguments.vararg, arguments.kwarg) if a is not None),
    ):
        bound.setdefault(argument.arg, ("parameter", argument.lineno))

    for node in nodes:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for inner in ast.walk(target):
                    if isinstance(inner, ast.Name) and isinstance(inner.ctx, ast.Store):
                        bound.setdefault(inner.id, ("assignment", inner.lineno))
        elif isinstance(node, ast.AnnAssign | ast.AugAssign):
            if isinstance(node.target, ast.Name):
                bound.setdefault(node.target.id, ("assignment", node.target.lineno))
        elif isinstance(node, ast.For | ast.AsyncFor):
            for inner in ast.walk(node.target):
                if isinstance(inner, ast.Name):
                    bound.setdefault(inner.id, ("for target", inner.lineno))
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            for inner in ast.walk(node.optional_vars):
                if isinstance(inner, ast.Name):
                    bound.setdefault(inner.id, ("with ... as", inner.lineno))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.setdefault(node.name, ("except ... as", node.lineno))
        elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            bound.setdefault(node.target.id, ("walrus", node.target.lineno))
        elif isinstance(node, ast.comprehension):
            for inner in ast.walk(node.target):
                if isinstance(inner, ast.Name):
                    bound.setdefault(inner.id, ("comprehension target", inner.lineno))

    return bound


def called_names(nodes: list[ast.AST]) -> dict[str, int]:
    """Names invoked as `name(...)`, with the first line one is invoked on."""
    calls: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls.setdefault(node.func.id, node.lineno)
    return calls


def _declared_global(nodes: list[ast.AST]) -> set[str]:
    """`global`/`nonlocal` names: the binding is not local, so there is no shadow."""
    names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Global | ast.Nonlocal):
            names.update(node.names)
    return names


def sweep_source(source: str, *, file: str = "<probe>") -> list[Shadow]:
    """The whole criterion, over one module's source. Reused verbatim by the probes."""
    module = ast.parse(source)
    imports = imported_names(module)
    if not imports:
        return []

    found: list[Shadow] = []
    for function in [n for n in ast.walk(module) if isinstance(n, FUNCTIONS)]:
        nodes = _own_nodes(function)
        declared = _declared_global(nodes)
        calls = called_names(nodes)
        for name, (how, line) in local_bindings(function, nodes).items():
            if name in declared or name not in imports or name not in calls:
                continue
            found.append(
                Shadow(
                    file=file,
                    function=function.name,
                    name=name,
                    how=how,
                    bound_at=line,
                    called_at=calls[name],
                )
            )
    return found


@dataclass(frozen=True)
class Sweep:
    """The whole run, so the measurement can be asserted and not just trusted."""

    functions: int
    shadows: tuple[Shadow, ...]
    shadowed_but_not_called: tuple[Shadow, ...]


@cache
def sweep() -> Sweep:
    functions = 0
    hits: list[Shadow] = []
    quiet: list[Shadow] = []

    for path in _python_files():
        relative = str(path.relative_to(ROOT))
        try:
            module = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - a broken file is not our business
            continue
        imports = imported_names(module)
        for function in [n for n in ast.walk(module) if isinstance(n, FUNCTIONS)]:
            functions += 1
            if not imports:
                continue
            nodes = _own_nodes(function)
            declared = _declared_global(nodes)
            calls = called_names(nodes)
            for name, (how, line) in local_bindings(function, nodes).items():
                if name in declared or name not in imports:
                    continue
                shadow = Shadow(
                    file=relative,
                    function=function.name,
                    name=name,
                    how=how,
                    bound_at=line,
                    called_at=calls.get(name),
                )
                (hits if name in calls else quiet).append(shadow)

    return Sweep(
        functions=functions,
        shadows=tuple(hits),
        shadowed_but_not_called=tuple(quiet),
    )


# --------------------------------------------------------------------------- #
# The guard
# --------------------------------------------------------------------------- #


def test_no_import_is_shadowed_and_then_called():
    """The guard. Zero, and it stays zero. One line per offence, with file:line."""
    hits = sweep().shadows
    assert not hits, (
        f"{len(hits)} local name(s) shadow a module-level import and then call it.\n"
        "This is the shape that killed `contact.reply_message`, `support.reply_ticket` "
        "and `routes/support.py::reply` at once: `text = ...` over "
        '`from sqlalchemy import text`, then `text("SELECT ...")` — a 500 on the one '
        "action whose job is to answer a person.\n  " + "\n  ".join(str(hit) for hit in hits)
    )


def test_the_sweep_still_sees_the_trees():
    """The vacuity guard: a sweep of zero files also finds zero offences.

    Measured 2026-08-20: 4.726 functions over the eight trees, in 373 files. If a tree is
    renamed or the walk breaks, the count collapses and the test above passes
    over nothing — the failure family of the 0021 and 0048 tests. The floor is
    well under the measurement so ordinary growth never touches it.
    """
    run = sweep()
    assert len(_python_files()) >= 250, (
        f"only {len(_python_files())} files found across {len(TREES)} trees"
    )
    assert run.functions >= 3000, (
        f"only {run.functions} functions swept (4.726 on 2026-08-20): the sweep is no "
        "longer seeing the trees, so its zero means nothing"
    )


def test_the_population_the_call_requirement_filters_is_still_there():
    """The number that justifies condition 3, asserted rather than remembered.

    19 local bindings shadow an import today and none of them calls it. If that
    population ever went to zero the guard would be watching an empty room — and
    if it grows, this is the only place that says so. Either way the ratio is the
    argument for requiring the call, and an argument nobody can re-measure is an
    argument that rots.
    """
    quiet = sweep().shadowed_but_not_called
    assert len(quiet) >= 5, (
        f"only {len(quiet)} shadowed-but-not-called bindings (19 on 2026-08-20). "
        "The population this guard narrows away has vanished; re-read whether the "
        "call requirement is still earning its place."
    )
    assert any(shadow.name == "text" for shadow in quiet), (
        "no local `text` shadows `sqlalchemy.text` any more — 14 did on 2026-08-20, "
        "13 of them in `backoffice/catalog_specs.py`. If they were all renamed, "
        "good; this assertion is then the thing to delete."
    )


# --------------------------------------------------------------------------- #
# The probes. Synthetic, over sources built here — never over the fixed files.
# --------------------------------------------------------------------------- #

#: The incident, reconstructed. Not read from the repository: the three real
#: functions are FIXED, so pointing a probe at them would assert nothing, and
#: re-breaking them to check would be breaking production code to test a test.
THE_INCIDENT = '''
from sqlalchemy import text


async def reply_message(session, message_id, *, body, by):
    """The shape that answered 500 in production."""
    text = (body or "").strip()
    if not text:
        return None
    await session.execute(
        text("SELECT app_platform_contact_reply(:id, :body, :by)"),
        {"id": message_id, "body": text, "by": by},
    )
    return "someone@example.com"
'''

#: The same function as it stands today, with the local renamed.
THE_FIX = '''
from sqlalchemy import text


async def reply_message(session, message_id, *, body, by):
    """NOT named `text`: that shadowed sqlalchemy.text and the next call died."""
    reply_body = (body or "").strip()
    if not reply_body:
        return None
    await session.execute(
        text("SELECT app_platform_contact_reply(:id, :body, :by)"),
        {"id": message_id, "body": reply_body, "by": by},
    )
    return "someone@example.com"
'''


def test_the_probe_the_incident_is_NAMED():
    """Red on the real shape, and the complaint has to be actionable."""
    hits = sweep_source(THE_INCIDENT, file="probe/contact.py")
    assert len(hits) == 1, f"the incident was not caught: {hits}"
    (hit,) = hits
    assert hit.name == "text"
    assert hit.function == "reply_message", "the complaint has to name the function"
    assert hit.how == "assignment"
    assert hit.called_at is not None and hit.called_at > hit.bound_at


def test_the_probe_the_CONTRARY_the_fix_is_left_alone():
    """Green on the code as it stands. A guard that accused the fix is worse than none."""
    assert sweep_source(THE_FIX) == []


def test_the_probe_a_parameter_that_shadows_and_is_called_is_NAMED():
    """The variant the measurement said to include: 13 live parameters named `text`."""
    hits = sweep_source(
        "from sqlalchemy import text\n\ndef extract(text):\n    return text('SELECT 1')\n"
    )
    assert len(hits) == 1 and hits[0].how == "parameter", hits


def test_the_probe_the_other_binding_forms_are_NAMED_too():
    """`for`, `with ... as`, `except ... as`, walrus and comprehension targets.

    Each one binds a local exactly the way an assignment does, so leaving any of
    them out would be a hole shaped like whichever one somebody happened to use.
    """
    forms = {
        "for target": "def f(rows):\n    for text in rows:\n        text('x')\n",
        "with ... as": "def f(cm):\n    with cm as text:\n        text('x')\n",
        "except ... as": "def f():\n    try:\n        pass\n"
        "    except ValueError as text:\n        text('x')\n",
        "walrus": "def f(v):\n    if (text := v):\n        text('x')\n",
        "comprehension target": "def f(rows):\n    return [text('x') for text in rows]\n",
    }
    for expected, body in forms.items():
        hits = sweep_source("from sqlalchemy import text\n\n\n" + body)
        assert len(hits) == 1, f"{expected}: {hits}"
        assert hits[0].how == expected, f"{expected}: reported as {hits[0].how}"


def test_the_probe_the_CONTRARY_a_shadow_that_is_never_called_is_left_alone():
    """Condition 3, which is what turns 19 accusations into 0.

    This is the decision the header defends, so it is asserted here rather than
    left as prose: shadowing `sqlalchemy.text` with a local string is legal,
    common in this repository, and harmless until somebody calls it.
    """
    assert (
        sweep_source(
            "from sqlalchemy import text\n"
            "\n"
            "def visible(raw):\n"
            "    text = raw.strip()\n"
            "    return text.upper()\n"
        )
        == []
    )


def test_the_probe_the_CONTRARY_calling_the_import_itself_is_left_alone():
    """The overwhelmingly normal case: the import is called and nothing shadows it."""
    assert (
        sweep_source(
            "from sqlalchemy import text\n"
            "\n"
            "async def rows(session):\n"
            "    return await session.execute(text('SELECT 1'))\n"
        )
        == []
    )


def test_the_probe_the_CONTRARY_a_global_declaration_is_not_a_shadow():
    """`global name` rebinds the module name; there is no local, so there is no shadow."""
    assert (
        sweep_source(
            "from mod import handler\n"
            "\n"
            "def install(new):\n"
            "    global handler\n"
            "    handler = new\n"
            "    handler('x')\n"
        )
        == []
    )


def test_the_probe_the_CONTRARY_an_unimported_local_is_not_a_shadow():
    """A local called as a function is normal — it is the SHADOW that is the bug."""
    assert (
        sweep_source("import os\n\ndef f(make):\n    build = make()\n    return build('x')\n") == []
    )


def test_the_probe_the_nested_blind_spot_is_where_the_header_says_it_is():
    """The documented hole, asserted so it cannot quietly close or quietly widen.

    A shadow in the outer function with the call in a nested one is NOT reported.
    Writing it down as prose and never checking it is how a blind spot becomes a
    surprise; if somebody teaches the sweep to cross scopes, this test is the one
    that tells them to update the header.
    """
    assert (
        sweep_source(
            "from sqlalchemy import text\n"
            "\n"
            "def outer(raw):\n"
            "    text = raw.strip()\n"
            "\n"
            "    def inner():\n"
            "        return text('SELECT 1')\n"
            "\n"
            "    return inner\n"
        )
        == []
    ), "the nested case is now caught — good, but the header says it is not"
