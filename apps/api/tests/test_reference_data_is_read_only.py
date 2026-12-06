# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference data is SELECT-only for the app role, and a new table must be classified.

The wave-50 security pass measured `protected_areas` carrying `DELETE, INSERT,
SELECT, UPDATE` for `aerset_app` in local, against a migration header (0022)
that says in as many words that it was already SELECT-only. Migration 0100 fixed
that one. **This file is the half a migration cannot buy.**

## Why a `REVOKE` is not the fix, it is only the repair

The finding is not one table. It is that **nothing asserts what a reference
table's privileges should be**, and that 0026's `ALTER DEFAULT PRIVILEGES` hands
`SELECT, INSERT, UPDATE, DELETE` to `aerset_app` on **every table the owner
creates from now on** — in production too, not just here. So the next reference
table (a municipality layer, a second aerodrome dataset, a new corpus index) is
born writable by the application role, everywhere, in silence, and the only
thing that would ever notice is somebody re-reading a migration header.

`protected_areas` was special only in that it was the ONE reference table where
the hole was reachable: measured on 2026-08-25 as `aerset_app`
(`NOSUPERUSER NOBYPASSRLS`), in a rolled-back transaction,
`UPDATE protected_areas SET name = 'x'` answered **`UPDATE 3796`**. Not the
silent zero this repository documents nine times over — an actual write. There
is no `tenant_id` and no policy to stop it, which is precisely what makes
reference data reference data: one copy, shared by every tenant. 0022 already
wrote down why that matters once an agent runs inside the API process under this
role: a write path reachable from there is a way for one tenant's session to
change what every other tenant is told.

## The frontier the walk uses, and what it deliberately leaves to others

It walks the tables with **no `tenant_id` column and no RLS** — the tables with
no row-level boundary of any kind, where a write grant is unbounded by
construction. Everything else is somebody else's check and is left alone:

- a table WITH `tenant_id` and without RLS is
  `test_tenant_isolation.py::test_every_table_with_tenant_id_carries_rls`, whose
  `NO_RLS_WITH_REASON` is empty and may only shrink;
- a table with RLS whose grants outrun its policies is
  `test_grants_have_a_policy.py`, the general form of #211.

Three checks, three questions, no overlap. This one asks: **of the tables with
no boundary at all, which are nobody's — and can the application role write
them?**

## Two registries, and they are a TAXONOMY and not a debt list

Every table in the walk has to be in exactly one:

- `REFERENCE_DATA` — knowledge or platform registries that belong to nobody,
  maintained by the OWNER and read by everybody. The assertion is exact: the app
  role holds `{SELECT}` and nothing else.
- `NOT_REFERENCE_WITH_REASON` — identity, bookkeeping and operational tables,
  each saying whose it is and who writes it.

A table in neither fails the walk. That is the forward-looking half and the
whole point: a reference table added next month cannot reach production without
somebody answering the question, and if the answer is «reference» the check
fails until a migration revokes the default. **Both registries may legitimately
GROW** — a new Better Auth table is not debt — which is why the debt lives in a
third list of its own.

## The third list, `WRITE_GRANT_NOBODY_USES`, is the one that may only shrink

Measured surface: tables classified as not-reference where the app role holds a
write privilege that **no path of the product uses**. Nothing is exploitable
through them today; what they are is blast radius, kept because taking a
privilege away from an identity table is its own decision with its own
measurement, not a side effect of this file. Each entry says what has to happen
for it to go, and `test_the_debt_list_may_only_shrink` deletes it for you: an
entry that stops describing a discrepancy fails.

## It skips, it never passes in silence

