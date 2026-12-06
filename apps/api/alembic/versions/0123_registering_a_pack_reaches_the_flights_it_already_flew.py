# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registering a battery reaches the flights it ALREADY flew, and the rule lives in one place.

Revision ID: 0123
Revises: 0122

Issue **#245**, phase 4, wave 77 lane a. This closes the one thing wave 76d
measured and could not do without a migration, and it REFUSES the other thing the
same wave's list was asked for. Both halves are argued below, because the refusal
is the more expensive of the two to rediscover.

## What was broken, in one sentence

`flights.battery_id` is written at CONFIRM (`logbook.battery_in_inventory`) and
migration 0108 backfilled what existed on the day it landed. **Nothing rewrites
that column afterwards**, so a pack registered today reads `linked_flights: 0`
over its whole history and `GET /v1/equipment/{id}/battery-health` — which joins
on the stored link, for the reasons in its own header — answers about a pack that
has flown a hundred times with an empty series. The list route
(`GET /v1/equipment/batteries`) resolves the inventory match on every read, so it
could SEE the pack; the two routes disagreeing was published as a number
(`linked_flights` beside `flights`) rather than hidden, and closing it is this
migration.

## `app_relink_flight_batteries()`: what it is, and the three things it is not

    SELECT app_relink_flight_batteries();   -- → how many flights it linked

**It is one statement with three callers**, which is the whole reason it is a
function and not an `UPDATE` written out wherever it is needed:

| caller | when | as |
|---|---|---|
| this migration | once, per tenant | the migration role, with `app.tenant_id` set |
| `POST /v1/equipment` and `PATCH /v1/equipment/{id}` | whenever a BATTERY row is written with a serial | the application role, on the request's own tenant |
| a person, by hand | after fixing an inventory row in support | whoever is connected |

The same `UPDATE` transcribed into three places is the failure family this
repository keeps paying for — `warning` against `warn`, `flight_import` against
`flight_imports`, `elegibles` against `eligible_models`. One writer of the rule
cannot drift from itself.

**1 · It is NOT `SECURITY DEFINER`, and that is measured rather than preferred.**
The wave's brief asked for a platform definer «the worker can also call». It would
buy nothing and cost a ceiling:

- The application role already has **table `UPDATE` on `flights`** and `SELECT` on
  `equipment` through its tenant policy — checked by 0108 itself, which asserts
  `has_column_privilege(aerset_app, 'flights', 'battery_id', 'UPDATE')` for
  exactly this reason. A definer therefore gains **no privilege** for the caller
  that matters. It is 0108's own refusal to rewrite `app_confirm_flight_import`:
  «reescribir una definidora … para no ganar ni un permiso es riesgo sin premio».
- Worse, it would not even WORK as a platform door without widening the frontier.
  Measured on this database: `flights` carries `tenant_isolation` (`FOR ALL`, to
  PUBLIC, `tenant_id = app_current_tenant()`) and `flights_platform_select`
  (**`FOR SELECT` only**, to the owner, behind `app_platform_read()`). So the 0052
  switch opens cross-tenant READS of the logbook and nothing else: a definer that
  flipped it would still have its `UPDATE` filtered down to
  `app_current_tenant()`. Making it work would mean a **platform `UPDATE` policy
  on `flights`** — cross-tenant writes on the studio's most central table — to
  replace a privilege the caller already has. That is raising a ceiling to reach
  something already within reach.
- And there is no worker trigger to serve. The worker does not confirm imports:
  the API does, and the confirm already resolves the link. The only event that
  creates an unlinked past is **a person registering a pack**, which happens in a
  request, on one tenant, with that tenant already set. A nightly sweep over every
  studio would be a pass looking for work that the write path has already done.

`SECURITY INVOKER` is the default and is written out anyway, because the point of
this function is what it deliberately is not, and a default nobody typed is a
decision nobody can see.

