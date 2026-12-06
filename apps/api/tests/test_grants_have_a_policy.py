# SPDX-License-Identifier: AGPL-3.0-or-later
"""A GRANT the app role holds and no policy can ever match is a silent zero.

Issue #211 measured this once, on `spots`: migration 0029 wrote
`spots_lectura`, `spots_alta` and `spots_edicion` and **none for `DELETE`**,
while the `ALTER DEFAULT PRIVILEGES` of 0026 hands `DELETE` to `aerset_app`
on every new table. The privilege is there, the policy says no by **not
matching**, and PostgreSQL answers `DELETE 0` — no error, with the row in front
of the query. That was the eighth time this file's parent documented the shape
and the first that would have produced **a 204 having deleted nothing**.

`test_tenant_isolation.py::test_every_forced_table_has_at_least_one_policy` is
the weak form of this check and cannot see it: `spot_reports` had two policies,
so «at least one» was satisfied while `UPDATE` and `DELETE` were ungoverned. The
question is not whether a table has a policy, it is whether **every operation
the app role is allowed to attempt** has one.

## What it walks, and why the privilege lookup is not the obvious one

Per table with RLS enabled, per operation, it asks two things: does
`aerset_app` hold the grant, and is there a **permissive** policy that could
apply to it. Zero applicable policies plus a held grant is the trap.

Two details that make the difference between measuring this and pretending to:

- **`has_table_privilege` misses column-level grants.** This repository revokes
  by column (`REVOKE UPDATE (points_total, credits_balance) ON
  community_profile`, migration 0029), and for such a table
  `has_table_privilege(..., 'UPDATE')` answers **false** while the role can
  still update every other column. So `SELECT`/`INSERT`/`UPDATE` go through
  `has_any_column_privilege`. `DELETE` has no column granularity and stays on
  `has_table_privilege`.
- **A policy scoped `TO aerset` does not protect the app role.** The
  `app_platform_*` policies of 0052 are targeted at the owner, so they must not
  count here — that is the whole point of scoping them. Role membership is
  resolved with `pg_has_role` rather than by comparing names, because
  targeting follows membership.

Only **permissive** policies count. With zero permissive policies applicable
nothing can ever match, which is precisely the silent zero; a restrictive-only
set is a different shape and not what this walks.

## The direction of the fix is NOT the obvious one

The reflex on seeing «`spot_reports` has no `UPDATE` policy» is to add the
author-side one, `user_id = app_current_user()`, by symmetry with
`spots_edicion`. **That would be a privilege escalation and it is measured**:
`spot_reports.status` carries no `CHECK`, and the moderation queue is
`GET /v1/spots/reports` with `only_open: bool = True`, so a reporter able to
`UPDATE` their own row could set `status = 'closed'` and take their own report
out of the default moderation view. Retracting a denuncia is a product
decision nobody has taken; a policy would grant it by accident.

The cheap direction is the one migration 0098 already took with
`rate_limit.DELETE`: **revoke the privilege nobody uses**, and read it back
afterwards, because revoking one that actually arrives via `PUBLIC` or via role
membership succeeds and changes nothing.

That is the direction migration **0100** took, on 2026-08-25, with the three
this file was written holding: `spot_reports.UPDATE`, `spot_reports.DELETE` and
`community_profile.DELETE`. `GRANTED_WITHOUT_A_POLICY` is therefore **empty**,
and it is kept — declared and empty — rather than deleted: an empty dict asserts
«none», a deleted one asserts nothing. Since the fix, the invariant below holds
LOUDLY (`permission denied`) where it used to hold silently (`UPDATE 0`).

## It skips, it never passes in silence

Asserted of the LIVE database, like the rest of the schema tests.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, ProgrammingError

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

#: Operations the app role may attempt and that today NO policy can match, each
#: with its reason. The key is `table.OPERATION`.
#:
#: **This list may only SHRINK**, and `test_no_exception_is_left_over` enforces
#: it. A useful reason says what has to happen for the entry to go, not that it
#: was decided this way.
#:
#: The three it was born holding — `spot_reports.UPDATE`, `spot_reports.DELETE`
#: and `community_profile.DELETE` — were measured on 2026-08-24 and again on
#: 2026-08-25 with the author's own context set: `UPDATE 0`, `DELETE 0`,
#: `DELETE 0`, the transaction committing cleanly and the rows untouched, with
#: the author able to SEE the row (`spot_reports_propias`), so the zero was not
#: a visibility artefact. **Migration 0100 revoked all three**, so this is empty.
#:
#: It stays declared, because an empty dict asserts «there are none» and a
#: deleted one asserts nothing at all — same reading as
#: `NO_RLS_WITH_REASON` and `NOT_VALIDATED_WITH_REASON`.
GRANTED_WITHOUT_A_POLICY: dict[str, str] = {}

#: The walk. See the module docstring for why the privilege lookup splits on
#: DELETE and why membership goes through `pg_has_role`.
_UNGOVERNED = """
WITH t AS (
    SELECT c.oid, c.relname
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relrowsecurity
), ops(op, code) AS (
    VALUES ('SELECT','r'), ('INSERT','a'), ('UPDATE','w'), ('DELETE','d')
), granted AS (
    SELECT t.relname, ops.op, ops.code
      FROM t CROSS JOIN ops
     WHERE CASE WHEN ops.op = 'DELETE'
                THEN has_table_privilege('aerset_app', t.oid, 'DELETE')
                ELSE has_any_column_privilege('aerset_app', t.oid, ops.op)
           END
), covered AS (
    SELECT t.relname, ops.code,
           count(*) FILTER (
               WHERE pol.polpermissive
                 AND (pol.polcmd = '*' OR pol.polcmd = ops.code)
                 AND (pol.polroles = '{0}'
                      OR EXISTS (SELECT 1 FROM unnest(pol.polroles) r
                                  WHERE pg_has_role('aerset_app', r, 'USAGE')))
           ) AS n
      FROM t CROSS JOIN ops
      LEFT JOIN pg_policy pol ON pol.polrelid = t.oid
     GROUP BY t.relname, ops.code
)
SELECT g.relname, g.op
  FROM granted g
  JOIN covered c ON c.relname = g.relname AND c.code = g.code
 WHERE c.n = 0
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
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


