# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AI gateway's pure half and its key issuer (aerset#610).

What is pinned here is what was MEASURED on stg on 2026-12-04, not what is convenient:
the cost header is absent on streaming and 0 on a cache hit (two different facts), a token
sealed for one organization does not open for another, the alias belongs to the organization
it names, and the proxy's rows are summed by the alias in their metadata.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import cast

import httpx2
import pytest

from aerset_domain.ai_gateway import (
    GatewayCost,
    GatewayRoute,
    UndecryptableKey,
    alias_for,
    cost_from_headers,
    cost_of_sdk_response,
    decrypt_token,
    encrypt_token,
    parse_model_map,
    reconcile,
    spend_by_tenant,
    tenant_of_alias,
)
from aerset_domain.ai_gateway_keys import (
    GatewayKeys,
    GatewayUnavailable,
    IssuerSettings,
    SessionFactory,
)

T1 = "0193a000-0000-7000-8000-000000000001"
T2 = "0193a000-0000-7000-8000-000000000002"


# ── cost header ──────────────────────────────────────────────────────────────────────────


def test_an_absent_cost_header_is_unknown_and_a_zero_is_known():
    assert cost_from_headers({}) == GatewayCost(None)
    assert cost_from_headers(None).known is False
    cached = cost_from_headers({"X-LiteLLM-Response-Cost": "0.0", "x-litellm-call-id": "abc"})
    assert cached.known and cached.usd == 0.0 and cached.call_id == "abc"


def test_a_garbled_or_negative_cost_is_unknown_not_zero():
    assert cost_from_headers({"x-litellm-response-cost": "nope"}).known is False
    assert cost_from_headers({"x-litellm-response-cost": "-1"}).known is False


def test_the_sdk_response_cost_comes_from_the_http_headers():
    class Http:
        def __init__(self):
            self.headers = {"x-litellm-response-cost": "0.0123"}

    class Resp:
        def __init__(self):
            self.sdk_http_response = Http()

    assert cost_of_sdk_response(Resp()).usd == pytest.approx(0.0123)
    assert cost_of_sdk_response(object()).known is False


# ── names, routes ────────────────────────────────────────────────────────────────────────


def test_the_alias_names_its_organization_and_only_ours():
    alias = alias_for("YOUR_PROJECT_STG", T1)
    assert alias == f"YOUR_PROJECT_STG:org:{T1}"
    assert tenant_of_alias("YOUR_PROJECT_STG", alias) == T1
    assert tenant_of_alias("YOUR_PROJECT_STG", f"lightwake:org:{T1}") is None
    assert tenant_of_alias("YOUR_PROJECT_STG", "YOUR_PROJECT_STG:org:") is None
    assert tenant_of_alias("YOUR_PROJECT_STG", "YOUR_PROJECT_STG:probe:610") is None


def test_the_route_never_prints_its_key():
    route = GatewayRoute("http://gw:4000/", "sk-secret-123", {"a": "b"})
    assert "sk-secret-123" not in repr(route)
    assert route.model("a") == "b" and route.model("c") == "c"
    assert route.openai_base == "http://gw:4000/v1"
    assert route.bearer() == {"Authorization": "Bearer sk-secret-123"}


def test_the_model_map_is_identity_when_empty_or_malformed():
    assert parse_model_map("") == {}
    assert parse_model_map("not json") == {}
    assert parse_model_map("[1]") == {}
    assert parse_model_map('{"x": "y", "z": 3}') == {"x": "y"}


# ── sealing ──────────────────────────────────────────────────────────────────────────────


def test_a_sealed_token_opens_only_for_its_organization_and_secret():
    sealed = encrypt_token("s3", T1, "sk-abc")
    assert "sk-abc" not in sealed
    assert decrypt_token("s3", T1, sealed) == "sk-abc"
    with pytest.raises(UndecryptableKey):
        decrypt_token("s3", T2, sealed)
    with pytest.raises(UndecryptableKey):
        decrypt_token("other", T1, sealed)
    with pytest.raises(UndecryptableKey):
        decrypt_token("s3", T1, "garbage!!")


def test_two_seals_of_the_same_token_differ():
    assert encrypt_token("s3", T1, "sk-abc") != encrypt_token("s3", T1, "sk-abc")


# ── reconciliation ───────────────────────────────────────────────────────────────────────


def test_spend_is_summed_by_alias_and_foreign_rows_are_skipped():
    rows = [
        {"spend": "0.25", "metadata": {"user_api_key_alias": alias_for("YOUR_PROJECT_STG", T1)}},
        {"spend": 0.5, "metadata": {"user_api_key_alias": alias_for("YOUR_PROJECT_STG", T1)}},
        {"spend": "9", "metadata": {"user_api_key_alias": alias_for("lightwake", T1)}},
        {"spend": "1", "metadata": {"user_api_key_alias": "YOUR_PROJECT_STG:probe:610"}},
        {"spend": "1", "metadata": None},
        {"spend": None, "metadata": {"user_api_key_alias": alias_for("YOUR_PROJECT_STG", T2)}},
    ]
    assert spend_by_tenant(rows, "YOUR_PROJECT_STG") == {T1: Decimal("0.75"), T2: Decimal(0)}


