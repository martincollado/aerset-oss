# SPDX-License-Identifier: AGPL-3.0-or-later
"""Refresh the radio frequencies of Spain's aerodromes from OurAirports, once a day (#341).

`GET /v1/geo/frequencies` and the live view of a shoot (`GET /v1/shoots/{id}/live`)
read `aerodrome_frequencies` (migration 0019). Until this job that table was a copy
taken by hand with `import_aerodromes.py` (the RUNBOOK's §11) and never refreshed: a
July copy served in October as if it were today's. This job is its daily writer; the
one-off importer is still how an empty environment gets its aerodromes AND their
frequencies the first time.

## What it does, and what it deliberately does not

- **One file**: `airport-frequencies.csv` from the project's own GitHub Pages
  (`aerset_domain.aerodrome_frequencies.SOURCE_URL`, ~1,3 MB for the whole world,
  measured 2026-10-01). Public domain, no key, no quota.
- **Only the airfields we already hold.** The file is global; a row is kept when its
  `airport_ident` is the `source_id` of a row of `aerodromes` from OurAirports — the
  scope `import_aerodromes.py` decided (Spain, Canaries, Ceuta and Melilla). This job
  does NOT create aerodromes: an airfield that appears in the source reaches the
  product through the importer, where a person runs it and reads its summary.
- **All or nothing, in ONE transaction**: upsert every matched row and remove the
  OurAirports rows that are no longer in the file, or write nothing at all. A
  frequency that was reassigned must stop being served, so the refresh REMOVES — the
  opposite of the aerodrome importer, which never deletes an airfield because a
  closed airport is rarer than a bad download. Frequencies are guarded differently:
  see `SHRINK_FLOOR`.
- **It refuses loudly instead of shrinking quietly.** An empty file, a foreign
  header, a non-200 (redirects are NOT followed: a 301 means our URL is stale and
  following it would hide that), a table of aerodromes with nothing from OurAirports
  in it, or a Spanish set that halves overnight: each raises, `job_runs` closes in
  `error` and the watchdog writes to a person. Yesterday's rows stay untouched.
- **Never twice within `MIN_INTERVAL`**, whoever presses «run» on the dashboard: the
  file changes about once a day (its `Last-Modified` said 2026-09-30 01:53 UTC on the
  day this was written) and a second download can only fetch the same bytes.

The `User-Agent` names the product and its public address, never a person.

## Dates: the source's and ours

`dataset_vintage` is the day the SOURCE says the file was last modified
(`Last-Modified`), falling back to the day we fetched it when the header is absent;
`imported_at` is when we wrote the row. The API serves both, because «how old is
this frequency» and «when did we last look» are two questions.

## No tenant, so no usage row

Like the GNSS orbits and the corpus embedding, nothing here is any tenant's doing:
`usage_events.tenant_id` is `NOT NULL`, and inventing a studio to charge would be
the #195 decision taken by accident. The volume lives in the run's `detail`
(bytes, rows) and its log lines. It is a free public-domain file, one call a day.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import aerodrome_frequencies as ourairports

log = structlog.get_logger(__name__)

#: Who is asking, and where to write. The product's public address, never a person's.
USER_AGENT = "Aerset-frequencies/1.0 (+https://aerset.com; info@aerset.com)"

#: The file changes about once a day; the cron is daily and a manual run inside this
#: window downloads nothing.
MIN_INTERVAL = timedelta(hours=20)

#: The Spanish set may shrink — frequencies do get withdrawn — but never by half in
#: one night. Measured 2026-10-01: 378 rows in the file carry a Spanish ident (`LE…`,
#: `GC…`, `GE…`, `ES-…`), and the RUNBOOK's import recorded 249 matched to an
#: imported aerodrome. A refresh that would leave fewer than half of today's
#: rows is far more likely a broken export than half of Spain's radio going silent.
SHRINK_FLOOR = 0.5

TIMEOUT = httpx2.Timeout(60.0, connect=10.0)


class FrequenciesRefused(RuntimeError):
    """A non-200 answer. The run stops and a person looks, with the status in `detail`."""

    def __init__(self, status: int, body: str) -> None:
        self.detail = {"status": status}
        super().__init__(
            f"OurAirports answered {status} for airport-frequencies.csv; nothing was "
            f"written and yesterday's rows stay. Body: {body[:300]!r}"
        )


class NoAerodromesToAttach(RuntimeError):
    """`aerodromes` holds nothing from OurAirports, so no frequency can be attached.

    Raised rather than skipped: a job that «succeeds» doing nothing for ever is the
    failure this repository keeps finding. The remedy is the one-off importer
    (`python -m aerset_api.scripts.import_aerodromes`, RUNBOOK §11).
    """


class SuspiciousShrink(RuntimeError):
    """The new Spanish set is empty or less than `SHRINK_FLOOR` of what is stored."""

    def __init__(self, current: int, incoming: int) -> None:
        self.detail = {"current": current, "incoming": incoming}
        super().__init__(
            f"airport-frequencies.csv would leave {incoming} Spanish rows where "
            f"{current} are stored (floor {SHRINK_FLOOR:.0%}); nothing was written. "
            "Check the file by hand before letting a refresh remove them."
        )


def _vintage(last_modified: str | None, now: datetime) -> str:
    """The source's own date for the file, or the day we fetched it."""
    if last_modified:
        try:
            return parsedate_to_datetime(last_modified).astimezone(UTC).date().isoformat()
        except TypeError, ValueError:
            log.warning("aerodrome_frequencies_unreadable_last_modified", value=last_modified)
    return now.date().isoformat()