async def _ungoverned(engine) -> set[str]:
    """`{'table.OPERATION'}` exactly as the live database sees it."""
    async with engine.connect() as conn:
        rows = (await conn.execute(text(_UNGOVERNED))).all()
    return {f"{table}.{op}" for table, op in rows}


def _reproach(culprits: set[str]) -> str:
    return (
        "El rol de la aplicación tiene permiso y NINGUNA política puede casar: "
        + ", ".join(sorted(culprits))
        + ". Eso no da error: contesta CERO filas con la fila delante, y el día "
        "que alguien escriba la ruta contestará un 204 sin haber tocado nada "
        "(issue #211). O se REVOCA el privilegio —leyéndolo de vuelta, porque "
        "revocar uno que llega por PUBLIC sale bien y no cambia nada (0098)— o "
        "se apunta en GRANTED_WITHOUT_A_POLICY con lo que falta para quitarlo. "
        "Añadir la política que falta es la respuesta INTUITIVA y casi nunca la "
        "correcta: concede una capacidad que nadie ha decidido conceder."
    )


async def test_no_grant_is_left_without_a_policy(app_engine):
    """The general form of #211, which the «at least one policy» check cannot see."""
    culprits = await _ungoverned(app_engine) - set(GRANTED_WITHOUT_A_POLICY)
    assert not culprits, _reproach(culprits)


async def test_no_exception_is_left_over(app_engine):
    """The list may only shrink: a paid debt still written down stops being counted."""
    live = await _ungoverned(app_engine)
    already_fixed = sorted(k for k in GRANTED_WITHOUT_A_POLICY if k not in live)
    assert not already_fixed, (
        f"{already_fixed} ya no son discrepancia: quítalos de GRANTED_WITHOUT_A_POLICY. "
        "Una lista que conserva deuda pagada deja de significar algo."
    )
    without_reason = sorted(k for k, v in GRANTED_WITHOUT_A_POLICY.items() if not v.strip())
    assert not without_reason, f"Excepciones sin motivo escrito: {without_reason}"


async def test_the_probe_sees_what_it_looks_for(app_engine, owner_engine):
    """The walk has to be able to go RED, and that is not assumed.

    A catalog test whose query finds nothing is green for ever and measures
    nothing — the failure the 0021 and 0048 tests had for months, and the
    vacuity of #196. So the case is manufactured: a throwaway table with RLS
    enabled, a grant to the app role and a policy that covers `SELECT` **only**,
    which is the exact shape `spots` had for `DELETE`.
    """
    suffix = uuid.uuid4().hex[:8]
    table = f"sonda_sin_politica_{suffix}"
    async with owner_engine.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {table} (v integer)"))
        await conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO aerset_app"))
        await conn.execute(text(f"CREATE POLICY p_lectura ON {table} FOR SELECT USING (true)"))
    try:
        seen = await _ungoverned(app_engine)
        assert f"{table}.DELETE" in seen, (
            "The walk does not see a fresh grant with no policy behind it. As long "
            "as that holds, this whole file is green by coincidence."
        )
        assert f"{table}.UPDATE" in seen
        assert f"{table}.INSERT" in seen
        # And the operation that IS covered must not be reported: a walk that
        # accuses everything is a walk somebody ends up silencing.
        assert f"{table}.SELECT" not in seen
        assert "CERO filas" in _reproach({f"{table}.DELETE"})
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))

    assert f"{table}.DELETE" not in await _ungoverned(app_engine)


