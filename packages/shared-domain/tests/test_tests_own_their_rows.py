# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test may only delete rows it can NAME as its own.

The root `conftest.py` refuses a second concurrent pytest, and it says in its own
header what it does NOT cover: the local `worker` container, which claims the same
platform queues, and the developer's own rows. So a broad `DELETE` in a fixture has
stopped being «harmless between lanes» and is simply a statement that takes somebody
else's data — and the two measurements that decided this file's rule are both from
this repository:

* **2026-09-12, the 404.** `apps/worker/tests/test_dji_import.py::a_queue_of_my_own`
  ran `DELETE FROM flight_import_jobs WHERE status = 'queued'` with `app.platform`
  on, and `apps/api/tests/test_dji_import_route.py` answered **404 «No encontramos
  la importación»** on a row it had just written. That statement HAS a `WHERE`.
* **2026-09-12, the canary.** A studio of its own, an account of its own, one notice
  per `kind`, one published spot, one queued import and one `dji:keychain` window
  were planted, and one test of each worker suite was run with the container up.
  What went: the queued import **and `dev-tenant`'s**, the platform's DJI brake, the
  battery notice, the fleet notice, the studio notice **and the person's**, and the
  published spot.

## The rule, and why it is not «has a WHERE»

A `DELETE` is red when it names no rows of its own: **no `WHERE` at all**, a `WHERE`
whose every column is one of `SUSPECT_COLUMNS` — a column whose VOCABULARY belongs to
the product — or a `WHERE` whose only claim on those rows is a **literal pattern**
(`LIKE 'bat-%'`). `status` and `kind` are the two suspect columns, both because they
were measured taking a canary row, and both because a test cannot mint one: the values
are the product's. `bucket` is NOT one of them and the exclusion is measured too —
see the note beside the set.

**The pattern half is wave 79's, and it closes the blind spot the first version of this
file wrote down as its own.** A prefix is a convention: `look-%`, `bfb-%` and
`impago:in_impago_test%` are shared by every process that runs those files and by
anybody who happens to name a studio that way, so a statement whose whole claim is the
prefix is deleting rows it cannot tell apart from a stranger's. Measured on 2026-09-12
with the `worker` container up, one test of each of the three suites that still cleaned
by prefix: `test_agent_flight_context.py` took a `look-canary79c` studio's aircraft and
flight, `test_backfill_battery_measurements.py` took a `bfb-canary79c` studio ITSELF,
and `test_billing.py` took a real `dev-tenant` notice and one belonging to a studio it
never created. What makes the rule affordable is that it SUBTRACTS rather than accuses:
a `WHERE` that names a column of its own alongside the pattern stays green, which is
what `test_watchdog.py`'s and `test_ingest.py`'s statements look like.

`TRUNCATE` is swept with them. It is one keyword away, it does not go through RLS at
all (measured by migration 0076), and a guard that caught only `DELETE` would leave
the same hole with a shorter word.

## What is NOT red, and each one is a decision

* **A refusal probe.** An unqualified `DELETE` inside a `with pytest.raises(...)` is
  not a cleanup: it is a test asserting that the statement is DENIED, and the whole
  of its value is that the words are unqualified. Five files do this on purpose
  (`test_agent_isolation.py`, `test_user_notifications_rls.py`,
  `test_spot_suggestion_silence.py`, `test_model_per_plan.py`,
  `test_one_question_per_person.py`) and the exemption is LEXICAL — the statement has
  to be inside the `with`, or inside a loop whose body holds one. «Anywhere in the
  same function» was rejected as too wide, and rejecting it is what keeps
  `test_agent_privacy.py`'s `TRUNCATE` visible: that function does carry a
  `pytest.raises`, for the `ALTER TABLE` several lines below.
* **A pattern BESIDE a name.** `WHERE tenant_id = :t AND slug LIKE 'probe-%'` is green:
  the pattern is subtracted and what is left —`tenant_id`— is a column this test can
  name. That is what keeps `test_watchdog.py`, `test_recording_db.py` and
  `test_ingest.py` out of it while `WHERE tenant_id LIKE 'bat-%'`, whose whole claim is
  the convention, comes out red. Accusing every `LIKE` was rejected for exactly the
  reason the earlier version of this header gave, and it is not what this does.
