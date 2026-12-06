# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run every health probe of the catalog ONCE, from this machine, and print the lights.

    uv run python scripts/check_services.py            # every probe
    uv run python scripts/check_services.py stripe ogn # just these

The same code the worker runs (`aerset_worker.jobs.service_health._probe_http`)
with no database: nothing is written, and the `WORKER_JOB` probes (read from
`job_runs`) are listed as skipped. The point is the owner's: before trusting a
panel of lights, see that no probe reads a healthy provider as «caído».

Every probe is free by construction (status pages, HEADs, metadata documents, no
credential) — `aerset_domain/service_health.py` says why and refuses otherwise.
"""

from __future__ import annotations

import asyncio
import sys

import httpx2
from aerset_worker.jobs.service_health import TIMEOUT, _probe_http

from aerset_domain import service_health as sh
from aerset_domain.services_inventory import SERVICES

MARK = {
    sh.HealthStatus.OK: "ok      ",
    sh.HealthStatus.DEGRADED: "DEGRADED",
    sh.HealthStatus.DOWN: "DOWN    ",
}


async def main(only: set[str]) -> int:
    chosen = [s for s in SERVICES if s.probe is not None and (not only or s.id in only)]
    async with httpx2.AsyncClient(
        timeout=TIMEOUT, follow_redirects=False, headers={"user-agent": sh.USER_AGENT}
    ) as client:

        async def one(service):
            if service.probe.kind is sh.ProbeKind.WORKER_JOB:
                return service, None
            return service, await _probe_http(client, service.probe)

        results = await asyncio.gather(*(one(s) for s in chosen))
    bad = 0
    for service, result in results:
        if result is None:
            print(f"skipped   {service.id:24} (lee job_runs de «{service.probe.job_id}»)")
            continue
        bad += result.status is not sh.HealthStatus.OK
        print(
            f"{MARK[result.status]}  {service.id:24} {service.probe.kind.value:16} "
            f"{result.http_status or '-':>4} {result.latency_ms if result.latency_ms is not None else '-':>6} ms  "
            f"{result.detail or ''}"
        )
    print(f"\n{len(results)} sondas, {bad} no ok")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(set(sys.argv[1:]))))