async def test_a_policy_scoped_to_the_owner_does_not_cover_the_app_role(app_engine, owner_engine):
    """The other half of the probe, and the one that would pass in false.

    `app_platform_*` policies are targeted `TO aerset` on purpose (0052). If
    the walk counted them, every table 0052 touched would look governed and the
    file would be worse than useless — it would assert safety where there is
    none.
    """
    suffix = uuid.uuid4().hex[:8]
    table = f"sonda_del_dueno_{suffix}"
    async with owner_engine.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {table} (v integer)"))
        await conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        await conn.execute(text(f"GRANT DELETE ON {table} TO aerset_app"))
        await conn.execute(
            text(f"CREATE POLICY p_dueno ON {table} FOR DELETE TO aerset USING (true)")
        )
    try:
        assert f"{table}.DELETE" in await _ungoverned(app_engine), (
            "A policy scoped TO the owner is being counted as cover for the app "
            "role. Every table of migration 0052 would then read as governed."
        )
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))


@pytest_asyncio.fixture
async def a_report(owner_engine):
    """An author, their profile, their spot and their own open report on it."""
    suffix = uuid.uuid4().hex[:8]
    author = f"denunciante-{suffix}"
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"
            ),
            {"id": author},
        )
        await conn.execute(
            text("INSERT INTO community_profile (user_id) VALUES (:id)"), {"id": author}
        )
        spot_id = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                    "VALUES (:slug, 'Spot de la sonda', 43.44, -3.97, :id, 'published') "
                    "RETURNING id"
                ),
                {"slug": f"denuncia-{suffix}", "id": author},
            )
        ).scalar_one()
        report_id = (
            await conn.execute(
                text(
                    "INSERT INTO spot_reports (spot_id, user_id, reason, status) "
                    "VALUES (:s, :u, 'otro', 'open') RETURNING id"
                ),
                {"s": spot_id, "u": author},
            )
        ).scalar_one()
    yield author, report_id
    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM spot_reports WHERE user_id = :u"), {"u": author})
        await conn.execute(text("DELETE FROM spots WHERE created_by = :u"), {"u": author})
        await conn.execute(text("DELETE FROM community_profile WHERE user_id = :u"), {"u": author})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": author})


async def test_the_reporter_cannot_close_their_own_report(app_engine, owner_engine, a_report):
    """The invariant that outlived whichever direction 0100 took.

    Before 0100 it held SILENTLY —`UPDATE 0`, no error— because no policy
    matched. Since 0100 revoked the grant it holds LOUDLY, with a `permission
    denied`. The test accepts either **on purpose**: what it asserts is the
    invariant and not the mechanism, so it neither had to be rewritten when the
    migration landed nor stops meaning anything if a future policy replaces the
    revoke. What must never happen is that it SUCCEEDS: the moderation queue
    defaults to `only_open=True`, so a reporter who can write `status` can take
    their own denuncia out of the queue that exists to read it.

    Asserted from the owner's side, because the app role's own `SELECT` is
    filtered by `spot_reports_propias` and would happily show a row it could not
    have changed.
    """
    author, report_id = a_report
    try:
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": author})
            # It is visible to its author: the zero below is not a visibility artefact.
            visible = (
                await conn.execute(
                    text("SELECT count(*) FROM spot_reports WHERE id = :r"), {"r": report_id}
                )
            ).scalar_one()
            assert visible == 1, (
                "The author cannot even see their own report, so this test would "
                "pass without measuring anything."
            )
            await conn.execute(
                text("UPDATE spot_reports SET status = 'closed' WHERE id = :r"), {"r": report_id}
            )
    except ProgrammingError, DBAPIError:
        pass  # Revoked: it fails loudly, which is the better of the two.

    async with owner_engine.connect() as conn:
        await conn.execute(text("SELECT app_platform_read()"))
        status = (
            await conn.execute(
                text("SELECT status FROM spot_reports WHERE id = :r"), {"r": report_id}
            )
        ).scalar_one()
    assert status == "open", (
        "A reporter has just closed their own denuncia. The moderation queue "
        "defaults to only_open=True, so that report is now invisible to the "
        "screen that exists to read it."
    )
