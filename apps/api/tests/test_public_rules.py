# SPDX-License-Identifier: AGPL-3.0-or-later
"""The GLOBAL permit catalogue, readable with no session. Wave 83.

Driven through the real ASGI stack, because what is being asserted is a ROUTE with
no principal: a test that called `_load()` directly would prove the query and say
nothing about whether the endpoint is reachable without a credential, which is the
whole claim.

## The risk here is NOT that the query fails

It would fail loudly. The risk is the one `test_public_stats.py` already names for
its own counters: that the answer comes back EMPTY and a caller shows nothing quite
happily. On this route an empty list is worse than a zero — `/normativa` would
paint «no consta ningún trámite», which is the COMPLETENESS claim #223 forbids, and
`/llms.txt` would tell an assistant the same thing.

## The second risk is a TENANT's rule leaking, and WHICH guard holds is measured

A tenant may hold private rules, sometimes bought with the plan that allows them
(`custom_permit_rules`). There are two guards and **the probe says which one is
load-bearing today, because that is not obvious and it is not the one in the
code**: removing `tenant_id IS NULL` from the route's `WHERE` changes NOTHING
observable — measured on 2026-09-13, with the filter gone all eleven tests still
pass. `permit_rules` is `ENABLE`d and its read policy is
`tenant_id IS NULL OR tenant_id = app_current_tenant()`, so with the anonymous
context `app_current_tenant()` is NULL and RLS hides every tenant row on its own.

So the belt is RLS and the braces are the `WHERE`, and the braces are invisible
from outside. Two tests instead of one: `test_a_TENANT_rule_never_reaches_...`
measures the OBSERVABLE property (whichever guard delivers it), and
`test_the_route_does_not_lean_on_RLS_alone` reads the `WHERE` textually — which is
the only way to notice its removal, and it matters because a route with no
principal is the worst place for a single point of failure. If `permit_rules` ever
gains `FORCE`, or its policy is tightened to name a role, the braces are what keeps
this answering at all.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. It skips (never silently passes) when the database is unreachable.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import text

from aerset_api.main import app
from aerset_api.routes import public_rules
from aerset_domain.persistence.database import build_engine

#: `apps/api/tests/` → `apps/api/`. The textual half of this file reads the route.
ROOT_API = Path(__file__).resolve().parents[1]

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

# The whole file: every test drives the route, and the route reads `permit_rules`.
# «It skips (never silently passes) when the database is unreachable» was only
# true of the tests that asked for `_admin_engine`; the eleven that only used
# `client` answered 500 on CI for three weeks. `requires_database` in `conftest`.
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("requires_database")]


async def _admin_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("No se llega a la base como propietario")
    return engine


@pytest.fixture(autouse=True)
def _no_stale_cache():
    """The route caches for five minutes; a test must not read another's photo.

    Cleared before AND after: before so a seeded row is visible, after so the next
    test in the session does not inherit a catalogue with this test's fixture in
    it. The cache is module state on purpose (the shape of `routes/stats.py`), and
    module state shared between tests is how one of them starts passing for the
    wrong reason.
    """
    public_rules._cache.update({"at": 0.0, "data": None})
    yield
    public_rules._cache.update({"at": 0.0, "data": None})


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as testing_client:
        yield testing_client


@pytest_asyncio.fixture
async def a_tenant_rule():
    """A rule that belongs to ONE tenant, which must never reach this route.

    Written by the owner role because `permit_rules` is `ENABLE`d and not `FORCE`d:
    the owner maintains the global catalogue, and a tenant row is exactly what the
    public endpoint has to leave behind.
    """
    tenant = f"t-pubrules-{uuid.uuid4().hex[:8]}"
    code = f"PRIVATE_{uuid.uuid4().hex[:6].upper()}"
    engine = await _admin_engine()
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:id, :id, :id)"),
            {"id": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO permit_rules "
                "(id, tenant_id, code, title, authority, checklist_label, conditions) "
                "VALUES (gen_random_uuid(), :t, :c, 'SECRETO AJENO', 'Nadie', 'x', '{}'::jsonb)"
            ),
            {"t": tenant, "c": code},
        )
    yield tenant, code
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM organization WHERE id = :id"), {"id": tenant})
    await engine.dispose()


async def test_the_catalogue_answers_with_NO_credential_at_all(client: TestClient) -> None:
    """No `Authorization`, no cookie, no session. That is the product.

    The route is in `test_public_surface.py::PUBLIC_WITH_REASON`, which is the
    written decision; this is the behaviour.
    """
    response = client.get("/v1/public/rules")
    assert response.status_code == 200, response.text
    assert "authorization" not in {k.lower() for k in response.request.headers}


async def test_the_catalogue_says_HOW_LONG_it_is_good_for(client: TestClient) -> None:
    """Both catalogue addresses carry `Cache-Control`, and it matches the TTL.

    Measured on 2026-09-14 (wave 84c): every `/v1/public/*` route answered with no
    freshness information at all, including `api.lowlevel.studio/v1/public/rules.json`
    — the address `/normativa`'s JSON-LD publishes as the dataset's distribution, i.e.
    the one assistants and the crawlers `robots.txt` invites by name actually fetch.

    The value is asserted against `TTL_SECONDS` rather than against a literal on
    purpose: it is exactly how stale this process lets its OWN copy get, and
    promising a shared cache more freshness than we keep ourselves would be a lie
    that nothing else in the system could catch.
    """
    for path in ("/v1/public/rules", "/v1/public/rules.json"):
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == f"public, max-age={public_rules.TTL_SECONDS}", (
            path
        )


async def test_a_REQUIREMENTS_answer_is_NOT_handed_to_a_shared_cache(
    client: TestClient,
) -> None:
    """The line `geo.py` already drew, kept where it can be seen.

    A catalogue is a document and it is cached. `/public/regulation/requirements` is
    the verdict somebody is about to FLY on, evaluated for a point, a date and an
    aircraft — so it carries no `Cache-Control`, and that absence is a decision
    rather than the gap the test above closes. This fails the day somebody
    generalises «the public routes should be cacheable».
    """
    response = client.get(
        "/v1/public/regulation/requirements",
        params={"lat": 43.46, "lon": -3.8, "date": "2026-09-20", "mtom_g": 900},
    )
    assert response.status_code == 200, response.text
    assert "cache-control" not in {k.lower() for k in response.headers}


async def test_it_does_not_come_back_EMPTY(client: TestClient) -> None:
    """An empty list is the failure this route exists to avoid.

    Not a crash — a crash would be loud. An empty catalogue makes `/normativa`
    print «no consta ningún trámite» and `/llms.txt` say the same to an assistant,
    which is the product closing a set it does not own (#223).
    """
    payload = client.get("/v1/public/rules").json()
    assert payload["rules"], (
        "the public catalogue came back empty. Either the seed did not run "
        "(`uv run python -m aerset_api.scripts.seed`) or the anonymous context "
        "stopped seeing the global rows — and an empty answer does not look like a "
        "failure anywhere downstream."
    )
    assert len(payload["rules"]) >= 10, f"only {len(payload['rules'])} rules"


async def test_a_TENANT_rule_never_reaches_the_public_catalogue(
    client: TestClient, a_tenant_rule
) -> None:
    """The OBSERVABLE property: a tenant's rule is not in the public answer.

    A tenant's own rules are that tenant's compliance work. This does not say WHICH
    guard delivers it — see the header: today it is RLS, and the route's own `WHERE`
    is invisible from out here. What it says is that the frontier holds through the
    real ASGI stack with no credential, which is what a caller depends on.
    """
    _tenant, code = a_tenant_rule
    payload = client.get("/v1/public/rules").json()
    codes = [rule["code"] for rule in payload["rules"]]
    assert code not in codes, f"{code} is a tenant's private rule and it was published"
    assert "SECRETO AJENO" not in response_text(payload), "a tenant's rule title leaked"


async def test_the_route_does_not_lean_on_RLS_alone() -> None:
    """The braces, read TEXTUALLY, because nothing else can see them.

    Measured on 2026-09-13: deleting `tenant_id IS NULL` from the route leaves every
    behavioural test in this file green, because `permit_rules_read` already hides a
    tenant's rows from the anonymous context. So the only way to notice its removal
    is to look — and it is worth looking, for two reasons that are not symmetry:

      * this route carries NO principal, and a single point of failure there is the
        worst place to have one;
      * `permit_rules` is `ENABLE`d and deliberately not `FORCE`d (the owner
        maintains the global catalogue), so the policy that protects this is one
        `ALTER` away from being scoped to a role — and then RLS would stop applying
        to the connection this route uses, silently, with the answer getting BIGGER.

    `active = true` is in the same `WHERE` and no policy covers it at all: a retired
    rule would be published by RLS quite happily.
    """
    source = (ROOT_API / "src" / "aerset_api" / "routes" / "public_rules.py").read_text(
        encoding="utf-8"
    )
    # The triple quote is built rather than written, because writing it inside this
    # file's own string literal ends the literal.
    fence = '"' * 3
    query = re.search(rf"_QUERY = text\({fence}(.*?){fence}\)", source, re.S)
    assert query, "_QUERY changed shape in routes/public_rules.py"
    body = query.group(1)
    assert "tenant_id IS NULL" in body, (
        "the public catalogue no longer names `tenant_id IS NULL` in its WHERE. It is "
        "invisible from outside — RLS delivers the same answer today — so nothing else "
        "in this file can tell you it went. Read the header before deciding it is "
        "redundant."
    )
    assert "active = true" in body, (
        "the public catalogue no longer filters retired rules, and NO policy does it "
        "for you: a rule we withdrew would be quoted back at us for years."
    )


def response_text(payload: dict) -> str:
    """The whole answer as one string, for «does this word appear anywhere» checks."""
    import json

    return json.dumps(payload, ensure_ascii=False)


async def test_an_INACTIVE_rule_is_not_published(client: TestClient) -> None:
    """A retired rule must not be quoted back at us for years.

    `active = false` is how the catalogue retires a rule, and something that crawled
    it once keeps repeating it. The probe flips a real rule, reads, and flips it
    back inside a transaction that is committed and then undone — the row has to be
    visible to the API's own connection, so a rollback-only probe would prove
    nothing.
    """
    engine = await _admin_engine()
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT code FROM permit_rules WHERE tenant_id IS NULL AND active ORDER BY sort LIMIT 1"
                )
            )
        ).first()
    if row is None:
        pytest.skip("no global rule to retire")
    code = row[0]

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE permit_rules SET active = false WHERE tenant_id IS NULL AND code = :c"),
            {"c": code},
        )
    try:
        public_rules._cache.update({"at": 0.0, "data": None})
        payload = client.get("/v1/public/rules").json()
        assert code not in [r["code"] for r in payload["rules"]], (
            f"{code} is retired (`active = false`) and it is still published"
        )
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE permit_rules SET active = true WHERE tenant_id IS NULL AND code = :c"),
                {"c": code},
            )
        await engine.dispose()


async def test_every_rule_carries_its_PROVENANCE_fields(client: TestClient) -> None:
    """The three fields that make a rule safe to quote, present on every row.

    Their VALUES may be null — a rule with no source is a real state and the page
    says so out loud — but the fields have to be in the payload, because an agent
    that cannot see `reviewed_at` cannot tell a fresh claim from a stale one.
    """
    payload = client.get("/v1/public/rules").json()
    for rule in payload["rules"]:
        for field in (
            "source_url",
            "reviewed_at",
            "lead_time_days",
            "lead_time_verified",
            "lead_time_note",
            "conditions",
            "conditions_text",
        ):
            assert field in rule, f"{rule['code']} has no {field}"
        assert isinstance(rule["lead_time_verified"], bool)
        assert rule["conditions_text"], f"{rule['code']} has no condition sentence"


async def test_the_checklist_label_is_NOT_published(client: TestClient) -> None:
    """The one field left out, and it is a decision.

    `checklist_label` is the line the operator ticks off inside the product — the
    studio's interface rather than a fact about the regulation. A dataset carrying
    it would invite somebody to read a tick box as an obligation.
    """
    payload = client.get("/v1/public/rules").json()
    assert "checklist_label" not in response_text(payload)


async def test_the_LICENCE_and_the_notice_travel_in_the_body(client: TestClient) -> None:
    """Nobody reads the docs of a JSON they curl.

    The licence is in the payload because a payload is what gets piped into
    something else, and the advisory notice is there for the same reason: it is the
    only instruction a dataset consumer gets before quoting a row.
    """
    payload = client.get("/v1/public/rules").json()
    assert payload["licence"] == "CC-BY-4.0"
    assert payload["licence_url"].startswith("https://creativecommons.org/")
    assert "aerset.com/normativa" in payload["attribution"]
    for phrase in ("no concede permisos", "lead_time_verified", "no hay X"):
        assert phrase in payload["notice"], f"«{phrase}» is not in the notice"


async def test_reviewed_through_is_the_NEWEST_review_and_not_today(client: TestClient) -> None:
    """It is what `sitemap-normativa.xml` publishes as the index's `<lastmod>`.

    «Now» there would tell every crawler the catalogue changed on every fetch, which
    is the field teaching a crawler to stop believing the field.
    """
    payload = client.get("/v1/public/rules").json()
    dates = [r["reviewed_at"] for r in payload["rules"] if r["reviewed_at"]]
    assert payload["reviewed_through"] == max(dates)


async def test_the_dot_json_address_answers_the_SAME_thing(client: TestClient) -> None:
    """Two addresses, one handler, and deliberately not a redirect.

    A 301 would break exactly the client that matters here: a `fetch` in a tool that
    does not follow one.
    """
    plain = client.get("/v1/public/rules")
    dotted = client.get("/v1/public/rules.json")
    assert dotted.status_code == 200, dotted.text
    assert dotted.json() == plain.json()
    assert "location" not in {k.lower() for k in dotted.headers}


async def test_it_is_CACHED_and_the_TTL_is_the_one_stats_uses(client: TestClient) -> None:
    """Five minutes, the same as `/public/stats`, and for the same reason.

    This is now one of the most-crawled addresses we have — nineteen named crawlers
    plus a `/llms.txt` that reads the same data — so a crawl must not become a query
    per hit. The cache is asserted by its EFFECT: with the stored answer poisoned, a
    second call returns the poison.
    """
    assert public_rules.TTL_SECONDS == 300
    first = client.get("/v1/public/rules").json()
    poisoned = public_rules.PublicRules(
        reviewed_through=None,
        licence="POISON",
        licence_url="https://example.test/",
        attribution="x",
        notice="x",
        rules=[],
    )
    public_rules._cache["data"] = poisoned
    assert client.get("/v1/public/rules").json()["licence"] == "POISON", "the route is not cached"
    public_rules._cache.update({"at": 0.0, "data": None})
    assert client.get("/v1/public/rules").json() == first


async def test_the_payload_carries_NO_locale_parameter(client: TestClient) -> None:
    """The i18n frontier of #226, said on the wire.

    «La normativa alemana es OTRA normativa»: there is nothing here a language could
    select, so the route takes no `locale` — not «not yet», but because a translated
    rule would state nobody's obligation anywhere. A parameter would be the first
    step to one.
    """
    with_locale = client.get("/v1/public/rules", params={"locale": "en"})
    assert with_locale.status_code == 200
    # Unknown query parameters are ignored by FastAPI, so what is asserted is that
    # the ANSWER does not change — which is what «there is nothing to select» means.
    assert with_locale.json() == client.get("/v1/public/rules").json()
