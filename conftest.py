# SPDX-License-Identifier: AGPL-3.0-or-later
"""ONE pytest at a time against one local Postgres, and it is refused rather than red.

This file exists because of a measurement, not a preference. On 2026-09-11 a full
`uv run pytest -q` that overlapped with another lane's run produced 16-17 failures
that never reproduce in isolation, and on 2026-09-12 the same overlap was narrowed
to two of them with a traceback: `test_dji_import_route.py::test_confirming_…`
answered **404 «No encontramos la importación»** because
`apps/worker/tests/test_dji_import.py::a_queue_of_my_own` had run

    DELETE FROM flight_import_jobs WHERE status = 'queued'

with `app.platform` on — i.e. every queued row on the PLATFORM, including the row
the other process had just written.

## Why the fix is a lock and not a narrower `DELETE`

Because scoping that statement would not be enough, and that is the whole argument.
`import_dji_logs`, `export_histories`, `check_battery_health`, `fleet_alerts`,
`training_currency` and `spot_suggestions` are PLATFORM jobs: each one reads the
whole queue or walks every tenant, which is the point of them. So a second process's
rows are *visible* to the job under test even if nobody deletes anything, and the
counts these tests assert on move. Per-process tenant prefixes cannot fix that
either — the debris is selected by `status` and by `kind`, never by tenant.

Measured against the alternatives:

* **Scope every cross-tenant cleanup**: ~10 files across two suites, and it fixes
  the deletes while leaving the visibility half broken. Not sufficient.
* **A schema per test**, as `test_corpus_purge.py` and now
  `test_history_export.py` do: correct, and the right tool when a single file
  drives a queue. Applied to every platform job it is a rewrite of ten files that
  would each have to copy the definers their pass calls.
* **This**: one advisory lock, ~40 lines, in one place, and it makes the failure
  mode «refused with a sentence» instead of «red in somebody else's suite».

**A lock IN THE DATABASE and not a lock file**, because the resource being shared
is the database: an advisory lock is released when the connection dies, so there is
no stale file to explain after a `Ctrl-C`, it works from two worktrees or two
checkouts, and it is visible in `pg_locks` to whoever asks why.

It is not a guard against the local `worker` CONTAINER, which is a third consumer
of those same queues and is documented separately (`docker compose stop worker`).
A test that must survive it isolates its rows instead.

## And, inside CI only, a skip for a refused LOCAL connection is a failure (#285)

Since #190 the CI has a Postgres, so a database test that skips there because it
could not connect is not «no database here»: it is a test reading its URL from a
name the CI never set, falling back to `localhost:5433` and finding nothing. That
is how ~1.349 of 1.385 skips hid for a day with the job green (measured 2026-09-23).
`packages/shared-domain/tests/test_ci_database_urls.py` crosses the names
textually; this hook is the half that sees what text cannot (a name built at run
time, a URL with no variable in front of it). It acts only when `CI` or
`GITHUB_ACTIONS` is set — a laptop with no database still skips, which is the
honest answer there — and only on a refusal from a LOCAL address: a third party that
does not answer is the `network` marker's business.
"""

from __future__ import annotations

import asyncio
import os
import re
from typing import Any

import pytest

#: The SQLAlchemy URL the suites already agree on, as asyncpg wants it.
_URL = os.getenv("ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset")

#: `pg_try_advisory_lock(int4, int4)` and not the bigint form, so `pg_locks` can be
#: read back with two plain integers when somebody investigates. The two halves are
#: "LOWL" and "EVEL" as ASCII, which is stable across runs — `hash()` is not.
_LOCK = (0x4C4F574C, 0x4556454C)

#: The way out, for somebody who KNOWS the two runs cannot collide (two databases,
#: or a single file that touches no platform queue). Named in the refusal.
_ESCAPE = "AERSET_TEST_ALLOW_CONCURRENT"

#: How long to WAIT for the other run before refusing, and it is not politeness: in
#: a wave with four lanes the common overlap is somebody running ONE file for twenty
#: seconds, and refusing that is a worse tool than waiting it out. A full suite is
#: 3-5 minutes, so this ceiling separates the two cases by itself — it waits out a
#: file and refuses a suite. `pg_advisory_lock` would also wait, but silently and
#: for ever, which reads as a hung terminal.
_WAIT_S = float(os.environ.get("AERSET_TEST_WAIT_S", "90"))

_held: dict[str, Any] = {}


def _dsn() -> str:
    return _URL.replace("postgresql+asyncpg://", "postgresql://", 1)


def _name(argv: list[str]) -> str:
    """What the other run will read in the refusal: its pid and what it was asked to
    run. 63 bytes is `application_name`'s ceiling (NAMEDATALEN), so the pid comes
    first and the paths are trimmed."""
    return f"pytest[{os.getpid()}] {' '.join(argv) or 'all'}"[:63]


