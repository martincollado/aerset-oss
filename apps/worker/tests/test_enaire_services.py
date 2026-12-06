# SPDX-License-Identifier: AGPL-3.0-or-later
"""The weekly watch over ENAIRE's directories (2026-10-19), against recorded listings.

What has to hold, and each one has a test:

- the two directories as recorded on 2026-10-19 are the KNOWN set: nothing to mail;
- a new service is mailed ONCE — and only counts as told if the mail really went out;
- the pass after that one says nothing, even if the directory still shows it;
- a directory that cannot be read is NOT news (no «everything is new», no «everything
  is gone»), and the OTHER directory is still compared;
- a name with «medioambient» and without «prueba» is the one that is CRITICAL.

The listings are the real answers of `ENP?f=json` and `NSF_SRV?f=json`, recorded with
`curl` the day this was written (no personal data in either). `job_runs`, where the
state lives, is a table of this file's own schema (`private_queue_factory`): the job
reads «the last run that closed ok», and the local worker's rows must not be that.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs import enaire_services as job
from sqlalchemy import text

from tests.conftest import private_queue_factory

pytestmark = pytest.mark.asyncio

FIXTURES = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "shared-domain"
    / "tests"
    / "fixtures"
    / "enaire"
)
NOW = datetime(2026, 10, 26, 8, 5, tzinfo=UTC)


def _recorded(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


ENP = _recorded("enp_services.json")
NSF = _recorded("nsf_srv_services.json")


@pytest_asyncio.fixture
async def factory():
    async with private_queue_factory(
        prefix="enaire",
        tables=("job_runs",),
        unprotected=("job_runs",),
        doors=(),
        probes=("SELECT 1 FROM job_runs LIMIT 0",),
        reason="Postgres sin job_runs",
    ) as owned:
        yield owned


class Directories:
    """A transport that answers like servais.enaire.es and remembers the requests."""

    def __init__(self, enp: object = ENP, nsf: object = NSF, *, enp_status: int = 200) -> None:
        self.enp, self.nsf, self.enp_status = enp, nsf, enp_status
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if "/ENP" in request.url.path:
            return httpx2.Response(self.enp_status, json=self.enp)
        return httpx2.Response(200, json=self.nsf)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self)


class Mail:
    """Stands in for the watchdog's `_notify`: records the alerts, answers what it is told."""

    def __init__(self, goes_out: bool = True) -> None:
        self.goes_out = goes_out
        self.sent: list[list] = []

    async def __call__(self, alerts, settings, *, environment) -> bool:
        if alerts:
            self.sent.append(list(alerts))
        return self.goes_out and bool(alerts)


@pytest.fixture
def mail(monkeypatch):
    fake = Mail()
    monkeypatch.setattr(job, "_notify", fake)
    return fake


async def _record_ok(factory, detail: dict) -> None:
    """What `recorded()` leaves behind: a run that closed `ok` with its detail."""
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO job_runs (job_id, status, started_at, finished_at, detail) "
                "VALUES (:job, 'ok', now(), now(), CAST(:detail AS jsonb))"
            ),
            {"job": job.JOB_ID, "detail": json.dumps(detail)},
        )
        await session.commit()


def _with_service(listing: dict, name: str, kind: str = "MapServer") -> dict:
    return {**listing, "services": [*listing["services"], {"name": name, "type": kind}]}


async def _run(factory, directories: Directories) -> dict:
    return await job.watch_enaire_services(factory, transport=directories.transport, now=NOW)


# --- the recorded state is the known state ------------------------------------------


async def test_nothing_new_mails_nobody_and_asks_each_directory_once(factory, mail) -> None:
    directories = Directories()
    detail = await _run(factory, directories)

    assert detail["nuevos"] == [] and detail["avisados"] == []
    assert detail["listados"] == {"ENP": 2, "NSF_SRV": 4}
    assert detail["no_leidos"] == {} and detail["desaparecidos"] == []
    assert mail.sent == []
    assert [r.method for r in directories.requests] == ["GET", "GET"]
    assert {r.url.params["f"] for r in directories.requests} == {"json"}
    # No credential travels, and the request names the product.
    assert all("authorization" not in r.headers for r in directories.requests)
    assert all("Aerset" in r.headers["user-agent"] for r in directories.requests)


# --- a new service ------------------------------------------------------------------


async def test_the_definitive_environmental_service_is_mailed_critical_and_told(
    factory, mail
) -> None:
    found = _with_service(ENP, "ENP/ZGUAS_Medioambiental")
    detail = await _run(factory, Directories(enp=found))

    assert detail["nuevos"] == ["ENP/ZGUAS_Medioambiental|MapServer"]
    assert detail["avisados"] == ["ENP/ZGUAS_Medioambiental|MapServer"]
    assert detail["mail_sent"] is True
    [[alert]] = mail.sent
    assert alert.severity == "CRITICAL"
    assert alert.repeats is False  # an event, told once: the mail footer says so
    assert "definitiva" in alert.title and "PROTECTED_AREA_AUTH" in alert.body
    assert alert.what_to_look_at == (
        "https://servais.enaire.es/insignias/rest/services/ENP/ZGUAS_Medioambiental/MapServer"
    )


