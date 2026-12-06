# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three battery figures a STORED flight can still be given back (issue #245).

    python -m aerset_worker.backfill_battery_measurements              # report
    python -m aerset_worker.backfill_battery_measurements --apply      # write

**One-off, and it lives in the worker on purpose.** Migration 0123 explains the
refusal it is the other half of: a backfill that has to decode a compressed blob
per flight does not belong in an ArgoCD PreSync hook. That hook is on the critical
path of a release, it gets killed and retried three times, and nothing waits on
these numbers — the same reasoning that keeps the corpus ingestion out of a
migration.

## What it can recover, and the two figures nobody can

A flight confirmed before migration 0108 landed carries `NULL` in the five battery
columns of `flights`. There is no second copy to read them off: the `.txt` is
deleted at import (0062's rule, and `dji_import`'s `finally`), and
`app_confirm_flight_import` sets `proposal = NULL` in the same statement that marks
the job confirmed. What survives is the `replay.v1` blob, which keeps the FRAMES.

| figure | recoverable | from |
|---|---|---|
| `battery_full_capacity_mah` | **yes** | `batteryFullCapacity`, a series since 0105 |
| `battery_max_cell_deviation_v` | **yes** | the `cellVoltageN` series |
| `battery_max_temperature_c` | **yes** | `batteryTemp` |
| `battery_cycles` | **no** | raw `SmartBatteryStatic`, stored nowhere |
| `battery_designed_capacity_mah` | **no** | idem — and with it goes `health_pct` |

So this fills three of five and **cannot give a pack back its health percentage**,
because the denominator of that division is gone. That is said out loud here, in
the migration's header and in `djilog.battery_health_from_a_stored_replay`, so that
nobody reads an empty percentage after a successful run as a failed run.

## It REPORTS before it writes, and the report is the point

How many flights are in that state is a question only the environment can answer:
the window is the day between 0105 (blobs start existing) and 0108 (the columns
start being written), and it is different in local, stg and pro. So the default is
a dry run that prints the count per studio and touches nothing; `--apply` is a
separate decision, taken with the number already on the screen. This is the shape
`ingest_corpus --purge-extra` already uses, and for the same reason: a one-off that
does its irreversible half on the first invocation is a one-off nobody can look at
first.

## RLS: the tenant is set per studio, and that is not optional

`flights` and `flight_telemetry` are both FORCE ROW LEVEL SECURITY with a tenant
policy and **no platform policy** — measured, not assumed: `flights` carries
`flights_platform_select` (`SELECT` only, behind the 0052 switch) and
`flight_telemetry` carries nothing but `flight_telemetry_tenant_isolation`. So the
owner role this worker connects as sees **zero rows and no error** unless
`app.tenant_id` is set, and an `UPDATE` is confined to the studio it names whatever
the switch says. Hence the loop, which is `battery_health_sweep`'s and
`document_expiry`'s shape and deliberately not `dji_import`'s: this asks one studio
at a time and does not claim from a queue that belongs to all of them.

The candidate COUNT, on the other hand, is read once across the platform with the
switch on — which is the one cross-tenant thing `flights` permits — so that a run
over a platform with nothing to do says so in one query instead of in one query per
studio.

## What it does not do

It does not re-import, it does not touch a flight whose columns are already filled
(there is nothing to improve: the arithmetic is the same `_battery_health`), it does
not create rows, and it writes nothing outside `flights`. A blob it cannot decode is
COUNTED and skipped, never guessed at: `decode_replay` raises on an unknown
contract, and a flight whose telemetry this version cannot read is a line in the
report and not a row with three nulls written over it.
"""

from __future__ import annotations

import argparse
import asyncio
import struct
import sys
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.djilog import battery_health_from_a_stored_replay, decode_replay
from aerset_worker.db import get_session_factory

#: Flights that could be given their figures back, per studio. Read with the 0052
#: switch ON — `flights_platform_select` is `FOR SELECT` to the owner — so that the
#: whole platform is one query.
#:
#: `log_source IS NOT NULL` is the imported half and not decoration: a typed row has
#: no telemetry and never will, so counting it as a candidate would make the report
#: describe work that does not exist.
#:
#: The three columns are asked for with `AND` and not `OR`: a flight with a spread
#: and no temperature already went through this once (or through a confirm), and
#: rewriting it would be this command competing with 0108 over a row that is done.
_CANDIDATES = text("""
    SELECT tenant_id, count(*) AS candidates
      FROM flights
     WHERE log_source IS NOT NULL
       AND battery_full_capacity_mah IS NULL
       AND battery_max_cell_deviation_v IS NULL
       AND battery_max_temperature_c IS NULL
     GROUP BY tenant_id
     ORDER BY tenant_id