_UPSERT = text(
    """
    INSERT INTO aerodrome_frequencies (
        aerodrome_id, source_id, kind, description, frequency,
        notation, source, dataset_vintage, imported_at
    ) VALUES (
        :aerodrome_id, :source_id, :kind, :description, :frequency,
        :notation, :source, :dataset_vintage, :imported_at
    )
    ON CONFLICT (source_id) DO UPDATE SET
        aerodrome_id = EXCLUDED.aerodrome_id,
        kind = EXCLUDED.kind,
        description = EXCLUDED.description,
        frequency = EXCLUDED.frequency,
        notation = EXCLUDED.notation,
        source = EXCLUDED.source,
        dataset_vintage = EXCLUDED.dataset_vintage,
        imported_at = EXCLUDED.imported_at
    """
)


async def refresh_aerodrome_frequencies(
    factory: async_sessionmaker,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> dict:
    """Download the file and replace the OurAirports frequencies, or stop and say why."""
    now = now or datetime.now(tz=UTC)
    async with factory() as session:
        last = (
            await session.execute(
                text("SELECT max(imported_at) FROM aerodrome_frequencies WHERE source = :source"),
                {"source": ourairports.SOURCE},
            )
        ).scalar()
    if last is not None and now - last < MIN_INTERVAL:
        log.info("aerodrome_frequencies_fresh", imported_at=last.isoformat())
        return {"skipped": "fresh", "imported_at": last.isoformat()}

    async with httpx2.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        response = await client.get(ourairports.SOURCE_URL)
    if response.status_code != 200:
        log.error("aerodrome_frequencies_refused", status=response.status_code)
        raise FrequenciesRefused(response.status_code, response.text)
    body = response.content
    if len(body) > ourairports.MAX_BYTES:
        raise ourairports.UnreadableFrequencies(f"{len(body)} bytes")
    # A foreign shape raises here, before a single row is touched.
    rows = ourairports.parse_csv(response.text)
    vintage = _vintage(response.headers.get("last-modified"), now)

    async with factory() as session:
        aerodromes = {
            source_id: aerodrome_id
            for aerodrome_id, source_id in (
                await session.execute(
                    text("SELECT id, source_id FROM aerodromes WHERE source = :source"),
                    {"source": ourairports.SOURCE},
                )
            ).all()
        }
        if not aerodromes:
            log.error("aerodrome_frequencies_no_aerodromes")
            raise NoAerodromesToAttach(
                "aerodromes holds no row from OurAirports: run "
                "`python -m aerset_api.scripts.import_aerodromes` first (RUNBOOK §11)."
            )
        matched = [row for row in rows if row.airport_ident in aerodromes]
        stored = set(
            (
                await session.execute(
                    text("SELECT source_id FROM aerodrome_frequencies WHERE source = :source"),
                    {"source": ourairports.SOURCE},
                )
            ).scalars()
        )
        if not matched or (stored and len(matched) < len(stored) * SHRINK_FLOOR):
            log.error(
                "aerodrome_frequencies_suspicious_shrink",
                current=len(stored),
                incoming=len(matched),
            )
            raise SuspiciousShrink(len(stored), len(matched))

        incoming = {row.source_id for row in matched}
        await session.execute(
            _UPSERT,
            [
                {
                    "aerodrome_id": aerodromes[row.airport_ident],
                    "source_id": row.source_id,
                    "kind": row.kind,
                    "description": row.description,
                    "frequency": row.frequency,
                    "notation": row.notation,
                    "source": ourairports.SOURCE,
                    "dataset_vintage": vintage,
                    "imported_at": now,
                }
                for row in matched
            ],
        )
        # Reference data with no RLS, so the owner's DELETE sees every row — there is
        # no `FORCE` zero to guard against. Scoped to OurAirports' rows: a row of
        # another source is not this job's to remove.
        removed = (
            await session.execute(
                text(
                    "DELETE FROM aerodrome_frequencies "
                    "WHERE source = :source AND NOT (source_id = ANY(:keep))"
                ),
                {"source": ourairports.SOURCE, "keep": sorted(incoming)},
            )
        ).rowcount
        await session.commit()

    detail = {
        "bytes": len(body),
        "rows_in_file": len(rows),
        "matched": len(matched),
        "added": len(incoming - stored),
        "updated": len(incoming & stored),
        "removed": removed,
        "aerodromes_with_frequencies": len({row.airport_ident for row in matched}),
        "dataset_vintage": vintage,
    }
    log.info("aerodrome_frequencies_refreshed", **detail)
    return detail
