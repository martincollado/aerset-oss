# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every database URL a test reads is one `scripts/ci_postgres.sh start` writes (#285).

Issue #190 put a Postgres in the CI and the promise was that «a test that needs the
database runs in CI». For about a hundred files it did not: they read their OWN
engines from `TEST_ADMIN_DATABASE_URL`, `TEST_APP_DATABASE_URL` or
`TEST_DATABASE_URL`, each with a default of `localhost:5433` — the laptop's compose
Postgres — and the script exported only `ADMIN_DATABASE_URL` and `DATABASE_URL`. On
the runner nothing listens on 5433, so those files SKIPPED; on a laptop
`scripts/ci_local.sh` sent them to the shared compose database while the app under
test read the ephemeral one. **Measured on 2026-09-23 with a CI-shaped run: 1.385
skipped, 1.349 of them for an unreachable database. With the three names exported:
65 skipped and 2 red**, and the red were real (the MITECO map tests reading an empty
table as «no protected area»).

Nothing failed while it was wrong, which is the shape this repository keeps paying
for: a skip is green. So this file crosses the two ends textually:

1. every name a test reads a Postgres URL from, with a default, is WRITTEN by the
   `start` branch of `scripts/ci_postgres.sh` — the one place the CI and
   `scripts/ci_local.sh` both get their URLs from (`test_ci_local.py` keeps those two
   mirrors of each other);
2. and it is written with the ROLE its default names. That half is not cosmetic: a
   `TEST_APP_DATABASE_URL` pointed at the owner would make every RLS test in the
   suite pass against a superuser, i.e. assert nothing, with no error anywhere —
   the trap CLAUDE.md opens its tenancy section with.

3. and no test carries a Postgres URL with credentials as a BARE literal, i.e. not
   as the default of one of those reads. That third half exists because the first
   dispatched CI of #285 found one the other two could not see:
   `apps/api/tests/test_studio_turn_token.py` had
   `APP_URL = "postgresql+asyncpg://aerset_app:…@localhost:5433/aerset"`, so it
   skipped on the runner (17 tests) and, on a laptop, ran against the SHARED compose
   database — which is why a local run never showed it.

What a test «reads a URL from» is found with `ast`, not with a regex: a call to
`os.environ.get`, `os.getenv` or `environ.get` whose default is a string literal
containing `postgresql`. A name built at run time is still invisible here — that is
the blind spot, and it is why the root `conftest.py` also refuses, inside CI, a skip
caused by a refused local connection
(`test_the_root_conftest_refuses_an_unreachable_skip_in_CI` below). That runtime
half is what caught `test_studio_turn_token.py`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

#: `packages/shared-domain/tests/` → repository root.
ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci_postgres.sh"

#: Where tests live. The root `conftest.py` counts: it opens the lock's connection.
TEST_TREES = sorted(p for p in ROOT.glob("apps/*/tests") if p.is_dir()) + sorted(
    p for p in ROOT.glob("packages/*/tests") if p.is_dir()
)
ROOT_CONFTEST = ROOT / "conftest.py"

_READERS = {"os.environ.get", "os.getenv", "environ.get", "getenv"}
_ROLE = re.compile(r"postgresql(?:\+\w+)?://([^:@/]+)")


def _test_files() -> list[Path]:
    files = [ROOT_CONFTEST]
    for tree in TEST_TREES:
        files.extend(p for p in tree.rglob("*.py") if "__pycache__" not in p.parts)
    return files


