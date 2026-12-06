# SPDX-License-Identifier: AGPL-3.0-or-later
"""The net that did not exist before: no test of this service may call a provider.

`pydantic_ai.models.ALLOW_MODEL_REQUESTS = False` makes any attempt to reach a
real model raise instead of spending money, and it is set at IMPORT of this
module — before a test collects, before a fixture builds an agent — because a
flag set inside a fixture protects only the tests that ask for the fixture.

The engine that shipped before wave 89 had no equivalent: its 178 tests faked the
SDK by substituting `engine._client`, so a test that forgot to substitute made a
real call. Here the double is the MODEL (`TestModel` for shape, `FunctionModel`
for exact behaviour) and the flag is what says so out loud.

## Two kinds of double, and they are not interchangeable

* **A fake session** (`FakeSession`) is for tests about the EVENT MAPPING: which
  events come out, in what order, with what fields. No tool of theirs reads a
  row, so a database would only make them slower and flakier.
* **A real Postgres connection, with the application's role**, is for everything
  that asserts a property OF the database: that a failing tool does not take the
  transaction down with it, and that the tenant frontier holds. A double there
  would prove that the double behaves like the double.

**The role is `aerset_app` and not `aerset_agent`**, because migration 0129 —
lane 89a's, which mints the agent's own `SELECT`-only role — has not landed in
this database yet. What these tests assert is true of either: they are about
SAVEPOINT semantics and about RLS, and `aerset_app` is `NOSUPERUSER
NOBYPASSRLS` exactly as the new one will be. Lane 89b reports it.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from agent_harness import (
    APP_URL,
    OWNER_URL,
    FakeSession,
    a_deps,
    a_request,
    app_engine,
    collect,
    kinds,
)
from pydantic_ai import models

from aerset_agent import geo

# Set at import, not in a fixture. See the header.
models.ALLOW_MODEL_REQUESTS = False

#: The doubles and factories live in `agent_harness.py`, which is a module with a
#: name of its OWN — `conftest` collides with `apps/api/tests/conftest.py` in a
#: full run, and the collision is silent until a test imports a name by it. They
#: are re-exported here so a file that already asks `conftest` for them keeps
#: working; the module to import from is the harness.
__all__ = [
    "APP_URL",
    "OWNER_URL",
    "FakeSession",
    "a_deps",
    "a_request",
    "app_engine",
    "collect",
    "kinds",
]


@pytest.fixture(autouse=True)
def _fresh_geocoder_state() -> Iterator[None]:
    """The geocoder's cache and its warn-once latch are PROCESS state (`geo.py`,
    per replica on purpose); a test must not inherit what the previous one
    resolved. Here and not in `geo_harness.py`: an autouse fixture only registers
    from a conftest, and the first version of the two suites learned that by
    reading a cached «santander» in a test that had never asked for it."""
    geo._reset_for_tests()
    yield
    geo._reset_for_tests()


@pytest.fixture(autouse=True)
def _no_provider_requests() -> None:
    """A test that flipped the flag must not leave it flipped for the next one."""
    assert models.ALLOW_MODEL_REQUESTS is False, (
        "a test enabled real model requests; this suite never calls a provider"
    )
