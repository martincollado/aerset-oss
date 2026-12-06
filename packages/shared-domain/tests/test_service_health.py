# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a probe's answer becomes a light, and when a light becomes a mail.

Pure functions of `aerset_domain/service_health.py`, pinned against the shapes
the providers really return (measured from a laptop on 2026-10-01): an Atlassian /
incident.io `status.json`, Google Cloud's `incidents.json`, Apple's JSONP, an
ArcGIS service that answers 200 with an `error` body, a Stripe healthcheck.
"""

from __future__ import annotations

import ast
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from aerset_domain import service_health as sh

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)


def test_the_status_vocabulary_matches_the_migration():
    tree = ast.parse(
        next(
            (ROOT / "apps/api/alembic/versions").glob(
                "*_the_panel_watches_the_services_we_depend_on.py"
            )
        ).read_text()
    )
    statuses = next(
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "_STATUSES"
    )
    assert set(statuses) == {s.value for s in sh.HealthStatus}


# --- statuspage -------------------------------------------------------------


@pytest.mark.parametrize(
    ("indicator", "status"),
    [
        ("none", sh.HealthStatus.OK),
        ("minor", sh.HealthStatus.DEGRADED),
        ("maintenance", sh.HealthStatus.DEGRADED),
        # «Partial System Outage»: Cloudflare's global page sat here for four days in
        # October 2026 (2026-10-08 fetch: {"indicator":"major","description":"Partial System Outage"}).
        ("major", sh.HealthStatus.DEGRADED),
        ("critical", sh.HealthStatus.DOWN),
        ("something-new", sh.HealthStatus.DEGRADED),
    ],
)
def test_statuspage_indicators(indicator, status):
    payload = {"page": {"name": "X"}, "status": {"indicator": indicator, "description": "Desc"}}
    result = sh.read_statuspage(payload, 120, 200)
    assert result.status is status
    assert (result.detail is None) == (status is sh.HealthStatus.OK)


def test_a_status_page_with_another_shape_is_not_green():
    # LangSmith's global page answered `{"page": null, "status": null}` on 2026-10-01.
    # It is the vendor's page we could not read, not the vendor down: degraded, said so.
    result = sh.read_statuspage({"page": None, "status": None})
    assert result.status is sh.HealthStatus.DEGRADED
    assert "no se pudo leer" in (result.detail or "")


# --- whose word a light is --------------------------------------------------


@pytest.mark.parametrize(
    "kind", [sh.ProbeKind.STATUSPAGE, sh.ProbeKind.GCP_INCIDENTS, sh.ProbeKind.APPLE_DEVELOPER]
)
def test_what_a_provider_says_about_itself_never_mails(kind):
    assert sh.verdict_source(kind) is sh.VerdictSource.PROVIDER
    assert not sh.mails(kind)
    assert not sh.mails(kind.value), "the panel and the job read the kind as stored"


@pytest.mark.parametrize("kind", [sh.ProbeKind.HTTP, sh.ProbeKind.WORKER_JOB])
def test_our_own_measurements_can_mail(kind):
    assert sh.verdict_source(kind) is sh.VerdictSource.OWN
    assert sh.mails(kind)


def test_every_probe_kind_has_a_declared_source():
    # A new kind must be placed on one side on purpose, not default into «mails».
    assert set(sh.ProbeKind) >= sh.PROVIDER_KINDS
    assert set(sh.ProbeKind) - sh.PROVIDER_KINDS == {sh.ProbeKind.HTTP, sh.ProbeKind.WORKER_JOB}


def test_a_status_page_we_could_not_read_is_degraded_not_down():
    result = sh.unreadable("HTTP 503", 40, 503)
    assert result.status is sh.HealthStatus.DEGRADED and result.http_status == 503


# --- statuspage components (Cloudflare) --------------------------------------

#: The real `components.json` of www.cloudflarestatus.com, cut down (see
#: `scripts/record_statuspage_fixture.py`), recorded 2026-10-08 21:04 UTC — when the
#: GLOBAL page said «Partial System Outage» and the regional groups were on
#: `major_outage`, while the three components we use were operational.
CLOUDFLARE = json.loads(
    (Path(__file__).parent / "fixtures" / "cloudflare_components.json").read_text()
)
MINE = ("Tunnel", "Authoritative DNS", "Email Routing")


def _cloudflare(**statuses: str) -> dict:
    """The recorded payload with some of OUR components set to another status."""
    payload = json.loads(json.dumps(CLOUDFLARE))
    for component in payload["components"]:
        for name, status in statuses.items():
            if component["name"] == name.replace("_", " "):
                component["status"] = status
    return payload


def test_the_recorded_page_has_the_outage_noise_and_our_names():
    by_name = {c["name"]: c for c in CLOUDFLARE["components"]}
    assert all(by_name[n]["status"] == "operational" and not by_name[n]["group"] for n in MINE)
    assert by_name["Asia"]["status"] == "major_outage" and by_name["Asia"]["group"]
    assert by_name["Arica, Chile - (ARI)"]["status"] == "major_outage"


def test_a_cloudflare_outage_elsewhere_is_green_for_us():
    result = sh.read_statuspage_components(CLOUDFLARE, MINE, 800, 200)
    assert result.status is sh.HealthStatus.OK and result.detail is None


@pytest.mark.parametrize(
    ("status", "reading"),
    [
        ("degraded_performance", sh.HealthStatus.DEGRADED),
        ("partial_outage", sh.HealthStatus.DEGRADED),
        ("under_maintenance", sh.HealthStatus.DEGRADED),
        ("major_outage", sh.HealthStatus.DOWN),
        ("something-new", sh.HealthStatus.DEGRADED),
    ],
)
def test_a_component_of_ours_in_trouble_is_read_and_named(status, reading):
    result = sh.read_statuspage_components(_cloudflare(Tunnel=status), MINE)
    assert result.status is reading
    assert "Tunnel" in (result.detail or "") and status in (result.detail or "")
    # ... and the page is the vendor's word: even `down` here never mails.
    assert not sh.mails(sh.ProbeKind.STATUSPAGE)


def test_the_name_is_matched_exactly_not_by_prefix_or_group():
    # «Cloudflare Tunnel» is what one would guess; the page publishes «Tunnel».
    result = sh.read_statuspage_components(CLOUDFLARE, ("Cloudflare Tunnel",))
    assert result.status is sh.HealthStatus.DEGRADED
    assert "no aparece el componente «Cloudflare Tunnel»" in (result.detail or "")
    # A group header with the right name is not a component either.
    groups = sh.read_statuspage_components(CLOUDFLARE, ("Asia",))
    assert groups.status is sh.HealthStatus.DEGRADED and "no aparece" in (groups.detail or "")


def test_a_components_page_with_another_shape_is_not_green():
    for payload in ({"components": None}, [], {"status": {"indicator": "none"}}):
        result = sh.read_statuspage_components(payload, MINE)
        assert result.status is sh.HealthStatus.DEGRADED


def test_a_components_probe_must_point_at_components_json():
    sh.Probe(
        sh.ProbeKind.STATUSPAGE,
        url="https://www.cloudflarestatus.com/api/v2/components.json",
        products=MINE,
    )
    with pytest.raises(ValueError):
        sh.Probe(
            sh.ProbeKind.STATUSPAGE,
            url="https://www.cloudflarestatus.com/api/v2/status.json",
            products=MINE,
        )


# --- http -------------------------------------------------------------------


def test_an_unauthenticated_401_from_the_right_host_is_the_host_answering():
    probe = sh.Probe(sh.ProbeKind.HTTP, url="https://customer-api.open-meteo.com/v1/forecast")
    assert sh.read_http(probe, 401, "{}", 200).status is sh.HealthStatus.OK
    assert sh.read_http(probe, 503, "", 200).status is sh.HealthStatus.DOWN


def test_slow_is_degraded():
    probe = sh.Probe(sh.ProbeKind.HTTP, url="https://example.org/", slow_ms=1000)
    result = sh.read_http(probe, 200, "", 1500)
    assert result.status is sh.HealthStatus.DEGRADED and "1500" in (result.detail or "")


def test_arcgis_answers_200_with_an_error_and_that_is_down():
    probe = sh.Probe(sh.ProbeKind.HTTP, url="https://servais.enaire.es/x?f=json", arcgis=True)
    body = '{"error":{"code":404,"message":"Service NSF_SRV/SRV_UAS_ZG_data_V2/MapServer not found ","details":[]}}'
    result = sh.read_http(probe, 200, body, 100)
    assert result.status is sh.HealthStatus.DOWN
    assert "not found" in (result.detail or "")
    assert sh.read_http(probe, 200, '{"currentVersion": 11.3}', 100).status is sh.HealthStatus.OK


def test_expected_text_is_checked():
    probe = sh.Probe(
        sh.ProbeKind.HTTP,
        url="https://api.stripe.com/healthcheck",
        expect_status=(200,),
        expect_text="Up",
    )
    assert (
        sh.read_http(probe, 200, "api.stripe.com at your service! (Up)", 100).status
        is sh.HealthStatus.OK
    )
    assert sh.read_http(probe, 200, "maintenance", 100).status is sh.HealthStatus.DOWN


# --- gcp / apple ------------------------------------------------------------

GCP = [
    {
        "end": "2026-09-01T18:52:00+00:00",
        "severity": "high",
        "service_name": "Google Cloud Storage",
        "affected_products": [{"title": "Google Cloud Storage"}],
    },
    {
        "end": None,
        "severity": "medium",
        "service_name": "Multiple Products",
        "external_desc": "Errores en Artifact Registry",
        "affected_products": [{"title": "Artifact Registry"}, {"title": "Cloud Build"}],
    },
]


def test_gcp_only_open_incidents_on_our_products_count():
    assert sh.read_gcp_incidents(GCP, ["Google Cloud Storage"]).status is sh.HealthStatus.OK
    result = sh.read_gcp_incidents(GCP, ["Artifact Registry"])
    assert result.status is sh.HealthStatus.DEGRADED and "Artifact Registry" in (
        result.detail or ""
    )
    high = [{**GCP[1], "severity": "high"}]
    assert sh.read_gcp_incidents(high, ["artifact registry"]).status is sh.HealthStatus.DOWN


APPLE = (
    'jsonCallback({"drMessage":null,"services":['
    '{"serviceName":"APNS","events":[]},'
    '{"serviceName":"App Store Connect","events":[{"statusType":"Performance","eventStatus":"ongoing"}]},'
    '{"serviceName":"Apple Music API","events":[{"statusType":"Outage","eventStatus":"ongoing"}]}'
    "]});"
)


def test_apple_reads_only_our_services():
    assert sh.read_apple_developer(APPLE, ["APNS"]).status is sh.HealthStatus.OK
    assert sh.read_apple_developer(APPLE, ["App Store Connect"]).status is sh.HealthStatus.DEGRADED
    assert sh.read_apple_developer(APPLE, ["Apple Music API"]).status is sh.HealthStatus.DOWN
    assert sh.read_apple_developer("not jsonp", ["APNS"]).status is sh.HealthStatus.DEGRADED


# --- worker job (passive) ---------------------------------------------------


def run(status: str, hours_ago: float, error: str | None = None) -> sh.JobRun:
    return sh.JobRun(status=status, started_at=NOW - timedelta(hours=hours_ago), error=error)


def test_worker_job_readings():
    assert sh.read_worker_job([run("ok", 2)], NOW, 26).status is sh.HealthStatus.OK
    assert (
        sh.read_worker_job([run("error", 1, "403"), run("ok", 13)], NOW, 26).status
        is sh.HealthStatus.DEGRADED
    )
    assert (
        sh.read_worker_job([run("error", 1), run("error", 13), run("ok", 25)], NOW, 26).status
        is sh.HealthStatus.DOWN
    )
    assert sh.read_worker_job([run("ok", 40)], NOW, 26).status is sh.HealthStatus.DOWN
    assert sh.read_worker_job([], NOW, 26).status is sh.HealthStatus.DEGRADED


# --- failures ---------------------------------------------------------------


def test_a_failure_never_carries_its_message():
    exc = httpx2.ConnectError("connect to https://secret.example/?token=abc failed")
    result = sh.read_failure(exc)
    assert result.status is sh.HealthStatus.DOWN
    assert "token" not in (result.detail or "") and "ConnectError" in (result.detail or "")


def test_a_dns_failure_is_named_as_such():
    result = sh.read_failure(
        httpx2.ConnectError("[Errno 8] nodename nor servname provided, or not known")
    )
    assert "DNS" in (result.detail or "")


def test_detail_is_clipped_to_the_column():
    result = sh.ProbeResult(sh.HealthStatus.DOWN, detail="x" * 1000)
    assert len(result.detail or "") == sh.DETAIL_MAX


# --- hysteresis -------------------------------------------------------------


def readings(*statuses: sh.HealthStatus):
    return [(s, NOW - timedelta(minutes=5 * i), f"r{i}") for i, s in enumerate(statuses)]


def test_sustained_needs_n_bad_readings_in_a_row():
    D, G, OK = sh.HealthStatus.DOWN, sh.HealthStatus.DEGRADED, sh.HealthStatus.OK
    assert sh.sustained(readings(D, D), 3) is None, "two readings are not a pattern yet"
    assert sh.sustained(readings(D, D, OK), 3) is None, "an ok inside the window breaks it"
    down = sh.sustained(readings(D, D, D, OK), 3)
    assert down is not None and down.status is D and down.since == NOW - timedelta(minutes=10)
    mixed = sh.sustained(readings(D, G, D), 3)
    assert mixed is not None and mixed.status is G
    assert sh.sustained(readings(G, G, G), 3).status is G