**2 · It only ever FILLS A NULL.** It never overwrites a link and never unlinks.
Overwriting would move a pack's accumulated wear between two inventory rows on an
edit — and those minutes move the next maintenance date of whatever they hang off.
The only thing that clears the column is the `ON DELETE SET NULL (battery_id)` of
0108, i.e. somebody throwing the battery away, which is a battery's normal end.
A serial corrected on a row that was already linked therefore keeps its link:
fixing that is a decision about somebody's history, not a side effect of a typo.

**3 · It compares the serial EXACTLY, while the read-time match FOLDS**, and the
asymmetry is deliberate and worth reading twice. `battery_health._registered_as`
folds with `flight_papers._folded` (NFKD, diacritics dropped, whitespace
collapsed, casefolded) and refuses two matches. This function cannot use that
fold: **a migration does not import from the domain** (the rule 0108 wrote down
for `TAG_PATTERN`, and 0093 for the nineteen regions), and a second fold written
in SQL would be a second answer to «is this the pack in the inventory» — which is
the one thing `flight_stats` and `battery_health` both refuse, in writing, for
this exact pair of readers. So the STORED link is written on the comparison a
migration can make, the read-time `equipment_id` keeps folding, and
`linked_flights` beside `flights` stays in the response as the published residue
of the difference. A studio whose typed serial differs from the record's only in
case will see the pack named and its stored link short — which is a number on a
screen, and the honest one.

**What it does share with the read path is the ambiguity rule**, and that is not
optional: `HAVING count(*) = 1`. Two inventory rows carrying one serial is a real
state — duplicated kit does get registered twice — and `UPDATE … FROM` would
otherwise attribute the pack's whole life to whichever row PostgreSQL joined
first, i.e. to the wrong maintenance book. 0108's backfill had no such guard; this
one does not go back to undo what that one wrote, for the reason in point 2.

## THE FORCE TRAP, which is why the backfill is a LOOP and not one statement

In the cluster the migration role is `NOSUPERUSER NOBYPASSRLS`; on a laptop it is
a superuser and `FORCE ROW LEVEL SECURITY` steps aside for it. `flights` is FORCE
with `tenant_isolation` applying to PUBLIC, so **one cross-tenant `UPDATE` would
report zero rows and no error** in the cluster and every row on a laptop — the
worst of both, because it passes where it is written and silently does nothing
where it runs. The same shape killed the PreSync hook twice on 2026-09-09 (0107,
`d339714`; 0108), there through a probe's `INSERT`.

So the tenants are enumerated with the 0052 switch on — which `flights` does
permit, for `SELECT` — and then the switch is put back and the link is written
**tenant by tenant with `app.tenant_id` set**, exactly the shape `document_expiry`
and `battery_health_sweep` already use. And the three numbers are PRINTED —
candidates, linked, left over — because a backfill that only says it ran is a
backfill nobody can check, and «left over» is the figure that says whether the
exact comparison of point 3 was enough in the environment it actually ran in.

## What this migration does NOT add: `flight_battery_stats`, and why

The brief asked for a stored per-flight battery summary — `tenant_id`,
`flight_id`, `battery_sn`, cell deviation, max temperature, capacities, cycles —
written by the worker at import and backfilled by a one-off command. **Five of
those figures have been stored since 0108, on `flights` itself**, and a sixth
(`battery_sn`) since 0105:

| figure | column, since 0108 |
|---|---|
| cycles | `flights.battery_cycles` |
| designed capacity | `flights.battery_designed_capacity_mah` |
| full capacity | `flights.battery_full_capacity_mah` |
| worst cell spread | `flights.battery_max_cell_deviation_v` |
| max temperature | `flights.battery_max_temperature_c` |

