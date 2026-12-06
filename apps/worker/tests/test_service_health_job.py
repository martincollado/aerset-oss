# SPDX-License-Identifier: AGPL-3.0-or-later
"""The health pass, against a real Postgres, with every provider replaced.

What has to be pinned is what the job WRITES (one row per due probe, the
retention), what it READS back for the hysteresis (`row_number() OVER`), and that
a mail goes out once per sustained outage and never for a vendor's «minor» — so
the rows go to the real `service_checks` (migration 0153) and the network is an
`httpx2.MockTransport`: no probe leaves this machine.

The catalog is replaced by four services of this file's own (`_test_sh_*`), so the
rows it writes are named, and the cleanup deletes exactly those ids and nothing
of the local worker's.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
import pytest_asyncio
from aerset_worker.jobs import service_health as job
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain import service_health as sh
from aerset_domain.services_catalog import (
    Category,
    CostKind,
    CostSource,
    Service,
    Severity,
    Use,
    When,
)

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

IDS = (
    "_test_sh_ok",
    "_test_sh_down",
    "_test_sh_vendor",
    "_test_sh_quiet",
    "_test_sh_slow",
    "_test_sh_vmajor",
    "_test_sh_vcritical",
    "_test_sh_vdead",
    "_test_sh_cf_ok",
    "_test_sh_cf_deg",
)

#: The real components.json of Cloudflare, cut down, recorded 2026-10-08 (see
#: `scripts/record_statuspage_fixture.py`): the GLOBAL page was «Partial System
#: Outage» and the regional groups on `major_outage`; the components we use, operational.
CLOUDFLARE = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "packages/shared-domain/tests/fixtures/cloudflare_components.json"
    ).read_text()
)
MINE = ("Tunnel", "Authoritative DNS", "Email Routing")


def _service(sid: str, url: str, kind=sh.ProbeKind.HTTP, severity=Severity.HIGH, **kw) -> Service:
    return Service(
        id=sid,
        name=sid,
        category=Category.AERO_DATA,
        purpose="banco",
        uses=(Use("api", When.REQUEST, "banco"),),
        hosts=(),
        secrets=(),
        plan="—",
        payer="—",
        severity=severity,
        degradation="nada",
        terms="—",
        cost=CostSource(CostKind.FREE, "—"),
        probe=sh.Probe(kind, url=url),
        **kw,
    )


SERVICES = (
    _service("_test_sh_ok", "https://ok.example/"),
    _service("_test_sh_down", "https://down.example/"),
    _service(
        "_test_sh_vendor", "https://vendor.example/api/v2/status.json", kind=sh.ProbeKind.STATUSPAGE
    ),
    _service("_test_sh_quiet", "https://quiet.example/", severity=Severity.LOW),
    # OUR call times out: the one that must reach `down` and mail.
    _service("_test_sh_slow", "https://slow.example/"),
    # A vendor's status page saying «Partial System Outage» / «Major System Outage»
    # (Statuspage `major` / `critical`) for good, or not answering at all.
    _service(
        "_test_sh_vmajor", "https://vmajor.example/api/v2/status.json", kind=sh.ProbeKind.STATUSPAGE
    ),
    _service(
        "_test_sh_vcritical",
        "https://vcritical.example/api/v2/status.json",
        kind=sh.ProbeKind.STATUSPAGE,
    ),
    _service(
        "_test_sh_vdead", "https://vdead.example/api/v2/status.json", kind=sh.ProbeKind.STATUSPAGE
    ),
)

COMPONENTS = (
    Service(
        **{
            **_service("_test_sh_cf_ok", "https://cf.example/api/v2/components.json").__dict__,
            "probe": sh.Probe(
                sh.ProbeKind.STATUSPAGE,
                url="https://cf.example/api/v2/components.json",
                products=MINE,
            ),
        }
    ),
    Service(
        **{
            **_service("_test_sh_cf_deg", "https://cfdeg.example/api/v2/components.json").__dict__,
            "probe": sh.Probe(
                sh.ProbeKind.STATUSPAGE,
                url="https://cfdeg.example/api/v2/components.json",
                products=MINE,
            ),
        }
    ),
)


def _tunnel_degraded() -> dict:
    payload = json.loads(json.dumps(CLOUDFLARE))
    for component in payload["components"]:
        if component["name"] == "Tunnel":
            component["status"] = "degraded_performance"
    return payload


def handler(request: httpx2.Request) -> httpx2.Response:
    host = request.url.host
    if host == "ok.example":
        return httpx2.Response(200, text="fine")
    if host == "vendor.example":
        return httpx2.Response(200, json={"status": {"indicator": "minor", "description": "Minor"}})
    if host == "slow.example":
        raise httpx2.ReadTimeout("timed out", request=request)
    if host == "vmajor.example":
        return httpx2.Response(
            200, json={"status": {"indicator": "major", "description": "Partial System Outage"}}
        )
    if host == "vcritical.example":
        return httpx2.Response(
            200, json={"status": {"indicator": "critical", "description": "Major System Outage"}}
        )
    if host == "vdead.example":
        raise httpx2.ConnectError("refused", request=request)
    if host == "cf.example":
        return httpx2.Response(200, json=CLOUDFLARE)
    if host == "cfdeg.example":
        return httpx2.Response(200, json=_tunnel_degraded())
    return httpx2.Response(503, text="no")


@pytest_asyncio.fixture
async def factory(monkeypatch):
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM service_checks LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin la migración 0153: {exc}")
    sessionmaker = async_sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(job, "SERVICES", SERVICES + COMPONENTS)
    sent: list = []

    async def fake_notify(alerts, settings, *, environment):
        sent.extend(alerts)
        return bool(alerts)

    monkeypatch.setattr(job, "_notify", fake_notify)
    sessionmaker.sent = sent  # pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-attribute]
    yield sessionmaker
    async with sessionmaker() as session:
        await session.execute(
            text("DELETE FROM service_checks WHERE service_id = ANY(:ids)"), {"ids": list(IDS)}
        )
        await session.commit()
    await engine.dispose()


def _settings(**kw):
    base = {
        "service_health_interval_s": 300,
        "service_health_alert_after": 3,
        "environment": "test",
    }
    return SimpleNamespace(**(base | kw))


async def _pass(factory, monkeypatch, **kw):
    monkeypatch.setattr(job, "get_settings", lambda: _settings(**kw))
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        return await job.check_services(factory, client)


async def _rows(factory, sid):
    async with factory() as session:
        return (
            await session.execute(
                text(
                    "SELECT status, http_status, probe FROM service_checks WHERE service_id = :s ORDER BY checked_at DESC"
                ),
                {"s": sid},
            )
        ).all()


async def test_one_row_per_due_probe_with_its_reading(factory, monkeypatch):
    result = await _pass(factory, monkeypatch)
    assert result["checked"] == len(SERVICES) + len(COMPONENTS)
    assert (await _rows(factory, "_test_sh_ok"))[0][:2] == ("ok", 200)
    assert (await _rows(factory, "_test_sh_down"))[0][:2] == ("down", 503)
    assert (await _rows(factory, "_test_sh_vendor"))[0][0] == "degraded"


async def test_a_probe_checked_a_minute_ago_is_not_due(factory, monkeypatch):
    await _pass(factory, monkeypatch)
    result = await _pass(factory, monkeypatch)
    assert result["checked"] == 0, "the second pass came before the interval"


async def _age_rows(factory, minutes: int):
    async with factory() as session:
        await session.execute(
            text(
                "UPDATE service_checks SET checked_at = checked_at - make_interval(mins => :m) "
                "WHERE service_id = ANY(:ids)"
            ),
            {"m": minutes, "ids": list(IDS)},
        )
        await session.commit()


async def test_a_sustained_outage_mails_once_and_a_vendor_minor_never(factory, monkeypatch):
    for _ in range(3):
        await _pass(factory, monkeypatch)
        await _age_rows(factory, 6)
    keys = {a.key for a in factory.sent}
    assert "service_down:_test_sh_down" in keys
    assert not any("_test_sh_vendor" in k for k in keys), (
        "a vendor's «minor» is shown, never mailed"
    )
    assert not any("_test_sh_quiet" in k for k in keys), "a low-severity service does not mail"


async def _three_passes(factory, monkeypatch):
    results = []
    for _ in range(3):
        results.append(await _pass(factory, monkeypatch))
        await _age_rows(factory, 6)
    return results


async def test_a_status_page_reading_is_shown_with_its_source_and_never_mailed(
    factory, monkeypatch
):
    """The 2026-10-08 bug: «Partial System Outage» was `down` for 864 checks and mailed."""
    await _three_passes(factory, monkeypatch)
    # Shown: «Partial System Outage» is degraded, a full outage is down, in /estado ...
    assert (await _rows(factory, "_test_sh_vmajor"))[0][::2] == ("degraded", "statuspage")
    assert (await _rows(factory, "_test_sh_vcritical"))[0][::2] == ("down", "statuspage")
    # ... a page that does not answer is the VENDOR'S page not answering, not an outage.
    assert (await _rows(factory, "_test_sh_vdead"))[0][::2] == ("degraded", "statuspage")
    # ... and none of it mails, however long it lasts.
    assert not any("_test_sh_v" in a.key for a in factory.sent)
    assert not any("_test_sh_cf" in a.key for a in factory.sent)


async def test_our_own_timeout_three_times_is_down_and_mails_once(factory, monkeypatch):
    results = await _three_passes(factory, monkeypatch)
    assert (await _rows(factory, "_test_sh_slow"))[0][0] == "down"
    mails = [a for a in factory.sent if a.key == "service_down:_test_sh_slow"]
    assert len(mails) == 1 and mails[0].severity == "CRITICAL"
    assert "_test_sh_slow" not in "".join(results[0]["abiertas"]), "one reading is not an alert"
    assert "service_down:_test_sh_slow" in results[2]["abiertas"]


async def test_cloudflare_components_judge_only_the_ones_we_use(factory, monkeypatch):
    await _pass(factory, monkeypatch)
    # The regional groups and PoPs are on major_outage in the fixture: ours are not.
    assert (await _rows(factory, "_test_sh_cf_ok"))[0][0] == "ok"
    degraded = (await _rows(factory, "_test_sh_cf_deg"))[0]
    assert degraded[0] == "degraded"
    async with factory() as session:
        detail = (
            await session.execute(
                text("SELECT detail FROM service_checks WHERE service_id = '_test_sh_cf_deg'")
            )
        ).scalar_one()
    assert detail == "Tunnel: degraded_performance"


async def test_an_alert_opened_by_the_old_rule_closes_silently(factory, monkeypatch):
    """Point of the deploy: `service_down:<vendor>` is in `abiertas` and must just leave."""
    old = {
        "service_down:_test_sh_vmajor": datetime.now(tz=UTC).isoformat(),
        "service_down:_test_sh_cf_ok": datetime.now(tz=UTC).isoformat(),
    }
    monkeypatch.setattr(job, "_previous_state", lambda detail: old)
    # Old `down` rows written by a status page under the previous rule are still there.
    async with factory() as session:
        for minutes in (30, 25, 20):
            await session.execute(
                text(
                    "INSERT INTO service_checks (service_id, checked_at, status, probe, detail) "
                    "VALUES ('_test_sh_vmajor', now() - make_interval(mins => :m), 'down', "
                    "'statuspage', 'Partial System Outage')"
                ),
                {"m": minutes},
            )
        await session.commit()
    result = await _pass(factory, monkeypatch)
    assert "service_down:_test_sh_vmajor" not in result["abiertas"]
    assert "service_down:_test_sh_cf_ok" not in result["abiertas"]
    assert not any("_test_sh_vmajor" in a.key for a in factory.sent), "no «resuelto» mail"
    assert not any("_test_sh_cf_ok" in a.key for a in factory.sent)


async def test_two_bad_readings_are_not_yet_an_alert(factory, monkeypatch):
    for _ in range(2):
        await _pass(factory, monkeypatch)
        await _age_rows(factory, 6)
    assert not any("_test_sh_down" in a.key for a in factory.sent)


async def test_retention_deletes_what_the_panel_no_longer_reads(factory, monkeypatch):
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO service_checks (service_id, checked_at, status, probe) "
                "VALUES ('_test_sh_quiet', :old, 'ok', 'http')"
            ),
            {"old": datetime.now(tz=UTC) - timedelta(days=sh.RETENTION_DAYS + 1)},
        )
        await session.commit()
    result = await _pass(factory, monkeypatch)
    assert result["purged"] >= 1
    assert len(await _rows(factory, "_test_sh_quiet")) == 1


def test_due_services_respects_the_longer_interval():
    now = datetime.now(tz=UTC)
    slow = _service("_test_sh_ok", "https://ok.example/")
    slow = Service(
        **{
            **slow.__dict__,
            "probe": sh.Probe(sh.ProbeKind.HTTP, url="https://ok.example/", interval_s=900),
        }
    )
    import aerset_worker.jobs.service_health as module

    original = module.SERVICES
    try:
        module.SERVICES = (slow,)
        assert module.due_services({"_test_sh_ok": now - timedelta(minutes=6)}, now, 300) == []
        assert module.due_services({"_test_sh_ok": now - timedelta(minutes=16)}, now, 300) == [slow]
        assert module.due_services({}, now, 300) == [slow]
    finally:
        module.SERVICES = original


# --- Issue #488: a reset connection is asked again, a flap is not mailed again ------


class _Resets:
    """A transport whose first `fail_first` requests break the connection, as the
    Catastro's front does for the cluster's NAT address (pro, 2026-10-19)."""

    def __init__(
        self,
        fail_first: int,
        exc: type[httpx2.TransportError] = httpx2.ReadError,
        status: int = 200,
    ) -> None:
        self.fail_first = fail_first
        self.exc = exc
        self.status = status
        self.requests = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        if self.requests <= self.fail_first:
            raise self.exc("connection reset by peer", request=request)
        return httpx2.Response(self.status, text="<WFS_Capabilities/>")


async def _probe(transport: _Resets, kind=sh.ProbeKind.HTTP, url="https://catastro.example/wfs"):
    probe = sh.Probe(kind, url=url)
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
        return await job._probe_http(client, probe)


@pytest.fixture
def no_pauses(monkeypatch):
    slept: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(job.asyncio, "sleep", fake_sleep)
    return slept


async def test_one_reset_connection_is_asked_again_and_reads_ok(no_pauses):
    flaky = _Resets(fail_first=1)
    result = await _probe(flaky)
    assert result.status is sh.HealthStatus.OK and result.http_status == 200
    assert flaky.requests == 2
    assert no_pauses == [sh.RETRY_PAUSES_S[0]]


async def test_two_resets_and_a_third_attempt_is_still_ok(no_pauses):
    flaky = _Resets(fail_first=2)
    assert (await _probe(flaky)).status is sh.HealthStatus.OK
    assert flaky.requests == 3 and no_pauses == list(sh.RETRY_PAUSES_S[:2])


async def test_an_outage_fails_all_three_attempts_and_is_still_down(no_pauses):
    """The retry must not hide a real outage: it only absorbs a reset that goes away."""
    dead = _Resets(fail_first=99)
    result = await _probe(dead)
    assert result.status is sh.HealthStatus.DOWN
    assert result.detail == "sin respuesta (ReadError)"
    assert dead.requests == 1 + len(sh.RETRY_PAUSES_S)


async def test_a_timeout_is_not_retried(no_pauses):
    """It already cost the whole ceiling; waiting twice would double the pass for a
    service that is slow or gone."""
    slow = _Resets(fail_first=99, exc=httpx2.ReadTimeout)
    result = await _probe(slow)
    assert result.status is sh.HealthStatus.DOWN
    assert slow.requests == 1 and no_pauses == []


async def test_an_http_status_is_an_answer_and_is_not_retried(no_pauses):
    broken = _Resets(fail_first=0, status=503)
    assert (await _probe(broken)).status is sh.HealthStatus.DOWN
    assert broken.requests == 1


async def test_a_vendors_status_page_is_not_retried(no_pauses):
    """Its reading is never mailed, so there is nothing a retry would protect."""
    page = _Resets(fail_first=99)
    result = await _probe(page, kind=sh.ProbeKind.STATUSPAGE, url="https://v.example/status.json")
    assert result.status is sh.HealthStatus.DEGRADED
    assert page.requests == 1


async def test_the_latency_is_the_last_attempts_and_not_the_pauses(monkeypatch):
    """With REAL pauses (0,3 s each), or the test could not tell the two apart."""
    monkeypatch.setattr(sh, "RETRY_PAUSES_S", (0.3, 0.3))
    started = time.monotonic()
    result = await _probe(_Resets(fail_first=2))
    assert time.monotonic() - started >= 0.6, "the pauses did happen"
    assert result.latency_ms is not None and result.latency_ms < 200


def _alert(key: str = "service_down:catastro"):
    return job.Alert(key=key, severity="CRITICAL", title="t", body="b", what_to_look_at="w")


def _detail(*, abiertas=None, silenciadas=None, cerradas=None) -> dict:
    return {
        "abiertas": abiertas or {},
        "silenciadas": silenciadas or {},
        "cerradas": cerradas or {},
    }


NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


def _ago(**kw) -> str:
    return (NOW - timedelta(**kw)).isoformat()


class TestAFlapMailsOnce:
    def test_the_first_alert_mails(self):
        plan = job.plan_alerts([_alert()], _detail(), NOW)
        assert plan.to_send == [_alert()]
        assert plan.open == {"service_down:catastro": NOW.isoformat()}

    def test_an_alert_that_closed_an_hour_ago_and_reopens_sends_nothing(self):
        before = _detail(cerradas={"service_down:catastro": _ago(hours=1)})
        plan = job.plan_alerts([_alert()], before, NOW)
        assert plan.to_send == [] and plan.open == {}
        assert plan.quiet == {"service_down:catastro": NOW.isoformat()}

    def test_it_stays_quiet_while_the_reopened_alert_is_young(self):
        before = _detail(silenciadas={"service_down:catastro": _ago(minutes=45)})
        plan = job.plan_alerts([_alert()], before, NOW)
        assert plan.to_send == []
        assert plan.quiet == {"service_down:catastro": _ago(minutes=45)}

    def test_a_re_opened_alert_that_stays_open_an_hour_mails_as_new(self):
        before = _detail(silenciadas={"service_down:catastro": _ago(hours=1, minutes=1)})
        plan = job.plan_alerts([_alert()], before, NOW)
        assert plan.to_send == [_alert()]
        assert plan.open == {"service_down:catastro": NOW.isoformat()}
        assert plan.quiet == {}

    def test_an_outage_at_the_real_cadence_reaches_the_owner_inside_two_hours(self):
        """The owner's condition: «if the Catastro is truly down for 2 h, it must still
        warn» — even when the outage begins right after a flap closed (the worst case
        for the quiet). Driven pass by pass with the real catalog entry, the real
        hysteresis (`SERVICE_HEALTH_ALERT_AFTER` readings) and the real probe interval:
        the first mail must come before two hours of unbroken bad readings, counted from
        the FIRST bad reading and not from the moment the alert opened."""
        # The deployment's own entry when its inventory has one; the public core ships the
        # inventory empty, so there it is a stand-in at the Catastro's 15-minute cadence.
        catastro = next((sv for sv in job.SERVICES if sv.id == "catastro"), None) or replace(
            _service("catastro", "https://catastro.example/"),
            probe=sh.Probe(sh.ProbeKind.HTTP, url="https://catastro.example/", interval_s=900),
        )
        assert catastro.probe is not None
        every = timedelta(seconds=max(catastro.probe.interval_s, 300))
        n = sh.DEFAULT_ALERT_AFTER
        began = NOW
        state: dict = {"cerradas": {"service_down:catastro": _ago(minutes=10)}}
        readings: list[tuple[sh.HealthStatus, datetime, str | None]] = []
        first_mail: timedelta | None = None
        for k in range(0, 40):
            at = began + k * every
            readings.insert(0, (sh.HealthStatus.DOWN, at, "sin respuesta (ReadError)"))
            reading = sh.sustained(readings, n)
            alerts = []
            if reading is not None:
                alert = job.alert_for(catastro, reading)
                assert alert is not None
                alerts.append(alert)
            plan = job.plan_alerts(alerts, state, at)
            state = {"abiertas": plan.open, "silenciadas": plan.quiet, "cerradas": plan.closed}
            if plan.to_send:
                first_mail = at - began
                break
        assert first_mail is not None, "an unbroken outage must be mailed"
        assert first_mail <= timedelta(hours=2), first_mail

    def test_a_re_open_after_the_window_is_news_again(self):
        before = _detail(cerradas={"service_down:catastro": _ago(hours=7)})
        assert job.plan_alerts([_alert()], before, NOW).to_send == [_alert()]

    def test_closing_is_remembered_for_the_window_and_then_forgotten(self):
        before = _detail(
            abiertas={"service_down:catastro": _ago(hours=3)},
            cerradas={"service_down:old": _ago(hours=7), "service_down:recent": _ago(hours=2)},
        )
        plan = job.plan_alerts([], before, NOW)
        assert plan.resolved == {"service_down:catastro"}
        assert plan.closed == {
            "service_down:catastro": NOW.isoformat(),
            "service_down:recent": _ago(hours=2),
        }

    def test_a_quiet_alert_that_resolves_counts_as_closed_too(self):
        before = _detail(silenciadas={"service_down:catastro": _ago(minutes=30)})
        plan = job.plan_alerts([], before, NOW)
        assert plan.closed == {"service_down:catastro": NOW.isoformat()}

    def test_an_open_alert_still_reminds_at_24_hours_and_not_before(self):
        key = "service_down:catastro"
        assert (
            job.plan_alerts([_alert()], _detail(abiertas={key: _ago(hours=23)}), NOW).to_send == []
        )
        assert job.plan_alerts(
            [_alert()], _detail(abiertas={key: _ago(hours=25)}), NOW
        ).to_send == [_alert()]

    def test_a_state_from_before_this_change_reads_as_a_plain_open_alert(self):
        """The deploy: the previous pass wrote only `abiertas`."""
        key = "service_down:catastro"
        plan = job.plan_alerts([_alert()], {"abiertas": {key: _ago(hours=1)}}, NOW)
        assert plan.to_send == [] and plan.open == {key: _ago(hours=1)}

    def test_unreadable_state_mails_one_too_many_and_never_one_too_few(self):
        for broken in (
            None,
            "x",
            {"cerradas": "x"},
            {"silenciadas": {"service_down:catastro": "ayer"}},
        ):
            assert job.plan_alerts([_alert()], broken, NOW).to_send == [_alert()]
