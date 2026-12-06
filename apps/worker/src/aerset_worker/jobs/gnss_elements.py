# SPDX-License-Identifier: AGPL-3.0-or-later
"""Download the orbits of the four navigation constellations from CelesTrak (issue #288).

`GET /v1/geo/gnss` and the GNSS layer of the shoot's traffic light propagate
satellites with SGP4 (`aerset_domain/gnss.py`). What they propagate lives in
`gnss_elements` (migration 0143), and this job is its only writer.

## CelesTrak's usage policy, read before writing a line (2026-09-23)

From https://celestrak.org/usage-policy.php (Dr. T.S. Kelso, updated 2026 May 22):

- «Only download the data you need, when you are going to use it, and only
  download data once per update.» — «For GP data, updates are once every 2
  hours.»
- «M2M (machine-to-machine) software should immediately stop querying when it
  receives any non-HTTP 200 responses and report the results to a human for
  investigation. Repeatedly ignoring them will end up sending your IP address to
  the firewall.»
- And from the GP documentation (gp-data-formats.php): since 2025-08 an IP that
  collects 50 HTTP errors (301, 403 or 404) in two hours goes to the firewall,
  and the `.com` domain answers 301.

Each of those is a line of this file:

- **Four small GROUPs and nothing else** (`CELESTRAK_GROUPS`), never `active`:
  CelesTrak says outright there is no reason to download all of the groups.
- **Every twelve hours** (`main.py`), off the hour, and **never twice within two
  hours** even when somebody presses «run» on the dashboard or the pod restarts
  at the cron's minute: the job reads when the table was last filled and stops
  if it is fresh (`MIN_INTERVAL`). The GP data CelesTrak serves updates two or
  three times a day; twelve hours keeps the orbits at most half a day old, which
  is nothing for a GNSS sky plot.
- **The first non-200 STOPS the run**: no retry, no «try the next group», no
  redirect followed (`follow_redirects=False`: a 301 means our URL is wrong and
  following it would hide that). The job raises, `job_runs` closes in `error`
  and the watchdog writes to a human — which is literally what the policy asks.
- **All four or nothing.** The rows are replaced in ONE transaction and only
  after the four groups downloaded and parsed: a half-refreshed table would pair
  today's GPS with last week's BeiDou, and a constellation that vanished for a
  run would make the DOP worse for no reason anybody could see.

The `User-Agent` names the product and its public address, so whoever reads
CelesTrak's logs knows whom to write to.

## What this job does NOT do

It does not talk to any tenant's data, so there is no `tenant_id` to charge
and no row in `usage_events` (like the corpus embedding): the volume is in the
job's `detail` and its log lines. And it writes to the database only — no
storage verb, so no identity of its own is needed (`storage.sh` is untouched).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import gnss

log = structlog.get_logger(__name__)

#: Who is asking, and where to write. The product's public address, never a person's.
USER_AGENT = "Aerset-gnss/1.0 (+https://aerset.com; info@aerset.com)"

#: CelesTrak publishes once every two hours; downloading again inside that window
#: can only fetch the same bytes.
MIN_INTERVAL = timedelta(hours=2)

#: A pause between the four requests: the load is ours to spread, not theirs.
PAUSE_S = 1.0

TIMEOUT = httpx2.Timeout(30.0, connect=10.0)


class CelesTrakRefused(RuntimeError):
    """A non-200 answer. The run stops here, as the usage policy asks."""

    def __init__(self, group: str, status: int, body: str) -> None:
        self.detail = {"group": group, "status": status}
        super().__init__(
            f"CelesTrak answered {status} for GROUP={group}; the run stopped without "
            f"retrying (usage policy: report to a human). Body: {body[:300]!r}"
        )


async def _last_fetched(factory: async_sessionmaker) -> datetime | None:
    async with factory() as session:
        return (await session.execute(text("SELECT max(fetched_at) FROM gnss_elements"))).scalar()


async def refresh_gnss_elements(
    factory: async_sessionmaker,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    pause_s: float = PAUSE_S,
) -> dict:
    """Download the four groups and replace `gnss_elements`, or stop and say why."""
    now = now or datetime.now(tz=UTC)
    last = await _last_fetched(factory)
    if last is not None and now - last < MIN_INTERVAL:
        log.info("gnss_elements_fresh", fetched_at=last.isoformat())
        return {"skipped": "fresh", "fetched_at": last.isoformat()}

    downloaded: dict[gnss.Constellation, list[gnss.ElementSet]] = {}
    sizes: dict[str, int] = {}
    async with httpx2.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for n, (constellation, group) in enumerate(gnss.CELESTRAK_GROUPS.items()):
            if n and pause_s:
                await asyncio.sleep(pause_s)
            response = await client.get(
                gnss.CELESTRAK_URL, params={"GROUP": group, "FORMAT": "CSV"}
            )
            if response.status_code != 200:
                log.error(
                    "gnss_elements_refused",
                    group=group,
                    status=response.status_code,
                    note="stopped without retrying, as CelesTrak's usage policy asks",
                )
                raise CelesTrakRefused(group, response.status_code, response.text)
            sizes[group] = len(response.content)
            # A parse failure raises too: a shape we do not recognise is also
            # something for a person to look at, not for a guess.
            downloaded[constellation] = gnss.parse_celestrak_csv(response.text, constellation)

    rows = [
        {
            "norad_id": e.norad_id,
            "constellation": e.constellation.value,
            "name": e.name,
            "epoch": e.epoch,
            "omm": json.dumps(e.fields),
            "fetched_at": now,
        }
        for sets in downloaded.values()
        for e in sets
    ]
    async with factory() as session:
        # Replace, in ONE transaction: see the header («all four or nothing»).
        # The table is reference data with no RLS, so the owner's DELETE sees
        # every row — there is no `FORCE` zero to guard against here.
        await session.execute(text("DELETE FROM gnss_elements"))
        await session.execute(
            text(
                "INSERT INTO gnss_elements (norad_id, constellation, name, epoch, omm, fetched_at) "
                "VALUES (:norad_id, :constellation, :name, :epoch, CAST(:omm AS jsonb), :fetched_at)"
            ),
            rows,
        )
        await session.commit()

    epochs = sorted(r["epoch"] for r in rows)
    detail = {
        "satellites": {c.value: len(downloaded[c]) for c in gnss.CONSTELLATIONS},
        "bytes": sizes,
        "oldest_epoch": epochs[0].isoformat(),
        "newest_epoch": epochs[-1].isoformat(),
    }
    log.info("gnss_elements_refreshed", **detail)
    return detail