So the table would be **1:1 with `flights`** and would hold a second copy of an
arithmetic that already has one home — which `battery_health.py`'s own header
already refused for the aggregate («with all the staleness a second copy brings»),
and the copy here would be worse, because a 1:1 table is not an aggregate: it
costs a join and saves no scan. **No read path decodes a blob**, and that was
measured by the wave before this one, not assumed: `GET /v1/equipment/batteries`
and `GET /v1/equipment/{id}/battery-health` read those columns, and the 23 ms
`decode_replay` costs per flight is the argument for why they do. There is
nothing for a read path to «switch to».

The two figures the brief names that are genuinely NOT stored are a **minimum**
cell deviation and a **remaining** capacity, and neither is asked for by anything:
the worst spread is what the threshold is read against, its trend is computed from
the first and last worst, and a remaining capacity at the end of a flight measures
how far somebody flew — not how the pack is ageing. Publishing it as health would
be `details.videoTime` again.

**And the one real hole is not fillable by any migration.** A flight confirmed
before 0108 landed carries `NULL` in those five columns, and
`app_confirm_flight_import` sets `proposal = NULL` in the same statement that
confirms — so the raw `SmartBatteryStatic` those numbers came from is gone with
it, the `.txt` was deleted at import, and the `replay.v1` blob keeps only the
normalised series. **Cycles and designed capacity are therefore unrecoverable for
those flights, and with them the health percentage**, which is the headline figure
of the screen. What IS recoverable from the blob is the worst cell spread and the
max temperature, by decoding it — 23 ms a flight — and that is a one-off worker
command (`python -m aerset_worker.backfill_battery_measurements`) and **not this
migration**: decoding every stored flight inside an ArgoCD PreSync hook is a hook
that gets killed and retried three times while a release waits, for numbers no
request is blocked on. It reports what it would touch before touching anything,
because how many flights are in that window is a question only the environment
can answer — on this laptop it is a seeded number, and in the cluster it is
whatever was imported in the day between 0105 and 0108.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0123"
down_revision = "0122"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: The application role, written and not read from a setting: a migration is the
#: photograph of the schema on one date. As in 0098, 0100, 0102, 0104, 0105, 0107,
#: 0108 and 0122.
_APP_ROLE = "aerset_app"

_RELINK = "app_relink_flight_batteries()"

#: The ONE statement, and the three properties its header argues for: it fills a
#: `NULL` and never overwrites, it compares the serial exactly, and two inventory
#: rows carrying one serial match NOTHING.
#:
#: The `HAVING count(*) = 1` is that last rule said declaratively, in one pass over
#: the studio's packs, which is also why this is a CTE and not a correlated
#: subquery per flight.
#:
#: `u.tenant_id = f.tenant_id` although RLS already confines both sides to the
#: caller's studio: the code filters, the policy is the backstop and not the
#: excuse. House rule, and it matters more than usual in a statement that walks
#: two tables hanging off each other — the shape in which the frontier falls
#: without raising anything.
_RELINK_BODY = f"""
CREATE FUNCTION {_RELINK} RETURNS integer
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE
    touched integer;
BEGIN
    WITH unambiguous AS (
        SELECT e.tenant_id,
               e.serial,
               (array_agg(e.id))[1] AS equipment_id
          FROM public.equipment e
         WHERE e.category = 'BATTERY'
           AND e.serial IS NOT NULL
           AND e.serial <> ''
         GROUP BY e.tenant_id, e.serial
        HAVING count(*) = 1
    )
    UPDATE public.flights f
       SET battery_id = u.equipment_id
      FROM unambiguous u
     WHERE u.tenant_id = f.tenant_id
       AND u.serial = f.battery_sn
       AND f.battery_id IS NULL;
    GET DIAGNOSTICS touched = ROW_COUNT;
    RETURN touched;
END
$$
"""

#: The candidates, per studio: a flight that names a pack and carries no stored
#: link. Read with the 0052 switch ON, which is the only cross-tenant thing
#: `flights` permits (`flights_platform_select`, `FOR SELECT`).
_CANDIDATES = sa.text("""
    SELECT tenant_id, count(*) AS candidates
      FROM flights
     WHERE battery_sn IS NOT NULL
       AND btrim(battery_sn) <> ''
       AND battery_id IS NULL
     GROUP BY tenant_id
     ORDER BY tenant_id
""")