Asserted of the LIVE database, like the rest of the schema tests — and that
database is the local one, since CI runs no Postgres on purpose (issue #190).
Green in CI does not mean this ran.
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

#: The role the API runs as.
APP_ROLE = "aerset_app"

#: Data that belongs to NOBODY: maintained by the owner, read by everyone, one
#: copy for the platform. The app role must hold `SELECT` and nothing else.
#:
#: The value says what the table is and who writes it, because that is the
#: question somebody has to answer before adding an entry — «is this shared
#: knowledge, or is it somebody's?».
REFERENCE_DATA: dict[str, str] = {
    "aerodromes": (
        "AIP aerodromes. Imported by `import_aerodromes.py` as the owner. "
        "Closed by migration 0018 (REVOKE ALL + GRANT SELECT)."
    ),
    "aerodrome_frequencies": (
        "The frequencies of those aerodromes. Same importer, same role. Closed by migration 0019."
    ),
    "protected_areas": (
        "MITECO's protected spaces, 3.796 polygons. Imported by "
        "`import_protected_areas.py` as the owner (`ADMIN_DATABASE_URL`), which "
        "upserts. Closed by migration 0100 — 0002 granted SELECT without "
        "revoking first, so it was only SELECT-only in production, and by "
        "migration ordering rather than by anybody's decision."
    ),
    "corpus_documents": (
        "The regulation corpus manifest. Ingested by the worker as the owner. "
        "Closed by migration 0022."
    ),
    "corpus_chunks": (
        "Its chunks and their vectors — what the assistant cites. Same ingestion, "
        "same role. Closed by migration 0022, and it is the table 0022 was "
        "written for: the agent runs in the API process under the app role."
    ),
    "equipment_models": (
        "The aircraft catalogue. Written by the panel and by "
        "`sync_catalog_images.py` as the owner — `equipment_models` grants the "
        "app role SELECT and nothing else, which is why that script needs the "
        "owner at all. Closed by migration 0022."
    ),
    "model_choices": (
        "The per-plan model registry (0075): a LOG whose last row is the value in "
        "force. Written by the panel as the owner, read by the API. Never "
        "granted anything but SELECT."
    ),
    "gnss_elements": (
        "CelesTrak's GP element sets for GPS, Galileo, GLONASS and BeiDou (issue #288). "
        "Downloaded and replaced by the worker's `gnss_elements` job as the owner, read by "
        "`/v1/geo/gnss` and the shoot's traffic light. Created SELECT-only by migration 0143."
    ),
    "studio_invite": (
        "Our decision about who may create an account during the closed beta "
        "(0028). Written by `invites.add_invite` in the panel and by `invites.ts` "
        "in the web, both as the owner. Never granted anything but SELECT."
    ),
}

#: Tables with no boundary that are NOT reference data, with whose they are.
#:
#: This is a CLASSIFICATION, so it may grow: a new Better Auth table belongs
#: here and is not a regression. What may not grow is the debt list below.
NOT_REFERENCE_WITH_REASON: dict[str, str] = {
    # The platform's broadcast receipt (migration 0136). The SAME fifth class as the
    # three above and for the same reasons: no `tenant_id` because a broadcast is not
    # any studio's, no author column because the admin allowlist lives in the
    # ENVIRONMENT, no RLS because the only reader IS the owner and `FORCE` would
    # answer the panel zero rows with no error. What the row IS, is the thing N
    # identical bells cannot say: who signed it, to which audience, and how many
    # people it reached.
    "announcements": (
        "what the panel broadcast, to whom and how many bells it wrote. Owner role only; "
        "`aerset_app` revoked in 0136 and read back, because 0026's default privileges "
        "would otherwise let the internet-facing pod write a platform-wide announcement."
    ),
    # The platform assistant's transcript (migration 0133, owner's decision of
    # 2026-09-17). A FIFTH class of data: no `tenant_id` because its content crosses
    # every tenant, and no author column in the database because the admin allowlist
    # deliberately lives in the ENVIRONMENT (`backoffice/auth.py`). So the frontier
    # is the one the back office already has — only the owner role reads it — and it
    # is enforced by `aerset_app` holding nothing, which the migration reads back.
    # No RLS on purpose: the only reader IS the owner, and `FORCE` binds the owner,
    # so a policy would answer the panel zero rows with no error.
    "agent_admin_sessions": (
        "the platform assistant's conversations. Owner role only; `aerset_app` revoked "
        "in 0133 and read back, because 0026's default privileges would otherwise have "
        "given the internet-facing pod full DML on cross-tenant text."
    ),
    "agent_admin_messages": "the turns of the above. Same reasoning, same revoke, same read back.",
    "agent_admin_proposals": (
        "what the assistant put in front of a person and who pressed it. Kept a year longer "
        "than the conversation (`aerset_domain.agent_admin`): the receipt of who approved "
        "what outlives the chat that produced it."
    ),
    "user": "Better Auth's. Written by Node, which connects as the OWNER (`AUTH_DATABASE_URL`).",
    "session": "Better Auth's. Written by Node as the owner; the API only reads it to resolve a principal.",
    "account": (
        "Better Auth's credential rows. Written by Node as the owner — and DELETEd by the "
        "app role, in `routes/meta.py`, which is the Meta data-deletion callback unlinking "
        "one credential without touching the account."
    ),
    "verification": "Better Auth's one-time tokens. Written by Node as the owner.",
    "member": "Better Auth's membership. The organization plugin is its only writer (#184).",
    "organization": "Better Auth's, i.e. the tenant. Written by the plugin, and by the panel as the owner.",
    "invitation": (
        "Better Auth's team invitations (0001, plus the `createdAt` 0059 added). Written by the "
        "plugin; the API reads ONE row to send its mail (#60) and writes nothing."
    ),
    "alembic_version": "Alembic's bookkeeping. Written by the migration Job as the owner.",
    "job_runs": (
        "The worker's run ledger (0025). Written by the worker and read by the back office, both "
        "as the owner — 0026 says granting the app role access here would be the cross-tenant "
        "exemption CLAUDE.md forbids."
    ),
    "worker_heartbeat": "The worker's heartbeat (0025). Same owner-only reasoning as `job_runs`.",
    "service_checks": (
        "The health checks of our external services (0153). Operation data like `job_runs`: the "
        "worker writes and the back office reads, both as the owner; `aerset_app` and the agent "
        "revoked and read back by the migration."
    ),
    "provider_usage_snapshots": (
        "What a provider's own usage API said (0153), read by a worker job so the panel never "
        "calls the provider. Same operation class and the same revokes as `service_checks`."
    ),
    "placement_stats": (
        "Affiliate placement counters (0050), and the grant is load-bearing: the API records an "
        "impression. 0050 wrote SELECT/INSERT/UPDATE explicitly and revoked DELETE."
    ),
    "voice_clips": (
        "The premium voice's cache of synthesised PHRASES (0151, #341 wave D). Platform "
        "data with no owner: a phrase is composed by the announcer from an alert's typed "
        "facts, never free text, so the same words for every studio are the same bytes and "
        "no `tenant_id` would mean anything. The app role writes it from "
        "`live_voice.remember_clip` (INSERT ... ON CONFLICT DO NOTHING) and "
        "`cached_clip` (UPDATE of `served_at`/`served` only, a column grant); no DELETE — "
        "the worker's `voice_clip_sweep` removes unserved clips as the owner. Answers to "
        "«Preguntar» are a person's conversation and are NEVER stored here."
    ),
    "rate_limit": (
        "The traffic light (0036). The app role writes it through `app_rate_hit` and "
        "`app_rate_hit_window`, which are SECURITY **INVOKER** (measured), so the grant is what "
        "makes them work. 0098 took DELETE away; the sweep deletes as the owner."
    ),
    "platform_budget": (
        "The platform's AI switch and daily budget (0167, #543): ONE row, the owner's. Platform "
        "data, not tenant data and not shared reference: the app role holds NO privilege on it "
        "(REVOKE ALL) and reads it only through the SECURITY DEFINER `app_budget_state()`; "
        "the owner flips it from `psql` or the back office."
    ),
    "spatial_ref_sys": (
        "PostGIS's own table, not managed by this schema — 0026 names it as one of the three it "
        "deliberately leaves alone."
    ),
}

#: MEASURED DEBT: a write privilege the app role holds on a not-reference table
#: that **no path of the product uses**. Not exploitable today; it is blast
#: radius. The value says what has to happen for the entry to go.
#:
#: **This list may only SHRINK**, and `test_the_debt_list_may_only_shrink`
#: enforces it: an entry whose table no longer carries a write privilege has to
#: be deleted, because a list that keeps paid debt stops meaning anything.
#:
#: Measured on 2026-08-25 by walking every `INSERT`/`UPDATE`/`DELETE` against
#: these names in `apps/api/src`, `apps/worker/src`, `apps/backoffice-api/src`
#: and `packages/shared-domain/src`. The only hits were `routes/meta.py`
#: (`DELETE FROM account`, which is why `account` is not here for DELETE),
#: `billing_scenarios.py` and the panel — and those last two build their engine
#: from `admin_database_url`.
WRITE_GRANT_NOBODY_USES: dict[str, str] = {
    "user": (
        "INSERT/UPDATE held and unused: Node writes this as the owner. Revoking is its own "
        "decision — the blast radius is every login path and every account screen, and it has "
        "to be measured against a session of Better Auth's own making, not against a test double."
    ),
    "session": "INSERT/UPDATE/DELETE held and unused. Same reasoning and same blast radius as `user`.",
    "account": (
        "INSERT/UPDATE held and unused. DELETE is used (`routes/meta.py`), so this entry goes when "
        "the two writes are narrowed — not the whole table."
    ),
    "verification": "INSERT/UPDATE/DELETE held and unused. Same reasoning as `user`.",
    "member": (
        "INSERT/UPDATE/DELETE held and unused. `member` is written by Better Auth and by nothing "
        "else (#184), so this is the one whose revoke is most obviously safe and least obviously "
        "urgent."
    ),
    "organization": "INSERT/UPDATE held and unused by the app role. Same reasoning as `user`.",
    "invitation": (
        "INSERT/UPDATE/DELETE held and unused: the API reads one row and sends a mail. Note the "
        "trap that made this table cost a bug once — its privileges came out of 0001's `GRANT ON "
        "ALL TABLES` snapshot, so a revoke here must not take SELECT with it or `POST "
        "/v1/tenant/invitations/{id}/mail` goes back to `permission denied for table invitation`."
    ),
    "alembic_version": (
        "Full DML held and unused: only Alembic writes it, as the owner. Harmless in itself and "
        "the cheapest of the nine that remain (of the eleven measured on 2026-08-25) to close."
    ),
    # `job_runs` and `worker_heartbeat` were here — the two 0026-header drifts,
    # closed by migration 0102 (`REVOKE ALL FROM aerset_app`, the worker's
    # lane). Removed rather than kept because this list may only shrink: the app
    # role now holds nothing on either, so an entry would be paid debt still
    # written down, which `test_the_debt_list_may_only_shrink` fails. They stay in
    # `NOT_REFERENCE_WITH_REASON` above — still boundaryless, still classified.
    "spatial_ref_sys": (
        "Full DML held and unused. PostGIS's table, and 0026 deliberately leaves the PostGIS "
        "objects alone; narrowing it is a decision about the extension, not about this schema."
    ),
}

#: Privileges PostgreSQL can grant per COLUMN, so `has_table_privilege` answers
#: `false` for a table whose grant is column-scoped (`community_profile.UPDATE`
#: is exactly that). Same split as `test_grants_have_a_policy.py` and migration
#: 0100, deliberately: asking the wrong function reads as «already revoked».
BY_COLUMN = ("SELECT", "INSERT", "UPDATE", "REFERENCES")

#: Privileges with no column granularity.
BY_TABLE = ("DELETE", "TRUNCATE", "TRIGGER")

#: Anything that is not a read. What this file is about.
WRITES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: Tables with no `tenant_id` column and no RLS: no row-level boundary of any
#: kind. Views are out (`relkind = 'r'`) because a view carries the privileges
#: of what it reads and `stored_objects` is `security_invoker`.
_BOUNDARYLESS = """
SELECT c.relname
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public'
   AND c.relkind = 'r'
   AND NOT c.relrowsecurity
   AND NOT EXISTS (
        SELECT 1 FROM pg_attribute a
         WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
           AND a.attnum > 0 AND NOT a.attisdropped
   )
 ORDER BY 1
"""

_HELD = """
SELECT p.privilege
  FROM (VALUES {values}) AS p(privilege, by_column)
 WHERE CASE WHEN p.by_column
            THEN has_any_column_privilege(:role, :tbl, p.privilege)
            ELSE has_table_privilege(:role, :tbl, p.privilege)
       END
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


async def _boundaryless(engine) -> list[str]:
    async with engine.connect() as conn:
        return [row[0] for row in (await conn.execute(text(_BOUNDARYLESS))).all()]


async def _held(engine, table: str, role: str = APP_ROLE) -> set[str]:
    """What `role` can IN FACT do to `table`, resolving PUBLIC and membership."""
    values = ", ".join(
        f"('{privilege}', {'true' if privilege in BY_COLUMN else 'false'})"
        for privilege in (*BY_COLUMN, *BY_TABLE)
    )
    async with engine.connect() as conn:
        rows = await conn.execute(text(_HELD.format(values=values)), {"role": role, "tbl": table})
    return {row[0] for row in rows.all()}


async def _writes_held(engine, tables) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for table in tables:
        writes = {p for p in await _held(engine, table) if p in WRITES}
        if writes:
            out[table] = writes
    return out


def _unclassified(tables, reference: dict[str, str], other: dict[str, str]) -> list[str]:
    return sorted(t for t in tables if t not in reference and t not in other)


async def _writable_reference(engine, reference: dict[str, str]) -> dict[str, set[str]]:
    """Reference tables the app role can write. Takes the registry so a probe can doctor it."""
    culprits: dict[str, set[str]] = {}
    for table in sorted(reference):
        writes = {p for p in await _held(engine, table) if p in WRITES}
        if writes:
            culprits[table] = writes
    return culprits


async def test_reference_data_is_select_only(app_engine):
    """The invariant `protected_areas` broke, asserted rather than asserted-in-a-header."""
    culprits = await _writable_reference(app_engine, REFERENCE_DATA)
    assert not culprits, (
        "Datos de referencia que el rol de la aplicación puede ESCRIBIR: "
        + "; ".join(f"{t} → {', '.join(sorted(p))}" for t, p in sorted(culprits.items()))
        + ". Estas tablas no tienen `tenant_id` ni RLS, así que no hay ninguna política que "
        "pare la escritura: es UNA copia que leen todos los tenants, y el agente corre dentro "
        "del proceso de la API con este mismo rol (migración 0022). El arreglo es una "
        "migración con `REVOKE ALL` + `GRANT SELECT` **leyendo el privilegio de vuelta** "
        "(0100), no una política: revocar uno que llega por PUBLIC o por pertenencia sale bien "
        "y no cambia nada. Y ojo con el defecto: la 0026 reparte DML a toda tabla que cree el "
        "dueño, así que una tabla de referencia nueva nace escribible también en producción."
    )


async def test_every_boundaryless_table_is_classified(app_engine):
    """A table with NO boundary of any kind cannot exist without somebody saying whose it is.

    This is the half a migration cannot buy: `REVOKE` fixes the tables that exist
    today, and 0026's default keeps handing full DML to whatever is created
    tomorrow. Forcing the classification is what turns the next reference table
    into a decision instead of a silent grant.
    """
    tables = await _boundaryless(app_engine)
    strays = _unclassified(tables, REFERENCE_DATA, NOT_REFERENCE_WITH_REASON)
    assert not strays, (
        f"Tablas sin `tenant_id` y sin RLS que nadie ha clasificado: {strays}. No tienen "
        "NINGUNA frontera de fila, así que un privilegio de escritura ahí no lo acota nada. "
        "Contesta la pregunta y apúntala: si es dato de referencia —de nadie, lo mantiene el "
        "dueño, lo leen todos— va en REFERENCE_DATA y el rol de la aplicación se queda con "
        "SELECT y nada más (hace falta una migración: la 0026 le da DML a toda tabla nueva). "
        "Si es de alguien, va en NOT_REFERENCE_WITH_REASON diciendo de quién y quién la "
        "escribe."
    )


async def test_both_registries_describe_the_live_schema(app_engine):
    """Neither registry may name a table that has left the walk.

    A table that gained a `tenant_id`, gained RLS or was dropped is no longer
    this file's business, and an entry describing it is a sentence nobody will
    re-read. The two lists shrink with the schema instead of accumulating.
    """
    live = set(await _boundaryless(app_engine))
    ghosts = sorted(t for t in (*REFERENCE_DATA, *NOT_REFERENCE_WITH_REASON) if t not in live)
    assert not ghosts, (
        f"{ghosts} ya no son tablas sin frontera —no existen, o han ganado `tenant_id` o RLS—. "
        "Quítalas de su registro: lo que las cubre ahora es `test_tenant_isolation.py` o "
        "`test_grants_have_a_policy.py`."
    )
    both = sorted(set(REFERENCE_DATA) & set(NOT_REFERENCE_WITH_REASON))
    assert not both, f"{both} están en los dos registros. Una tabla es de alguien o no lo es."
    without_reason = sorted(
        t
        for t, why in (*REFERENCE_DATA.items(), *NOT_REFERENCE_WITH_REASON.items())
        if not why.strip()
    )
    assert not without_reason, f"Clasificadas sin motivo escrito: {without_reason}"


async def test_the_debt_list_may_only_shrink(app_engine):
    """A paid debt still written down stops being counted.

    Also keeps the debt inside the taxonomy: an entry for a table classified as
    reference data would be a contradiction — reference data has no write to owe.
    """
    live_writes = await _writes_held(app_engine, await _boundaryless(app_engine))
    already_paid = sorted(t for t in WRITE_GRANT_NOBODY_USES if t not in live_writes)
    assert not already_paid, (
        f"{already_paid} ya no tienen ningún privilegio de escritura: quítalos de "
        "WRITE_GRANT_NOBODY_USES. Una lista que conserva deuda pagada deja de significar algo."
    )
    misfiled = sorted(t for t in WRITE_GRANT_NOBODY_USES if t in REFERENCE_DATA)
    assert not misfiled, (
        f"{misfiled} están en REFERENCE_DATA y en la lista de deuda a la vez. Un dato de "
        "referencia no tiene ninguna escritura que deber: o no es de referencia, o la deuda "
        "es un fallo que hay que revocar hoy."
    )
    unknown = sorted(t for t in WRITE_GRANT_NOBODY_USES if t not in NOT_REFERENCE_WITH_REASON)
    assert not unknown, f"{unknown} deben estar clasificadas antes de poder deber nada: {unknown}"
    without_reason = sorted(t for t, why in WRITE_GRANT_NOBODY_USES.items() if not why.strip())
    assert not without_reason, f"Deuda sin motivo escrito: {without_reason}"


async def test_the_walk_sees_a_table_with_no_boundary(app_engine, owner_engine):
    """The walk has to be able to go RED, and that is not assumed.

    A catalog test whose query finds nothing is green for ever and measures
    nothing — the vacuity of #196. So the case is manufactured exactly as 0026's
    default would produce it: a table the owner creates, with no `tenant_id`, no
    RLS and full DML for the app role.
    """
    suffix = uuid.uuid4().hex[:8]
    table = f"sonda_sin_frontera_{suffix}"
    async with owner_engine.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {table} (v integer)"))
        await conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}"))
    try:
        tables = await _boundaryless(app_engine)
        assert table in tables, (
            "The walk does not see a fresh table with no boundary. As long as that holds, "
            "this whole file is green by coincidence."
        )
        assert _unclassified(tables, REFERENCE_DATA, NOT_REFERENCE_WITH_REASON) == [table]
        # And the SELECT-only check has to bite on it once somebody calls it
        # reference data, which is the shape `protected_areas` was in.
        doctored = {**REFERENCE_DATA, table: "the probe, pretending to be shared knowledge"}
        culprits = await _writable_reference(app_engine, doctored)
        assert table in culprits and culprits[table] >= {"INSERT", "UPDATE", "DELETE"}, culprits
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {table}"))

    assert table not in await _boundaryless(app_engine)


async def test_a_table_with_a_boundary_is_not_in_the_walk(app_engine, owner_engine):
    """The other half, and the one that would accuse in false.

    The two halves of the frontier are different conditions, so they get a probe
    each: a `tenant_id` column, and RLS enabled. A walk that pulled in
    tenant-keyed or author-keyed tables would ask this file to classify sixty of
    them, and a list of false accusations is a list somebody ends up silencing.
    """
    suffix = uuid.uuid4().hex[:8]
    keyed = f"sonda_con_tenant_{suffix}"
    guarded = f"sonda_con_rls_{suffix}"
    async with owner_engine.begin() as conn:
        await conn.execute(text(f"CREATE TABLE {keyed} (tenant_id uuid not null, v integer)"))
        await conn.execute(text(f"CREATE TABLE {guarded} (v integer)"))
        await conn.execute(text(f"ALTER TABLE {guarded} ENABLE ROW LEVEL SECURITY"))
    try:
        tables = await _boundaryless(app_engine)
        assert keyed not in tables, "A tenant-keyed table is `test_tenant_isolation.py`'s."
        assert guarded not in tables, "A table with RLS is `test_grants_have_a_policy.py`'s."
    finally:
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {keyed}"))
            await conn.execute(text(f"DROP TABLE IF EXISTS {guarded}"))


async def test_the_owner_still_maintains_the_reference_data(owner_engine):
    """SELECT-only is only correct because somebody ELSE can write it.

    If a revoke ever lands on both roles, the importers and the ingestion write
    zero rows with everything closing green — the shape this repository has paid
    for nine times. Asserted from the owner's connection, which is what
    `import_protected_areas.py`, `import_aerodromes.py`, the corpus ingestion and
    the panel all use.
    """
    # `current_user` is a keyword and not a role NAME, so it is resolved once
    # rather than passed as the literal those functions would look up and fail on.
    async with owner_engine.connect() as conn:
        owner = (await conn.execute(text("SELECT current_user"))).scalar_one()
    for table in sorted(REFERENCE_DATA):
        held = await _held(owner_engine, table, role=owner)
        assert {"SELECT", "INSERT", "UPDATE"} <= held, (
            f"El dueño ({owner}) ya no puede mantener {table}: tiene {sorted(held)}. "
            "Que el rol de la aplicación solo lea es correcto porque el dueño escribe; sin eso "
            "el importador y la ingesta escriben cero filas y todo cierra en verde."
        )