def test_drift_is_judged_both_ways():
    out = reconcile({T1: Decimal("1.00")}, {T1: Decimal("0.90"), T2: Decimal("0.02")})
    by = {r.tenant_id: r for r in out}
    assert by[T1].drift_usd == Decimal("-0.10")
    assert by[T1].outside(Decimal("0.05"))  # the ledger records LESS than the proxy charged
    assert not by[T2].outside(Decimal("0.05"))
    assert by[T2].gateway_usd == 0


# ── the issuer (mock proxy, in-memory table) ─────────────────────────────────────────────


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows


class _FakeSession:
    """Just enough of AsyncSession for the issuer: a dict keyed by tenant."""

    def __init__(self, table: dict[str, tuple[str, str]]):
        self.table = table

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        pass

    async def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        if "set_config" in sql or "pg_advisory" in sql:
            return _Rows([])
        if sql.startswith("SELECT token_ciphertext"):
            row = self.table.get(params["t"])
            return _Rows([(row[1],)] if row else [])
        if sql.startswith("DELETE FROM ai_gateway_keys"):
            self.table.pop(params["t"], None)
            return _Rows([])
        if sql.startswith("INSERT INTO ai_gateway_keys"):
            self.table[params["t"]] = (params["a"], params["c"])
            return _Rows([])
        raise AssertionError(sql)


def _factory(table: dict):
    return cast("SessionFactory", lambda: _FakeSession(table))


def _settings(**over) -> IssuerSettings:
    base = {
        "admin_url": "http://backend:4001",
        "issuer_key": "sk-issuer",
        "team_id": "team-1",
        "alias_prefix": "YOUR_PROJECT_STG",
        "secret": "sealing-secret",
        "budget_usd": Decimal("2.0"),
    }
    base.update(over)
    return IssuerSettings(**base)


def _proxy(calls: list[httpx2.Request], *, exists_once: bool = False):
    state = {"exists": exists_once}

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        body = json.loads(request.content)
        if request.url.path == "/key/generate":
            if state["exists"]:
                return httpx2.Response(400, text="Unique key_alias already exists")
            return httpx2.Response(200, json={"key": f"sk-{len(calls)}"})
        if request.url.path == "/key/delete":
            state["exists"] = False
            assert "key_aliases" in body
            return httpx2.Response(200, json={"deleted_keys": body["key_aliases"]})
        return httpx2.Response(404)

    return httpx2.MockTransport(handler)


@pytest.mark.asyncio
async def test_first_use_mints_one_llm_api_key_and_stores_it_sealed():
    table: dict = {}
    calls: list = []
    keys = GatewayKeys(_settings(), _factory(table), transport=_proxy(calls))
    first = await keys.key_for(T1)
    second = await keys.key_for(T1)
    assert first == second == "sk-1"
    assert len(calls) == 1  # minted once
    body = json.loads(calls[0].content)
    assert body["key_type"] == "llm_api"
    assert body["key_alias"] == alias_for("YOUR_PROJECT_STG", T1)
    assert body["team_id"] == "team-1"
    assert body["metadata"]["as_org"] == T1
    assert "workspace_id" not in json.dumps(body)
    assert calls[0].headers["authorization"] == "Bearer sk-issuer"
    assert "sk-1" not in table[T1][1]  # sealed at rest


@pytest.mark.asyncio
async def test_an_orphan_alias_at_the_proxy_is_deleted_and_minted_again():
    table: dict = {}
    calls: list = []
    keys = GatewayKeys(_settings(), _factory(table), transport=_proxy(calls, exists_once=True))
    assert await keys.key_for(T1) == "sk-3"
    assert [c.url.path for c in calls] == ["/key/generate", "/key/delete", "/key/generate"]


@pytest.mark.asyncio
async def test_an_undecryptable_row_is_replaced():
    table = {T1: (alias_for("YOUR_PROJECT_STG", T1), encrypt_token("old-secret", T1, "sk-old"))}
    calls: list = []
    keys = GatewayKeys(_settings(), _factory(table), transport=_proxy(calls))
    assert await keys.key_for(T1) == "sk-1"


@pytest.mark.asyncio
async def test_without_configuration_there_is_no_key_and_no_fallback():
    keys = GatewayKeys(_settings(issuer_key=""), _factory({}))
    with pytest.raises(GatewayUnavailable):
        await keys.key_for(T1)


@pytest.mark.asyncio
async def test_a_proxy_that_refuses_is_unavailable_and_the_body_never_reaches_the_error():
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, text="boom sk-issuer")

    keys = GatewayKeys(_settings(), _factory({}), transport=httpx2.MockTransport(handler))
    with pytest.raises(GatewayUnavailable) as exc:
        await keys.key_for(T1)
    assert "sk-issuer" not in str(exc.value)