async def _holder(connection) -> str | None:
    return await connection.fetchval(
        """
        SELECT a.application_name || ' since ' || to_char(a.backend_start, 'HH24:MI:SS')
          FROM pg_locks l JOIN pg_stat_activity a USING (pid)
         WHERE l.locktype = 'advisory' AND l.granted
           AND l.classid = $1 AND l.objid = $2
         LIMIT 1
        """,
        *_LOCK,
    )


async def _take(argv: list[str]) -> tuple[bool, str | None]:
    """Take the lock, waiting out a short run, or say who holds it."""
    import asyncpg

    connection = await asyncpg.connect(_dsn(), server_settings={"application_name": _name(argv)})
    _held["connection"] = connection
    if await connection.fetchval("SELECT pg_try_advisory_lock($1, $2)", *_LOCK):
        return True, None

    holder = await _holder(connection)
    print(
        f"\nwaiting up to {_WAIT_S:.0f}s for the other pytest on this Postgres "
        f"({holder or 'holder unknown'})…",
        flush=True,
    )
    deadline = asyncio.get_running_loop().time() + _WAIT_S
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(2)
        if await connection.fetchval("SELECT pg_try_advisory_lock($1, $2)", *_LOCK):
            return True, None
    return False, await _holder(connection) or holder


async def _release() -> None:
    connection = _held.pop("connection", None)
    if connection is not None:
        await connection.close()


def pytest_configure(config: pytest.Config) -> None:
    """Before collection and not in a fixture, so the refusal costs no test time."""
    if os.environ.get(_ESCAPE) == "1" or config.option.collectonly:
        return
    loop = asyncio.new_event_loop()
    try:
        got, holder = loop.run_until_complete(_take(list(config.args)))
    except Exception:
        # No database, or no asyncpg: every test that needs Postgres already skips
        # by itself, and a guard that cannot reach the resource has nothing to guard.
        loop.run_until_complete(_release())
        loop.close()
        return
    if not got:
        loop.run_until_complete(_release())
        loop.close()
        raise pytest.UsageError(
            f"another pytest is STILL running against this Postgres after {_WAIT_S:.0f}s "
            f"({holder or 'holder unknown'}).\n"
            "  Two runs on one local database do NOT produce independent results: the "
            "platform jobs read the WHOLE queue and several fixtures clean by `status` "
            "or by `kind` across every tenant, so each run deletes rows the other one "
            "is asserting on. Measured on 2026-09-12: a 404 on "
            "`test_dji_import_route.py` caused by the worker suite's queue cleanup.\n"
            "  Wait for it to finish, or run against another database "
            f"(ADMIN_DATABASE_URL), or set {_ESCAPE}=1 if you know these two cannot "
            "collide."
        )
    _held["loop"] = loop


def pytest_unconfigure(config: pytest.Config) -> None:
    loop = _held.pop("loop", None)
    if loop is None:
        return
    loop.run_until_complete(_release())
    loop.close()


#: A connection refused (or not found) at a LOCAL address, in the words asyncpg,
#: psycopg and the OS use — the reason a database test skips with when the URL it
#: read points at nothing. Both halves are required, so an unreachable third party
#: (ENAIRE, IEPNB, Open-Meteo) never trips it.
_REFUSED = re.compile(
    r"connect call failed|connection refused|could not connect|errno (61|111)", re.I
)
_LOCAL = re.compile(r"127\.0\.0\.1|localhost|'::1'|\[::1\]")


def local_database_refused(reason: str) -> bool:
    return bool(_REFUSED.search(reason) and _LOCAL.search(reason))


def _in_ci() -> bool:
    return bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))


#: Set ONLY by `.github/workflows/network-tests.yaml`. There a `network` test that
#: skips (the third party did not answer, or the runner cannot reach it) is a FAILURE:
#: the schedule exists to measure those services, and four skips would be a green
#: run that measured nothing, every 6 h, for ever. A laptop and the mandatory CI
#: keep skipping as before (#499).
NETWORK_SKIPS_FAIL = "AERSET_NETWORK_SKIPS_FAIL"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo):
    outcome = yield
    report = outcome.get_result()
    if (
        report.skipped
        and os.environ.get(NETWORK_SKIPS_FAIL) == "1"
        and item.get_closest_marker("network") is not None
    ):
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr
        report.outcome = "failed"
        report.longrepr = (
            f"a `network` test skipped inside the scheduled run ({reason}). Here a skip "
            f"is a failure ({NETWORK_SKIPS_FAIL}=1): the service did not answer."
        )
        return
    if not (report.skipped and _in_ci()) or not isinstance(report.longrepr, tuple):
        return
    reason = str(report.longrepr[2])
    if local_database_refused(reason):
        report.outcome = "failed"
        report.longrepr = (
            f"skipped for a refused LOCAL database connection inside CI ({reason}). "
            "The CI has its own Postgres (scripts/ci_postgres.sh): this test read its "
            "URL from a name that script does not write — see "
            "packages/shared-domain/tests/test_ci_database_urls.py (#285)."
        )
