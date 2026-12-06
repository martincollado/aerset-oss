# SPDX-License-Identifier: AGPL-3.0-or-later
"""The GNSS orbits job (issue #288): CelesTrak's usage policy, as behaviour.

Three promises from `jobs/gnss_elements.py`, each against a real Postgres and a
transport that plays CelesTrak with the four CSVs recorded on 2026-09-23:

- the four groups replace the table in ONE transaction, and only if all four
  arrived (a refusal half way leaves yesterday's orbits intact);
- the first non-200 STOPS the run — no retry, no next group, no redirect
  followed — and says so in an exception the watchdog will carry to a human;
- a second run inside two hours downloads nothing at all.

`gnss_elements` is platform-wide (one copy, no tenant), so the job's
`DELETE FROM gnss_elements` would wipe whatever the local database holds. The
table lives in a schema of this file's own (`private_queue_factory`), which is
exactly what that fixture exists for: a table no `WHERE` can make private.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs import gnss_elements as job
from sqlalchemy import text

from aerset_domain import gnss
from tests.conftest import private_queue_factory

pytestmark = pytest.mark.asyncio

FIXTURES = (
    Path(__file__).resolve().parents[3] / "packages" / "shared-domain" / "tests" / "celestrak"
)
NOW = datetime(2026, 9, 23, 10, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def factory():
    async with private_queue_factory(
        prefix="gnss",
        tables=("gnss_elements",),
        # Reference data: no RLS by design (migration 0143), so it is DECLARED.
        unprotected=("gnss_elements",),
        doors=(),
        probes=("SELECT 1 FROM gnss_elements LIMIT 0",),
        reason="Postgres sin la migración 0143",
    ) as owned:
        yield owned


class CelesTrak:
    """A transport that answers like celestrak.org and remembers every request."""

    def __init__(self, refuse: dict[str, int] | None = None) -> None:
        self.refuse = refuse or {}
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        group = request.url.params["GROUP"]
        if group in self.refuse:
            return httpx2.Response(self.refuse[group], text="blocked for a test")
        return httpx2.Response(200, text=(FIXTURES / f"{group.lower()}.csv").read_text())

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self)


async def _rows(factory) -> dict[str, int]:
    async with factory() as session:
        result = await session.execute(
            text("SELECT constellation, count(*) FROM gnss_elements GROUP BY constellation")
        )
        return {c: n for c, n in result.all()}


async def test_the_four_groups_fill_the_table(factory):
    celestrak = CelesTrak()
    detail = await job.refresh_gnss_elements(
        factory, transport=celestrak.transport, now=NOW, pause_s=0
    )
    assert [r.url.params["GROUP"] for r in celestrak.requests] == list(
        gnss.CELESTRAK_GROUPS.values()
    )
    assert all(r.url.params["FORMAT"] == "CSV" for r in celestrak.requests)
    assert all(str(r.url).startswith("https://celestrak.org/") for r in celestrak.requests)
    assert all("aerset.com" in r.headers["user-agent"] for r in celestrak.requests)
    rows = await _rows(factory)
    assert set(rows) == {c.value for c in gnss.CONSTELLATIONS}
    assert rows == detail["satellites"]
    # What was stored can be read back into element sets and propagated.
    async with factory() as session:
        omm = (await session.execute(text("SELECT omm FROM gnss_elements LIMIT 1"))).scalar_one()
    assert set(gnss.OMM_FIELDS) <= set(omm)


async def test_a_refusal_stops_the_run_and_keeps_the_old_orbits(factory):
    await job.refresh_gnss_elements(factory, transport=CelesTrak().transport, now=NOW, pause_s=0)
    before = await _rows(factory)

    celestrak = CelesTrak(refuse={"GLO-OPS": 403})
    with pytest.raises(job.CelesTrakRefused) as refused:
        await job.refresh_gnss_elements(
            factory, transport=celestrak.transport, now=NOW + timedelta(hours=12), pause_s=0
        )
    assert refused.value.detail == {"group": "GLO-OPS", "status": 403}
    # GPS and Galileo were asked, GLONASS refused, and BeiDou was NEVER asked.
    assert [r.url.params["GROUP"] for r in celestrak.requests] == ["GPS-OPS", "GALILEO", "GLO-OPS"]
    assert await _rows(factory) == before


async def test_a_redirect_is_a_refusal_and_is_not_followed(factory):
    celestrak = CelesTrak(refuse={"GPS-OPS": 301})
    with pytest.raises(job.CelesTrakRefused):
        await job.refresh_gnss_elements(factory, transport=celestrak.transport, now=NOW, pause_s=0)
    assert len(celestrak.requests) == 1
    assert await _rows(factory) == {}


async def test_it_does_not_download_twice_inside_two_hours(factory):
    await job.refresh_gnss_elements(factory, transport=CelesTrak().transport, now=NOW, pause_s=0)
    again = CelesTrak()
    detail = await job.refresh_gnss_elements(
        factory, transport=again.transport, now=NOW + timedelta(minutes=90), pause_s=0
    )
    assert detail["skipped"] == "fresh"
    assert again.requests == []
    later = CelesTrak()
    await job.refresh_gnss_elements(
        factory, transport=later.transport, now=NOW + timedelta(hours=12), pause_s=0
    )
    assert len(later.requests) == 4


async def test_a_broken_answer_is_refused_before_anything_is_written(factory):
    class Broken(CelesTrak):
        def __call__(self, request):
            self.requests.append(request)
            return httpx2.Response(200, text="<html>maintenance</html>")

    with pytest.raises(ValueError):
        await job.refresh_gnss_elements(factory, transport=Broken().transport, now=NOW, pause_s=0)
    assert await _rows(factory) == {}
