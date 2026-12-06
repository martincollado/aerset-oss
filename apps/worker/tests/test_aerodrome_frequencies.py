# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily refresh of the aerodromes' frequencies (#341), against a real Postgres.

What `jobs/aerodrome_frequencies.py` promises, each against a transport that serves
the RECORDED OurAirports rows (`packages/shared-domain/tests/fixtures/ourairports/`):

- only the airfields already imported are filled, and in ONE transaction;
- a frequency withdrawn from the file is removed; one still there is updated;
- a set that halves overnight, a non-200 (a redirect NOT followed), an unreadable
  body and a table with no aerodromes all REFUSE and leave yesterday's rows alone;
- a second run inside `MIN_INTERVAL` downloads nothing.

`aerodromes` and `aerodrome_frequencies` are platform-wide reference data, so the
job's `DELETE` would reach whatever the local database holds: both live in a schema
of this file's own (`private_queue_factory`), which is what that fixture is for.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs import aerodrome_frequencies as job
from sqlalchemy import text

from aerset_domain import aerodrome_frequencies as ourairports
from tests.conftest import private_queue_factory

pytestmark = pytest.mark.asyncio

SAMPLE = (
    Path(__file__).resolve().parents[3]
    / "packages/shared-domain/tests/fixtures/ourairports/airport-frequencies-sample.csv"
)
NOW = datetime(2026, 10, 1, 2, 37, tzinfo=UTC)
LAST_MODIFIED = "Wed, 30 Sep 2026 01:53:58 GMT"


@pytest_asyncio.fixture
async def factory():
    async with private_queue_factory(
        prefix="freqs",
        tables=("aerodromes", "aerodrome_frequencies"),
        # Reference data: no RLS by design (migrations 0018/0019), so it is DECLARED.
        unprotected=("aerodromes", "aerodrome_frequencies"),
        doors=(),
        probes=("SELECT 1 FROM aerodrome_frequencies LIMIT 0",),
        reason="Postgres sin la migración 0019",
    ) as owned:
        yield owned


async def _airfields(factory, *idents: str) -> None:
    async with factory() as session:
        for ident in idents:
            await session.execute(
                text(
                    "INSERT INTO aerodromes (source_id, icao, name, kind, lat, lon, source) "
                    "VALUES (:i, :icao, :name, 'AD', 43.0, -3.8, 'ourairports')"
                ),
                {"i": ident, "icao": ident, "name": ident},
            )
        await session.commit()


class OurAirports:
    """A transport that answers like GitHub Pages and remembers every request."""

    def __init__(self, body: str | None = None, status: int = 200) -> None:
        self.body = body if body is not None else SAMPLE.read_text()
        self.status = status
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx2.Response(
                self.status, text="moved", headers={"location": "https://example.test/"}
            )
        return httpx2.Response(200, text=self.body, headers={"last-modified": LAST_MODIFIED})

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self)


async def _rows(factory) -> dict[str, tuple[str, str, str]]:
    async with factory() as session:
        result = await session.execute(
            text(
                "SELECT f.source_id, a.source_id, f.kind, f.frequency, f.dataset_vintage "
                "FROM aerodrome_frequencies f JOIN aerodromes a ON a.id = f.aerodrome_id"
            )
        )
        return {sid: (ident, kind, freq) for sid, ident, kind, freq, _ in result.all()}


async def test_only_the_imported_airfields_are_filled(factory) -> None:
    await _airfields(factory, "LEXJ", "LEMD", "GCXO")
    source = OurAirports()
    detail = await job.refresh_aerodrome_frequencies(factory, transport=source.transport, now=NOW)

    assert [str(r.url) for r in source.requests] == [ourairports.SOURCE_URL]
    assert "info@aerset.com" in source.requests[0].headers["user-agent"]
    rows = await _rows(factory)
    assert {ident for ident, _, _ in rows.values()} == {"LEXJ", "LEMD", "GCXO"}
    assert rows["57293"] == ("LEXJ", "APP", "118.375")
    assert detail["matched"] == len(rows) == 3 + 11 + 7
    assert detail["added"] == len(rows) and detail["removed"] == 0
    assert detail["dataset_vintage"] == "2026-09-30"
    async with factory() as session:
        vintage = (
            await session.execute(
                text("SELECT DISTINCT dataset_vintage FROM aerodrome_frequencies")
            )
        ).scalar_one()
    assert vintage == "2026-09-30"


async def test_a_withdrawn_frequency_is_removed_and_the_rest_updated(factory) -> None:
    await _airfields(factory, "LEXJ", "LEMD")
    await job.refresh_aerodrome_frequencies(factory, transport=OurAirports().transport, now=NOW)
    body = "\n".join(
        line
        for line in SAMPLE.read_text().splitlines()
        # LEXJ's GND is withdrawn, and its TWR moves to a new value.
        if not line.startswith("57294,")
    ).replace('57295,4047,"LEXJ","TWR","TWR",118.1', '57295,4047,"LEXJ","TWR","TWR",118.105')
    detail = await job.refresh_aerodrome_frequencies(
        factory, transport=OurAirports(body).transport, now=NOW + timedelta(days=1)
    )
    rows = await _rows(factory)
    assert "57294" not in rows and rows["57295"] == ("LEXJ", "TWR", "118.105")
    assert detail["removed"] == 1 and detail["added"] == 0


async def test_it_does_not_download_twice_inside_the_interval(factory) -> None:
    await _airfields(factory, "LEXJ")
    await job.refresh_aerodrome_frequencies(factory, transport=OurAirports().transport, now=NOW)
    again = OurAirports()
    detail = await job.refresh_aerodrome_frequencies(
        factory, transport=again.transport, now=NOW + timedelta(hours=5)
    )
    assert detail["skipped"] == "fresh" and again.requests == []


async def test_a_set_that_halves_is_refused_and_nothing_moves(factory) -> None:
    await _airfields(factory, "LEXJ", "LEMD")
    await job.refresh_aerodrome_frequencies(factory, transport=OurAirports().transport, now=NOW)
    before = await _rows(factory)
    header, *lines = SAMPLE.read_text().splitlines()
    only_lexj = "\n".join([header, *(line for line in lines if '"LEXJ"' in line)])
    with pytest.raises(job.SuspiciousShrink) as refused:
        await job.refresh_aerodrome_frequencies(
            factory, transport=OurAirports(only_lexj).transport, now=NOW + timedelta(days=1)
        )
    assert refused.value.detail == {"current": len(before), "incoming": 3}
    assert await _rows(factory) == before


async def test_a_redirect_is_a_refusal_and_is_not_followed(factory) -> None:
    await _airfields(factory, "LEXJ")
    source = OurAirports(status=301)
    with pytest.raises(job.FrequenciesRefused) as refused:
        await job.refresh_aerodrome_frequencies(factory, transport=source.transport, now=NOW)
    assert refused.value.detail == {"status": 301}
    assert len(source.requests) == 1
    assert await _rows(factory) == {}


async def test_an_unreadable_body_is_refused_before_anything_is_written(factory) -> None:
    await _airfields(factory, "LEXJ")
    with pytest.raises(ourairports.UnreadableFrequencies):
        await job.refresh_aerodrome_frequencies(
            factory, transport=OurAirports("<html>maintenance</html>").transport, now=NOW
        )
    assert await _rows(factory) == {}


async def test_no_aerodromes_is_a_loud_refusal_never_a_quiet_success(factory) -> None:
    with pytest.raises(job.NoAerodromesToAttach):
        await job.refresh_aerodrome_frequencies(factory, transport=OurAirports().transport, now=NOW)