* **A pattern that arrives through a hole.** `f"DELETE FROM x WHERE id LIKE '{p}%'"` is
  invisible, because a `WHERE` with a `{…}` in it is read as an unknown and an unknown
  is treated as owning. **Blind spot, written down** — the same one as below, and the
  same reason: it cannot be proven either way, and guessing wrong in the other
  direction produces a list of false accusations, which is a list somebody silences.
* **A placeholder.** A `WHERE` whose column arrives through an f-string is an unknown
  column, and an unknown column is treated as owning. Same reasoning: it cannot be
  proven either way. `WHERE job_id LIKE :p` is the honest shape of this: the pattern is
  a bound parameter, so what it matches is not in the file at all.

## How it reads the tree

Not by stripping comments: by never looking at them. Every statement of this kind
lives inside a string literal, so `ast` collects the literals and **skips the
docstrings** — the inverse of `test_prose_citations.py::_prose_of`. That matters:
`test_agent_privacy.py`'s docstring says «a `DELETE FROM agent_sessions` in a
migration would have come out green», and the house's discipline is that prose
explaining a trap beside its fix must not accuse itself (the `CamposVolar` case of
#211). A comment is invisible here for free, which is stronger than a lexer.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

#: Where a test writes rows into the real database. `packages/shared-domain/tests`
#: is deliberately out: nothing there touches Postgres, and this file lives in it.
TEST_TREES = ("apps/worker/tests", "apps/api/tests", "packages/aerset-cloud/tests")

#: The columns that can never name the rows of the test that wrote them, each with
#: the measurement that put it here. They are what the PRODUCT selects by, which is
#: why no `WHERE` over them is private to anybody.
SUSPECT_COLUMNS = {
    # `DELETE FROM flight_import_jobs WHERE status = 'queued'` answered the 404 in
    # `test_dji_import_route.py` on 2026-09-12, and took `dev-tenant`'s row too.
    "status",
    # `DELETE FROM notifications WHERE kind = :k` took the canary's battery, fleet
    # and training notices, and `user_notifications` the person's.
    "kind",
}

#: **`bucket` is NOT on that list, and the exclusion is measured rather than
#: charitable.** The statement that took the platform's DJI brake was
#: `DELETE FROM rate_limit WHERE bucket LIKE 'dji:keychain%'`, so the column looks
#: like a candidate — and it is not, because what makes a column suspect is that its
#: VOCABULARY belongs to the product. A test cannot mint a `status` or a `kind`; it
#: mints bucket names all the time, and **nine statements in these two trees delete
#: exactly the buckets they created**, by name, out of a registry — `conftest.py`,
#: `test_rate_limit_api.py`, `test_rate_limit_sweep.py`, `test_public_zones_cache.py`
#: (twice), `test_meta_data_deletion.py`, `test_meteo_usage.py`,
#: `test_notam_notes_locale.py` and `test_planetary_kp.py`. Listing `bucket` would
#: accuse the nine to catch the one, and a list of false accusations is a list
#: somebody silences. What the DJI statement really was is a PREFIX over a product
#: constant, i.e. the blind spot written in the header.
_BUCKET_IS_A_NAME_A_TEST_CAN_MINT = "see above"

#: A comparison whose right-hand side is a literal carrying a wildcard: `tenant_id LIKE
#: 'bat-%'`, `slug ILIKE 'probe-%'`. The column it names is claiming a CONVENTION and not
#: a row, so the sweep subtracts it from the columns the `WHERE` offers — a statement
#: whose only claim is one of these is left with nothing.
#: Case SENSITIVE like the rest of this file, and `%` is the wildcard that matters: `_`
#: matches one character and shows up inside ordinary names (`in_impago_test`), so
#: treating it as a pattern would call `WHERE bucket = 'a_b'` a convention.
#:
#: **The `||` at the end is a measured exclusion, exactly like `bucket`.** Three files
#: write `WHERE bucket LIKE 'meteo:%' || :id` (`test_meteo_usage.py`,
#: `test_planetary_kp.py`, `test_notam_notes_locale.py`): the wildcard is in the middle
#: of an expression that ENDS in a bound identifier, so the statement names one bucket —
#: its own — and the first cut of this rule reported all three. A literal followed by a
#: concatenation is not a literal pattern, and what it concatenates is a parameter, i.e.
#: the unknown this file already treats as owning.
_PATTERN = re.compile(
    r"(?P<col>[\w.\"]+)\s+(?:NOT\s+)?I?LIKE\s+'(?P<pattern>[^']*%[^']*)'(?!\s*\|\|)"
)

#: Statements this file sweeps, and nothing else. A `DELETE` and a `TRUNCATE` are the
#: two ways to empty a table out from under another consumer.
#: **Case SENSITIVE, and that is the whole defence against prose.** Every statement
#: in these two trees writes its keywords in upper case, and an assertion message
#: that happens to say «must not truncate it» is not a statement — the first version
#: of this file matched it with `re.IGNORECASE` and reported the sentence as a bug.
_DELETE = re.compile(r"\bDELETE\s+FROM\s+(?P<table>[\w.\"{}]+)")
_TRUNCATE = re.compile(r"\bTRUNCATE\s+(?:TABLE\s+)?(?P<table>[\w.\"{}]+)")

#: Where a statement ends inside a literal: the next statement, or a `;`, or the end.
_END = re.compile(r";|\bDELETE\s+FROM\b|\bTRUNCATE\b|\bINSERT\s+INTO\b|\bUPDATE\b")

#: Words that appear in a `WHERE` and are not columns. Deliberately SHORT: anything
#: it does not know is treated as a column, which fails towards «this names its own
#: rows» — the direction that does not accuse honest code.
_NOT_A_COLUMN = {
    "and",
    "or",
    "not",
    "in",
    "is",
    "null",
    "like",
    "ilike",
    "any",
    "all",
    "exists",
    "select",
    "from",
    "where",
    "true",
    "false",
    "between",
    "now",
    "interval",
    "current_setting",
    "make_interval",
    "days",
    "text",
    "cast",
    "as",
}

#: Statements that are red by the rule above and stay, each with its reason. **It may
#: only shrink**, and `test_every_exception_still_protects_something` empties it as
#: the suites are fixed instead of leaving entries sitting there for ever.
#:
#: **The pattern rule of wave 79 added NONE**, and that is the measurement that made it
#: affordable: the three suites it would have accused were converted to own their rows in
#: the same change, and the only statements it reported besides them were the three
#: `'meteo:%' || :id` ones, which are honest and are handled by the rule itself rather
#: than by an entry here. An exception list is the last resort, not the landing place.
EXCEPTIONS_WITH_REASON: dict[tuple[str, str], str] = {
    (
        "apps/api/tests/test_agent_privacy.py",
        "DELETE FROM agent_sessions",
    ): (
        "The measurement that decided migration 0076: with the production owner and "
        "no context this statement takes ZERO rows, silently. What it asserts is that "
        "count, so `WHERE false` would make the zero vacuous — the whole point is the "
        "unqualified words. It runs inside a transaction that is rolled back, and "
        "measured on 2026-09-12 the file deletes nothing: agent_sessions 17 and "
        "agent_messages 32 before and after."
    ),
    (
        "apps/api/tests/test_agent_privacy.py",
        "TRUNCATE agent_sessions, agent_messages",
    ): (
        "The other half of the same measurement: `TRUNCATE` is not SELECT/INSERT/"
        "UPDATE/DELETE, so RLS does not touch it — it empties both tables under "
        "FORCE and with no context, which is what migration 0076 had to know before "
        "choosing how to delete. Rolled back, and it takes an ACCESS EXCLUSIVE lock "
        "for the length of that transaction, which is why it is not run casually."
    ),
}


# --------------------------------------------------------------------------- #
# Reading the tree
# --------------------------------------------------------------------------- #


def _python_files() -> list[Path]:
    found: list[Path] = []
    for tree in TEST_TREES:
        found.extend(sorted((ROOT / tree).rglob("*.py")))
    return found


def _docstring_nodes(parsed: ast.AST) -> set[int]:
    """The `id()` of every string node that is PROSE and not a statement.

    Without this the sweep accuses the very files that explain the trap beside its
    fix — `test_agent_privacy.py` quotes the statement in its docstring, on purpose.
    """
    prose: set[int] = set()
    for node in ast.walk(parsed):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if (
            node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            prose.add(id(node.body[0].value))
    return prose


def _refusal_regions(parsed: ast.AST) -> list[tuple[int, int]]:
    """Line ranges where an unqualified statement is a PROBE and not a cleanup.

    A `with pytest.raises(...)` block, plus any loop whose body contains one — that
    second half is what covers the four files that put the statements in a tuple and
    iterate them. It is LEXICAL and not «somewhere in this function», so a
    `pytest.raises` that belongs to another assertion does not launder a delete
    sitting next to it.
    """
    regions: list[tuple[int, int]] = []

    def _raises(node: ast.AST) -> bool:
        if not isinstance(node, ast.With | ast.AsyncWith):
            return False
        for item in node.items:
            call = item.context_expr
            if isinstance(call, ast.Call):
                target = call.func
                name = (
                    target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
                )
                if name == "raises":
                    return True
        return False

    for node in ast.walk(parsed):
        loops_over_one = isinstance(node, ast.For | ast.AsyncFor | ast.While) and any(
            _raises(inner) for stmt in node.body for inner in ast.walk(stmt)
        )
        if _raises(node) or loops_over_one:
            regions.append((node.lineno, node.end_lineno or node.lineno))
    return regions


def _sql_of(node: ast.AST) -> str | None:
    """The text of a string literal, with an f-string's holes kept VISIBLE.

    `f"DELETE FROM {table}"` has to stay recognisable as a delete over a table this
    reader cannot name — that is `test_agent_isolation.py`'s shape, and turning the
    hole into an empty string would hide the statement instead of reporting it.
    """
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        pieces: list[str] = []
        for part in node.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                pieces.append(part.value)
            else:
                pieces.append("{…}")
        return "".join(pieces)
    return None


# --------------------------------------------------------------------------- #
# Reading one statement
# --------------------------------------------------------------------------- #


def _where_of(sql: str, after: int) -> str | None:
    """The `WHERE` clause of the statement that starts at `after`, or `None`."""
    end = len(sql)
    tail = _END.search(sql, after)
    if tail is not None:
        end = tail.start()
    clause = sql[after:end]
    match = re.search(r"\bWHERE\b", clause)
    return None if match is None else clause[match.end() :]


def _columns_in(where: str) -> set[str] | None:
    """The columns a `WHERE` names, or `None` when one of them is a placeholder.

    look like identifiers otherwise, and the second would make every scoped delete
    look like it names a column called `t`.
    """
    if "{…}" in where:
        return None
    text = re.sub(r"'[^']*'", " ", where)
    text = re.sub(r":\w+", " ", text)
    return {word for word in re.findall(r"[a-z_][a-z0-9_]*", text) if word not in _NOT_A_COLUMN}


def _pattern_columns(where: str) -> set[str]:
    """The columns whose only claim in this `WHERE` is a literal wildcard pattern.

    A qualified name (`f.tenant_id`) is broken into its words, because that is how
    `_columns_in` reads the same text — otherwise the subtraction below would never
    match and the rule would be silently dead.
    """
    named: set[str] = set()
    for match in _PATTERN.finditer(where):
        named.update(re.findall(r"[a-z_][a-z0-9_]*", match.group("col")))
    return named


def _unowned(sql: str) -> list[str]:
    """The statements in `sql` that name no rows of their own, as written."""
    found: list[str] = []
    for pattern in (_DELETE, _TRUNCATE):
        for match in pattern.finditer(sql):
            table = match.group("table")
            where = _where_of(sql, match.end())
            if where is None:
                found.append(_normalise(sql, match.start()))
                continue
            columns = _columns_in(where)
            if columns is None:
                continue
            # SUBTRACTED and not accused: a column compared against a literal pattern
            # stops counting as a name, so `tenant_id LIKE 'bat-%'` is left with
            # nothing while `tenant_id = :t AND slug LIKE 'probe-%'` still has one.
            # The empty set is a subset of anything, so this one condition covers a
            # `WHERE` with no columns at all as well.
            if (columns - _pattern_columns(where)) <= SUSPECT_COLUMNS:
                found.append(_normalise(sql, match.start()))
            _ = table
    return found


def _normalise(sql: str, start: int) -> str:
    """How the statement is named in a failure and in the exception list."""
    end = len(sql)
    tail = _END.search(sql, start + 6)
    if tail is not None:
        end = tail.start()
    return " ".join(sql[start:end].split())


def _statements() -> list[tuple[str, int, str]]:
    """(relative file, line, statement) for every unowned statement in the trees."""
    found: list[tuple[str, int, str]] = []
    for path in _python_files():
        source = path.read_text(encoding="utf-8")
        parsed = ast.parse(source)
        prose = _docstring_nodes(parsed)
        regions = _refusal_regions(parsed)
        relative = str(path.relative_to(ROOT))
        for node in ast.walk(parsed):
            if not isinstance(node, ast.Constant | ast.JoinedStr) or id(node) in prose:
                continue
            sql = _sql_of(node)
            if sql is None or ("DELETE" not in sql and "TRUNCATE" not in sql):
                continue
            line = node.lineno
            if any(start <= line <= stop for start, stop in regions):
                continue
            for statement in _unowned(sql):
                found.append((relative, line, statement))
    return found


# --------------------------------------------------------------------------- #
# The sweep
# --------------------------------------------------------------------------- #


def test_no_test_deletes_rows_it_cannot_name_as_its_own() -> None:
    """The whole of this file.

    A statement that comes out here does not have a bug in it: it has a SCOPE that
    reaches other people's rows, and the fix is for the test to own what it writes —
    a schema of its own when the job reads a platform queue, the studio and the
    account and the spot remembered by id when the job walks tenants. See
    `apps/worker/tests/conftest.py`.
    """
    offenders = [
        (path, line, statement)
        for path, line, statement in _statements()
        if (path, statement) not in EXCEPTIONS_WITH_REASON
    ]
    assert not offenders, "\n".join(
        f"{path}:{line} — `{statement}` names no rows of its own. "
        "Own them (see apps/worker/tests/conftest.py) or write down why it is safe."
        for path, line, statement in offenders
    )


def test_every_exception_still_protects_something() -> None:
    """An entry that no longer covers a live statement has to be deleted.

    Otherwise the list only ever grows, and a list that only grows stops meaning
    anything. Same discipline as `NO_RLS_WITH_REASON` and `NOT_VALIDATED_WITH_REASON`.
    """
    live = {(path, statement) for path, _, statement in _statements()}
    stale = sorted(key for key in EXCEPTIONS_WITH_REASON if key not in live)
    assert not stale, f"these exceptions no longer protect anything and must be removed: {stale}"


def test_every_exception_says_why() -> None:
    for (path, statement), reason in EXCEPTIONS_WITH_REASON.items():
        assert len(reason) > 80, f"{path}: `{statement}` needs a reason, not a note"


# --------------------------------------------------------------------------- #
# The probe, in both directions
# --------------------------------------------------------------------------- #

#: What a cleanup that reaches other people's rows looks like, one per rule.
_CAUGHT = (
    'text("DELETE FROM agent_sessions")',
    "text(\"DELETE FROM flight_import_jobs WHERE status = 'queued'\")",
    'text("DELETE FROM notifications WHERE kind = :k")',
    'text("TRUNCATE agent_sessions, agent_messages")',
    'text("DELETE FROM notifications WHERE true")',
    # The four statements of wave 79, each one measured taking a canary row. The first
    # used to be in `_ALLOWED` below, with the blind spot written beside it.
    "text(\"DELETE FROM flights WHERE tenant_id LIKE 'bat-%'\")",
    "text(\"DELETE FROM organization WHERE id LIKE 'bfb-%'\")",
    "text(\"DELETE FROM notifications WHERE dedupe_key LIKE 'impago:in_impago_test%'\")",
    "text(\"DELETE FROM rate_limit WHERE bucket LIKE 'dji:keychain%'\")",
    # And the same thing with the pattern in the middle or at the end: what is being
    # subtracted is a WILDCARD literal, not the word «prefix».
    "text(\"DELETE FROM spots WHERE slug ILIKE '%-probe'\")",
)

#: What honest cleanup looks like. Every one of these is a real statement from these
#: two trees, so a rule that accused them would be accusing the product.
_ALLOWED = (
    'text("DELETE FROM organization WHERE id = ANY(:ids)")',
    'text("DELETE FROM rate_limit WHERE bucket = :b")',
    'text("DELETE FROM rate_limit WHERE bucket = ANY(:cubos)")',
    'text("DELETE FROM spots WHERE slug = :s")',
    # A pattern that is a bound PARAMETER: what it matches is not in the file, so the
    # reader cannot say either way and says nothing. `test_watchdog.py`'s shape.
    'text("DELETE FROM job_runs WHERE job_id LIKE :p")',
    'text("DELETE FROM rate_limit WHERE bucket LIKE :like")',
    # A pattern BESIDE a name: subtracted, not accused. This is what the three suites
    # of wave 79 would look like if they still wanted the pattern at all.
    "text(\"DELETE FROM flights WHERE tenant_id = :t AND place LIKE 'Canary%'\")",
    # An underscore is not a wildcard as far as this file is concerned: it is in half
    # the identifiers of the schema, and `= 'in_impago_test'` names one row.
    "text(\"DELETE FROM notifications WHERE dedupe_key = 'impago:in_impago_test'\")",
    # A literal that is CONCATENATED with a bound id: the three meteo files' own shape,
    # and the reason the pattern rule stops at the closing quote.
    "text(\"DELETE FROM rate_limit WHERE bucket LIKE 'meteo:%' || :id\")",
    'text("DELETE FROM contact_message WHERE email = ANY(:e)")',
    'text("DELETE FROM corpus_documents WHERE source = :s")',
    "text(\"DELETE FROM flight_import_jobs WHERE created_at < now() - interval '20 days'\")",
)


def _scan(source: str) -> list[str]:
    """`_unowned` over a synthetic module, through the same reader the sweep uses."""
    parsed = ast.parse(source)
    prose = _docstring_nodes(parsed)
    regions = _refusal_regions(parsed)
    found: list[str] = []
    for node in ast.walk(parsed):
        if not isinstance(node, ast.Constant | ast.JoinedStr) or id(node) in prose:
            continue
        sql = _sql_of(node)
        if sql is None:
            continue
        if any(start <= node.lineno <= stop for start, stop in regions):
            continue
        found.extend(_unowned(sql))
    return found


@pytest.mark.parametrize("statement", _CAUGHT)
def test_the_sweep_catches_a_cleanup_that_reaches_other_peoples_rows(statement: str) -> None:
    assert _scan(f"async def f(conn):\n    await conn.execute({statement})\n"), (
        f"the sweep does not see `{statement}`, so it cannot see the bug it exists for"
    )


@pytest.mark.parametrize("statement", _ALLOWED)
def test_the_sweep_leaves_honest_cleanup_alone(statement: str) -> None:
    assert not _scan(f"async def f(conn):\n    await conn.execute({statement})\n"), (
        f"the sweep accuses `{statement}`, which names its own rows"
    )


def test_a_refusal_probe_is_not_a_cleanup() -> None:
    """The exemption, and its edge.

    Inside the `with`, an unqualified delete is a measurement. OUTSIDE it — in a
    function that happens to assert a refusal about something else — it is a delete,
    and that is exactly `test_agent_privacy.py`'s `TRUNCATE`.
    """
    inside = (
        "async def f(conn):\n"
        "    with pytest.raises(Exception):\n"
        '        await conn.execute(text("DELETE FROM corpus_documents"))\n'
    )
    assert not _scan(inside)

    in_a_loop = (
        "async def f(conn):\n"
        '    for statement in ("DELETE FROM model_choices",):\n'
        "        with pytest.raises(Exception):\n"
        "            await conn.execute(text(statement))\n"
    )
    assert not _scan(in_a_loop)

    beside_it = (
        "async def f(conn):\n"
        '    await conn.execute(text("TRUNCATE agent_sessions"))\n'
        "    with pytest.raises(Exception):\n"
        '        await conn.execute(text("ALTER TABLE agent_sessions ADD COLUMN x text NOT NULL"))\n'
    )
    assert _scan(beside_it), "a raises further down laundered a delete above it"


def test_prose_that_explains_the_trap_is_not_accused() -> None:
    """The `CamposVolar` rule (#211) applied here: a docstring and a comment quoting
    the statement are invisible, so a file can document what it chases."""
    source = (
        '"""A `DELETE FROM agent_sessions` in a migration would have come out green."""\n'
        "\n"
        "\n"
        "async def f(conn):\n"
        '    """Not `DELETE FROM notifications` either."""\n'
        "    # And not TRUNCATE agent_sessions in a comment.\n"
        "    return None\n"
    )
    assert not _scan(source)
