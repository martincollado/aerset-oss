# SPDX-License-Identifier: AGPL-3.0-or-later
"""A `NOT VALID` constraint is a decision with an expiry date.

Issue #174. 0066 added `ck_documents_kind` on `documents.kind` **`NOT VALID`**
deliberately, and that decision was the right one the day it was taken: it binds
what is new, leaves what is old as it is and cannot bring a deployment down over
an old row nobody had counted — the migration `Job` is an ArgoCD PreSync *hook*,
so a constraint that does not validate jams the whole deployment.

**The problem is not the `NOT VALID`, it is that nobody remembers it.** A
constraint that is declared and unvalidated reads just like a validated one in
any `\\d+`, gives no error at all, appears on no screen and the planner cannot
lean on it either. While it is known to be there it is a decision; the moment it
is forgotten it is an assertion about the data that nobody has ever checked.

So the debt is not closed by validating that one —that is migration **0070**, one
line— but with this walk, which is what stops the NEXT one from being left half
done without anybody finding out. Same shape as `NO_RLS_WITH_REASON` in
`test_tenant_isolation.py` and `WITHOUT_THE_SWITCH_WITH_REASON` in
`test_definer_under_force.py`: the system catalog is walked instead of a
hand-written list, the exceptions carry their reason, and the list **may only
shrink**. Walking the catalog is what found `extension_tokens`.

The first time it ran it answered the question the issue opens with: in local, in
stg and in production `ck_documents_kind` was the **only** unvalidated constraint
in the whole schema — no other `CHECK`, no foreign key.

## It skips, it never passes in silence

This is asserted of the LIVE database, not of the migration tree. With no
PostgreSQL in front nothing can be asserted, so it skips — the same criterion as
the rest of the schema tests.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: Constraints that are declared and **unvalidated**, each one with its reason
#: written down. The key is `table.constraint`, because a constraint's name is
#: only unique within its table.
#:
#: **This list may only SHRINK**, and `test_no_exception_is_left_over` enforces
#: it: as soon as one is validated it has to be taken out of here. Just like
#: `NO_RLS_WITH_REASON`, it is the debt made visible in a diff.
#:
#: A useful reason says **what is missing to be able to validate it**, not that
#: it was decided that way: «cuenta las filas de los tres entornos y valida» is a
#: task; «va NOT VALID» is the same sentence that is already in the migration and
#: nobody moves it.
#:
#: **It has been empty since migration 0070** (issue #174), which took away the
#: only entry it would have had. An empty dictionary here is not a gap to be
#: filled: it is the assertion that in this schema every declared constraint
#: holds over what was already written too.
NOT_VALIDATED_WITH_REASON: dict[str, str] = {}

#: The walk. `connamespace` and not `relnamespace` so as not to leave out DOMAIN
#: constraints, which also admit `NOT VALID` and hang off no table
#: (`conrelid = 0`). Today there is none and that is exactly why it goes into the
#: query: the day there is one, it comes in by itself.
_NOT_VALIDATED = """
SELECT coalesce(rel.relname, t.typname, '?') AS objeto,
       c.conname,
       c.contype::text,
       pg_get_constraintdef(c.oid)
  FROM pg_constraint c
  LEFT JOIN pg_class rel ON rel.oid = c.conrelid
  LEFT JOIN pg_type t ON t.oid = c.contypid
  JOIN pg_namespace n ON n.oid = c.connamespace
 WHERE n.nspname = 'public' AND NOT c.convalidated
 ORDER BY 1, 2
"""


@pytest_asyncio.fixture
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def owner_engine():
    """The owner role, which is the only one that can create the probe's constraint."""
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _not_validated(engine) -> dict[str, str]:
    """`{table.constraint: definition}` exactly as the live database sees it."""
    async with engine.connect() as conn:
        rows = (await conn.execute(text(_NOT_VALIDATED))).all()
    return {f"{relation}.{name}": definition for relation, name, _contype, definition in rows}