""")

#: The blobs of ONE studio, with `app.tenant_id` already set to it. `tenant_id` in
#: the `WHERE` beside the join although both policies already forbid the crossing:
#: the code filters, the policy is the backstop and not the excuse.
_BLOBS = text("""
    SELECT f.id, t.blob
      FROM flights f
      JOIN flight_telemetry t
        ON t.flight_id = f.id
       AND t.tenant_id = f.tenant_id
     WHERE f.tenant_id = :tenant
       AND f.log_source IS NOT NULL
       AND f.battery_full_capacity_mah IS NULL
       AND f.battery_max_cell_deviation_v IS NULL
       AND f.battery_max_temperature_c IS NULL
     ORDER BY f.flown_on, f.created_at
""")

#: Only the three that a blob can answer, and only over a row that is still empty.
#: The second half of that `WHERE` is not redundant with the read above: between the
#: two a confirmation could have filled the row, and this command must lose that
#: race rather than win it — the confirm has the raw half and this has three fifths
#: of it.
_WRITE = text("""
    UPDATE flights
       SET battery_full_capacity_mah = :full,
           battery_max_cell_deviation_v = :deviation,
           battery_max_temperature_c = :temperature
     WHERE tenant_id = :tenant
       AND id = :flight
       AND battery_full_capacity_mah IS NULL
       AND battery_max_cell_deviation_v IS NULL
       AND battery_max_temperature_c IS NULL
 RETURNING id