async def test_a_second_pass_says_nothing_about_a_name_already_told(factory, mail) -> None:
    found = _with_service(ENP, "ENP/ZGUAS_Medioambiental")
    directories = Directories(enp=found)
    first = await _run(factory, directories)
    await _record_ok(factory, first)

    second = await _run(factory, directories)

    assert second["nuevos"] == [] and len(mail.sent) == 1  # only the first pass mailed
    assert second["avisados"] == ["ENP/ZGUAS_Medioambiental|MapServer"]  # carried forward


async def test_a_mail_that_did_not_go_out_leaves_the_name_to_be_told_next_Monday(
    factory, monkeypatch
) -> None:
    found = _with_service(ENP, "ENP/ZGUAS_Medioambiental")
    directories = Directories(enp=found)

    monkeypatch.setattr(job, "_notify", Mail(goes_out=False))
    first = await _run(factory, directories)
    assert first["nuevos"] == ["ENP/ZGUAS_Medioambiental|MapServer"]
    assert first["avisados"] == [] and first["mail_sent"] is False
    await _record_ok(factory, first)

    working = Mail()
    monkeypatch.setattr(job, "_notify", working)
    second = await _run(factory, directories)
    assert second["avisados"] == ["ENP/ZGUAS_Medioambiental|MapServer"]
    assert len(working.sent) == 1


async def test_a_test_service_or_any_other_name_is_a_warning_not_a_critical(factory, mail) -> None:
    found = _with_service(ENP, "ENP/ZGUAS_Medioambiental_pruebas_2")
    nsf = _with_service(NSF, "NSF_SRV/SRV_UAS_ZG_V3")
    detail = await _run(factory, Directories(enp=found, nsf=nsf))

    assert sorted(detail["nuevos"]) == [
        "ENP/ZGUAS_Medioambiental_pruebas_2|MapServer",
        "NSF_SRV/SRV_UAS_ZG_V3|MapServer",
    ]
    [alerts] = mail.sent  # ONE mail with both
    assert {a.severity for a in alerts} == {"WARN"}


async def test_a_known_name_with_a_new_type_and_a_new_folder_are_news(factory, mail) -> None:
    nsf = _with_service(NSF, "NSF_SRV/SRV_UAS_ZG_V1", "ImageServer")
    nsf = {**nsf, "folders": ["Nueva"]}
    detail = await _run(factory, Directories(nsf=nsf))

    assert sorted(detail["nuevos"]) == [
        "NSF_SRV/Nueva|folder",
        "NSF_SRV/SRV_UAS_ZG_V1|ImageServer",
    ]


# --- what is NOT news, and what is a BLIND alarm -----------------------------------------


class Broken:
    """A directory that answers as instructed: a status, a body, or a network failure."""

    def __init__(self, *, status: int = 200, body: object = None, error: Exception | None = None):
        self.status, self.body, self.error = status, body, error

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if self.error is not None:
            raise self.error
        if isinstance(self.body, str):
            return httpx2.Response(self.status, text=self.body)
        return httpx2.Response(self.status, json=self.body)


class Split:
    """ENP answers like `enp`; NSF_SRV like `nsf` (a `Directories`-style transport per root)."""

    def __init__(self, enp: Broken, nsf: Broken | None = None) -> None:
        self.enp = enp
        self.nsf = nsf or Broken(body=NSF)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        return (self.enp if "/ENP" in request.url.path else self.nsf)(request)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self)


async def _blind(factory, split: Split) -> job.UnreadableDirectories:
    with pytest.raises(job.UnreadableDirectories) as raised:
        await job.watch_enaire_services(factory, transport=split.transport, now=NOW)
    return raised.value


@pytest.mark.parametrize(
    "enp",
    [
        Broken(status=503, body={"error": "busy"}),
        Broken(status=500, body="boom"),
        Broken(status=429, body="slow down"),
        Broken(error=httpx2.ConnectError("refused")),
        Broken(error=httpx2.ReadTimeout("timed out")),
    ],
    ids=["503", "500", "429", "connection-refused", "timeout"],
)
async def test_a_transient_failure_is_a_log_line_and_the_run_stays_ok(factory, mail, enp) -> None:
    """One bad hour of ENAIRE is not our fault, and the other directory is still read."""
    found = _with_service(NSF, "NSF_SRV/SRV_UAS_ZG_V3")
    detail = await job.watch_enaire_services(
        factory, transport=Split(enp, Broken(body=found)).transport, now=NOW
    )

    assert list(detail["no_leidos"]) == ["ENP"]
    assert detail["listados"] == {"NSF_SRV": 5}
    assert detail["nuevos"] == ["NSF_SRV/SRV_UAS_ZG_V3|MapServer"]  # the readable one counted
    assert len(mail.sent) == 1