def _reproach(culprits: dict[str, str]) -> str:
    return (
        "Restricciones declaradas y SIN VALIDAR: "
        + "; ".join(f"{k} → {v}" for k, v in sorted(culprits.items()))
        + ". O se cuentan las filas de los tres entornos y se validan con un "
        "`ALTER TABLE … VALIDATE CONSTRAINT` en su migración —que toma un "
        "`SHARE UPDATE EXCLUSIVE` y por tanto no bloquea ni lecturas ni "
        "escrituras normales—, o se apuntan en NOT_VALIDATED_WITH_REASON diciendo "
        "qué falta para poder hacerlo. Y si alguna fila la viola, el arreglo no "
        "es ampliar la restricción: es decidir qué pasa con esa fila."
    )


async def test_no_constraint_is_left_unvalidated(app_engine):
    """`NOT VALID` is not read anywhere, so it has to be read here.

    An unvalidated constraint promises something about the NEW rows and asserts
    nothing about the ones that were already there. That can be exactly what was
    wanted —it was in 0066— but only while somebody remembers it, and nothing
    else remembered it.
    """
    culprits = {
        key: definition
        for key, definition in (await _not_validated(app_engine)).items()
        if key not in NOT_VALIDATED_WITH_REASON
    }
    assert not culprits, _reproach(culprits)


async def test_no_exception_is_left_over(app_engine):
    """The list may only shrink: a paid debt still written down stops being counted."""
    pending_ones = await _not_validated(app_engine)
    already_validated = sorted(k for k in NOT_VALIDATED_WITH_REASON if k not in pending_ones)
    assert not already_validated, (
        f"{already_validated} are already validated (or gone): drop them from NOT_VALIDATED_WITH_REASON."
    )
    without_reason = sorted(k for k, v in NOT_VALIDATED_WITH_REASON.items() if not v.strip())
    assert not without_reason, f"Exceptions with no written reason: {without_reason}"


async def test_the_probe_sees_what_it_looks_for(app_engine, owner_engine):
    """The walk has to be able to go RED, and that is not assumed.

    A catalog test whose query finds nothing is green for ever and measures
    nothing — it is the same failure the 0021 and 0048 tests had for months. So
    here the case is manufactured: a throwaway table with a `NOT VALID`
    constraint and a row that violates it (which is the only thing a `NOT VALID`
    lets you write), and it is checked that it comes out down the same path a
    real one would come out of.
    """
    suffix = uuid.uuid4().hex[:8]
    table = f"sonda_not_valid_{suffix}"
    constraint_name = f"ck_{table}"
    async with owner_engine.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {table} (v integer)"))
        await conn.execute(text(f"INSERT INTO {table}(v) VALUES (-1)"))
        await conn.execute(
            text(f"ALTER TABLE {table} ADD CONSTRAINT {constraint_name} CHECK (v > 0) NOT VALID")
        )
    try:
        seen = await _not_validated(app_engine)
        key = f"{table}.{constraint_name}"
        assert key in seen, (
            "The pg_constraint walk does not see a freshly created NOT VALID "
            "constraint. As long as that holds, this whole file is green by "
            "coincidence."
        )
        assert key not in NOT_VALIDATED_WITH_REASON
        assert "SIN VALIDAR" in _reproach({key: seen[key]})
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))

    # And once withdrawn, the walk goes back to green on its own.
    assert f"{table}.{constraint_name}" not in await _not_validated(app_engine)


async def test_the_document_kind_check_is_validated(app_engine):
    """0070, called by its name.

    The walk above would already fail if it went back to `NOT VALID`, but it
    would fail just the same if somebody DROPPED it — and a dropped constraint is
    a free `varchar(40)` again, which is where #82 came from. This asserts both
    halves: that it is still there and that it holds over what was already
    written too.
    """
    async with app_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT c.convalidated FROM pg_constraint c "
                    "JOIN pg_class rel ON rel.oid = c.conrelid "
                    "JOIN pg_namespace n ON n.oid = rel.relnamespace "
                    "WHERE n.nspname='public' AND rel.relname='documents' "
                    "  AND c.conname='ck_documents_kind'"
                )
            )
        ).first()
    assert row is not None, (
        "`ck_documents_kind` does not exist. Without it `documents.kind` is once again a "
        "varchar(40) that accepts any string coming off the form — issue #82."
    )
    assert row[0], "`ck_documents_kind` is back to NOT VALID: see migration 0070."