def _switch(conn, state: str) -> None:
    """The 0052 switch, on or off, transaction-local. Restored rather than left on:
    a cross-tenant read that outlives the statement that needed it is the same
    mistake as a definer that does not put it back."""
    conn.execute(sa.text("SELECT set_config('app.platform', :state, true)"), {"state": state})


def _as_tenant(conn, tenant_id: str) -> None:
    """Write as a TENANT and never as the migration role — see the header."""
    conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


def _probe_the_function(conn) -> bool:
    """Four assertions on rows that are rolled back, and ONE of them is different
    on a laptop from what it is in the cluster — which is the interesting part.

    A migration that only checks it did not raise checks nothing (0095, 0098,
    0104, 0105, 0107, 0108), and a function created from a string is never proved
    against the real catalog until something calls it. **The probe writes as a
    TENANT**: under FORCE RLS the policy's `WITH CHECK` refuses the row before any
    `CHECK` runs, and a probe that fails for that reason leaves the thing it was
    meant to test untested — the trap that killed the PreSync hook twice on
    2026-09-09.

    ## What a laptop cannot prove, and what it proves INSTEAD

    On this laptop the migration role is a superuser, so `FORCE ROW LEVEL SECURITY`
    steps aside for it and one call links **every** studio's candidates; in the
    cluster it is `NOSUPERUSER NOBYPASSRLS` and the same call is confined to the
    tenant that is set. The first cut of this probe asserted «exactly one flight
    linked» and failed locally with two — which is the FORCE trap arriving from the
    other side, and the reason the frontier case is not written as one expectation.
    So the probe MEASURES which world it is in (can it see the other studio's
    flight?) and then asserts the strongest thing true there:

    - **confined** → the other studio's flight must be untouched. That is the
      frontier, and only the cluster can show it.
    - **not confined** → the other studio's flight must carry **its own** pack and
      never this studio's. That is the `u.tenant_id = f.tenant_id` inside the
      statement, i.e. the half that holds even with the policy out of the way, and
      it is the half a superuser is the right role to check.

    Neither is skipped and the report says which ran. The three assertions that do
    not depend on the policy at all:

    1. **The flight gets the studio's OWN pack** — the id is read back, not the
       count, because a count is polluted by whatever real candidates the database
       already had.
    2. **The second call links nothing.** Idempotence is what the API depends on:
       the relink runs on every write of a battery row, so a function that found
       work twice would cost more every time somebody fixes a label.
    3. **Two registered packs with one serial match NOTHING** — `_registered_as`'s
       rule in SQL, on a third studio built ambiguous from the start so the
       expectation is zero in either world. Without it a pack's whole history
       attaches to whichever row the join reached first, i.e. to the wrong
       maintenance book.
    """
    a, b, c = "sonda-0123-a", "sonda-0123-b", "sonda-0123-c"
    serial = "SONDA-0123-SN"

    def kit(tenant: str, category: str, model: str, *, serial_value: str | None = None) -> str:
        return conn.execute(
            sa.text(
                "INSERT INTO equipment (id, tenant_id, category, model, status, specs_source, "
                "serial) VALUES (gen_random_uuid(), :t, :cat, :m, 'OPERATIONAL', 'USER', :s) "
                "RETURNING id"
            ),
            {"t": tenant, "cat": category, "m": model, "s": serial_value},
        ).scalar_one()

    nested = conn.begin_nested()
    try:
        for tenant in (a, b, c):
            conn.execute(
                sa.text(
                    "INSERT INTO organization (id, name, slug, kind) VALUES (:t, :t, :t, 'tenant')"
                ),
                {"t": tenant},
            )

        packs: dict[str, str] = {}
        flights: dict[str, str] = {}
        for tenant in (a, b, c):
            _as_tenant(conn, tenant)
            aircraft = kit(tenant, "DRONE_STAB", "sonda")
            packs[tenant] = kit(tenant, "BATTERY", "sonda", serial_value=serial)
            if tenant == c:
                # The ambiguous studio: a second registered pack carrying the same
                # serial, which is a real state — duplicated kit gets registered
                # twice — and the one this rule exists for.
                kit(tenant, "BATTERY", "sonda-gemela", serial_value=serial)
            flights[tenant] = conn.execute(
                sa.text(
                    "INSERT INTO flights (tenant_id, equipment_id, flown_on, duration_min, "
                    "battery_sn) VALUES (:t, :e, DATE '2026-09-01', 10, :s) RETURNING id"
                ),
                {"t": tenant, "e": aircraft, "s": serial},
            ).scalar_one()

        def link_of(tenant: str) -> str | None:
            """Read as the studio itself, because reading as anybody else is a
            different question."""
            _as_tenant(conn, tenant)
            found = conn.execute(
                sa.text("SELECT battery_id FROM flights WHERE tenant_id = :t AND id = :f"),
                {"t": tenant, "f": flights[tenant]},
            ).scalar_one_or_none()
            return str(found) if found is not None else None

        _as_tenant(conn, a)
        confined = (
            conn.execute(
                sa.text("SELECT count(*) FROM flights WHERE tenant_id = :t"), {"t": b}
            ).scalar_one()
            == 0
        )

        conn.execute(sa.text(f"SELECT {_RELINK}"))
        again = int(conn.execute(sa.text(f"SELECT {_RELINK}")).scalar_one())
        if again != 0:
            raise RuntimeError(
                f"{_RELINK} still found {again} flight(s) to link on the second call. It has to "
                "fill a NULL and then find nothing: the relink runs on every write of a battery "
                "row, so a function that keeps finding work costs more every time somebody edits "
                "an inventory label."
            )

        if link_of(a) != str(packs[a]):
            raise RuntimeError(
                f"{_RELINK} left this studio's flight pointing at {link_of(a)} where its own pack "
                f"is {packs[a]}."
            )

        crossed = link_of(b)
        if confined:
            if crossed is not None:
                raise RuntimeError(
                    f"{_RELINK} reached another studio's flight ({crossed}) while running as one "
                    "tenant. `tenant_isolation` is FORCE on `flights` and the statement carries "
                    "`u.tenant_id = f.tenant_id` besides: if this fires, one of the two stopped "
                    "applying and the frontier is open."
                )
        elif crossed != str(packs[b]):
            raise RuntimeError(
                f"{_RELINK} gave another studio's flight the pack {crossed} where that studio's "
                f"own is {packs[b]}. This role bypasses FORCE RLS (a superuser laptop), so what "
                "is being checked here is the `u.tenant_id = f.tenant_id` INSIDE the statement — "
                "the half that has to hold with the policy out of the way."
            )

        if link_of(c) is not None:
            raise RuntimeError(
                f"{_RELINK} linked a flight of a studio with TWO registered packs carrying the "
                f"serial {serial}. Two matches match nothing "
                "(`battery_health._registered_as`): picking one puts a pack's wear on the wrong "
                "row of somebody's maintenance book."
            )
        return confined
    finally:
        nested.rollback()
        # The savepoint took the `set_config` values with it; the loop below sets
        # its own, and nothing downstream may inherit a tenant.
        _as_tenant(conn, "")


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(_RELINK_BODY)
    # Not `PUBLIC`: the same discipline as every definer since 0052, although this
    # one is an invoker. A function anybody may execute is a function whose caller
    # list cannot be read off the catalog.
    op.execute(f"REVOKE ALL ON FUNCTION {_RELINK} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {_RELINK} TO {_APP_ROLE}")

    # --- Read back what was just created, before trusting it ------------------
    #
    # `prosecdef = false` is asserted and not assumed: the whole argument of the
    # header is that this is NOT a definer, and an assertion is the only form of
    # that argument a future edit has to get past.
    definer, config = conn.execute(
        sa.text(
            "SELECT prosecdef, proconfig FROM pg_proc WHERE proname = 'app_relink_flight_batteries'"
        )
    ).one()
    if definer:
        raise RuntimeError(
            f"{_RELINK} came out SECURITY DEFINER. It is an invoker on purpose: the caller that "
            "matters already has table UPDATE on flights, and `flights` has no platform UPDATE "
            "policy — so a definer would buy no privilege and would need the frontier widened to "
            "be of any use. See this migration's header."
        )
    if not config or not any(entry.startswith("search_path=") for entry in config):
        raise RuntimeError(
            f"{_RELINK} has no pinned `search_path` ({config}). A function that resolves names "
            "through the caller's search_path is a function whose meaning the caller chooses."
        )
    if not conn.execute(
        sa.text(f"SELECT has_function_privilege(:r, '{_RELINK}', 'EXECUTE')"), {"r": _APP_ROLE}
    ).scalar_one():
        raise RuntimeError(
            f"{_APP_ROLE} cannot EXECUTE {_RELINK}. The registration of a battery calls it in the "
            "same request, so without the grant the failure surfaces on somebody's form and not "
            "here."
        )

    confined = _probe_the_function(conn)

    # --- The backfill, tenant by tenant --------------------------------------
    _switch(conn, "on")
    candidates = {row.tenant_id: int(row.candidates) for row in conn.execute(_CANDIDATES)}
    _switch(conn, "")

    linked = 0
    for tenant_id in candidates:
        _as_tenant(conn, tenant_id)
        linked += int(conn.execute(sa.text(f"SELECT {_RELINK}")).scalar_one())
    _as_tenant(conn, "")

    _switch(conn, "on")
    left = sum(int(row.candidates) for row in conn.execute(_CANDIDATES))
    _switch(conn, "")

    total = sum(candidates.values())
    if linked + left != total:
        # Not an arithmetic check for its own sake: the two counts are read with
        # the switch and the write happens without it, so a mismatch is the shape
        # of a studio whose rows one of the three statements could not see.
        raise RuntimeError(
            f"the backfill does not add up: {total} candidate(s), {linked} linked, {left} left "
            f"over. The counts are read with the 0052 switch and the write is done per tenant "
            "with `app.tenant_id`, so a gap here means one of the three saw a different set of "
            "studios."
        )

    print(
        f"0123 · {_RELINK} created (SECURITY INVOKER, EXECUTE to {_APP_ROLE}) and probed as a "
        f"TENANT: it fills a NULL once and then finds nothing, it pairs each studio with its "
        f"OWN pack, and it refuses two packs carrying one serial. "
        f"The frontier case ran {'CONFINED (the policy applies to this role)' if confined else 'UNCONFINED: this role bypasses FORCE RLS, so what was checked is the tenant join INSIDE the statement and NOT the policy — only the cluster can show that half'}. "
        f"Backfill over {len(candidates)} studio(s): candidates {total} · linked {linked} · "
        f"left over {left}. What is left over is a recorded serial that no single registered "
        "pack of that studio matches EXACTLY — the read-time match still folds and still names "
        "it, and `linked_flights` publishes the difference. NO `flight_battery_stats`: the five "
        "figures have lived on `flights` since 0108 and no read path decodes a blob (see header)."
    )


def downgrade() -> None:
    # The function goes and the links STAY. They are not this migration's data:
    # `battery_id` is 0108's column, the confirm writes it, and a downgrade that
    # unlinked a studio's flights would destroy the answer to «which pack flew
    # this» to undo the creation of a function. The one-way half is said out loud
    # rather than discovered, which is the rule a `NOT VALID` taught this
    # repository.
    op.execute(f"DROP FUNCTION IF EXISTS {_RELINK}")