@pytest.mark.parametrize(
    "enp",
    [
        Broken(body={"error": {"code": 400, "message": "Service not found", "details": []}}),
        Broken(body={"currentVersion": 11.3, "folders": [], "services": []}),
        Broken(body={"currentVersion": 11.3}),
        Broken(body=["not", "an", "object"]),
        Broken(body={"services": [{"name": "ENP/X"}]}),
        Broken(body="<html>Service Directory</html>"),
        Broken(status=404, body="Not Found"),
        Broken(status=410, body="Gone"),
        Broken(status=301, body=""),
    ],
    ids=[
        "arcgis-error-with-200",
        "no-services",
        "no-services-key",
        "not-an-object",
        "no-type",
        "html-not-json",
        "404",
        "410",
        "redirect",
    ],
)
async def test_a_listing_that_cannot_be_read_closes_the_run_in_error(factory, mail, enp) -> None:
    """A permanent URL change, a body that is not the expected JSON, or no services: the
    alarm would be BLIND, so the run goes red for the watchdog — and it still never says
    «everything is new» or «everything is gone»."""
    error = await _blind(factory, Split(enp))

    assert error.detail["no_leidos"].keys() == {"ENP"}
    assert error.detail["nuevos"] == [] and error.detail["desaparecidos"] == []
    assert error.detail["listados"] == {"NSF_SRV": 4}
    assert mail.sent == []


async def test_both_directories_unreadable_names_both(factory, mail) -> None:
    html = Broken(body="<html>moved</html>")
    error = await _blind(factory, Split(html, html))
    assert set(error.detail["no_leidos"]) == {"ENP", "NSF_SRV"}


async def test_the_other_directorys_news_is_mailed_before_the_run_goes_red(factory, mail) -> None:
    found = _with_service(NSF, "NSF_SRV/SRV_UAS_ZG_V3")
    error = await _blind(factory, Split(Broken(body={"services": []}), Broken(body=found)))

    assert len(mail.sent) == 1
    assert error.detail["avisados"] == ["NSF_SRV/SRV_UAS_ZG_V3|MapServer"]


async def test_a_name_mailed_in_a_run_that_closed_red_is_not_mailed_again(factory, mail) -> None:
    """The state is read from the last run that FINISHED, red included."""
    from aerset_worker.recording import recorded

    found = _with_service(NSF, "NSF_SRV/SRV_UAS_ZG_V3")
    broken = Split(Broken(body="<html>moved</html>"), Broken(body=found))
    run = recorded(factory, job.JOB_ID, job.watch_enaire_services)

    with pytest.raises(job.UnreadableDirectories):
        await run(factory, transport=broken.transport, now=NOW)
    with pytest.raises(job.UnreadableDirectories):
        await run(factory, transport=broken.transport, now=NOW)

    assert len(mail.sent) == 1  # the second Monday told nobody again
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT status, detail->'avisados' FROM job_runs WHERE job_id = :j "
                    "ORDER BY started_at, id"
                ),
                {"j": job.JOB_ID},
            )
        ).all()
    assert [r[0] for r in rows] == ["error", "error"]
    assert rows[1][1] == ["NSF_SRV/SRV_UAS_ZG_V3|MapServer"]


async def test_two_red_runs_in_a_row_are_what_the_watchdog_warns_about(factory, mail) -> None:
    """The reason the run goes red: `watchdog._failing` fires on two failures running."""
    from aerset_worker.jobs import watchdog
    from aerset_worker.recording import recorded

    broken = Split(Broken(body={"services": []}))
    run = recorded(factory, job.JOB_ID, job.watch_enaire_services)
    async with factory() as session:
        assert [a for a in await watchdog._failing(session) if job.JOB_ID in a.key] == []

    with pytest.raises(job.UnreadableDirectories):
        await run(factory, transport=broken.transport, now=NOW)
    async with factory() as session:
        assert [
            a for a in await watchdog._failing(session) if job.JOB_ID in a.key
        ] == []  # one is a line

    with pytest.raises(job.UnreadableDirectories):
        await run(factory, transport=broken.transport, now=NOW)
    async with factory() as session:
        alerts = [a for a in await watchdog._failing(session) if job.JOB_ID in a.key]
    assert len(alerts) == 1 and alerts[0].severity == "CRITICAL"


async def test_a_known_service_that_disappears_is_reported_and_mails_nobody(factory, mail) -> None:
    enp = {**ENP, "services": [s for s in ENP["services"] if "pruebas" not in s["name"]]}
    detail = await _run(factory, Directories(enp=enp))

    assert detail["desaparecidos"] == ["ENP/ZGUAS_Medioambiental_pruebas|MapServer"]
    assert mail.sent == []


async def test_a_bad_week_does_not_forget_what_was_already_told(factory, mail) -> None:
    await _record_ok(factory, {"avisados": ["ENP/ZGUAS_Medioambiental|MapServer"]})
    error = await _blind(factory, Split(Broken(body={"error": {}}), Broken(body={"error": {}})))

    assert error.detail["avisados"] == ["ENP/ZGUAS_Medioambiental|MapServer"]
    assert set(error.detail["no_leidos"]) == {"ENP", "NSF_SRV"}