""")


@dataclass
class Report:
    """What the run found, in the numbers the report prints.

    `candidates` and `read` are TWO numbers and are printed as two, because they
    differ for a reason worth seeing: `candidates` is counted across the platform
    over `flights` alone (the only cross-tenant read the policies allow) while `read`
    is what actually has a `flight_telemetry` row. A flight imported from a CSV has
    `log_source` set and no blob at all, so it is a candidate that can never be
    served — measured on this laptop: 6 candidates, 2 blobs. Folding the two into one
    figure would have this command claim work it cannot do.

    `nothing_to_say` is the honest bucket and is reported rather than folded into
    `skipped`: a blob that decodes perfectly and carries no battery series at all is
    not a failure — it is a flight whose pack never spoke, and the owner's fleet has
    one of those in thirty-five.
    """

    candidates: int = 0
    read: int = 0
    written: int = 0
    nothing_to_say: int = 0
    unreadable: list[str] = field(default_factory=list)
    per_tenant: dict[str, int] = field(default_factory=dict)

    @property
    def line(self) -> str:
        return (
            f"imported flights with the three columns empty {self.candidates} · "
            f"of those, with a stored blob {self.read} · "
            f"flights given their figures back {self.written} · "
            f"blobs with no battery series {self.nothing_to_say} · "
            f"undecodable {len(self.unreadable)}"
        )


async def _as_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _switch(session: AsyncSession, state: str) -> None:
    await session.execute(text("SELECT set_config('app.platform', :s, true)"), {"s": state})


async def backfill(
    session_factory: async_sessionmaker[AsyncSession], *, apply: bool, only: str | None = None
) -> Report:
    """The whole pass. Returns what it found whether or not it wrote anything."""
    report = Report()
    async with session_factory() as session:
        await _switch(session, "on")
        counts = {row.tenant_id: int(row.candidates) for row in await session.execute(_CANDIDATES)}
        await _switch(session, "")
        if only is not None:
            counts = {t: n for t, n in counts.items() if t == only}
        report.candidates = sum(counts.values())
        report.per_tenant = dict(counts)

        for tenant_id in counts:
            # Without this the two reads below come back empty and the command
            # would report «nothing to do» for every studio on the platform, which
            # is the worst failure a one-off can have: it looks finished.
            await _as_tenant(session, tenant_id)
            rows = (await session.execute(_BLOBS, {"tenant": tenant_id})).all()
            for flight_id, blob in rows:
                report.read += 1
                try:
                    decoded = decode_replay(bytes(blob))
                # `struct.error` is in that list and is NOT a `ValueError`: a blob
                # whose header declares more points than its body carries gets past
                # the magic and the contract and dies inside `struct.unpack_from`.
                # Without it one corrupt row takes the whole pass down MID-WAY —
                # some studios written, some not — which is the worst state a
                # one-off can stop in. Found by a test that wrote such a blob by
                # accident (`test_a_TRUNCATED_blob_is_a_line_in_the_report…`).
                except (ValueError, OSError, EOFError, struct.error) as exc:
                    # Counted and named, never guessed at. A blob this version
                    # cannot read is a line in the report; writing three nulls over
                    # the row would turn «we could not read it» into «the pack said
                    # nothing», which are different facts about somebody's battery.
                    report.unreadable.append(f"{flight_id}: {exc}")
                    continue
                health = battery_health_from_a_stored_replay(decoded)
                if (
                    health.full_capacity_mah is None
                    and health.max_cell_deviation_v is None
                    and health.max_temperature_c is None
                ):
                    report.nothing_to_say += 1
                    continue
                if not apply:
                    report.written += 1
                    continue
                # `RETURNING id` and not `rowcount`: an `AsyncSession.execute` hands
                # back a `Result`, whose `rowcount` only exists on the cursor flavour
                # — reading it is the attribute access `test_attribute_access.py`
                # refuses, and it would have been an `AttributeError` the first time
                # this command wrote anything. It also says the useful thing: `None`
                # here is the race of the `WHERE` above being LOST, i.e. a
                # confirmation filled the row with all five figures while this was
                # decoding, which is the outcome this command wants.
                done = await session.execute(
                    _WRITE,
                    {
                        "full": health.full_capacity_mah,
                        "deviation": health.max_cell_deviation_v,
                        "temperature": health.max_temperature_c,
                        "tenant": tenant_id,
                        "flight": flight_id,
                    },
                )
                if done.scalar_one_or_none() is not None:
                    report.written += 1
        await _as_tenant(session, "")
        if apply:
            await session.commit()
    return report


async def _amain(*, apply: bool, only: str | None) -> int:
    report = await backfill(get_session_factory(), apply=apply, only=only)
    # `print` and not the logger: this is a one-off somebody is watching in a
    # terminal, and the numbers are the whole point of the operation
    # (`ingest_corpus`'s rule).
    print(f"{'aplicado' if apply else 'ENSAYO (nada escrito)'}: {report.line}")
    for tenant_id, count in report.per_tenant.items():
        print(f"  · {tenant_id}: {count} vuelo(s) importado(s) con las tres columnas vacías")
    for line in report.unreadable:
        print(f"  ! no se pudo descodificar {line}")
    if not apply and report.written:
        print(
            "Nada se ha escrito. Vuelve a lanzarlo con --apply para rellenar esas tres "
            "columnas. Los CICLOS y la capacidad de DISEÑO no vuelven —y con ellos la "
            "salud en %—: no están guardados en ninguna parte (ver la cabecera)."
        )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Devuelve a los vuelos ya guardados las tres cifras de batería que el blob "
            "de telemetría todavía puede contestar. Por defecto no escribe nada."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="escribe de verdad las tres columnas. Sin él solo informa de cuántas serían",
    )
    parser.add_argument(
        "--tenant",
        help="un solo estudio, por su id. Sin él, todos los que tengan candidatos",
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(_amain(apply=args.apply, only=args.tenant)))


if __name__ == "__main__":
    main()