def database_urls_read(source: str) -> dict[str, set[str]]:
    """`{env name: {role in its default}}` for every URL read with a default."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and len(node.args) >= 2):
            continue
        if ast.unparse(node.func) not in _READERS:
            continue
        name, default = node.args[0], node.args[1]
        if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
            continue
        if not (isinstance(default, ast.Constant) and isinstance(default.value, str)):
            continue
        role = _ROLE.match(default.value)
        if role:
            found.setdefault(name.value, set()).add(role.group(1))
    return found


#: A Postgres URL that carries credentials, i.e. a whole connection string and not a
#: scheme being swapped (`url.replace("postgresql+asyncpg://", "postgresql://")`).
_FULL_URL = re.compile(r"postgresql(?:\+\w+)?://[^\s/@]+@")


def bare_database_urls(source: str) -> list[int]:
    """Lines of a full Postgres URL literal that is NOT the default of an env read."""
    tree = ast.parse(source)
    defaults = {
        id(node.args[1])
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and len(node.args) >= 2 and ast.unparse(node.func) in _READERS
    }
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _FULL_URL.match(node.value)
        and id(node) not in defaults
    ]


def urls_written(script: str) -> dict[str, str]:
    """`{env name: role}` for every URL the `start` branch writes to the state file."""
    start = re.search(r"^\s*start\)\n(.*?)^\s*;;", script, re.S | re.M)
    assert start, f"{SCRIPT.name} has no `start)` branch any more"
    written = {}
    for name, url in re.findall(r'echo "([A-Z_]+)=(postgresql[^"]*)"', start.group(1)):
        role = _ROLE.match(url)
        assert role, f"{name} is written with a URL this file cannot read the role of"
        written[name] = role.group(1)
    return written


@pytest.fixture(scope="module")
def read() -> dict[str, dict[str, set[str]]]:
    """`{env name: {role: {files}}}` across every test tree."""
    out: dict[str, dict[str, set[str]]] = {}
    for path in _test_files():
        for name, roles in database_urls_read(path.read_text(encoding="utf-8")).items():
            for role in roles:
                out.setdefault(name, {}).setdefault(role, set()).add(str(path.relative_to(ROOT)))
    return out


@pytest.fixture(scope="module")
def written() -> dict[str, str]:
    return urls_written(SCRIPT.read_text(encoding="utf-8"))


def test_the_sweep_finds_the_names_it_exists_for(read):
    """A cross that finds nothing is green for ever (#196): the three names of the
    issue and the two the apps read have to be SEEN before anything is asserted."""
    for name in (
        "ADMIN_DATABASE_URL",
        "DATABASE_URL",
        "TEST_ADMIN_DATABASE_URL",
        "TEST_APP_DATABASE_URL",
        "TEST_DATABASE_URL",
    ):
        assert name in read, f"no test reads {name} any more — or the sweep went blind"
    # And in the numbers of #285, give or take the files written since: a sweep
    # that suddenly sees ten files has stopped reading most of the tree.
    assert sum(len(files) for roles in read.values() for files in roles.values()) > 100


def test_every_database_url_a_test_reads_is_written_by_the_ci_script(read, written):
    missing = {
        name: sorted(files for roles in read[name].values() for files in roles)[:3]
        for name in read
        if name not in written
    }
    assert not missing, (
        f"tests read database URLs that `{SCRIPT.relative_to(ROOT)} start` does not "
        f"write: {missing}. On the runner those tests SKIP (nothing listens on the "
        "default), and on a laptop `ci_local.sh` sends them to the compose Postgres. "
        "Add an `echo` for the name in the `start` branch, with the role its default "
        "names."
    )


def test_each_url_is_written_with_the_role_its_default_names(read, written):
    wrong = {
        name: (sorted(roles), written[name])
        for name, roles in read.items()
        if name in written and set(roles) != {written[name]}
    }
    assert not wrong, (
        f"a name is written with a different ROLE than the tests default to: {wrong} "
        "(read roles, written role). An application-role URL pointed at the owner "
        "makes every RLS assertion behind it pass against a superuser."
    )


def test_no_test_carries_a_bare_database_url():
    bare = {}
    for path in _test_files():
        if path == Path(__file__):
            continue
        lines = bare_database_urls(path.read_text(encoding="utf-8"))
        if lines:
            bare[str(path.relative_to(ROOT))] = lines
    assert not bare, (
        f"tests carry a Postgres URL as a bare literal: {bare}. Read it from "
        "`TEST_ADMIN_DATABASE_URL` (owner) or `TEST_APP_DATABASE_URL` (application "
        "role) with that literal as the DEFAULT: bare, it skips on the CI's Postgres "
        "and runs against the shared compose database on a laptop."
    )


# ---------------------------------------------------------------------------
# The probes: each half has to be able to go red.
# ---------------------------------------------------------------------------


def test_the_probe_a_name_the_script_stops_writing_is_seen(read):
    script = SCRIPT.read_text(encoding="utf-8")
    mangled = re.sub(r'^\s*echo "TEST_APP_DATABASE_URL=[^\n]*\n', "", script, flags=re.M)
    assert mangled != script, "the probe no longer finds the line it removes"
    assert "TEST_APP_DATABASE_URL" in read
    assert "TEST_APP_DATABASE_URL" not in urls_written(mangled)


def test_the_probe_a_new_name_in_a_test_is_seen():
    source = (
        "import os\n"
        'URL = os.environ.get("TEST_OTHER_DATABASE_URL",\n'
        '    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset")\n'
    )
    assert database_urls_read(source) == {"TEST_OTHER_DATABASE_URL": {"aerset_app"}}


def test_the_probe_a_bare_url_is_seen_and_a_default_is_not():
    bare = 'APP_URL = "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"\n'
    read = (
        "import os\n"
        'APP_URL = os.environ.get("TEST_APP_DATABASE_URL",\n'
        '    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset")\n'
    )
    swap = 'dsn = url.replace("postgresql+asyncpg://", "postgresql://")\n'
    assert bare_database_urls(bare) == [1]
    assert bare_database_urls(read) == []
    assert bare_database_urls(swap) == []


def test_the_probe_a_swapped_role_is_seen():
    script = SCRIPT.read_text(encoding="utf-8")
    mangled = script.replace(
        'echo "TEST_APP_DATABASE_URL=postgresql+asyncpg://aerset_app:aerset_app@',
        'echo "TEST_APP_DATABASE_URL=postgresql+asyncpg://aerset:aerset@',
    )
    assert mangled != script, "the probe no longer finds the line it swaps"
    assert urls_written(mangled)["TEST_APP_DATABASE_URL"] == "aerset"


def test_the_root_conftest_refuses_an_unreachable_skip_in_CI():
    """The runtime half, for what this sweep cannot see (a name built at run time,
    a URL with no variable in front of it). Its predicate is checked here; the hook
    that applies it only acts when `CI` or `GITHUB_ACTIONS` is set."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("_root_conftest", ROOT_CONFTEST)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    refused = module.local_database_refused
    assert refused("database not available: [Errno 61] Connect call failed ('127.0.0.1', 5433)")
    assert refused("base de datos no disponible: [Errno 111] Connection refused (localhost)")
    assert refused("OSError: Multiple exceptions: [Errno 61] Connect call failed ('::1', 5433)")
    # A third party that does not answer is the `network` marker's business, not this.
    assert not refused("ENAIRE not reachable: [Errno 61] Connect call failed ('203.0.113.23', 443)")
    assert not refused("protected_areas held nothing, so this run seeded the sample")
    assert hasattr(module, "pytest_runtest_makereport")
